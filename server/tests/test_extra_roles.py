"""More than one access level: Admin and Risk team on top of the main level, one active at a time (X-Act-As)."""
import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def c(settings, db):
    settings.auth.mode = "header"           # real sign-in: X-Roles is ignored, only X-Act-As can pick a level
    return TestClient(create_app(settings, db))


ADMIN = {"X-User": "dev.admin"}


def _add(c, uid, role="user", **kw):
    r = c.post("/api/v1/admin/users", headers=ADMIN, json={"user_id": uid, "display_name": uid.title(), "role": role, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_an_admin_who_is_also_risk_team_switches_between_them(c):
    u = _add(c, "j.both", "admin", extra_roles=["risk_member", "admin"])
    assert u["role"] == "admin" and u["extra_roles"] == ["risk_member"]        # the main level is never repeated
    me = c.get("/api/v1/me", headers={"X-User": "j.both"}).json()
    assert me["role"] == "admin" and me["can_act_as"] == ["admin", "risk_member"] and "admin.users" in me["permissions"]
    team = c.get("/api/v1/me", headers={"X-User": "j.both", "X-Act-As": "risk_member"}).json()
    assert team["role"] == "risk_member" and "admin.users" not in team["permissions"]
    assert c.get("/api/v1/admin/users", headers={"X-User": "j.both", "X-Act-As": "risk_member"}).status_code == 403
    # Listed as Risk team (assignee pickers) whichever level they act in.
    assert "j.both" in [x["user_id"] for x in c.get("/api/v1/risk-members", headers=ADMIN).json()["items"]]


def test_nobody_acts_in_a_level_they_do_not_hold(c):
    _add(c, "p.plain")
    for lvl in ("admin", "risk_member", "nonsense"):
        me = c.get("/api/v1/me", headers={"X-User": "p.plain", "X-Act-As": lvl}).json()
        assert me["role"] == "user" and me["can_act_as"] == ["user"]


def test_only_admin_and_risk_team_go_on_top(c):
    r = c.post("/api/v1/admin/users", headers=ADMIN, json={"user_id": "x.bad", "display_name": "X", "extra_roles": ["swci_lead"]})
    assert r.status_code == 422 and r.json()["error"]["details"][0]["field"] == "extra_roles"
    u = _add(c, "x.two", "user", extra_roles=["risk_member"])
    # Becoming a SWCI lead keeps the extras.
    assert c.patch("/api/v1/admin/users/%d" % u["id"], headers=ADMIN, json={"role": "swci_lead"}).json()["extra_roles"] == ["risk_member"]


def test_a_swci_lead_who_is_also_admin_switches_out_of_the_allow_list(c):
    u = _add(c, "x.swci", "swci_lead", extra_roles=["admin"])
    assert u["role"] == "swci_lead" and u["extra_roles"] == ["admin"]
    me = c.get("/api/v1/me", headers={"X-User": "x.swci"}).json()
    assert me["role"] == "swci_lead" and me["can_act_as"] == ["swci_lead", "admin"]
    assert c.get("/api/v1/admin/users", headers={"X-User": "x.swci"}).status_code == 403
    assert c.get("/api/v1/admin/users", headers={"X-User": "x.swci", "X-Act-As": "admin"}).status_code == 200


def test_an_extra_admin_counts_for_the_last_admin_rule(c):
    me = {u["user_id"]: u for u in c.get("/api/v1/admin/users", headers=ADMIN).json()["items"]}["dev.admin"]
    other = _add(c, "a.extra", "user", extra_roles=["admin"])
    # dev.admin can be demoted by the other admin, who is an admin only as an extra.
    r = c.patch("/api/v1/admin/users/%d" % me["id"], headers={"X-User": "a.extra", "X-Act-As": "admin"}, json={"role": "user"})
    assert r.status_code == 200
    # Now a.extra is the only admin: taking the extra away is refused.
    r = c.patch("/api/v1/admin/users/%d" % other["id"], headers={"X-User": "a.extra", "X-Act-As": "admin"}, json={"extra_roles": []})
    assert r.status_code == 409


def test_risk_team_as_an_extra_still_cannot_lead_a_stream(c):
    lead = _add(c, "s.lead")
    t = c.post("/api/v1/admin/teams", headers=ADMIN, json={"name": "Alpha"}).json()
    assert c.post("/api/v1/admin/teams/%d/members" % t["id"], headers=ADMIN, json={"user_id": "s.lead", "role": "lead"}).status_code == 200
    assert c.patch("/api/v1/admin/users/%d" % lead["id"], headers=ADMIN, json={"extra_roles": ["risk_member"]}).status_code == 409
    _add(c, "r.extra", "user", extra_roles=["risk_member"])
    assert c.post("/api/v1/admin/teams/%d/members" % t["id"], headers=ADMIN, json={"user_id": "r.extra", "role": "lead"}).status_code == 422
