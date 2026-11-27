from tests.conftest import as_user


def test_meta_shape(client):
    m = client.get("/api/v1/meta").json()
    assert {"categories", "severities", "statuses", "transitions", "tags", "fields", "roles", "policy"} <= set(m)
    assert m["severities"][0]["code"] == "CRITICAL"  # highest rank first


def test_new_field_is_usable_without_redeploy(client):
    r = client.post("/api/v1/admin/fields", json={
        "entity": "risk", "key": "vendor", "label": "Vendor", "data_type": "dropdown", "filterable": True,
        "required": True, "categories": ["EOL"], "options": [{"value": "msft", "label": "Microsoft"}]})
    assert r.status_code == 201, r.text
    app = client.post("/api/v1/applications", json={"swci": "S-1", "name": "A"}).json()
    base = {"title": "EOL", "category_code": "EOL", "severity_code": "LOW", "application_ids": [app["id"]]}
    miss = client.post("/api/v1/risks", json=base)
    assert miss.status_code == 422 and miss.json()["error"]["details"][0]["field"] == "attributes.vendor"
    ok = client.post("/api/v1/risks", json=dict(base, attributes={"vendor": "msft"}))
    assert ok.status_code == 201
    assert client.get("/api/v1/risks?attr.vendor=msft").json()["total"] == 1
    # other categories are unaffected by the required EOL-only field
    assert client.post("/api/v1/risks", json=dict(base, category_code="OPS")).status_code == 201


def test_field_type_is_immutable_and_versioned(client):
    f = client.post("/api/v1/admin/fields", json={"entity": "risk", "key": "k1", "label": "K", "data_type": "text"}).json()
    assert client.patch("/api/v1/admin/fields/%d" % f["id"], json={"data_type": "number"}).status_code == 422
    ok = client.patch("/api/v1/admin/fields/%d" % f["id"], json={"label": "K2", "version": f["version"]})
    assert ok.status_code == 200 and ok.json()["label"] == "K2"
    assert client.patch("/api/v1/admin/fields/%d" % f["id"], json={"label": "K3", "version": f["version"]}).status_code == 409


def test_admin_requires_permission(client):
    h = as_user("r.o", ["read_only"])
    assert client.post("/api/v1/admin/tags", headers=h, json={"label": "X"}).status_code == 403
    assert client.post("/api/v1/admin/lookups/categories", headers=h, json={"code": "X", "label": "X"}).status_code == 403


def test_lookup_crud_and_in_use_guard(sclient):
    r = sclient.post("/api/v1/admin/lookups/categories", json={"code": "VENDOR", "label": "Vendor risk"})
    assert r.status_code == 201
    assert sclient.delete("/api/v1/admin/lookups/categories/VENDOR").status_code == 204
    used = sclient.delete("/api/v1/admin/lookups/categories/CYBER")
    assert used.status_code == 409 and used.json()["error"]["details"]["in_use"] > 0
    assert sclient.patch("/api/v1/admin/lookups/categories/CYBER", json={"active": False}).status_code == 200


def test_tags_and_transitions(client):
    t = client.post("/api/v1/admin/tags", json={"label": "Cloud Migration", "color": "#22d3ee"}).json()
    assert t["code"] == "cloud-migration"
    assert client.post("/api/v1/admin/tags", json={"label": "Cloud Migration"}).status_code == 409
    tr = client.post("/api/v1/admin/transitions", json={"from_status": "BLOCKED", "to_status": "DEFERRED",
                                                        "requires_reason": True})
    assert tr.status_code == 201
    assert client.post("/api/v1/admin/transitions", json={"from_status": "BLOCKED", "to_status": "DEFERRED"}).status_code == 409


def test_saved_views(client):
    v = client.post("/api/v1/views", json={"name": "Overdue crits", "definition": {"filters": {"overdue": True}}})
    assert v.status_code == 201
    assert [x["name"] for x in client.get("/api/v1/views").json()["items"]] == ["Overdue crits"]
    other = as_user("someone", ["app_owner"])
    assert client.get("/api/v1/views", headers=other).json()["items"] == []
    assert client.post("/api/v1/views", headers=other, json={"name": "x", "definition": {}, "shared": True}).status_code == 403


def test_health_and_errors(client):
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/health/ready").json()["database"] == "ok"
    r = client.get("/api/v1/risks/12345")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    assert "X-Correlation-Id" in r.headers
