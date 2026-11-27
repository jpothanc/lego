"""Default notification settings + reminder/escalation rules (DB-backed)."""
from __future__ import annotations

import json

from sqlalchemy import insert, select
from sqlalchemy.engine import Connection

from app.core.context import utcnow
from app.db.tables import notification_rule, notification_setting

DEFAULT_RULES = [
    {
        "rule_key": "due_soon_7",
        "name": "Due within 7 days",
        "kind": "due_within",
        "days": 7,
        "min_days_overdue": None,
        "channels": ["email"],
        "recipients": ["remediation_owner", "risk_owner"],
        "cooldown_days": 3,
        "sort_order": 10,
    },
    {
        "rule_key": "overdue_daily",
        "name": "Overdue",
        "kind": "overdue",
        "days": None,
        "min_days_overdue": None,
        "channels": ["email", "teams"],
        "recipients": ["remediation_owner", "risk_owner"],
        "cooldown_days": 1,
        "sort_order": 20,
    },
    {
        "rule_key": "overdue_escalate_7",
        "name": "Overdue 7+ days (escalate)",
        "kind": "overdue",
        "days": None,
        "min_days_overdue": 7,
        "channels": ["email", "teams"],
        "recipients": ["remediation_owner", "risk_owner", "application_owner"],
        "cooldown_days": 7,
        "sort_order": 30,
    },
]


def install_notifications(conn: Connection, actor: str = "system") -> None:
    """Idempotent: creates singleton settings and default rules if missing."""
    now = utcnow()
    if conn.execute(select(notification_setting.c.id).where(notification_setting.c.id == 1)).first() is None:
        conn.execute(insert(notification_setting).values(
            id=1, enabled=False, base_url="http://localhost:5180",
            email_enabled=False, sendmail_path="/usr/sbin/sendmail",
            from_address="lego@example.com",
            smtp_host=None, smtp_port=587, smtp_user=None, smtp_password=None, smtp_use_tls=True,
            teams_enabled=False, teams_webhook_url=None,
            created_at=now, created_by=actor, updated_at=now, updated_by=actor, version=1,
        ))
    existing = {r[0] for r in conn.execute(select(notification_rule.c.rule_key))}
    for rule in DEFAULT_RULES:
        if rule["rule_key"] in existing:
            continue
        conn.execute(insert(notification_rule).values(
            rule_key=rule["rule_key"], name=rule["name"], kind=rule["kind"],
            days=rule["days"], min_days_overdue=rule["min_days_overdue"],
            channels=json.dumps(rule["channels"]), recipients=json.dumps(rule["recipients"]),
            also_notify="[]", email_groups="[]", severities="[]", categories="[]",
            cooldown_days=rule["cooldown_days"], sort_order=rule["sort_order"], active=True,
            created_at=now, created_by=actor, updated_at=now, updated_by=actor, version=1,
        ))
