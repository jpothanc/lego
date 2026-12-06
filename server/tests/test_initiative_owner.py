"""Risk team assignees: assign, prioritise, complete gate; same view as risk lead."""
from datetime import date, timedelta

import pytest

from tests.conftest import as_user

RL = as_user("r.lead", ["user"])
RM = as_user("m.ember", ["risk_member"])
RM2 = as_user("m.other", ["risk_member"])
DUE = (date.today() + timedelta(days=5)).isoformat()


@pytest.fixture()
def fx(client, db):
    c = client
    for u, role in (("r.lead", "user"), ("m.ember", "risk_member"), ("m.other", "risk_member"), ("sw.lead", "swci_lead")):
        assert c.post("/api/v1/admin/users", json={
            "user_id": u, "display_name": u.upper(), "email": u + "@x.test", "role": role,
        }).status_code == 201
    at = c.post("/api/v1/admin/teams", json={"name": "Agency Trading"}).json()
    assert c.post("/api/v1/streams/%d/members" % at["id"], json={"user_id": "r.lead", "role": "risk_lead"}).status_code == 200
    for u in ("m.ember", "m.other"):        # risk team: the streams they are members of
        assert c.post("/api/v1/streams/%d/members" % at["id"], json={"user_id": u}).status_code == 200
    a = c.post("/api/v1/applications", json={"swci": "AT-1", "name": "Order Router", "stream_id": at["id"]}).json()
    assert c.put("/api/v1/work/contacts", json={"application_ids": [a["id"]], "leads": ["sw.lead"]}, headers=RL).status_code == 200
    ini = c.post("/api/v1/initiatives", json={"name": "RHEL", "owner": "m.ember"}).json()
    I = "/api/v1/initiatives/%d" % ini["id"]
    c.put(I + "/schema", json={"version": 0, "key_column": "Host",
                                "columns": [{"label": "OS", "type": "text"}, {"label": "Host", "type": "text"}]})
    row = c.post(I + "/items", json={"application_id": a["id"], "attributes": {"host": "srv1", "os": "RHEL7"}}).json()
    return {"c": c, "db": db, "a": a, "ini": ini, "I": I, "row": row,
            "A": "/api/v1/work/applications/%d" % a["id"]}


def test_owner_must_be_risk_member(fx):
    c = fx["c"]
    assert c.post("/api/v1/initiatives", json={"name": "Bad", "owner": "r.lead"}).status_code == 422
    assert c.post("/api/v1/initiatives", json={"name": "Ghost", "owner": "no.one"}).status_code == 422
    members = {m["user_id"] for m in c.get("/api/v1/risk-members").json()["items"]}
    assert members == {"m.ember", "m.other"}


def test_risk_member_sees_team_board_and_mine_flag(fx):
    c = fx["c"]
    other = c.post("/api/v1/initiatives", json={"name": "Other", "owner": "m.other"}).json()
    board = c.get("/api/v1/initiatives", headers=RM).json()["items"]
    by_id = {i["id"]: i for i in board}
    assert fx["ini"]["id"] in by_id and other["id"] in by_id
    assert by_id[fx["ini"]["id"]]["mine"] is True
    assert by_id[other["id"]]["mine"] is False
    assert board[0]["id"] == fx["ini"]["id"] and board[0]["mine"] is True
    assert c.get("/api/v1/initiatives/%d" % other["id"], headers=RM).status_code == 200
    assert c.get(fx["I"], headers=RM).json()["mine"] is True


