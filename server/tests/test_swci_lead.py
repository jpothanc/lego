"""SWCI register (ID, name, lead, delegate), the restricted SWCI lead group, and the whole life cycle."""
import re
from datetime import date, timedelta

import pytest
from sqlalchemy import insert

from app.api.deps import SWCI_LEAD_MAY
from app.db.tables import inbox_item
from tests.conftest import as_user
from tests.test_work_priority import RL, _do, _email_on, _prio, mails, w  # noqa: F401 (fixtures)

LEAD, DEL, OTHER = as_user("l.ead", ["swci_lead"]), as_user("d.el", ["swci_lead"]), as_user("x.lead", ["swci_lead"])


@pytest.fixture()
def s(w):  # noqa: F811
    for u, n in (("l.ead", "Lena Lead"), ("d.el", "Dan Delegate"), ("x.lead", "Xena Other")):
        assert w["c"].post("/api/v1/admin/users", json={"user_id": u, "display_name": n, "email": u + "@x.test", "role": "swci_lead"}).status_code == 201
    a = _get(w, "AT-1")
    r = w["c"].patch("/api/v1/work/swcis/%d" % a["id"], json={"version": a["version"], "lead": "l.ead", "delegates": ["d.el"]})
    assert r.status_code == 200, r.text
    return w


def _get(w, swci, h=None):  # noqa: F811
    return next(i for i in w["c"].get("/api/v1/work/contacts", headers=h).json()["items"] if i["swci"] == swci)


def _people(w, swci):  # noqa: F811
    return [(l["user_id"], l["is_default"]) for l in _get(w, swci)["leads"]]


# ── restricted access ────────────────────────────────────────────────────

# Signing in comes before knowing who someone is: these never ask for an access level (test_auth.py covers them).
PUBLIC = {"/api/v1/auth/status", "/api/v1/auth/login", "/api/v1/auth/password", "/api/v1/auth/logout",
          "/api/v1/auth/view-as"}     # checks its own caller: Admins only (test_auth.py)


def test_every_other_endpoint_is_refused(s):
    """Walks the whole API. Anything not on the allow-list must answer 403 to a SWCI lead, whatever the input."""
    c, tried, allowed = s["c"], 0, 0
    for r in c.app.routes:
        if not getattr(r, "path", "").startswith("/api/v1"):
            continue
        path = re.sub(r"{[^}]+}", "1", r.path)
        if path in PUBLIC:
            continue
        for m in r.methods - {"HEAD", "OPTIONS"}:
            ok = any(x.fullmatch("%s %s" % (m, path)) for x in SWCI_LEAD_MAY)
            if path == "/api/v1/events":            # streams until closed: test_live.py opens it as a SWCI lead
                assert ok
                allowed += 1
                continue
            got = c.request(m, path, headers=LEAD)
            if ok:
                allowed += 1
                assert got.status_code != 403 or "access level" not in got.text, (m, path)
            else:
                tried += 1
                assert got.status_code == 403 and "access level" in got.text, (m, path, got.status_code)
    assert allowed == len(SWCI_LEAD_MAY) and tried > 150


@pytest.mark.parametrize("path", ["/api/v1/risks/", "/api/v1//risks", "/api/v1/work/items/1/../../../risks", "/api/v1/work/mine/../overview",
                                  "/api/v1/me/work", "/api/v1/work/items/1%2f..%2f..%2frisks", "/api/v1/inbox/../risks", "/api/v1/work/items"])
def test_path_tricks_do_not_get_around_it(s, path):
    assert s["c"].get(path, headers=LEAD).status_code in (403, 404)


def test_restricted_in_real_sign_in_too(s, settings, db):
    from fastapi.testclient import TestClient
    from app.main import create_app
    settings.auth.mode = "header"
    c = TestClient(create_app(settings, db))
    h = {"X-User": "l.ead", "X-Roles": "admin"}                               # claiming a role changes nothing
    assert c.get("/api/v1/me", headers=h).json()["role"] == "swci_lead"
    assert c.get("/api/v1/risks", headers=h).status_code == 403 and c.get("/api/v1/work/mine", headers=h).status_code == 200


def test_me_meta_and_inbox_reveal_nothing_else(s):
    c = s["c"]
    assert c.get("/api/v1/me", headers=LEAD).json()["permissions"] == []
    m = c.get("/api/v1/meta", headers=LEAD).json()
    assert not any(m[k] for k in ("teams", "initiatives", "fields", "lists", "tags", "categories", "transitions", "roles"))
    with s["db"].begin() as conn:
        from app.core.context import utcnow
        conn.execute(insert(inbox_item).values(user_id="l.ead", kind="mention", title="Secret", body="Secret comment", created_at=utcnow()))
    assert "Secret" not in c.get("/api/v1/inbox", headers=LEAD).text
    assert c.get("/api/v1/inbox/count", headers=LEAD).json() == {"unread": 0}


