"""Give somebody access to a stream or a SWCI in one step, adding them to Lego if they are new.

Who may: for a stream the rules of TeamService (admins, its leads); for a SWCI
admins and the leads of its stream. A new person gets the access level that
goes with the role, never more. An existing person's level is not changed here.
"""
from __future__ import annotations

from sqlalchemy import func, insert, select

from app.core.context import utcnow
from app.core.errors import LegoError, Forbidden, NotFound, ValidationFailed, field_error
from app.db.tables import app_user, application, swci_lead, team
from app.security.permissions import ROLE_LABELS
from app.security.principal import Principal
from app.services import audit, streams
from app.services.meta_service import invalidate_lookups
from app.services.user_service import EMAIL_RE, USER_ID_RE

# what was chosen -> (role in the stream, access level of a new person)
STREAM = {"stream_lead": ("stream_lead", "user"), "risk_lead": ("risk_lead", "user"), "risk_team": ("member", "risk_member"), "member": ("member", "user")}
SWCI = ("lead", "delegate")
MAX_BULK = 1000


class Access:
    def __init__(self, db, teams, prio, users):
        self.db, self.teams, self.prio, self.users = db, teams, prio, users

    def _person(self, conn, p: Principal, body: dict, level: str, why: str) -> tuple[str, str, bool]:
        """(login, access level, is new). Adds the person if nobody has that login."""
        uid = (body.get("user_id") or "").strip().lower()
        if not USER_ID_RE.match(uid):
            raise ValidationFailed("Choose a person.", [field_error("user_id", "Choose a person, or type their login")])
        u = conn.execute(select(app_user.c.role, app_user.c.active).where(func.lower(app_user.c.user_id) == uid)).first()
        if u:
            if not u[1]:
                raise ValidationFailed("That person is deactivated.", [field_error("user_id", "Deactivated: an admin can reactivate them under Users & access")])
            return uid, u[0], False
        name, email = (body.get("display_name") or "").strip()[:200], (body.get("email") or "").strip() or None
        errs = [] if name else [field_error("display_name", "New to Lego: give their name")]
        if email and not EMAIL_RE.match(email):
            errs.append(field_error("email", "Not a valid email address"))
        if errs:
            raise ValidationFailed("Please fix the highlighted fields.", errs)
        now = utcnow()
        conn.execute(insert(app_user).values(user_id=uid, display_name=name, email=email, role=level, active=True, created_at=now, created_by=p.user_id,
                                             updated_at=now, updated_by=p.user_id, version=1))
        audit.write(conn, actor=p.user_id, entity_type="user", entity_id=uid, action="created",
                    changes=[{"field": k, "old": None, "new": v} for k, v in (("display_name", name), ("email", email), ("role", level)) if v], reason=why)
        return uid, level, True

    def _done(self, uid: str, new: bool, level: str) -> dict:
        self.users._forget_users()
        invalidate_lookups()
        return {"user_id": uid, "created": new, "level": level, "level_label": ROLE_LABELS.get(level, level)}

    def stream(self, p: Principal, tid: int, body: dict) -> dict:
        if body.get("role") not in STREAM:
            raise ValidationFailed("Choose what they may do.", [field_error("role", "stream_lead, risk_lead, risk_team or member")])
        role, level = STREAM[body["role"]]
        with self.db.begin() as conn:
            t = conn.execute(select(team.c.name, team.c.active).where(team.c.id == tid)).first()
            if not t or not streams.sees_stream(conn, p, tid):
                raise NotFound("Stream not found.")
            uid = (body.get("user_id") or "").strip().lower()
            rank = ("member", "risk_lead", "stream_lead", "stream_admin")
            was = self.teams._role_of(conn, tid, uid)
            if not (was in rank and rank.index(was) >= rank.index(role)):
                self.teams._check_manage(conn, p, tid, role, was)     # before anybody is added
            if not t[1]:
                raise ValidationFailed("That stream is inactive.", [field_error("role", "Reactivate the stream first")])
            uid, has, new = self._person(conn, p, body, level, "Access to the stream %s" % t[0])
            if body["role"] == "risk_team" and has != "risk_member":
                raise ValidationFailed("Their access level is %s." % ROLE_LABELS.get(has, has), [field_error(
                    "role", "Their access level is %s. An admin can change it to Risk team under Users & access" % ROLE_LABELS.get(has, has))])
            was = self.teams._role_of(conn, tid, uid)
            more = was in rank and rank.index(was) >= rank.index(role)      # giving access never takes any away
            if not more:
                self.teams._add(conn, p, tid, uid, role)
        return dict(self._done(uid, new, has), already=more)

    def swci(self, p: Principal, app_id: int, body: dict) -> dict:
        if body.get("role") not in SWCI:
            raise ValidationFailed("Choose what they may do.", [field_error("role", "lead or delegate")])
        with self.db.begin() as conn:
            a = conn.execute(select(application).where(application.c.id == app_id)).mappings().first()
            if not a or not streams.sees_app(conn, p, app_id):
                raise NotFound("SWCI not found.")
            if not (p.can("admin.users") or (a["stream_id"] is not None and a["stream_id"] in streams.led(conn, p))):
                raise Forbidden("Only admins and the leads of this SWCI's stream can give access to it.")
            uid, has, new = self._person(conn, p, body, "swci_lead", "Access to %s" % a["swci"])
            rows = conn.execute(select(swci_lead.c.user_id, swci_lead.c.is_default).where(swci_lead.c.application_id == app_id)).all()
            lead = next((u for u, d in rows if d), None)
            dels = [u for u, d in rows if not d]
            if body["role"] == "lead" or not lead:          # the first person is the lead; a replaced lead stays on as delegate
                lead, dels = uid, [u for u in dels + ([lead] if lead else []) if u != uid]
            elif uid == lead:
                raise ValidationFailed("They lead this SWCI already.", [field_error("role", "They lead it. Make somebody else the lead first")])
            elif uid not in dels:
                dels.append(uid)
            same = lead == uid and (uid, True) in [(u, bool(d)) for u, d in rows] or (lead != uid and (uid, False) in [(u, bool(d)) for u, d in rows])
            self.prio._save(conn, p, a, {"lead": lead, "delegates": dels})
        return dict(self._done(uid, new, has), role="lead" if lead == uid else "delegate", already=same)

    def bulk(self, p: Principal, body: dict) -> dict:
        """Several people on several streams or SWCIs. Each is given or refused on its own, and says why."""
        kind, ids = body.get("kind"), list(dict.fromkeys(body.get("ids") or []))
        people = list({(x.get("user_id") or "").strip().lower(): x for x in body.get("people") or []}.values())
        give = {"stream": self.stream, "swci": self.swci}.get(kind)
        if not give:
            raise ValidationFailed("Choose streams or SWCIs.", [field_error("kind", "stream or swci")])
        if body.get("role") not in (STREAM if kind == "stream" else SWCI):
            raise ValidationFailed("Choose what they may do.", [field_error("role", "unknown")])
        if not ids or not people or len(ids) * len(people) > MAX_BULK:
            raise ValidationFailed("Choose people and where they get access.", [field_error("ids" if not ids else "people", "Choose 1 to %d combinations" % MAX_BULK)])
        if kind == "swci" and body["role"] == "lead" and len(people) > 1:
            raise ValidationFailed("A SWCI has one lead.", [field_error("role", "Choose one person to be the lead, or make them delegates")])
        out, n, created = [], {"given": 0, "already": 0, "refused": 0}, set()
        for x in people:
            for i in ids:
                try:
                    r = give(p, i, dict(x, role=body["role"]))
                    if r["created"]:
                        created.add(r["user_id"])
                    n["already" if r["already"] else "given"] += 1
                except LegoError as e:
                    n["refused"] += 1
                    why = next((d["message"] for d in (e.details if isinstance(e.details, list) else []) if isinstance(d, dict) and d.get("message")), None)
                    out.append({"user_id": x.get("user_id"), "id": i, "error": why or e.message})
        return dict(n, created=sorted(created), errors=out)
