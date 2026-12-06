"""Crews: groups of SWCIs inside a stream. Managed by admins and the stream's leads. People with the Crew access
level work as risk team in their crews' streams, with the Crews screen as their home."""
from datetime import date, timedelta

import pytest

from tests.conftest import as_user

SL = as_user("s.lead", ["user"])          # Agency Trading stream lead
RL = as_user("r.lead", ["user"])          # Agency Trading risk lead
MEM = as_user("m.ember", ["user"])        # Agency Trading member
CL = as_user("c.lead", ["user"])          # crew lead of Crew A, in no stream
CO = as_user("c.other", ["user"])         # member of Crew B
OUT = as_user("o.ther", ["user"])         # Cash Equities risk lead
DUE = (date.today() + timedelta(days=14)).isoformat()


@pytest.fixture()
def k(client):
    c = client
    for u in ("s.lead", "r.lead", "m.ember", "c.lead", "c.other", "o.ther", "sw.lead"):
        assert c.post("/api/v1/admin/users", json={"user_id": u, "display_name": u.upper()}).status_code == 201
    at = c.post("/api/v1/admin/teams", json={"name": "Agency Trading"}).json()
    ce = c.post("/api/v1/admin/teams", json={"name": "Cash Equities"}).json()
    for t, u, r in ((at, "s.lead", "stream_lead"), (at, "r.lead", "risk_lead"), (at, "m.ember", "member"), (ce, "o.ther", "risk_lead")):
        assert c.post("/api/v1/streams/%d/members" % t["id"], json={"user_id": u, "role": r}).status_code == 200
    apps = {s: c.post("/api/v1/applications", json={"swci": s, "name": s + " app", "stream_id": t["id"]}).json()
            for s, t in (("AT-1", at), ("AT-2", at), ("AT-3", at), ("CE-1", ce))}
    return {"c": c, "at": at, "ce": ce, "apps": apps}


def _crew(k, name, h=None, stream="at"):
    r = k["c"].post("/api/v1/crews", json={"stream_id": k[stream]["id"], "name": name}, headers=h or {})
    assert r.status_code == 201, r.text
    return r.json()


def test_crews_are_kept_by_admins_and_the_streams_leads(k):
    c = k["c"]
    a = _crew(k, "Crew A")
    assert a["stream_id"] == k["at"]["id"] and a["swci_count"] == 0 and a["can_manage"]
    assert _crew(k, "Crew B", SL)["name"] == "Crew B"                          # stream lead
    assert _crew(k, "Crew C", RL)["name"] == "Crew C"                          # risk lead
    assert c.post("/api/v1/crews", json={"stream_id": k["at"]["id"], "name": "X"}, headers=MEM).status_code == 403
    assert c.post("/api/v1/crews", json={"stream_id": k["ce"]["id"], "name": "X"}, headers=RL).status_code == 403
    assert c.post("/api/v1/crews", json={"stream_id": k["at"]["id"], "name": "crew a"}).status_code == 422   # taken, any case
    assert c.post("/api/v1/crews", json={"stream_id": k["ce"]["id"], "name": "Crew A"}).status_code == 201   # other stream: fine
    assert c.patch("/api/v1/crews/%d" % a["id"], json={"name": "Renamed"}, headers=MEM).status_code == 403
    assert c.patch("/api/v1/crews/%d" % a["id"], json={"name": "Crew A2"}, headers=OUT).status_code == 404     # not their stream
    # People: a lead brings in someone new; roles change in place.
    r = c.post("/api/v1/crews/%d/members" % a["id"], json={"user_id": "new.person", "role": "crew_lead"}, headers=SL)
    assert r.status_code == 422
    r = c.post("/api/v1/crews/%d/members" % a["id"], json={"user_id": "New.Person", "role": "crew_lead", "display_name": "New Person"}, headers=SL)
    assert r.status_code == 200 and r.json()["members"] == [{"user_id": "new.person", "role": "crew_lead", "display_name": "New Person"}]
    assert c.post("/api/v1/crews/%d/members" % a["id"], json={"user_id": "new.person", "role": "member"}).json()["members"][0]["role"] == "member"
    assert c.post("/api/v1/crews/%d/members" % a["id"], json={"user_id": "m.ember", "role": "boss"}).status_code == 422
    assert c.delete("/api/v1/crews/%d/members/new.person" % a["id"], headers=MEM).status_code == 403
    assert c.delete("/api/v1/crews/%d/members/new.person" % a["id"]).json()["members"] == []
    seen = {x["name"] for x in c.get("/api/v1/crews", headers=MEM).json()["items"]}
    assert seen == {"Crew A", "Crew B", "Crew C"}                              # the stream's crews, not the other stream's