def test_swci_leads_and_streams_do_not_mix(s):
    c, at = s["c"], s["at"]["id"]
    assert c.post("/api/v1/streams/%d/members" % at, json={"user_id": "l.ead", "role": "risk_lead"}).status_code == 422
    users = {u["user_id"]: u for u in c.get("/api/v1/admin/users").json()["items"]}
    m = users["m.ember"]
    r = c.patch("/api/v1/admin/users/%d" % m["id"], json={"role": "swci_lead", "version": m["version"]})
    assert r.status_code == 409 and "Agency Trading" in r.json()["error"]["message"]
    assert c.post("/api/v1/admin/users", json={"user_id": "bad.role", "display_name": "B", "role": "super"}).status_code == 422
    ap = c.get("/api/v1/risks/%d/approvers?to_status=RISK_ACCEPTED" % s["risks"][0]["id"]).json()
    assert not {"l.ead", "d.el"} & {u["user_id"] for u in ap}
    assert "swci_lead" in [r["key"] for r in c.get("/api/v1/admin/roles").json()["roles"]]


# ── register ─────────────────────────────────────────────────────────────

def test_register_crud_and_last_updated(s):
    c, U = s["c"], "/api/v1/work/swcis"
    r = c.post(U, json={"swci": "NEW-1", "name": "New one", "lead": "L.ead", "delegates": ["d.el"]})
    assert r.status_code == 201, r.text
    n = _get(s, "NEW-1")
    assert _people(s, "NEW-1") == [("l.ead", True), ("d.el", False)] and n["updated_by"] == "dev.admin" and n["updated_at"]
    one = U + "/%d" % n["id"]
    assert c.patch(one, json={"version": 1, "name": "Renamed"}).json()["changed"] and _people(s, "NEW-1")[0] == ("l.ead", True)
    assert c.patch(one, json={"version": 1, "name": "x"}).status_code == 409
    assert c.patch(one, json={"version": 2, "name": "Renamed"}).json() == {"id": n["id"], "changed": False}
    assert c.patch(one, json={"version": 2, "lead": "d.el", "delegates": ["l.ead"]}).status_code == 200
    assert _people(s, "NEW-1") == [("d.el", True), ("l.ead", False)]          # swapped
    assert c.patch(one, json={"version": 3, "delegates": []}).status_code == 200 and _people(s, "NEW-1") == [("d.el", True)]
    for body, f in (({"lead": "ghost"}, "lead"), ({"delegates": ["ghost"]}, "delegates"), ({"lead": "d.el", "delegates": ["d.el"]}, "delegates"),
                    ({"lead": None, "delegates": ["l.ead"]}, "lead"), ({"name": " "}, "name"), ({"swci": "a b"}, "swci"), ({"swci": "at-1"}, "swci"),
                    ({"stream_id": 999}, "stream_id")):
        r = c.patch(one, json=dict(body, version=4))
        assert r.status_code == 422 and r.json()["error"]["details"][0]["field"] == f, (body, r.text)
    assert c.post(U, json={"swci": "NEW-2"}).status_code == 422 and c.patch(one, json={"name": "x"}).status_code == 422
    assert c.delete(one).status_code == 204
    r = c.delete(U + "/%d" % s["a"]["id"])
    assert r.status_code == 409 and "3 risks" in r.json()["error"]["message"]


def test_who_may_change_the_register(s):
    c, a = s["c"], _get(s, "AT-1")
    one, b = "/api/v1/work/swcis/%d" % a["id"], _get(s, "CE-1")
    assert c.patch(one, json={"version": a["version"], "lead": "d.el", "delegates": []}, headers=RL).status_code == 200   # risk lead: people
    v = _get(s, "AT-1")["version"]
    assert c.patch(one, json={"version": v, "name": "x"}, headers=RL).status_code == 403                                  # but not the SWCI itself
    assert c.patch("/api/v1/work/swcis/%d" % b["id"], json={"version": b["version"], "lead": "d.el"}, headers=RL).status_code == 404   # another stream
    for m, u in (("post", "/api/v1/work/swcis"), ("post", "/api/v1/work/swcis/paste")):
        assert getattr(c, m)(u, json={"swci": "Z", "name": "Z", "text": "Z"}, headers=RL).status_code in (403, 422)
    assert c.delete(one, headers=RL).status_code == 403


