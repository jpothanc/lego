"""Prioritised work: contacts, access, reporting, sign-off, email and reminders.
Email is always faked here; nothing leaves the test."""
from datetime import date, timedelta

import pytest
from sqlalchemy import update

from app.db.tables import notification_setting, work_priority, work_reminder
from app.services import work_priority as mod
from tests.conftest import as_user

RL, RL2, MEM = as_user("r.lead", ["user"]), as_user("s.lead", ["user"]), as_user("m.ember", ["user"])
SW, SW2, OUT = as_user("sw.lead", ["user"]), as_user("sw.two", ["user"]), as_user("o.ther", ["user"])
DUE = (date.today() + timedelta(days=5)).isoformat()


@pytest.fixture()
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(mod, "send_email", lambda cfg, **kw: sent.append(kw))
    return sent


@pytest.fixture()
def w(client, db, mails):
    c = client
    for u in ("r.lead", "s.lead", "m.ember", "sw.lead", "sw.two", "o.ther"):
        assert c.post("/api/v1/admin/users", json={"user_id": u, "display_name": u.upper(), "email": u + "@x.test"}).status_code == 201
    at = c.post("/api/v1/admin/teams", json={"name": "Agency Trading"}).json()
    ce = c.post("/api/v1/admin/teams", json={"name": "Cash Equities"}).json()
    for t, u, r in ((at, "r.lead", "risk_lead"), (at, "s.lead", "stream_lead"), (at, "m.ember", "member"), (ce, "o.ther", "risk_lead")):
        assert c.post("/api/v1/streams/%d/members" % t["id"], json={"user_id": u, "role": r}).status_code == 200
    assert c.post("/api/v1/crews", json={"stream_id": at["id"], "name": "Crew A"}).status_code == 201
    a = c.post("/api/v1/applications", json={"swci": "AT-1", "name": "Order Router", "stream_id": at["id"], "crew": "Crew A"}).json()
    b = c.post("/api/v1/applications", json={"swci": "CE-1", "name": "Algo", "stream_id": ce["id"]}).json()
    risks = [c.post("/api/v1/risks", json={"title": "Risk %d" % i, "category_code": "OPS", "severity_code": "HIGH", "description": "Secret detail",
                                           "application_ids": [a["id"]]}).json() for i in range(3)]
    ini = c.post("/api/v1/initiatives", json={"name": "RHEL"}).json()
    I = "/api/v1/initiatives/%d" % ini["id"]
    c.put(I + "/schema", json={"version": 0, "key_column": "Host", "columns": [{"label": "OS", "type": "text"}, {"label": "Host", "type": "text"}]})
    row = c.post(I + "/items", json={"application_id": a["id"], "attributes": {"host": "srv1", "os": "RHEL7"}}).json()
    grp = c.post("/api/v1/admin/email-groups", json={"group_key": "router", "name": "Router team"}).json()
    c.post("/api/v1/admin/email-groups/%d/members" % grp["id"], json={"kind": "email", "email": "Router@x.test"})
    assert c.put("/api/v1/work/contacts", json={"application_ids": [a["id"]], "leads": ["sw.lead"], "email_group_id": grp["id"]}, headers=RL).json() == {"changed": 1}
    return {"c": c, "db": db, "a": a, "b": b, "risks": risks, "row": row, "I": I, "grp": grp, "at": at, "ce": ce, "mails": mails,
            "A": "/api/v1/work/applications/%d" % a["id"]}


def _prio(w, entries=None, h=RL, **kw):
    entries = entries or [{"kind": "risk", "ref_id": w["risks"][0]["id"]}, {"kind": "item", "ref_id": w["row"]["id"]}]
    return w["c"].post(w["A"] + "/prioritise", headers=h, json=dict({"entries": entries, "due_date": DUE, "note": "This week please"}, **kw))


def _do(w, pid, path, body, h):
    v = w["c"].get("/api/v1/work/items/%d" % pid, headers=RL2).json()["version"]
    return w["c"].post("/api/v1/work/items/%d/%s" % (pid, path), headers=h, json=dict(body, version=v))


def _email_on(w):
    with w["db"].begin() as conn:
        conn.execute(update(notification_setting).values(enabled=True, email_enabled=True))


