"""Teams: work queues that risks are assigned to.

- Admins (admin.users) create teams and manage members and leads.
- Everyone can list active teams (pickers) and see which teams they belong to.
- Risk visibility: members of a team see the risks assigned to it, even
  without the "see all risks" permission (see risk_query.scope_condition).
"""
from __future__ import annotations

import re

from sqlalchemy import case, delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from app.core.context import utcnow
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed, field_error
from app.db.engine import Database
from app.db.tables import app_user, application, initiative, risk, team, team_member
from app.security import roles as levels
from app.security.principal import Principal
from app.services import audit, streams
from app.services.meta_service import invalidate_lookups

CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{1,59}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# stream_admin is stored as role stream_lead + team_member.stream_admin, so every stream-lead power carries over.
STREAM_ROLES = ("stream_admin", "stream_lead", "risk_lead", "member")
ROLE_LABELS = {"stream_admin": "Stream admin", "stream_lead": "Stream lead", "risk_lead": "Risk lead", "member": "Member"}



def _iso(v):
    return v.isoformat() + "Z" if v else None


class TeamService:
    def __init__(self, db: Database):
        self.db = db

    # ── reads ────────────────────────────────────────────────────────

    def _teams(self, conn, include_inactive: bool) -> list[dict]:
        q = select(team).order_by(team.c.name)
        if not include_inactive:
            q = q.where(team.c.active == True)  # noqa: E712
        teams = [dict(r) for r in conn.execute(q).mappings()]
        members: dict[int, list] = {t["id"]: [] for t in teams}
        if teams:
            rows = conn.execute(
                select(team_member.c.team_id, team_member.c.user_id, team_member.c.role, team_member.c.stream_admin, app_user.c.display_name, app_user.c.role.label("level"))
                .select_from(team_member.outerjoin(app_user, func.lower(app_user.c.user_id) == func.lower(team_member.c.user_id)))
                .where(team_member.c.team_id.in_(list(members)))
                .order_by(case((team_member.c.stream_admin == True, 0), (team_member.c.role == "stream_lead", 1), (team_member.c.role == "risk_lead", 2), else_=3),  # noqa: E712
                          app_user.c.display_name)).mappings()
            for m in rows:
                members[m["team_id"]].append({"user_id": m["user_id"], "role": m["role"], "admin": bool(m["stream_admin"]),
                                              "display_name": m["display_name"] or m["user_id"], "level": m["level"]})
        counts = dict(conn.execute(select(risk.c.assigned_team_id, func.count()).where(
            risk.c.assigned_team_id.isnot(None), risk.c.archived_at.is_(None))
                                   .group_by(risk.c.assigned_team_id)).all())
        apps = dict(conn.execute(select(application.c.stream_id, func.count()).where(
            application.c.stream_id.isnot(None)).group_by(application.c.stream_id)).all())
        inis = dict(conn.execute(select(initiative.c.stream_id, func.count()).where(
            initiative.c.stream_id.isnot(None), initiative.c.archived_at.is_(None)).group_by(initiative.c.stream_id)).all())
        out = []
        for t in teams:
            out.append({"id": t["id"], "code": t["code"], "name": t["name"], "description": t["description"],
                        "email": t["email"], "color": t["color"], "active": bool(t["active"]),
                        "members": members[t["id"]], "risk_count": int(counts.get(t["id"], 0)),
                        "swci_count": int(apps.get(t["id"], 0)), "initiative_count": int(inis.get(t["id"], 0)),
                        "updated_at": _iso(t["updated_at"]), "updated_by": t["updated_by"], "version": t["version"]})
        return out

    def directory(self, p: Principal) -> dict:
        """Active teams for pickers, plus the ids of the caller's teams."""
        with self.db.read() as conn:
            mine = [r[0] for r in conn.execute(select(team_member.c.team_id).where(
                func.lower(team_member.c.user_id) == p.user_id.lower()))]
            own = None if streams.everything(p) else streams.ids(conn, p)
            return {"items": [t for t in self._teams(conn, include_inactive=False) if own is None or t["id"] in own], "mine": mine}

    def list(self, p: Principal) -> list[dict]:
        p.require("admin.users")
        with self.db.read() as conn:
            return self._teams(conn, include_inactive=True)

    # ── writes (admin) ───────────────────────────────────────────────

    def _clean(self, payload: dict, creating: bool) -> dict:
        errs, vals = [], {}
        if creating:
            code = (payload.get("code") or re.sub(r"[^a-z0-9]+", "-", (payload.get("name") or "").lower()).strip("-"))[:60]
            if not CODE_RE.match(code):
                errs.append(field_error("code", "lowercase letters, digits, - or _"))
            vals["code"] = code
        if creating or "name" in payload:
            name = (payload.get("name") or "").strip()
            if not name:
                errs.append(field_error("name", "Team name is required"))
            vals["name"] = name[:160]
        for k in ("description", "email", "color"):
            if k in payload:
                v = (payload.get(k) or "").strip() or None
                vals[k] = v
        if vals.get("email") and not EMAIL_RE.match(vals["email"]):
            errs.append(field_error("email", "Not a valid email address"))
        if vals.get("color") and not COLOR_RE.match(vals["color"]):
            errs.append(field_error("color", "Use a hex colour like #e60000"))
        if "active" in payload:
            vals["active"] = bool(payload["active"])
        if errs:
            raise ValidationFailed("Please fix the highlighted fields.", errs)
        return vals

    def create(self, p: Principal, payload: dict) -> dict:
        p.require("admin.users")
        vals = self._clean(payload, True)
        now = utcnow()
        with self.db.begin() as conn:
            if conn.execute(select(team.c.id).where(team.c.code == vals["code"])).first():
                raise Conflict("A team with code '%s' already exists." % vals["code"])
            tid = conn.execute(insert(team).values(**vals, active=True, created_at=now, created_by=p.user_id,
                                                   updated_at=now, updated_by=p.user_id, version=1)).inserted_primary_key[0]
            for uid in payload.get("members") or []:
                self._add(conn, p, tid, uid, "member", audit_it=False)
            audit.write(conn, actor=p.user_id, entity_type="team", entity_id=tid, action="created",
                        changes=[{"field": k, "old": None, "new": v} for k, v in vals.items()])
        invalidate_lookups()
        return self._one(tid)

    def update(self, p: Principal, tid: int, payload: dict) -> dict:
        p.require("admin.users")
        vals = self._clean(payload, False)
        with self.db.begin() as conn:
            cur = conn.execute(select(team).where(team.c.id == tid)).mappings().first()
            if not cur:
                raise NotFound("Team not found.")
            ch = audit.diff(dict(cur), vals, vals.keys())
            if ch:
                conn.execute(update(team).where(team.c.id == tid).values(
                    **vals, updated_at=utcnow(), updated_by=p.user_id, version=cur["version"] + 1))
                audit.write(conn, actor=p.user_id, entity_type="team", entity_id=tid,
                            action="deactivated" if vals.get("active") is False else "updated", changes=ch)
        invalidate_lookups()
        return self._one(tid)

    def delete(self, p: Principal, tid: int) -> None:
        p.require("admin.users")
        with self.db.begin() as conn:
            cur = conn.execute(select(team).where(team.c.id == tid)).mappings().first()
            if not cur:
                raise NotFound("Team not found.")
            used = conn.execute(select(func.count()).select_from(risk).where(risk.c.assigned_team_id == tid)).scalar()
            if used:
                raise Conflict("%s has %d risk(s) assigned. Reassign them or deactivate the team instead."
                               % (cur["name"], used), {"in_use": used})
            from app.db.tables import initiative_item
            rows = conn.execute(select(func.count()).select_from(initiative_item)
                                .where(initiative_item.c.stream_id == tid)).scalar()
            apps = conn.execute(select(func.count()).select_from(application)
                                .where(application.c.stream_id == tid)).scalar()
            own = conn.execute(select(func.count()).select_from(initiative).where(initiative.c.stream_id == tid)).scalar()
            if own:
                raise Conflict("%s still has %d initiative(s), archived ones included. Move them to another stream or deactivate the stream."
                               % (cur["name"], own), {"initiatives": own})
            if rows or apps:
                raise Conflict("%s still has %d application(s) and %d initiative row(s). Move them or deactivate the stream."
                               % (cur["name"], apps, rows), {"applications": apps, "items": rows})
            conn.execute(delete(team_member).where(team_member.c.team_id == tid))
            conn.execute(delete(team).where(team.c.id == tid))
            audit.write(conn, actor=p.user_id, entity_type="team", entity_id=tid, action="deleted",
                        changes=[{"field": "name", "old": cur["name"], "new": None}])
        invalidate_lookups()

    # ── membership: admins, stream leads and risk leads ──────────────

    @staticmethod
    def _role_of(conn, tid: int, uid: str) -> str | None:
        """Their role in the stream; a stream lead with the admin flag reads as stream_admin."""
        r = conn.execute(select(team_member.c.role, team_member.c.stream_admin).where(
            team_member.c.team_id == tid, func.lower(team_member.c.user_id) == (uid or "").lower())).first()
        return None if not r else "stream_admin" if r[1] else r[0]

    def _check_manage(self, conn, p: Principal, tid: int, new_role: str | None, existing: str | None) -> None:
        """Admins manage everything. A stream admin manages everyone in their stream, stream leads
        included, but not other stream admins. A stream lead adds/removes members and risk
        leads; a risk lead adds/removes members."""
        if p.can("admin.users"):
            return
        mine = self._role_of(conn, tid, p.user_id)
        touching = {r for r in (new_role, existing) if r}
        if "stream_admin" in touching:
            raise Forbidden("Only an admin can appoint or change a stream admin.")
        if mine == "stream_admin":
            return
        if mine == "stream_lead" and "stream_lead" not in touching:
            return
        if mine == "risk_lead" and touching <= {"member"}:
            return
        if mine in ("stream_lead", "risk_lead"):
            raise Forbidden("Only an admin can change stream leads; risk leads can only add or remove members.")
        raise Forbidden("Only admins and this stream's leads can change its members.")

    def _add(self, conn, p: Principal, tid: int, user_id: str, role: str, audit_it: bool = True,
             display_name: str | None = None, email: str | None = None) -> None:
        uid = (user_id or "").strip().lower()
        role = "risk_lead" if role == "lead" else role
        if not uid:
            raise ValidationFailed("Choose a person.", [field_error("user_id", "is required")])
        if role not in STREAM_ROLES:
            raise ValidationFailed("Invalid role.", [field_error("role", "stream_admin, stream_lead, risk_lead or member")])
        existing = self._role_of(conn, tid, uid)
        self._check_manage(conn, p, tid, role, existing)
        if not conn.execute(select(app_user.c.id).where(func.lower(app_user.c.user_id) == uid)).first():
            # Leads bring new people in as plain users (never admins).
            if not (display_name or "").strip():
                raise ValidationFailed("New person: add their name.", [field_error(
                    "display_name", "%s isn't a Lego user yet — give their name to add them" % uid)])
            if email and not EMAIL_RE.match(email.strip()):
                raise ValidationFailed("Check the email.", [field_error("email", "not a valid email")])
            now = utcnow()
            conn.execute(insert(app_user).values(user_id=uid, display_name=display_name.strip()[:200],
                                                 email=(email or "").strip() or None, role="user", active=True,
                                                 created_at=now, created_by=p.user_id, updated_at=now,
                                                 updated_by=p.user_id, version=1))
            audit.write(conn, actor=p.user_id, entity_type="user", entity_id=uid, action="created",
                        changes=[{"field": "role", "old": None, "new": "user"},
                                 {"field": "stream", "old": None, "new": tid}], reason="Added to a stream")
        who = conn.execute(select(app_user.c.role, app_user.c.extra_roles).where(func.lower(app_user.c.user_id) == uid)).mappings().first()
        held = set(levels.of(who))
        if held == {"swci_lead"}:
            raise ValidationFailed("That person is a SWCI lead.", [field_error(
                "user_id", "SWCI leads only see their assigned work. Give them the User access level, or Risk team on top, first")])
        if role != "member" and held & {"risk_member", "crew"}:
            raise ValidationFailed("That person is risk team.", [field_error(
                "role", "Risk team people are members of a stream. Give them the User access level to make them a lead")])
        if existing == role:
            return
        stored = {"role": "stream_lead" if role == "stream_admin" else role, "stream_admin": role == "stream_admin"}
        if existing:
            conn.execute(update(team_member).where(team_member.c.team_id == tid,
                                                   func.lower(team_member.c.user_id) == uid).values(**stored))
        else:
            conn.execute(insert(team_member).values(team_id=tid, user_id=uid, **stored, added_at=utcnow(), added_by=p.user_id))
        if audit_it:
            audit.write(conn, actor=p.user_id, entity_type="team", entity_id=tid,
                        action="member_role_changed" if existing else "member_added",
                        changes=[{"field": "member", "old": "%s (%s)" % (uid, existing) if existing else None,
                                  "new": "%s (%s)" % (uid, role)}])

    def add_member(self, p: Principal, tid: int, user_id: str, role: str = "member",
                   display_name: str | None = None, email: str | None = None) -> dict:
        with self.db.begin() as conn:
            if not conn.execute(select(team.c.id).where(team.c.id == tid)).first():
                raise NotFound("Stream not found.")
            self._add(conn, p, tid, user_id, role, display_name=display_name, email=email)
        return self._one(tid)

    def remove_member(self, p: Principal, tid: int, user_id: str) -> dict:
        with self.db.begin() as conn:
            existing = self._role_of(conn, tid, user_id)
            if not existing:
                raise NotFound("Not a member of this stream.")
            self._check_manage(conn, p, tid, None, existing)
            conn.execute(delete(team_member).where(team_member.c.team_id == tid,
                                                   func.lower(team_member.c.user_id) == user_id.lower()))
            audit.write(conn, actor=p.user_id, entity_type="team", entity_id=tid, action="member_removed",
                        changes=[{"field": "member", "old": "%s (%s)" % (user_id, existing), "new": None}])
        return self._one(tid)

    def _one(self, tid: int) -> dict:
        with self.db.read() as conn:
            return next(t for t in self._teams(conn, include_inactive=True) if t["id"] == tid)

    # ── Teams view (everyone) ────────────────────────────────────────

    def _risk_base(self, conn, p: Principal):
        """Visible, non-archived risks + open-status helpers."""
        from app.core.context import today
        from app.services.meta_service import load_lookups
        from app.services.risk_query import scope_condition
        lk = load_lookups(conn)
        conds = [risk.c.archived_at.is_(None)]
        sc = scope_condition(p)
        if sc is not None:
            conds.append(sc)
        is_open = risk.c.status_code.in_(lk.open_statuses or ["__none__"])
        return lk, conds, is_open, today()

    @staticmethod
    def _cnt(cond):
        return func.sum(case((cond, 1), else_=0))

    def overview(self, p: Principal) -> dict:
        """One card per active team: queue health on the risks the caller can see."""
        from datetime import timedelta
        from sqlalchemy import and_, or_
        with self.db.read() as conn:
            lk, conds, is_open, t0 = self._risk_base(conn, p)
            top = [s["code"] for s in lk.severities[:2]]
            unassigned = or_(risk.c.remediation_owner.is_(None), risk.c.remediation_owner == "")
            cols = [risk.c.assigned_team_id,
                    self._cnt(is_open).label("open"),
                    self._cnt(and_(is_open, risk.c.due_date < t0)).label("overdue"),
                    self._cnt(and_(is_open, unassigned)).label("unassigned"),
                    self._cnt(and_(is_open, risk.c.due_date >= t0, risk.c.due_date <= t0 + timedelta(days=7))).label("due_7"),
                    self._cnt(and_(is_open, risk.c.inherent_score >= 15)).label("high_score"),
                    self._cnt(and_(is_open, risk.c.severity_code.in_(top or ["__none__"]))).label("top_sev")]
            stats = {r["assigned_team_id"]: r for r in conn.execute(
                select(*cols).where(*conds).group_by(risk.c.assigned_team_id)).mappings()}
            roles = {r[0]: r[1] for r in conn.execute(select(team_member.c.team_id, team_member.c.role).where(
                func.lower(team_member.c.user_id) == p.user_id.lower()))}
            mine = set(roles)
            apps = dict(conn.execute(select(application.c.stream_id, func.count()).where(
                application.c.stream_id.isnot(None)).group_by(application.c.stream_id)).all())

            def block(r):
                keys = ("open", "overdue", "unassigned", "due_7", "high_score", "top_sev")
                return {k: int((r or {}).get(k) or 0) for k in keys}
            items = []
            own = None if streams.everything(p) else streams.ids(conn, p)
            for t in self._teams(conn, include_inactive=False):
                if own is not None and t["id"] not in own:
                    continue
                t.update(stats=block(stats.get(t["id"])), mine=t["id"] in mine, my_role=roles.get(t["id"]),
                         applications=int(apps.get(t["id"], 0)),
                         can_manage=p.can("admin.users") or roles.get(t["id"]) in ("stream_lead", "risk_lead"))
                items.append(t)
            items.sort(key=lambda t: (not t["mine"], t["name"].lower()))
            return {"items": items, "no_team": block(stats.get(None)),
                    "top_severities": [{"code": c, "label": lk.severity(c)["label"]} for c in top]}

    def workload(self, p: Principal, tid: int) -> dict:
        """Members' load on this team's open risks (and across all teams), plus the unassigned queue size."""
        from sqlalchemy import and_, or_
        with self.db.read() as conn:
            t = next((x for x in self._teams(conn, include_inactive=True) if x["id"] == tid), None)
            if not t:
                raise NotFound("Team not found.")
            lk, conds, is_open, t0 = self._risk_base(conn, p)
            owner = func.lower(risk.c.remediation_owner)
            in_team = risk.c.assigned_team_id == tid
            rows = {r["o"]: r for r in conn.execute(
                select(owner.label("o"),
                       self._cnt(in_team).label("team_open"),
                       self._cnt(and_(in_team, risk.c.due_date < t0)).label("team_overdue"),
                       self._cnt(and_(in_team, risk.c.inherent_score >= 15)).label("team_high"),
                       func.count().label("all_open"))
                .where(*conds, is_open, risk.c.remediation_owner.isnot(None),
                       owner.in_([m["user_id"].lower() for m in t["members"]] or ["__none__"]))
                .group_by(owner)).mappings()}
            members = []
            for m in t["members"]:
                r = rows.get(m["user_id"].lower()) or {}
                members.append(dict(m, team_open=int(r.get("team_open") or 0), team_overdue=int(r.get("team_overdue") or 0),
                                    team_high=int(r.get("team_high") or 0), all_open=int(r.get("all_open") or 0)))
            # Owners outside the team who hold some of its open risks.
            member_ids = {m["user_id"].lower() for m in t["members"]}
            outside = [{"user_id": r[0], "team_open": int(r[1])} for r in conn.execute(
                select(risk.c.remediation_owner, func.count()).where(*conds, is_open, in_team, risk.c.remediation_owner.isnot(None),
                                                                     risk.c.remediation_owner != "")
                .group_by(risk.c.remediation_owner).order_by(func.count().desc())) if r[0].lower() not in member_ids]
            unassigned = conn.execute(select(func.count()).select_from(risk).where(
                *conds, is_open, in_team, or_(risk.c.remediation_owner.is_(None), risk.c.remediation_owner == ""))).scalar()
            t["members"] = members
            my_role = self._role_of(conn, tid, p.user_id)
            apps = [dict(r) for r in conn.execute(select(application.c.id, application.c.swci, application.c.name, application.c.crew_id)
                                                  .where(application.c.stream_id == tid).order_by(application.c.swci)).mappings()]
            return {"team": t, "outside_owners": outside[:10], "unassigned": int(unassigned or 0),
                    "is_member": p.user_id.lower() in member_ids, "my_role": my_role, "applications": apps,
                    "can_manage": p.can("admin.users") or my_role in ("stream_admin", "stream_lead", "risk_lead"),
                    "can_set_risk_lead": p.can("admin.users") or my_role in ("stream_admin", "stream_lead"),
                    "can_set_stream_lead": p.can("admin.users") or my_role == "stream_admin",
                    "can_set_stream_admin": p.can("admin.users")}
