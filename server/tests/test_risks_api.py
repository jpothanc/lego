from datetime import date, timedelta

from tests.conftest import as_user


def _app(client, swci="SWCI-T1", owner="o.wner"):
    r = client.post("/api/v1/applications", json={"swci": swci, "name": "Test app", "owner": owner})
    assert r.status_code == 201, r.text
    return r.json()


def _risk(client, app_id, **kw):
    body = {"title": "Weak TLS", "category_code": "CYBER", "severity_code": "HIGH",
            "application_ids": [app_id], "tags": ["cybersecurity"], "attributes": {"cvss_score": 7}}
    body.update(kw)
    r = client.post("/api/v1/risks", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_create_defaults_and_audit(client):
    app = _app(client)
    r = _risk(client, app["id"])
    assert r["risk_key"].startswith("RSK-")
    assert r["status_code"] == "OPEN"
    # HIGH has a 60-day SLA → suggested due date
    assert r["due_date"] == (date.today() + timedelta(days=60)).isoformat()
    assert r["attributes"]["customer_impact"] is False  # field default applied
    assert r["applications"][0]["is_primary"] is True
    h = client.get("/api/v1/risks/%d/history" % r["id"]).json()["items"]
    assert h[0]["action"] == "created"


def test_create_validation_lists_every_problem(client):
    app = _app(client)
    r = client.post("/api/v1/risks", json={"title": "", "category_code": "NOPE", "severity_code": "HIGH",
                                           "application_ids": [app["id"], 999], "tags": ["ghost"],
                                           "attributes": {"cvss_score": 99}})
    assert r.status_code == 422
    fields = {d["field"] for d in r.json()["error"]["details"]}
    assert {"title", "category_code", "application_ids", "tags", "attributes.cvss_score"} <= fields


def test_update_concurrency_and_due_date_reason(client):
    app = _app(client)
    r = _risk(client, app["id"], due_date="2026-01-31")
    ok = client.patch("/api/v1/risks/%d" % r["id"], json={"version": r["version"], "severity_code": "CRITICAL"})
    assert ok.status_code == 200 and ok.json()["version"] == r["version"] + 1
    stale = client.patch("/api/v1/risks/%d" % r["id"], json={"version": r["version"], "title": "x"})
    assert stale.status_code == 409
    v = ok.json()["version"]
    later = client.patch("/api/v1/risks/%d" % r["id"], json={"version": v, "due_date": "2026-03-31"})
    assert later.status_code == 422 and later.json()["error"]["details"][0]["field"] == "reason"
    later = client.patch("/api/v1/risks/%d" % r["id"], json={"version": v, "due_date": "2026-03-31",
                                                            "reason": "Vendor patch slipped"})
    assert later.status_code == 200
    actions = [e["action"] for e in client.get("/api/v1/risks/%d/history" % r["id"]).json()["items"]]
    assert actions[:2] == ["due_date_changed", "updated"]


def test_status_only_via_transition(client):
    app = _app(client)
    r = _risk(client, app["id"])
    bad = client.patch("/api/v1/risks/%d" % r["id"], json={"version": r["version"], "status_code": "CLOSED"})
    assert bad.status_code == 422


def test_lifecycle_rules(client):
    app = _app(client)
    r = _risk(client, app["id"])
    rid = r["id"]
    skip = client.post("/api/v1/risks/%d/transition" % rid, json={"to_status": "CLOSED", "version": r["version"]})
    assert skip.status_code == 422 and skip.json()["error"]["code"] == "invalid_transition"
    r = client.post("/api/v1/risks/%d/transition" % rid, json={"to_status": "IN_PROGRESS", "version": r["version"]}).json()
    need = client.post("/api/v1/risks/%d/transition" % rid, json={"to_status": "PENDING_VALIDATION", "version": r["version"]})
    assert need.status_code == 422 and need.json()["error"]["details"][0]["field"] == "evidence"
    r = client.post("/api/v1/risks/%d/transition" % rid, json={"to_status": "PENDING_VALIDATION", "version": r["version"],
                                                              "evidence": "https://ci/build/1"}).json()
    r = client.post("/api/v1/risks/%d/transition" % rid, json={"to_status": "CLOSED", "version": r["version"],
                                                              "evidence": "Retested OK"}).json()
    assert r["status_code"] == "CLOSED" and r["closed_at"] and r["is_open"] is False
    r = client.post("/api/v1/risks/%d/transition" % rid, json={"to_status": "OPEN", "version": r["version"],
                                                              "reason": "Regressed"}).json()
    assert r["closed_at"] is None
    ev = [c for c in client.get("/api/v1/risks/%d/comments" % rid).json()["items"] if c["kind"] == "evidence"]
    assert len(ev) == 2


def test_accept_needs_permission(client):
    app = _app(client, owner="app.owner")
    r = _risk(client, app["id"])
    h = as_user("app.owner", ["app_owner"])
    got = client.get("/api/v1/risks/%d" % r["id"], headers=h).json()
    # Without risk.accept you may only *propose* acceptance (four-eyes); you can't do it yourself.
    step = next(t for t in got["allowed_transitions"] if t["to_status"] == "RISK_ACCEPTED")
    assert step["requires_approval"]
    res = client.post("/api/v1/risks/%d/transition" % r["id"], headers=h,
                      json={"to_status": "RISK_ACCEPTED", "version": r["version"], "reason": "x", "evidence": "y"})
    assert res.status_code == 422 and client.get("/api/v1/risks/%d" % r["id"]).json()["status_code"] == "OPEN"


def test_scoped_visibility(sclient):
    everyone = sclient.get("/api/v1/risks?page_size=500").json()["total"]
    h = as_user("a.khan", ["app_owner"])
    mine = sclient.get("/api/v1/risks?page_size=500", headers=h).json()
    assert 0 < mine["total"] < everyone
    for r in mine["items"]:
        assert ("a.khan" in (r["risk_owner"], r["remediation_owner"])
                or any(a["owner"] == "a.khan" for a in r["applications"]))
    other = next(i for i in sclient.get("/api/v1/risks?page_size=500").json()["items"]
                 if i["id"] not in {m["id"] for m in mine["items"]})
    assert sclient.get("/api/v1/risks/%d" % other["id"], headers=h).status_code == 404
    # dashboards respect the same scope
    assert sclient.get("/api/v1/dashboard/summary", headers=h).json()["kpis"]["total"] == mine["total"]


def test_scoped_user_cannot_file_on_foreign_app(client):
    app = _app(client, owner="someone.else")
    r = client.post("/api/v1/risks", headers=as_user("x.user", ["app_owner"]),
                    json={"title": "t", "category_code": "OPS", "severity_code": "LOW", "application_ids": [app["id"]]})
    assert r.status_code == 403


def test_filters_match_dashboard_counts(sclient):
    s = sclient.get("/api/v1/dashboard/summary").json()
    k = s["kpis"]
    assert sclient.get("/api/v1/risks?overdue=true").json()["total"] == k["overdue"]
    assert sclient.get("/api/v1/risks?open=true").json()["total"] == k["open"]
    for w in k["due_windows"]:
        assert sclient.get("/api/v1/risks?due_within=%d" % w["days"]).json()["total"] == w["count"]
    for b in s["by_severity"]:
        assert sclient.get("/api/v1/risks?open=true&severity=%s" % b["key"]).json()["total"] == b["count"]
    assert sum(b["count"] for b in s["by_status"]) == k["total"]
    assert len(s["trend"]) == 12


def test_dynamic_field_filters_and_search(sclient):
    reg = sclient.get("/api/v1/risks?attr.regulation=SOX&page_size=500").json()
    assert reg["total"] > 0 and all(r["attributes"]["regulation"] == "SOX" for r in reg["items"])
    env = sclient.get("/api/v1/risks?attr.environments=dr&page_size=500").json()
    assert all("dr" in r["attributes"]["environments"] for r in env["items"])
    cust = sclient.get("/api/v1/risks?attr.customer_impact=true&page_size=500").json()
    assert cust["total"] > 0 and all(r["attributes"].get("customer_impact") is True for r in cust["items"])
    bad = sclient.get("/api/v1/risks?attr.ticket_url=x")
    assert bad.status_code == 422  # not filterable
    q = sclient.get("/api/v1/risks?q=CVE-2021-44228").json()
    assert q["total"] > 0
    swci = sclient.get("/api/v1/risks?q=SWCI-1003").json()
    assert swci["total"] > 0


def test_sorting_and_paging(sclient):
    a = sclient.get("/api/v1/risks?sort=-severity,due_date&page_size=10").json()
    ranks = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1}
    got = [ranks[r["severity_code"]] for r in a["items"]]
    assert got == sorted(got, reverse=True)
    p2 = sclient.get("/api/v1/risks?sort=-severity,due_date&page_size=10&page=2").json()
    assert not ({r["id"] for r in a["items"]} & {r["id"] for r in p2["items"]})
    assert sclient.get("/api/v1/risks?sort=password").status_code == 422


