from tests.conftest import as_user


def _add(client, uid, role="user", **kw):
    r = client.post("/api/v1/admin/users", json={"user_id": uid, "display_name": uid.title(), "role": role, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_bootstrap_admin_and_me(client):
    me = client.get("/api/v1/me").json()
    assert me["user_id"] == "dev.admin" and me["role"] == "admin"
    assert "admin.users" in me["permissions"]
    users = client.get("/api/v1/admin/users").json()["items"]
    assert [u["user_id"] for u in users] == ["dev.admin"]


def test_unregistered_and_deactivated_users_are_refused(settings, db):
    from fastapi.testclient import TestClient
    from app.main import create_app
    settings.auth.mode = "header"
    c = TestClient(create_app(settings, db))
    r = c.get("/api/v1/me", headers={"X-User": "stranger"})
    assert r.status_code == 403 and r.json()["error"]["details"]["reason"] == "not_registered"
    assert c.get("/api/v1/me").status_code == 401
    # bootstrap admin can sign in, then add the stranger as a user
    admin = {"X-User": "dev.admin"}
    u = c.post("/api/v1/admin/users", headers=admin, json={"user_id": "Stranger", "display_name": "S"}).json()
    me = c.get("/api/v1/me", headers={"X-User": "STRANGER"}).json()   # login is case-insensitive
    assert me["role"] == "user" and "admin.meta" not in me["permissions"]
    # header mode ignores X-Roles: no self-promotion
    assert c.get("/api/v1/admin/users", headers={"X-User": "stranger", "X-Roles": "admin"}).status_code == 403
    c.patch("/api/v1/admin/users/%d" % u["id"], headers=admin, json={"active": False})
    r = c.get("/api/v1/me", headers={"X-User": "stranger"})
    assert r.status_code == 403 and r.json()["error"]["details"]["reason"] == "deactivated"


def test_user_role_permissions_are_editable(settings, db):
    from fastapi.testclient import TestClient
    from app.main import create_app
    settings.auth.mode = "header"
    c = TestClient(create_app(settings, db))
    admin = {"X-User": "dev.admin"}
    c.post("/api/v1/admin/users", headers=admin, json={"user_id": "u1", "display_name": "U1"})
    u = {"X-User": "u1"}
    roles = c.get("/api/v1/admin/roles", headers=admin).json()
    assert roles["roles"][0]["locked"] and "admin.users" in roles["roles"][0]["permissions"]
    from app.security.permissions import DEFAULT_USER_PERMISSIONS
    assert set(roles["roles"][1]["permissions"]) == set(DEFAULT_USER_PERMISSIONS)
    assert "risk.read_all" not in DEFAULT_USER_PERMISSIONS     # seeing every stream is for admins
    # u1 owns the application, so may raise risks on it without being in a stream
    app = c.post("/api/v1/applications", headers=admin, json={"swci": "S1", "name": "A", "owner": "u1"}).json()
    body = {"title": "t", "category_code": "OPS", "severity_code": "LOW", "application_ids": [app["id"]]}
    assert c.post("/api/v1/risks", headers=u, json=body).status_code == 201
    # admin takes "raise risks" away from Users
    r = c.put("/api/v1/admin/roles/user", headers=admin, json={"permissions": ["risk.read_all"]})
    assert r.status_code == 200
    assert c.post("/api/v1/risks", headers=u, json=body).status_code == 403
    # admin-only permissions can't be granted to Users
    assert c.put("/api/v1/admin/roles/user", headers=admin, json={"permissions": ["admin.users"]}).status_code == 422
    assert c.get("/api/v1/admin/roles", headers=u).status_code == 403


def test_last_admin_and_self_protection(client):
    me = client.get("/api/v1/admin/users").json()["items"][0]
    r = client.patch("/api/v1/admin/users/%d" % me["id"], json={"role": "user"})
    assert r.status_code == 409
    assert client.delete("/api/v1/admin/users/%d" % me["id"]).status_code == 409
    other = _add(client, "second.admin", role="admin")
    # demoting another admin is fine while you remain
    assert client.patch("/api/v1/admin/users/%d" % other["id"], json={"role": "user"}).json()["role"] == "user"
    assert client.delete("/api/v1/admin/users/%d" % other["id"]).status_code == 204


def test_validation_and_duplicates(client):
    bad = client.post("/api/v1/admin/users", json={"user_id": "x", "email": "nope", "role": "boss"})
    fields = {d["field"] for d in bad.json()["error"]["details"]}
    assert {"user_id", "email", "role"} <= fields
    _add(client, "dup.user")
    assert client.post("/api/v1/admin/users", json={"user_id": "DUP.USER"}).status_code == 409


def test_directory_and_audit(client):
    _add(client, "z.zed", display_name="Zed")
    d = client.get("/api/v1/users", headers=as_user("someone", ["read_only"])).json()["items"]
    assert {"user_id": "z.zed", "display_name": "Zed"} in d


def test_user_management_requires_admin(client):
    h = as_user("lead", ["risk_lead"])
    assert client.get("/api/v1/admin/users", headers=h).status_code == 403
    assert client.post("/api/v1/admin/users", headers=h, json={"user_id": "x1"}).status_code == 403