def test_contacts_are_central_and_managed_by_the_streams_leads(w):
    c, U = w["c"], "/api/v1/work/contacts"
    x = next(i for i in c.get(U, headers=RL).json()["items"] if i["swci"] == "AT-1")
    assert [l["user_id"] for l in x["leads"]] == ["sw.lead"] and x["crew"] == "Crew A" and x["can_manage"]
    both = {"application_ids": [w["a"]["id"], w["b"]["id"]], "leads": ["sw.two"], "mode": "add"}
    assert c.put(U, json=both, headers=RL).status_code == 403                 # other stream's application: nothing saved
    assert c.put(U, json=both, headers=MEM).status_code == 403 and c.put(U, json=both, headers=SW).status_code == 403
    assert c.put(U, json=both).json() == {"changed": 2}
    items = {i["swci"]: i for i in c.get(U).json()["items"]}
    assert {l["user_id"] for l in items["AT-1"]["leads"]} == {"sw.lead", "sw.two"} and [l["user_id"] for l in items["CE-1"]["leads"]] == ["sw.two"]
    assert c.put(U, json={"application_ids": [w["a"]["id"]], "leads": ["ghost"]}).status_code == 422
    assert c.put(U, json={"application_ids": [w["a"]["id"]], "email_group_id": 999}).status_code == 422
    assert c.put(U, json={"application_ids": [w["a"]["id"]], "crew": ""}).json() == {"changed": 1}
    assert c.get(U, headers=MEM).json()["groups"] == []
    assert c.put(U, json={"application_ids": [w["a"]["id"]], "crew": "Crew B"}).status_code == 422   # not a crew of the stream
    assert "crew" not in c.get("/api/v1/meta").json()["lists"]                                       # crews live under Streams


def test_prioritise_lists_risks_and_rows_of_the_application(w):
    c = w["c"]
    v = c.get(w["A"], headers=RL).json()
    assert {(x["kind"], x["title"]) for x in v["candidates"]} == {("risk", "Risk 0"), ("risk", "Risk 1"), ("risk", "Risk 2"), ("item", "srv1 · RHEL7")}
    for h, code in ((MEM, 403), (SW, 403), (OUT, 404)):
        assert _prio(w, h=h).status_code == code
    r = _prio(w)
    assert r.status_code == 201 and r.json()["notified"] == ["sw.lead"]
    v = c.get(w["A"], headers=RL).json()
    assert len(v["candidates"]) == 2 and [x["rank"] for x in v["items"]] == [1, 2]
    assert _prio(w).status_code == 409                                        # already prioritised
    assert len(c.get(w["A"], headers=RL).json()["items"]) == 2
    assert _prio(w, [{"kind": "risk", "ref_id": w["risks"][1]["id"]}], due_date="2020-01-01").status_code == 422
    assert c.post(w["A"] + "/prioritise", headers=RL, json={"entries": [], "due_date": DUE}).status_code == 422
    foreign = c.post("/api/v1/risks", json={"title": "Other", "category_code": "OPS", "severity_code": "LOW", "application_ids": [w["b"]["id"]]}).json()
    assert _prio(w, [{"kind": "risk", "ref_id": foreign["id"]}]).status_code == 404
    inbox = c.get("/api/v1/inbox", headers=SW).json()["items"]
    assert len(inbox) == 1 and inbox[0]["kind"] == "work" and "AT-1" in inbox[0]["title"]
    ids = [x["id"] for x in v["items"]]
    assert c.put(w["A"] + "/order", json={"ids": ids[::-1]}, headers=RL).status_code == 200
    assert c.put(w["A"] + "/order", json={"ids": ids[:1]}, headers=RL).status_code == 409
    assert c.put(w["A"] + "/order", json={"ids": ids}, headers=SW).status_code == 403
    assert w["mails"] == []                                                   # prioritising never emails by itself


def test_swci_lead_sees_only_prioritised_items(w):
    c = w["c"]
    ids = _prio(w).json()["ids"]
    v = c.get(w["A"], headers=SW).json()
    assert v["candidates"] == [] and not v["can_manage"] and {x["id"] for x in v["items"]} == set(ids)
    d = c.get("/api/v1/work/items/%d" % ids[0], headers=SW).json()
    assert d["subject"]["description"] == "Secret detail" and d["subject"]["href"] is None
    assert c.get("/api/v1/risks/%d" % w["risks"][0]["id"], headers=SW).status_code == 404     # no access to the risk itself
    assert c.get("/api/v1/risks", headers=SW).json()["total"] == 0
    assert c.get(w["I"] + "/items", headers=SW).json()["total"] == 0
    o = c.get("/api/v1/work/overview", headers=SW).json()["items"]
    assert [x["swci"] for x in o] == ["AT-1"] and o[0]["risks"] == o[0]["rows"] == 0 and o[0]["open"] == 2
    for h in (SW2, OUT):                                                      # someone else's SWCI
        assert c.get(w["A"], headers=h).status_code == 404
        assert c.get("/api/v1/work/items/%d" % ids[0], headers=h).status_code == 404
        assert c.get("/api/v1/work/items", headers=h).json()["items"] == []
    assert len(c.get("/api/v1/work/items", headers=MEM).json()["items"]) == 2  # stream people can follow progress
    # Removed as lead: access ends at once.
    c.put("/api/v1/work/contacts", json={"application_ids": [w["a"]["id"]], "leads": []}, headers=RL)
    assert c.get("/api/v1/work/items/%d" % ids[0], headers=SW).status_code == 404


