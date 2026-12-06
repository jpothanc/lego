"""Password sign-in: login names, first-time passwords, rules, lockout, admin reset, and the on/off setting."""
import pytest
from sqlalchemy import select

from app.db.tables import app_user, user_session
from app.services.auth_service import check_password, hash_password, suggest_login
from fastapi.testclient import TestClient

from tests.conftest import _client

GOOD = "Blue-Harbour-42"


@pytest.fixture()
def k(settings, db):
    c = _client(settings, db)
    for u, role in (("j.park", "user"), ("dev.helper", "admin")):
        assert c.post("/api/v1/admin/users", json={"user_id": u, "display_name": u.title(), "role": role}).status_code == 201
    v = c.get("/api/v1/admin/settings").json()["version"]       # turned on as an admin does it, in Administration > Settings
    assert c.patch("/api/v1/admin/settings", json={"values": {"auth.passwords": True}, "version": v}).json()["values"]["auth.passwords"] is True
    c.cookies.clear()
    return {"c": c, "db": db, "settings": settings}


def _login(c, login, password=None):
    return c.post("/api/v1/auth/login", json={"login": login, "password": password})


def test_login_names_are_short_and_unique():
    assert suggest_login("n.kowalski", set()) == "nkowals"
    assert suggest_login("CORP\\jpark", set()) == "jpark"
    assert suggest_login("n.kowalski", {"nkowals"}) == "nkowal2"
    assert suggest_login("7up", set()) == "u7up"


def test_passwords_are_kept_only_as_a_salted_hash():
    h = hash_password(GOOD)
    assert GOOD not in h and h.startswith("pbkdf2_sha256$600000$") and hash_password(GOOD) != h
    assert check_password(GOOD, h) and not check_password("blue-harbour-42", h) and not check_password(GOOD, None)


def test_signing_in_is_needed_once_it_is_on(k):
    c = k["c"]
    assert c.get("/api/v1/auth/status").json()["enabled"] is True
    r = c.get("/api/v1/me")
    assert r.status_code == 401 and r.json()["error"]["details"]["reason"] == "signin"
    # X-User / X-Roles (dev "view as") open nothing any more.
    assert c.get("/api/v1/me", headers={"X-User": "dev.admin", "X-Roles": "admin"}).status_code == 401


def test_first_sign_in_chooses_a_password_then_signs_in(k):
    c, db = k["c"], k["db"]
    users = {u["user_id"]: u for u in _signed_in_admin(k).get("/api/v1/admin/users").json()["items"]}
    assert users["j.park"]["login_name"] == "jpark" and users["j.park"]["password_set"] is False
    c.cookies.clear()
    r = _login(c, "JPARK")
    assert r.status_code == 200 and r.json()["state"] == "set_password" and "lego_session" not in r.cookies
    # Rules: weak, a mismatch, or the login name in it are refused.
    assert c.post("/api/v1/auth/password", json={"login": "jpark", "password": "short", "confirm": "short"}).status_code == 422
    assert c.post("/api/v1/auth/password", json={"login": "jpark", "password": GOOD, "confirm": GOOD + "x"}).status_code == 422
    bad = c.post("/api/v1/auth/password", json={"login": "jpark", "password": "Jpark-is-me-1", "confirm": "Jpark-is-me-1"})
    assert bad.status_code == 422 and "not your login name" in bad.json()["error"]["details"][0]["message"]
    r = c.post("/api/v1/auth/password", json={"login": "jpark", "password": GOOD, "confirm": GOOD})
    assert r.status_code == 200 and r.json()["state"] == "ok"
    me = c.get("/api/v1/me").json()
    assert me["user_id"] == "j.park" and me["signed_in_with_password"] is True and me["view_as"] is None
    with db.read() as conn:
        stored = conn.execute(select(app_user.c.password_hash).where(app_user.c.user_id == "j.park")).scalar()
        tokens = [r[0] for r in conn.execute(select(user_session.c.token_hash))]
    assert stored and GOOD not in stored and c.cookies.get("lego_session") not in tokens     # only hashes are kept
    # Once set, it can't be claimed again.
    assert c.post("/api/v1/auth/password", json={"login": "jpark", "password": GOOD + "!", "confirm": GOOD + "!"}).status_code == 409
    # Signing out ends the session.
    assert c.post("/api/v1/auth/logout").status_code == 204
    c.cookies.clear()
    assert c.get("/api/v1/me").status_code == 401
    assert _login(c, "jpark", GOOD).json()["state"] == "ok" and c.get("/api/v1/me").status_code == 200
    assert _login(c, "j.park", GOOD).json()["state"] == "ok"           # the full user id works too


