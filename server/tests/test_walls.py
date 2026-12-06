"""Streams are walls: nobody sees, or changes, anything of a stream they are not in."""
import re
from datetime import date, timedelta

import pytest

from app.db.tables import initiative, initiative_item, risk, work_priority
from sqlalchemy import select
from tests.conftest import as_user

DUE = (date.today() + timedelta(days=6)).isoformat()
ADMIN = as_user("dev.admin", ["admin"])
ROLES = (("lead", "user"), ("team", "risk_member"), ("member", "user"), ("swci", "swci_lead"))


def who(side, kind):
    return as_user("%s.%s" % (kind, side), [dict(ROLES)[kind]])


@pytest.fixture()
def w(client, db):
    """Two streams with the same set-up; everything of one carries its own word."""
    c, out = client, {"c": client, "db": db}
    for side, word in (("a", "ALFA"), ("b", "BRAVO")):
        for kind, role in ROLES:
            r = c.post("/api/v1/admin/users", json={"user_id": "%s.%s" % (kind, side), "display_name": "%s %s" % (kind, side), "role": role})
            assert r.status_code == 201, r.text
        t = c.post("/api/v1/admin/teams", json={"name": word + " desk"}).json()
        for kind, role in (("lead", "risk_lead"), ("team", "member"), ("member", "member")):
            assert c.post("/api/v1/streams/%d/members" % t["id"], json={"user_id": "%s.%s" % (kind, side), "role": role}).status_code == 200
        a = c.post("/api/v1/work/swcis", json={"swci": word + "-1", "name": word + " service", "lead": "swci." + side, "stream_id": t["id"]}).json()
        ini = c.post("/api/v1/initiatives", json={"name": word + " rotation", "note": word, "owners": ["team." + side]}, headers=who(side, "lead"))
        assert ini.status_code == 201, ini.text
        ini = ini.json()
        assert ini["stream_id"] == t["id"]              # a lead's initiative is their stream's
        I = "/api/v1/initiatives/%d" % ini["id"]
        assert c.put(I + "/schema", json={"version": 0, "columns": [{"label": "Host", "type": "text"}]}, headers=who(side, "lead")).status_code == 200
        rows = [c.post(I + "/items", json={"application_id": a["id"], "attributes": {"host": "%s host %d" % (word, n)}}, headers=who(side, "lead")).json() for n in (1, 2)]
        pid = c.post("/api/v1/work/applications/%d/prioritise" % a["id"], headers=who(side, "team"),
                     json={"due_date": DUE, "note": word, "entries": [{"kind": "item", "ref_id": rows[0]["id"]}]}).json()["ids"][0]
        rk = c.post("/api/v1/risks", json={"title": word + " risk", "category_code": "OPS", "severity_code": "HIGH", "application_ids": [a["id"]]}, headers=ADMIN).json()
        out[side] = {"word": word, "stream": t["id"], "app": a["id"], "ini": ini["id"], "row": rows[0]["id"], "row2": rows[1]["id"], "pid": pid, "risk": rk["id"],
                     "key": rk["risk_key"]}
    return out


def _routes(c):
    for path, ops in c.get("/openapi.json").json()["paths"].items():
        if path == "/api/v1/events":         # a stream that never ends; it carries only the caller's own notices (test_live.py)
            continue
        for m in ops:
            yield m, path


def _fill(path, s):
    ids = {"iid": s["ini"], "app_id": s["app"], "tid": s["stream"], "pid": s["pid"], "item_id": s["row"], "risk_id": s["risk"], "risk_key": s["key"]}
    return re.sub(r"{(\w+)}", lambda m: str(ids.get(m.group(1), 1)), path)


def test_nothing_of_another_stream_can_be_read(w):
    c, a, b, seen = w["c"], w["a"], w["b"], 0
    for kind, _ in ROLES:
        h = who("b", kind)
        for m, path in _routes(c):
            if m != "get" or not path.startswith("/api/v1/") or path == "/api/v1/schema-templates":
                continue
            for s in (a, b):
                r = c.get(_fill(path, s), headers=h)
                # The testing-only list of people to view as names every stream; it is there with dev sign-in only.
                text = str({k: v for k, v in r.json().items() if k != "view_as"}) if path == "/api/v1/me" else r.text
                assert "ALFA" not in text, (kind, path, text[:300])
                seen += "BRAVO" in r.text
    assert seen > 25        # and they do see their own


