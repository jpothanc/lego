"""SWCI scores: the rules, who sees what, and that a frozen period stays as it was."""
import json
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import insert, select, update

from app.db.tables import app_user, swci_score, work_priority as wp, work_update
from app.services import scoring
from tests.conftest import as_user
from tests.test_work_priority import MEM, OUT, RL, SW, SW2, _prio, mails, w  # noqa: F401 - fixtures

D = date(2026, 3, 16)           # a Monday


def ev(day, action, status=None, who="lead"):
    return scoring.Event(datetime(day.year, day.month, day.day, 12), who, action, status)


def run(events, as_of=date(2026, 3, 31), ended=True):
    return scoring.item(D, ev(date(2026, 3, 2), "assigned", "assigned", "rl"), events, as_of, ended=ended)


def d(n):
    return D + timedelta(days=n)


ACK = ev(date(2026, 3, 3), "accepted", "in_progress")
MID = ev(date(2026, 3, 9), "comment", "in_progress")


def test_periods():
    assert scoring.period("2026-Q1") == (date(2026, 1, 1), date(2026, 3, 31)) and scoring.period("2026-Q4")[1] == date(2026, 12, 31)
    assert scoring.period("2026-H2") == (date(2026, 7, 1), date(2026, 12, 31)) and scoring.period("2026")[1] == date(2026, 12, 31)
    assert [scoring.previous(k) for k in ("2026-Q1", "2026-H1", "2026")] == ["2025-Q4", "2025-H2", "2025"]
    for k in ("2026-Q1", "2026-Q4", "2026-H1", "2026-H2", "2026"):
        s, e = scoring.period(k)
        assert scoring.key_for(s, scoring.kind_of(k)) == k == scoring.key_for(e, scoring.kind_of(k))
    for bad in ("", "x", "2026-Q5", "2026-H0", "2026-Q", "1999", "2026-Q12"):
        with pytest.raises(ValueError):
            scoring.period(bad)


def test_done_on_the_date_is_full_marks():
    r = run([ACK, MID, ev(D, "status", "completed"), ev(d(1), "accepted", "completed", "rl")])
    assert (r["late"], r["why"]) == (0, []) and all(r[k] == 1 for k in ("on_time", "right", "response", "current", "left"))


def test_lateness_slides_to_zero():
    r = run([ACK, MID, ev(D, "comment", "in_progress"), ev(d(6), "status", "completed")])
    assert r["late"] == 6 and r["on_time"] == 0.8 and r["left"] == 1 and "6 days late" in r["why"] and r["right"] is None
    assert run([ACK], as_of=date(2026, 6, 30))["on_time"] == 0


def test_the_risk_teams_time_never_costs():
    assert run([ACK, MID, ev(D, "status", "completed"), ev(d(14), "accepted", "completed", "rl")])["late"] == 0    # two weeks to sign off
    r = run([ACK, MID, ev(d(-1), "status", "completed"), ev(d(9), "sent_back", "in_progress", "rl"), ev(d(10), "status", "completed")])
    assert r["returns"] == 1 and r["right"] == 0.5 and r["late"] == 0       # 10 days waited: reporting a day early earned the rework day
    r = run([ACK, MID, ev(D, "status", "completed"), ev(d(9), "sent_back", "in_progress", "rl"), ev(d(11), "status", "completed")])
    assert r["late"] == 2                                                   # only the two rework days
    r = run([ACK, MID, ev(D, "status", "completed"), ev(d(1), "accepted", "completed", "rl"), ev(d(4), "external_open", "in_progress", "ext"),
             ev(d(5), "status", "completed")])
    assert r["returns"] == 1 and r["late"] == 1


def test_a_block_pauses_only_if_reported_in_time_and_only_so_long():
    early = [ACK, MID, ev(d(-2), "status", "blocked"), ev(d(5), "status", "in_progress"), ev(d(6), "status", "completed")]
    assert run(early)["late"] == 0
    r = run([ACK, MID, ev(d(2), "status", "blocked"), ev(d(5), "status", "in_progress"), ev(d(6), "status", "completed")])
    assert r["late"] == 6 and "blocked only after the date" in r["why"] and r["current"] <= 0.5
    assert run([ACK, MID, ev(d(-2), "status", "blocked")], as_of=d(40))["late"] == 40 - scoring.BLOCK_CAP


def test_response_and_silence():
    assert run([ev(date(2026, 3, 9), "accepted", "in_progress"), ev(D, "status", "completed")])["response"] == 0
    assert run([], as_of=d(5))["why"] == ["5 days overdue, not reported", "no response after 14 working days"]
    r = run([ACK, ev(D, "status", "completed")])                                       # 13 quiet days, 7 allowed
    assert r["current"] < 1 and "13 days without an update" in r["why"]
    r = run([ev(date(2026, 3, 2), "comment", None, "rl"), ev(date(2026, 3, 9), "accepted", "in_progress"), ev(D, "status", "completed")])
    assert r["response"] == 0                                                          # the risk lead's own comment is no answer
    assert scoring.workdays(date(2026, 3, 6), date(2026, 3, 9)) == 1                    # a weekend isn't slowness


