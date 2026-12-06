"""Every initiative row with its one status: Explorer, Control Tower and the work reports.

A row's status is the state of its prioritised work; the row's own status column
only says whether it is finished. Visibility is the row visibility of
initiative_data; what the caller may do is decided by work_priority.
"""
from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy import and_, func, or_, select, true
from sqlalchemy.engine import Connection

from app.core.context import today
from app.db.tables import application, initiative, initiative_item, work_priority as wp
from app.security.principal import Principal
from app.services import streams
from app.services.health import RANK, health, recent_start

STAGES = {"unprioritised": "Not prioritised", "not_started": "Not started", "in_progress": "In progress",
          "blocked": "Blocked", "signoff": "To sign off", "verify": "Verify", "done": "Done"}
MAX_ROWS = 100000
WEEKS = 8          # how far Control Tower looks ahead (due) and back (finished)
REPORTED = ("completed", "affirmed", "closed")
FLAGS = ["overdue", "can_sign", "can_verify", "can_complete", "can_manage", "mine"]
PLAIN = ["item", "detail", "lead", "stage", "status", "due_date", "row_due", "rank", "note", "last_comment", "work_id", "work_version", "external_status", "external_note", "updated_at"]


def stage_of(row_status: str, work: dict | None) -> str:
    """work: the row's open priority, or else its last signed-off one."""
    if work and work["state"] == "open":
        st = work["status"]
        return "signoff" if st in REPORTED else "not_started" if st == "assigned" else st
    if row_status == "done" or (work and work["status"] == "closed"):     # closed = agreed not needed
        return "done"
    return "unprioritised"


def latest_work(conn: Connection, *conds) -> dict[tuple[int, int], dict]:
    """(row id, application id) -> its open priority, or the last one signed off."""
    out: dict[tuple[int, int], dict] = {}
    q = select(wp.c.id, wp.c.ref_id, wp.c.application_id, wp.c.state, wp.c.status, wp.c.due_date).where(
        wp.c.kind == "item", wp.c.state.in_(["open", "done"]), *conds).order_by(wp.c.id)
    for i, ref, app, state, st, due in conn.execute(q).all():
        k = (ref, app)
        if k not in out or out[k]["state"] != "open":
            out[k] = {"id": i, "state": state, "status": st, "due_date": due}
    return out


def late(stage: str, due, t0) -> bool:
    return bool(due and due < t0 and stage not in ("done", "signoff", "verify"))