def test_the_other_way_round_and_the_lists_are_not_simply_empty(w):
    c = w["c"]
    for kind in ("lead", "team", "member"):
        for side, other in (("a", "b"), ("b", "a")):
            h = who(side, kind)
            for path in ("/explorer", "/tower", "/initiatives", "/initiatives/board", "/work/overview", "/work/items", "/work/contacts", "/applications", "/meta", "/teams"):
                t = c.get("/api/v1" + path, headers=h).text
                assert w[side]["word"] in t and w[other]["word"] not in t, (kind, side, path)


def _state(w):
    with w["db"].read() as conn:
        return [conn.execute(select(t).order_by(t.c.id)).all() for t in (initiative, initiative_item, work_priority, risk)]


def test_nothing_of_another_stream_can_be_changed(w):
    c, a = w["c"], w["a"]
    before = _state(w)
    bodies = ({}, {"version": 1, "status": "done", "name": "x", "note": "x", "reason": "x", "ids": [a["row"]], "delete": True, "scope": "all", "count": 2,
                   "confirm": "ALFA rotation", "due_date": DUE, "entries": [{"kind": "item", "ref_id": a["row2"]}], "accept": True, "external_status": "closed",
                   "comment": "x", "columns": [{"label": "X", "type": "text"}], "user_id": "lead.b", "text": "x", "application_id": a["app"], "attributes": {"host": "x"}})
    n = 0
    for kind, _ in ROLES:
        for m, path in _routes(c):
            if m == "get" or not re.search(r"{(iid|app_id|pid|item_id|risk_id|tid)}", path) or "schema-templates" in path or "transitions" in path:
                continue
            for body in bodies:
                r = c.request(m, _fill(path, a), json=body, headers=who("b", kind))
                assert r.status_code in (403, 404, 422), (kind, m, path, r.status_code, r.text[:200])
                assert "ALFA" not in r.text, (kind, m, path)
                n += 1
    assert n > 300 and _state(w) == before


def test_ids_in_a_body_do_not_get_round_the_wall(w):
    c, a, b = w["c"], w["a"], w["b"]
    before = _state(w)
    for kind in ("lead", "team"):
        h = who("b", kind)
        for m, u, body in (
                ("post", "/work/applications/%d/prioritise" % b["app"], {"due_date": DUE, "entries": [{"kind": "item", "ref_id": a["row2"]}]}),
                ("post", "/work/alert", {"application_ids": [a["app"]]}),
                ("put", "/work/contacts", {"application_ids": [a["app"]], "leads": ["swci.b"]}),
                ("post", "/initiatives/%d/items" % b["ini"], {"application_id": a["app"], "attributes": {"host": "x"}}),
                ("patch", "/initiatives/%d/items/%d" % (b["ini"], b["row"]), {"version": 1, "application_id": a["app"]}),
                ("patch", "/initiatives/%d/items/%d" % (b["ini"], a["row"]), {"version": 1, "status": "done"}),
                ("post", "/initiatives/%d/items/bulk" % b["ini"], {"ids": [a["row"]], "delete": True}),
                ("put", "/initiatives/order", {"ids": [b["ini"], a["ini"]]}),
                ("post", "/initiatives", {"name": "Mine", "stream_id": a["stream"]}),
                ("post", "/initiatives", {"name": "Mine", "owners": ["team.a"]}),
                ("patch", "/initiatives/%d" % b["ini"], {"version": 1, "stream_id": a["stream"]}),
                ("post", "/schema-templates", {"name": "T", "from_initiative": a["ini"]}),
                ("post", "/initiatives/email/draft?id=%d" % a["ini"], {"name": "x", "owners": []})):
            r = getattr(c, m)("/api/v1" + u, json=body, headers=h)
            assert r.status_code in (403, 404, 409, 422), (kind, u, r.status_code, r.text[:200])
            assert "ALFA" not in r.text, (kind, u, r.text[:200])
    c.patch("/api/v1/initiatives/%d" % b["ini"], json={"version": 1, "stream_id": None}, headers=who("b", "lead"))     # only admins share
    assert _state(w) == before
    assert c.get("/api/v1/risk-members?stream_id=%d" % a["stream"], headers=who("b", "lead")).json()["items"] == []


