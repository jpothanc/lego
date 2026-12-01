"""Give access: one step, also for people who are new to Lego."""
from app.db.tables import app_user
from sqlalchemy import select
from tests.test_walls import ADMIN, w, who  # noqa: F401


def _level(w, u):  # noqa: F811
    with w["db"].read() as conn:
        return conn.execute(select(app_user.c.role).where(app_user.c.user_id == u)).scalar()


def _s(w, side="a"):  # noqa: F811
    return "/api/v1/streams/%d/access" % w[side]["stream"]


def _a(w, side="a"):  # noqa: F811
    return "/api/v1/work/swcis/%d/access" % w[side]["app"]


def test_a_new_person_gets_a_stream_in_one_step(w):  # noqa: F811
    c = w["c"]
    for u, role, level in (("n.team", "risk_team", "risk_member"), ("n.lead", "risk_lead", "user"), ("n.boss", "stream_lead", "user"), ("n.mem", "member", "user")):
        r = c.post(_s(w), json={"user_id": u.upper(), "role": role, "display_name": "New " + u, "email": u + "@x.test"}, headers=ADMIN)
        assert r.status_code == 200 and r.json()["created"] and _level(w, u) == level, r.text
        h = {"X-User": u}
        assert "ALFA" in c.get("/api/v1/explorer", headers=h).text and "BRAVO" not in c.get("/api/v1/explorer", headers=h).text
    assert c.post(_s(w), json={"user_id": "n.mem", "role": "risk_lead"}, headers=ADMIN).json()["created"] is False       # changes the role


def test_a_new_person_gets_a_swci_in_one_step(w):  # noqa: F811
    c = w["c"]
    r = c.post(_a(w), json={"user_id": "s.new", "role": "delegate", "display_name": "Sam New"}, headers=who("a", "lead"))
    assert r.json() == {"user_id": "s.new", "created": True, "level": "swci_lead", "level_label": "SWCI lead", "role": "delegate", "already": False}
    assert "ALFA" in c.get("/api/v1/work/mine", headers={"X-User": "s.new"}).text and c.get("/api/v1/explorer", headers={"X-User": "s.new"}).status_code == 403
    r = c.post(_a(w), json={"user_id": "s.boss", "role": "lead", "display_name": "Sue Boss"}, headers=who("a", "lead"))
    assert r.json()["role"] == "lead"
    leads = next(x for x in c.get("/api/v1/work/contacts", headers=ADMIN).json()["items"] if x["id"] == w["a"]["app"])["leads"]
    assert {(x["user_id"], x["is_default"]) for x in leads} == {("s.boss", True), ("swci.a", False), ("s.new", False)}   # the old lead stays as delegate
    assert c.post(_a(w), json={"user_id": "s.boss", "role": "delegate"}, headers=ADMIN).status_code == 422
    assert c.post(_a(w), json={"user_id": "swci.a", "role": "lead"}, headers=ADMIN).json()["created"] is False


def test_who_may_give_access_and_nobody_is_added_otherwise(w):  # noqa: F811
    c, b = w["c"], {"user_id": "x.new", "display_name": "X", "role": "member"}
    assert c.post(_s(w), json=dict(b, role="risk_team"), headers=who("a", "lead")).status_code == 200      # risk lead: members
    for role in ("risk_lead", "stream_lead"):
        assert c.post(_s(w), json=dict(b, user_id="y.new", role=role), headers=who("a", "lead")).status_code == 403
    for side, kind in (("a", "team"), ("a", "member"), ("a", "swci"), ("b", "lead"), ("b", "team")):
        assert c.post(_s(w), json=dict(b, user_id="y.new"), headers=who(side, kind)).status_code in (403, 404), (side, kind)
        for role in ("lead", "delegate"):
            assert c.post(_a(w), json=dict(b, user_id="y.new", role=role), headers=who(side, kind)).status_code in (403, 404), (side, kind)
    assert _level(w, "y.new") is None


def test_mistakes_are_explained_and_change_nothing(w):  # noqa: F811
    c = w["c"]

    def err(url, **kw):
        r = c.post(url, json=kw, headers=ADMIN)
        assert r.status_code == 422, r.text
        return r.text
    assert "name" in err(_s(w), user_id="z.new", role="member") and "email" in err(_s(w), user_id="z.new", role="member", display_name="Z", email="nope")
    err(_s(w), user_id="z.new", role="admin", display_name="Z")
    err(_s(w), user_id="", role="member")
    err(_a(w), user_id="z.new", role="member", display_name="Z")
    assert "access level is User" in err(_s(w), user_id="member.b", role="risk_team")
    assert "SWCI lead" in err(_s(w), user_id="swci.b", role="member")
    assert "risk team" in err(_s(w), user_id="team.b", role="risk_lead")
    assert _level(w, "z.new") is None and _level(w, "member.b") == "user"
    pk = next(u["id"] for u in c.get("/api/v1/admin/users", headers=ADMIN).json()["items"] if u["user_id"] == "member.b")
    c.patch("/api/v1/admin/users/%d" % pk, json={"active": False}, headers=ADMIN)
    assert "Deactivated" in err(_s(w), user_id="member.b", role="member")
    c.patch("/api/v1/admin/teams/%d" % w["b"]["stream"], json={"active": False}, headers=ADMIN)
    assert "Reactivate" in err(_s(w, "b"), user_id="z.new", role="member", display_name="Z") and _level(w, "z.new") is None