def test_paste_a_list(s):
    c, P = s["c"], "/api/v1/work/swcis/paste"
    text = "SWCI name\tSWCI ID\tDelegate\tLead\nPay\tP-1\tDan Delegate\tl.ead\nOrder Router 2\tat-1\t\t\nNo\tP-2\t\tnew.person\nDup\tP-1\t\t"
    r = c.post(P, json={"text": text}).json()
    assert r["summary"] == {"create": 1, "update": 1, "unchanged": 0, "error": 2} and not r["committed"]
    assert r["rows"][2]["errors"] == ["Lead “new.person” isn't a Lego user"] and r["rows"][3]["errors"] == ["P-1 is listed twice"]
    assert "P-1" not in [i["swci"] for i in c.get("/api/v1/work/contacts").json()["items"]]                              # preview saves nothing
    r = c.post(P, json={"text": text, "create_people": True}).json()
    assert r["summary"]["create"] == 2 and r["new_people"] == ["new.person"]
    assert "new.person" not in [u["user_id"] for u in c.get("/api/v1/admin/users").json()["items"]]
    c.post(P, json={"text": text, "create_people": True, "commit": True})
    assert _people(s, "P-1") == [("l.ead", True), ("d.el", False)] and _people(s, "P-2") == [("new.person", True)]
    assert _get(s, "AT-1")["name"] == "Order Router 2" and _people(s, "AT-1") == [("l.ead", True), ("d.el", False)]      # blanks keep
    assert next(u for u in c.get("/api/v1/admin/users").json()["items"] if u["user_id"] == "new.person")["role"] == "swci_lead"
    r = c.post(P, json={"text": "P-9\tNine\tl.ead", "commit": True}).json()                                             # no header
    assert r["summary"]["create"] == 1 and _people(s, "P-9") == [("l.ead", True)]
    assert c.post(P, json={"text": " "}).status_code == 422


# ── life cycle ───────────────────────────────────────────────────────────

def test_the_whole_life_cycle(s):
    c, K = s["c"], s["risks"]
    soon = (date.today() + timedelta(days=14)).isoformat()
    ids = _prio(s, [{"kind": "risk", "ref_id": k["id"]} for k in K], due_date=soon).json()["ids"]       # 1. risk team assigns
    m = c.get("/api/v1/work/mine", headers=LEAD).json()                                                  # 2. the lead sees exactly that
    assert [x["id"] for x in m["items"]] == ids and all(x["assignee"] == "l.ead" and x["due_date"] == soon for x in m["items"])
    assert m["swcis"] == [{"id": s["a"]["id"], "swci": "AT-1", "name": "Order Router", "role": "lead",
                           "people": [{"display_name": "Lena Lead", "is_default": True}, {"display_name": "Dan Delegate", "is_default": False}]}]
    assert m["names"]["r.lead"] == "R.LEAD" and c.get("/api/v1/inbox", headers=LEAD).json()["unread"] == 1
    d = c.get("/api/v1/work/items/%d" % ids[0], headers=LEAD).json()
    assert d["subject"]["description"] == "Secret detail" and d["subject"]["href"] is None and d["can_report"] and not d["can_manage"]
    assert c.get("/api/v1/work/mine", headers=DEL).json()["swcis"][0]["role"] == "delegate"              # the delegate can cover
    assert c.get("/api/v1/work/mine", headers=OTHER).json() == {"items": [], "names": {}, "swcis": []}
    assert c.get("/api/v1/work/items/%d" % ids[0], headers=OTHER).status_code == 404
    assert _do(s, ids[0], "ack", {"accept": True}, OTHER).status_code == 404
    assert _do(s, ids[0], "ack", {"accept": False}, LEAD).status_code == 422                            # need a reason
    assert _do(s, ids[0], "ack", {"accept": True}, LEAD).json()["status"] == "in_progress"               # 3. they accept
    assert _do(s, ids[1], "ack", {"accept": True}, DEL).json()["status"] == "in_progress"
    assert _do(s, ids[2], "ack", {"accept": False, "comment": "Not our app"}, LEAD).json().get("gone") is True
    assert _do(s, ids[0], "report", {"status": "completed", "comment": "Patched"}, LEAD).status_code == 200
    assert _do(s, ids[1], "report", {"status": "blocked", "comment": "Vendor"}, DEL).status_code == 200
    # Re-prioritise the one that was sent back, then close as not needed.
    assert c.post(s["A"] + "/prioritise", headers=RL, json={
        "entries": [{"kind": "risk", "ref_id": s["risks"][2]["id"]}], "due_date": soon}).status_code == 201
    ids2 = [x["id"] for x in c.get(s["A"], headers=RL).json()["items"] if x["state"] == "open" and x["ref_id"] == s["risks"][2]["id"]]
    assert _do(s, ids2[0], "ack", {"accept": True}, LEAD).status_code == 200
    assert _do(s, ids2[0], "report", {"status": "closed", "comment": "Decommissioned"}, LEAD).status_code == 200
    v = {x["id"]: x for x in c.get(s["A"], headers=RL).json()["items"]}                                  # 4. the risk team sees it
    assert v[ids[0]]["status"] == "completed" and v[ids[1]]["status"] == "blocked" and v[ids[1]]["last_comment"] == "Vendor"
    assert v[ids[1]]["status_by"] == "d.el" and v[ids2[0]]["status"] == "closed"
    o = next(x for x in c.get("/api/v1/work/overview", headers=RL).json()["items"] if x["swci"] == "AT-1")
    assert (o["open"], o["signoff"], o["blocked"]) == (3, 2, 1)
    assert _do(s, ids[0], "sign-off", {"accept": True}, LEAD).status_code == 403
    assert _do(s, ids[0], "sign-off", {"accept": True}, RL).json()["state"] == "done"                    # 5. and signs off
    assert _do(s, ids2[0], "sign-off", {"accept": False, "comment": "Attach proof"}, RL).json()["status"] == "in_progress"
    m = {x["id"]: x["state"] for x in c.get("/api/v1/work/mine", headers=LEAD).json()["items"]}
    assert m[ids[0]] == "done" and m[ids[1]] == "open" and m[ids2[0]] == "open"


