"""Automatic emails: who gets what, when, once, and only if it is on. Nothing leaves the test."""
from datetime import date, timedelta

import pytest
from sqlalchemy import select, update

from app.core.context import utcnow
from app.db.tables import app_user, initiative_item, mail_queue, notification_setting, work_priority as wp
from app.services import mailer as mailer_mod
from tests.conftest import as_user
from tests.test_work_priority import DUE, MEM, OUT, RL, SW, _do, _prio, _remind, _shift, mails, w  # noqa: F401 - fixtures

S = "/api/v1/admin/notifications/settings"


@pytest.fixture()
def out(w, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer_mod, "send_email", lambda cfg, **kw: sent.append(kw))
    monkeypatch.delenv("LEGO_BASE_URL", raising=False)
    _set(w, email_enabled=True, base_url="https://lego.uat.test/")
    for u in ("rt.one", "rt.two"):
        assert w["c"].post("/api/v1/admin/users", json={"user_id": u, "display_name": u.upper(), "email": u + "@x.test", "role": "risk_member"}).status_code == 201
        assert w["c"].post("/api/v1/streams/%d/members" % w["at"]["id"], json={"user_id": u}).status_code == 200
    return sent


def _set(w, **kw):
    r = w["c"].patch(S, json=dict(kw, version=w["c"].get(S).json()["version"]))
    assert r.status_code == 200, r.text
    return r.json()


def _flush(w):
    return w["c"].app.state.services.mailer.flush(settle_s=0)


def _status(w):
    with w["db"].read() as conn:
        return [tuple(r) for r in conn.execute(select(mail_queue.c.kind, mail_queue.c.recipient, mail_queue.c.status).order_by(mail_queue.c.id))]


def _to(out):
    return sorted(m["to"][0].lower() for m in out)


# ── settings ─────────────────────────────────────────────────────────

def test_settings_are_checked_and_for_admins_only(w):
    c = w["c"]
    s = c.get(S).json()
    assert (s["mail_initiative"], s["mail_work"], s["mail_reminders"], s["remind_before"], s["remind_every"], s["remind_late_every"]) == (True, True, True, 5, 1, 1)
    assert not s["email_enabled"]                                           # nothing is sent until an admin says so
    for bad in ({"base_url": "lego.test"}, {"base_url": "javascript:alert(1)"}, {"base_url": 'https://x"><b>'}, {"remind_before": 61}, {"remind_every": 0},
                {"remind_late_every": -1}, {"from_address": "a@b\nBcc: x@y"}):
        assert c.patch(S, json=dict(bad, version=s["version"])).status_code == 422, bad
    assert c.patch(S, json={"mail_work": False, "version": s["version"]}, headers=RL).status_code == 403
    for u in ("log", "sample/work"):
        assert c.get("/api/v1/admin/mail/" + u, headers=RL).status_code == 403
    assert c.post("/api/v1/admin/mail/test", json={"to": "a@b.c"}, headers=RL).status_code == 403
    assert _set(w, base_url="https://lego.test/app/")["base_url"] == "https://lego.test/app"
    assert "base_url" in c.get("/api/v1/audit?page_size=5").text            # changes are audited


def test_the_servers_own_link_wins(w, out, monkeypatch):
    monkeypatch.setenv("LEGO_BASE_URL", "https://lego.prod.test/")
    assert w["c"].get(S).json()["base_url_env"] == "https://lego.prod.test"
    assert "https://lego.prod.test/" in w["c"].get("/api/v1/admin/mail/sample/initiative").json()["html"]


def test_samples_and_test_email(w, out):
    for k in ("initiative", "work", "reminder"):
        x = w["c"].get("/api/v1/admin/mail/sample/" + k).json()
        assert "https://lego.uat.test" in x["html"] and "data:image/png" in x["html"] and x["subject"].startswith("Lego")
    assert w["c"].get("/api/v1/admin/mail/sample/nope").status_code == 404
    for bad in ("", "a@b, c@d", "a@b\nc"):
        assert w["c"].post("/api/v1/admin/mail/test", json={"to": bad}).status_code == 422
    assert w["c"].post("/api/v1/admin/mail/test", json={"to": "me@x.test"}).status_code == 200
    assert out[0]["to"] == ["me@x.test"] and "cid:" in out[0]["html"] and _status(w)[-1][2] == "sent"


