"""Streams: isolation by stream, named-person access, routing from the
application, stream/risk lead powers, and lead approvals."""
from datetime import date, timedelta

from tests.conftest import as_user

ADMIN = {}                                     # dev mode default = dev.admin (admin)
SL = as_user("s.lead", ["user"])               # Agency Trading stream lead
RL = as_user("r.lead", ["user"])               # Agency Trading risk lead
MEM = as_user("m.ember", ["user"])             # Agency Trading member
OUT = as_user("o.ther", ["user"])              # Cash Equities member


def _setup(c):
    for u in ("s.lead", "r.lead", "m.ember", "o.ther"):
        c.post("/api/v1/admin/users", json={"user_id": u, "display_name": u.upper()})
    at = c.post("/api/v1/admin/teams", json={"name": "Agency Trading"}).json()
    ce = c.post("/api/v1/admin/teams", json={"name": "Cash Equities"}).json()
    for u, role in (("s.lead", "stream_lead"), ("r.lead", "risk_lead"), ("m.ember", "member")):
        assert c.post("/api/v1/streams/%d/members" % at["id"], json={"user_id": u, "role": role}).status_code == 200
    c.post("/api/v1/streams/%d/members" % ce["id"], json={"user_id": "o.ther", "role": "member"})
    app_at = c.post("/api/v1/applications", json={"swci": "AT-OMS", "name": "Agency OMS"}).json()
    app_ce = c.post("/api/v1/applications", json={"swci": "CE-ALGO", "name": "Cash Algo"}).json()
    r = c.post("/api/v1/applications/stream", json={"application_ids": [app_at["id"]], "stream_id": at["id"]})
    assert r.status_code == 200
    c.post("/api/v1/applications/stream", json={"application_ids": [app_ce["id"]], "stream_id": ce["id"]})
    return at, ce, app_at, app_ce


