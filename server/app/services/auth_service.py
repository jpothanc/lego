"""Password sign-in with Lego's own short login names.

Turned on in Administration > Settings (auth.passwords). Admins add people (each with a login name such as
their Windows login); the first time someone signs in they choose a password. A forgotten password is cleared by
an admin (Users & access > Reset password), and the person chooses a new one at their next sign-in.

Passwords are never stored: only a salted PBKDF2-SHA256 hash (600,000 rounds). Signed-in browsers carry a random
token in an HttpOnly cookie; the database keeps only its SHA-256, so a copy of the table signs nobody in.
Five wrong passwords in a row lock the login for 15 minutes.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
from datetime import timedelta
from http.cookies import SimpleCookie

from sqlalchemy import delete, func, or_, select, update

from app.core.context import utcnow
from app.core.errors import Conflict, LegoError, NotFound, Unauthenticated, ValidationFailed, field_error
from app.db.tables import app_user, user_session
from app.security.principal import Principal
from app.services import audit

COOKIE = "lego_session"
LOGIN_RE = re.compile(r"^[a-z][a-z0-9]{2,11}$")
ROUNDS = 600_000
MAX_FAILS, LOCK_MINUTES = 5, 15
MIN_LEN, MAX_LEN = 10, 128
RULES = [
    {"key": "length", "label": "At least %d characters" % MIN_LEN},
    {"key": "upper", "label": "An upper-case letter"},
    {"key": "lower", "label": "A lower-case letter"},
    {"key": "digit", "label": "A number"},
    {"key": "symbol", "label": "A symbol, such as ! ? # or %"},
    {"key": "login", "label": "Not your login name"},
]


class Locked(LegoError):
    code = "locked"
    status = 423


def suggest_login(user_id: str, taken: set[str]) -> str:
    """A short login from a user id: n.kowalski -> nkowals. Letters and digits, 7 at most, unique."""
    local = re.split(r"[@\\]", user_id.strip().lower())[-1 if "\\" in user_id else 0]
    base = re.sub(r"[^a-z0-9]", "", local) or "user"
    if not base[0].isalpha():
        base = "u" + base
    base = base[:7]
    if len(base) < 3:
        base = (base + "usr")[:3]
    name, n = base, 1
    while name in taken:
        n += 1
        name = base[:7 - len(str(n))] + str(n)
    return name


def clean_login(v) -> str:
    return (v or "").strip().lower()


def login_problem(v: str) -> str | None:
    if not LOGIN_RE.match(v):
        return "3 to 12 letters and digits, starting with a letter (like a Windows login)"
    return None


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ROUNDS)
    return "pbkdf2_sha256$%d$%s$%s" % (ROUNDS, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def check_password(password: str, stored: str | None) -> bool:
    try:
        algo, rounds, salt, want = (stored or "").split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(salt), int(rounds))
        return hmac.compare_digest(dk, base64.b64decode(want))
    except (ValueError, TypeError):
        return False


def password_problems(password: str, login: str, user_id: str) -> list[str]:
    p = password or ""
    out = []
    if len(p) < MIN_LEN:
        out.append("length")
    if len(p) > MAX_LEN:
        out.append("too_long")
    if not re.search(r"[A-Z]", p):
        out.append("upper")
    if not re.search(r"[a-z]", p):
        out.append("lower")
    if not re.search(r"\d", p):
        out.append("digit")
    if not re.search(r"[^A-Za-z0-9]", p):
        out.append("symbol")
    low = p.lower()
    uid = re.sub(r"[^a-z0-9]", "", (user_id or "").lower())
    if (login and login in low) or (len(uid) >= 4 and uid in re.sub(r"[^a-z0-9]", "", low)):
        out.append("login")
    return out


def _missing(bad: list[str]) -> str:
    labels = {r["key"]: r["label"].lower() for r in RULES}
    labels["too_long"] = "at most %d characters" % MAX_LEN
    return "Needs: " + "; ".join(labels.get(k, k) for k in bad)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii", "ignore")).hexdigest()


def token_of(headers) -> str | None:
    raw = headers.get("cookie")
    if not raw:
        return None
    try:
        c = SimpleCookie()
        c.load(raw)
    except Exception:  # noqa: BLE001 - a malformed cookie header is simply no session
        return None
    m = c.get(COOKIE)
    return m.value if m and 20 <= len(m.value) <= 200 else None


class AuthService:
    def __init__(self, db, settings):
        self.db, self.settings = db, settings
        self._lock = threading.Lock()
        self._seen: dict[str, tuple[float, str, object]] = {}     # token digest -> (checked_at, user_id, expires_at)

    @property
    def enabled(self) -> bool:
        return bool(self.settings.auth.passwords)

    def forget(self) -> None:
        with self._lock:
            self._seen.clear()

    # ── who is this request? ────────────────────────────────────────

    def user_of(self, headers) -> str:
        """The signed-in user id of a request, or Unauthenticated."""
        tok = token_of(headers)
        if not tok:
            raise Unauthenticated("Sign in to Lego.", {"reason": "signin"})
        key, now_m, now = _digest(tok), time.monotonic(), utcnow()
        with self._lock:
            hit = self._seen.get(key)
        if hit and now_m - hit[0] < 30 and hit[2] > now:
            return hit[1]
        with self.db.read() as conn:
            row = conn.execute(select(user_session.c.user_id, user_session.c.expires_at, user_session.c.last_seen_at)
                               .where(user_session.c.token_hash == key)).first()
        if not row or row[1] <= now:
            with self._lock:
                self._seen.pop(key, None)
            raise Unauthenticated("Your sign-in has ended. Sign in again.", {"reason": "signin"})
        if now - row[2] > timedelta(minutes=5):
            with self.db.begin() as conn:
                conn.execute(update(user_session).where(user_session.c.token_hash == key).values(last_seen_at=now))
        with self._lock:
            self._seen[key] = (now_m, row[0], row[1])
        return row[0]

    # ── sign in ─────────────────────────────────────────────────────

    def status(self, headers) -> dict:
        out = {"enabled": self.enabled, "rules": RULES, "signed_in": False}
        if self.enabled:
            try:
                uid = self.user_of(headers)
                with self.db.read() as conn:
                    r = conn.execute(select(app_user.c.login_name, app_user.c.display_name).where(func.lower(app_user.c.user_id) == uid)).first()
                out.update(signed_in=True, login=r[0] if r else None, display_name=r[1] if r else uid)
            except Unauthenticated:
                pass
        return out

    def _find(self, conn, login: str):
        return conn.execute(select(app_user).where(or_(app_user.c.login_name == login, func.lower(app_user.c.user_id) == login))).mappings().first()

    def _off(self):
        if not self.enabled:
            raise Conflict("Password sign-in is turned off on this server.")

    def login(self, body: dict, ip: str | None, agent: str | None) -> tuple[dict, str | None]:
        """{state: ok} with a new session token; {state: set_password} the first time (or after a reset)."""
        self._off()
        login, password = clean_login(body.get("login")), body.get("password") or ""
        wrong = Unauthenticated("That login name and password don't match.", {"reason": "wrong"})
        if not login or len(login) > 128:
            raise ValidationFailed("Enter your login name.", [field_error("login", "Enter your login name")])
        now = utcnow()
        with self.db.begin() as conn:
            u = self._find(conn, login)
            if not u or not u["active"]:
                check_password(password, None)
                raise wrong
            if u["locked_until"] and u["locked_until"] > now:
                mins = max(1, int((u["locked_until"] - now).total_seconds() // 60) + 1)
                raise Locked("Too many wrong passwords. Try again in %d minute%s, or ask an admin to reset it." % (mins, "" if mins == 1 else "s"),
                             {"reason": "locked", "minutes": mins})
            if not u["password_hash"]:
                return {"state": "set_password", "login": u["login_name"] or login, "display_name": u["display_name"]}, None
            if not password:
                raise ValidationFailed("Enter your password.", [field_error("password", "Enter your password")])
            fails = 0
            if not check_password(password, u["password_hash"]):
                # Counted, and committed, before the error goes out.
                fails = int(u["failed_logins"] or 0) + 1
                vals = {"failed_logins": fails}
                if fails >= MAX_FAILS:
                    vals = {"failed_logins": 0, "locked_until": now + timedelta(minutes=LOCK_MINUTES)}
                    audit.write(conn, actor="system:auth", entity_type="user", entity_id=u["user_id"], action="locked",
                                reason="%d wrong passwords" % MAX_FAILS)
                conn.execute(update(app_user).where(app_user.c.id == u["id"]).values(**vals))
            else:
                if u["failed_logins"] or u["locked_until"]:
                    conn.execute(update(app_user).where(app_user.c.id == u["id"]).values(failed_logins=0, locked_until=None))
                tok = self._start(conn, u["user_id"], ip, agent)
        if fails >= MAX_FAILS:
            raise Locked("Too many wrong passwords. Try again in %d minutes, or ask an admin to reset it." % LOCK_MINUTES,
                         {"reason": "locked", "minutes": LOCK_MINUTES})
        if fails:
            left = MAX_FAILS - fails
            raise Unauthenticated(wrong.message + (" %d more tr%s before it locks." % (left, "y" if left == 1 else "ies") if left <= 2 else ""),
                                  {"reason": "wrong"})
        return {"state": "ok", "display_name": u["display_name"]}, tok

    def set_password(self, body: dict, ip: str | None, agent: str | None) -> tuple[dict, str]:
        """First sign-in, or after an admin cleared it: choose a password, and be signed in."""
        self._off()
        login, password = clean_login(body.get("login")), body.get("password") or ""
        if password != (body.get("confirm") or ""):
            raise ValidationFailed("The two passwords are different.", [field_error("confirm", "Type the same password twice")])
        with self.db.begin() as conn:
            u = self._find(conn, login) if login else None
            if not u or not u["active"]:
                raise Unauthenticated("That login name isn't known here.", {"reason": "wrong"})
            if u["password_hash"]:
                raise Conflict("This login already has a password. Sign in with it, or ask an admin to reset it.")
            bad = password_problems(password, u["login_name"] or "", u["user_id"])
            if bad:
                raise ValidationFailed("The password doesn't meet the rules.", [field_error("password", _missing(bad))])
            now = utcnow()
            conn.execute(update(app_user).where(app_user.c.id == u["id"]).values(
                password_hash=hash_password(password), password_set_at=now, failed_logins=0, locked_until=None))
            audit.write(conn, actor=u["user_id"], entity_type="user", entity_id=u["user_id"], action="password_set", reason="First sign-in")
            tok = self._start(conn, u["user_id"], ip, agent)
        return {"state": "ok", "display_name": u["display_name"]}, tok

    def change_password(self, p: Principal, body: dict) -> dict:
        self._off()
        with self.db.begin() as conn:
            u = conn.execute(select(app_user).where(func.lower(app_user.c.user_id) == p.user_id.lower())).mappings().first()
            if not u:
                raise NotFound("User not found.")
            if not check_password(body.get("current") or "", u["password_hash"]):
                raise ValidationFailed("Your current password is wrong.", [field_error("current", "Not your current password")])
            new = body.get("password") or ""
            if new != (body.get("confirm") or ""):
                raise ValidationFailed("The two passwords are different.", [field_error("confirm", "Type the same password twice")])
            bad = password_problems(new, u["login_name"] or "", u["user_id"])
            if bad:
                raise ValidationFailed("The password doesn't meet the rules.", [field_error("password", _missing(bad))])
            conn.execute(update(app_user).where(app_user.c.id == u["id"]).values(password_hash=hash_password(new), password_set_at=utcnow()))
            audit.write(conn, actor=p.user_id, entity_type="user", entity_id=u["user_id"], action="password_changed")
        return {"ok": True}

    def logout(self, headers) -> None:
        tok = token_of(headers)
        if tok:
            with self.db.begin() as conn:
                conn.execute(delete(user_session).where(user_session.c.token_hash == _digest(tok)))
            with self._lock:
                self._seen.pop(_digest(tok), None)

    def _start(self, conn, user_id: str, ip, agent) -> str:
        now, tok = utcnow(), secrets.token_urlsafe(32)
        uid = user_id.lower()
        # Tidy up: this person's ended sessions, and anyone's that ended over a day ago.
        conn.execute(delete(user_session).where(or_(user_session.c.expires_at < now - timedelta(days=1),
                                                    (user_session.c.user_id == uid) & (user_session.c.expires_at < now))))
        conn.execute(user_session.insert().values(token_hash=_digest(tok), user_id=uid, created_at=now,
                                                  expires_at=now + timedelta(hours=self.settings.auth.session_hours),
                                                  last_seen_at=now, ip=(ip or "")[:64] or None, user_agent=(agent or "")[:300] or None))
        from app.services.usage import Usage
        Usage.signed_in(conn, uid)                         # Administration > Usage: last sign-in
        return tok

    # ── admin ───────────────────────────────────────────────────────

    def reset(self, p: Principal, user_pk: int) -> dict:
        """Clear someone's password: they choose a new one at their next sign-in. Signs them out everywhere.
        Who may is checked first by UserService.guard (Admins, or a stream admin for their streams' people)."""
        with self.db.begin() as conn:
            u = conn.execute(select(app_user).where(app_user.c.id == user_pk)).mappings().first()
            if not u:
                raise NotFound("User not found.")
            conn.execute(update(app_user).where(app_user.c.id == user_pk).values(password_hash=None, password_set_at=None,
                                                                                 failed_logins=0, locked_until=None))
            conn.execute(delete(user_session).where(user_session.c.user_id == u["user_id"].lower()))
            audit.write(conn, actor=p.user_id, entity_type="user", entity_id=u["user_id"], action="password_reset",
                        reason="Cleared by an admin; set again at next sign-in")
        self.forget()
        return {"ok": True, "login": u["login_name"]}

    def sign_out_user(self, conn, user_id: str) -> None:
        conn.execute(delete(user_session).where(user_session.c.user_id == user_id.lower()))
        self.forget()

    def fill_logins(self, conn) -> None:
        """People added without a login name (by a stream, crew or SWCI screen) get one."""
        missing = conn.execute(select(app_user.c.id, app_user.c.user_id).where(app_user.c.login_name.is_(None)).order_by(app_user.c.id)).all()
        if not missing:
            return
        taken = {r[0] for r in conn.execute(select(app_user.c.login_name).where(app_user.c.login_name.isnot(None)))}
        for pk, uid in missing:
            name = suggest_login(uid, taken)
            taken.add(name)
            conn.execute(update(app_user).where(app_user.c.id == pk).values(login_name=name))