def test_bulk_update(sclient):
    ids = [r["id"] for r in sclient.get("/api/v1/risks?open=true&page_size=3").json()["items"]]
    res = sclient.post("/api/v1/risks/bulk", json={"ids": ids, "set": {"remediation_owner": "z.zed"},
                                                  "add_tags": ["mandatory"]})
    assert res.status_code == 200 and res.json()["updated"] == 3
    for i in ids:
        r = sclient.get("/api/v1/risks/%d" % i).json()
        assert r["remediation_owner"] == "z.zed" and "mandatory" in r["tags"]


def test_export_csv(sclient):
    r = sclient.get("/api/v1/risks/export?format=csv&severity=CRITICAL")
    assert r.status_code == 200 and "text/csv" in r.headers["content-type"]
    lines = r.text.strip().splitlines()
    assert lines[0].lstrip("﻿").startswith("Risk ID,Title")
    assert len(lines) - 1 == sclient.get("/api/v1/risks?severity=CRITICAL").json()["total"]
    x = sclient.get("/api/v1/risks/export?format=xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"


def test_application_360(sclient):
    apps = sclient.get("/api/v1/applications").json()
    top = apps["items"][0]
    o = sclient.get("/api/v1/applications/%d/overview" % top["id"]).json()
    assert o["application"]["swci"] == top["swci"]
    assert o["summary"]["kpis"]["open"] == top["open_risks"]
    assert sclient.get("/api/v1/risks?application_id=%d&open=true" % top["id"]).json()["total"] == top["open_risks"]


def test_application_sorts(sclient):
    # every sortable column must work (SQL Server rejects duplicate ORDER BY columns)
    for s in ("swci", "-swci", "name", "owner", "region", "business_area", "open", "-overdue"):
        r = sclient.get("/api/v1/applications?sort=%s&q=10" % s)
        assert r.status_code == 200, (s, r.text)


def test_trend_matches_reference_calculation(sclient):
    """The SQL trend must equal a straightforward recomputation from the rows."""
    from datetime import date, datetime, timedelta
    rows = sclient.get("/api/v1/risks?page_size=500").json()["items"]
    trend = sclient.get("/api/v1/dashboard/summary").json()["trend"]
    t0 = date.today()

    def d(iso):
        return datetime.fromisoformat(iso.rstrip("Z")).date() if iso else None
    for m in trend:
        y, mo = map(int, m["month"].split("-"))
        start = date(y, mo, 1)
        nxt = date(y + (mo == 12), mo % 12 + 1, 1)
        end = min(nxt - timedelta(days=1), t0)
        created = [(d(r["created_at"]), d(r["closed_at"]), date.fromisoformat(r["due_date"]) if r["due_date"] else None) for r in rows]
        assert m["raised"] == sum(1 for c, _, _ in created if start <= c < nxt)
        assert m["closed"] == sum(1 for _, x, _ in created if x and start <= x < nxt)
        assert m["open"] == sum(1 for c, x, _ in created if c <= end and (not x or x > end))
        assert m["overdue"] == sum(1 for c, x, du in created if c <= end and du and du < end and (not x or x > end))


def test_comment_author_can_delete_own_not_evidence(client):
    app = _app(client, swci="SWCI-CMT")
    r = _risk(client, app["id"])
    rid = r["id"]

    mine = client.post(f"/api/v1/risks/{rid}/comments", json={"body": "Working on a fix"}).json()
    assert mine["kind"] == "comment"

    # Someone else (who can see the risk) cannot delete my comment
    other = as_user("other.user", ["admin"])
    assert client.delete(f"/api/v1/risks/{rid}/comments/{mine['id']}", headers=other).status_code == 403

    # Author can delete
    assert client.delete(f"/api/v1/risks/{rid}/comments/{mine['id']}").status_code == 204
    left = client.get(f"/api/v1/risks/{rid}/comments").json()["items"]
    assert all(c["id"] != mine["id"] for c in left)

    hist = client.get(f"/api/v1/risks/{rid}/history").json()["items"]
    assert any(h["action"] == "comment_removed" for h in hist)

    # Evidence from a transition cannot be deleted
    r = client.post(f"/api/v1/risks/{rid}/transition", json={
        "to_status": "IN_PROGRESS", "version": r["version"],
    }).json()
    r = client.post(f"/api/v1/risks/{rid}/transition", json={
        "to_status": "PENDING_VALIDATION", "version": r["version"], "evidence": "https://ci/build/99",
    }).json()
    evidence = next(c for c in client.get(f"/api/v1/risks/{rid}/comments").json()["items"] if c["kind"] == "evidence")
    assert client.delete(f"/api/v1/risks/{rid}/comments/{evidence['id']}").status_code == 403


def test_evidence_links_files_and_transition(client, tmp_path, monkeypatch):
    monkeypatch.setenv("LEGO_EVIDENCE_DIR", str(tmp_path))
    app = _app(client, swci="SWCI-EV")
    r = _risk(client, app["id"])
    rid = r["id"]

    bad = client.post(f"/api/v1/risks/{rid}/evidence/links", json={
        "links": [{"label": "CI", "url": "ftp://nope"}],
    })
    assert bad.status_code == 422

    links = client.post(f"/api/v1/risks/{rid}/evidence/links", json={
        "links": [
            {"label": "CI build", "url": "https://ci.example/build/1"},
            {"label": "Change ticket", "url": "https://itsm.example/CHG-9"},
        ],
    })
    assert links.status_code == 201, links.text
    assert len(links.json()["items"]) == 2

    up = client.post(
        f"/api/v1/risks/{rid}/evidence/files",
        files={"file": ("proof.pdf", b"%PDF-1.4 evidence", "application/pdf")},
        data={"label": "Test report"},
    )
    assert up.status_code == 201, up.text
    file_item = up.json()
    assert file_item["kind"] == "file" and file_item["label"] == "Test report"
    assert file_item["download_path"].endswith(f"/evidence/{file_item['id']}/download")

    listed = client.get(f"/api/v1/risks/{rid}/evidence").json()["items"]
    assert len(listed) == 3

    dl = client.get(file_item["download_path"])
    assert dl.status_code == 200 and dl.content.startswith(b"%PDF")

    r = client.post(f"/api/v1/risks/{rid}/transition", json={
        "to_status": "IN_PROGRESS", "version": r["version"],
    }).json()
    # Already has evidence on the risk → no extra payload needed for PENDING_VALIDATION
    r = client.post(f"/api/v1/risks/{rid}/transition", json={
        "to_status": "PENDING_VALIDATION", "version": r["version"],
    }).json()
    assert r["status_code"] == "PENDING_VALIDATION"

    # Fresh risk: transition with labeled links in payload
    r2 = _risk(client, app["id"], title="Second")
    r2 = client.post(f"/api/v1/risks/{r2['id']}/transition", json={
        "to_status": "IN_PROGRESS", "version": r2["version"],
    }).json()
    r2 = client.post(f"/api/v1/risks/{r2['id']}/transition", json={
        "to_status": "PENDING_VALIDATION", "version": r2["version"],
        "evidence_links": [{"label": "Retest", "url": "https://ci.example/retest/2"}],
    }).json()
    assert r2["status_code"] == "PENDING_VALIDATION"
    ev2 = client.get(f"/api/v1/risks/{r2['id']}/evidence").json()["items"]
    assert len(ev2) == 1 and ev2[0]["label"] == "Retest"

    assert client.delete(f"/api/v1/risks/{rid}/evidence/{file_item['id']}").status_code == 204
    assert len(client.get(f"/api/v1/risks/{rid}/evidence").json()["items"]) == 2
