"""Automatic chasing and escalation, comments with @mentions, and scorecard recognition."""
from app.services import scoring
from app.services.scores import Scores
from tests.conftest import as_user
from tests.test_scores import _past, _q
from tests.test_work_priority import MEM, OUT, RL, SW, _email_on, _prio, _shift, mails, w  # noqa: F401 - fixtures

S = "/api/v1/admin/settings"


def _chasing(w, **values):
    c = w["c"]
    v = c.get(S).json()["version"]
    assert c.patch(S, json={"values": {"chase." + k: x for k, x in values.items()}, "version": v}).status_code == 200


def _run(w):
    return w["c"].app.state.services.prio.escalate()


def _inbox(w, h):
    return [x["title"] for x in w["c"].get("/api/v1/inbox", headers=h).json()["items"]]


def test_nothing_is_escalated_until_it_is_turned_on(w):
    rid, _ = _prio(w).json()["ids"]
    _shift(w, rid, -20)
    assert _run(w) == {"escalated": 0, "emails": 0, "failed": 0}
    assert w["c"].patch(S, json={"values": {"chase.escalate_after": 99}, "version": w["c"].get(S).json()["version"]}).status_code == 422
    assert w["c"].patch(S, json={"values": {"chase.auto_after": 2}, "version": w["c"].get(S).json()["version"]}).status_code == 422   # reminders do that


def test_work_long_overdue_is_escalated_to_the_streams_leads(w):
    c = w["c"]
    rid, iid = _prio(w).json()["ids"]
    _chasing(w, escalate_after=5)
    _shift(w, rid, -3)
    assert _run(w)["escalated"] == 0                                              # not yet
    _email_on(w)
    _shift(w, rid, -6)
    r = _run(w)
    assert r["escalated"] == 1 and r["emails"] == 2
    assert c.get("/api/v1/work/items/%d" % rid, headers=RL).json()["chased"] == 0  # the SWCI lead is reminded, not chased
    assert sorted(m["to"][0] for m in w["mails"] if "scalated" in m["subject"]) == ["r.lead@x.test", "s.lead@x.test"]
    for h in (RL,):
        assert any(t.startswith("Escalated · 1 item") for t in _inbox(w, h))
    assert not any(t.startswith("Escalated") for t in _inbox(w, MEM))           # members are not leads
    assert _run(w)["escalated"] == 0
    assert c.get("/api/v1/work/items/%d" % rid, headers=RL).json()["updates"][0]["action"] == "escalated"


def test_comments_tell_who_is_mentioned_and_who_is_involved(w):
    c = w["c"]
    rid, _ = _prio(w).json()["ids"]
    U = "/api/v1/work/items/%d/comments" % rid
    d = c.get("/api/v1/work/items/%d" % rid, headers=SW).json()
    who = {x["user_id"] for x in d["mentionable"]}
    assert {"sw.lead", "r.lead", "s.lead", "m.ember"} <= who and "o.ther" not in who
    assert c.post(U, json={"body": "  "}, headers=SW).status_code == 422
    assert c.post(U, json={"body": "hello"}, headers=OUT).status_code == 404
    d = c.post(U, json={"body": "@m.ember can you check the host? cc @o.ther"}, headers=SW).json()
    assert d["updates"][0]["action"] == "discussed" and d["updates"][0]["actor"] == "sw.lead"
    assert any(t.startswith("SW.LEAD mentioned you") for t in _inbox(w, MEM))
    assert any(t.startswith("SW.LEAD commented") for t in _inbox(w, RL))           # prioritised it
    assert not any("mentioned you" in t for t in _inbox(w, OUT))                 # can't see it, so not told
    c.post(U, json={"body": "On it"}, headers=MEM)
    assert any(t.startswith("M.EMBER commented") for t in _inbox(w, SW))
    assert c.get("/api/v1/work/items/%d" % rid, headers=SW).json()["status"] == "assigned"   # talk is not progress


def test_a_crew_lead_chases_their_crews_swcis_and_the_note_is_in_the_email(w, monkeypatch):
    from app.services import mailer as mailer_mod
    sent = []
    monkeypatch.setattr(mailer_mod, "send_email", lambda cfg, **kw: sent.append(kw))
    c = w["c"]
    crew = next(x for x in c.get("/api/v1/crews").json()["items"] if x["name"] == "Crew A")
    assert c.post("/api/v1/admin/users", json={"user_id": "c.lead", "display_name": "Cara Lead", "email": "c.lead@x.test"}).status_code == 201
    assert c.post("/api/v1/crews/%d/members" % crew["id"], json={"user_id": "c.lead", "role": "crew_lead"}).status_code == 200
    CL = as_user("c.lead", ["user"])
    rid, iid = _prio(w).json()["ids"]
    assert all(x["can_chase"] for x in c.get("/api/v1/crews/progress", headers=CL).json()["items"])
    _email_on(w)
    assert c.post("/api/v1/work/chase", json={"items": [rid]}, headers=MEM).json()["failed"][0]["error"].startswith("Only")
    r = c.post("/api/v1/work/chase", json={"items": [rid, iid], "note": "Audit is on Friday, please update"}, headers=CL).json()
    assert sorted(r["done"]) == sorted([rid, iid]) and r["emailed"]
    w["c"].app.state.services.mailer.flush(settle_s=0)
    mail = next(m for m in sent if m["to"][0].lower() == "sw.lead@x.test")
    assert "Cara Lead wrote:" in mail["body"] and "Audit is on Friday" in mail["body"] and "Audit is on Friday" in mail["html"]
    assert c.get("/api/v1/work/items/%d" % rid, headers=RL).json()["chased"] == 1