def test_details_disappear_when_the_item_leaves_the_application(w):
    c = w["c"]
    rid, iid = _prio(w).json()["ids"]
    c.patch(w["I"] + "/items/%d" % w["row"]["id"], json={"version": 1, "application_id": w["b"]["id"]})
    k = w["risks"][0]
    c.patch("/api/v1/risks/%d" % k["id"], json={"version": k["version"], "application_ids": [w["b"]["id"]]})
    for pid in (rid, iid):
        assert c.get("/api/v1/work/items/%d" % pid, headers=SW).json()["subject"] is None


def test_report_goes_straight_to_verify_then_closed_externally(w):
    c = w["c"]
    rid, iid = _prio(w).json()["ids"]
    assert _do(w, iid, "report", {"status": "in_progress"}, MEM).status_code == 403
    assert _do(w, iid, "report", {"status": "in_progress"}, SW2).status_code == 404
    assert _do(w, iid, "report", {"status": "in_progress"}, SW).status_code == 200
    for st in ("blocked", "closed"):
        assert _do(w, iid, "report", {"status": st}, SW).status_code == 422   # needs a comment
    assert _do(w, iid, "report", {"status": "nope"}, SW).status_code == 422
    assert _do(w, iid, "report", {"status": "blocked", "comment": "Waiting for change window"}, SW).status_code == 200
    # Reported finished: no separate sign-off, straight to the Risk team's Verify queue; what was reported is kept.
    d = _do(w, iid, "report", {"status": "completed", "comment": "Rebuilt on RHEL9, CHG123"}, SW).json()
    assert d["status"] == "verify" and d["reported_status"] == "completed" and not d["can_sign"] and d["last_comment"].startswith("Rebuilt")
    assert d["can_verify"] is False                                                     # the SWCI lead doesn't verify
    v = _do(w, iid, "external", {"status": "open", "note": "x"}, SW)
    assert v.status_code == 403
    told = [i["title"] for i in c.get("/api/v1/inbox", headers=RL).json()["items"]]
    assert any("please verify externally" in t for t in told)
    assert _do(w, iid, "sign-off", {"accept": True}, RL).status_code == 409             # nothing to sign off any more
    # The SWCI lead may still change it while it waits (say they reported too soon).
    assert _do(w, iid, "report", {"status": "in_progress", "comment": "Not yet, sorry"}, SW).json()["status"] == "in_progress"
    d = _do(w, iid, "report", {"status": "completed", "comment": "Attached"}, SW).json()
    assert d["status"] == "verify" and c.get(w["I"] + "/items").json()["items"][0]["status"] == "todo"
    assert _do(w, iid, "complete", {}, RL).status_code == 409                           # need external closed
    assert _do(w, iid, "external", {"status": "open"}, RL).status_code == 422            # need a reason
    back = _do(w, iid, "external", {"status": "open", "note": "Still in ServiceNow"}, RL).json()
    assert back["status"] == "in_progress" and back["reported_status"] is None
    assert c.get(w["I"] + "/items").json()["items"][0]["external_status"] == "open"
    _do(w, iid, "report", {"status": "completed", "comment": "Closed in ServiceNow"}, SW)
    # Closed externally: done, in one step, and it still says what the SWCI lead reported.
    done = _do(w, iid, "external", {"status": "closed", "note": "CHG123 closed"}, RL).json()
    assert done["state"] == "done" and done["status"] == "completed" and done["signed_by"] == "r.lead" and done["external_status"] == "closed"
    assert done["can_undo_verify"] and _do(w, iid, "complete", {}, RL).status_code == 409
    assert c.get(w["I"] + "/items").json()["items"][0]["status"] == "done"
    assert [u["action"] for u in done["updates"]][:2] == ["completed", "external_closed"]
    assert _do(w, iid, "report", {"status": "in_progress"}, SW).status_code == 409      # finished
    # A risk keeps its own lifecycle and still finishes on sign-off.
    _do(w, rid, "report", {"status": "completed", "comment": "Patched"}, SW)
    assert _do(w, rid, "sign-off", {"accept": True}, RL).json()["state"] == "done"
    k = c.get("/api/v1/risks/%d" % w["risks"][0]["id"]).json()
    assert k["status_code"] == "OPEN"
    assert {x["state"] for x in c.get("/api/v1/work/items", headers=RL).json()["items"]} == {"done"}
    assert any(x["ref_id"] == k["id"] for x in c.get(w["A"], headers=RL).json()["candidates"])   # can be prioritised again
    kinds = [x["kind"] for x in c.get("/api/v1/inbox", headers=RL).json()["items"]]
    assert kinds.count("work") >= 3


