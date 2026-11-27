from tests.conftest import as_user


def test_every_kind_of_change_is_in_the_log(client):
    app = client.post("/api/v1/applications", json={"swci": "AUD-1", "name": "Audited"}).json()
    r = client.post("/api/v1/risks", json={"title": "Audit me", "category_code": "OPS", "severity_code": "LOW",
                                           "application_ids": [app["id"]]}).json()
    client.patch("/api/v1/risks/%d" % r["id"], json={"version": r["version"], "severity_code": "HIGH"})
    client.post("/api/v1/admin/users", json={"user_id": "aud.user", "display_name": "Aud"})
    client.put("/api/v1/admin/roles/user", json={"permissions": ["risk.read_all"]})
    client.post("/api/v1/admin/tags", json={"label": "Audited tag"})
    client.post("/api/v1/views", json={"name": "v1", "definition": {}})
    client.post("/api/v1/admin/lists/region/items", json={"value": "X1"})
    log = client.get("/api/v1/audit?page_size=500").json()
    kinds = {(e["entity_type"], e["action"]) for e in log["items"]}
    assert {("application", "created"), ("risk", "created"), ("risk", "updated"), ("user", "created"),
            ("role", "permissions_changed"), ("tag", "created"), ("saved_view", "created"),
            ("value_list", "item_added")} <= kinds
    upd = next(e for e in log["items"] if e["entity_type"] == "risk" and e["action"] == "updated")
    assert upd["changes"] == [{"field": "severity_code", "old": "LOW", "new": "HIGH"}]
    assert upd["entity_label"].startswith(r["risk_key"]) and upd["href"] == "/risks/%d" % r["id"]
    assert upd["actor"] == "dev.admin" and upd["correlation_id"]
    assert upd["user_agent"]  # client context captured


def test_filters_search_and_paging(client):
    app = client.post("/api/v1/applications", json={"swci": "AUD-2", "name": "Findable"}).json()
    client.patch("/api/v1/applications/%d" % app["id"], json={"version": app["version"], "owner": "someone"})
    by_type = client.get("/api/v1/audit?entity_type=application").json()
    assert by_type["total"] >= 2 and all(e["entity_type"] == "application" for e in by_type["items"])
    one = client.get("/api/v1/audit?entity_type=application&entity_id=%d" % app["id"]).json()
    assert {e["action"] for e in one["items"]} == {"created", "owner_changed"}
    found = client.get("/api/v1/audit?q=AUD-2").json()        # search by SWCI finds its history
    assert found["total"] >= 2
    assert client.get("/api/v1/audit?actor=nobody").json()["total"] == 0
    assert client.get("/api/v1/audit?from=2000-01-01&to=2000-01-02").json()["total"] == 0
    assert client.get("/api/v1/audit?from=bad").status_code == 422
    p1 = client.get("/api/v1/audit?page_size=1&page=1").json()
    p2 = client.get("/api/v1/audit?page_size=1&page=2").json()
    assert p1["items"][0]["id"] != p2["items"][0]["id"]
    f = client.get("/api/v1/audit/facets").json()
    assert "application" in [t["value"] for t in f["entity_types"]] and "dev.admin" in f["actors"]


def test_export_one_line_per_field(client):
    app = client.post("/api/v1/applications", json={"swci": "AUD-3", "name": "Exported", "region": "EMEA"}).json()
    r = client.get("/api/v1/audit/export?entity_type=application&entity_id=%d" % app["id"])
    assert r.status_code == 200 and "text/csv" in r.headers["content-type"]
    lines = r.text.strip().splitlines()
    assert lines[0].lstrip("﻿").startswith("When (UTC),Who,Record type")
    assert sum(1 for ln in lines if "AUD-3" in ln) >= 3   # swci, name, region -> separate lines
    x = client.get("/api/v1/audit/export?format=xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"


def test_audit_is_admin_only_by_default(client):
    h = as_user("u", ["user"])
    assert client.get("/api/v1/audit", headers=h).status_code == 403
    assert client.get("/api/v1/audit/export", headers=h).status_code == 403


def test_import_batches_are_audited(sclient):
    text = "Title,SWCI,Category,Severity\nImported via file,SWCI-1001,OPS,LOW\n"
    d = sclient.post("/api/v1/imports/parse", files={"file": ("a.csv", text.encode(), "text/csv")}).json()
    sclient.post("/api/v1/imports/commit", json={k: d[k] for k in ("filename", "headers", "rows", "mapping")})
    e = sclient.get("/api/v1/audit?entity_type=import").json()["items"][0]
    assert e["action"] == "imported" and {"field": "created", "old": None, "new": 1} in e["changes"]