def test_a_swci_is_in_one_crew_of_its_own_stream(k):
    c, apps = k["c"], k["apps"]
    a, b = _crew(k, "Crew A"), _crew(k, "Crew B")
    P = "/api/v1/crews/%d/swcis"
    assert c.put(P % a["id"], json={"application_ids": [apps["AT-1"]["id"], apps["AT-2"]["id"]]}, headers=RL).json()["changed"] == 2
    assert c.put(P % a["id"], json={"application_ids": [apps["CE-1"]["id"]]}).status_code == 422          # other stream
    assert c.put(P % a["id"], json={"application_ids": [apps["AT-3"]["id"]]}, headers=MEM).status_code == 403
    # Into another crew: out of the first one.
    r = c.put(P % b["id"], json={"application_ids": [apps["AT-2"]["id"]]}).json()
    assert r["changed"] == 1 and r["crew"]["swci_count"] == 1
    got = c.get("/api/v1/applications/%d" % apps["AT-2"]["id"]).json()
    assert (got["crew_id"], got["crew"]) == (b["id"], "Crew B")
    # Renaming the crew renames it on its SWCIs.
    c.patch("/api/v1/crews/%d" % b["id"], json={"name": "Crew Bee"})
    assert c.get("/api/v1/applications/%d" % apps["AT-2"]["id"]).json()["crew"] == "Crew Bee"
    # By name on the SWCI itself: only the stream's crews.
    v = c.get("/api/v1/applications/%d" % apps["AT-3"]["id"]).json()["version"]
    assert c.patch("/api/v1/applications/%d" % apps["AT-3"]["id"], json={"version": v, "crew": "Nope"}).status_code == 422
    r = c.patch("/api/v1/applications/%d" % apps["AT-3"]["id"], json={"version": v, "crew": "crew a"})
    assert r.status_code == 200 and (r.json()["crew_id"], r.json()["crew"]) == (a["id"], "Crew A")
    # Moving to another stream takes the SWCI out of its crew.
    assert c.post("/api/v1/applications/stream", json={"application_ids": [apps["AT-1"]["id"]], "stream_id": k["ce"]["id"]}).status_code == 200
    got = c.get("/api/v1/applications/%d" % apps["AT-1"]["id"]).json()
    assert (got["crew_id"], got["crew"]) == (None, None)
    # Taking out, and deleting a crew: its SWCIs stay in the stream.
    assert c.put(P % a["id"], json={"application_ids": [apps["AT-3"]["id"]], "mode": "remove"}).json()["changed"] == 1
    assert c.delete("/api/v1/crews/%d" % b["id"]).status_code == 204
    got = c.get("/api/v1/applications/%d" % apps["AT-2"]["id"]).json()
    assert (got["crew_id"], got["crew"], got["stream_id"]) == (None, None, k["at"]["id"])


