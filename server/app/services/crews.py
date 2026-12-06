"""Crews: groups of SWCIs inside one stream, and the people who follow them.

- A crew belongs to one stream. A SWCI is in at most one crew, always one of its own stream's: moving a SWCI
  to another stream takes it out of its crew.
- ``application.crew_id`` is the link. ``application.crew`` keeps that crew's name for lists, filters and
  exports; only this module writes it (link, rename, delete), so it never drifts.
- Admins and the stream's leads manage its crews: name, people, SWCIs.
- The Crew access level sees only the SWCIs of the crews they belong to, everywhere.
  Other people in the stream still see that stream's crews.
"""
from __future__ import annotations

import re
from datetime import timedelta

from sqlalchemy import and_, case, delete, func, insert, or_, select, update

from app.core.context import today, utcnow
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed, field_error
from app.db.tables import (app_user, application, crew, crew_member, initiative, initiative_item, swci_lead, team,
                           work_priority as wp)
from app.security.principal import Principal
from app.services import audit, streams

ROLES = ("crew_lead", "member")
ROLE_LABELS = {"crew_lead": "Crew lead", "member": "Member"}
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_ITEMS = 5000


def _iso(v):
    return v.isoformat() + "Z" if v else None


def mine(p: Principal):
    """Ids of the crews the caller is in."""
    return select(crew_member.c.crew_id).where(crew_member.c.user_id == p.user_id.lower())


def visible(p: Principal):
    """Condition for the crews the caller may see: their streams' crews and their own; None = all.
    The Crew access level sees only the crews they belong to."""
    if streams.everything(p):
        return None
    if p.is_crew:
        c = crew.c.id.in_(mine(p))
    else:
        c = or_(crew.c.stream_id.in_(streams.mine(p)), crew.c.id.in_(mine(p)))
    return c if p.stream is None else and_(c, crew.c.stream_id == p.stream)


def resolve(conn, stream_id: int | None, crew_id: int | None = None, name: str | None = None) -> tuple[int | None, str | None]:
    """The crew a SWCI of this stream goes into, by id or by name; (None, None) for none."""
    name = (name or "").strip()
    if crew_id is None and not name:
        return None, None
    key = "crew_id" if crew_id is not None else "crew"
    if stream_id is None:
        raise ValidationFailed("Put the SWCI in a stream first.", [field_error(key, "A crew is part of a stream")])
    q = select(crew.c.id, crew.c.name, crew.c.stream_id, crew.c.active)
    r = conn.execute(q.where(crew.c.id == crew_id) if crew_id is not None else q.where(
        crew.c.stream_id == stream_id, func.lower(crew.c.name) == name.lower())).first()
    if r is None or r.stream_id != stream_id:
        raise ValidationFailed("Choose one of the stream's crews.", [field_error(
            key, "No crew called %s in this stream. Add it under Streams" % name if name else "Choose a crew of this SWCI's stream")])
    if not r.active:
        raise ValidationFailed("That crew is inactive.", [field_error(key, "%s is inactive" % r.name)])
    return r.id, r.name


def values(conn, stream_id: int | None, body: dict, current: dict | None = None) -> dict:
    """What to write on a SWCI for ``crew_id`` / ``crew`` in a request, and for a stream change."""
    if "crew_id" in body:
        cid, name = resolve(conn, stream_id, crew_id=body["crew_id"])
    elif "crew" in body:
        cid, name = resolve(conn, stream_id, name=body["crew"])
    elif current is not None and current.get("crew_id") is not None and current.get("stream_id") != stream_id:
        cid, name = None, None          # moved to another stream: out of its crew
    else:
        return {}
    return {"crew_id": cid, "crew": name}


def follow_stream(conn, actor: str, app_ids: list[int], stream_id: int | None) -> None:
    """SWCIs moved to another stream leave crews of the old one."""
    if not app_ids:
        return
    other = select(crew.c.id) if stream_id is None else select(crew.c.id).where(crew.c.stream_id != stream_id)
    out = conn.execute(select(application.c.id, application.c.crew).where(
        application.c.id.in_(app_ids), application.c.crew_id.in_(other))).all()
    for aid, name in out:
        conn.execute(update(application).where(application.c.id == aid).values(crew_id=None, crew=None))
        audit.write(conn, actor=actor, entity_type="application", entity_id=aid, action="crew_changed",
                    changes=[{"field": "crew", "old": name, "new": None}], reason="Moved to another stream")