def test_nobody_signs_off_their_own_report(w):
    rid, _ = _prio(w).json()["ids"]
    assert _do(w, rid, "report", {"status": "completed", "comment": "I did it"}, RL).status_code == 200
    assert _do(w, rid, "sign-off", {"accept": True}, RL).status_code == 403
    assert _do(w, rid, "sign-off", {"accept": True}, OUT).status_code == 404
    assert _do(w, rid, "sign-off", {"accept": True}, RL2).json()["signed_by"] == "s.lead"


def test_change_withdraw_and_stale_versions(w):
    c = w["c"]
    rid, iid = _prio(w).json()["ids"]
    U = "/api/v1/work/items/%d"
    new = (date.today() + timedelta(days=9)).isoformat()
    assert c.patch(U % rid, json={"version": 1, "due_date": new}, headers=SW).status_code == 403
    assert c.patch(U % rid, json={"version": 1, "due_date": new}, headers=RL).json()["due_date"] == new
    assert c.patch(U % rid, json={"version": 1, "note": "x"}, headers=RL).status_code == 409
    assert c.post(U % iid + "/withdraw", json={"version": 1}, headers=SW).status_code == 403
    assert c.post(U % iid + "/withdraw", json={"version": 1, "comment": "Not needed"}, headers=RL).status_code == 204
    assert c.get(U % iid, headers=SW).status_code == 404


def test_email_preview_then_send(w):
    c, E = w["c"], w["A"] + "/email/"
    _prio(w)
    p = c.post(E + "preview", json={"message": "Please <b>prioritise</b>"}, headers=RL).json()
    addrs = [r["email"] for r in p["recipients"]]
    assert sorted(a.lower() for a in addrs) == ["router@x.test", "sw.lead@x.test"] and p["count"] == 2
    assert "turned off" in p["blocked"] and "<b>prioritise" not in p["html"] and "srv1" in p["text"]
    send = {"confirm_recipients": addrs}
    assert c.post(E + "send", json=send, headers=RL).status_code == 422 and w["mails"] == []     # email is off
    _email_on(w)
    for h in (SW, MEM, OUT):
        assert c.post(E + "send", json=send, headers=h).status_code in (403, 404)
        assert c.post(E + "preview", json={}, headers=h).status_code in (403, 404)
    assert c.post(E + "send", json={"confirm_recipients": ["sw.lead@x.test"]}, headers=RL).status_code == 409
    assert w["mails"] == []
    assert c.post(E + "send", json=send, headers=RL).status_code == 200
    assert len(w["mails"]) == 1 and w["mails"][0]["to"] == sorted(addrs) and "\n" not in w["mails"][0]["subject"]
    acts = [e["action"] for e in c.get("/api/v1/audit?page_size=200").json()["items"]]
    assert "work_emailed" in acts


def test_email_failure_is_reported(w, monkeypatch):
    _prio(w)
    _email_on(w)

    def boom(cfg, **kw):
        raise RuntimeError("no sendmail")
    monkeypatch.setattr(mod, "send_email", boom)
    to = [r["email"] for r in w["c"].post(w["A"] + "/email/preview", json={}, headers=RL).json()["recipients"]]
    r = w["c"].post(w["A"] + "/email/send", json={"confirm_recipients": to}, headers=RL)
    assert r.status_code == 422 and "no sendmail" in r.json()["error"]["message"]
    assert "work_emailed" not in [e["action"] for e in w["c"].get("/api/v1/audit?page_size=200").json()["items"]]


def _remind(w, **kw):
    svc = w["c"].app.state.services.prio
    return svc.reminders(**kw)


def _shift(w, pid, days):
    from app.core.context import utcnow
    with w["db"].begin() as conn:
        conn.execute(update(work_priority).where(work_priority.c.id == pid).values(
            due_date=date.today() + timedelta(days=days), assigned_at=utcnow() - timedelta(days=30)))


def test_reminders_go_once_per_threshold(w):
    rid, iid = _prio(w).json()["ids"]
    _shift(w, rid, 5)
    _shift(w, iid, 40)
    assert _remind(w) == {"dry_run": False, "due": 0, "emails": 0, "failed": 0, "enabled": False} and w["mails"] == []
    _email_on(w)
    assert _remind(w, dry_run=True)["emails"] == 2 and w["mails"] == []
    assert _remind(w)["emails"] == 2
    assert sorted(m["to"][0].lower() for m in w["mails"]) == ["router@x.test", "sw.lead@x.test"] and "Risk 0" in w["mails"][0]["body"]
    assert "srv1" not in w["mails"][0]["body"]
    assert _remind(w)["emails"] == 0                                          # same threshold: once only
    _shift(w, rid, 4)
    assert _remind(w)["emails"] == 2                                          # a moved date is news: remind again
    _shift(w, rid, 2)
    assert _remind(w)["emails"] == 2
    _shift(w, rid, -1)
    assert _remind(w)["emails"] == 2 and "overdue" in w["mails"][-1]["subject"]
    assert _remind(w)["emails"] == 0