def test_crew_people_follow_only_their_crews_and_cannot_change_anything(k):
    c, apps = k["c"], k["apps"]
    a, b = _crew(k, "Crew A"), _crew(k, "Crew B")
    c.put("/api/v1/crews/%d/swcis" % a["id"], json={"application_ids": [apps["AT-1"]["id"]]})
    c.put("/api/v1/crews/%d/swcis" % b["id"], json={"application_ids": [apps["AT-2"]["id"]]})
    c.post("/api/v1/crews/%d/members" % a["id"], json={"user_id": "c.lead", "role": "crew_lead"})
    c.post("/api/v1/crews/%d/members" % b["id"], json={"user_id": "c.other"})
    c.put("/api/v1/work/contacts", json={"application_ids": [apps["AT-1"]["id"], apps["AT-2"]["id"]], "leads": ["sw.lead"]})
    # A stream initiative with a row on each SWCI; one row prioritised to the lead.
    ini = c.post("/api/v1/initiatives", json={"name": "RHEL", "stream_id": k["at"]["id"]}).json()
    I = "/api/v1/initiatives/%d" % ini["id"]
    c.put(I + "/schema", json={"version": 0, "key_column": "Host", "columns": [{"label": "Host", "type": "text"}]})
    r1 = c.post(I + "/items", json={"application_id": apps["AT-1"]["id"], "attributes": {"host": "a1"}}).json()
    c.post(I + "/items", json={"application_id": apps["AT-1"]["id"], "attributes": {"host": "a2"}})
    c.post(I + "/items", json={"application_id": apps["AT-2"]["id"], "attributes": {"host": "b1"}})
    r = c.post("/api/v1/work/applications/%d/prioritise" % apps["AT-1"]["id"], headers=RL,
               json={"entries": [{"kind": "item", "ref_id": r1["id"]}], "due_date": DUE})
    assert r.status_code in (200, 201), r.text

    me = c.get("/api/v1/me", headers=CL).json()
    assert me["crews"] == [{"id": a["id"], "name": "Crew A", "stream_id": k["at"]["id"], "role": "crew_lead"}]
    assert [x["name"] for x in c.get("/api/v1/crews", headers=CL).json()["items"]] == ["Crew A"]
    g = c.get("/api/v1/crews/progress", headers=CL).json()
    assert [x["name"] for x in g["crews"]] == ["Crew A"]
    assert [(s["swci"], s["todo"], s["to_accept"], s["open"], s["lead"]) for s in g["swcis"]] == [("AT-1", 1, 1, 1, "sw.lead")]
    assert [(i["name"], i["swcis"], i["todo"], i["to_accept"]) for i in g["initiatives"]] == [("RHEL", 1, 1, 1)]
    assert len(g["items"]) == 1 and g["items"][0]["application"]["swci"] == "AT-1" and g["items"][0]["application"]["crew"] == "Crew A"
    assert not any(v for it in g["items"] for kk, v in it.items() if kk.startswith("can_") and kk != "can_chase")
    assert all(it["can_chase"] for it in g["items"])       # a crew lead may chase the SWCI lead, nothing else
    # Not the other crew, not the stream, not changing anything.
    assert c.get("/api/v1/crews/progress?crew=%d" % b["id"], headers=CL).status_code == 404
    assert c.get("/api/v1/work/items/%d" % g["items"][0]["id"], headers=CL).status_code == 404
    assert c.patch("/api/v1/crews/%d" % a["id"], json={"name": "Mine now"}, headers=CL).status_code == 403
    assert c.put("/api/v1/crews/%d/swcis" % a["id"], json={"application_ids": [apps["AT-3"]["id"]]}, headers=CL).status_code == 403
    assert [s["swci"] for s in c.get("/api/v1/crews/progress", headers=CO).json()["swcis"]] == ["AT-2"]
    # The stream sees every crew of it, and can narrow to one.
    assert {s["swci"] for s in c.get("/api/v1/crews/progress", headers=MEM).json()["swcis"]} == {"AT-1", "AT-2"}
    assert [s["swci"] for s in c.get("/api/v1/crews/progress?crew=%d" % b["id"], headers=MEM).json()["swcis"]] == ["AT-2"]
    assert c.get("/api/v1/crews/progress", headers=OUT).json()["crews"] == []


