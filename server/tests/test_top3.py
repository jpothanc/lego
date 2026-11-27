"""Scoring (likelihood × impact), four-eyes acceptance with expiry, follows/inbox and My Work."""
from datetime import date, timedelta

from tests.conftest import as_user

ADMIN2 = as_user("b.approver", ["admin"])


def _setup(client):
    for uid in ("b.approver", "c.worker"):
        client.post("/api/v1/admin/users", json={"user_id": uid, "display_name": uid.upper(), "role": "admin"})
    app = client.post("/api/v1/applications", json={"swci": "T-APP", "name": "T"}).json()
    return app


def _risk(client, app, **kw):
    body = {"title": "Scored", "category_code": "OPS", "severity_code": "HIGH", "application_ids": [app["id"]]}
    body.update(kw)
    r = client.post("/api/v1/risks", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_scores_computed_validated_sorted_and_in_matrix(client):
    app = _setup(client)
    a = _risk(client, app, likelihood=4, impact=5)
    assert a["inherent_score"] == 20 and a["residual_score"] is None
    b = _risk(client, app, title="Low", likelihood=1, impact=2, residual_likelihood=1, residual_impact=1)
    assert b["inherent_score"] == 2 and b["residual_score"] == 1
    _risk(client, app, title="Unscored")
    assert client.post("/api/v1/risks", json={"title": "x", "category_code": "OPS", "severity_code": "HIGH",
                                              "application_ids": [app["id"]], "likelihood": 9}).status_code == 422
    # Partial update recomputes from stored + new inputs.
    a = client.patch("/api/v1/risks/%d" % a["id"], json={"version": a["version"], "impact": 2}).json()
    assert a["inherent_score"] == 8
    hist = client.get("/api/v1/risks/%d/history" % a["id"]).json()["items"]
    assert any(c["field"] == "inherent_score" and c["new"] == 8 for e in hist for c in e["changes"])
    keys = [r["title"] for r in client.get("/api/v1/risks?sort=-inherent_score").json()["items"]]
    assert keys == ["Scored", "Low", "Unscored"]          # unscored stays last either way
    keys = [r["title"] for r in client.get("/api/v1/risks?sort=inherent_score").json()["items"]]
    assert keys == ["Low", "Scored", "Unscored"]
    assert client.get("/api/v1/risks?score_min=5").json()["total"] == 1
    assert client.get("/api/v1/risks?likelihood=1&impact=2").json()["total"] == 1
    assert client.get("/api/v1/risks?unscored=true").json()["total"] == 1
    s = client.get("/api/v1/dashboard/summary").json()
    assert {(c["likelihood"], c["impact"], c["count"]) for c in s["scoring"]["inherent"]} == {(4, 2, 1), (1, 2, 1)}
    assert s["scoring"]["residual"] == [{"likelihood": 1, "impact": 1, "count": 1}]
    assert s["kpis"]["scored_open"] == 2


def _accept_body(r, **kw):
    body = {"to_status": "RISK_ACCEPTED", "version": r["version"], "reason": "Compensating control in place",
            "evidence": "Firewall rule FW-1", "approver": "b.approver",
            "expires_on": (date.today() + timedelta(days=90)).isoformat()}
    body.update(kw)
    return body


def test_acceptance_needs_four_eyes_and_expiry(client):
    app = _setup(client)
    r = _risk(client, app, remediation_owner="c.worker")
    step = next(t for t in r["allowed_transitions"] if t["to_status"] == "RISK_ACCEPTED")
    assert step["requires_approval"] and step["requires_expiry"]
    names = [u["user_id"] for u in client.get("/api/v1/risks/%d/approvers?to_status=RISK_ACCEPTED" % r["id"]).json()]
    assert "b.approver" in names and "dev.admin" not in names       # never yourself

    bad = client.post("/api/v1/risks/%d/transition" % r["id"], json=_accept_body(r, approver="dev.admin", expires_on=None))
    assert bad.status_code == 422
    assert {d["field"] for d in bad.json()["error"]["details"]} == {"approver", "expires_on"}
    too_far = client.post("/api/v1/risks/%d/transition" % r["id"],
                          json=_accept_body(r, expires_on=(date.today() + timedelta(days=900)).isoformat()))
    assert too_far.status_code == 422

    res = client.post("/api/v1/risks/%d/transition" % r["id"], json=_accept_body(r))
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status_code"] == "OPEN" and body["pending_approval"]["approver"] == "b.approver"
    assert not body["pending_approval"]["can_decide"] and body["pending_approval"]["can_cancel"]
    assert client.post("/api/v1/risks/%d/transition" % r["id"], json=_accept_body(body)).status_code == 409
    assert client.get("/api/v1/risks?awaiting_approval=true").json()["total"] == 1
    aid = body["pending_approval"]["id"]

    # The requester can't approve their own request.
    assert client.post("/api/v1/approvals/%d/approve" % aid, json={}).status_code == 403
    # Approver sees it in their inbox and My Work, then approves.
    inbox = client.get("/api/v1/inbox", headers=ADMIN2).json()
    assert inbox["unread"] >= 1 and inbox["items"][0]["kind"] == "approval_request"
    work = client.get("/api/v1/me/work", headers=ADMIN2).json()
    assert work["awaiting_my_approval"]["total"] == 1
    assert client.get("/api/v1/me/work").json()["my_requests"]["total"] == 1
    ok = client.post("/api/v1/approvals/%d/approve" % aid, headers=ADMIN2, json={"note": "Agreed"})
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    after = client.get("/api/v1/risks/%d" % r["id"]).json()
    assert after["status_code"] == "RISK_ACCEPTED" and after["accepted_until"] == _accept_body(r)["expires_on"]
    assert after["pending_approval"] is None
    actions = [e["action"] for e in client.get("/api/v1/risks/%d/history" % r["id"]).json()["items"]]
    assert {"approval_requested", "status_changed", "approval_approved"} <= set(actions)
    mine = client.get("/api/v1/inbox").json()["items"]
    assert any(i["kind"] == "approval_decision" for i in mine)
    assert client.post("/api/v1/approvals/%d/approve" % aid, headers=ADMIN2, json={}).status_code == 409


def test_reject_and_cancel(client):
    app = _setup(client)
    r = _risk(client, app)
    aid = client.post("/api/v1/risks/%d/transition" % r["id"], json=_accept_body(r)).json()["pending_approval"]["id"]
    assert client.post("/api/v1/approvals/%d/reject" % aid, headers=ADMIN2, json={}).status_code == 422
    before = client.get("/api/v1/inbox/count").json()["unread"]
    rej = client.post("/api/v1/approvals/%d/reject" % aid, headers=ADMIN2, json={"note": "Fix it instead"}).json()
    assert rej["status"] == "rejected"
    # One notice for one decision (the targeted one), not an extra generic "changed".
    assert client.get("/api/v1/inbox/count").json()["unread"] == before + 1
    assert client.get("/api/v1/inbox").json()["items"][0]["kind"] == "approval_decision"
    r = client.get("/api/v1/risks/%d" % r["id"]).json()
    assert r["status_code"] == "OPEN" and r["pending_approval"] is None
    aid = client.post("/api/v1/risks/%d/transition" % r["id"], json=_accept_body(r)).json()["pending_approval"]["id"]
    assert client.post("/api/v1/approvals/%d/cancel" % aid, headers=as_user("c.worker", ["user"])).status_code in (403, 404)
    assert client.post("/api/v1/approvals/%d/cancel" % aid).json()["status"] == "cancelled"
    assert len(client.get("/api/v1/risks/%d/approvals" % r["id"]).json()) == 2


def test_deferral_needs_end_date_and_expiry_reopens(client, db):
    app = _setup(client)
    r = _risk(client, app)
    body = {"to_status": "DEFERRED", "version": r["version"], "reason": "Waiting on vendor"}
    assert client.post("/api/v1/risks/%d/transition" % r["id"], json=body).status_code == 422
    body["expires_on"] = (date.today() + timedelta(days=10)).isoformat()
    d = client.post("/api/v1/risks/%d/transition" % r["id"], json=body).json()
    assert d["status_code"] == "DEFERRED" and d["accepted_until"] == body["expires_on"]
    assert client.get("/api/v1/risks?accepted_within=30").json()["total"] == 1
    # Force the end date into the past, then run the expiry job.
    from sqlalchemy import update
    from app.db.tables import risk
    with db.begin() as conn:
        conn.execute(update(risk).where(risk.c.id == r["id"]).values(accepted_until=date.today() - timedelta(days=1)))
    assert client.post("/api/v1/admin/expire-acceptances").json()["expired"] == 1
    back = client.get("/api/v1/risks/%d" % r["id"]).json()
    assert back["status_code"] == "OPEN" and back["accepted_until"] is None
    assert "acceptance_expired" in [e["action"] for e in client.get("/api/v1/risks/%d/history" % r["id"]).json()["items"]]


def test_follow_inbox_mentions_and_assignment(client):
    app = _setup(client)
    worker = as_user("c.worker", ["admin"])
    r = _risk(client, app)
    assert client.get("/api/v1/risks/%d/follow" % r["id"]).json() == {"following": True, "followers": 1}
    assert client.post("/api/v1/risks/%d/follow" % r["id"], headers=worker).json()["followers"] == 2
    # Assigning someone notifies them directly (not as a generic change).
    r = client.patch("/api/v1/risks/%d" % r["id"], json={"version": r["version"], "remediation_owner": "b.approver"}).json()
    items = client.get("/api/v1/inbox", headers=ADMIN2).json()["items"]
    assert [i["kind"] for i in items] == ["assigned"]
    assert [i["kind"] for i in client.get("/api/v1/inbox", headers=worker).json()["items"]] == ["change"]
    assert client.get("/api/v1/inbox").json()["unread"] == 0        # never notified about your own change
    # @mention reaches a non-follower and makes them follow.
    client.post("/api/v1/admin/users", json={"user_id": "d.quiet", "display_name": "D"})
    client.post("/api/v1/risks/%d/comments" % r["id"], json={"body": "Can @d.quiet confirm? cc @nobody"})
    quiet = as_user("d.quiet", ["user"])
    got = client.get("/api/v1/inbox", headers=quiet).json()
    assert got["unread"] == 1 and got["items"][0]["kind"] == "mention"
    assert client.get("/api/v1/inbox/count", headers=quiet).json() == {"unread": 1}
    assert client.post("/api/v1/inbox/read", headers=quiet, json={}).json()["marked"] == 1
    assert client.get("/api/v1/inbox/count", headers=quiet).json() == {"unread": 0}
    # Unfollow stops change notices.
    client.delete("/api/v1/risks/%d/follow" % r["id"], headers=worker)
    before = client.get("/api/v1/inbox/count", headers=worker).json()["unread"]
    client.post("/api/v1/risks/%d/comments" % r["id"], json={"body": "update"})
    assert client.get("/api/v1/inbox/count", headers=worker).json()["unread"] == before


def test_my_work_sections(sclient):
    w = sclient.get("/api/v1/me/work", headers=as_user("a.khan", ["admin"])).json()
    for k in ("overdue", "due_soon", "team_queue", "expiring", "awaiting_my_approval", "my_requests", "inbox"):
        assert k in w
    assert w["overdue"]["total"] + w["due_soon"]["total"] > 0
    s = sclient.get("/api/v1/dashboard/summary").json()
    assert s["scoring"]["inherent"] and s["kpis"]["accepted"] > 0