def _waiting() -> tuple:
    from app.services.work_priority import REPORTED      # not at the top: work_priority needs this module
    return REPORTED + ("verify",)


def _done_days() -> int:
    from app.services.work_priority import DONE_DAYS
    return DONE_DAYS


class CrewService:
    def __init__(self, db, prio, scores=None, explorer=None):
        self.db, self.prio, self.scores, self.explorer = db, prio, scores, explorer

    # ── reads ────────────────────────────────────────────────────────

    def _can_manage(self, conn, p: Principal, stream_id: int) -> bool:
        return p.can("admin.users") or stream_id in streams.led(conn, p)

    def _crews(self, conn, p: Principal, include_inactive: bool = True) -> list[dict]:
        q, c = select(crew).order_by(crew.c.name), visible(p)
        if c is not None:
            q = q.where(c)
        if not include_inactive:
            q = q.where(crew.c.active == True)  # noqa: E712
        rows = [dict(r) for r in conn.execute(q).mappings()]
        if not rows:
            return []
        ids = [r["id"] for r in rows]
        people: dict[int, list] = {i: [] for i in ids}
        for m in conn.execute(select(crew_member.c.crew_id, crew_member.c.user_id, crew_member.c.role, app_user.c.display_name)
                              .select_from(crew_member.outerjoin(app_user, func.lower(app_user.c.user_id) == crew_member.c.user_id))
                              .where(crew_member.c.crew_id.in_(ids))
                              .order_by(case((crew_member.c.role == "crew_lead", 0), else_=1), app_user.c.display_name)).mappings():
            people[m["crew_id"]].append({"user_id": m["user_id"], "role": m["role"], "display_name": m["display_name"] or m["user_id"]})
        names = dict(conn.execute(select(team.c.id, team.c.name).where(team.c.id.in_({r["stream_id"] for r in rows}))).all())
        swcis = dict(conn.execute(select(application.c.crew_id, func.count()).where(application.c.crew_id.in_(ids))
                                  .group_by(application.c.crew_id)).all())
        led = None if p.can("admin.users") else streams.led(conn, p)
        me = p.user_id.lower()
        return [{"id": r["id"], "stream_id": r["stream_id"], "stream_name": names.get(r["stream_id"]), "name": r["name"], "description": r["description"],
                 "email": r["email"], "color": r["color"], "active": bool(r["active"]), "members": people[r["id"]],
                 "swci_count": int(swcis.get(r["id"], 0)),
                 "my_role": next((m["role"] for m in people[r["id"]] if m["user_id"] == me), None),
                 "can_manage": led is None or r["stream_id"] in led,
                 "updated_at": _iso(r["updated_at"]), "updated_by": r["updated_by"], "version": r["version"]} for r in rows]

    def list(self, p: Principal) -> dict:
        with self.db.read() as conn:
            items = self._crews(conn, p)
            if p.can("admin.users"):
                q = select(team.c.id).where(team.c.active == True)  # noqa: E712
                manage = sorted(r[0] for r in conn.execute(q if p.stream is None else q.where(team.c.id == p.stream)))
            else:
                manage = sorted(streams.led(conn, p))
            # Who crews are for: people with the Crew access level, for the managers' person pickers only.
            crew_people = sorted(r[0].lower() for r in conn.execute(select(app_user.c.user_id).where(
                app_user.c.role == "crew", app_user.c.active == True))) if manage else []  # noqa: E712
            return {"items": items, "manage_streams": manage, "roles": ROLE_LABELS, "crew_people": crew_people}

    def of(self, p: Principal) -> list[dict]:
        """The caller's own crews, for the menu."""
        with self.db.read() as conn:
            return [{"id": r.id, "name": r.name, "stream_id": r.stream_id, "role": r.role} for r in conn.execute(
                select(crew.c.id, crew.c.name, crew.c.stream_id, crew_member.c.role)
                .select_from(crew.join(crew_member, crew_member.c.crew_id == crew.c.id))
                .where(crew_member.c.user_id == p.user_id.lower(), crew.c.active == True).order_by(crew.c.name))]  # noqa: E712

    def sees_any(self, p: Principal) -> bool:
        """For the menu: is there an active crew the caller can look at?"""
        with self.db.read() as conn:
            q, c = select(crew.c.id).where(crew.c.active == True), visible(p)  # noqa: E712
            return bool(conn.execute((q if c is None else q.where(c)).limit(1)).first())

    def _one(self, conn, p: Principal, cid: int) -> dict:
        c = next((x for x in self._crews(conn, p) if x["id"] == cid), None)
        if c is None:
            raise NotFound("Crew not found, or it belongs to a stream you don't have access to.")
        return c

    def _get(self, conn, p: Principal, cid: int, manage: bool = True):
        r = conn.execute(select(crew).where(crew.c.id == cid)).mappings().first()
        c = visible(p)
        if r is None or (c is not None and not conn.execute(select(crew.c.id).where(crew.c.id == cid, c)).first()):
            raise NotFound("Crew not found, or it belongs to a stream you don't have access to.")
        if manage and not self._can_manage(conn, p, r["stream_id"]):
            raise Forbidden("Only admins and the stream's leads can change its crews.")
        return r

    # ── writes: admins and the stream's leads ───────────────────────

    @staticmethod
    def _clean(body: dict, creating: bool) -> dict:
        errs, vals = [], {}
        if creating or "name" in body:
            name = re.sub(r"\s+", " ", body.get("name") or "").strip()
            if not name:
                errs.append(field_error("name", "Crew name is required"))
            elif len(name) > 120:
                errs.append(field_error("name", "At most 120 characters"))
            vals["name"] = name
        for k, n in (("description", 500), ("email", 256), ("color", 20)):
            if k in body:
                v = (body.get(k) or "").strip() or None
                if v and len(v) > n:
                    errs.append(field_error(k, "At most %d characters" % n))
                vals[k] = v
        if vals.get("email") and not EMAIL_RE.match(vals["email"]):
            errs.append(field_error("email", "Not a valid email address"))
        if vals.get("color") and not COLOR_RE.match(vals["color"]):
            errs.append(field_error("color", "Use a hex colour like #e60000"))
        if "active" in body:
            vals["active"] = bool(body["active"])
        if errs:
            raise ValidationFailed("Please fix the highlighted fields.", errs)
        return vals

    @staticmethod
    def _name_free(conn, stream_id: int, name: str, cid: int | None = None) -> None:
        hit = conn.execute(select(crew.c.id).where(crew.c.stream_id == stream_id, func.lower(crew.c.name) == name.lower())).scalar()
        if hit and hit != cid:
            raise ValidationFailed("That name is taken.", [field_error("name", "This stream already has a crew called %s" % name)])

    def create(self, p: Principal, body: dict) -> dict:
        vals = self._clean(body, True)
        sid = body.get("stream_id")
        with self.db.begin() as conn:
            if not sid or not conn.execute(select(team.c.id).where(team.c.id == sid, team.c.active == True)).first():  # noqa: E712
                raise ValidationFailed("Choose a stream.", [field_error("stream_id", "Choose an active stream")])
            if not streams.sees_stream(conn, p, sid) or not self._can_manage(conn, p, sid):
                raise Forbidden("Only admins and the stream's leads can add its crews.")
            self._name_free(conn, sid, vals["name"])
            now = utcnow()
            cid = conn.execute(insert(crew).values(stream_id=sid, **vals, active=vals.get("active", True), created_at=now,
                                                   created_by=p.user_id, updated_at=now, updated_by=p.user_id,
                                                   version=1)).inserted_primary_key[0]
            audit.write(conn, actor=p.user_id, entity_type="crew", entity_id=cid, action="created",
                        changes=[{"field": k, "old": None, "new": v} for k, v in dict(vals, stream_id=sid).items()])
            return self._one(conn, p, cid)

    def update(self, p: Principal, cid: int, body: dict) -> dict:
        vals = self._clean(body, False)
        with self.db.begin() as conn:
            cur = self._get(conn, p, cid)
            if body.get("version") is not None and int(body["version"]) != cur["version"]:
                raise Conflict("Someone changed this crew meanwhile. Reload and try again.")
            if vals.get("name"):
                self._name_free(conn, cur["stream_id"], vals["name"], cid)
            ch = audit.diff(dict(cur), vals, vals.keys())
            if ch:
                conn.execute(update(crew).where(crew.c.id == cid).values(**vals, updated_at=utcnow(), updated_by=p.user_id,
                                                                         version=cur["version"] + 1))
                if "name" in vals and vals["name"] != cur["name"]:
                    conn.execute(update(application).where(application.c.crew_id == cid).values(crew=vals["name"]))
                audit.write(conn, actor=p.user_id, entity_type="crew", entity_id=cid,
                            action="deactivated" if vals.get("active") is False else "updated", changes=ch)
            return self._one(conn, p, cid)

    def delete(self, p: Principal, cid: int) -> None:
        """Takes its SWCIs out of it (they stay in the stream) and removes its people."""
        with self.db.begin() as conn:
            cur = self._get(conn, p, cid)
            n = conn.execute(update(application).where(application.c.crew_id == cid).values(crew_id=None, crew=None)).rowcount
            conn.execute(delete(crew_member).where(crew_member.c.crew_id == cid))
            conn.execute(delete(crew).where(crew.c.id == cid))
            audit.write(conn, actor=p.user_id, entity_type="crew", entity_id=cid, action="deleted",
                        changes=[{"field": "name", "old": cur["name"], "new": None}, {"field": "swcis", "old": n, "new": 0}])

    def add_member(self, p: Principal, cid: int, user_id: str, role: str = "member", display_name: str | None = None,
                   email: str | None = None) -> dict:
        uid = (user_id or "").strip().lower()
        if not uid:
            raise ValidationFailed("Choose a person.", [field_error("user_id", "is required")])
        if role not in ROLES:
            raise ValidationFailed("Invalid role.", [field_error("role", "crew_lead or member")])
        with self.db.begin() as conn:
            self._get(conn, p, cid)
            u = conn.execute(select(app_user.c.id, app_user.c.active).where(func.lower(app_user.c.user_id) == uid)).first()
            now = utcnow()
            if u is None:
                # Like streams: leads bring new people in as plain users (never admins).
                if not (display_name or "").strip():
                    raise ValidationFailed("New person: add their name.", [field_error(
                        "display_name", "%s isn't a Lego user yet. Give their name to add them" % uid)])
                if email and not EMAIL_RE.match(email.strip()):
                    raise ValidationFailed("Check the email.", [field_error("email", "not a valid email")])
                conn.execute(insert(app_user).values(user_id=uid, display_name=display_name.strip()[:200],
                                                     email=(email or "").strip() or None, role="crew", active=True,
                                                     created_at=now, created_by=p.user_id, updated_at=now,
                                                     updated_by=p.user_id, version=1))
                audit.write(conn, actor=p.user_id, entity_type="user", entity_id=uid, action="created",
                            changes=[{"field": "role", "old": None, "new": "crew"}, {"field": "crew", "old": None, "new": cid}],
                            reason="Added to a crew")
            elif not u.active:
                raise ValidationFailed("That person is inactive.", [field_error("user_id", "%s is not an active Lego user" % uid)])
            was = conn.execute(select(crew_member.c.role).where(crew_member.c.crew_id == cid, crew_member.c.user_id == uid)).scalar()
            if was != role:
                if was:
                    conn.execute(update(crew_member).where(crew_member.c.crew_id == cid, crew_member.c.user_id == uid).values(role=role))
                else:
                    conn.execute(insert(crew_member).values(crew_id=cid, user_id=uid, role=role, added_at=now, added_by=p.user_id))
                audit.write(conn, actor=p.user_id, entity_type="crew", entity_id=cid,
                            action="member_role_changed" if was else "member_added",
                            changes=[{"field": "member", "old": "%s (%s)" % (uid, was) if was else None, "new": "%s (%s)" % (uid, role)}])
            return self._one(conn, p, cid)

    def remove_member(self, p: Principal, cid: int, user_id: str) -> dict:
        uid = (user_id or "").strip().lower()
        with self.db.begin() as conn:
            self._get(conn, p, cid)
            was = conn.execute(select(crew_member.c.role).where(crew_member.c.crew_id == cid, crew_member.c.user_id == uid)).scalar()
            if not was:
                raise NotFound("Not in this crew.")
            conn.execute(delete(crew_member).where(crew_member.c.crew_id == cid, crew_member.c.user_id == uid))
            audit.write(conn, actor=p.user_id, entity_type="crew", entity_id=cid, action="member_removed",
                        changes=[{"field": "member", "old": "%s (%s)" % (uid, was), "new": None}])
            return self._one(conn, p, cid)

    def set_swcis(self, p: Principal, cid: int, app_ids: list[int], mode: str = "add") -> dict:
        """``add`` puts these SWCIs in the crew (out of any other), ``remove`` takes them out."""
        if mode not in ("add", "remove"):
            raise ValidationFailed("Unknown option.", [field_error("mode", "add or remove")])
        ids = sorted({int(i) for i in app_ids or []})
        if not ids:
            raise ValidationFailed("Choose SWCIs.", [field_error("application_ids", "at least one")])
        with self.db.begin() as conn:
            cur = self._get(conn, p, cid)
            if mode == "add" and not cur["active"]:
                raise ValidationFailed("That crew is inactive.", [field_error("crew_id", "Make it active first")])
            apps = conn.execute(select(application.c.id, application.c.swci, application.c.stream_id, application.c.crew_id, application.c.crew)
                                .where(application.c.id.in_(ids))).all()
            if len(apps) != len(ids):
                raise NotFound("Some of those SWCIs don't exist.")
            other = [a.swci for a in apps if a.stream_id != cur["stream_id"]]
            if other:
                raise ValidationFailed("Only the stream's own SWCIs.", [field_error(
                    "application_ids", "Not in this crew's stream: %s" % ", ".join(other[:10]))])
            now, changed = utcnow(), 0
            for a in apps:
                to = (cid, cur["name"]) if mode == "add" else (None, None) if a.crew_id == cid else (a.crew_id, a.crew)
                if to[0] == a.crew_id:
                    continue
                conn.execute(update(application).where(application.c.id == a.id).values(
                    crew_id=to[0], crew=to[1], updated_at=now, updated_by=p.user_id, version=application.c.version + 1))
                audit.write(conn, actor=p.user_id, entity_type="application", entity_id=a.id, action="crew_changed",
                            changes=[{"field": "crew", "old": a.crew, "new": to[1]}])
                changed += 1
            return {"changed": changed, "crew": self._one(conn, p, cid)}

    # ── the Crews screen: how a crew's SWCIs are doing ──────────────

    def _scope(self, conn, p: Principal, crew_id: int | None) -> tuple[list[dict], list[dict]]:
        """The crews the caller can see, and those the screen is about (one, or all of them)."""
        crews = self._crews(conn, p, include_inactive=False)
        if crew_id is None:
            return crews, crews
        one = [c for c in crews if c["id"] == crew_id]
        if not one:
            raise NotFound("Crew not found, or it belongs to a stream you don't have access to.")
        return crews, one

    def tower(self, p: Principal, crew_id: int | None = None) -> dict:
        """The Control Tower of the crews' SWCIs: every row of the initiatives on them, by status. Read-only."""
        with self.db.read() as conn:
            _, crews_in = self._scope(conn, p, crew_id)
        ids = sorted(c["id"] for c in crews_in) or [-1]
        sids = sorted({c["stream_id"] for c in crews_in}) or [-1]
        scope = (application.c.crew_id.in_(ids), or_(initiative.c.stream_id.is_(None), initiative.c.stream_id.in_(sids)))
        return self.explorer.tower(p, scope=scope, key=":crews" + ",".join(map(str, ids)))

    def scores_of(self, p: Principal, crew_id: int | None = None) -> dict:
        """Scores of the crews' SWCIs: this quarter so far and the last one. No ranking, as for SWCI leads."""
        with self.db.read() as conn:
            _, crews_in = self._scope(conn, p, crew_id)
            ids = [r[0] for r in conn.execute(select(application.c.id).where(
                application.c.crew_id.in_([c["id"] for c in crews_in] or [-1])))]
            out = self.scores.of_apps(conn, sorted(ids), leads=True)
            crew_of = dict(conn.execute(select(application.c.id, application.c.crew_id).where(application.c.id.in_(ids or [-1]))).all())
            for it in out["items"]:
                it["crew_id"] = crew_of.get(it["application"]["id"])
            return out

    def progress(self, p: Principal, crew_id: int | None = None) -> dict:
        with self.db.read() as conn:
            crews, crews_in = self._scope(conn, p, crew_id)
            ids = [c["id"] for c in crews_in] or [-1]
            in_crews = application.c.crew_id.in_(ids)
            stream_ids = sorted({c["stream_id"] for c in crews_in}) or [-1]
            t0, waiting = today(), _waiting()
            recent = and_(wp.c.state == "done", wp.c.signed_at >= utcnow() - timedelta(days=_done_days()))

            def cnt(cond):
                return func.sum(case((cond, 1), else_=0))
            apps = conn.execute(select(application.c.id, application.c.swci, application.c.name, application.c.crew_id,
                                       application.c.stream_id).where(in_crews).order_by(application.c.swci)).mappings().all()
            leads = {r[0]: (r[1], r[2] or r[1]) for r in conn.execute(
                select(swci_lead.c.application_id, swci_lead.c.user_id, app_user.c.display_name)
                .select_from(swci_lead.outerjoin(app_user, func.lower(app_user.c.user_id) == swci_lead.c.user_id)).where(
                    swci_lead.c.is_default == True, swci_lead.c.application_id.in_([a["id"] for a in apps] or [-1])))}  # noqa: E712
            work = {r[0]: r for r in conn.execute(select(
                wp.c.application_id, cnt(and_(wp.c.state == "open", wp.c.status == "assigned")),
                cnt(and_(wp.c.state == "open", wp.c.status == "in_progress")), cnt(and_(wp.c.state == "open", wp.c.status == "blocked")),
                cnt(and_(wp.c.state == "open", wp.c.status.in_(waiting))),
                cnt(and_(wp.c.state == "open", wp.c.due_date < t0, wp.c.status.notin_(waiting))), cnt(recent),
                func.min(case((wp.c.state == "open", wp.c.due_date))), cnt(wp.c.state == "open"))
                .select_from(wp.join(application, application.c.id == wp.c.application_id))
                .where(in_crews, or_(wp.c.state == "open", recent)).group_by(wp.c.application_id))}
            # Initiative rows of these SWCIs no SWCI lead has a date for yet. Outer join: SQL Server has no EXISTS in SUM.
            vi = or_(initiative.c.stream_id.is_(None), initiative.c.stream_id.in_(stream_ids))
            given = wp.alias("given")
            todo = dict(conn.execute(select(initiative_item.c.application_id, func.count()).select_from(
                initiative_item.join(initiative, initiative.c.id == initiative_item.c.initiative_id)
                .join(application, application.c.id == initiative_item.c.application_id)
                .outerjoin(given, and_(given.c.kind == "item", given.c.state == "open", given.c.ref_id == initiative_item.c.id,
                                       given.c.application_id == initiative_item.c.application_id)))
                .where(in_crews, vi, initiative_item.c.status != "done", initiative.c.active == True,  # noqa: E712
                       initiative.c.archived_at.is_(None), given.c.id.is_(None)).group_by(initiative_item.c.application_id)).all())
            swcis = []
            for a in apps:
                w = work.get(a["id"])
                n = lambda k: int(w[k] or 0) if w else 0  # noqa: E731
                swcis.append({"id": a["id"], "swci": a["swci"], "name": a["name"], "crew_id": a["crew_id"], "stream_id": a["stream_id"],
                              "lead": (leads.get(a["id"]) or (None, None))[0], "lead_name": (leads.get(a["id"]) or (None, None))[1], "todo": int(todo.get(a["id"], 0)), "open": n(8),
                              "to_accept": n(1), "in_progress": n(2), "blocked": n(3), "to_sign": n(4), "overdue": n(5),
                              "done": n(6), "next_due": w[7].isoformat() if w and w[7] else None})
            inis = [i for i in self.prio._initiatives(conn, p, in_crews, vi)
                    if i["swcis"] or i["to_accept"] or i["in_progress"] or i["blocked"] or i["to_sign"] or i["overdue"] or i["done"]]
            q = self.prio._select().where(in_crews, or_(wp.c.state == "open", recent), wp.c.state != "withdrawn")
            rows = conn.execute(q.order_by(wp.c.state.desc(), wp.c.due_date, wp.c.rank, wp.c.id).limit(MAX_ITEMS)).mappings().all()
            items = self.prio._out(conn, p, rows)     # what the caller may do with each, as on Priorities
            return {"crews": crews, "crew": crew_id, "swcis": swcis, "initiatives": inis, "items": items,
                    "truncated": len(rows) == MAX_ITEMS, "done_days": _done_days()}