def test_no_reminder_once_reported_or_just_assigned(w):
    rid, iid = _prio(w, due_date=(date.today() + timedelta(days=2)).isoformat()).json()["ids"]
    _email_on(w)
    assert _remind(w)["emails"] == 0                                          # assigned today
    for pid in (rid, iid):
        _do(w, pid, "report", {"status": "completed", "comment": "done"}, SW)
        _shift(w, pid, -3)
    assert _remind(w)["emails"] == 0


def test_failed_reminders_retry_and_one_bad_mailbox_does_not_stop_others(w, monkeypatch):
    rid, _ = _prio(w).json()["ids"]
    _shift(w, rid, 1)
    _email_on(w)
    good = []

    def flaky(cfg, to, **kw):
        if to[0].lower().startswith("router"):
            raise RuntimeError("mailbox full")
        good.append(to[0])
    monkeypatch.setattr(mod, "send_email", flaky)
    assert (lambda r: (r["emails"], r["failed"]))(_remind(w)) == (1, 1)
    assert (lambda r: (r["emails"], r["failed"]))(_remind(w)) == (0, 1) and len(good) == 1
    for _ in range(6):
        _remind(w)
    with w["db"].read() as conn:
        assert max(r[0] for r in conn.execute(work_reminder.select().with_only_columns(work_reminder.c.attempts))) == mod.MAX_ATTEMPTS
    monkeypatch.setattr(mod, "send_email", lambda cfg, **kw: good.append("late"))
    assert _remind(w)["emails"] == 0                                          # gave up after the limit


def test_deactivated_leads_are_not_emailed_or_counted(w):
    c = w["c"]
    u = next(x for x in c.get("/api/v1/admin/users").json()["items"] if x["user_id"] == "sw.lead")
    c.patch("/api/v1/admin/users/%d" % u["id"], json={"active": False, "version": u["version"]})
    assert _prio(w).json()["notified"] == []
    p = c.post(w["A"] + "/email/preview", json={}, headers=RL).json()
    assert [r["email"].lower() for r in p["recipients"]] == ["router@x.test"]


# ── default lead, assigned lead, per-item dates ──────────────────────────

C = "/api/v1/work/contacts"


def _two(w, **kw):
    return w["c"].put(C, headers=RL, json=dict({"application_ids": [w["a"]["id"]], "leads": ["sw.lead", "sw.two"]}, **kw))


def _default(w):
    x = next(i for i in w["c"].get(C, headers=RL).json()["items"] if i["swci"] == "AT-1")
    d = [l["user_id"] for l in x["leads"] if l["is_default"]]
    assert len(d) <= 1 and (not x["leads"] or x["leads"][0]["is_default"])      # at most one, listed first
    return d[0] if d else None


def test_default_lead(w):
    c, one = w["c"], [w["a"]["id"]]
    assert _default(w) == "sw.lead"                                            # a single lead is the default
    _two(w)
    assert _default(w) == "sw.lead"                                            # adding someone doesn't change it
    assert _two(w, default_lead="sw.two").json() == {"changed": 1} and _default(w) == "sw.two"
    assert _two(w, default_lead="sw.two").json() == {"changed": 0}
    assert c.put(C, headers=RL, json={"application_ids": one, "default_lead": "SW.LEAD"}).status_code == 200 and _default(w) == "sw.lead"
    for bad in ("m.ember", "ghost"):
        assert c.put(C, headers=RL, json={"application_ids": one, "default_lead": bad}).status_code == 422
    assert c.put(C, headers=SW, json={"application_ids": one, "default_lead": "sw.two"}).status_code == 403
    _two(w, leads=["sw.two"])
    assert _default(w) == "sw.two"                                             # the default left: someone else takes over
    _two(w, leads=["sw.lead"], mode="add", default_lead="sw.lead")
    assert _default(w) == "sw.lead"
    _two(w, leads=[])
    assert _default(w) is None
    _two(w, leads=["sw.two", "sw.lead"])
    assert _default(w) == "sw.two"                                             # first one given


def test_prioritise_for_a_chosen_lead_with_dates_per_item(w):
    c, K = w["c"], w["risks"]
    _two(w)
    d = lambda n: (date.today() + timedelta(days=n)).isoformat()               # noqa: E731
    r = _prio(w, [{"kind": "risk", "ref_id": K[0]["id"]}, {"kind": "risk", "ref_id": K[1]["id"], "assignee": "SW.two", "due_date": d(9)},
                  {"kind": "item", "ref_id": w["row"]["id"], "due_date": d(2)}])
    assert r.json()["notified"] == ["sw.lead", "sw.two"]
    got = [(x["assignee"], x["due_date"]) for x in c.get(w["A"], headers=RL).json()["items"]]
    assert sorted(got) == sorted([("sw.lead", DUE), ("sw.two", d(9)), ("sw.lead", d(2))])
    n1, n2 = (c.get("/api/v1/inbox", headers=h).json()["items"] for h in (SW, SW2))
    assert "2 items for you, first due " + d(2) in n1[0]["title"] and "1 item for you, by " + d(9) in n2[0]["title"]
    assert _prio(w, [{"kind": "risk", "ref_id": K[2]["id"]}], assignee="sw.two").json()["notified"] == ["sw.two"]