def test_admin_sees_everything_or_one_stream(w):
    c, a, b = w["c"], w["a"], w["b"]
    every = ("/explorer", "/tower", "/initiatives", "/initiatives/board", "/work/overview", "/work/items", "/work/contacts", "/applications", "/teams", "/risks", "/scores")
    me = c.get("/api/v1/me", headers=ADMIN).json()
    assert {x["id"] for x in me["streams"]} == {a["stream"], b["stream"]} and me["stream"] is None and me["sees_all_streams"]
    for path in every:
        t = c.get("/api/v1" + path, headers=ADMIN).text
        assert "ALFA" in t and "BRAVO" in t, path
    for s, other in ((a, b), (b, a)):
        h = {**ADMIN, "X-Stream": str(s["stream"])}
        assert c.get("/api/v1/me", headers=h).json()["stream"] == s["stream"]
        for path in every:
            t = c.get("/api/v1" + path, headers=h).text
            assert s["word"] in t and other["word"] not in t, path
        for m, path in _routes(c):      # what is open as a record too; administration stays whole
            if m == "get" and "{" in path and "/admin/" not in path:
                assert other["word"] not in c.get(_fill(path, other), headers=h).text, path
        # What an admin creates while looking at one stream belongs to it.
        made = c.post("/api/v1/initiatives", json={"name": "From header " + s["word"]}, headers=h).json()
        assert made["stream_id"] == s["stream"]
        assert c.post("/api/v1/initiatives/%d/items" % other["ini"], json={"application_id": other["app"], "attributes": {}}, headers=h).status_code == 404


def test_the_header_never_widens(w):
    c, a = w["c"], w["a"]
    for kind, _ in ROLES:
        h = {**who("b", kind), "X-Stream": str(a["stream"])}
        me = c.get("/api/v1/me", headers=h).json()
        assert me["stream"] is None and not me["sees_all_streams"]
        for path in ("/explorer", "/tower", "/initiatives", "/work/items", "/work/contacts", "/initiatives/%d" % a["ini"], "/work/applications/%d" % a["app"]):
            assert "ALFA" not in c.get("/api/v1" + path, headers=h).text, (kind, path)
    for bad in ("abc", "-1", "99999999999999999999", "1 OR 1=1", "0"):
        assert c.get("/api/v1/me", headers={**ADMIN, "X-Stream": bad}).status_code == 200


def test_somebody_in_two_streams_can_switch(w):
    c, a, b = w["c"], w["a"], w["b"]
    assert c.post("/api/v1/streams/%d/members" % a["stream"], json={"user_id": "lead.b", "role": "risk_lead"}).status_code == 200
    h = who("b", "lead")
    t = c.get("/api/v1/explorer", headers=h).text
    assert "ALFA" in t and "BRAVO" in t
    t = c.get("/api/v1/explorer", headers={**h, "X-Stream": str(a["stream"])}).text
    assert "ALFA" in t and "BRAVO" not in t
    assert c.post("/api/v1/initiatives", json={"name": "Which"}, headers=h).status_code == 422       # two to choose from
    assert c.post("/api/v1/initiatives", json={"name": "Which", "stream_id": a["stream"]}, headers=h).json()["stream_id"] == a["stream"]
    assert c.post("/api/v1/initiatives", json={"name": "There"}, headers={**h, "X-Stream": str(b["stream"])}).json()["stream_id"] == b["stream"]


def test_a_shared_initiative_shows_each_stream_its_own_rows(w):
    c, a, b = w["c"], w["a"], w["b"]
    ini = c.post("/api/v1/initiatives", json={"name": "Common", "owners": ["team.a", "team.b"]}, headers=ADMIN).json()
    assert ini["stream_id"] is None
    I = "/api/v1/initiatives/%d" % ini["id"]
    assert c.put(I + "/schema", json={"version": 0, "columns": [{"label": "Host", "type": "text"}]}, headers=ADMIN).status_code == 200
    for side in ("a", "b"):
        assert c.post(I + "/items", json={"application_id": w[side]["app"], "attributes": {"host": w[side]["word"]}}, headers=who(side, "lead")).status_code == 201
    for side, other in (("a", "b"), ("b", "a")):
        for kind in ("lead", "team", "member"):
            got = c.get(I + "/items", headers=who(side, kind)).json()
            assert [x["attributes"]["host"] for x in got["items"]] == [w[side]["word"]] and got["total"] == 1
        # Nobody can redefine, clear or remove what also holds another stream's rows.
        h = who(side, "lead")
        assert c.get(I, headers=h).json()["can_manage"] is False
        assert c.delete(I, headers=h).status_code == 403
        assert c.put(I + "/schema", json={"version": 1, "columns": [{"label": "X", "type": "text"}]}, headers=h).status_code == 403
        assert c.post(I + "/clear", json={"scope": "all", "count": 2, "confirm": "Common"}, headers=h).status_code == 403
        # Cloning it into your own stream takes only your rows along.
        n = c.post(I + "/clone", json={"with_data": True, "name": "Copy " + side}, headers=h).json()
        assert n["stream_id"] == w[side]["stream"] and [o["user_id"] for o in n["owners"]] == ["team." + side]
        assert [x["attributes"]["host"] for x in c.get("/api/v1/initiatives/%d/items" % n["id"], headers=ADMIN).json()["items"]] == [w[side]["word"]]
        assert c.get("/api/v1/initiatives/%d" % n["id"], headers=who(other, "lead")).status_code == 404
    # It can't become one stream's while the other has rows in it.
    v = c.get(I, headers=ADMIN).json()["version"]
    assert c.patch(I, json={"version": v, "stream_id": a["stream"], "owners": []}, headers=ADMIN).status_code == 409