def _risk(c, app, headers=ADMIN, **kw):
    body = {"title": "R", "category_code": "OPS", "severity_code": "HIGH", "application_ids": [app["id"]]}
    body.update(kw)
    r = c.post("/api/v1/risks", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def test_risks_route_to_the_applications_stream_and_stay_inside_it(client):
    at, ce, app_at, app_ce = _setup(client)
    a = _risk(client, app_at, title="AT risk")
    b = _risk(client, app_ce, title="CE risk")
    assert a["team"]["name"] == "Agency Trading" and b["team"]["name"] == "Cash Equities"
    # A member raises on their stream's application.
    m = _risk(client, app_at, headers=MEM, title="raised by member")
    assert m["assigned_team_id"] == at["id"]
    # ...but not on another stream's application.
    bad = client.post("/api/v1/risks", headers=MEM, json={"title": "x", "category_code": "OPS", "severity_code": "HIGH",
                                                          "application_ids": [app_ce["id"]]})
    assert bad.status_code == 403

    def titles(h):
        return {r["title"] for r in client.get("/api/v1/risks?page_size=500", headers=h).json()["items"]}
    assert titles(MEM) == titles(SL) == titles(RL) == {"AT risk", "raised by member"}
    assert titles(OUT) == {"CE risk"}
    assert titles(ADMIN) >= {"AT risk", "CE risk", "raised by member"}
    assert client.get("/api/v1/risks/%d" % a["id"], headers=OUT).status_code == 404
    # The dashboard is the stream lead's overview: only their stream.
    assert client.get("/api/v1/dashboard/summary", headers=SL).json()["kpis"]["open"] == 2
    assert client.get("/api/v1/dashboard/summary", headers=OUT).json()["kpis"]["open"] == 1


def test_people_named_on_a_risk_see_that_risk_only(client):
    at, ce, app_at, app_ce = _setup(client)
    a = _risk(client, app_at, title="AT owned by outsider", remediation_owner="o.ther")
    _risk(client, app_at, title="AT other")
    seen = {r["title"] for r in client.get("/api/v1/risks?page_size=500", headers=OUT).json()["items"]}
    assert "AT owned by outsider" in seen and "AT other" not in seen
    assert client.get("/api/v1/risks/%d" % a["id"], headers=OUT).status_code == 200


def test_lead_powers(client):
    at, ce, app_at, app_ce = _setup(client)
    url = "/api/v1/streams/%d/members" % at["id"]
    # Risk lead adds members — including someone new to Lego (created as a plain user).
    r = client.post(url, headers=RL, json={"user_id": "new.joiner", "display_name": "New Joiner", "email": "nj@example.internal"})
    assert r.status_code == 200 and any(m["user_id"] == "new.joiner" for m in r.json()["members"])
    users = {u["user_id"]: u for u in client.get("/api/v1/admin/users").json()["items"]}
    assert users["new.joiner"]["role"] == "user"
    assert client.post(url, headers=RL, json={"user_id": "brand.new"}).status_code == 422   # needs a name
    # Risk lead can't make risk leads or touch the stream lead; stream lead can make risk leads.
    assert client.post(url, headers=RL, json={"user_id": "m.ember", "role": "risk_lead"}).status_code == 403
    assert client.delete(url + "/s.lead", headers=RL).status_code == 403
    assert client.post(url, headers=SL, json={"user_id": "m.ember", "role": "risk_lead"}).status_code == 200
    assert client.post(url, headers=SL, json={"user_id": "m.ember", "role": "stream_lead"}).status_code == 403
    # Members and other streams' people can't manage this stream.
    assert client.post(url, headers=OUT, json={"user_id": "o.ther"}).status_code == 403
    assert client.post(url, headers=as_user("new.joiner", ["user"]), json={"user_id": "x.y", "display_name": "X"}).status_code == 403
    # Stream creation stays admin-only.
    assert client.post("/api/v1/admin/teams", headers=SL, json={"name": "Rogue"}).status_code == 403
    assert client.delete(url + "/new.joiner", headers=RL).status_code == 200
    w = client.get("/api/v1/teams/%d/workload" % at["id"], headers=SL).json()
    assert w["my_role"] == "stream_lead" and w["can_manage"] and w["can_set_risk_lead"] and not w["can_set_stream_lead"]
    assert [a["swci"] for a in w["applications"]] == ["AT-OMS"]
    ov = client.get("/api/v1/teams/overview", headers=RL).json()
    card = next(t for t in ov["items"] if t["id"] == at["id"])
    assert card["my_role"] == "risk_lead" and card["can_manage"] and card["applications"] == 1


def test_member_proposes_acceptance_and_risk_lead_approves(client):
    at, ce, app_at, app_ce = _setup(client)
    r = _risk(client, app_at)
    got = client.get("/api/v1/risks/%d" % r["id"], headers=MEM).json()
    assert any(t["to_status"] == "RISK_ACCEPTED" for t in got["allowed_transitions"])
    ap = client.get("/api/v1/risks/%d/approvers?to_status=RISK_ACCEPTED" % r["id"], headers=MEM).json()
    assert ap[0]["user_id"] == "r.lead" and ap[0]["stream_role"] == "risk_lead"
    assert "o.ther" not in [u["user_id"] for u in ap]
    body = {"to_status": "RISK_ACCEPTED", "version": got["version"], "reason": "comp control", "evidence": "note",
            "approver": "r.lead", "expires_on": (date.today() + timedelta(days=60)).isoformat()}
    res = client.post("/api/v1/risks/%d/transition" % r["id"], headers=MEM, json=body).json()
    aid = res["pending_approval"]["id"]
    assert client.get("/api/v1/risks/%d" % r["id"], headers=RL).json()["pending_approval"]["can_decide"]
    assert client.post("/api/v1/approvals/%d/approve" % aid, headers=RL, json={}).json()["status"] == "approved"
    assert client.get("/api/v1/risks/%d" % r["id"], headers=MEM).json()["status_code"] == "RISK_ACCEPTED"


def test_moving_an_application_brings_its_unstreamed_risks(client):
    at, ce, app_at, app_ce = _setup(client)
    loose = client.post("/api/v1/applications", json={"swci": "LOOSE", "name": "Loose"}).json()
    r1 = _risk(client, loose, title="loose 1")
    assert r1["assigned_team_id"] is None
    res = client.post("/api/v1/applications/stream", json={"application_ids": [loose["id"]], "stream_id": ce["id"]}).json()
    assert res == {"applications": 1, "risks_moved": 1}
    assert client.get("/api/v1/risks/%d" % r1["id"], headers=OUT).status_code == 200
    apps = client.get("/api/v1/applications?stream=%d" % ce["id"]).json()["items"]
    assert {a["swci"] for a in apps} == {"CE-ALGO", "LOOSE"}
    assert client.get("/api/v1/applications?stream=none").json()["total"] == 0


def test_users_and_access_shows_stream_roles(client):
    at, ce, app_at, app_ce = _setup(client)
    users = {u["user_id"]: u for u in client.get("/api/v1/admin/users").json()["items"]}
    assert users["s.lead"]["streams"] == [{"id": at["id"], "name": "Agency Trading", "color": at["color"], "role": "stream_lead", "admin": False}]
    assert users["o.ther"]["streams"][0]["name"] == "Cash Equities" and users["dev.admin"]["streams"] == []
    roles = client.get("/api/v1/admin/roles").json()
    assert [r["key"] for r in roles["stream_roles"]] == ["stream_admin", "stream_lead", "risk_lead", "member"]


def test_choosing_a_stream_shows_only_its_people(client):
    """With a stream chosen in the header, Users & access and View as list only the people who work in it."""
    at, ce, app_at, app_ce = _setup(client)
    client.post("/api/v1/admin/users", json={"user_id": "l.ead", "display_name": "L", "role": "swci_lead"})
    v = client.get("/api/v1/applications/%d" % app_at["id"]).json()["version"]
    r = client.patch("/api/v1/work/swcis/%d" % app_at["id"], json={"version": v, "lead": "l.ead"})
    assert r.status_code == 200, r.text
    pick = {"X-Stream": str(at["id"])}
    users = {u["user_id"] for u in client.get("/api/v1/admin/users", headers=pick).json()["items"]}
    assert users == {"s.lead", "r.lead", "m.ember", "l.ead"}
    seen = {u["user_id"] for u in client.get("/api/v1/me", headers=pick).json()["view_as"]}
    assert seen == users | {"dev.admin"}          # the caller stays, so the switch still says who they are
    everyone = {u["user_id"] for u in client.get("/api/v1/admin/users").json()["items"]}
    assert {"o.ther", "dev.admin"} <= everyone and {u["user_id"] for u in client.get("/api/v1/me").json()["view_as"]} >= everyone


def test_view_as_in_a_stream_keeps_the_way_back_and_ignores_unknown_streams(client):
    at, ce, app_at, app_ce = _setup(client)
    # Looking as a member of the stream: still only its people, and dev.admin to get back.
    seen = {u["user_id"] for u in client.get("/api/v1/me", headers={**MEM, "X-Stream": str(at["id"])}).json()["view_as"]}
    assert seen == {"s.lead", "r.lead", "m.ember", "dev.admin"}
    # A stream that does not exist narrows nothing.
    everyone = {u["user_id"] for u in client.get("/api/v1/me").json()["view_as"]}
    assert {u["user_id"] for u in client.get("/api/v1/me", headers={"X-Stream": "999999"}).json()["view_as"]} == everyone
