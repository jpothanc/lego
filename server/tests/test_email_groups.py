"""Email groups (distribution lists) and notify expansion."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select, update

from app.core.context import today
from app.db.tables import app_user, risk, status
from app.services.notify_service import NotifyService
from tests.conftest import as_user


def test_email_groups_crud(client):
    h = as_user("u", ["user"])
    assert client.get("/api/v1/admin/email-groups", headers=h).status_code == 403

    g = client.post("/api/v1/admin/email-groups", json={
        "group_key": "risk_leads", "name": "Risk leads", "description": "Weekly digests",
    }).json()
    assert g["group_key"] == "risk_leads" and g["member_count"] == 0

    # Seeded admin user a.khan may not exist until samples — create a user first.
    u = client.post("/api/v1/admin/users", json={
        "user_id": "lead.one", "display_name": "Lead One", "email": "lead.one@example.internal", "role": "user",
    }).json()
    m = client.post(f"/api/v1/admin/email-groups/{g['id']}/members", json={
        "kind": "user", "user_id": u["user_id"],
    }).json()
    assert m["kind"] == "user" and m["user_id"] == "lead.one"

    m2 = client.post(f"/api/v1/admin/email-groups/{g['id']}/members", json={
        "kind": "email", "email": "shared@example.internal",
    }).json()
    assert m2["email"] == "shared@example.internal"

    bulk = client.post(f"/api/v1/admin/email-groups/{g['id']}/members/bulk", json={
        "emails": "a@example.com\nb@example.com\nshared@example.internal\na@example.com\n",
    }).json()
    assert bulk["added"] == 2 and bulk["skipped"] == 1

    detail = client.get(f"/api/v1/admin/email-groups/{g['id']}").json()
    assert len(detail["members"]) == 4  # user + shared + a + b

    listed = client.get("/api/v1/admin/email-groups").json()["items"]
    assert any(x["group_key"] == "risk_leads" and x["member_count"] == 4 for x in listed)

    assert client.delete(f"/api/v1/admin/email-groups/{g['id']}/members/{m['id']}").status_code == 204
    assert client.delete(f"/api/v1/admin/email-groups/{g['id']}").status_code == 204


def test_notify_rule_expands_email_group(sclient, seeded, settings):
    g = sclient.post("/api/v1/admin/email-groups", json={
        "group_key": "escalation_cc", "name": "Escalation CC",
    }).json()
    sclient.post(f"/api/v1/admin/email-groups/{g['id']}/members", json={
        "kind": "email", "email": "ciso@example.internal",
    })

    rules = sclient.get("/api/v1/admin/notifications/rules").json()["items"]
    rule = next(r for r in rules if r["rule_key"] == "overdue_daily")
    sclient.patch(f"/api/v1/admin/notifications/rules/{rule['id']}", json={
        "version": rule["version"], "email_groups": ["escalation_cc"],
        "recipients": [], "also_notify": [], "channels": ["email"],
    })

    with seeded.begin() as conn:
        open_code = conn.execute(select(status.c.code).where(status.c.is_open == True).limit(1)).scalar()  # noqa: E712
        rid = conn.execute(select(risk.c.id).where(
            risk.c.status_code == open_code, risk.c.due_date.isnot(None)).limit(1)).scalar()
        conn.execute(update(risk).where(risk.c.id == rid).values(due_date=today() - timedelta(days=2)))

    summary = NotifyService(seeded, settings).run(dry_run=True, force=True)
    assert summary["emails"] >= 1
    from app.db.tables import notification_delivery
    with seeded.read() as conn:
        recipients = {r[0] for r in conn.execute(select(notification_delivery.c.recipient))}
    assert "ciso@example.internal" in recipients