def test_bad_lead_or_date_saves_nothing(w):
    c, K = w["c"], w["risks"]
    ok, e = {"kind": "risk", "ref_id": K[0]["id"]}, {"kind": "risk", "ref_id": K[1]["id"]}
    for body, field in (([ok, dict(e, assignee="sw.two")], "entries.1.assignee"), ([ok, dict(e, assignee="m.ember")], "entries.1.assignee"),
                        ([ok, dict(e, due_date="2020-01-01")], "entries.1.due_date")):
        r = _prio(w, body)
        assert r.status_code == 422 and r.json()["error"]["details"][0]["field"] == field
    assert _prio(w, [ok], assignee="sw.two").status_code == 422
    assert c.get(w["A"], headers=RL).json()["items"] == []


def test_other_leads_can_cover_but_mail_and_notices_go_to_the_assigned_one(w):
    c = w["c"]
    _two(w)
    rid, iid = _prio(w, assignee="sw.two").json()["ids"]
    assert c.get("/api/v1/inbox", headers=SW).json()["items"] == []
    assert _do(w, iid, "report", {"status": "in_progress"}, SW).status_code == 200      # cover
    _email_on(w)
    _shift(w, rid, 1)
    _shift(w, iid, 1)
    assert _remind(w)["emails"] == 2
    assert sorted(m["to"][0].lower() for m in w["mails"]) == ["router@x.test", "sw.two@x.test"] and "SW.TWO" in w["mails"][0]["body"]
    p = c.post(w["A"] + "/email/preview", json={}, headers=RL).json()
    assert sorted(r["email"].lower() for r in p["recipients"]) == ["router@x.test", "sw.two@x.test"]


def test_reassign(w):
    c = w["c"]
    _two(w)
    rid, _ = _prio(w).json()["ids"]
    U = "/api/v1/work/items/%d" % rid
    assert c.patch(U, json={"version": 1, "assignee": "sw.two"}, headers=SW).status_code == 403
    assert c.patch(U, json={"version": 1, "assignee": "m.ember"}, headers=RL).status_code == 422
    d = c.patch(U, json={"version": 1, "assignee": "sw.two"}, headers=RL).json()
    assert d["assignee"] == "sw.two" and "Lead sw.lead" in d["updates"][0]["comment"] and len(d["leads"]) == 2
    assert "is now yours" in c.get("/api/v1/inbox", headers=SW2).json()["items"][0]["title"]
    assert "was given to" in c.get("/api/v1/inbox", headers=SW).json()["items"][0]["title"]
    assert c.patch(U, json={"version": 2, "assignee": "sw.two"}, headers=RL).json()["version"] == 2      # no change


def test_work_of_a_lead_who_left_falls_back_to_the_others(w):
    _two(w)
    rid, _ = _prio(w, assignee="sw.two").json()["ids"]
    _two(w, leads=["sw.lead"])
    _email_on(w)
    _shift(w, rid, 1)
    _remind(w)
    assert sorted({m["to"][0].lower() for m in w["mails"]}) == ["router@x.test", "sw.lead@x.test"]


def test_no_lead_yet(w):
    _two(w, leads=[])
    r = _prio(w).json()
    assert r["notified"] == [] and w["c"].get("/api/v1/work/items/%d" % r["ids"][0], headers=RL).json()["assignee"] is None


def test_overview_counts_what_is_not_prioritised_yet(w):
    c = w["c"]

    def todo(h=RL):
        return {x["swci"]: x["todo"] for x in c.get("/api/v1/work/overview", headers=h).json()["items"]}
    item = [{"kind": "item", "ref_id": w["row"]["id"]}]
    assert todo()["AT-1"] == 1
    pid = _prio(w, item).json()["ids"][0]
    assert todo()["AT-1"] == 0
    # a click on Undo: taken back, and it can be prioritised again
    assert c.post("/api/v1/work/items/%d/withdraw" % pid, headers=RL, json={"version": 1, "comment": "Undone"}).status_code == 204
    assert todo()["AT-1"] == 1
    assert _prio(w, item).status_code == 201
    assert "AT-1" not in todo(OUT) and all(v == 0 for v in todo(SW).values())