# ── initiative assigned ──────────────────────────────────────────────

def test_assigning_an_initiative_emails_the_assignee_with_a_link(w, out):
    c = w["c"]
    i = c.post("/api/v1/initiatives", json={"name": "Vault <move>", "note": "Why & how", "owners": ["rt.one"], "target_date": DUE,
                                            "links": [{"label": "Plan", "url": "https://plan.test/a"}]}).json()
    assert i["emailed"] == ["rt.one@x.test"] and out == []                   # saved first, sent by the queue
    assert _flush(w)["sent"] == 1 and _flush(w)["sent"] == 0
    m = out[0]
    assert m["to"] == ["rt.one@x.test"] and "https://lego.uat.test/initiatives/%d" % i["id"] in m["html"] and m["html"].count("https://lego.uat.test/initiatives/%d" % i["id"]) == 1
    assert "Vault &lt;move&gt;" in m["html"] and "<move>" not in m["html"] and "Why &amp; how" in m["html"] and "&amp;amp;" not in m["html"]
    assert "https://plan.test/a" in m["html"] and "Vault <move>" in m["subject"] and "/initiatives/%d" % i["id"] in m["body"]
    # adding one person tells only that person; saving again tells nobody
    r = c.patch("/api/v1/initiatives/%d" % i["id"], json={"owners": ["rt.one", "rt.two"], "version": i["version"]}).json()
    assert r["emailed"] == ["rt.two@x.test"]
    assert c.patch("/api/v1/initiatives/%d" % i["id"], json={"note": "x", "version": r["version"]}).json()["emailed"] == []


def test_initiative_email_follows_the_switch_and_the_choice_made(w, out):
    c = w["c"]
    _set(w, mail_initiative=False)
    assert c.post("/api/v1/initiatives", json={"name": "First", "owners": ["rt.one"]}).json()["emailed"] == []
    assert c.post("/api/v1/initiatives", json={"name": "Second", "owners": ["rt.one"], "email": True}).json()["emailed"] == ["rt.one@x.test"]
    _set(w, mail_initiative=True)
    assert c.post("/api/v1/initiatives", json={"name": "Third", "owners": ["rt.one"], "email": False}).json()["emailed"] == []
    _set(w, email_enabled=False)
    assert c.post("/api/v1/initiatives", json={"name": "Fourth", "owners": ["rt.one"], "email": True}).json()["emailed"] == []      # off is off


def test_one_email_for_several_and_none_for_what_was_taken_back(w, out):
    c = w["c"]
    a, b, x = [c.post("/api/v1/initiatives", json={"name": n, "owners": ["rt.one"]}).json() for n in ("Alpha", "Beta", "Gone")]
    c.patch("/api/v1/initiatives/%d" % x["id"], json={"owners": [], "version": x["version"]})
    assert _flush(w)["sent"] == 1 and "2 initiatives" in out[0]["subject"] and "Gone" not in out[0]["body"]
    y = c.post("/api/v1/initiatives", json={"name": "Solo", "owners": ["rt.two"]}).json()
    c.patch("/api/v1/initiatives/%d" % y["id"], json={"owners": [], "version": y["version"]})
    assert _flush(w) == {"sent": 0, "failed": 0, "cancelled": 1} and len(out) == 1


def test_a_risk_lead_assigning_emails_too_and_others_stay_unaffected(w, out):
    with w["db"].begin() as conn:
        conn.execute(update(app_user).where(app_user.c.user_id == "rt.one").values(active=False))
    ok = w["c"].post("/api/v1/initiatives", json={"name": "Zed", "owners": ["rt.two"]}, headers=RL).json()
    assert ok["emailed"] == ["rt.two@x.test"]