def test_moving_an_initiative_to_another_stream(w):
    c, b = w["c"], w["b"]
    ini = c.post("/api/v1/initiatives", json={"name": "Wanderer", "stream_id": w["a"]["stream"], "owners": ["team.a"]}, headers=ADMIN).json()
    I = "/api/v1/initiatives/%d" % ini["id"]
    r = c.patch(I, json={"version": 1, "stream_id": b["stream"]}, headers=ADMIN)
    assert r.status_code == 422 and "team.a" in r.text                       # still given to somebody who would not see it
    assert c.patch(I, json={"version": 1, "stream_id": b["stream"], "owners": ["team.b"]}, headers=ADMIN).json()["stream_id"] == b["stream"]
    assert c.get(I, headers=who("a", "lead")).status_code == 404 and c.get(I, headers=who("b", "lead")).status_code == 200
    r = c.post(I + "/items", json={"application_id": w["a"]["app"], "attributes": {}}, headers=ADMIN)
    assert r.status_code in (409, 422)


def test_leads_arrange_only_their_own_board(w):
    c = w["c"]
    for side in ("a", "b"):
        for n in ("one", "two"):
            assert c.post("/api/v1/initiatives", json={"name": "%s %s" % (w[side]["word"], n)}, headers=who(side, "lead")).status_code == 201

    def ids(side):
        return [i["id"] for i in c.get("/api/v1/initiatives/board", headers=who(side, "lead")).json()["items"]]
    was, rev = ids("a"), ids("b")[::-1]
    assert c.put("/api/v1/initiatives/order", json={"ids": rev}, headers=who("b", "lead")).status_code == 200
    assert ids("b") == rev and ids("a") == was


def test_a_risk_team_person_sees_only_where_they_sit(w):
    c, a, b = w["c"], w["a"], w["b"]
    h = who("b", "team")
    assert "ALFA" not in c.get("/api/v1/explorer", headers=h).text
    assert c.post("/api/v1/streams/%d/members" % a["stream"], json={"user_id": "team.b"}).status_code == 200
    assert "ALFA" in c.get("/api/v1/explorer", headers=h).text
    for s in (a, b):
        assert c.delete("/api/v1/streams/%d/members/team.b" % s["stream"]).status_code in (200, 204)
    for path in ("/explorer", "/tower", "/work/items", "/work/contacts", "/initiatives/board"):
        t = c.get("/api/v1" + path, headers=h).text
        assert "ALFA" not in t and "BRAVO" not in t, path
    assert c.post("/api/v1/streams/%d/members" % a["stream"], json={"user_id": "team.b", "role": "risk_lead"}).status_code == 422


def test_a_stream_with_initiatives_cannot_be_deleted(w):
    c = w["c"]
    t = c.post("/api/v1/admin/teams", json={"name": "Third"}).json()
    i = c.post("/api/v1/initiatives", json={"name": "Only", "stream_id": t["id"]}, headers=ADMIN).json()
    assert c.delete("/api/v1/admin/teams/%d" % t["id"]).status_code == 409
    v = c.patch("/api/v1/initiatives/%d" % i["id"], json={"version": 1, "stream_id": None}, headers=ADMIN)
    assert v.status_code == 200 and v.json()["stream_id"] is None
    assert c.delete("/api/v1/admin/teams/%d" % t["id"]).status_code == 204


def test_view_as_says_which_stream(w):
    v = {x["user_id"]: x["streams"] for x in w["c"].get("/api/v1/me").json()["view_as"]}
    assert v["lead.a"] == v["team.a"] == v["swci.a"] == ["ALFA desk"] and v["lead.b"] == ["BRAVO desk"]
