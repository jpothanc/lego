"""One status per row: Explorer, Control Tower, work reports, and the setting that hides risks."""
import pytest

from tests.conftest import as_user
from tests.test_work_priority import RL, SW, _do, _prio, mails, w  # noqa: F401 (fixtures)

OUT = as_user("o.ther", ["user"])


def _row(c, h=None):
    return next(i for i in c.get("/api/v1/explorer", headers=h).json()["items"])


def test_one_status_through_the_life_cycle(w):  # noqa: F811
    c = w["c"]
    x = _row(c, RL)
    assert x["stage"] == "unprioritised" and x["work_id"] is None and x["can_manage"] and x["application"]["swci"]
    iid = _prio(w).json()["ids"][1]

    def at(stage):
        e = _row(c, RL)
        t = c.get("/api/v1/tower", headers=RL).json()
        cells = [cell for a in t["swcis"] for cell in a["cells"].values()]
        grid = c.get(w["I"] + "/items", headers=RL).json()
        board = c.get("/api/v1/initiatives/board", headers=RL).json()["items"][0]["rows"]
        assert e["stage"] == stage and e["work_id"] == iid
        assert sum(x[stage] for x in cells) == 1 and sum(x["total"] for x in cells) == 1
        assert grid["items"][0]["stage"] == stage and grid["stages"][stage] == 1 and board[stage] == 1
        return e
    at("not_started")
    # Reported finished: straight to the Risk team's Verify queue (no separate sign-off).
    for st, stage in (("in_progress", "in_progress"), ("blocked", "blocked"), ("affirmed", "verify")):
        _do(w, iid, "report", {"status": st, "comment": "c " + st}, SW)
        e = at(stage)
        assert e["last_comment"] == "c " + st
    assert e["can_verify"] and not e["can_sign"] and not e["overdue"]
    _do(w, iid, "external", {"status": "open", "note": "still open there"}, RL)
    at("in_progress")
    _do(w, iid, "report", {"status": "completed"}, SW)
    e = at("verify")
    assert e["can_verify"] and not e["can_complete"]
    _do(w, iid, "external", {"status": "closed", "note": "ticket closed"}, RL)     # closed externally: done
    at("done")
    # Closed by mistake: back to Verify, then closed again.
    v = c.get("/api/v1/work/items/%d" % iid, headers=RL).json()["version"]
    assert c.post("/api/v1/work/items/%d/undo-verify" % iid, headers=RL, json={"version": v, "reason": "wrong row"}).status_code == 200
    at("verify")
    _do(w, iid, "external", {"status": "closed", "note": "ticket closed"}, RL)
    at("done")
    # Re-opened by hand: it can be prioritised again, with nothing left from before.
    it = c.get(w["I"] + "/items").json()["items"][0]
    assert c.patch(w["I"] + "/items/%d" % it["id"], json={"version": it["version"], "status": "todo"}).status_code == 200
    e = _row(c, RL)
    assert e["stage"] == "unprioritised" and e["work_id"] is None and e["last_comment"] is None


def test_closed_not_needed_counts_as_done(w):  # noqa: F811
    iid = _prio(w).json()["ids"][1]
    _do(w, iid, "report", {"status": "closed", "comment": "gone"}, SW)
    assert _row(w["c"], RL)["stage"] == "verify"                                 # the Risk team confirms it too
    _do(w, iid, "external", {"status": "closed", "note": "not needed: confirmed"}, RL)
    e = _row(w["c"], RL)
    assert e["stage"] == "done" and e["status"] == "closed"


def test_status_of_prioritised_rows_cannot_be_set_by_hand(w):  # noqa: F811
    c = w["c"]
    _prio(w)
    it = c.get(w["I"] + "/items").json()["items"][0]
    one = w["I"] + "/items/%d" % it["id"]
    assert it["work_open"]
    assert c.patch(one, json={"version": it["version"], "status": "done"}).status_code == 409
    assert c.post(w["I"] + "/items/bulk", json={"ids": [it["id"]], "set": {"status": "done"}}).status_code == 409
    assert c.post(w["I"] + "/items/bulk", json={"ids": [it["id"]], "set": {"due_date": "2030-01-01"}}).status_code == 200
    sch = c.get(w["I"] + "/schema").json()
    r = c.post(w["I"] + "/items/import", json={"rows": [[it["attributes"][sch["key_column"]], "Done"]], "schema_version": sch["version"],
                                              "mapping": ["attr." + sch["key_column"], "status"]}).json()
    assert r["summary"]["error"] == 1 and "SWCI lead" in r["results"][0]["errors"][0]