def test_initiative_draft_preview_and_manual_send(w, out):
    c, D = w["c"], "/api/v1/initiatives/email/draft"
    d = c.post(D, json={"name": "New one", "owners": ["rt.one"]}, headers=RL).json()
    assert [r["email"] for r in d["recipients"]] == ["rt.one@x.test"] and d["auto"] and d["blocked"] is None and "New one" in d["html"]
    i = c.post("/api/v1/initiatives", json={"name": "Quick", "owners": ["rt.one"]}).json()
    E = "/api/v1/initiatives/%d/email/" % i["id"]
    d = c.post(D + "?id=%d" % i["id"], json={"name": "Quick", "owners": ["rt.one", "rt.two"]}).json()
    assert [r["email"] for r in d["recipients"]] == ["rt.two@x.test"]        # the other already knows
    for h in (SW, MEM, as_user("rt.one", ["risk_member"])):
        assert c.post(E + "preview", json={}, headers=h).status_code == 403 and c.post(D, json={"name": "x", "owners": []}, headers=h).status_code == 403
    p = c.post(E + "preview", json={"message": "Hi <b>there"}, headers=RL).json()
    assert "Hi &lt;b&gt;there" in p["html"] and out == []
    assert c.post(E + "send", json={"confirm_recipients": ["x@x.test"]}, headers=RL).status_code == 409 and out == []
    assert c.post(E + "send", json={"confirm_recipients": ["rt.one@x.test"]}, headers=RL).status_code == 200
    assert out[0]["to"] == ["rt.one@x.test"] and ("manual", "rt.one@x.test", "sent") in _status(w)
    _set(w, email_enabled=False)
    assert "turned off" in c.post(E + "preview", json={}).json()["blocked"] and c.post(E + "send", json={"confirm_recipients": ["rt.one@x.test"]}).status_code == 422


# ── prioritised ──────────────────────────────────────────────────────

def test_prioritising_emails_the_lead_and_group_with_every_detail(w, out):
    r = _prio(w).json()
    assert [e.lower() for e in r["emailed"]] == ["router@x.test", "sw.lead@x.test"] and out == []
    assert _flush(w)["sent"] == 2 and _to(out) == ["router@x.test", "sw.lead@x.test"]
    m = out[0]
    for x in ("AT-1", "Order Router", "RHEL", "Host", "srv1", "OS", "RHEL7", "This week please", "SW.LEAD", (date.today() + timedelta(days=5)).strftime("%d %b %Y")):
        assert x in m["html"] and x in m["body"] or x == "Order Router", x
    assert "R.LEAD prioritised these items" in m["body"] and "Secret detail" not in m["html"] and "https://lego.uat.test/work" in m["html"]
    assert _flush(w)["sent"] == 0


def test_items_link_straight_to_them_when_lego_is_initiatives_only(w, out):
    w["c"].app.state.services.settings.features.risks = False
    ids = _prio(w).json()["ids"]
    _flush(w)
    assert all("https://lego.uat.test/my?item=%d" % i in out[0]["html"] for i in ids)


def test_prioritise_email_can_be_switched_off_or_chosen(w, out):
    _set(w, mail_work=False)
    one = [{"kind": "risk", "ref_id": w["risks"][0]["id"]}]
    two = [{"kind": "item", "ref_id": w["row"]["id"]}]
    assert _prio(w, one).json()["emailed"] == [] and _prio(w, two, email=True).json()["emailed"] != []
    _set(w, mail_work=True)
    assert _prio(w, [{"kind": "risk", "ref_id": w["risks"][1]["id"]}], email=False).json()["emailed"] == []


def test_many_assignments_are_one_email_and_withdrawn_ones_are_left_out(w, out):
    for i in range(3):
        _prio(w, [{"kind": "risk", "ref_id": w["risks"][i]["id"]}])
    with w["db"].read() as conn:
        pid = conn.execute(select(wp.c.id).order_by(wp.c.id)).scalar()
    assert _do(w, pid, "withdraw", {}, RL).status_code == 204
    assert _flush(w)["sent"] == 2 and len(out) == 2 and "2 items" in out[0]["subject"]


def test_new_lead_and_new_date_are_emailed(w, out):
    c = w["c"]
    c.put("/api/v1/work/contacts", json={"application_ids": [w["a"]["id"]], "leads": ["sw.lead", "sw.two"], "default_lead": "sw.lead"}, headers=RL)
    pid = _prio(w).json()["ids"][0]
    _flush(w)
    out.clear()
    U = "/api/v1/work/items/%d" % pid
    v = c.get(U, headers=RL).json()["version"]
    assert c.patch(U, json={"version": v, "assignee": "sw.two"}, headers=RL).status_code == 200
    _flush(w)
    assert "sw.two@x.test" in _to(out) and "sw.lead@x.test" not in _to(out)
    out.clear()
    assert c.patch(U, json={"version": v + 1, "due_date": (date.today() + timedelta(days=20)).isoformat()}, headers=RL).status_code == 200
    _flush(w)
    assert "new date" in out[0]["subject"]
    out.clear()
    assert c.patch(U, json={"version": v + 2, "note": "just a note"}, headers=RL).status_code == 200 and _flush(w)["sent"] == 0


