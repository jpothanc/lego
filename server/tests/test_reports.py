"""Report templates: preview, email preview, send (dry), schedules."""
from __future__ import annotations

from datetime import datetime

from app.services.report_service import ReportService
from tests.conftest import as_user


def test_list_and_preview_templates(sclient, seeded):
    items = sclient.get("/api/v1/reports/templates").json()["items"]
    assert len(items) >= 4
    keys = {t["template_key"] for t in items}
    assert "overdue_open" in keys and "due_soon_7" in keys
    assert "control_tower" in keys

    tid = next(t["id"] for t in items if t["template_key"] == "all_open")
    preview = sclient.get(f"/api/v1/reports/templates/{tid}/preview").json()
    assert preview["template"]["template_key"] == "all_open"
    assert "total" in preview and "rows" in preview and "email" in preview
    assert "subject" in preview["email"] and "text" in preview["email"]
    html = preview["email"]["html"]
    assert "Lego" in html and "Risk Control Tower" in html
    assert "data:image/png;base64," in html
    assert "<table" in html

    # Non-admin can preview
    h = as_user("viewer", ["user"])
    assert sclient.get("/api/v1/reports/templates", headers=h).status_code == 200
    assert sclient.get(f"/api/v1/reports/templates/{tid}/preview", headers=h).status_code == 200


def test_control_tower_digest_preview(sclient, seeded):
    tid = next(t["id"] for t in sclient.get("/api/v1/reports/templates").json()["items"]
               if t["template_key"] == "control_tower")
    preview = sclient.get(f"/api/v1/reports/templates/{tid}/preview").json()
    assert preview["kind"] == "digest"
    assert "digest" in preview and "kpis" in preview["digest"]
    html = preview["email"]["html"]
    assert "Control Tower" in html
    assert "Open by severity" in html
    assert "Upcoming deadlines" in html
    assert "data:image/png;base64," in html

    g = sclient.post("/api/v1/admin/email-groups", json={
        "group_key": "tower_cc", "name": "Tower CC",
    }).json()
    sclient.post(f"/api/v1/admin/email-groups/{g['id']}/members", json={
        "kind": "email", "email": "tower@example.internal",
    })
    sent = sclient.post(f"/api/v1/reports/templates/{tid}/send", json={
        "email_groups": ["tower_cc"], "dry_run": True,
    }).json()
    assert sent["status"] == "dry_run"
    assert "Control Tower" in sent["email"]["subject"] or "Control Tower" in sent["email"]["html"]


def test_email_preview_and_send_dry(sclient, seeded, settings):
    g = sclient.post("/api/v1/admin/email-groups", json={
        "group_key": "report_cc", "name": "Report CC",
    }).json()
    sclient.post(f"/api/v1/admin/email-groups/{g['id']}/members", json={
        "kind": "email", "email": "reports@example.internal",
    })

    tid = next(t["id"] for t in sclient.get("/api/v1/reports/templates").json()["items"]
               if t["template_key"] == "critical_high_open")

    ep = sclient.post(f"/api/v1/reports/templates/{tid}/email-preview", json={
        "email_groups": ["report_cc"],
    }).json()
    assert ep["recipient_count"] == 1
    assert "reports@example.internal" in ep["recipients"]

    h = as_user("u", ["user"])
    assert sclient.post(f"/api/v1/reports/templates/{tid}/send",
                        json={"email_groups": ["report_cc"], "dry_run": True},
                        headers=h).status_code == 403
    assert sclient.post(f"/api/v1/reports/templates/{tid}/send",
                        json={"email_groups": ["report_cc"], "dry_run": True},
                        headers=as_user("crew.one", ["crew"])).status_code == 403
    assert sclient.get("/api/v1/reports/templates", headers=as_user("crew.one", ["crew"])).status_code == 403
    rm = as_user("risk.team", ["risk_member"])
    assert sclient.get("/api/v1/me", headers=rm).json()["can_report"] is True
    assert sclient.post(f"/api/v1/reports/templates/{tid}/send",
                        json={"email_groups": ["report_cc"], "dry_run": True},
                        headers=rm).status_code == 200

    sent = sclient.post(f"/api/v1/reports/templates/{tid}/send", json={
        "email_groups": ["report_cc"], "dry_run": True,
    }).json()
    assert sent["status"] == "dry_run"
    assert sent["recipient_count"] == 1
    assert "email" in sent

    runs = sclient.get("/api/v1/reports/runs").json()["items"]
    assert any(r["status"] == "dry_run" and r["template_key"] == "critical_high_open" for r in runs)


