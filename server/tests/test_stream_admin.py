"""Admin per stream: a stream lead with the admin flag runs Users & access for their streams' people, nobody else's."""
import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def c(settings, db):
    settings.auth.mode = "header"
    return TestClient(create_app(settings, db))


ADMIN = {"X-User": "dev.admin"}
SA = {"X-User": "s.admin"}


def _add(c, uid, role="user", h=ADMIN, **kw):
    r = c.post("/api/v1/admin/users", headers=h, json={"user_id": uid, "display_name": uid.title(), "role": role, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def _stream(c, name):
    return c.post("/api/v1/admin/teams", headers=ADMIN, json={"name": name}).json()["id"]


def _join(c, sid, uid, role="member", h=ADMIN):
    return c.post("/api/v1/streams/%d/members" % sid, headers=h, json={"user_id": uid, "role": role})


@pytest.fixture()
def world(c):
    a, b = _stream(c, "Alpha"), _stream(c, "Beta")
    _add(c, "s.admin")
    assert _join(c, a, "s.admin", "stream_admin").status_code == 200
    _add(c, "in.alpha"); _join(c, a, "in.alpha")
    _add(c, "in.beta"); _join(c, b, "in.beta")
    return {"a": a, "b": b, "ids": {u["user_id"]: u for u in c.get("/api/v1/admin/users", headers=ADMIN).json()["items"]}}


def test_a_stream_admin_is_a_stream_lead_with_the_admin_flag(c, world):
    t = c.get("/api/v1/teams/%d/workload" % world["a"], headers=SA).json()
    m = {x["user_id"]: x for x in t["team"]["members"]}["s.admin"]
    assert m["role"] == "stream_lead" and m["admin"] is True
    assert t["can_set_stream_lead"] is True and t["can_set_stream_admin"] is False
    assert c.get("/api/v1/me", headers=SA).json()["admin_of"] == [world["a"]]
    row = world["ids"]["s.admin"]["streams"][0]
    assert row["admin"] is True and row["role"] == "stream_lead"


def test_they_see_and_manage_only_their_streams_people(c, world):
    seen = {u["user_id"] for u in c.get("/api/v1/admin/users", headers=SA).json()["items"]}
    assert seen == {"s.admin", "in.alpha"}
    alpha, beta = world["ids"]["in.alpha"], world["ids"]["in.beta"]
    assert c.patch("/api/v1/admin/users/%d" % alpha["id"], headers=SA, json={"display_name": "Alpha One"}).json()["display_name"] == "Alpha One"
    assert c.patch("/api/v1/admin/users/%d" % beta["id"], headers=SA, json={"display_name": "Nope"}).status_code == 403
    assert c.post("/api/v1/admin/users/%d/reset-password" % alpha["id"], headers=SA).status_code == 200
    assert c.post("/api/v1/admin/users/%d/reset-password" % beta["id"], headers=SA).status_code == 403
    assert c.delete("/api/v1/admin/users/%d" % alpha["id"], headers=SA).status_code == 403
    assert c.patch("/api/v1/admin/users/%d" % alpha["id"], headers=SA, json={"active": False}).status_code == 403


def test_they_add_and_clone_people_into_their_stream_but_never_hand_out_admin(c, world):
    new = _add(c, "new.one", "risk_member", h=SA)
    assert _join(c, world["a"], "new.one", h=SA).status_code == 200
    assert "new.one" in {u["user_id"] for u in c.get("/api/v1/admin/users", headers=SA).json()["items"]}
    assert c.post("/api/v1/admin/users", headers=SA, json={"user_id": "x.adm", "display_name": "X", "role": "admin"}).status_code == 403
    assert c.post("/api/v1/admin/users", headers=SA, json={"user_id": "x.adm", "display_name": "X", "extra_roles": ["admin"]}).status_code == 403
    assert c.patch("/api/v1/admin/users/%d" % new["id"], headers=SA, json={"extra_roles": ["admin"]}).status_code == 403
    # Admins themselves are out of reach, even in their stream.
    _join(c, world["a"], "dev.admin")
    me = {u["user_id"]: u for u in c.get("/api/v1/admin/users", headers=SA).json()["items"]}["dev.admin"]
    assert c.patch("/api/v1/admin/users/%d" % me["id"], headers=SA, json={"display_name": "Hijack"}).status_code == 403


def test_stream_roles_they_may_set_and_the_ones_only_admins_set(c, world):
    a = world["a"]
    assert _join(c, a, "in.alpha", "stream_lead", h=SA).status_code == 200          # more than a stream lead may
    assert _join(c, a, "in.alpha", "stream_admin", h=SA).status_code == 403         # appointing stream admins: Admins only
    _add(c, "s.two"); _join(c, a, "s.two", "stream_admin")
    assert c.delete("/api/v1/streams/%d/members/s.two" % a, headers=SA).status_code == 403
    assert _join(c, world["b"], "in.beta", "risk_lead", h=SA).status_code == 403     # not their stream
    # Losing the flag takes Users & access away.
    assert _join(c, a, "s.admin", "member").status_code == 200
    assert c.get("/api/v1/admin/users", headers=SA).status_code == 403


def test_without_a_stream_admin_seat_users_and_access_stays_closed(c, world):
    assert c.get("/api/v1/admin/users", headers={"X-User": "in.alpha"}).status_code == 403
    assert c.get("/api/v1/me", headers={"X-User": "in.alpha"}).json()["admin_of"] == []