def test_only_the_risk_team_prioritises(s):
    for h in (LEAD, DEL, as_user("m.ember", ["user"]), as_user("o.ther", ["user"])):
        assert _prio(s, h=h).status_code in (403, 404)
    assert _prio(s, h=RL).status_code == 201


def test_alert(s):
    c, A = s["c"], "/api/v1/work/alert"
    ids = _prio(s).json()["ids"]
    _do(s, ids[1], "report", {"status": "completed", "comment": "x"}, LEAD)
    c.post("/api/v1/inbox/read", json={}, headers=LEAD)
    r = c.post(A, json={"application_ids": [s["a"]["id"]], "message": "Please finish by Friday"}, headers=RL).json()
    assert r == {"notified": ["l.ead"], "items": 1, "emailed": []} and s["mails"] == []
    n = c.get("/api/v1/inbox?unread=true", headers=LEAD).json()["items"]
    assert len(n) == 1 and "1 item to work on" in n[0]["title"] and n[0]["body"] == "Please finish by Friday"
    assert "alerted" in [u["action"] for u in c.get("/api/v1/work/items/%d" % ids[0], headers=RL).json()["updates"]]
    assert c.post(A, json={"application_ids": [s["b"]["id"]]}, headers=RL).status_code == 403
    assert c.post(A, json={"application_ids": [s["a"]["id"], s["b"]["id"]]}, headers=RL).status_code == 403
    assert c.post(A, json={"application_ids": []}, headers=RL).status_code == 422
    assert c.post(A, json={"application_ids": [s["b"]["id"]]}).json() == {"notified": [], "items": 0, "emailed": []}


def test_affirm_without_a_note_goes_straight_to_verify_then_complete(w):  # noqa: F811
    from tests.test_work_priority import RL, SW, _prio
    iid = _prio(w).json()["ids"][1]
    d = _do(w, iid, "report", {"status": "affirmed"}, SW)
    assert d.status_code == 200 and d.json()["status"] == "verify" and d.json()["reported_status"] == "affirmed"
    x = w["c"].get("/api/v1/work/items/%d" % iid, headers=RL).json()
    assert x["can_verify"] and not x["can_sign"]
    done = _do(w, iid, "external", {"status": "closed"}, RL).json()
    assert done["state"] == "done" and done["status"] == "affirmed"
    assert w["c"].get(w["I"] + "/items").json()["items"][0]["status"] == "done"


def test_view_as_is_only_offered_with_dev_sign_in(s, settings, db):  # noqa: F811
    me = s["c"].get("/api/v1/me", headers=LEAD).json()
    assert {"admin", "swci_lead"} <= {u["role"] for u in me["view_as"]} and sum(u["is_default"] for u in me["view_as"]) == 1
    settings.auth.mode = "header"
    from fastapi.testclient import TestClient
    from app.main import create_app
    assert TestClient(create_app(settings, db)).get("/api/v1/me", headers={"X-User": "dev.admin"}).json()["view_as"] is None


def test_demo_data(settings, db):
    import runpy
    from pathlib import Path
    from app.core.context import today
    mod = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts" / "demo_data.py"))
    assert mod["populate"](db, settings, today()).startswith("6 SWCIs, 3 initiatives")