def test_an_alert_can_email_the_leads_with_the_message_and_be_previewed_first(w, monkeypatch):
    from app.services import mailer as mailer_mod
    sent = []
    monkeypatch.setattr(mailer_mod, "send_email", lambda cfg, **kw: sent.append(kw))
    c, aid = w["c"], w["a"]["id"]
    _prio(w)
    body = {"application_ids": [aid], "message": "Review is on Friday, please update"}
    pv = c.post("/api/v1/work/alert/preview", json=body, headers=RL).json()
    assert pv["blocked"] and "turned off" in pv["blocked"]                       # email is off: shown, not sendable
    _email_on(w)
    pv = c.post("/api/v1/work/alert/preview", json=body, headers=RL).json()
    assert not pv["blocked"] and pv["leads"] == 1 and "sw.lead@x.test" in [r["email"] for r in pv["recipients"]]
    assert "alert" in pv["subject"] and "Review is on Friday" in pv["html"] and "2 items" in pv["html"]
    r = c.post("/api/v1/work/alert", json=body, headers=RL).json()             # in Lego only, as before
    assert r["notified"] == ["sw.lead"] and r["emailed"] == []
    r = c.post("/api/v1/work/alert", json={**body, "email": True}, headers=RL).json()
    assert "sw.lead@x.test" in r["emailed"]
    c.app.state.services.mailer.flush(settle_s=0)
    mail = next(m for m in sent if m["to"][0].lower() == "sw.lead@x.test")
    assert "alert" in mail["subject"] and "wrote:" in mail["body"] and "Review is on Friday" in mail["body"]
    assert c.post("/api/v1/work/alert/preview", json=body, headers=MEM).status_code == 403
    rid = c.get("/api/v1/work/applications/%d" % aid, headers=RL).json()["items"][0]["id"]
    one = {**body, "items": [rid]}                                               # just this item, not all open on the SWCI
    assert "1 item" in c.post("/api/v1/work/alert/preview", json=one, headers=RL).json()["subject"]
    assert c.post("/api/v1/work/alert", json=one, headers=RL).json()["items"] == 1
    x = next(i for i in c.get("/api/v1/explorer", headers=RL).json()["items"] if i["work_id"])   # as Explorer sends it
    pv = c.post("/api/v1/work/alert/preview", json={"application_ids": [x["application"]["id"]], "items": [x["work_id"]]}, headers=RL)
    assert pv.status_code == 200 and "1 item" in pv.json()["subject"] and pv.json()["html"], pv.text


def test_badges():
    agg = {"score": 92, "late": 0}
    assert [b["key"] for b in scoring.badges(agg, streak=3, top=True, improved=True)] == ["top", "improved", "streak", "clean"]
    assert scoring.badges(agg, streak=3)[0]["label"] == "3 quarters on time"
    assert [b["key"] for b in scoring.badges(agg, chased=1)] == []
    assert scoring.badges({"score": None, "late": 0}) == [] and scoring.badges(None) == []


def test_standouts_and_crew_leaderboard():
    def i(a, sid, crew, score, prev):
        return {"application": {"id": a, "stream_id": sid, "crew_id": crew, "crew": "C%d" % crew if crew else None}, "score": score, "previous": prev,
                "change": score - prev if score is not None and prev is not None else None, "late": 0, "chased": 0, "badges": []}
    items = [i(1, 1, 1, 90, 70), i(2, 1, 1, 80, 78), i(3, 1, 2, 60, None), i(4, 2, None, 99, 50)]
    top, up = Scores._standouts(items)
    assert top == {1} and up == {1}                                              # stream 2 has only one score
    crews = Scores._crews(items)
    assert [(x["crew"], x["score"], x["change"], x.get("rank")) for x in crews] == [("C1", 85, 11, 1), ("C2", 60, None, 2)]


def test_scorecard_carries_badges_and_crews(w):
    last, before = scoring.previous(_q()), scoring.previous(scoring.previous(_q()))
    _past(w, last)
    _past(w, before)
    w["c"].app.state.services.scores.freeze_due()
    r = w["c"].get("/api/v1/scores?period=" + last, headers=RL).json()
    x = r["items"][0]
    assert [b["key"] for b in x["badges"]] == ["streak", "clean"] and x["badges"][0]["label"] == "2 quarters on time"
    assert [(c["crew"], c["score"], c["rank"]) for c in r["crews"]] == [("Crew A", 100, 1)]
    assert [b["key"] for b in w["c"].get("/api/v1/scores/mine", headers=SW).json()["items"][0]["badges"]] == []   # nothing scored this quarter yet


def test_a_quarter_recap_once_it_is_fixed_but_not_for_old_ones(w):
    last, before = scoring.previous(_q()), scoring.previous(scoring.previous(_q()))
    _past(w, last)
    _past(w, before)
    svc = w["c"].app.state.services.scores
    assert svc.freeze_due() >= 2
    assert not any("recap" in t for t in _inbox(w, SW))                         # long over: no recap
    svc._recap(last)
    mine = next(t for t in _inbox(w, SW) if "recap" in t)
    assert mine.startswith("Your %s recap · AT-1 100 (A), +0 · 2 quarters on time, Clean sheet" % scoring.label(last))
    assert any(t.startswith("%s recap · average 100 over 1 SWCI" % scoring.label(last)) for t in _inbox(w, RL))