def test_assign_multiple_risk_members(fx):
    c = fx["c"]
    r = c.patch(fx["I"], json={"version": fx["ini"]["version"], "owners": ["m.ember", "m.other"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert {o["user_id"] for o in body["owners"]} == {"m.ember", "m.other"}
    assert body["owner"] in {"m.ember", "m.other"}
    assert body["mine"] is False
    assert c.get(fx["I"], headers=RM).json()["mine"] is True
    assert c.get(fx["I"], headers=RM2).json()["mine"] is True
    assert c.post("/api/v1/initiatives", json={"name": "Solo", "owners": ["m.ember", "r.lead"]}).status_code == 422


def test_risk_team_and_risk_lead_can_prioritise(fx):
    c = fx["c"]
    body = {"entries": [{"kind": "item", "ref_id": fx["row"]["id"]}], "due_date": DUE}
    # Risk team and the stream risk lead may prioritise and assign a SWCI lead + date.
    assert c.post(fx["A"] + "/prioritise", headers=RM2, json=body).status_code == 201
    # Already open — second prioritise of the same row is refused.
    assert c.post(fx["A"] + "/prioritise", headers=RM, json=body).status_code == 409
    # Withdraw then re-prioritise (re-date / re-assign).
    items = c.get(fx["A"], headers=RM).json()["items"]
    open_id = next(i["id"] for i in items if i["state"] == "open" and i["ref_id"] == fx["row"]["id"])
    v = c.get("/api/v1/work/items/%d" % open_id, headers=RM).json()["version"]
    assert c.post("/api/v1/work/items/%d/withdraw" % open_id, headers=RM, json={"version": v}).status_code == 204
    r = c.post(fx["A"] + "/prioritise", headers=RL, json={**body, "assignee": "sw.lead", "note": "This week"})
    assert r.status_code == 201, r.text
    assert r.json()["notified"] == ["sw.lead"]
    got = c.get("/api/v1/work/items/%d" % r.json()["ids"][0], headers=RL).json()
    assert got["assignee"] == "sw.lead" and got["due_date"] == DUE and got["note"] == "This week"


def test_complete_blocked_until_rows_and_work_done(fx):
    c = fx["c"]
    ini = c.get(fx["I"], headers=RM).json()
    assert ini["can_complete"] is False and "row" in (ini["complete_blocked_reason"] or "").lower()
    assert c.post(fx["I"] + "/complete", headers=RM, json={"version": ini["version"]}).status_code == 409

    item = c.get(fx["I"] + "/items", headers=RM).json()["items"][0]
    assert c.patch(fx["I"] + "/items/%d" % item["id"], headers=RM,
                   json={"status": "done", "version": item["version"]}).status_code == 200
    ini = c.get(fx["I"], headers=RM).json()
    assert ini["can_complete"] is True
    r = c.post(fx["I"] + "/complete", headers=RM, json={"version": ini["version"]})
    assert r.status_code == 200 and r.json()["status"] == "complete"

    r = c.post(fx["I"] + "/reopen", headers=RM, json={"version": r.json()["version"]})
    assert r.status_code == 200 and r.json()["status"] == "active"


def test_complete_blocked_by_open_work(fx):
    c = fx["c"]
    body = {"entries": [{"kind": "item", "ref_id": fx["row"]["id"]}], "due_date": DUE}
    assert c.post(fx["A"] + "/prioritise", headers=RM, json=body).status_code == 201
    ini = c.get(fx["I"], headers=RM).json()
    assert ini["can_complete"] is False
    assert "SWCI" in (ini["complete_blocked_reason"] or "") or "row" in (ini["complete_blocked_reason"] or "").lower()


def test_risk_team_same_view_as_risk_lead(fx):
    """Risk team shares risk-lead screens; setting up initiatives stays with leads."""
    c = fx["c"]
    for path in ("/api/v1/tower", "/api/v1/explorer", "/api/v1/initiatives/board",
                 "/api/v1/work/overview", "/api/v1/inbox", "/api/v1/meta", fx["A"]):
        r = c.get(path, headers=RM)
        assert r.status_code < 500 and (r.status_code != 403 or "access level" not in r.text), (
            path, r.status_code, r.text[:200])
    # Control Tower must list SWCIs for Risk team (not WHERE NULL / empty board).
    tower_rm = c.get("/api/v1/tower", headers=RM).json()
    tower_rl = c.get("/api/v1/tower", headers=RL).json()
    assert {a["swci"] for a in tower_rm["swcis"]} == {a["swci"] for a in tower_rl["swcis"]} == {"AT-1"}
    assert sum(cell["total"] for a in tower_rm["swcis"] for cell in a["cells"].values()) >= 1
    # SWCI page from Control Tower: Risk team can prioritise like a risk lead.
    app = c.get(fx["A"], headers=RM).json()
    assert app["application"]["swci"] == "AT-1" and app["can_manage"]
    assert any(x["ref_id"] == fx["row"]["id"] for x in app["candidates"])
    assert c.get(fx["A"], headers=RM2).json()["can_manage"] is True
    assert c.get("/api/v1/work/overview", headers=RM).json()["can_manage_any"] is True
    assert c.post("/api/v1/initiatives", headers=RM, json={"name": "Nope"}).status_code == 403


def test_risk_team_of_the_stream_edits_initiatives(fx):
    """The stream's risk team changes an initiative's details and assignees; creating, cloning and archiving stay with leads,
    and the risk team of another stream can't touch it."""
    c = fx["c"]
    ini = c.get(fx["I"], headers=RM2).json()
    assert ini["can_edit"] is True and ini["can_manage"] is False
    r = c.patch(fx["I"], headers=RM2, json={"version": ini["version"], "name": "RHEL 9", "note": "Q1", "owners": ["m.ember", "m.other"]})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "RHEL 9" and {o["user_id"] for o in r.json()["owners"]} == {"m.ember", "m.other"}
    assert c.delete(fx["I"], headers=RM2).status_code == 403
    assert c.post(fx["I"] + "/clone", headers=RM2, json={"name": "Copy"}).status_code == 403

    assert c.post("/api/v1/admin/users", json={"user_id": "m.far", "display_name": "FAR", "email": "far@x.test", "role": "risk_member"}).status_code == 201
    far_team = c.post("/api/v1/admin/teams", json={"name": "Payments"}).json()
    assert c.post("/api/v1/streams/%d/members" % far_team["id"], json={"user_id": "m.far"}).status_code == 200
    far = as_user("m.far", ["risk_member"])
    v = c.get(fx["I"]).json()["version"]
    assert c.patch(fx["I"], headers=far, json={"version": v, "name": "Not mine"}).status_code in (403, 404)


def test_risk_lead_reorders_board(fx):
    c = fx["c"]
    a = c.post("/api/v1/initiatives", json={"name": "Alpha", "owner": "m.ember"}).json()
    b = c.post("/api/v1/initiatives", json={"name": "Beta", "owner": "m.other"}).json()
    board = c.get("/api/v1/initiatives/board", headers=RL).json()["items"]
    ids = [i["id"] for i in board]
    assert a["id"] in ids and b["id"] in ids and fx["ini"]["id"] in ids
    # Risk team cannot arrange the board; SWCI lead neither.
    assert c.put("/api/v1/initiatives/order", json={"ids": ids[::-1]}, headers=RM).status_code == 403
    assert c.put("/api/v1/initiatives/order", json={"ids": ids}, headers=as_user("sw.lead", ["user"])).status_code == 403
    # Incomplete / stale id list is refused.
    assert c.put("/api/v1/initiatives/order", json={"ids": ids[:1]}, headers=RL).status_code == 409
    assert c.put("/api/v1/initiatives/order", json={"ids": []}, headers=RL).status_code == 422
    # Reverse the board; order sticks for everyone.
    rev = ids[::-1]
    r = c.put("/api/v1/initiatives/order", json={"ids": rev}, headers=RL)
    assert r.status_code == 200 and r.json()["ids"] == rev
    for headers in (RL, RM):
        got = [i["id"] for i in c.get("/api/v1/initiatives/board", headers=headers).json()["items"]]
        assert got == rev


def test_priorities_show_each_risk_member_their_own_initiatives(fx):
    """Priorities knows whose each initiative is and where its work stands, so the risk team can start from their own."""
    c = fx["c"]
    other = c.post("/api/v1/initiatives", json={"name": "Other", "owner": "m.other"}).json()
    c.put("/api/v1/initiatives/%d/schema" % other["id"], json={"version": 0, "key_column": "Host", "columns": [{"label": "Host", "type": "text"}]})
    c.post("/api/v1/initiatives/%d/items" % other["id"], json={"application_id": fx["a"]["id"], "attributes": {"host": "srv9"}})
    inis = {i["name"]: i for i in c.get("/api/v1/work/overview", headers=RM).json()["initiatives"]}
    assert inis["RHEL"]["mine"] is True and inis["RHEL"]["owners"] == ["m.ember"] and inis["Other"]["mine"] is False
    assert inis["RHEL"]["todo"] == 1 and inis["RHEL"]["swcis"] == 1 and inis["RHEL"]["to_accept"] == 0
    # Given to the SWCI lead: no longer to prioritise, now waiting for them to start.
    assert c.post(fx["A"] + "/prioritise", headers=RM, json={"entries": [{"kind": "item", "ref_id": fx["row"]["id"]}], "due_date": DUE}).status_code == 201
    inis = {i["name"]: i for i in c.get("/api/v1/work/overview", headers=RM).json()["initiatives"]}
    assert (inis["RHEL"]["todo"], inis["RHEL"]["to_accept"], inis["RHEL"]["next_due"]) == (0, 1, DUE)
    assert inis["Other"]["todo"] == 1
    # Each prioritised item says whether it is the caller's.
    item = next(w for w in c.get("/api/v1/work/items", headers=RM).json()["items"] if w["ref_id"] == fx["row"]["id"])
    assert item["mine"] is True and item["initiative_id"] == fx["ini"]["id"]
    assert next(w for w in c.get("/api/v1/work/items", headers=RM2).json()["items"] if w["ref_id"] == fx["row"]["id"])["mine"] is False
