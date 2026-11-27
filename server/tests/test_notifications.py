"""Reminder / escalation rules — DB-backed config, matching, cooldown."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select, update

from app.core.context import today
from app.db.tables import app_user, notification_delivery, notification_setting, risk, status
from app.services.notify_service import NotifyService
from tests.conftest import as_user


def test_default_rules_seeded(client):
    r = client.get("/api/v1/admin/notifications/rules").json()
    keys = {x["rule_key"] for x in r["items"]}
    assert {"due_soon_7", "overdue_daily", "overdue_escalate_7"} <= keys
    s = client.get("/api/v1/admin/notifications/settings").json()
    assert s["enabled"] is False
    assert s["sendmail_path"] == "/usr/sbin/sendmail"
    assert "smtp_password" not in s


def test_settings_and_rules_are_admin_only(client):
    h = as_user("u", ["user"])
    assert client.get("/api/v1/admin/notifications/settings", headers=h).status_code == 403
    assert client.get("/api/v1/admin/notifications/rules", headers=h).status_code == 403


def test_update_settings_sendmail_and_mask_webhook(client):
    cur = client.get("/api/v1/admin/notifications/settings").json()
    out = client.patch("/api/v1/admin/notifications/settings", json={
        "version": cur["version"], "enabled": True, "email_enabled": True,
        "sendmail_path": "/usr/sbin/sendmail", "from_address": "lego@example.com",
        "teams_enabled": True, "teams_webhook_url": "https://hooks.example/x",
        "base_url": "https://lego.example.com",
    }).json()
    assert out["enabled"] and out["email_enabled"]
    assert out["sendmail_path"] == "/usr/sbin/sendmail"
    assert out["teams_webhook_set"] and "teams_webhook_url" not in out


def test_dry_run_matches_overdue_and_respects_cooldown(seeded, settings):
    # Point an open overdue risk at a seeded user who has email.
    with seeded.begin() as conn:
        open_code = conn.execute(select(status.c.code).where(status.c.is_open == True).limit(1)).scalar()  # noqa: E712
        rid = conn.execute(
            select(risk.c.id).where(risk.c.status_code == open_code, risk.c.due_date.isnot(None)).limit(1)
        ).scalar()
        assert rid
        conn.execute(update(risk).where(risk.c.id == rid).values(
            due_date=today() - timedelta(days=3),
            remediation_owner="a.khan",
            risk_owner="a.khan",
        ))
        conn.execute(update(app_user).where(app_user.c.user_id == "a.khan").values(
            email="a.khan@example.internal"))

    svc = NotifyService(seeded, settings)
    first = svc.run(dry_run=True, force=True)
    assert first["matched_risks"] >= 1
    assert first["emails"] + first["teams"] >= 1

    # Second run within cooldown should skip the same deliveries.
    second = svc.run(dry_run=True, force=True)
    assert second["skipped"] >= 1

    with seeded.read() as conn:
        n = conn.execute(select(notification_delivery.c.id)).all()
        assert len(n) >= 1


def test_create_rule_validation(client):
    bad = client.post("/api/v1/admin/notifications/rules", json={
        "rule_key": "Bad Key", "name": "x", "kind": "due_within", "channels": ["email"],
        "recipients": ["risk_owner"],
    })
    assert bad.status_code == 422

    ok = client.post("/api/v1/admin/notifications/rules", json={
        "rule_key": "due_soon_3", "name": "Due in 3 days", "kind": "due_within", "days": 3,
        "channels": ["email"], "recipients": ["remediation_owner"], "cooldown_days": 1,
    })
    assert ok.status_code == 201
    body = ok.json()
    assert body["rule_key"] == "due_soon_3" and body["days"] == 3

    killed = client.delete(f"/api/v1/admin/notifications/rules/{body['id']}")
    assert killed.status_code == 204


def test_disabled_blocks_live_run(client, db, settings):
    with db.begin() as conn:
        conn.execute(update(notification_setting).where(notification_setting.c.id == 1).values(enabled=False))
    summary = NotifyService(db, settings).run(dry_run=False, force=False)
    assert summary.get("disabled") is True