def _bulk(w, h=ADMIN, **kw):  # noqa: F811
    return w["c"].post("/api/v1/access", json=kw, headers=h)


def _np(*logins):
    return [{"user_id": u, "display_name": "New " + u} for u in logins]


def test_bulk_streams(w):  # noqa: F811
    ids = [w["a"]["stream"], w["b"]["stream"]]
    r = _bulk(w, kind="stream", ids=ids, people=_np("m.one", "m.two") + [{"user_id": "M.ONE", "display_name": "again"}], role="risk_team").json()
    assert r == {"given": 4, "already": 0, "refused": 0, "created": ["m.one", "m.two"], "errors": []}
    assert _level(w, "m.one") == "risk_member"
    t = w["c"].get("/api/v1/explorer", headers={"X-User": "m.two"}).text
    assert "ALFA" in t and "BRAVO" in t
    r = _bulk(w, kind="stream", ids=ids, people=_np("m.one") + [{"user_id": "member.b"}], role="risk_team").json()
    assert (r["given"], r["already"], r["refused"]) == (0, 2, 2) and "access level is User" in r["errors"][0]["error"]


def test_bulk_swcis(w):  # noqa: F811
    c = w["c"]
    ids = [w["a"]["app"], w["b"]["app"]]
    r = _bulk(w, kind="swci", ids=ids, people=_np("d.one", "d.two"), role="delegate").json()
    assert (r["given"], r["refused"], r["created"]) == (4, 0, ["d.one", "d.two"])
    assert _bulk(w, kind="swci", ids=ids, people=_np("d.one"), role="delegate").json()["already"] == 2
    assert _bulk(w, kind="swci", ids=ids, people=_np("d.one", "d.two"), role="lead").status_code == 422
    assert _bulk(w, kind="swci", ids=ids, people=_np("d.one"), role="lead").json()["given"] == 2
    for x in c.get("/api/v1/work/contacts", headers=ADMIN).json()["items"]:
        assert [u["user_id"] for u in x["leads"] if u["is_default"]] == ["d.one"] and {"d.two"} < {u["user_id"] for u in x["leads"]}


def test_bulk_keeps_to_the_wall(w):  # noqa: F811
    ids = {"stream": [w["b"]["stream"], w["a"]["stream"]], "swci": [w["b"]["app"], w["a"]["app"]]}
    for kind, role in (("stream", "member"), ("swci", "delegate")):
        r = _bulk(w, who("b", "lead"), kind=kind, ids=ids[kind], people=_np("w.%s" % kind), role=role)
        assert "ALFA" not in r.text and (r.json()["given"], r.json()["refused"]) == (1, 1) and "ot found" in r.json()["errors"][0]["error"]
        for h in (who("b", "team"), who("b", "member")):
            assert _bulk(w, h, kind=kind, ids=ids[kind], people=_np("w.none"), role=role).json()["given"] == 0
        r = _bulk(w, {**ADMIN, "X-Stream": str(w["b"]["stream"])}, kind=kind, ids=ids[kind], people=_np("w.adm" + kind), role=role).json()
        assert (r["given"], r["refused"]) == (1, 1)
    assert _bulk(w, who("b", "swci"), kind="swci", ids=ids["swci"], people=_np("w.none"), role="delegate").status_code == 403
    assert _level(w, "w.none") is None
    for bad in ({"kind": "x"}, {"ids": []}, {"people": []}, {"role": "admin"}, {"ids": list(range(1, 1002))}):
        assert _bulk(w, **dict({"kind": "stream", "ids": ids["stream"], "people": _np("w.none"), "role": "member"}, **bad)).status_code == 422, bad


def test_giving_access_never_takes_any_away(w):  # noqa: F811
    r = _bulk(w, kind="stream", ids=[w["a"]["stream"], w["b"]["stream"]], people=[{"user_id": "lead.a"}], role="member").json()
    assert (r["given"], r["already"], r["refused"]) == (1, 1, 0)
    assert w["c"].get("/api/v1/me", headers={"X-User": "lead.a"}).json()["leads_stream"]
    t = next(t for t in w["c"].get("/api/v1/teams", headers=ADMIN).json()["items"] if t["id"] == w["a"]["stream"])
    assert next(m["role"] for m in t["members"] if m["user_id"] == "lead.a") == "risk_lead"