def test_not_yet_due_is_not_judged_and_the_last_day_is_the_leads():
    assert run([ACK], as_of=d(-1), ended=False) is None and run([ACK], as_of=D, ended=False) is None
    assert run([ACK], as_of=D, ended=True)["late"] == 1
    assert run([ACK, ev(d(-3), "status", "completed"), ev(d(-2), "status", "in_progress")], as_of=d(2))["finished"] is None
    assert run([ACK, MID, ev(d(20), "status", "completed")])["finished"] is None       # after the period: not seen


def row(weight=1.0, carry=False, **kw):
    return dict({"on_time": 1.0, "right": 1.0, "response": 1.0, "current": 1.0, "left": 1.0, "late": 0, "weight": weight, "carry": carry}, **kw)


def test_aggregate():
    assert scoring.aggregate([row(), row()])["score"] is None                          # too little history
    a = scoring.aggregate([row(), row(), row()])
    assert (a["score"], a["grade"], a["items"]) == (100, "A", 3)
    assert scoring.aggregate([row(right=None)] * 3)["score"] == 100                    # nothing decided: the others share the weight
    assert scoring.aggregate([row(), row(), row(2.0, on_time=0.0, left=0.0, late=40)])["parts"]["on_time"] == 50
    c = scoring.aggregate([row(), row(), row(), row(carry=True, on_time=0.0, left=0.0, late=90)])
    assert c["parts"]["on_time"] == 100 and c["parts"]["left"] == 75 and c["items"] == 3 and c["carried"] == 1
    assert [scoring.grade(x) for x in (90, 89, 75, 60, 59, 0, None)] == ["A", "B", "B", "C", "D", "D", None]


# ── over the API ─────────────────────────────────────────────────────

def _past(w, key, n=3, late=0):
    """n finished items of a past period."""
    start, _ = scoring.period(key)
    at = lambda x: datetime(x.year, x.month, x.day, 12)     # noqa: E731
    with w["db"].begin() as conn:
        for i in range(n):
            due = start + timedelta(days=20 + i)
            given, done = due - timedelta(days=5), due + timedelta(days=late)
            pid = conn.execute(insert(wp).values(
                application_id=w["a"]["id"], kind="item", ref_id=w["row"]["id"], label="x", title="T%d" % i, rank=i, due_date=due, original_due=due, agreed_due=due,
                state="done", status="verify", assignee="sw.lead", assigned_by="r.lead", assigned_at=at(given), status_at=at(done), signed_at=at(done),
                version=1)).inserted_primary_key[0]
            conn.execute(insert(work_update), [dict(priority_id=pid, at=at(x), actor=u, action=a, status=s, comment=None) for x, u, a, s in (
                (given, "r.lead", "assigned", "assigned"), (given, "sw.lead", "accepted", "in_progress"),
                (done, "sw.lead", "status", "completed"), (done, "r.lead", "accepted", "completed"))])


def _q():
    return scoring.key_for(date.today(), "quarter")


def test_the_whole_way(w):
    c, A = w["c"], w["a"]["id"]
    last, before = scoring.previous(_q()), scoring.previous(scoring.previous(_q()))
    _past(w, last, late=20)
    _past(w, before)
    x = c.get("/api/v1/scores?period=" + last, headers=RL).json()["items"][0]
    assert x["application"]["id"] == A and x["previous"] == 100 and x["score"] < 80 and x["change"] == x["score"] - 100
    assert x["rank"] == 1 and x["items"] == x["late"] == 3 and len(x["why"]) == 3
    det = c.get("/api/v1/scores/%d?period=%s" % (A, last), headers=RL).json()
    assert det["score"] == x["score"] and [t["score"] for t in det["trend"]][-2:] == [100, x["score"]] and len(det["rows"]) == 3 and len(det["trend"]) == 8
    h = c.get("/api/v1/scores/%d?period=%s" % (A, scoring.key_for(scoring.period(last)[0], "half")), headers=RL).json()
    assert h["items"] in (3, 6)                             # from its own items, not an average of quarters
    assert c.get("/api/v1/scores?initiative=999&period=" + last, headers=RL).json()["items"][0]["score"] is None