def test_draft_shows_what_prioritising_would_send(w, out):
    b = {"entries": [{"kind": "item", "ref_id": w["row"]["id"]}], "due_date": DUE, "note": "Soon <i>please"}
    d = w["c"].post(w["A"] + "/email/draft", json=b, headers=RL).json()
    assert sorted(r["email"].lower() for r in d["recipients"]) == ["router@x.test", "sw.lead@x.test"] and d["auto"] and "srv1" in d["html"] and "Soon &lt;i&gt;please" in d["html"]
    assert w["c"].get(w["A"], headers=RL).json()["items"] == [] and _status(w) == []         # only a preview
    for h in (SW, MEM, OUT):
        assert w["c"].post(w["A"] + "/email/draft", json=b, headers=h).status_code in (403, 404)
    assert w["c"].post(w["A"] + "/email/draft", json=dict(b, entries=[]), headers=RL).status_code == 422


def test_a_failed_save_leaves_no_email(w, out):
    _prio(w)
    before = len(_status(w))
    assert _prio(w).status_code == 409 and len(_status(w)) == before


# ── the queue ────────────────────────────────────────────────────────

def test_failures_are_retried_later_then_given_up_and_can_be_sent_again(w, out, monkeypatch):
    def boom(cfg, **kw):
        if kw["to"][0].lower().startswith("router"):
            raise RuntimeError("mailbox full")
        out.append(kw)
    monkeypatch.setattr(mailer_mod, "send_email", boom)
    _prio(w)
    assert _flush(w) == {"sent": 1, "failed": 1, "cancelled": 0} and _flush(w)["failed"] == 0       # not again at once
    for _ in range(8):
        with w["db"].begin() as conn:
            conn.execute(update(mail_queue).where(mail_queue.c.status == "failed").values(at=utcnow() - timedelta(minutes=30)))
        _flush(w)
    with w["db"].read() as conn:
        assert conn.execute(select(mail_queue.c.attempts).where(mail_queue.c.status == "failed")).scalar() == mailer_mod.MAX_ATTEMPTS
    x = next(i for i in w["c"].get("/api/v1/admin/mail/log").json()["items"] if i["status"] == "failed")
    assert x["can_retry"] and "mailbox full" in x["detail"]
    monkeypatch.setattr(mailer_mod, "send_email", lambda cfg, **kw: out.append(kw))
    assert w["c"].post("/api/v1/admin/mail/log/%d/retry" % x["id"]).status_code == 200
    assert _flush(w)["sent"] == 1 and len(out) == 2
    assert w["c"].post("/api/v1/admin/mail/log/%d/retry" % x["id"]).status_code == 409


def test_interrupted_is_never_sent_twice_and_old_news_is_dropped(w, out):
    _prio(w)
    with w["db"].begin() as conn:
        ids = [r[0] for r in conn.execute(select(mail_queue.c.id).order_by(mail_queue.c.id))]
        conn.execute(update(mail_queue).where(mail_queue.c.id == ids[0]).values(status="sending", at=utcnow() - timedelta(hours=1)))
        conn.execute(update(mail_queue).where(mail_queue.c.id == ids[1]).values(created_at=utcnow() - timedelta(hours=30)))
    assert _flush(w) == {"sent": 0, "failed": 0, "cancelled": 1} and out == []
    assert sorted(s for _, _, s in _status(w)) == ["cancelled", "failed"]


def test_turning_email_off_holds_what_is_waiting(w, out):
    _prio(w)
    _set(w, email_enabled=False)
    assert _flush(w)["sent"] == 0 and out == []
    _set(w, email_enabled=True)
    assert _flush(w)["sent"] == 2


