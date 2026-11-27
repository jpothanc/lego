from tests.conftest import as_user


def test_system_lists_seeded_with_used_values(sclient):
    lists = sclient.get("/api/v1/meta").json()["lists"]
    assert {"criticality", "app_lifecycle", "region", "business_area", "engineering_team"} <= set(lists)
    assert lists["criticality"]["strict"] and lists["criticality"]["system"]
    regions = [i["value"] for i in lists["region"]["items"]]
    assert "EMEA" in regions and "APAC" in regions  # backfilled from the sample registry


def test_strict_list_enforced_on_applications(sclient):
    bad = sclient.post("/api/v1/applications", json={"swci": "S-X1", "name": "X", "criticality": "platinum"})
    assert bad.status_code == 422 and bad.json()["error"]["details"][0]["field"] == "criticality"
    # non-strict lists accept free text
    ok = sclient.post("/api/v1/applications", json={"swci": "S-X2", "name": "X", "criticality": "tier2", "region": "LATAM"})
    assert ok.status_code == 201
    # add a criticality value -> immediately usable
    sclient.post("/api/v1/admin/lists/criticality/items", json={"value": "tier0", "label": "Tier 0 · Crown jewel"})
    assert sclient.post("/api/v1/applications", json={"swci": "S-X3", "name": "X", "criticality": "tier0"}).status_code == 201


def test_item_crud_rename_cascade_and_in_use_guard(sclient):
    lists = sclient.get("/api/v1/meta").json()["lists"]
    emea = next(i for i in lists["region"]["items"] if i["value"] == "EMEA")
    used = sclient.delete("/api/v1/admin/lists/region/items/%d" % emea["id"])
    assert used.status_code == 409
    r = sclient.patch("/api/v1/admin/lists/region/items/%d" % emea["id"], json={"value": "Europe", "label": "Europe"})
    assert r.status_code == 200
    apps = sclient.get("/api/v1/applications?region=Europe").json()
    assert apps["total"] > 0 and sclient.get("/api/v1/applications?region=EMEA").json()["total"] == 0
    dup = sclient.post("/api/v1/admin/lists/region/items", json={"value": "APAC"})
    assert dup.status_code == 409


def test_custom_lists_and_reorder(sclient):
    r = sclient.post("/api/v1/admin/lists", json={"key": "vendor", "label": "Vendor", "strict": True})
    assert r.status_code == 201
    ids = [sclient.post("/api/v1/admin/lists/vendor/items", json={"value": v}).json()["id"] for v in ("a", "b", "c")]
    assert sclient.post("/api/v1/admin/lists/vendor/reorder", json={"ids": ids[::-1]}).status_code == 204
    items = sclient.get("/api/v1/meta").json()["lists"]["vendor"]["items"]
    assert [i["value"] for i in items] == ["c", "b", "a"]
    assert sclient.delete("/api/v1/admin/lists/vendor").status_code == 204
    assert sclient.delete("/api/v1/admin/lists/criticality").status_code == 409  # system


def test_reorder_lookups(sclient):
    sev = [s["code"] for s in sclient.get("/api/v1/meta").json()["severities"]]
    assert sclient.post("/api/v1/admin/lookups/severities/reorder", json={"codes": sev[::-1]}).status_code == 204
    assert [s["code"] for s in sclient.get("/api/v1/meta").json()["severities"]] == sev[::-1]
    assert sclient.post("/api/v1/admin/lookups/severities/reorder", json={"codes": sev[:1]}).status_code == 422


def test_lists_admin_only(sclient):
    h = as_user("x", ["risk_lead"])
    assert sclient.post("/api/v1/admin/lists/region/items", headers=h, json={"value": "X"}).status_code == 403