def test_who_sees_what(w):
    c, A, B = w["c"], w["a"]["id"], w["b"]["id"]
    assert c.get("/api/v1/scores", headers=SW).status_code == 403 and c.get("/api/v1/scores", headers=MEM).status_code == 403
    assert {i["application"]["id"] for i in c.get("/api/v1/scores", headers=RL).json()["items"]} == {A}      # own streams only
    assert {A, B} <= {i["application"]["id"] for i in c.get("/api/v1/scores").json()["items"]}
    assert c.get("/api/v1/scores/%d" % B, headers=RL).status_code == 404
    mine = c.get("/api/v1/scores/mine", headers=SW).json()
    assert [i["application"]["id"] for i in mine["items"]] == [A] and "rank" not in json.dumps(mine)
    assert c.get("/api/v1/scores/%d" % A, headers=SW).status_code == 200 and c.get("/api/v1/scores/%d" % B, headers=SW).status_code == 404
    assert c.get("/api/v1/scores/%d" % A, headers=SW2).status_code == 404
    assert c.get("/api/v1/me", headers=RL).json()["can_rank"] and not c.get("/api/v1/me", headers=SW).json()["can_rank"]
    for bad in ("2026-Q9", "nope", "2099"):
        assert c.get("/api/v1/scores?period=" + bad).status_code == 422


def test_the_swci_lead_level_sees_its_own_score_and_nothing_more(w):
    with w["db"].begin() as conn:
        conn.execute(update(app_user).where(app_user.c.user_id == "sw.lead").values(role="swci_lead"))
    c = w["c"]
    codes = [c.get("/api/v1/scores" + p, headers=as_user("sw.lead", ["user"])).status_code
             for p in ("", "/mine", "/%d" % w["a"]["id"], "/%d" % w["b"]["id"])]
    assert codes == [403, 200, 200, 404]


def test_a_lead_can_dispute_and_the_team_hears(w):
    c, A = w["c"], w["a"]["id"]
    n = {"period": _q(), "body": "The server was frozen for the release."}
    r = c.post("/api/v1/scores/%d/notes" % A, json=n, headers=SW)
    assert r.status_code == 201 and r.json()["notes"][0]["actor"] == "sw.lead"
    assert "note on the" in c.get("/api/v1/inbox", headers=RL).text
    assert c.post("/api/v1/scores/%d/notes" % A, json=n, headers=OUT).status_code == 404
    assert c.post("/api/v1/scores/%d/notes" % A, json={"period": _q(), "body": "  "}, headers=SW).status_code == 422


def test_frozen_is_frozen_and_happens_once(w):
    c, A, last = w["c"], w["a"]["id"], scoring.previous(_q())
    _past(w, last)
    svc = c.app.state.services.scores
    assert svc.freeze_due(scoring.period(last)[1] + timedelta(days=1)) == 0            # last reports still come in
    assert svc.freeze_due() >= 1 and svc.freeze_due() == 0
    with w["db"].begin() as conn:
        conn.execute(update(wp).values(agreed_due=date(2020, 1, 1), due_date=date(2020, 1, 1)))
    x = c.get("/api/v1/scores/%d?period=%s" % (A, last), headers=RL).json()
    assert x["score"] == 100 and x["frozen_at"] and x["period"]["frozen"] and len(x["rows"]) == 3
    with w["db"].read() as conn:
        assert conn.execute(select(swci_score.c.rules).where(swci_score.c.period == last)).scalar() == scoring.RULES


def test_moving_the_date_resets_nothing_once_it_has_passed(w):
    assert _prio(w).status_code < 300

    def get():
        with w["db"].read() as conn:
            return conn.execute(select(wp).order_by(wp.c.id)).mappings().first()

    def move(to):
        x = get()
        r = w["c"].patch("/api/v1/work/items/%d" % x["id"], headers=RL, json={"due_date": to.isoformat(), "version": x["version"]})
        assert r.status_code == 200, r.text
        return get()
    due = get()["due_date"]
    assert get()["original_due"] == get()["agreed_due"] == due
    x = move(due + timedelta(days=5))                       # in time: a new agreement
    assert (x["original_due"], x["agreed_due"]) == (due, due + timedelta(days=5))
    past = date.today() - timedelta(days=4)
    with w["db"].begin() as conn:
        conn.execute(update(wp).values(due_date=past, agreed_due=past))
    x = move(due + timedelta(days=9))                       # after it passed: still late
    assert x["agreed_due"] == past and x["due_date"] == due + timedelta(days=9)


def test_withdrawn_work_counts_for_nobody(w):
    last = scoring.previous(_q())
    _past(w, last, n=4)
    with w["db"].begin() as conn:
        conn.execute(update(wp).where(wp.c.rank == 0).values(state="withdrawn"))
    assert w["c"].get("/api/v1/scores/%d?period=%s" % (w["a"]["id"], last), headers=RL).json()["items"] == 3


def test_the_scorecard_names_each_swcis_crew(w):
    c, A, B = w["c"], w["a"]["id"], w["b"]["id"]
    cr = c.post("/api/v1/crews", json={"stream_id": w["a"]["stream_id"], "name": "Crew Red"}).json()
    assert c.put("/api/v1/crews/%d/swcis" % cr["id"], json={"application_ids": [A]}).json()["changed"] == 1
    apps = {i["application"]["id"]: i["application"] for i in c.get("/api/v1/scores").json()["items"]}
    assert (apps[A]["crew_id"], apps[A]["crew"]) == (cr["id"], "Crew Red")
    assert (apps[B]["crew_id"], apps[B]["crew"]) == (None, None)
