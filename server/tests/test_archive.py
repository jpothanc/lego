from tests.conftest import as_user


def _app(client, swci="SWCI-ARC"):
    r = client.post("/api/v1/applications", json={"swci": swci, "name": "Archive app", "owner": "o.wner"})
    assert r.status_code == 201, r.text
    return r.json()


def _risk(client, app_id, title="Archivable"):
    r = client.post("/api/v1/risks", json={
        "title": title, "category_code": "CYBER", "severity_code": "HIGH",
        "application_ids": [app_id], "tags": ["cybersecurity"], "attributes": {"cvss_score": 5},
    })
    assert r.status_code == 201, r.text
    return r.json()


def test_archive_restore_and_purge(client):
    app = _app(client)
    r = _risk(client, app["id"])
    rid = r["id"]
    key = r["risk_key"]

    # Soft delete
    arc = client.delete(f"/api/v1/risks/{rid}")
    assert arc.status_code == 200, arc.text
    assert arc.json()["archived_by"]

    # Hidden from normal list / get
    assert client.get(f"/api/v1/risks/{rid}").status_code == 404
    listed = client.get("/api/v1/risks", params={"q": key}).json()["items"]
    assert all(x["id"] != rid for x in listed)

    # Shows in admin archive
    arch = client.get("/api/v1/admin/archive/risks", params={"q": key}).json()
    assert any(x["id"] == rid for x in arch["items"])

    # Restore
    restored = client.post(f"/api/v1/admin/archive/risks/{rid}/restore")
    assert restored.status_code == 200, restored.text
    assert restored.json()["id"] == rid and restored.json().get("archived_at") in (None, "")
    assert client.get(f"/api/v1/risks/{rid}").status_code == 200

    # Archive again then purge
    assert client.delete(f"/api/v1/risks/{rid}").status_code == 200
    assert client.delete(f"/api/v1/admin/archive/risks/{rid}").status_code == 204
    assert client.get("/api/v1/admin/archive/risks", params={"q": key}).json()["total"] == 0
    assert client.get(f"/api/v1/risks/{rid}").status_code == 404


def test_purge_requires_archived(client):
    app = _app(client, swci="SWCI-ARC2")
    r = _risk(client, app["id"], title="Still live")
    bad = client.delete(f"/api/v1/admin/archive/risks/{r['id']}")
    assert bad.status_code == 422


def test_archive_list_requires_admin_archive(client):
    app = _app(client, swci="SWCI-ARC3")
    r = _risk(client, app["id"], title="User archive")
    assert client.delete(f"/api/v1/risks/{r['id']}").status_code == 200
    # Legacy "user" role from roles.yaml has no admin.archive
    h = as_user("plain.user", ["user"])
    assert client.get("/api/v1/admin/archive/risks", headers=h).status_code == 403
    assert client.post(f"/api/v1/admin/archive/risks/{r['id']}/restore", headers=h).status_code == 403