def test_nothing_waits_long_for_more(w, out):
    _prio(w)
    assert w["c"].app.state.services.mailer.flush()["sent"] == 0              # settling: more may follow
    with w["db"].begin() as conn:
        conn.execute(update(mail_queue).values(at=utcnow() - timedelta(seconds=20)))
    assert w["c"].app.state.services.mailer.flush()["sent"] == 2


# ── reminders ────────────────────────────────────────────────────────

def _days(w, pid, rng):
    """Days before the date on which a reminder went out, moving day by day (same date, so it stays one series)."""
    import app.services.work_priority as m
    real, got, due = m.today, [], date.today() + timedelta(days=10)
    with w["db"].begin() as conn:
        conn.execute(update(wp).where(wp.c.id == pid).values(due_date=due, assigned_at=utcnow() - timedelta(days=30)))
        conn.execute(update(wp).where(wp.c.id != pid).values(state="withdrawn"))
    try:
        for left in rng:
            m.today = lambda left=left: due - timedelta(days=left)
            if _remind(w)["emails"]:
                got.append(left)
            assert _remind(w)["emails"] == 0                                 # never twice on a day
    finally:
        m.today = real
    return got


def test_reminders_start_five_days_before_and_go_daily(w, out):
    pid = _prio(w, email=False).json()["ids"][0]
    assert _days(w, pid, range(9, -4, -1)) == [5, 4, 3, 2, 1, 0, -1, -2, -3]


def test_reminder_timing_is_a_setting(w, out):
    pid = _prio(w, email=False).json()["ids"][0]
    _set(w, remind_before=7, remind_every=2, remind_late_every=3)
    assert _days(w, pid, range(9, -8, -1)) == [7, 5, 3, 1, 0, -1, -4, -7]


def test_reminders_can_stop_at_the_date_or_altogether(w, out):
    pid = _prio(w, email=False).json()["ids"][0]
    _set(w, remind_before=1, remind_late_every=0)
    assert _days(w, pid, range(3, -3, -1)) == [1, 0]
    _set(w, remind_before=30, mail_reminders=False)
    assert _remind(w)["enabled"] is False


def test_reminders_say_everything_and_are_in_the_log(w, out):
    iid = _prio(w, email=False).json()["ids"][1]
    _shift(w, iid, 2)
    _remind(w)
    assert "srv1" in w["mails"][0]["body"] and "Order Router" in w["mails"][0]["html"] and any(k == "reminder" and s == "sent" for k, _, s in _status(w))


def test_done_items_are_not_in_a_waiting_email(w, out):
    _prio(w)
    with w["db"].begin() as conn:
        conn.execute(update(wp).values(status="completed"))
        conn.execute(update(initiative_item).values(status="done"))
        conn.execute(update(notification_setting).values(mail_work=True))
    assert _flush(w) == {"sent": 0, "failed": 0, "cancelled": 2}


# ── the audit ────────────────────────────────────────────────────────

L = "/api/v1/admin/mail/log"


def _age(w, mid, days):
    with w["db"].begin() as conn:
        conn.execute(update(mail_queue).where(mail_queue.c.id == mid).values(at=utcnow() - timedelta(days=days)))


def test_audit_by_period_and_filters(w, out):
    from app.services.mail_queue import record
    with w["db"].begin() as conn:
        for i in range(5):
            record(conn, "reminder" if i % 2 else "work", ["p%d_x@x.test" % i], "Subject %d" % i, "r.lead", ok=i != 4, detail="boom" if i == 4 else None)
    for mid, d in zip(range(1, 6), (0.5, 5, 12, 25, 90)):
        _age(w, mid, d)
    get = lambda **p: w["c"].get(L, params=p).json()     # noqa: E731
    assert [len(get(days=d)["items"]) for d in (1, 7, 17, 30)] == [1, 2, 3, 4] and len(get()["items"]) == 5
    assert get()["counts"] == {"queued": 0, "sent": 4, "failed": 1, "cancelled": 0} and get()["people"] == 4
    x = get(status="failed")
    assert len(x["items"]) == 1 and x["counts"]["sent"] == 4                 # the numbers stay, the list narrows
    assert len(get(kind="reminder")["items"]) == 2 and len(get(kind="reminder,work")["items"]) == 5
    assert len(get(q="p1_x")["items"]) == 1 and get(q="p%")["items"] == [] and len(get(q="subject r.lead 3")["items"]) == 1
    d = date.today() - timedelta(days=5)
    assert 1 <= len(get(since=d.isoformat(), until=d.isoformat())["items"]) <= 2
    assert sum(p["sent"] + p["failed"] for p in get()["per_day"]) == 5
    for bad in ({"days": 0}, {"days": "x"}, {"since": "nope"}):
        assert w["c"].get(L, params=bad).status_code == 422
    assert w["c"].get(L + "/1", headers=RL).status_code == 403 and w["c"].get(L + "/999").status_code == 404