def test_wrong_passwords_lock_the_login_and_an_admin_reset_clears_it(k):
    c = k["c"]
    _set(c, "jpark")
    c.cookies.clear()
    for i in range(4):
        r = _login(c, "jpark", "Wrong-Pass-" + str(i))
        assert r.status_code == 401 and r.json()["error"]["details"]["reason"] == "wrong"
    r = _login(c, "jpark", "Wrong-Pass-5")
    assert r.status_code == 423 and r.json()["error"]["details"]["reason"] == "locked"
    assert _login(c, "jpark", GOOD).status_code == 423                  # even the right one, while locked
    assert _login(c, "nobody", GOOD).status_code == 401                 # unknown logins look like wrong passwords
    admin = _signed_in_admin(k)
    pk = {u["user_id"]: u for u in admin.get("/api/v1/admin/users").json()["items"]}["j.park"]
    assert pk["locked"] is True
    assert c.post("/api/v1/admin/users/%d/reset-password" % pk["id"]).status_code in (401, 403)     # not an admin
    assert admin.post("/api/v1/admin/users/%d/reset-password" % pk["id"]).json()["login"] == "jpark"
    c.cookies.clear()
    assert _login(c, "jpark", GOOD).json()["state"] == "set_password"   # chooses a new one
    assert c.post("/api/v1/auth/password", json={"login": "jpark", "password": "Green-Field-77", "confirm": "Green-Field-77"}).status_code == 200


def test_admins_set_login_names_and_change_passwords(k):
    admin = _signed_in_admin(k)
    pk = {u["user_id"]: u for u in admin.get("/api/v1/admin/users").json()["items"]}["j.park"]["id"]
    assert admin.patch("/api/v1/admin/users/%d" % pk, json={"login_name": "j.p!"}).status_code == 422
    assert admin.patch("/api/v1/admin/users/%d" % pk, json={"login_name": "devhelp"}).status_code == 422     # taken (dev.helper)
    assert admin.patch("/api/v1/admin/users/%d" % pk, json={"login_name": "JinP"}).json()["login_name"] == "jinp"
    r = admin.post("/api/v1/admin/users", json={"user_id": "a.new", "login_name": "anew01", "display_name": "A New"})
    assert r.status_code == 201 and r.json()["login_name"] == "anew01" and r.json()["password_set"] is False
    assert admin.post("/api/v1/auth/change-password", json={"current": "nope", "password": "Red-Kite-9090", "confirm": "Red-Kite-9090"}).status_code == 422
    assert admin.post("/api/v1/auth/change-password", json={"current": GOOD, "password": "Red-Kite-9090", "confirm": "Red-Kite-9090"}).status_code == 200


def test_deactivating_someone_signs_them_out(k):
    c = k["c"]
    _set(c, "jpark")
    assert c.get("/api/v1/me").status_code == 200
    admin = _signed_in_admin(k)
    u = {u["user_id"]: u for u in admin.get("/api/v1/admin/users").json()["items"]}["j.park"]
    admin.patch("/api/v1/admin/users/%d" % u["id"], json={"active": False, "version": u["version"]})
    assert c.get("/api/v1/me").status_code == 401


def test_turning_it_off_is_an_admin_setting_and_lets_everyone_in_again(k):
    admin = _signed_in_admin(k)
    got = admin.get("/api/v1/admin/settings").json()
    assert got["values"]["auth.passwords"] is True
    r = admin.patch("/api/v1/admin/settings", json={"values": {"auth.passwords": False}, "version": got["version"]})
    assert r.status_code == 200 and r.json()["values"]["auth.passwords"] is False
    anon = _client(k["settings"], k["db"])
    assert anon.get("/api/v1/me").status_code == 200        # dev sign-in again: testing without passwords
    assert anon.post("/api/v1/auth/login", json={"login": "jpark"}).status_code == 409


# ── helpers ──────────────────────────────────────────────────────────

