from tests.conftest import as_user


def _team(client, name, members=()):
    r = client.post("/api/v1/admin/teams", json={"name": name, "members": list(members)})
    assert r.status_code == 201, r.text
    return r.json()


def _user(client, uid):
    client.post("/api/v1/admin/users", json={"user_id": uid, "display_name": uid})


def _app(client):
    return client.post("/api/v1/applications", json={"swci": "T-APP", "name": "T"}).json()


def test_team_crud_members_and_directory(client):
    _user(client, "m.one")
    t = _team(client, "Cyber Remediation", ["m.one"])
    assert t["code"] == "cyber-remediation" and [m["user_id"] for m in t["members"]] == ["m.one"]
    t = client.post("/api/v1/admin/teams/%d/members" % t["id"], json={"user_id": "dev.admin", "role": "lead"}).json()
    assert {m["user_id"]: m["role"] for m in t["members"]} == {"dev.admin": "risk_lead", "m.one": "member"}
    bad = client.post("/api/v1/admin/teams/%d/members" % t["id"], json={"user_id": "ghost"})
    assert bad.status_code == 422
    d = client.get("/api/v1/teams").json()
    assert d["mine"] == [t["id"]] and d["items"][0]["name"] == "Cyber Remediation"
    assert client.get("/api/v1/meta").json()["teams"][0]["code"] == "cyber-remediation"
    assert client.post("/api/v1/admin/teams", json={"name": "Cyber Remediation"}).status_code == 409
    log = client.get("/api/v1/audit?entity_type=team").json()["items"]
    assert {"created", "member_added"} <= {e["action"] for e in log}


def test_assign_filter_and_dashboard(client):
    t = _team(client, "Ops Team")
    app = _app(client)
    body = {"title": "Queue me", "category_code": "OPS", "severity_code": "HIGH", "application_ids": [app["id"]],
            "assigned_team_id": t["id"]}
    r = client.post("/api/v1/risks", json=body).json()
    assert r["team"]["name"] == "Ops Team"
    client.post("/api/v1/risks", json=dict(body, title="No team", assigned_team_id=None))
    assert client.get("/api/v1/risks?team=%d" % t["id"]).json()["total"] == 1
    assert client.get("/api/v1/risks?team=none").json()["total"] == 1
    by_team = {b["label"]: b["count"] for b in client.get("/api/v1/dashboard/summary").json()["by_team"]}
    assert by_team == {"Ops Team": 1, "No stream": 1}
    bad = client.post("/api/v1/risks", json=dict(body, assigned_team_id=9999))
    assert bad.status_code == 422 and bad.json()["error"]["details"][0]["field"] == "assigned_team_id"
    # reassign + bulk
    t2 = _team(client, "Second")
    r2 = client.patch("/api/v1/risks/%d" % r["id"], json={"version": r["version"], "assigned_team_id": t2["id"]}).json()
    assert r2["team"]["id"] == t2["id"]
    ids = [x["id"] for x in client.get("/api/v1/risks?page_size=10").json()["items"]]
    assert client.post("/api/v1/risks/bulk", json={"ids": ids, "set": {"assigned_team_id": t["id"]}}).json()["updated"] >= 1
    assert client.get("/api/v1/risks?team=%d" % t["id"]).json()["total"] == 2
    # cannot delete a team in use; can deactivate
    assert client.delete("/api/v1/admin/teams/%d" % t["id"]).status_code == 409
    assert client.patch("/api/v1/admin/teams/%d" % t["id"], json={"active": False}).json()["active"] is False


def test_team_members_see_their_queue(client):
    _user(client, "q.member")
    t = _team(client, "Queue", ["q.member"])
    app = _app(client)
    body = {"title": "Team only", "category_code": "OPS", "severity_code": "LOW", "application_ids": [app["id"]]}
    mine = client.post("/api/v1/risks", json=dict(body, assigned_team_id=t["id"])).json()
    other = client.post("/api/v1/risks", json=dict(body, title="Not for them")).json()
    h = as_user("q.member", ["remediation_owner"])   # no read_all
    seen = {x["id"] for x in client.get("/api/v1/risks?page_size=100", headers=h).json()["items"]}
    assert mine["id"] in seen and other["id"] not in seen
    assert client.get("/api/v1/risks?my_teams=true", headers=h).json()["total"] == 1


