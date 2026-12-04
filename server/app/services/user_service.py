"""Users & access.

Identity (who) comes from the auth layer: the dev user, or the X-User header
set by a trusted SSO gateway. Authorisation (what) comes from app_user +
role_permission. Admins always hold every permission; the User role holds
the set an admin configured.
"""
from __future__ import annotations

import re
import threading
import time
from datetime import timedelta

from sqlalchemy import delete, func, insert, select, true, update
from sqlalchemy.exc import IntegrityError

from app.core.context import utcnow
from app.core.errors import Conflict, Forbidden, NotFound, Unauthenticated, ValidationFailed, field_error
from app.core.settings import Settings
from app.db.engine import Database
from app.db.tables import app_user, application, role_permission, swci_lead, team, team_member
from app.security.permissions import (
    ADMIN_ONLY, ALL_PERMISSIONS, CATALOG, DEFAULT_RISK_MEMBER_PERMISSIONS, DEFAULT_USER_PERMISSIONS,
    ROLE_ADMIN, ROLE_LABELS, ROLE_RISK_MEMBER, ROLE_SWCI, ROLE_USER, ROLES,
)
from app.security.principal import Principal
from app.services import audit, streams

USER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@\-\\]{1,127}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _iso(v):
    return v.isoformat() + "Z" if v else None


def _out(r) -> dict:
    return {"id": r["id"], "user_id": r["user_id"], "display_name": r["display_name"], "email": r["email"],
            "role": r["role"], "active": bool(r["active"]), "last_seen_at": _iso(r["last_seen_at"]),
            "created_at": _iso(r["created_at"]), "created_by": r["created_by"],
            "updated_at": _iso(r["updated_at"]), "updated_by": r["updated_by"], "version": r["version"]}


