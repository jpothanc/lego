"""Team: what the people of the caller's streams are working on. For risk leads, stream leads and admins.

Facts about work, not a ranking of people: who has which initiative, what is waiting in them, and what
they did lately. Only ever the streams the caller leads (admins: all, or the selected one).
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import Date, cast, func, select

from app.core.context import today, utcnow
from app.core.errors import Forbidden
from app.db.tables import app_user, application, initiative, initiative_owner, swci_lead, team, team_member, work_priority as wp, work_update
from app.security import roles as levels
from app.security.principal import Principal
from app.services import streams
from app.services.explorer import REPORTED, STAGES

FEED = 300              # newest lines of activity sent
QUIET_DAYS = 180        # nothing for longer than this is simply "quiet"
EACH = 8                # of one person, when their line is opened


class TeamView:
    def __init__(self, db, explorer, prio):
        self.db, self.explorer, self.prio = db, explorer, prio

    def scope(self, conn, p: Principal) -> set[int]:
        """The streams whose people the caller runs."""
        if p.restricted:
            raise Forbidden("Only risk leads, stream leads and admins see the team.")
        if self.prio._is_admin(p):
            q = select(team.c.id).where(team.c.active == True)  # noqa: E712
            out = {i for i, in conn.execute(q if p.stream is None else q.where(team.c.id == p.stream))}
        else:
            out = streams.led(conn, p)
            if not out:
                raise Forbidden("Only risk leads, stream leads and admins see the team.")
        return out

    @staticmethod
    def _lines(conn, *conds, limit: int):
        return conn.execute(select(
            work_update.c.at, work_update.c.actor, work_update.c.action, work_update.c.status, work_update.c.comment,
            wp.c.id, wp.c.title, wp.c.label, application.c.swci).select_from(
            work_update.join(wp, wp.c.id == work_update.c.priority_id).join(application, application.c.id == wp.c.application_id)).where(
            *conds).order_by(work_update.c.at.desc(), work_update.c.id.desc()).limit(limit)).mappings().all()

    @staticmethod
    def _line(x, names) -> dict:
        return {"at": x["at"].isoformat() + "Z", "actor": x["actor"], "name": names.get(x["actor"].lower(), x["actor"]), "action": x["action"], "status": x["status"],
                "comment": x["comment"], "id": x["id"], "title": x["title"], "label": x["label"], "swci": x["swci"]}

    def person(self, p: Principal, user_id: str, days: int = 7) -> dict:
        """One person's latest updates, in the caller's streams only."""
        with self.db.read() as conn:
            scope = self.scope(conn, p)
            got = self._lines(conn, application.c.stream_id.in_(scope), func.lower(work_update.c.actor) == user_id.lower(),
                              work_update.c.at >= utcnow() - timedelta(days=min(90, max(1, days))), limit=EACH)
            return {"recent": [self._line(x, {}) for x in got]}

    def overview(self, p: Principal, days: int = 7) -> dict:
        days = min(90, max(1, days))
        with self.db.read() as conn:
            scope = self.scope(conn, p)
            names = {u.lower(): n for u, n in conn.execute(select(app_user.c.user_id, app_user.c.display_name))}
            seats: dict[str, dict] = {}
            for u, n, level, extra, role, sid, sname in conn.execute(select(
                    app_user.c.user_id, app_user.c.display_name, app_user.c.role, app_user.c.extra_roles, team_member.c.role, team.c.id, team.c.name).select_from(
                    team_member.join(app_user, func.lower(app_user.c.user_id) == func.lower(team_member.c.user_id))
                    .join(team, team.c.id == team_member.c.team_id)).where(team.c.id.in_(scope), app_user.c.active == True)):  # noqa: E712
                x = seats.setdefault(u.lower(), {"user_id": u, "display_name": n, "role": None, "streams": []})
                x["streams"].append({"id": sid, "name": sname})
                r = role if role in streams.LEADS else "risk_team" if {"risk_member", "crew"} & set(levels.of({"role": level, "extra_roles": extra})) else "member"
                if x["role"] is None or ("stream_lead", "risk_lead", "risk_team", "member").index(r) < ("stream_lead", "risk_lead", "risk_team", "member").index(x["role"]):
                    x["role"] = r
            apps = {i: {"id": i, "swci": s, "name": n} for i, s, n in conn.execute(
                select(application.c.id, application.c.swci, application.c.name).where(application.c.stream_id.in_(scope)))}
            now, t0 = utcnow(), today()
            since = now - timedelta(days=days)
            # Who did what. Only on these streams' SWCIs, so a person in two streams shows just this part.
            here = application.c.stream_id.in_(scope)
            src = work_update.join(wp, wp.c.id == work_update.c.priority_id).join(application, application.c.id == wp.c.application_id)
            # Counted by the database, per person and day; only the newest lines are read in full.
            day = cast(work_update.c.at, Date) if not self.db.is_sqlite else func.date(work_update.c.at)
            tally: dict[str, dict[int, int]] = {}
            for u, on, n in conn.execute(select(func.lower(work_update.c.actor), day, func.count()).select_from(src).where(
                    here, work_update.c.at >= since).group_by(func.lower(work_update.c.actor), day)).all():
                on = date.fromisoformat(str(on)[:10])
                tally.setdefault(u, {})[max(0, (now.date() - on).days)] = int(n)
            upd = self._lines(conn, here, work_update.c.at >= since, limit=FEED)
            last = {u.lower(): at for u, at in conn.execute(select(work_update.c.actor, func.max(work_update.c.at)).select_from(
                work_update.join(wp, wp.c.id == work_update.c.priority_id).join(application, application.c.id == wp.c.application_id)).where(
                here, work_update.c.at >= now - timedelta(days=QUIET_DAYS)).group_by(work_update.c.actor)).all()}
            owners: dict[int, list[str]] = {}
            for i, u in conn.execute(select(initiative_owner.c.initiative_id, func.lower(initiative_owner.c.user_id)).select_from(
                    initiative_owner.join(initiative, initiative.c.id == initiative_owner.c.initiative_id)).where(
                    initiative.c.active == True, initiative.c.archived_at.is_(None))):  # noqa: E712
                owners.setdefault(i, []).append(u)
            ini_stream = dict(conn.execute(select(initiative.c.id, initiative.c.stream_id)).all())
            leads = list(conn.execute(select(swci_lead.c.application_id, func.lower(swci_lead.c.user_id), swci_lead.c.is_default).select_from(
                swci_lead.join(app_user, func.lower(app_user.c.user_id) == func.lower(swci_lead.c.user_id))).where(
                swci_lead.c.application_id.in_(select(application.c.id).where(here)), app_user.c.active == True)))  # noqa: E712
            open_ = list(conn.execute(select(wp.c.application_id, wp.c.status, wp.c.due_date, func.lower(wp.c.assignee), func.lower(wp.c.assigned_by)).select_from(
                wp.join(application, application.c.id == wp.c.application_id)).where(here, wp.c.state == "open")))
            done = list(conn.execute(select(wp.c.application_id, func.lower(wp.c.assignee)).select_from(
                wp.join(application, application.c.id == wp.c.application_id)).where(here, wp.c.state == "done", wp.c.signed_at >= since)))

        # Initiatives: the same numbers and verdicts as Control Tower, for these streams' SWCIs.
        t = self.explorer.tower(p)
        inis: dict[int, dict] = {}
        for i in t["initiatives"]:
            if ini_stream.get(i["id"]) is not None and ini_stream[i["id"]] not in scope:
                continue
            n = {s: 0 for s in (*STAGES, "overdue", "total")}
            for a in t["swcis"]:
                c = a["cells"].get(i["id"])
                if c and a["stream_id"] in scope:
                    for k in n:
                        n[k] += c.get(k, 0)
            if n["total"] or ini_stream.get(i["id"]) is not None:
                mine = [u for u in owners.get(i["id"], []) if u in seats]
                inis[i["id"]] = {"id": i["id"], "name": i["name"], "color": i["color"], "target_date": i["target_date"], "n": n,
                                 "health": {k: i["health"][k] for k in ("health", "label", "reasons", "days_left")}, "owners": [seats[u]["user_id"] for u in mine]}

        def acts(u: str) -> dict:
            got, n = tally.get(u, {}), min(days, 30)
            at = last.get(u)
            return {"n": sum(got.values()), "per_day": [got.get(k, 0) for k in range(n - 1, -1, -1)], "last": at.isoformat() + "Z" if at else None}

        def line(x) -> dict:
            return self._line(x, names)
        given: dict[str, int] = {}
        for o in open_:
            given[o[4]] = given.get(o[4], 0) + 1
        people = []
        for u, s in seats.items():
            have = [i["id"] for i in inis.values() if s["user_id"] in i["owners"]]
            people.append({**s, "initiatives": have, "gave": given.get(u, 0),
                           **{k: sum(inis[i]["n"][k] for i in have) for k in ("unprioritised", "not_started", "in_progress", "blocked", "signoff", "verify", "overdue")},
                           "activity": acts(u)})
        order = {"stream_lead": 0, "risk_lead": 1, "risk_team": 2, "member": 3}
        people.sort(key=lambda x: (order[x["role"]], x["display_name"].lower()))

        swci_people: dict[str, dict] = {}
        for a, u, default in leads:
            if a in apps:
                x = swci_people.setdefault(u, {"user_id": u, "display_name": names.get(u, u), "lead_of": [], "covers": []})
                x["lead_of" if default else "covers"].append(apps[a])
        head = {a: u for a, u, default in leads if default}
        # Work for nobody in particular is the lead's. Sorted into people once, not once per person.
        of: dict[str, list] = {}
        for o in open_:
            of.setdefault(o[3] or head.get(o[0]), []).append(o)
        did: dict[str, int] = {}
        for a, w in done:
            did[w or head.get(a)] = did.get(w or head.get(a), 0) + 1
        for u, x in swci_people.items():
            mine = of.get(u, [])
            wait = [o for o in mine if o[1] in REPORTED or o[1] == "verify"]
            todo = [o for o in mine if o not in wait]
            x.update({"open": len(mine), "not_started": sum(o[1] == "assigned" for o in todo), "in_progress": sum(o[1] == "in_progress" for o in todo),
                      "blocked": sum(o[1] == "blocked" for o in todo), "overdue": sum(o[2] < t0 for o in todo), "waiting": len(wait),
                      "done": did.get(u, 0), "next_due": min((o[2] for o in todo), default=None), "activity": acts(u)})
            x["next_due"] = x["next_due"].isoformat() if x["next_due"] else None
            x["lead_of"].sort(key=lambda a: a["swci"])
            x["covers"].sort(key=lambda a: a["swci"])
        known = set(seats) | set(swci_people)
        return {"days": days, "people": people, "leads": sorted(swci_people.values(), key=lambda x: (-x["overdue"], -x["blocked"], -x["open"], x["display_name"].lower())),
                "initiatives": list(inis.values()), "feed": [line(x) for x in upd if x["actor"].lower() in known][:FEED],
                "to_sign": sum(o[1] in REPORTED for o in open_), "to_verify": sum(o[1] == "verify" for o in open_)}