def test_the_verify_queue_closes_many_externally_or_sends_them_back(w):
    c = w["c"]
    row2 = c.post(w["I"] + "/items", json={"application_id": w["a"]["id"], "attributes": {"host": "srv2", "os": "RHEL7"}}).json()
    ids = _prio(w, [{"kind": "item", "ref_id": w["row"]["id"]}, {"kind": "item", "ref_id": row2["id"]}]).json()["ids"]
    for i in ids:
        assert _do(w, i, "report", {"status": "completed", "comment": "Done here"}, SW).json()["status"] == "verify"   # no sign-off step

    def ref(i):
        return {"id": i, "version": c.get("/api/v1/work/items/%d" % i, headers=RL2).json()["version"]}
    V = "/api/v1/work/verify"
    assert c.post(V, headers=RL, json={"items": [ref(ids[0])], "status": "open"}).status_code == 422          # a reason, please
    # One closes; one changed meanwhile (stale version) and is reported back, not lost.
    r = c.post(V, headers=RL, json={"items": [ref(ids[0]), {"id": ids[1], "version": 1}], "status": "closed", "note": "CHG9 closed"}).json()
    assert r["done"] == [ids[0]] and [f["id"] for f in r["failed"]] == [ids[1]]
    first = c.get("/api/v1/work/items/%d" % ids[0], headers=RL2).json()
    assert first["state"] == "done" and first["external_status"] == "closed" and first["external_note"] == "CHG9 closed"
    # Still open externally: back to the SWCI lead.
    r = c.post(V, headers=RL, json={"items": [ref(ids[1])], "status": "open", "note": "Still open in ServiceNow"}).json()
    assert r["done"] == [ids[1]]
    assert c.get("/api/v1/work/items/%d" % ids[1], headers=RL2).json()["status"] == "in_progress"
    # Someone from another stream can't close anything here.
    _do(w, ids[1], "report", {"status": "completed"}, SW)
    r = c.post(V, headers=OUT, json={"items": [ref(ids[1])], "status": "closed"}).json()
    assert r["done"] == [] and len(r["failed"]) == 1


def test_a_risk_lead_signs_off_many_risks_at_once_or_sends_them_back(w):
    """Prioritised risks still need a lead's sign-off (initiative rows go straight to Verify)."""
    c = w["c"]
    ids = _prio(w, [{"kind": "risk", "ref_id": r["id"]} for r in w["risks"]]).json()["ids"]
    for i in ids:
        assert _do(w, i, "report", {"status": "completed", "comment": "Done here"}, SW).status_code == 200

    def ref(i):
        return {"id": i, "version": c.get("/api/v1/work/items/%d" % i, headers=RL2).json()["version"]}
    S = "/api/v1/work/sign-off"
    assert c.post(S, headers=RL, json={"items": [ref(ids[0])], "accept": False}).status_code == 422             # a reason to send back
    assert c.post(S, headers=RL, json={"items": [], "accept": True}).status_code == 422
    # Two signed off together; one changed meanwhile (stale version) is reported back, not lost.
    r = c.post(S, headers=RL, json={"items": [ref(ids[0]), ref(ids[1]), {"id": ids[2], "version": 1}], "accept": True, "comment": "Checked"}).json()
    assert r["done"] == ids[:2] and [f["id"] for f in r["failed"]] == [ids[2]] and r["accept"] is True
    assert {c.get("/api/v1/work/items/%d" % i, headers=RL2).json()["state"] for i in ids[:2]} == {"done"}          # a risk finishes on sign-off
    # Sent back with one reason.
    r = c.post(S, headers=RL, json={"items": [ref(ids[2])], "accept": False, "comment": "Attach the change number"}).json()
    assert r["done"] == [ids[2]] and c.get("/api/v1/work/items/%d" % ids[2], headers=RL2).json()["status"] == "in_progress"
    # Not for someone from another stream, nor for the member who is not a lead.
    _do(w, ids[2], "report", {"status": "completed"}, SW)
    for h in (OUT, MEM):
        r = c.post(S, headers=h, json={"items": [ref(ids[2])], "accept": True}).json()
        assert r["done"] == [] and len(r["failed"]) == 1, h


def test_a_swci_lead_sets_the_status_of_many_at_once(w):
    c = w["c"]
    rows = [c.post(w["I"] + "/items", json={"application_id": w["a"]["id"], "attributes": {"host": "many%d" % n, "os": "RHEL7"}}).json() for n in range(3)]
    ids = _prio(w, [{"kind": "item", "ref_id": r["id"]} for r in rows]).json()["ids"]

    def refs(xs):
        return [{"id": i, "version": c.get("/api/v1/work/items/%d" % i, headers=RL2).json()["version"]} for i in xs]
    R = "/api/v1/work/report"
    assert c.post(R, headers=SW, json={"items": refs(ids), "status": "blocked"}).status_code == 422             # blocked: say why
    assert c.post(R, headers=SW, json={"items": refs(ids), "status": "verify"}).status_code == 422              # not theirs to set
    r = c.post(R, headers=SW, json={"items": refs(ids), "status": "in_progress", "comment": "Started on all"}).json()
    assert r["done"] == ids and r["failed"] == []
    # Two finished (to Verify); the third changed meanwhile and is reported back, not lost.
    r = c.post(R, headers=SW, json={"items": refs(ids[:2]) + [{"id": ids[2], "version": 1}], "status": "completed", "comment": "CHG55"}).json()
    assert r["done"] == ids[:2] and [f["id"] for f in r["failed"]] == [ids[2]]
    assert {c.get("/api/v1/work/items/%d" % i, headers=RL2).json()["status"] for i in ids[:2]} == {"verify"}
    assert c.post(R, headers=SW2, json={"items": refs(ids[2:]), "status": "completed"}).json()["done"] == []    # not their SWCI


