"""Default report templates (filter recipes + email copy)."""
from __future__ import annotations

import json

from sqlalchemy import insert, select
from sqlalchemy.engine import Connection

from app.core.context import utcnow
from app.db.tables import report_template

DEFAULT_COLUMNS = [
    {"key": "risk_key", "label": "Risk ID"},
    {"key": "title", "label": "Title"},
    {"key": "severity_code", "label": "Severity"},
    {"key": "status_code", "label": "Status"},
    {"key": "due_date", "label": "Due"},
    {"key": "swci", "label": "SWCI"},
    {"key": "remediation_owner", "label": "Remediation owner"},
]

DEFAULT_TEMPLATES = [
    {
        "template_key": "control_tower",
        "name": "Control Tower digest",
        "description": "KPI snapshot of the tower — open, overdue, severity, top apps, upcoming deadlines.",
        "sort_order": 5,
        "definition": {
            "kind": "digest",
            "subject": "Lego · Control Tower ({open} open · {overdue} overdue)",
            "intro": "Weekly health snapshot of your risk portfolio. Open Control Tower for charts and drill-downs.",
        },
    },
    {
        "template_key": "overdue_open",
        "name": "Overdue open risks",
        "description": "Open items past their due date.",
        "sort_order": 10,
        "definition": {
            "filters": {"open": True, "overdue": True},
            "sort": "due_date",
            "columns": DEFAULT_COLUMNS,
            "subject": "Lego · Overdue open risks ({count})",
            "intro": "Open risks that are past due. Please review and update remediation plans.",
        },
    },
    {
        "template_key": "due_soon_7",
        "name": "Due within 7 days",
        "description": "Open items due in the next week (not yet overdue).",
        "sort_order": 20,
        "definition": {
            "filters": {"open": True, "due_within": 7},
            "sort": "due_date",
            "columns": DEFAULT_COLUMNS,
            "subject": "Lego · Due within 7 days ({count})",
            "intro": "Open risks due in the next 7 days.",
        },
    },
    {
        "template_key": "due_soon_14",
        "name": "Due within 14 days",
        "description": "Open items due in the next two weeks.",
        "sort_order": 30,
        "definition": {
            "filters": {"open": True, "due_within": 14},
            "sort": "due_date",
            "columns": DEFAULT_COLUMNS,
            "subject": "Lego · Due within 14 days ({count})",
            "intro": "Open risks due in the next 14 days.",
        },
    },
    {
        "template_key": "due_soon_30",
        "name": "Due within 30 days",
        "description": "Open items due in the next month.",
        "sort_order": 40,
        "definition": {
            "filters": {"open": True, "due_within": 30},
            "sort": "due_date",
            "columns": DEFAULT_COLUMNS,
            "subject": "Lego · Due within 30 days ({count})",
            "intro": "Open risks due in the next 30 days.",
        },
    },
    {
        "template_key": "critical_high_open",
        "name": "Critical & High open",
        "description": "Open Critical and High severity risks.",
        "sort_order": 50,
        "definition": {
            "filters": {"open": True, "severity": ["CRITICAL", "HIGH"]},
            "sort": "-severity,due_date",
            "columns": DEFAULT_COLUMNS,
            "subject": "Lego · Critical & High open risks ({count})",
            "intro": "Open Critical and High severity risks requiring attention.",
        },
    },
    {
        "template_key": "all_open",
        "name": "All open risks",
        "description": "Full open backlog.",
        "sort_order": 60,
        "definition": {
            "filters": {"open": True},
            "sort": "-severity,due_date",
            "columns": DEFAULT_COLUMNS,
            "subject": "Lego · All open risks ({count})",
            "intro": "Complete list of open risks in your scope.",
        },
    },
]


def _work(key: str, name: str, description: str, order: int, rule: dict, intro: str) -> dict:
    return {"template_key": key, "name": name, "description": description, "sort_order": order,
            "definition": {"kind": "work", "rule": rule, "subject": "Lego · %s ({count})" % name, "intro": intro}}


# Reports on initiative rows and their work (services/explorer.py).
DEFAULT_TEMPLATES += [
    _work("work_by_swci", "Status by SWCI", "One line per SWCI: lead, how many items are in each status, next due.", 1,
          {"by_swci": True}, "Where every SWCI stands."),
    _work("work_overdue", "Overdue work", "Past the date and not reported finished.", 2, {"overdue": True}, "These items are past their date."),
    _work("work_due_14", "Due in the next 2 weeks", "Prioritised or scheduled, not finished.", 3,
          {"due_within": 14, "stages": ["unprioritised", "not_started", "in_progress", "blocked"]}, "Items due in the next two weeks."),
    _work("work_blocked", "Blocked work", "What is blocked, and why.", 4, {"stages": ["blocked"]}, "These items are blocked."),
    _work("work_signoff", "Waiting for sign-off", "Reported by the SWCI lead, waiting for the risk team.", 5,
          {"stages": ["signoff"]}, "These items are waiting for the risk team to sign off."),
    _work("work_verify", "Verify externally", "Accepted by the risk team; confirm the external system then mark complete.", 6,
          {"stages": ["verify"]}, "These items need an external check before they can be marked complete."),
    _work("work_unprioritised", "Not prioritised yet", "Rows nobody has been asked to work on.", 7,
          {"stages": ["unprioritised"]}, "These items have not been prioritised."),
    _work("work_done", "Finished", "Marked complete after external closed, or agreed not needed.", 8, {"stages": ["done"]}, "Finished items."),
]


def install_report_templates(conn: Connection, actor: str = "system") -> None:
    now = utcnow()
    existing = {r[0] for r in conn.execute(select(report_template.c.template_key))}
    for t in DEFAULT_TEMPLATES:
        if t["template_key"] in existing:
            continue
        conn.execute(insert(report_template).values(
            template_key=t["template_key"], name=t["name"], description=t["description"],
            definition=json.dumps(t["definition"]), sort_order=t["sort_order"],
            active=True, system=True,
            created_at=now, created_by=actor, updated_at=now, updated_by=actor, version=1,
        ))