def test_people_only_see_their_rows(w):  # noqa: F811
    c = w["c"]
    c.post("/api/v1/admin/users", json={"user_id": "o.ther", "display_name": "O"})
    _prio(w)
    assert c.get("/api/v1/explorer", headers=OUT).json()["items"] == []
    t = c.get("/api/v1/tower", headers=OUT).json()
    assert all(not a["cells"] for a in t["swcis"]) and all(i["total"] == 0 for i in t["initiatives"])
    for path in ("/explorer", "/tower"):
        assert c.get("/api/v1" + path, headers=as_user("l.ead", ["swci_lead"])).status_code == 403
    assert not c.get("/api/v1/explorer", headers=SW).json()["can_manage_any"]


def test_overdue_and_next_due(w):  # noqa: F811
    c = w["c"]
    it = c.get(w["I"] + "/items").json()["items"][0]
    c.patch(w["I"] + "/items/%d" % it["id"], json={"version": it["version"], "due_date": "2020-01-01"})
    assert _row(c, RL)["overdue"]
    _prio(w)                                              # the agreed date takes over from the row's
    assert not _row(c, RL)["overdue"]
    assert [a["next_due"] for a in c.get("/api/v1/tower", headers=RL).json()["swcis"] if a["next_due"]]


@pytest.mark.parametrize("risks", [True, False])
def test_hiding_risks(w, settings, risks):  # noqa: F811
    settings.features.risks = risks
    c = w["c"]
    me = c.get("/api/v1/me", headers=RL).json()
    assert me["features"] == {"risks": risks} and me["leads_stream"] and not me["leads_swci"]
    keys = {t["template_key"] for t in c.get("/api/v1/reports/templates").json()["items"]}
    assert "work_by_swci" in keys and ("overdue_open" in keys) == risks
    assert c.get("/api/v1/risks").status_code == 200         # hidden, not removed


def test_work_reports(w):  # noqa: F811
    c = w["c"]
    iid = _prio(w).json()["ids"][1]
    _do(w, iid, "report", {"status": "blocked", "comment": "Vendor"}, SW)
    t = {x["template_key"]: x["id"] for x in c.get("/api/v1/reports/templates").json()["items"]}

    def rep(k, h=None):
        r = c.get("/api/v1/reports/templates/%d/preview" % t[k], headers=h)
        assert r.status_code == 200, r.text
        return r.json()
    b = rep("work_blocked")
    assert b["total"] == 1 and b["rows"][0]["note"] == "Vendor" and b["rows"][0]["status"] == "Blocked" and "Vendor" in b["email"]["html"]
    assert rep("work_signoff")["total"] == rep("work_overdue")["total"] == 0
    s = next(r for r in rep("work_by_swci")["rows"] if r["blocked"])
    assert s["next_due"] and s["swci"]
    assert rep("work_blocked", OUT)["total"] == 0 and rep("work_due_14")["total"] in (0, 1)


def test_closed_initiatives_are_not_in_explorer(w):  # noqa: F811
    c, iid = w["c"], w["I"].rsplit("/", 1)[1]
    r = c.get(w["I"] + "/items").json()["items"][0]
    assert c.patch(w["I"] + "/items/%d" % r["id"], json={"status": "done", "version": r["version"]}).status_code == 200
    assert [i["stage"] for i in c.get("/api/v1/explorer").json()["items"]] == ["done"]      # finished, but not closed yet
    x = c.post(w["I"] + "/complete", json={"version": c.get(w["I"]).json()["version"]}).json()
    assert x["status"] == "complete" and c.get("/api/v1/explorer").json()["items"] == []
    t = c.get("/api/v1/tower").json()
    assert t["initiatives"] == [] and all(a["cells"] == {} for a in t["swcis"])
    assert sum(sum(a.get("fin", [])) for a in t["swcis"]) == 1                              # what was finished stays history
    full = c.app.state.services.explorer.tower(c.app.state.services.users.resolve({"x-user": "dev.admin"}), closed=True)
    assert [str(i["id"]) for i in full["initiatives"]] == [iid]                             # reports still count it
    c.post(w["I"] + "/reopen", json={"version": x["version"]})
    assert len(c.get("/api/v1/explorer").json()["items"]) == 1
