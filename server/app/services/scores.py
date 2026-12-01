"""SWCI scores by quarter, half year and year (rules: services/scoring.py).

A running period is worked out live. Some days after it ends it is frozen, so later
edits can't rewrite it. Only admins, the risk team and stream leads see the ranking;
a SWCI lead sees their own SWCIs and the reasons, never anybody else's.
"""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta

from sqlalchemy import and_, func, insert, or_, select
from sqlalchemy.exc import IntegrityError

from app.core.context import today, utcnow
from app.core.errors import Forbidden, NotFound, ValidationFailed, field_error
from app.db.tables import (app_user, application, audit_event, initiative, initiative_item, swci_lead, swci_score, swci_score_note,
                           work_priority as wp, work_update)
from app.security.principal import Principal
from app.services import audit, scoring, streams
from app.services.inbox import notify

log = logging.getLogger("lego.scores")
FREEZE_AFTER = 3            # days after the end: last reports get in, then it is fixed
TREND = {"quarter": 8, "half": 6, "year": 4}
KINDS = ("quarter", "half", "year")
MAX_NOTE = 2000


class Scores:
    def __init__(self, db, prio):
        self.db, self.prio = db, prio

    # ── who ──────────────────────────────────────────────────────────

    def _can_rank(self, conn, p: Principal) -> bool:
        return not p.is_swci_lead and (self.prio._is_admin(p) or bool(self.prio._led(conn, p) | self.prio._team(conn, p)))

    def can_rank(self, p: Principal) -> bool:
        with self.db.read() as conn:
            return self._can_rank(conn, p)

    def _apps(self, conn, p: Principal) -> list[dict]:
        """SWCIs the caller may compare: all for admins, otherwise those of the streams they lead or are risk team in."""
        q = select(application.c.id, application.c.swci, application.c.name, application.c.stream_id).order_by(application.c.swci)
        if not streams.everything(p):
            q = q.where(application.c.stream_id.in_(streams.mine(p) if self.prio._is_admin(p) else (self.prio._led(conn, p) | self.prio._team(conn, p)) or {-1}))
        return [dict(r) for r in conn.execute(q).mappings()]

    def _one(self, conn, p: Principal, app_id: int) -> dict:
        a = conn.execute(select(application.c.id, application.c.swci, application.c.name, application.c.stream_id)
                         .where(application.c.id == app_id)).mappings().first()
        mine = app_id in self.prio._my_apps(conn, p)
        if not a or not (mine or (self._can_rank(conn, p) and any(x["id"] == app_id for x in self._apps(conn, p)))):
            raise NotFound("SWCI not found, or its score is not visible to you.")
        return dict(a)

    @staticmethod
    def _key(key: str | None) -> str:
        key = (key or scoring.key_for(today(), "quarter")).upper()
        try:
            start, _ = scoring.period(key)
        except ValueError:
            raise ValidationFailed("Choose a period like 2026-Q4, 2026-H2 or 2026.", [field_error("period", "unknown period")])
        if start > today():
            raise ValidationFailed("That period hasn't started yet.", [field_error("period", "in the future")])
        return key

    # ── working it out ───────────────────────────────────────────────

    def _rows(self, conn, key: str, app_ids: list[int] | None) -> dict[int, list[dict]]:
        """Per SWCI: the items of a period as they stood at its end (or today, if it is running)."""
        start, end = scoring.period(key)
        t0 = today()
        ended = end < t0
        as_of = end if ended else t0
        due = func.coalesce(wp.c.agreed_due, wp.c.due_date)
        # Earlier items matter only while still open at the time: they are what was carried in overdue.
        q = select(wp, initiative.c.id.label("ini_id"), initiative.c.name.label("ini_name"), initiative.c.priority.label("ini_prio")).select_from(
            wp.outerjoin(initiative_item, and_(wp.c.kind == "item", initiative_item.c.id == wp.c.ref_id))
            .outerjoin(initiative, initiative.c.id == initiative_item.c.initiative_id)).where(
            wp.c.state != "withdrawn", due <= end,
            or_(due >= start, wp.c.state == "open", wp.c.signed_at >= utcnow() - timedelta(days=(t0 - start).days + 1)))
        if app_ids is not None and len(app_ids) <= 900:
            q = q.where(wp.c.application_id.in_(app_ids or [-1]))
        got = conn.execute(q)
        keys = list(got.keys())
        work = [dict(zip(keys, r)) for r in got.all()]
        if app_ids is not None:     # work of other streams is not worth working out
            mine = set(app_ids)
            work = [w for w in work if w["application_id"] in mine]
        ids = [w["id"] for w in work]
        events: dict[int, list] = {}
        for i in range(0, len(ids), 1000):
            for pid, at, actor, action, status in conn.execute(select(
                    work_update.c.priority_id, work_update.c.at, work_update.c.actor, work_update.c.action, work_update.c.status).where(
                    work_update.c.priority_id.in_(ids[i:i + 1000])).order_by(work_update.c.id)).all():
                events.setdefault(pid, []).append(scoring.Event(at, actor or "", action, status))
        out: dict[int, list[dict]] = {}
        for w in work:
            d = w["agreed_due"] or w["due_date"]
            given = scoring.Event(w["assigned_at"], w["assigned_by"], "assigned")
            if given.day > as_of:
                continue
            r = scoring.item(d, given, events.get(w["id"], []), as_of, ended=ended)
            carry = d < start
            if r is None or (carry and (r["finished"] or not r["late"])):
                continue
            moved = bool(w["original_due"] and w["original_due"] != d)
            out.setdefault(w["application_id"], []).append({
                **r, "id": w["id"], "title": w["title"], "label": w["label"], "initiative": w["ini_id"], "initiative_name": w["ini_name"],
                "weight": scoring.WEIGHT.get(w["ini_prio"], 1.0), "due": d.isoformat(), "moved": moved, "assignee": w["assignee"], "carry": carry})
        return out

    def _frozen(self, conn, keys: list[str], app_ids: list[int] | None = None, detail: bool = False) -> dict[tuple[int, str], dict]:
        c = swci_score.c
        q = select(c.id, c.application_id, c.period, c.lead, c.detail, c.rules, c.frozen_at).where(c.period.in_(keys))
        if app_ids is not None and len(app_ids) <= 900:
            q = q.where(c.application_id.in_(app_ids or [-1]))
        out = {}
        for r in conn.execute(q).mappings().all():
            x = json.loads(r["detail"])
            out[(r["application_id"], r["period"])] = {"agg": x["agg"], "rows": x["rows"], "lead": r["lead"],
                                                       "frozen_at": r["frozen_at"].isoformat() + "Z", "rules": r["rules"]}
        return out

    def _period(self, conn, key: str, app_ids: list[int] | None, ini: int | None = None) -> dict[int, dict]:
        """application id -> aggregate, from the frozen score where there is one."""
        fz = {a: x for (a, _), x in self._frozen(conn, [key], app_ids).items()}
        # Once any SWCI is frozen, the whole period is: those without a row had nothing due.
        closed = bool(conn.execute(select(swci_score.c.id).where(swci_score.c.period == key).limit(1)).first())
        live = {} if closed else self._rows(conn, key, app_ids)
        out = {}
        for a in set(fz) | set(live):
            rows = fz[a]["rows"] if a in fz else live[a]
            if ini is not None:
                rows = [r for r in rows if r["initiative"] == ini]
                agg = scoring.aggregate(rows)
            else:
                agg = fz[a]["agg"] if a in fz else scoring.aggregate(rows)
            if rows:
                out[a] = {**agg, "rows": rows, "lead_then": fz[a]["lead"] if a in fz else None, "frozen_at": fz[a]["frozen_at"] if a in fz else None}
        return out

    @staticmethod
    def _info(key: str, frozen: bool) -> dict:
        s, e = scoring.period(key)
        return {"key": key, "label": scoring.label(key), "kind": scoring.kind_of(key), "start": s.isoformat(), "end": e.isoformat(),
                "running": e >= today(), "frozen": frozen, "previous": scoring.previous(key), "parts": [
                    {"key": k, "label": lb, "weight": w} for k, lb, w in scoring.PARTS], "min_items": scoring.MIN_ITEMS}

    def _leads(self, conn, ids: list[int]) -> dict[int, dict]:
        want = set(ids)
        return {a: next((x for x in xs if x["is_default"]), None) for a, xs in self.prio._leads(conn, ids[0] if len(ids) == 1 else None).items() if a in want}

    # ── reads ────────────────────────────────────────────────────────

    def ranking(self, p: Principal, key: str | None = None, ini: int | None = None) -> dict:
        with self.db.read() as conn:
            if not self._can_rank(conn, p):
                raise Forbidden("Only admins, the risk team and stream leads see the scorecard.")
            key = self._key(key)
            apps = self._apps(conn, p)
            ids = [a["id"] for a in apps]
            now, before = self._period(conn, key, ids, ini), self._period(conn, scoring.previous(key), ids, ini)
            leads = self._leads(conn, ids)
            items = []
            for a in apps:
                x, b = now.get(a["id"]), before.get(a["id"])
                sc, pr = (x or {}).get("score"), (b or {}).get("score")
                worst = sorted((r for r in (x or {}).get("rows", []) if r["why"]), key=lambda r: (r["on_time"], -r["weight"]))[:3]
                items.append({"application": {k: a[k] for k in ("id", "swci", "name", "stream_id")}, "lead": leads.get(a["id"]),
                              "score": sc, "grade": (x or {}).get("grade"), "previous": pr, "change": sc - pr if sc is not None and pr is not None else None,
                              "items": (x or {}).get("items", 0), "late": (x or {}).get("late", 0), "carried": (x or {}).get("carried", 0),
                              "parts": (x or {}).get("parts") or {}, "why": ["%s: %s" % (r["title"], ", ".join(r["why"])) for r in worst]})
            scored = sorted((i for i in items if i["score"] is not None), key=lambda i: (-i["score"], i["application"]["swci"]))
            rank = 0
            for n, i in enumerate(scored, 1):
                rank = n if n == 1 or i["score"] != scored[n - 2]["score"] else rank
                i["rank"] = rank
            inis = sorted({(r["initiative"], r["initiative_name"]) for x in now.values() for r in x["rows"] if r["initiative"]}, key=lambda t: t[1] or "")
            frozen = bool(conn.execute(select(swci_score.c.id).where(swci_score.c.period == key).limit(1)).first())
            return {"period": self._info(key, frozen), "items": items, "initiatives": [{"id": i, "name": n} for i, n in inis],
                    "average": round(sum(i["score"] for i in scored) / len(scored)) if scored else None}

    def detail(self, p: Principal, app_id: int, key: str | None = None) -> dict:
        with self.db.read() as conn:
            a = self._one(conn, p, app_id)
            key = self._key(key)
            kind = scoring.kind_of(key)
            keys = [key]
            while len(keys) < TREND[kind]:
                keys.append(scoring.previous(keys[-1]))
            # A later period than the one asked for helps to see where it went next.
            got = {k: self._period(conn, k, [app_id]).get(app_id) for k in keys}
            x = got[key] or {**scoring.aggregate([]), "rows": [], "lead_then": None, "frozen_at": None}
            notes = [{"at": n["at"].isoformat() + "Z", "actor": n["actor"], "body": n["body"]} for n in conn.execute(
                select(swci_score_note).where(swci_score_note.c.application_id == app_id, swci_score_note.c.period == key)
                .order_by(swci_score_note.c.id)).mappings()]
            leads = self._leads(conn, [app_id]).get(app_id)
            rows = sorted(x["rows"], key=lambda r: (r["carry"], r["on_time"], -len(r["why"]), r["due"]))
            for r in rows:
                r.pop("initiative", None)
            start = scoring.period(keys[-1])[0]
            people = {n["actor"] for n in notes} | {r["assignee"] for r in rows if r["assignee"]}
            names = {u.lower(): n for u, n in conn.execute(select(app_user.c.user_id, app_user.c.display_name).where(
                func.lower(app_user.c.user_id).in_([u.lower() for u in people] or [""])))}
            frozen = bool(conn.execute(select(swci_score.c.id).where(swci_score.c.period == key).limit(1)).first())
            return {"application": a, "period": self._info(key, frozen), "lead": leads, **{k: x[k] for k in (
                "score", "grade", "items", "late", "carried", "parts", "frozen_at", "lead_then")}, "rows": rows[:300], "notes": notes, "names": names,
                "trend": [{"key": k, "label": scoring.label(k), "score": (got[k] or {}).get("score"), "grade": (got[k] or {}).get("grade"),
                           "items": (got[k] or {}).get("items", 0), "running": scoring.period(k)[1] >= today()} for k in reversed(keys)],
                "lead_changes": self._lead_changes(conn, app_id, start), "can_note": True}

    @staticmethod
    def _lead_changes(conn, app_id: int, start: date) -> list[dict]:
        out = []
        for at, changes in conn.execute(select(audit_event.c.occurred_at, audit_event.c.changes).where(
                audit_event.c.entity_type == "application", audit_event.c.entity_id == str(app_id), audit_event.c.changes.like("%lead%"),
                audit_event.c.occurred_at >= start).order_by(audit_event.c.id)).all():
            for c in json.loads(changes or "[]"):
                if c.get("field") in ("lead", "default_lead") and c.get("old"):
                    out.append({"at": at.date().isoformat(), "old": c["old"], "new": c.get("new")})
        return out[-20:]

    def mine(self, p: Principal) -> dict:
        """The caller's own SWCIs: this quarter so far and the last one. No ranking, no averages."""
        with self.db.read() as conn:
            ids = sorted(self.prio._my_apps(conn, p))
            key = scoring.key_for(today(), "quarter")
            now, before = self._period(conn, key, ids), self._period(conn, scoring.previous(key), ids)
            apps = conn.execute(select(application.c.id, application.c.swci, application.c.name).where(
                application.c.id.in_(ids or [-1])).order_by(application.c.swci)).mappings().all()
            none = {"score": None, "grade": None, "items": 0, "late": 0}
            return {"period": self._info(key, False), "items": [{
                "application": dict(a), **{k: (now.get(a["id"]) or none)[k] for k in none}, "previous": (before.get(a["id"]) or none)["score"]} for a in apps]}

    # ── notes: a lead may dispute, the risk team may answer ──────────

    def note(self, p: Principal, app_id: int, body: dict) -> dict:
        text = (body.get("body") or "").strip()
        if not text or len(text) > MAX_NOTE:
            raise ValidationFailed("Write a note.", [field_error("body", "1 to %d characters" % MAX_NOTE)])
        key = self._key(body.get("period"))
        with self.db.begin() as conn:
            a = self._one(conn, p, app_id)
            conn.execute(insert(swci_score_note).values(application_id=app_id, period=key, at=utcnow(), actor=p.user_id, body=text))
            audit.write(conn, actor=p.user_id, entity_type="application", entity_id=app_id, action="score_note",
                        changes=[{"field": "period", "old": None, "new": key}], reason=text)
            leads = {x[0] for x in conn.execute(select(swci_lead.c.user_id).where(swci_lead.c.application_id == app_id))}
            notify(conn, leads | self.prio._stream_leads(conn, a["stream_id"]), kind="work", risk_id=None, actor=p.user_id,
                   title="%s · note on the %s score" % (a["swci"], scoring.label(key)), body=text[:500])
        return self.detail(p, app_id, key)

    # ── freezing ─────────────────────────────────────────────────────

    def freeze_due(self, t0: date | None = None) -> int:
        """Fix every period that ended FREEZE_AFTER days ago or more and isn't fixed yet. Safe to run often and in parallel."""
        t0 = min(t0 or today(), today())
        with self.db.read() as conn:
            first = conn.execute(select(func.min(func.coalesce(wp.c.agreed_due, wp.c.due_date)))).scalar()
            have = {r[0] for r in conn.execute(select(swci_score.c.period).distinct())}
        n = 0
        if not first:
            return 0
        for kind in KINDS:
            key = scoring.key_for(t0, kind)
            for _ in range(TREND[kind] + 1):
                key = scoring.previous(key)
                start, end = scoring.period(key)
                if end < first:
                    break
                if key in have or (t0 - end).days < FREEZE_AFTER:
                    continue
                n += self._freeze(key)
        return n

    def _freeze(self, key: str) -> int:
        with self.db.read() as conn:
            rows = self._rows(conn, key, None)
            leads = self._leads(conn, list(rows))
        now = utcnow()
        vals = []
        for a, rs in rows.items():
            agg = scoring.aggregate(rs)
            vals.append({"application_id": a, "period": key, "score": agg["score"], "items": agg["items"], "lead": (leads.get(a) or {}).get("user_id"),
                         "detail": json.dumps({"agg": agg, "rows": rs}), "rules": scoring.RULES, "frozen_at": now})
        if not vals:
            return 0
        try:
            with self.db.begin() as conn:       # all or nothing: a period is never half frozen
                conn.execute(insert(swci_score), vals)
                audit.write(conn, actor="system:scores", entity_type="swci_score", entity_id=key, action="frozen",
                            changes=[{"field": "swcis", "old": None, "new": len(vals)}])
        except IntegrityError:
            return 0                            # another process was first
        log.info("scores frozen: %s, %d SWCIs", key, len(vals))
        return len(vals)