def test_what_was_sent_is_kept_with_its_history(w, out):
    _prio(w)
    _flush(w)
    x = w["c"].get(L + "?days=1").json()["items"][0]
    m = w["c"].get(L + "/%d" % x["id"]).json()
    assert "srv1" in m["html"] and "cid:" not in m["html"] and "data:image/png" in m["html"] and m["recipients"][0]["email"] == x["recipient"]
    assert [e["action"] for e in m["events"]] == ["sent"] and x["actor_name"] == "R.LEAD"
    text = w["c"].get("/api/v1/audit?entity_type=email&page_size=50").text    # also in the append-only trail
    assert "sw.lead@x.test" in text.lower() and '"email"' in text


def test_every_way_of_sending_is_audited(w, out, monkeypatch):
    from app.services import report_service
    c = w["c"]
    monkeypatch.setattr(report_service, "send_email", lambda cfg, **kw: out.append(kw))
    _prio(w)
    _flush(w)
    c.post(w["A"] + "/email/send", json={"confirm_recipients": [r["email"] for r in c.post(w["A"] + "/email/preview", json={}).json()["recipients"]]})
    c.post("/api/v1/admin/mail/test", json={"to": "me@x.test"})
    with w["db"].begin() as conn:
        conn.execute(update(wp).values(assigned_at=utcnow() - timedelta(days=9)))
    _remind(w)
    t = c.get("/api/v1/reports/templates").json()["items"][0]
    c.post("/api/v1/reports/templates/%d/send" % t["id"], json={"email_groups": ["router"], "dry_run": False})
    kinds = {i["kind"] for i in c.get(L).json()["items"]}
    assert {"work", "manual", "test", "reminder", "report"} <= kinds
    with w["db"].read() as conn:
        from app.db.tables import audit_event
        n = conn.execute(select(audit_event.c.id).where(audit_event.c.entity_type == "email")).all()
    assert len(n) == len(c.get(L).json()["items"])


def test_many_items_are_rows_and_stay_small(w, out):
    from app.services.work_priority import MAIL_ITEMS
    svc, base = w["c"].app.state.services.prio, "https://lego.uat.test"
    one = {"id": 1, "kind": "item", "application_id": 1, "swci": "AT-1", "app_name": "Order Router", "label": "RHEL", "title": "srv", "due_date": date.today(), "rank": 1, "note": "Same note",
           "status": "assigned", "assignee": "a", "assignee_name": "Ann", "initiative": "RHEL", "fields": [{"label": "Host", "value": "srv<1>"}, {"label": "OS", "value": "RHEL7"}]}
    rows = [dict(one, id=i, swci="AT-%d" % (i % 4), fields=[dict(one["fields"][0], value="srv<%d>" % i)] + [{"label": "Column %d" % k, "value": "some value %d" % k} for k in range(8)]) for i in range(100)]
    m = svc.work_mail(rows, "work", base=base, preview=False)
    assert len(m["html"].encode()) < 95_000 and "and %d more" % (100 - MAIL_ITEMS) in m["html"]      # Gmail cuts emails at 102 KB
    assert m["html"].count("Same note") == m["html"].count("Ann") == 1 and "srv&lt;3&gt;" in m["html"] and "srv<3>" not in m["html"]
    a, b = dict(one), dict(one, id=2, note="Other <b>", assignee_name="Ben")
    m = svc.work_mail([a, b], "work", base=base, preview=False)["html"]
    assert "Ann" in m and "Ben" in m and "Other &lt;b&gt;" in m and ">Lead<" in m
    assert ">Status<" in svc.work_mail([a, b], "reminder", base=base, preview=False)["html"] and "OS" in svc.work_mail([a], "work", base=base, preview=False)["html"]
