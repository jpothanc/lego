"""Team: what a lead sees of their people, and nothing of anybody else's."""
from datetime import timedelta

from sqlalchemy import update

from app.core.context import today
from app.db.tables import work_priority
from tests.conftest import as_user
from tests.test_walls import ADMIN, w, who  # noqa: F401


def _team(w, h, **kw):  # noqa: F811
    r = w["c"].get("/api/v1/team", headers=h, params=kw)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_lead_sees_who_works_on_what(w):  # noqa: F811
    d = _team(w, who("a", "lead"))
    p = {x["user_id"]: x for x in d["people"]}
    assert {u: x["role"] for u, x in p.items()} == {"lead.a": "risk_lead", "team.a": "risk_team", "member.a": "member"}
    t = p["team.a"]
    assert t["initiatives"] == [w["a"]["ini"]] and (t["unprioritised"], t["not_started"], t["gave"]) == (1, 1, 1)
    assert t["activity"]["n"] == 1 and sum(t["activity"]["per_day"]) == 1
    assert [x["action"] for x in w["c"].get("/api/v1/team/people/team.a", headers=who("a", "lead")).json()["recent"]] == ["assigned"]
    assert p["member.a"]["activity"] == {"n": 0, "per_day": [0] * 7, "last": None} and p["lead.a"]["initiatives"] == []
    assert [(i["name"], i["owners"], i["n"]["total"]) for i in d["initiatives"]] == [("ALFA rotation", ["team.a"], 2)]
    s, = d["leads"]
    assert (s["user_id"], s["open"], s["not_started"], [a["swci"] for a in s["lead_of"]]) == ("swci.a", 1, 1, ["ALFA-1"])


def test_the_numbers_follow_the_work(w):  # noqa: F811
    c, pid, sw = w["c"], w["a"]["pid"], who("a", "swci")
    c.post("/api/v1/work/items/%d/ack" % pid, headers=sw, json={"version": 1, "accept": True})
    c.post("/api/v1/work/items/%d/report" % pid, headers=sw, json={"version": 2, "status": "blocked", "comment": "No window"})
    with w["db"].begin() as conn:
        conn.execute(update(work_priority).where(work_priority.c.id == pid).values(due_date=today() - timedelta(days=2)))
    d = _team(w, who("a", "lead"))
    s, = d["leads"]
    assert (s["blocked"], s["overdue"], s["not_started"], s["waiting"], s["activity"]["n"]) == (1, 1, 0, 0, 2)
    assert next(x for x in d["people"] if x["user_id"] == "team.a")["blocked"] == 1
    assert d["feed"][0]["comment"] == "No window" and d["feed"][0]["name"] == "swci a"
    c.post("/api/v1/work/items/%d/report" % pid, headers=sw, json={"version": 3, "status": "completed"})
    d = _team(w, who("a", "lead"))
    assert (d["leads"][0]["waiting"], d["leads"][0]["overdue"], d["to_sign"], d["to_verify"]) == (1, 0, 0, 1)      # straight to Verify


def test_only_for_leads_and_only_their_streams(w):  # noqa: F811
    for kind in ("team", "member", "swci"):
        assert w["c"].get("/api/v1/team", headers=who("a", kind)).status_code == 403
    a, b = _team(w, who("a", "lead")), _team(w, who("b", "lead"))
    assert "BRAVO" not in str(a) and ".b" not in str(a) and "ALFA" not in str(b) and "BRAVO" in str(b)
    both = _team(w, ADMIN)
    assert {"team.a", "team.b"} <= {x["user_id"] for x in both["people"]} and len(both["leads"]) == 2
    one = _team(w, dict(ADMIN, **{"X-Stream": str(w["b"]["stream"])}))
    assert {x["user_id"] for x in one["people"]} == {"lead.b", "team.b", "member.b"}
    for bad in (0, 91, "x"):
        assert w["c"].get("/api/v1/team", headers=ADMIN, params={"days": bad}).status_code == 422


def test_work_in_another_stream_does_not_leak_in(w):  # noqa: F811
    """Somebody in two streams: each lead sees only the part in theirs."""
    c = w["c"]
    assert c.post("/api/v1/streams/%d/members" % w["b"]["stream"], json={"user_id": "team.a", "role": "member"}).status_code == 200
    x = next(x for x in _team(w, who("b", "lead"))["people"] if x["user_id"] == "team.a")
    assert x["initiatives"] == [] and x["activity"]["n"] == 0 and x["activity"]["last"] is None and x["gave"] == 0 and "ALFA" not in str(x)
    assert c.get("/api/v1/team/people/team.a", headers=who("b", "lead")).json() == {"recent": []}
    assert c.get("/api/v1/team/people/team.a", headers=who("a", "team")).status_code == 403


def test_a_lead_in_one_stream_and_member_of_another_sees_the_one(w):  # noqa: F811
    c = w["c"]
    assert c.post("/api/v1/streams/%d/members" % w["b"]["stream"], json={"user_id": "lead.a", "role": "member"}).status_code == 200
    d = _team(w, who("a", "lead"))
    assert "BRAVO" not in str(d) and {x["user_id"] for x in d["people"]} == {"lead.a", "team.a", "member.a"}
    assert w["c"].get("/api/v1/team", headers=dict(who("a", "lead"), **{"X-Stream": str(w["b"]["stream"])})).status_code == 403


def test_initiatives_without_anybody_and_people_who_left(w):  # noqa: F811
    c, h = w["c"], who("a", "lead")
    n = c.post("/api/v1/initiatives", json={"name": "ALFA lonely"}, headers=h).json()
    i = next(x for x in _team(w, h)["initiatives"] if x["id"] == n["id"])
    assert i["owners"] == [] and i["n"]["total"] == 0
    u = next(x for x in c.get("/api/v1/admin/users", headers=ADMIN).json()["items"] if x["user_id"] == "team.a")
    c.patch("/api/v1/admin/users/%d" % u["id"], json={"active": False}, headers=as_user("dev.admin", ["admin"]))
    d = _team(w, h)
    assert "team.a" not in {x["user_id"] for x in d["people"]}
    assert next(x for x in d["initiatives"] if x["id"] == w["a"]["ini"])["owners"] == []      # nobody is on it any more
