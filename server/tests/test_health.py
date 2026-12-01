"""Initiative health: the rules, and what Control Tower shows."""
from datetime import date, timedelta

from tests.test_work_priority import RL, SW, _do, _prio, mails, w  # noqa: F401 (fixtures)
from app.services.health import health

T0 = date(2026, 6, 1)


def H(target=30, age=30, overdue=0, moved=1, recent=0, complete=False, **counts):
    return health(created=T0 - timedelta(days=age), target=None if target is None else T0 + timedelta(days=target), complete=complete,
                  counts=counts, overdue=overdue, last_move=T0 - timedelta(days=moved) if moved is not None else None, finished_recent=recent, t0=T0)


def test_good_done_and_empty():
    g = H(done=5, in_progress=5, recent=2)
    assert g["health"] == "good" and g["finished_pct"] == 50 == g["expected_pct"] and "2 items finished in the last 7 days" in g["reasons"]
    assert H(done=3)["health"] == H(complete=True, unprioritised=4)["health"] == "done"
    assert H()["health"] == "empty"
    assert H(target=None, in_progress=3)["health"] == "good" and H(target=None, in_progress=3)["expected_pct"] is None
    assert H(signoff=2, verify=1, target=-5)["health"] == "good"                # nothing left for the SWCIs to do


def test_off_track():
    assert "Target date passed 3 days ago" in H(target=-3, in_progress=2)["reasons"]
    assert H(target=100, age=300, done=2, in_progress=8)["health"] == "off"      # 75% expected, 20% finished
    assert H(age=0, overdue=2, in_progress=10)["health"] == "off" and H(age=0, overdue=2, in_progress=11)["health"] == "risk"
    assert H(age=0, blocked=2, in_progress=3)["health"] == "off"
    r = H(target=9, age=0, unprioritised=5, in_progress=2)
    assert r["health"] == "off" and r["reasons"][0] == "9 days left and 5 of 7 not prioritised"


def test_at_risk():
    for kw in (dict(overdue=1, in_progress=2), dict(blocked=1, in_progress=3), dict(target=25, unprioritised=5, in_progress=2)):
        assert H(age=0, **kw)["health"] == "risk", kw
    assert H(target=85, age=15, in_progress=10)["health"] == "risk"              # 15 points behind
    assert "Nothing moved in 20 days" in H(target=None, moved=20, in_progress=2)["reasons"]
    assert H(target=None, age=3, moved=None, in_progress=2)["health"] == "good"  # too new to be quiet


def test_no_plan_when_target_is_not_after_creation():
    assert H(target=0, age=0, in_progress=1)["expected_pct"] is None


def test_control_tower_shows_it(w):  # noqa: F811
    c = w["c"]

    def ini(h=RL):
        return next(i for i in c.get("/api/v1/tower", headers=h).json()["initiatives"] if i["total"])
    iid = _prio(w).json()["ids"][1]
    _do(w, iid, "report", {"status": "blocked", "comment": "Vendor"}, SW)
    h = ini()["health"]
    assert h["health"] == "risk" and "1 item blocked" in h["reasons"]
    _do(w, iid, "report", {"status": "completed"}, SW)
    assert ini()["health"]["health"] == "good" and ini()["health"]["finished_pct"] == 100
    # Someone outside the stream gets no verdict about rows they can't see.
    other = c.get("/api/v1/tower", headers={"X-User": "o.ther", "X-Roles": "user"}).json()["initiatives"]
    assert all(i["health"]["health"] == "empty" for i in other)
    assert not any(k.startswith("_") for i in other for k in i)


def test_due_and_finished_by_week(w):  # noqa: F811
    from app.core.context import today
    c = w["c"]
    it = c.get(w["I"] + "/items").json()["items"][0]

    def swci():
        return next(a for a in c.get("/api/v1/tower").json()["swcis"] if a["cells"])
    monday = today() - timedelta(days=today().weekday())

    def due(day):
        x = c.get(w["I"] + "/items").json()["items"][0]
        assert c.patch(w["I"] + "/items/%d" % it["id"], json={"version": x["version"], "due_date": day.isoformat()}).status_code == 200
        a = swci()
        return a["due"].index(1), a["due_open"].index(1)
    assert due(today() - timedelta(days=1)) == (0, 0)
    assert due(today()) == (1, 1)
    assert due(monday + timedelta(days=7)) == (2, 2) and due(monday + timedelta(days=55)) == (8, 8) and due(monday + timedelta(days=56)) == (9, 9)
    iid = _prio(w).json()["ids"][1]
    assert sum(swci()["due"]) == 1 and "due_open" not in swci()                  # now somebody has been asked
    _do(w, iid, "report", {"status": "completed"}, SW)
    assert "due" not in swci() and "fin" not in swci()                           # waits for the risk team
    _do(w, iid, "sign-off", {"accept": True}, RL)
    fin = swci().get("fin")
    if fin:                                                                      # (or first waits for external verification)
        assert fin == [0] * 7 + [1]