class Explorer:
    def __init__(self, db, idata, prio):
        self.db, self.idata, self.prio = db, idata, prio

    def _rows(self, conn, p: Principal, *, closed: bool = True, lean: bool = False, part: str = "", scope=None, ini: int | None = None) -> list[dict]:
        """lean: without the rows' own values, for counting. scope: (SWCIs, initiatives) conditions to use instead of
        the caller's own (crews: their crews' SWCIs, whatever else the caller may see)."""
        cols = [initiative_item] if not lean else [initiative_item.c[k] for k in ("id", "initiative_id", "application_id", "status", "due_date", "updated_at")]
        q = select(*cols, initiative.c.name.label("ini_name"), initiative.c.color.label("ini_color"), application.c.swci,
                   application.c.name.label("app_name"), application.c.stream_id.label("app_stream"), application.c.crew.label("app_crew")).select_from(
            initiative_item.join(initiative, initiative.c.id == initiative_item.c.initiative_id)
            .join(application, application.c.id == initiative_item.c.application_id)).where(
            initiative.c.active == True, initiative.c.archived_at.is_(None))  # noqa: E712
        if not closed:
            q = q.where(func.coalesce(initiative.c.status, "active") != "complete")
        if ini is not None:
            q = q.where(initiative_item.c.initiative_id == ini)
        if part:        # not read at all if it can't be in this part; stage_of still decides
            given = select(wp.c.id).where(wp.c.kind == "item", wp.c.state == "open", wp.c.ref_id == initiative_item.c.id,
                                          wp.c.application_id == initiative_item.c.application_id).exists()
            not_done = initiative_item.c.status != "done"
            q = q.where({"todo": and_(not_done, ~given), "open": or_(not_done, given), "done": ~given}[part])
        for sc in (scope or (self.idata._scope(p), streams.initiatives(p))):
            if sc is not None:
                q = q.where(sc)
        got = conn.execute(q.order_by(application.c.swci, initiative.c.priority, initiative_item.c.id).limit(MAX_ROWS))
        keys = list(got.keys())
        return [dict(zip(keys, r)) for r in got.all()]

    def rows(self, p: Principal, *, closed: bool = False, part: str = "", ini: int | None = None) -> dict:
        """Explorer's rows. Those of closed (complete) initiatives only with ``closed``, for reports.
        part: "todo" = not prioritised, "open" = everything not done, "done" = the rest; "" = all."""
        with self.db.read() as conn:
            rows, works, t0 = self._rows(conn, p, closed=closed, part=part, ini=ini), latest_work(conn), today()
            schemas, leads, led, admin = self.prio._schemas(conn), self.prio._leads(conn), self.prio._led(conn, p), self.prio._is_admin(p)
            led, seats = led | self.prio._team(conn, p), streams.ids(conn, p)
            from app.db.tables import initiative_owner
            owned = {i for i, in conn.execute(select(initiative_owner.c.initiative_id).where(
                func.lower(initiative_owner.c.user_id) == p.user_id.lower())).all()} if not admin else set()
            cut = len(rows) == MAX_ROWS
            if part:
                st_of = lambda r: stage_of(r["status"], works.get((r["id"], r["application_id"])))
                keep = {"todo": lambda x: x == "unprioritised", "open": lambda x: x != "done", "done": lambda x: x == "done"}[part]
                rows = [r for r in rows if keep(st_of(r))]
            ids = [] if part == "todo" else [w["id"] for r in rows if (w := works.get((r["id"], r["application_id"])))]
            if len(ids) > 4000:     # nearly all of them: one query is faster than many
                want, va = set(ids), streams.apps(p)
                q = self.prio._select().where(wp.c.kind == "item", wp.c.state.in_([part] if part == "open" else ["open", "done"]))
                got = [r for r in conn.execute(q if va is None else q.where(va)).mappings().all() if r["id"] in want]
                want -= {r["id"] for r in got}
                if want:            # rows of their own in other streams
                    got += [r for r in conn.execute(q).mappings().all() if r["id"] in want]
            else:
                got = [r for i in range(0, len(ids), 1000) for r in conn.execute(self.prio._select().where(wp.c.id.in_(ids[i:i + 1000]))).mappings().all()]
            full = {o["id"]: o for o in self.prio._out(conn, p, got)}
            items = []
            for r in rows:
                w = works.get((r["id"], r["application_id"]))
                o = full.get(w["id"]) if w else None
                st, attrs = stage_of(r["status"], w), json.loads(r["attributes"] or "{}")
                live = o if w and w["state"] == "open" else None
                if st != "done" and not live:
                    o = None                                   # re-opened since: start afresh
                _, fields = self.prio._item_text(attrs, schemas.get(r["initiative_id"]))
                due = w["due_date"] if live else r["due_date"]
                people = leads.get(r["application_id"], [])
                lead = next((x for x in people if x["is_default"]), None)
                stamp = max(x for x in (r["updated_at"].isoformat() + "Z", (o or {}).get("status_at"), (o or {}).get("signed_at")) if x)
                manage = admin or (r["app_stream"] is not None and r["app_stream"] in led) or (
                    r["initiative_id"] in owned and (r["app_stream"] is None or r["app_stream"] in seats))
                items.append({
                    "id": r["id"], "initiative": {"id": r["initiative_id"], "name": r["ini_name"], "color": r["ini_color"]},
                    "application": {"id": r["application_id"], "swci": r["swci"], "name": r["app_name"], "crew": r["app_crew"]}, "stream_id": r["app_stream"],
                    "item": fields[0]["value"] if fields else "Row", "detail": " · ".join(f["value"] for f in fields[1:3]), "attributes": attrs,
                    "lead": (o or {}).get("assignee") or (lead or {}).get("user_id"),
                    "stage": st, "status": o["status"] if o else None, "overdue": late(st, due, t0),
                    "due_date": due.isoformat() if due else None, "row_due": r["due_date"].isoformat() if r["due_date"] else None,
                    "rank": live["rank"] if live else None, "note": o["note"] if o else None, "last_comment": o["last_comment"] if o else None,
                    "work_id": o["id"] if o else None, "work_version": o["version"] if o else None, "can_sign": bool(live and live["can_sign"]),
                    "can_verify": bool(live and live.get("can_verify")), "can_complete": bool(live and live.get("can_complete")),
                    "external_status": r["external_status"], "external_note": r["external_note"],
                    "can_manage": manage, "mine": r["initiative_id"] in owned, "updated_at": stamp})
            apps = {r["application_id"] for r in rows}
            return {"items": items, "stages": STAGES, "truncated": cut,
                    "leads": {a: leads.get(a, []) for a in apps},
                    "can_manage_any": admin or bool(led) or bool(owned)}

    def card(self, p: Principal, iid: int, crews: list[dict], manage_streams: list[int] | None = None) -> dict:
        """One initiative's rows as its board card opens them: by SWCI (each with its rows) and by crew; overdue is a count.
        crews: the crews the caller can see (services/crews.py), for names, people and who may change them."""
        data, t0 = self.rows(p, closed=True, ini=iid), today()
        items, leads = data["items"], data["leads"]
        app_ids = sorted({r["application"]["id"] for r in items})
        with self.db.read() as conn:
            crew_of = dict(conn.execute(select(application.c.id, application.c.crew_id).where(application.c.id.in_(app_ids))).all()) if app_ids else {}
        names = {u["user_id"].lower(): u["display_name"] for ls in leads.values() for u in ls}
        who = lambda u: names.get((u or "").lower(), u) if u else None
        by: dict[int, dict] = {}
        for r in items:
            a = r["application"]
            g = by.setdefault(a["id"], {"application": {"id": a["id"], "swci": a["swci"], "name": a["name"], "stream_id": r["stream_id"]},
                                        "crew_id": crew_of.get(a["id"]), "crew": a["crew"],
                                        "leads": [u["display_name"] for u in leads.get(a["id"], [])],
                                        "rows": 0, "stages": {}, "overdue": 0, "next_due": None, "items": []})
            g["rows"] += 1
            g["stages"][r["stage"]] = g["stages"].get(r["stage"], 0) + 1
            row = {"id": r["id"], "item": r["item"], "detail": r["detail"], "stage": r["stage"], "due_date": r["due_date"],
                   "overdue": r["overdue"], "lead": r["lead"], "lead_name": who(r["lead"]), "work_id": r["work_id"]}
            g["items"].append(row)
            if r["overdue"]:
                g["overdue"] += 1
            elif r["due_date"] and r["stage"] not in ("done", "signoff", "verify") and (g["next_due"] is None or r["due_date"] < g["next_due"]):
                g["next_due"] = r["due_date"]
        swcis = sorted(by.values(), key=lambda g: (-g["overdue"], g["application"]["swci"]))
        streams_here = {g["application"]["stream_id"] for g in swcis}
        mine = [c for c in crews if c["stream_id"] in streams_here]
        out_crews = []
        for c in mine:
            gs = [g for g in swcis if g["crew_id"] == c["id"]]
            if not gs and not c["active"]:
                continue
            out_crews.append({**c, "swcis": [g["application"]["id"] for g in gs], "rows": sum(g["rows"] for g in gs),
                              "overdue": sum(g["overdue"] for g in gs)})
        out_crews.sort(key=lambda c: (not c["swcis"], c["name"].lower()))
        loose = [g["application"]["id"] for g in swcis if not g["crew_id"]]
        return {"swcis": swcis, "crews": out_crews, "no_crew": loose, "overdue": sum(g["overdue"] for g in swcis), "stages": STAGES,
                "can_manage_crews": any(c["can_manage"] for c in mine) or bool(set(manage_streams or []) & streams_here),
                "new_crew_streams": sorted(set(manage_streams or []) & streams_here), "as_of": t0.isoformat()}

    def packed(self, p: Principal, part: str = "") -> dict:
        """rows() for the browser: every key and every repeated text once (lib/explorer.ts unpacks it). 4 to 5 times smaller."""
        d = self.rows(p, part=part)
        inis: dict[int, dict] = {}
        apps: dict[int, dict] = {}
        keys: dict[int, list] = {}
        rows = []
        for r in d["items"]:
            i, a = r["initiative"], r["application"]
            inis.setdefault(i["id"], {"name": i["name"], "color": i["color"]})
            apps.setdefault(a["id"], {"swci": a["swci"], "name": a["name"], "stream_id": r["stream_id"], "crew": a["crew"]})
            ks = keys.setdefault(i["id"], [])
            at = r["attributes"]
            for k in at:
                if k not in ks:
                    ks.append(k)
            vals = [at.get(k) for k in ks]
            flags = sum(1 << n for n, k in enumerate(FLAGS) if r[k])
            rows.append([r["id"], i["id"], a["id"], vals, flags, *(r[k] for k in PLAIN)])
        people: dict[str, str] = {}
        leads = {}
        for a, xs in d["leads"].items():
            leads[a] = [[x["user_id"], int(x["is_default"]) | int(x["active"]) << 1 | int(x["has_email"]) << 2] for x in xs]
            people.update({x["user_id"]: x["display_name"] for x in xs})
        return {"v": 1, "flags": FLAGS, "plain": PLAIN, "initiatives": inis, "applications": apps, "keys": keys, "rows": rows, "people": people, "leads": leads,
                "truncated": d["truncated"], "can_manage_any": d["can_manage_any"]}

    memo = None         # api/fast.py: Control Tower and Team need the same numbers

    def tower(self, p: Principal, *, closed: bool = False, scope=None, key: str = "") -> dict:
        """scope and key: a narrower set of SWCIs and initiatives (a crew), and a name for it to be kept under."""
        work = lambda: self._tower(p, closed=closed, scope=scope)
        return self.memo(p, "tower%d%s" % (closed, key), work) if self.memo else work()

    def _tower(self, p: Principal, *, closed: bool = False, scope=None) -> dict:
        """Per SWCI and initiative: how many rows are in each status, for the caller's rows. Closed (complete)
        initiatives count only in what was finished per week, or everywhere with ``closed`` (reports)."""
        with self.db.read() as conn:
            rows, works, t0, leads = self._rows(conn, p, lean=True, scope=scope), None, today(), self.prio._leads(conn)
            q = select(application).order_by(application.c.swci)
            # Admins get None (= every SWCI). Do not call where(None) — that becomes WHERE NULL.
            va = self.prio._visible_apps(conn, p) if scope is None else scope[0]
            if va is not None:
                q = q.where(va)
            swcis = {a["id"]: {"id": a["id"], "swci": a["swci"], "name": a["name"], "stream_id": a["stream_id"], "crew": a["crew"], "leads": leads.get(a["id"], []),
                               "next_due": None, "cells": {}} for a in conn.execute(q).mappings().all()}
            works, moved = self._work_and_moves(conn)
            vi = streams.initiatives(p) if scope is None else scope[1]
            inis: dict[int, dict] = {i["id"]: {"id": i["id"], "name": i["name"], "color": i["color"],
                                               "target_date": i["target_date"].isoformat() if i["target_date"] else None, "total": 0, "done": 0,
                                               "closed": i["status"] == "complete", "_row": i, "_counts": {s: 0 for s in STAGES}, "_overdue": 0, "_moved": None, "_recent": 0}
                                     for i in conn.execute(select(initiative).where(
                                         true() if vi is None else vi, initiative.c.active == True, initiative.c.archived_at.is_(None)).order_by(  # noqa: E712
                                         initiative.c.priority, initiative.c.sort_order, initiative.c.name)).mappings().all()}
            monday = t0 - timedelta(days=t0.weekday())
            for r in rows:
                a, ini = swcis.get(r["application_id"]), inis[r["initiative_id"]]
                if a is None:      # a row they own in someone else's stream
                    a = swcis[r["application_id"]] = {"id": r["application_id"], "swci": r["swci"], "name": r["app_name"], "stream_id": r["app_stream"], "crew": r["app_crew"],
                                                      "leads": leads.get(r["application_id"], []), "next_due": None, "cells": {}}
                w = works.get((r["id"], r["application_id"]))
                st = stage_of(r["status"], w)
                gone = ini["closed"] and not closed
                if gone and st != "done":
                    continue
                live = w is not None and w["state"] == "open"
                due = w["due_date"] if live else r["due_date"]
                if not gone:
                    c = a["cells"].setdefault(r["initiative_id"], {**{s: 0 for s in STAGES}, "overdue": 0, "total": 0})
                    c[st] += 1
                    c["total"] += 1
                    c["overdue"] += late(st, due, t0)
                if due and st in ("unprioritised", "not_started", "in_progress", "blocked"):
                    # 0 = overdue, 1 = this week … WEEKS, then later. Second list: the part nobody has been asked to do.
                    k = 0 if due < t0 else min((due - monday).days // 7 + 1, WEEKS + 1)
                    a.setdefault("due", [0] * (WEEKS + 2))[k] += 1
                    if st == "unprioritised":
                        a.setdefault("due_open", [0] * (WEEKS + 2))[k] += 1
                ini["total"] += 1
                ini["done"] += st == "done"
                ini["_counts"][st] += 1
                ini["_overdue"] += late(st, due, t0)
                m = moved.get((r["id"], r["application_id"]))
                if st == "done" and not w:
                    m = (r["updated_at"].date(), True)          # finished by hand, without prioritised work
                if m and st == "done":
                    back = (monday - (m[0] - timedelta(days=m[0].weekday()))).days // 7
                    if 0 <= back < WEEKS:
                        a.setdefault("fin", [0] * WEEKS)[WEEKS - 1 - back] += 1
                if m:
                    ini["_moved"] = max(ini["_moved"] or m[0], m[0])
                    ini["_recent"] += bool(m[1] and st in ("done", "signoff", "verify") and m[0] > recent_start(t0))
                if live and st not in ("signoff", "verify") and (a["next_due"] is None or due.isoformat() < a["next_due"]):
                    a["next_due"] = due.isoformat()
            for ini in inis.values():
                i, counts = ini.pop("_row"), ini.pop("_counts")
                h = health(created=i["created_at"].date(), target=i["target_date"], complete=i["status"] == "complete", counts=counts,
                           overdue=ini.pop("_overdue"), last_move=ini.pop("_moved"), finished_recent=ini.pop("_recent"), t0=t0)
                ini["health"] = {**h, "rank": RANK[h["health"]]}
            for a in swcis.values():       # most counts are 0: leave them out of what is sent
                a["cells"] = {i: {k: v for k, v in c.items() if v} for i, c in a["cells"].items()}
            return {"initiatives": [i for i in inis.values() if closed or not i["closed"]], "swcis": sorted(swcis.values(), key=lambda a: a["swci"]), "stages": STAGES,
                    "truncated": len(rows) == MAX_ROWS, "as_of": t0.isoformat(), "week": monday.isoformat()}

    @staticmethod
    def _work_and_moves(conn) -> tuple[dict, dict]:
        """latest_work and _moves from one reading of the work."""
        works, moved = {}, {}
        for i, ref, app, state, st, due, assigned, status_at, signed in conn.execute(select(
                wp.c.id, wp.c.ref_id, wp.c.application_id, wp.c.state, wp.c.status, wp.c.due_date, wp.c.assigned_at, wp.c.status_at, wp.c.signed_at).where(
                wp.c.kind == "item", wp.c.state.in_(["open", "done"])).order_by(wp.c.id)).all():
            k = (ref, app)
            if k not in works or works[k]["state"] != "open":
                works[k] = {"id": i, "state": state, "status": st, "due_date": due}
            at = assigned
            if status_at and status_at > at:
                at = status_at
            if signed and signed > at:
                at = signed
            moved[k] = (at.date(), bool(status_at or signed))
        return works, moved

    # ── reports ──────────────────────────────────────────────────────

    COLUMNS = [{"key": k, "label": v} for k, v in (("swci", "SWCI"), ("app_name", "Name"), ("item", "Item"), ("initiative", "Initiative"), ("lead", "Lead"),
                                                   ("status", "Status"), ("due_date", "Due"), ("note", "Latest note"))]

    def report(self, p: Principal, rule: dict) -> tuple[list[dict], list[dict]]:
        """(columns, rows) for a report template of kind ``work``."""
        if rule.get("by_swci"):
            t = self.tower(p, closed=True)
            cols = [{"key": "swci", "label": "SWCI"}, {"key": "app_name", "label": "Name"}, {"key": "lead", "label": "Lead"}] + [
                {"key": k, "label": v} for k, v in STAGES.items()] + [{"key": "overdue", "label": "Overdue"}, {"key": "next_due", "label": "Next due"}]
            return cols, [{"swci": a["swci"], "app_name": a["name"], "lead": next((x["display_name"] for x in a["leads"] if x["is_default"]), "no lead"),
                           "next_due": a["next_due"], "_path": "/work/%d" % a["id"], "_crew": a.get("crew"), "_app": a["id"], "_stream": a["stream_id"],
                           **{k: sum(c.get(k, 0) for c in a["cells"].values()) for k in (*STAGES, "overdue")}} for a in t["swcis"]]
        d, t0 = self.rows(p, closed=True), today()
        names = {x["user_id"]: x["display_name"] for v in d["leads"].values() for x in v}
        end = (t0 + timedelta(days=rule["due_within"])).isoformat() if rule.get("due_within") else None
        out = [i for i in d["items"] if (not rule.get("stages") or i["stage"] in rule["stages"]) and (not rule.get("overdue") or i["overdue"])
               and (not end or (i["due_date"] and t0.isoformat() <= i["due_date"] <= end))]
        out.sort(key=lambda i: (i["due_date"] or "9999", i["application"]["swci"]))
        return self.COLUMNS, [{"swci": i["application"]["swci"], "app_name": i["application"]["name"], "item": i["item"],
                               "initiative": i["initiative"]["name"], "lead": names.get(i["lead"], i["lead"] or "no lead"),
                               "status": STAGES[i["stage"]], "due_date": i["due_date"], "note": i["last_comment"],
                               "_path": "/work/%d" % i["application"]["id"], "_crew": i["application"].get("crew"), "_app": i["application"]["id"], "_stream": i["stream_id"]} for i in out]