def test_the_crew_access_level_is_risk_team_in_its_crews_streams(k):
    c, apps = k["c"], k["apps"]
    a, b = _crew(k, "Core"), _crew(k, "Market Engineering")
    other = _crew(k, "Cash Core", stream="ce")
    c.put("/api/v1/crews/%d/swcis" % a["id"], json={"application_ids": [apps["AT-1"]["id"]]})
    c.put("/api/v1/crews/%d/swcis" % b["id"], json={"application_ids": [apps["AT-2"]["id"]]})
    c.put("/api/v1/crews/%d/swcis" % other["id"], json={"application_ids": [apps["CE-1"]["id"]]})
    assert c.post("/api/v1/admin/users", json={"user_id": "t.crew", "display_name": "T Crew", "role": "crew"}).status_code == 201
    roles = {r["key"]: r for r in c.get("/api/v1/admin/roles").json()["roles"]}
    assert roles["crew"]["label"] == "Crew" and roles["crew"]["users"] == 1 and roles["crew"]["permissions"] == roles["risk_member"]["permissions"]
    c.post("/api/v1/crews/%d/members" % a["id"], json={"user_id": "t.crew", "role": "crew_lead"})
    # Someone new brought in from a crew gets the Crew access level.
    c.post("/api/v1/crews/%d/members" % a["id"], json={"user_id": "n.ew", "display_name": "New One"})
    users = {u["user_id"]: u for u in c.get("/api/v1/admin/users").json()["items"]}
    assert users["n.ew"]["role"] == "crew" and [x["name"] for x in users["t.crew"]["crews"]] == ["Core"]
    T = as_user("t.crew", ["crew"])
    me = c.get("/api/v1/me", headers=T).json()
    assert me["role"] == "crew" and [s["name"] for s in me["streams"]] == ["Agency Trading"] and me["crews"][0]["name"] == "Core" and me["sees_crews"]
    # View as, with this stream chosen, includes the crew's people and every Admin (not only stream members and SWCI leads).
    assert c.post("/api/v1/admin/users", json={"user_id": "a.lone", "display_name": "A Lone", "role": "admin"}).status_code == 201
    as_at = {u["user_id"]: u for u in c.get("/api/v1/me", headers={"X-Stream": str(k["at"]["id"])}).json()["view_as"]}
    assert as_at["t.crew"]["role"] == "crew" and "Agency Trading" in as_at["t.crew"]["streams"]
    assert as_at["a.lone"]["role"] == "admin" and as_at["a.lone"]["streams"] == []
    as_ce = {u["user_id"] for u in c.get("/api/v1/me", headers={"X-Stream": str(k["ce"]["id"])}).json()["view_as"]}
    assert "t.crew" not in as_ce and "a.lone" in as_ce
    # The whole risk-team app, in their crew's stream: not the other stream.
    for path in ("/api/v1/work/overview", "/api/v1/initiatives", "/api/v1/explorer", "/api/v1/inbox"):
        assert c.get(path, headers=T).status_code == 200, path
    assert c.get("/api/v1/teams/%d" % k["ce"]["id"], headers=T).status_code == 404
    g = c.get("/api/v1/crews/progress", headers=T).json()
    # Only the crews they belong to, and only those crews' SWCIs — not the rest of the stream.
    assert {x["name"] for x in g["crews"]} == {"Core"}
    assert [s["swci"] for s in g["swcis"]] == ["AT-1"]
    assert {a["swci"] for a in c.get("/api/v1/applications?page_size=50", headers=T).json()["items"]} == {"AT-1"}
    assert c.get("/api/v1/applications/%d" % apps["AT-2"]["id"], headers=T).status_code == 404
    assert c.get("/api/v1/crews/progress?crew=%d" % other["id"], headers=T).status_code == 404
    assert c.get("/api/v1/crews/progress?crew=%d" % b["id"], headers=T).status_code == 404
    sc = c.get("/api/v1/crews/scores?crew=%d" % a["id"], headers=T).json()
    assert [i["application"]["swci"] for i in sc["items"]] == ["AT-1"] and sc["items"][0]["crew_id"] == a["id"] and "period" in sc
    # Initiatives can be assigned to them, as to risk team; they drive them.
    ini = c.post("/api/v1/initiatives", json={"name": "Patch 2027", "stream_id": k["at"]["id"], "owners": ["t.crew"]})
    assert ini.status_code == 201, ini.text
    assert [x["user_id"] for x in c.get("/api/v1/risk-members?stream_id=%d" % k["at"]["id"]).json()["items"]] == ["n.ew", "t.crew"]
    # Still not a crew manager.
    assert c.patch("/api/v1/crews/%d" % a["id"], json={"name": "X"}, headers=T).status_code == 403
    # A stream may also take them in directly, as a member (like risk team), not as a lead.
    assert c.post("/api/v1/streams/%d/members" % k["ce"]["id"], json={"user_id": "t.crew", "role": "risk_lead"}).status_code == 422
    assert c.post("/api/v1/streams/%d/members" % k["ce"]["id"], json={"user_id": "t.crew", "role": "member"}).status_code == 200
    assert {s["name"] for s in c.get("/api/v1/me", headers=T).json()["streams"]} == {"Agency Trading", "Cash Equities"}
    # Crew has no reports. A stream risk lead and the Risk team can send and schedule.
    assert c.get("/api/v1/reports/templates", headers=T).status_code == 403
    assert c.get("/api/v1/reports/schedules", headers=T).status_code == 403
    assert c.get("/api/v1/me", headers=T).json()["can_report"] is False
    assert c.get("/api/v1/me", headers=RL).json()["can_report"] is True
    assert c.get("/api/v1/reports/schedules", headers=RL).status_code == 200
    assert c.post("/api/v1/admin/users", json={"user_id": "t.risk", "display_name": "T Risk", "role": "risk_member"}).status_code == 201
    RM = as_user("t.risk", ["risk_member"])
    assert c.get("/api/v1/me", headers=RM).json()["can_report"] is True
    assert c.get("/api/v1/reports/schedules", headers=RM).status_code == 200
    assert c.get("/api/v1/admin/email-groups", headers=RM).status_code == 200
    assert c.get("/api/v1/reports/schedules", headers=MEM).status_code == 403