def test_short_link_lookup(client):
    app = _app(client)
    r = client.post("/api/v1/risks", json={"title": "Linkable", "category_code": "OPS", "severity_code": "LOW",
                                           "application_ids": [app["id"]]}).json()
    got = client.get("/api/v1/risks/key/%s" % r["risk_key"].lower()).json()
    assert got["id"] == r["id"]
    assert client.get("/api/v1/risks/key/RSK-99999").status_code == 404
    # visibility still applies
    assert client.get("/api/v1/risks/key/%s" % r["risk_key"], headers=as_user("nobody", ["remediation_owner"])).status_code == 404


def test_import_and_export_team(sclient):
    t = sclient.post("/api/v1/admin/teams", json={"name": "Import Team"}).json()
    text = "Title,SWCI,Category,Severity,Assignment group\nImported to team,SWCI-1001,OPS,LOW,import team\n"
    d = sclient.post("/api/v1/imports/parse", files={"file": ("t.csv", text.encode(), "text/csv")}).json()
    assert d["mapping"]["Assignment group"] == "assigned_team_id" and d["summary"]["create"] == 1
    sclient.post("/api/v1/imports/commit", json={k: d[k] for k in ("filename", "headers", "rows", "mapping")})
    assert sclient.get("/api/v1/risks?team=%d" % t["id"]).json()["total"] == 1
    csv = sclient.get("/api/v1/risks/export?team=%d" % t["id"]).text
    assert "Team" in csv.splitlines()[0] and "Import Team" in csv


def test_teams_admin_only(client):
    h = as_user("lead", ["risk_lead"])
    assert client.post("/api/v1/admin/teams", headers=h, json={"name": "X"}).status_code == 403
    assert client.get("/api/v1/teams", headers=h).status_code == 200


def test_teams_overview_and_workload(client):
    for u in ("w.one", "w.two"):
        _user(client, u)
    t = _team(client, "Workload Team", ["w.one", "w.two", "dev.admin"])
    app = _app(client)
    base = {"category_code": "OPS", "severity_code": "HIGH", "application_ids": [app["id"]], "assigned_team_id": t["id"]}
    client.post("/api/v1/risks", json=dict(base, title="a", remediation_owner="w.one", likelihood=5, impact=4))
    client.post("/api/v1/risks", json=dict(base, title="b", remediation_owner="w.one", due_date="2000-01-01"))
    client.post("/api/v1/risks", json=dict(base, title="c"))
    client.post("/api/v1/risks", json=dict(base, title="d", remediation_owner="outsider"))
    client.post("/api/v1/risks", json={k: v for k, v in dict(base, title="e").items() if k != "assigned_team_id"})
    ov = client.get("/api/v1/teams/overview").json()
    card = next(x for x in ov["items"] if x["id"] == t["id"])
    assert card["mine"] and ov["items"][0]["id"] == t["id"]
    assert card["stats"] == {"open": 4, "overdue": 1, "unassigned": 1, "due_7": 0, "high_score": 1,
                             "top_sev": card["stats"]["top_sev"]}
    assert ov["no_team"]["open"] == 1
    w = client.get("/api/v1/teams/%d/workload" % t["id"]).json()
    load = {m["user_id"]: m for m in w["team"]["members"]}
    assert load["w.one"]["team_open"] == 2 and load["w.one"]["team_overdue"] == 1 and load["w.one"]["team_high"] == 1
    assert load["w.two"]["team_open"] == 0
    assert w["unassigned"] == 1 and w["outside_owners"] == [{"user_id": "outsider", "team_open": 1}]
    assert client.get("/api/v1/teams/9999/workload").status_code == 404
