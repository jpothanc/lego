"""Audit log search: every change across Lego, filterable and exportable.

Entries are resolved to human labels at read time (RSK-00012 · title,
SWCI-1001 · name, field / tag / user names), so the log stays readable
without storing duplicated text — and deleted records still show their id.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta

from sqlalchemy import and_, func, or_, select, true

from app.core.errors import ValidationFailed, field_error
from app.db.engine import Database
from app.db.tables import app_user, application, audit_event, field_definition, risk, tag
from app.security.principal import Principal

ENTITY_LABELS = {
    "risk": "Risk", "application": "Application", "user": "User", "role": "Role permissions",
    "field": "Custom field", "tag": "Tag", "categories": "Category", "severities": "Severity", "statuses": "Status",
    "transition": "Transition", "value_list": "Value list", "saved_view": "Saved view", "import": "Import",
    "notification_setting": "Notification settings", "notification_rule": "Notification rule",
    "email_group": "Email group",
    "report_template": "Report template", "report_schedule": "Report schedule",
    "email": "Email", "initiative": "Initiative", "initiative_item": "Initiative row", "initiative_schema": "Columns", "schema_template": "Column template",
    "work_priority": "Prioritised item", "swci_score": "Score", "team": "Stream", "mail": "Email",
}
MAX_PAGE = 500


def _parse_date(v: str | None, name: str) -> date | None:
    if not v:
        return None
    try:
        return date.fromisoformat(v[:10])
    except ValueError:
        raise ValidationFailed("Invalid date.", [field_error(name, "use YYYY-MM-DD")])


class AuditQuery:
    def __init__(self, db: Database):
        self.db = db

    # A search term matching more records than this is too broad to also
    # pull in "that record's history" — it would turn into a huge IN list and a
    # pathological plan (seen: 5+ minutes for q=RSK at 60k risks). Text matches
    # on the audit rows themselves still apply.
    RECORD_MATCH_CAP = 500

    def _matching_ids(self, conn, q: str) -> tuple[list[str], list[str]]:
        cap = self.RECORD_MATCH_CAP
        rids = [str(r[0]) for r in conn.execute(
            select(risk.c.id).where(or_(risk.c.search_text.contains(q.lower(), autoescape=True),
                                        risk.c.risk_key.contains(q, autoescape=True))).limit(cap + 1))]
        aids = [str(r[0]) for r in conn.execute(
            select(application.c.id).where(or_(application.c.swci.contains(q, autoescape=True),
                                               application.c.name.contains(q, autoescape=True))).limit(cap + 1))]
        return (rids if len(rids) <= cap else []), (aids if len(aids) <= cap else [])

    def _where(self, conn, f: dict):
        conds = []
        if f.get("entity_type"):
            conds.append(audit_event.c.entity_type.in_(f["entity_type"]))
        if f.get("entity_id"):
            conds.append(audit_event.c.entity_id == str(f["entity_id"]))
        if f.get("action"):
            conds.append(audit_event.c.action.in_(f["action"]))
        if f.get("actor"):
            conds.append(func.lower(audit_event.c.actor).in_([a.lower() for a in f["actor"]]))
        d_from, d_to = _parse_date(f.get("from"), "from"), _parse_date(f.get("to"), "to")
        if d_from:
            conds.append(audit_event.c.occurred_at >= datetime.combine(d_from, time.min))
        if d_to:
            conds.append(audit_event.c.occurred_at < datetime.combine(d_to + timedelta(days=1), time.min))
        q = (f.get("q") or "").strip()
        if q:
            like = [audit_event.c.changes.contains(q, autoescape=True), audit_event.c.reason.contains(q, autoescape=True),
                    audit_event.c.entity_id.contains(q, autoescape=True), audit_event.c.actor.contains(q, autoescape=True),
                    audit_event.c.correlation_id == q]
            # "RSK-00012", a risk title or a SWCI also finds that record's history
            # (resolved to a short id list first; skipped when the term is too broad).
            rids, aids = self._matching_ids(conn, q)
            if rids:
                like.append(and_(audit_event.c.entity_type == "risk", audit_event.c.entity_id.in_(rids)))
            if aids:
                like.append(and_(audit_event.c.entity_type == "application", audit_event.c.entity_id.in_(aids)))
            conds.append(or_(*like))
        return and_(true(), *conds)

    def _labels(self, conn, rows: list[dict]) -> dict:
        want: dict[str, set] = {}
        for r in rows:
            want.setdefault(r["entity_type"], set()).add(r["entity_id"])

        def ints(k):
            return [int(x) for x in want.get(k, ()) if str(x).isdigit()]
        out: dict[tuple, dict] = {}
        if ints("risk"):
            for i, k, t in conn.execute(select(risk.c.id, risk.c.risk_key, risk.c.title).where(risk.c.id.in_(ints("risk")))):
                out[("risk", str(i))] = {"label": "%s · %s" % (k, t), "href": "/risks/%d" % i}
        if ints("application"):
            for i, s, n in conn.execute(select(application.c.id, application.c.swci, application.c.name)
                                        .where(application.c.id.in_(ints("application")))):
                out[("application", str(i))] = {"label": "%s · %s" % (s, n), "href": "/applications/%d" % i}
        if ints("field"):
            for i, lbl in conn.execute(select(field_definition.c.id, field_definition.c.label)
                                       .where(field_definition.c.id.in_(ints("field")))):
                out[("field", str(i))] = {"label": lbl, "href": "/admin?tab=fields"}
        if ints("tag"):
            for i, lbl in conn.execute(select(tag.c.id, tag.c.label).where(tag.c.id.in_(ints("tag")))):
                out[("tag", str(i))] = {"label": lbl, "href": "/admin?tab=lists"}
        if want.get("user"):
            for u, n in conn.execute(select(app_user.c.user_id, app_user.c.display_name)
                                     .where(app_user.c.user_id.in_(list(want["user"])))):
                out[("user", u)] = {"label": "%s (%s)" % (n, u), "href": "/admin?tab=users"}
        return out

    def _out(self, r: dict, labels: dict) -> dict:
        lab = labels.get((r["entity_type"], r["entity_id"]), {})
        return {
            "id": r["id"], "at": r["occurred_at"].isoformat() + "Z", "actor": r["actor"], "acted_by": r.get("acted_by"),
            "entity_type": r["entity_type"], "entity_kind": ENTITY_LABELS.get(r["entity_type"], r["entity_type"]),
            "entity_id": r["entity_id"], "entity_label": lab.get("label") or "%s %s" % (
                ENTITY_LABELS.get(r["entity_type"], r["entity_type"]), r["entity_id"]),
            "href": lab.get("href"), "action": r["action"],
            "changes": json.loads(r["changes"]) if r["changes"] else [],
            "reason": r["reason"], "correlation_id": r["correlation_id"],
            "client_ip": r.get("client_ip"), "user_agent": r.get("user_agent"),
        }

    def search(self, p: Principal, f: dict, page: int = 1, page_size: int = 100) -> dict:
        p.require("admin.audit")
        page = max(1, page)
        page_size = max(1, min(MAX_PAGE, page_size))
        with self.db.read() as conn:
            where = self._where(conn, f)
            total = conn.execute(select(func.count()).select_from(audit_event).where(where)).scalar()
            rows = [dict(r) for r in conn.execute(
                select(audit_event).where(where).order_by(audit_event.c.occurred_at.desc(), audit_event.c.id.desc())
                .offset((page - 1) * page_size).limit(page_size)).mappings()]
            labels = self._labels(conn, rows)
            return {"items": [self._out(r, labels) for r in rows], "total": total, "page": page, "page_size": page_size}

    def all_rows(self, p: Principal, f: dict, cap: int = 100000) -> list[dict]:
        p.require("admin.audit")
        with self.db.read() as conn:
            rows = [dict(r) for r in conn.execute(
                select(audit_event).where(self._where(conn, f))
                .order_by(audit_event.c.occurred_at.desc(), audit_event.c.id.desc()).limit(cap)).mappings()]
            labels = self._labels(conn, rows)
            return [self._out(r, labels) for r in rows]

    def facets(self, p: Principal) -> dict:
        p.require("admin.audit")
        with self.db.read() as conn:
            types = [r[0] for r in conn.execute(select(audit_event.c.entity_type).distinct())]
            actions = sorted(r[0] for r in conn.execute(select(audit_event.c.action).distinct()))
            actors = sorted(r[0] for r in conn.execute(select(audit_event.c.actor).distinct()))
            total = conn.execute(select(func.count()).select_from(audit_event)).scalar()
            windows = {}
            for days in (7, 14, 30):
                since = datetime.combine(date.today() - timedelta(days=days), time.min)
                windows["last_%dd" % days] = conn.execute(
                    select(func.count()).select_from(audit_event).where(audit_event.c.occurred_at >= since)
                ).scalar()
        return {"entity_types": [{"value": t, "label": ENTITY_LABELS.get(t, t)} for t in sorted(types, key=lambda t: ENTITY_LABELS.get(t, t))],
                "actions": actions, "actors": actors, "total": total, **windows}