def test_schedule_crud_and_due(sclient, seeded, settings):
    tid = next(t["id"] for t in sclient.get("/api/v1/reports/templates").json()["items"]
               if t["template_key"] == "due_soon_14")
    g = sclient.post("/api/v1/admin/email-groups", json={
        "group_key": "sched_group", "name": "Sched",
    }).json()
    sclient.post(f"/api/v1/admin/email-groups/{g['id']}/members", json={
        "kind": "email", "email": "sched@example.internal",
    })

    sch = sclient.post("/api/v1/reports/schedules", json={
        "template_id": tid, "name": "Weekly due-soon",
        "cadence": "weekly", "weekday": 0, "hour_local": 9,
        "email_groups": ["sched_group"], "enabled": True, "skip_empty": False,   # sent even when nothing is due
    }).json()
    assert sch["name"] == "Weekly due-soon" and sch["cadence"] == "weekly" and (sch["days"], sch["hours"]) == ([0], [9])

    listed = sclient.get("/api/v1/reports/schedules").json()["items"]
    assert any(x["id"] == sch["id"] for x in listed)

    patched = sclient.patch(f"/api/v1/reports/schedules/{sch['id']}", json={
        "version": sch["version"], "hour_local": 10, "enabled": True,
    }).json()
    assert patched["hour_local"] == 10 and patched["version"] == sch["version"] + 1

    # Force run (dry) via service
    summary = ReportService(seeded, settings).run_due_schedules(dry_run=True, force=True)
    assert any(r["schedule_id"] == sch["id"] and r["status"] == "dry_run" for r in summary["ran"])

    # Hour mismatch → skipped when not forced
    now = datetime.now().replace(hour=(patched["hour_local"] + 1) % 24, minute=0, second=0)
    skipped = ReportService(seeded, settings).run_due_schedules(dry_run=True, force=False, now=now)
    assert skipped["skipped"] >= 1

    assert sclient.delete(f"/api/v1/reports/schedules/{sch['id']}").status_code == 204


def test_monthly_schedule_due(sclient, seeded, settings):
    tid = next(t["id"] for t in sclient.get("/api/v1/reports/templates").json()["items"]
               if t["template_key"] == "all_open")
    g = sclient.post("/api/v1/admin/email-groups", json={
        "group_key": "monthly_cc", "name": "Monthly CC",
    }).json()
    sclient.post(f"/api/v1/admin/email-groups/{g['id']}/members", json={
        "kind": "email", "email": "monthly@example.internal",
    })

    sch = sclient.post("/api/v1/reports/schedules", json={
        "template_id": tid, "name": "Month-end digest",
        "cadence": "monthly", "weekday": 31, "hour_local": 7,
        "email_groups": ["monthly_cc"], "enabled": True,
    }).json()
    assert sch["cadence"] == "monthly" and sch["weekday"] == 31

    # Feb 28 2025 @ 07:00 should match day=31 (clamped to last day)
    now = datetime(2025, 2, 28, 7, 0, 0)
    assert ReportService._schedule_due(sch, now) is True
    assert ReportService._schedule_due(sch, datetime(2025, 2, 27, 7, 0, 0)) is False
    assert ReportService._schedule_due(sch, datetime(2025, 2, 28, 8, 0, 0)) is False

    assert sclient.delete(f"/api/v1/reports/schedules/{sch['id']}").status_code == 204
