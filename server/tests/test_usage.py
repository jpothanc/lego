"""Administration > Usage: what the browser records, and what admins see."""
from tests.conftest import as_user

MEM = as_user("m.ember", ["user"])


def _post(c, events, headers=None, visit="tab-1"):
    r = c.post("/api/v1/usage", json={"visit": visit, "events": events}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["saved"]


def test_usage_is_recorded_and_admins_see_it(client):
    c = client
    assert c.post("/api/v1/admin/users", json={"user_id": "m.ember", "display_name": "Mia Ember"}).status_code == 201
    assert c.post("/api/v1/admin/users", json={"user_id": "n.ever", "display_name": "Ned Never"}).status_code == 201
    saved = _post(c, [{"kind": "view", "screen": "/initiatives", "ago_ms": 120000},
                      {"kind": "beat", "screen": "/initiatives", "ago_ms": 60000}, {"kind": "beat", "screen": "/initiatives"},
                      {"kind": "feature", "screen": "/initiatives", "name": "Dialog · Initiative card"},
                      {"kind": "nonsense"}], headers=MEM)
    assert saved == 4                                                     # the unknown kind is dropped
    _post(c, [{"kind": "view", "screen": "/work?tab=progress"}, {"kind": "beat", "screen": "/work?tab=progress"}])
    # Too many beats for one batch: capped (a tab can't be active for more minutes than it waited).
    assert _post(c, [{"kind": "beat", "screen": "/work"}] * 30, headers=MEM, visit="tab-2") == 10
    assert c.post("/api/v1/usage", json={"events": [{"kind": "view"}] * 201}).status_code == 422

    assert c.get("/api/v1/admin/usage", headers=MEM).status_code == 403   # admins only
    d = c.get("/api/v1/admin/usage?days=7&tz=-60").json()
    mia = next(u for u in d["users"] if u["user_id"] == "m.ember")
    assert (mia["minutes"], mia["views"], mia["features"], mia["online"]) == (12, 1, 1, True)
    assert mia["daily"][-1] == 12 and len(mia["daily"]) == 7 and mia["days_active"] == 1
    ned = next(u for u in d["users"] if u["user_id"] == "n.ever")
    assert ned["minutes"] == 0 and ned["last_seen"] is None and not ned["online"]
    assert d["summary"]["online"] == 2 and d["summary"]["today"] == 2 and d["summary"]["minutes"] == 13
    assert {o["user_id"] for o in d["online"]} >= {"m.ember"}
    scr = {s["screen"]: s for s in d["screens"]}
    assert scr["/initiatives"]["views"] == 1 and scr["/initiatives"]["minutes"] == 2 and scr["/work?tab=progress"]["people"] == 1
    f = next(x for x in d["features"] if x["name"] == "Dialog · Initiative card")
    assert f["uses"] == 1 and f["people"] == 1 and f["kind"] == "Dialog"
    assert any(x["kind"] == "Change" and x["name"].startswith("User") for x in d["features"])     # changes come from the audit log
    assert sum(sum(r) for r in d["heat"]) == 13 and d["by_day"][-1]["people"] == 2

    one = c.get("/api/v1/admin/usage/people/m.ember?days=7").json()
    assert one["minutes"] == 12 and len(one["visits"]) == 2 and sum(map(sum, one["heat"])) == 12
    tab1 = next(v for v in one["visits"] if v["features"])
    assert tab1["screens"] == ["/initiatives"] and tab1["minutes"] == 2
    assert one["features"] == [{"name": "Dialog · Initiative card", "uses": 1}]
    assert c.get("/api/v1/admin/usage/people/m.ember", headers=MEM).status_code == 403
    assert c.get("/api/v1/admin/usage/people/no.body").status_code == 404