def test_crews_have_a_control_tower_of_their_swcis(k):
    c, apps = k["c"], k["apps"]
    a = _crew(k, "Core")
    c.put("/api/v1/crews/%d/swcis" % a["id"], json={"application_ids": [apps["AT-1"]["id"]]})
    c.post("/api/v1/admin/users", json={"user_id": "t.crew", "display_name": "T Crew", "role": "crew"})
    c.post("/api/v1/crews/%d/members" % a["id"], json={"user_id": "t.crew", "role": "crew_lead"})
    ini = c.post("/api/v1/initiatives", json={"name": "RHEL", "stream_id": k["at"]["id"]}).json()
    I = "/api/v1/initiatives/%d" % ini["id"]
    c.put(I + "/schema", json={"version": 0, "key_column": "Host", "columns": [{"label": "Host", "type": "text"}]})
    for s, h in (("AT-1", "a1"), ("AT-1", "a2"), ("AT-2", "b1")):
        c.post(I + "/items", json={"application_id": apps[s]["id"], "attributes": {"host": h}})
    T = as_user("t.crew", ["crew"])
    t = c.get("/api/v1/crews/tower", headers=T).json()
    assert [s["swci"] for s in t["swcis"]] == ["AT-1"] and [i["name"] for i in t["initiatives"]] == ["RHEL"]
    assert sum(cl.get("total", 0) for s in t["swcis"] for cl in s["cells"].values()) == 2      # AT-2's row isn't theirs
    assert t["initiatives"][0]["total"] == 2 and "health" in t["initiatives"][0]
    tower = c.get("/api/v1/tower", headers=T).json()
    assert [s["swci"] for s in tower["swcis"]] == ["AT-1"]
    assert {r["application"]["swci"] for r in c.get("/api/v1/explorer", headers=T).json()["items"]} == {"AT-1"}
    assert len(c.get("/api/v1/crews/tower", headers=MEM).json()["swcis"]) == 1                    # the stream sees its crews too


def test_every_list_of_swcis_says_which_crew_each_is_in(k):
    """Control Tower, Explorer (plain and packed), the Scorecard and an initiative's rows carry the crew, so each can filter by it."""
    c, apps = k["c"], k["apps"]
    a = _crew(k, "Core")
    c.put("/api/v1/crews/%d/swcis" % a["id"], json={"application_ids": [apps["AT-1"]["id"]]})
    ini = c.post("/api/v1/initiatives", json={"name": "RHEL", "stream_id": k["at"]["id"]}).json()
    I = "/api/v1/initiatives/%d" % ini["id"]
    c.put(I + "/schema", json={"version": 0, "key_column": "Host", "columns": [{"label": "Host", "type": "text"}]})
    for s, h in (("AT-1", "a1"), ("AT-2", "b1")):
        c.post(I + "/items", json={"application_id": apps[s]["id"], "attributes": {"host": h}})
    tower = {s["swci"]: s["crew"] for s in c.get("/api/v1/tower").json()["swcis"]}
    assert tower["AT-1"] == "Core" and tower["AT-2"] is None
    rows = {r["application"]["swci"]: r["application"]["crew"] for r in c.get("/api/v1/explorer").json()["items"]}
    assert rows == {"AT-1": "Core", "AT-2": None}
    packed = c.get("/api/v1/explorer?packed=1").json()["applications"]
    assert {x["swci"]: x["crew"] for x in packed.values()} == {"AT-1": "Core", "AT-2": None}
    score = {x["application"]["swci"]: x["application"]["crew"] for x in c.get("/api/v1/scores").json()["items"]}
    assert score["AT-1"] == "Core" and score["AT-3"] is None
    rows = {r["application"]["swci"]: r["application"]["crew"] for r in c.get(I + "/items").json()["items"]}
    assert rows == {"AT-1": "Core", "AT-2": None}
