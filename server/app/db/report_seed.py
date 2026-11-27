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