class UserService:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings
        self._lock = threading.Lock()
        self._perm_cache: tuple[float, frozenset] | None = None
        # user_id -> (cached_at, row). Resolving identity is on every request;
        # most requests now need no database round trip at all.
        self._user_cache: dict[str, tuple[float, dict]] = {}

    # ── permissions of the User role (cached briefly) ─────────────────

    def user_role_permissions(self) -> frozenset:
        with self._lock:
            if self._perm_cache and time.monotonic() - self._perm_cache[0] < 15:
                return self._perm_cache[1]
        with self.db.read() as conn:
            perms = frozenset(r[0] for r in conn.execute(
                select(role_permission.c.permission).where(role_permission.c.role == ROLE_USER)))
        with self._lock:
            self._perm_cache = (time.monotonic(), perms)
        return perms

    def _perms_for(self, roles: list[str]) -> frozenset:
        perms: set[str] = set()
        for r in roles:
            if r == ROLE_ADMIN:
                return ALL_PERMISSIONS
            if r == ROLE_USER:
                perms |= self.user_role_permissions()
            elif r == ROLE_SWCI:
                pass  # allow-list only; no catalogue permissions
            elif r == ROLE_RISK_MEMBER:
                perms |= set(DEFAULT_RISK_MEMBER_PERMISSIONS)
            else:  # legacy roles, core/settings.py (dev impersonation / tests)
                perms |= set(self.settings.roles.get(r, []))
        return frozenset(perms)

    # ── request -> Principal ──────────────────────────────────────────

    def resolve(self, headers) -> Principal:
        a = self.settings.auth
        if a.mode == "dev":
            uid = headers.get("x-user") or a.dev_user
            roles_h = headers.get("x-roles")
            if roles_h:  # local impersonation to exercise RBAC; never honoured in header/entra modes
                roles = [r.strip() for r in roles_h.split(",") if r.strip()]
                return Principal(uid, headers.get("x-user-name") or uid, tuple(roles), self._perms_for(roles))
        elif a.mode == "header":
            uid = headers.get("x-user")
            if not uid:
                raise Unauthenticated("No authenticated user on the request.")
            # Development leaves this admin behind in the database; a real sign-in must never become it.
            if uid.strip().lower() == a.dev_user.lower() and not a.dev_user_anywhere:
                raise Forbidden("%s only exists on a development machine. Sign in as yourself." % uid, {"reason": "not_registered", "user_id": uid})
        elif a.mode == "entra":
            raise Unauthenticated("Entra ID authentication is not configured on this server yet.")
        else:
            raise Unauthenticated("Unknown auth mode '%s'." % a.mode)

        row = self._cached_user(uid.strip().lower(), headers)
        if not row:
            raise Forbidden("You don't have access to Lego yet (%s). Ask an administrator to add you." % uid,
                            {"reason": "not_registered", "user_id": uid})
        if not row["active"]:
            raise Forbidden("Your Lego account (%s) is deactivated. Ask an administrator." % uid,
                            {"reason": "deactivated", "user_id": uid})
        return Principal(row["user_id"], row["display_name"], (row["role"],), self._perms_for([row["role"]]))

    def _cached_user(self, key: str, headers):
        now = time.monotonic()
        with self._lock:
            hit = self._user_cache.get(key)
        if hit and now - hit[0] < 30:
            return hit[1]
        row = self._load_or_bootstrap(key, headers)
        if row:
            with self._lock:
                self._user_cache[key] = (now, row)
        return row

    def _forget_users(self) -> None:
        with self._lock:
            self._user_cache.clear()

    def _load_or_bootstrap(self, key: str, headers):
        with self.db.read() as conn:
            row = conn.execute(select(app_user).where(func.lower(app_user.c.user_id) == key)).mappings().first()
        now = utcnow()
        needs_write = (not row and key in {b.strip().lower() for b in self.settings.auth.bootstrap_admins}) or \
            (row and row["active"] and (not row["last_seen_at"] or now - row["last_seen_at"] > timedelta(minutes=5)))
        if not needs_write:
            return dict(row) if row else None
        with self.db.begin() as conn:
            if not row and key in {b.strip().lower() for b in self.settings.auth.bootstrap_admins}:
                a = self.settings.auth
                name = headers.get("x-user-name") or (a.dev_user_name if key == a.dev_user.lower() else key)
                try:
                    conn.execute(insert(app_user).values(
                        user_id=key, display_name=name, role=ROLE_ADMIN, active=True, last_seen_at=now,
                        created_at=now, created_by="system", updated_at=now, updated_by="system", version=1))
                except IntegrityError:
                    pass
                row = conn.execute(select(app_user).where(func.lower(app_user.c.user_id) == key)).mappings().first()
            elif row and row["active"] and (not row["last_seen_at"] or now - row["last_seen_at"] > timedelta(minutes=5)):
                conn.execute(update(app_user).where(app_user.c.id == row["id"]).values(last_seen_at=now))
            return dict(row) if row else None

    # ── directory (any signed-in user) ─────────────────────────────────

    def directory(self) -> list[dict]:
        with self.db.read() as conn:
            return [{"user_id": r[0], "display_name": r[1]} for r in conn.execute(
                select(app_user.c.user_id, app_user.c.display_name).where(app_user.c.active == True)  # noqa: E712
                .order_by(app_user.c.display_name))]

    @staticmethod
    def _people_of(conn, stream_id: int) -> set[str]:
        """Everyone who works in a stream: its members and the SWCI leads of its applications."""
        return {u.lower() for (u,) in conn.execute(select(team_member.c.user_id).where(team_member.c.team_id == stream_id).union(
            select(swci_lead.c.user_id).select_from(swci_lead.join(application, application.c.id == swci_lead.c.application_id))
            .where(application.c.stream_id == stream_id)))}

    def view_as(self, p: Principal | None = None) -> list[dict] | None:
        """People to try Lego as, for the header switch. Only with dev sign-in, where X-User is honoured anyway.

        With a stream chosen in the header, only that stream's people, plus the caller (so the switch still shows who they
        are) and the usual dev user (the way back)."""
        a = self.settings.auth
        if a.mode != "dev":
            return None
        with self.db.read() as conn:
            lead = {u.lower(): r for u, r in conn.execute(select(team_member.c.user_id, team_member.c.role).where(
                team_member.c.role.in_(["risk_lead", "stream_lead"])))}
            rows = conn.execute(select(app_user.c.user_id, app_user.c.display_name, app_user.c.role).where(
                app_user.c.active == True)).all()  # noqa: E712
            names = dict(conn.execute(select(team.c.id, team.c.name).where(team.c.active == True)).all())  # noqa: E712
            sits: dict[str, set] = {}
            for u, t in conn.execute(select(team_member.c.user_id, team_member.c.team_id)).all() + conn.execute(
                    select(swci_lead.c.user_id, application.c.stream_id).select_from(
                        swci_lead.join(application, application.c.id == swci_lead.c.application_id))).all():
                if t in names:
                    sits.setdefault(u.lower(), set()).add(names[t])
            # Only a stream they may look at; anything else is ignored, as everywhere else.
            only = self._people_of(conn, p.stream) if p is not None and p.stream is not None and p.stream in streams.ids(conn, p) else None
        if only is not None:
            only |= {p.user_id.lower(), a.dev_user.lower()}      # who is looking, and the way back to your own view
            rows = [x for x in rows if x[0].lower() in only]
        order = {"admin": 0, "risk_lead": 1, "stream_lead": 2, "risk_member": 3, "swci_lead": 4}
        out = [{"user_id": u, "display_name": n, "role": lead.get(u.lower(), r) if r == "user" else r,
                "is_default": u.lower() == a.dev_user.lower(),
                "streams": [] if r == "admin" else sorted(sits.get(u.lower(), ()))} for u, n, r in rows]
        return sorted(out, key=lambda x: (not x["is_default"], order.get(x["role"], 9), x["display_name"]))

    def risk_members(self, p: Principal, stream_id: int | None = None) -> list[dict]:
        """Active Risk team people for initiative assignee pickers: of one stream, or of the caller's."""
        with self.db.read() as conn:
            seats: dict[str, list] = {}
            for u, t in conn.execute(select(team_member.c.user_id, team_member.c.team_id)):
                seats.setdefault(u.lower(), []).append(t)
            want = None if streams.everything(p) else streams.ids(conn, p)
            if stream_id:
                want = {stream_id} if want is None else {stream_id} & want
            return [x for x in (dict(x, streams=seats.get(x["user_id"].lower(), [])) for x in [{"user_id": r[0], "display_name": r[1]} for r in conn.execute(
                select(app_user.c.user_id, app_user.c.display_name).where(
                    app_user.c.active == True, app_user.c.role == ROLE_RISK_MEMBER)  # noqa: E712
                .order_by(app_user.c.display_name))]) if want is None or want & set(x["streams"])]

    # ── admin: users ──────────────────────────────────────────────────

    def list(self, p: Principal) -> list[dict]:
        p.require("admin.users")
        with self.db.read() as conn:
            # With a stream chosen in the header, only the people who work in it.
            only = self._people_of(conn, p.stream) if p.stream is not None else None
            # Each person's stream roles, so Users & access shows the whole picture.
            streams: dict[str, list] = {}
            order = {"stream_lead": 0, "risk_lead": 1, "member": 2}
            for r in conn.execute(select(team_member.c.user_id, team_member.c.role, team.c.id, team.c.name, team.c.color)
                                  .select_from(team_member.join(team, team.c.id == team_member.c.team_id))
                                  .where(team.c.active == True)).mappings():  # noqa: E712
                streams.setdefault(r["user_id"].lower(), []).append(
                    {"id": r["id"], "name": r["name"], "color": r["color"], "role": r["role"]})
            out = []
            for r in conn.execute(select(app_user).order_by(app_user.c.display_name)).mappings():
                if only is not None and r["user_id"].lower() not in only:
                    continue
                d = _out(r)
                d["streams"] = sorted(streams.get(r["user_id"].lower(), []), key=lambda x: (order.get(x["role"], 3), x["name"]))
                out.append(d)
            return out

    def _validate(self, payload: dict, creating: bool) -> dict:
        errs, vals = [], {}
        if creating:
            uid = (payload.get("user_id") or "").strip().lower()
            if not USER_ID_RE.match(uid):
                errs.append(field_error("user_id", "Use the person's login (letters, digits, . _ - @)"))
            vals["user_id"] = uid
        if creating or "display_name" in payload:
            name = (payload.get("display_name") or "").strip() or (vals.get("user_id") if creating else "")
            if not name:
                errs.append(field_error("display_name", "Name is required"))
            vals["display_name"] = name[:200]
        if "email" in payload:
            email = (payload.get("email") or "").strip() or None
            if email and not EMAIL_RE.match(email):
                errs.append(field_error("email", "Not a valid email address"))
            vals["email"] = email
        if creating or "role" in payload:
            role = payload.get("role") or ROLE_USER
            if role not in ROLES:
                errs.append(field_error("role", "Choose Admin, User, SWCI lead or Risk team"))
            vals["role"] = role
        if "active" in payload:
            vals["active"] = bool(payload["active"])
        if errs:
            raise ValidationFailed("Please fix the highlighted fields.", errs)
        return vals

    def create(self, p: Principal, payload: dict) -> dict:
        p.require("admin.users")
        self._forget_users()
        vals = self._validate(payload, True)
        now = utcnow()
        with self.db.begin() as conn:
            if conn.execute(select(app_user.c.id).where(func.lower(app_user.c.user_id) == vals["user_id"])).first():
                raise Conflict("%s already has access." % vals["user_id"])
            pk = conn.execute(insert(app_user).values(
                **vals, active=True, created_at=now, created_by=p.user_id, updated_at=now, updated_by=p.user_id,
                version=1)).inserted_primary_key[0]
            audit.write(conn, actor=p.user_id, entity_type="user", entity_id=vals["user_id"], action="created",
                        changes=[{"field": k, "old": None, "new": v} for k, v in vals.items()])
            return _out(conn.execute(select(app_user).where(app_user.c.id == pk)).mappings().one())

    def _active_admins(self, conn, excluding: int | None = None) -> int:
        q = select(func.count()).select_from(app_user).where(app_user.c.role == ROLE_ADMIN,
                                                             app_user.c.active == True)  # noqa: E712
        if excluding is not None:
            q = q.where(app_user.c.id != excluding)
        return conn.execute(q).scalar()

    def update(self, p: Principal, user_pk: int, payload: dict) -> dict:
        p.require("admin.users")
        self._forget_users()
        vals = self._validate(payload, False)
        with self.db.begin() as conn:
            cur = conn.execute(select(app_user).where(app_user.c.id == user_pk)).mappings().first()
            if not cur:
                raise NotFound("User not found.")
            if vals.get("role") in (ROLE_SWCI, ROLE_RISK_MEMBER) and vals["role"] != cur["role"]:
                names = [r[0] for r in conn.execute(select(team.c.name).select_from(
                    team_member.join(team, team.c.id == team_member.c.team_id)).where(
                    team_member.c.user_id == cur["user_id"].lower(), true() if vals["role"] == ROLE_SWCI else team_member.c.role != "member"))]
                if names:
                    label = ROLE_LABELS.get(vals["role"], vals["role"])
                    raise Conflict(("%s is in %s. Remove them from the stream first; a %s is not a stream member." if vals["role"] == ROLE_SWCI else
                                    "%s leads %s. Make them a member there first; %s people are members of a stream.")
                                   % (cur["display_name"], ", ".join(names), label))
            losing_admin = vals.get("role", cur["role"]) != ROLE_ADMIN or vals.get("active", True) is False
            if cur["role"] == ROLE_ADMIN and cur["active"] and losing_admin:
                if cur["user_id"].lower() == p.user_id.lower():
                    raise Conflict("You can't remove your own admin access. Ask another admin.")
                if not self._active_admins(conn, excluding=user_pk):
                    raise Conflict("Lego needs at least one active admin.")
            changes = audit.diff(dict(cur), vals, vals.keys())
            if not changes:
                return _out(cur)
            stmt = update(app_user).where(app_user.c.id == user_pk)
            if payload.get("version") is not None:
                stmt = stmt.where(app_user.c.version == int(payload["version"]))
            res = conn.execute(stmt.values(**vals, updated_at=utcnow(), updated_by=p.user_id, version=cur["version"] + 1))
            if not res.rowcount:
                raise Conflict("This user was changed by someone else. Reload and try again.")
            fields = [c["field"] for c in changes]
            action = ("role_changed" if "role" in fields else "deactivated" if vals.get("active") is False
                      else "activated" if vals.get("active") is True else "updated")
            audit.write(conn, actor=p.user_id, entity_type="user", entity_id=cur["user_id"], action=action, changes=changes)
            return _out(conn.execute(select(app_user).where(app_user.c.id == user_pk)).mappings().one())

    def delete(self, p: Principal, user_pk: int) -> None:
        p.require("admin.users")
        self._forget_users()
        with self.db.begin() as conn:
            cur = conn.execute(select(app_user).where(app_user.c.id == user_pk)).mappings().first()
            if not cur:
                raise NotFound("User not found.")
            if cur["user_id"].lower() == p.user_id.lower():
                raise Conflict("You can't delete yourself.")
            if cur["role"] == ROLE_ADMIN and cur["active"] and not self._active_admins(conn, excluding=user_pk):
                raise Conflict("Lego needs at least one active admin.")
            conn.execute(delete(app_user).where(app_user.c.id == user_pk))
            audit.write(conn, actor=p.user_id, entity_type="user", entity_id=cur["user_id"], action="deleted")

    # ── admin: role permissions ───────────────────────────────────────

    def roles(self, p: Principal) -> dict:
        p.require("admin.users")
        user_perms = self.user_role_permissions()
        with self.db.read() as conn:
            counts = dict(conn.execute(select(app_user.c.role, func.count()).where(app_user.c.active == True)  # noqa: E712
                                       .group_by(app_user.c.role)).all())
        return {
            "catalog": [{"key": k, "group": g, "label": l, "description": d, "admin_only": k in ADMIN_ONLY}
                        for k, (g, l, d) in CATALOG.items()],
            "roles": [
                {"key": ROLE_ADMIN, "label": ROLE_LABELS[ROLE_ADMIN], "locked": True, "users": counts.get(ROLE_ADMIN, 0),
                 "description": "Full control and every stream: creates streams, appoints stream leads, configuration, users and permissions.",
                 "permissions": sorted(ALL_PERMISSIONS)},
                {"key": ROLE_USER, "label": ROLE_LABELS[ROLE_USER], "locked": False, "users": counts.get(ROLE_USER, 0),
                 "description": "Works inside their streams (as stream lead, risk lead or member) and on risks they are named on. Admins choose what Users may do.",
                 "permissions": sorted(user_perms), "defaults": list(DEFAULT_USER_PERMISSIONS)},
                {"key": ROLE_SWCI, "label": ROLE_LABELS[ROLE_SWCI], "locked": True, "users": counts.get(ROLE_SWCI, 0),
                 "description": "Sees only My work: what the risk team prioritised for their SWCIs. Reports progress; nothing else.",
                 "permissions": []},
                {"key": ROLE_RISK_MEMBER, "label": ROLE_LABELS[ROLE_RISK_MEMBER], "locked": True,
                 "users": counts.get(ROLE_RISK_MEMBER, 0),
                 "description": "Same view as a risk lead, in the streams they are a member of. Drives only initiatives assigned to them; risk leads assign those initiatives.",
                 "permissions": sorted(DEFAULT_RISK_MEMBER_PERMISSIONS)},
            ],
            # Roles inside a stream (fixed powers; assigned per stream, on top of Admin/User).
            "stream_roles": [
                {"key": "stream_lead", "label": "Stream lead",
                 "description": "Overview of the whole stream; adds and removes risk leads and members; can approve acceptances in it."},
                {"key": "risk_lead", "label": "Risk lead",
                 "description": "Runs the stream day to day; adds and removes members; first choice to approve acceptances."},
                {"key": "member", "label": "Member",
                 "description": "Sees and works every risk in the stream; can propose acceptances for a lead to approve."},
            ],
        }

    def set_user_permissions(self, p: Principal, perms: list[str]) -> dict:
        p.require("admin.users")
        perms = sorted(set(perms))
        bad = [x for x in perms if x not in CATALOG or x in ADMIN_ONLY]
        if bad:
            raise ValidationFailed("Invalid permissions.",
                                   [field_error("permissions", "unknown or admin-only: %s" % ", ".join(bad))])
        old = sorted(self.user_role_permissions())
        with self.db.begin() as conn:
            conn.execute(delete(role_permission).where(role_permission.c.role == ROLE_USER))
            if perms:
                conn.execute(insert(role_permission), [{"role": ROLE_USER, "permission": x} for x in perms])
            audit.write(conn, actor=p.user_id, entity_type="role", entity_id=ROLE_USER, action="permissions_changed",
                        changes=[{"field": "permissions", "old": old, "new": perms}])
        with self._lock:
            self._perm_cache = None
        return self.roles(p)