def test_closed_externally_by_mistake_goes_back_to_verify(w):
    c = w["c"]
    rows = [c.post(w["I"] + "/items", json={"application_id": w["a"]["id"], "attributes": {"host": "undo%d" % n, "os": "RHEL7"}}).json() for n in range(2)]
    ids = _prio(w, [{"kind": "item", "ref_id": r["id"]} for r in rows]).json()["ids"]
    for i in ids:
        _do(w, i, "report", {"status": "completed", "comment": "Done"}, SW)
        _do(w, i, "external", {"status": "closed", "note": "CHG1 closed"}, RL)

    def ref(i):
        return {"id": i, "version": c.get("/api/v1/work/items/%d" % i, headers=RL2).json()["version"]}
    U = "/api/v1/work/items/%d/undo-verify"
    assert c.post(U % ids[0], headers=RL, json={"version": ref(ids[0])["version"], "reason": ""}).status_code == 422
    assert c.post(U % ids[0], headers=SW, json={"version": ref(ids[0])["version"], "reason": "x"}).status_code == 403   # not the SWCI lead
    back = c.post(U % ids[0], headers=RL, json={"version": ref(ids[0])["version"], "reason": "Wrong host checked"}).json()
    assert back["state"] == "open" and back["status"] == "verify" and back["reported_status"] == "completed" and back["external_status"] is None
    assert back["updates"][0]["action"] == "verify_undone" and back["updates"][0]["comment"] == "Wrong host checked"
    assert c.post(U % ids[0], headers=RL, json={"version": back["version"], "reason": "again"}).status_code == 409    # not closed now
    assert "verify_undone" in c.get("/api/v1/audit?entity_type=work_priority&page_size=50").text
    # Many at once, one reason; another stream can't.
    r = c.post("/api/v1/work/undo-verify", headers=OUT, json={"items": [ref(ids[1])], "reason": "x"}).json()
    assert r["done"] == [] and len(r["failed"]) == 1
    r = c.post("/api/v1/work/undo-verify", headers=RL, json={"items": [ref(ids[1])], "reason": "Checked the wrong system"}).json()
    assert r["done"] == [ids[1]] and c.get("/api/v1/work/items/%d" % ids[1], headers=RL2).json()["status"] == "verify"


def test_pulling_back_many_puts_them_back_to_prioritise(w):
    c = w["c"]
    rows = [c.post(w["I"] + "/items", json={"application_id": w["a"]["id"], "attributes": {"host": "back%d" % n, "os": "RHEL7"}}).json() for n in range(3)]
    ids = _prio(w, [{"kind": "item", "ref_id": r["id"]} for r in rows]).json()["ids"]

    def todo():
        return next(x for x in c.get("/api/v1/work/overview", headers=RL).json()["items"] if x["swci"] == "AT-1")["todo"]
    before = todo()

    def ref(i):
        return {"id": i, "version": c.get("/api/v1/work/items/%d" % i, headers=RL2).json()["version"]}
    P = "/api/v1/work/withdraw"
    assert c.post(P, headers=RL, json={"items": []}).status_code == 422
    assert c.post(P, headers=SW, json={"items": [ref(ids[0])]}).json()["done"] == []           # the SWCI lead can't
    r = c.post(P, headers=RL, json={"items": [ref(ids[0]), ref(ids[1]), {"id": ids[2], "version": 99}], "comment": "Wrong SWCI"}).json()
    assert r["done"] == ids[:2] and [f["id"] for f in r["failed"]] == [ids[2]]
    assert todo() == before + 2                                                                  # back in To prioritise
    assert c.get("/api/v1/work/items/%d" % ids[0], headers=RL).status_code == 404               # off the lists
    assert "Wrong SWCI" in c.get("/api/v1/audit?entity_type=work_priority&page_size=50").text
    assert any("no longer a priority" in i["title"] for i in c.get("/api/v1/inbox", headers=SW).json()["items"])
    # Never emailed, then pulled back: nothing to tell by email.
    assert all(i["id"] not in ids[:2] for a in c.get("/api/v1/work/notices", headers=RL).json()["items"] for i in a["items"])