def _set(c, login, password=GOOD):
    c.cookies.clear()
    assert _login(c, login).json()["state"] == "set_password"
    assert c.post("/api/v1/auth/password", json={"login": login, "password": password, "confirm": password}).status_code == 200


def _signed_in_admin(k):
    a = TestClient(k["c"].app)          # the same server, its own browser
    r = _login(a, "devhelp")
    if r.json().get("state") == "set_password":
        assert a.post("/api/v1/auth/password", json={"login": "devhelp", "password": GOOD, "confirm": GOOD}).status_code == 200
    else:
        assert _login(a, "devhelp", GOOD).status_code == 200
    return a


def test_admins_view_as_someone_read_only_and_it_is_audited(k):
    c = k["c"]
    _set(c, "jpark")                                   # j.park can sign in (a User)
    admin = _signed_in_admin(k)
    me = admin.get("/api/v1/me").json()
    assert "j.park" in [x["user_id"] for x in me["view_as"]] and me["viewed_by"] is None
    assert admin.post("/api/v1/auth/view-as", json={"user_id": "j.park"}).json()["viewing"] == "j.park"
    seen = admin.get("/api/v1/me", headers={"X-User": "j.park"}).json()
    assert seen["user_id"] == "j.park" and seen["viewed_by"] == "dev.helper" and seen["role"] == "user"
    assert next(x for x in seen["view_as"] if x["is_default"])["user_id"] == "dev.helper"      # the way back
    # Read-only: nothing is saved in their name.
    r = admin.post("/api/v1/admin/users", headers={"X-User": "j.park"}, json={"user_id": "x.y", "display_name": "X"})
    assert r.status_code == 403 and r.json()["error"]["details"]["reason"] == "viewing_as"
    log = [e["action"] for e in admin.get("/api/v1/audit?entity_type=user").json()["items"]]
    assert "viewed_as" in log
    # "Make changes as …" switched on: allowed, as j.park and with j.park's rights only (not the Admin's).
    act = {"X-User": "j.park", "X-View-Act": "1"}
    assert admin.post("/api/v1/inbox/read", headers=act, json={}).status_code == 200
    r = admin.post("/api/v1/admin/users", headers=act, json={"user_id": "x.y", "display_name": "X"})
    assert r.status_code == 403 and (r.json()["error"].get("details") or {}).get("reason") != "viewing_as"
    assert c.post("/api/v1/inbox/read", headers={"X-View-Act": "1"}, json={}).status_code == 200      # harmless without viewing
    assert admin.post("/api/v1/auth/view-as", json={}).json()["viewing"] is None


def test_a_change_made_while_acting_for_someone_names_the_admin(db):
    from app.core.context import acting
    from app.services import audit
    t = acting.set({"by": "dev.helper"})
    try:
        with db.begin() as conn:
            audit.write(conn, actor="j.park", entity_type="work_priority", entity_id=1, action="accepted")
    finally:
        acting.reset(t)
    with db.begin() as conn:
        audit.write(conn, actor="j.park", entity_type="work_priority", entity_id=1, action="commented")
    with db.read() as conn:
        got = {e["action"]: e["acted_by"] for e in audit.history(conn, "work_priority", 1)}
    assert got == {"accepted": "dev.helper", "commented": None}


def test_only_admins_can_view_as_and_the_header_alone_opens_nothing(k):
    c = k["c"]
    _set(c, "jpark")
    assert c.post("/api/v1/auth/view-as", json={"user_id": "dev.helper"}).status_code == 403
    me = c.get("/api/v1/me", headers={"X-User": "dev.helper"}).json()      # ignored: still j.park, with no switch
    assert me["user_id"] == "j.park" and me["viewed_by"] is None and me["view_as"] is None


def test_usage_records_sign_ins_and_ignores_view_as(k):
    c = k["c"]
    _set(c, "jpark")
    admin = _signed_in_admin(k)
    u = admin.get("/api/v1/admin/usage?days=1").json()
    me = next(x for x in u["users"] if x["user_id"] == "dev.helper")
    assert me["last_signin"]                                              # the password sign-in above
    assert admin.post("/api/v1/auth/view-as", json={"user_id": "j.park"}).status_code == 200
    r = admin.post("/api/v1/usage", headers={"X-User": "j.park"}, json={"events": [{"kind": "view", "screen": "/"}]})
    assert r.status_code == 200 and r.json()["saved"] == 0               # an Admin looking as j.park: not j.park's use
