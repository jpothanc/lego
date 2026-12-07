"""Resync an initiative with a fresh extract from the source system: match by key, add, close, reopen, update,
and keep the SWCI leads' work in line with what the source says."""
from tests.test_work_priority import DUE, RL, SW, _do, mails, w  # noqa: F401  (fixtures)
from sqlalchemy import select

from app.db.tables import work_priority
from tests.conftest import as_user

OUT = as_user("o.ther", ["user"])


def _rows(w):
    return {r["attributes"]["host"]: r for r in w["c"].get(w["I"] + "/items").json()["items"]}


def _work(w, pid):
    with w["db"].read() as conn:
        return dict(conn.execute(select(work_priority).where(work_priority.c.id == pid)).mappings().first())


def _sync(w, text, commit=False, h=RL, **kw):
    c = w["c"]
    d = c.post(w["I"] + "/items/paste", json={"text": text}, headers=h).json()
    body = dict({"rows": d["rows"], "mapping": d["mapping"], "schema_version": d["schema"]["version"]}, **kw)
    return c.post(w["I"] + "/resync/" + ("apply" if commit else "preview"), json=body, headers=h)


def _setup(w):
    """srv1 reported done and waiting for the external check, srv2 in progress, srv3 reported done,
    srv4 done by hand, srv7 not in the extract."""
    c, I, a = w["c"], w["I"], w["a"]["id"]
    ids = {"srv1": w["row"]["id"]}
    for h in ("srv2", "srv3", "srv4", "srv7"):
        ids[h] = c.post(I + "/items", json={"application_id": a, "attributes": {"host": h, "os": "RHEL7"}}).json()["id"]
    r = c.post(w["A"] + "/prioritise", headers=RL, json={"entries": [{"kind": "item", "ref_id": ids[h]} for h in ("srv1", "srv2", "srv3")],
                                                          "due_date": DUE, "note": "Please"})
    assert r.status_code == 201, r.text
    pids = dict(zip(("srv1", "srv2", "srv3"), r.json()["ids"]))
    assert _do(w, pids["srv1"], "report", {"status": "completed", "comment": "Rebuilt"}, SW).json()["status"] == "verify"
    assert _do(w, pids["srv2"], "report", {"status": "in_progress"}, SW).status_code == 200
    assert _do(w, pids["srv3"], "report", {"status": "completed", "comment": "Done too"}, SW).json()["status"] == "verify"
    v = _rows(w)["srv4"]["version"]
    assert c.patch(I + "/items/%d" % ids["srv4"], json={"status": "done", "version": v}).status_code == 200
    return ids, pids


FEED = ("Host\tOS\tSWCI\tState\n"
        "srv1\tRHEL9\tAT-1\tClosed\n"
        "srv2\tRHEL7\tAT-1\tRemediated\n"
        "srv3\tRHEL7\tAT-1\tOpen\n"
        "srv4\tRHEL7\tAT-1\tIn progress\n"
        "srv5\tRHEL8\tAT-1\tOpen\n"
        "srv6\tRHEL8\tNOPE-9\tOpen\n"
        "SRV5\tRHEL8\tAT-1\tOpen")


def test_preview_sorts_every_row_and_writes_nothing(w):
    ids, pids = _setup(w)
    r = _sync(w, FEED)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["summary"] == {"new": 1, "closed": 2, "reopened": 2, "changed": 0, "unchanged": 0, "recent": 0, "missing": 1, "error": 2, "total": 7}
    assert d["effects"] == {"finish": 1, "withdraw": 1, "send_back": 1}
    assert d["key_columns"] == ["host"] and not d["key_changed"] and d["has_status"]
    assert {v["value"]: v["closed"] for v in d["status_values"]} == {"Open": False, "Closed": True, "Remediated": True, "In progress": False}
    by = {(e["key"].split(" · ")[0], e["kind"]): e for e in d["results"]}
    assert by[("srv1", "closed")]["work"] == "finish"
    assert {"field": "attributes.os", "label": "OS", "old": "RHEL7", "new": "RHEL9"} in by[("srv1", "closed")]["changes"]
    assert by[("srv2", "closed")]["work"] == "withdraw"
    assert by[("srv3", "reopened")]["work"] == "send_back"
    assert by[("srv4", "reopened")]["changes"] == [{"field": "status", "label": "Status", "old": "done", "new": "todo"}]
    assert ("srv7", "missing") in by and ("srv5", "new") in by
    errs = [e["errors"][0] for e in d["results"] if e["kind"] == "error"]
    assert any("NOPE-9" in e for e in errs) and any("Same as row 5" in e for e in errs)
    assert _rows(w)["srv1"]["attributes"]["os"] == "RHEL7" and _work(w, pids["srv2"])["state"] == "open"


def test_apply_closes_reopens_adds_and_tells_the_swci_leads(w):
    ids, pids = _setup(w)
    r = _sync(w, FEED, commit=True, missing="close")
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["closed"] == 2 and r.json()["summary"]["missing"] == 1
    rows = _rows(w)
    assert rows["srv1"]["status"] == "done" and rows["srv1"]["attributes"]["os"] == "RHEL9" and rows["srv1"]["external_status"] == "closed"
    assert rows["srv1"]["external_note"] == "Source: Closed"
    one = _work(w, pids["srv1"])
    assert one["state"] == "done" and one["status"] == "completed"           # what the SWCI lead reported is kept
    assert rows["srv2"]["status"] == "done" and _work(w, pids["srv2"])["state"] == "withdrawn"
    three = _work(w, pids["srv3"])
    assert three["state"] == "open" and three["status"] == "in_progress" and rows["srv3"]["external_status"] == "open"
    assert rows["srv4"]["status"] == "todo" and rows["srv4"]["stage"] == "unprioritised"
    assert rows["srv5"]["status"] == "todo" and rows["srv5"]["application"]["swci"] == "AT-1"
    assert "srv6" not in rows
    assert rows["srv7"]["status"] == "done" and rows["srv7"]["external_note"] == "Not in the source extract any more"
    told = [n for n in w["c"].get("/api/v1/inbox", headers=SW).json()["items"] if "resynced" in n["title"]]
    assert len(told) == 1 and "still open in the source system: sent back" in told[0]["title"]
    assert "1 item closed in the source system: done" in told[0]["body"] and "taken back" in told[0]["body"]
    last = _sync(w, FEED).json()
    assert last["last"]["by"] and last["last"]["counts"]["new"] == 1
    # Run again: everything already matches the source.
    again = last["summary"]
    assert again["new"] == again["closed"] == again["reopened"] == 0 and again["unchanged"] == 5


def test_several_columns_identify_a_row_and_the_initiative_keeps_them(w):
    c = w["c"]
    s = c.get(w["I"] + "/schema").json()
    assert s["key_columns"] == ["host"]
    feed = "Host\tOS\tSWCI\nsrv1\tRHEL7\tAT-1\nsrv1\tRHEL8\tAT-1"
    d = _sync(w, feed, key_columns=["host", "os"]).json()
    assert d["key_changed"] and d["summary"]["unchanged"] == 1 and d["summary"]["new"] == 1 and d["key_label"] == "Host + OS"
    assert _sync(w, feed, commit=True, key_columns=["host", "os"]).status_code == 200
    s = c.get(w["I"] + "/schema").json()
    assert s["key_columns"] == ["host", "os"] and s["key_column"] == "host,os"
    assert sorted((r["attributes"]["host"], r["attributes"]["os"]) for r in _rows_list(w)) == [("srv1", "RHEL7"), ("srv1", "RHEL8")]
    # Now the old single key can't identify rows any more.
    bad = _sync(w, feed, key_columns=["host"])
    assert bad.status_code == 422 and "repeat" in bad.json()["error"]["details"][0]["message"]
    # The schema editor takes several too.
    assert c.put(w["I"] + "/schema", json={"version": s["version"], "columns": s["columns"], "key_column": ["Host", "os"]}).json()["key_column"] == "host,os"


def test_a_row_with_a_bad_value_is_an_error_not_missing(w):
    feed = "Host\tOS\tSWCI\nsrv1\tRHEL7\tNOPE-1"
    d = _sync(w, feed).json()
    assert d["summary"]["error"] == 1 and d["summary"]["missing"] == 0
    e = d["results"][0]
    assert e["kind"] == "error" and e["item_id"] == w["row"]["id"] and e["swci"] == "AT-1"


def _rows_list(w):
    return w["c"].get(w["I"] + "/items").json()["items"]


def test_who_may_resync_and_what_is_checked(w):
    feed = "Host\tOS\tSWCI\nsrv9\tRHEL7\tAT-1"
    assert _sync(w, feed, h=OUT).status_code == 403
    assert _sync(w, feed, key_columns=["nope"]).status_code == 422
    nokey = _sync(w, "OS\tSWCI\nRHEL7\tAT-1")
    assert nokey.status_code == 422 and "Host" in nokey.json()["error"]["message"]
    assert _sync(w, feed, missing="delete").status_code == 422
    assert _sync(w, feed, schema_version=99).status_code == 409


def test_a_status_column_of_unknown_words_is_the_sources_status(w):
    c = w["c"]
    text = "Host\tOS\tSWCI\tStatus\nsrv1\tRHEL7\tAT-1\tDecommissioned"
    d = c.post(w["I"] + "/items/paste", json={"text": text}).json()
    assert d["mapping"][3] == ""          # not Lego statuses, so a plain paste doesn't claim it
    p = c.post(w["I"] + "/resync/preview", json={"rows": d["rows"], "mapping": d["mapping"], "headers": d["headers"],
                                                 "schema_version": d["schema"]["version"]}).json()
    assert p["mapping"][3] == "source_status" and p["summary"]["closed"] == 1
    assert p["status_values"] == [{"value": "Decommissioned", "count": 1, "outcome": "closed", "closed": True, "known": False}]


def test_without_a_kept_key_lego_finds_one(w):
    """An initiative that keeps no identifying column: Lego picks the unique one, and keeps it once applied."""
    c, I = w["c"], w["I"]
    s = c.get(I + "/schema").json()
    assert c.put(I + "/schema", json={"version": s["version"], "columns": s["columns"], "key_column": None}).status_code == 200
    feed = "Host\tOS\tSWCI\nsrv1\tRHEL7\tAT-1\nsrv2\tRHEL7\tAT-1"       # OS repeats, Host doesn't
    d = c.post(I + "/items/paste", json={"text": feed}).json()
    body = {"rows": d["rows"], "mapping": d["mapping"], "schema_version": d["schema"]["version"]}
    p = c.post(I + "/resync/preview", json=body).json()
    assert p["key_columns"] == ["host"] and p["key_picked"] and p["key_changed"]
    assert p["summary"]["unchanged"] == 1 and p["summary"]["new"] == 1
    assert c.post(I + "/resync/apply", json=body).status_code == 200
    assert c.get(I + "/schema").json()["key_columns"] == ["host"]
    # Nothing unique: Lego asks.
    s = c.get(I + "/schema").json()
    c.put(I + "/schema", json={"version": s["version"], "columns": s["columns"], "key_column": None})
    d = c.post(I + "/items/paste", json={"text": "OS\tSWCI\nRHEL7\tAT-1\nRHEL7\tAT-1"}).json()
    r = c.post(I + "/resync/preview", json={"rows": d["rows"], "mapping": d["mapping"], "schema_version": d["schema"]["version"]})
    assert r.status_code == 422 and "unique" in r.json()["error"]["message"]


def test_a_new_choice_in_a_later_extract_is_added_not_an_error(w):
    c, I = w["c"], w["I"]
    s = c.get(I + "/schema").json()
    cols = s["columns"] + [{"label": "Env", "type": "dropdown", "options": ["PROD", "UAT"]}]
    assert c.put(I + "/schema", json={"version": s["version"], "columns": cols, "key_column": "host"}).status_code == 200
    d = c.post(I + "/items/paste", json={"text": "Host\tOS\tSWCI\tEnv\nsrv1\tRHEL7\tAT-1\tuat2\nsrv9\tRHEL7\tAT-1\tProd"}).json()
    body = {"rows": d["rows"], "mapping": d["mapping"], "schema_version": d["schema"]["version"]}
    p = c.post(I + "/resync/preview", json=body).json()
    assert p["summary"]["error"] == 0 and p["new_choices"] == {"Env": ["uat2"]}
    assert c.get(I + "/schema").json()["columns"][-1]["options"] == ["PROD", "UAT"]       # a preview changes nothing
    assert c.post(I + "/resync/apply", json=body).status_code == 200
    assert c.get(I + "/schema").json()["columns"][-1]["options"] == ["PROD", "UAT", "uat2"]
    rows = {r["attributes"]["host"]: r for r in c.get(I + "/items").json()["items"]}
    assert rows["srv1"]["attributes"]["env"] == "uat2" and rows["srv9"]["attributes"]["env"] == "PROD"
    # The same through a plain import.
    d = c.post(I + "/items/paste", json={"text": "Host\tOS\tSWCI\tEnv\nsrv10\tRHEL7\tAT-1\tDR"}).json()
    r = c.post(I + "/items/import", json={"rows": d["rows"], "mapping": d["mapping"], "schema_version": d["schema"]["version"]}).json()
    assert r["summary"]["create"] == 1 and r["new_choices"] == {"Env": ["DR"]}


def test_versions_stay_text_when_columns_are_proposed():
    from app.services.initiative_data import infer_column
    assert infer_column("Version", ["8.6", "8.10", "7.9"])["type"] == "text"
    assert infer_column("Cores", ["4", "8", "16"])["type"] == "number"


def _body(w, text, **kw):
    d = w["c"].post(w["I"] + "/items/paste", json={"text": text}).json()
    return dict({"rows": d["rows"], "mapping": d["mapping"], "headers": d["headers"], "schema_version": d["schema"]["version"]}, **kw)


def test_lego_remembers_the_status_column_words_and_renamed_headers(w):
    c, I = w["c"], w["I"]
    # The source calls the host "Server" and its status "Remediation state", with words of its own.
    text = "Server\tOS\tSWCI\tRemediation state\nsrv1\tRHEL7\tAT-1\tRotated\nsrv2\tRHEL7\tAT-1\tOn hold"
    b = _body(w, text)
    b["mapping"][0], b["mapping"][3], b["auto"] = "attr.host", "source_status", False      # mapped by hand the first time
    b["status_words"] = {"Rotated": "closed", "On hold": "ignore"}
    assert c.post(I + "/resync/apply", json=b).status_code == 200
    cfg = c.get(I + "/resync/settings").json()["settings"]
    assert cfg["status_column"] == "Remediation state" and cfg["aliases"] == {"server": "host"}
    assert cfg["words"]["Rotated"] == "closed" and cfg["words"]["On hold"] == "ignore"
    # Next time nothing needs doing by hand.
    p = c.post(I + "/resync/preview", json=_body(w, text)).json()
    assert p["mapping"][0] == "attr.host" and p["mapping"][3] == "source_status"
    assert {v["value"]: (v["outcome"], v["known"]) for v in p["status_values"]} == {"Rotated": ("closed", True), "On hold": ("ignore", True)}
    assert p["summary"]["unchanged"] == 2


def test_leave_as_is_never_closes_or_reopens(w):
    c, I = w["c"], w["I"]
    v = _rows(w)["srv1"]["version"]
    assert c.patch(I + "/items/%d" % w["row"]["id"], json={"status": "done", "version": v}).status_code == 200
    p = c.post(I + "/resync/preview", json=_body(w, "Host\tOS\tSWCI\tStatus\nsrv1\tRHEL7\tAT-1\tPending verification",
                                                status_words={"Pending verification": "ignore"})).json()
    assert p["summary"]["unchanged"] == 1 and p["summary"]["reopened"] == 0


def test_work_lego_moved_on_after_the_extract_is_left_alone(w):
    from datetime import date, timedelta
    ids, pids = _setup(w)
    text = "Host\tOS\tSWCI\tStatus\nsrv3\tRHEL7\tAT-1\tOpen\nsrv4\tRHEL7\tAT-1\tOpen"
    old = (date.today() - timedelta(days=3)).isoformat()
    p = w["c"].post(w["I"] + "/resync/preview", json=_body(w, text, extract_date=old)).json()
    by = {e["key"]: e for e in p["results"] if e["row"]}
    assert by["srv3"]["kind"] == by["srv4"]["kind"] == "recent" and not p["effects"]["send_back"]
    # An extract taken after the report: the source still has it open, so it goes back.
    later = (date.today() + timedelta(days=1)).isoformat()
    p = w["c"].post(w["I"] + "/resync/preview", json=_body(w, text, extract_date=later)).json()
    assert p["summary"]["reopened"] == 2 and p["effects"]["send_back"] == 1


def test_columns_lego_owns_and_blank_cells_that_clear(w):
    c, I = w["c"], w["I"]
    s = c.get(I + "/schema").json()
    cols = s["columns"] + [{"label": "Note", "type": "text"}]
    c.put(I + "/schema", json={"version": s["version"], "columns": cols, "key_column": "host"})
    v = _rows(w)["srv1"]["version"]
    c.patch(I + "/items/%d" % w["row"]["id"], json={"attributes": {"note": "Kept by us"}, "version": v})
    text = "Host\tOS\tSWCI\tNote\nsrv1\tRHEL9\tAT-1\tFrom source"
    assert c.post(I + "/resync/preview", json=_body(w, text)).json()["summary"]["changed"] == 1
    r = c.put(I + "/resync/settings", json={"owners": {"note": "lego"}, "blank_clears": True})
    assert r.status_code == 200 and r.json()["settings"]["owners"] == {"note": "lego"}
    p = c.post(I + "/resync/preview", json=_body(w, text)).json()
    e = next(e for e in p["results"] if e["key"] == "srv1")
    assert [x["field"] for x in e["changes"]] == ["attributes.os"]                 # Note is Lego's: not overwritten
    # Blank in the source clears a column the source owns (OS), never one Lego owns or the key.
    p = c.post(I + "/resync/preview", json=_body(w, "Host\tOS\tSWCI\tNote\nsrv1\t\tAT-1\t")).json()
    e = next(e for e in p["results"] if e["key"] == "srv1")
    assert e["changes"] == [{"field": "attributes.os", "label": "OS", "old": "RHEL7", "new": None}]
    assert c.put(I + "/resync/settings", json={"owners": {"nope": "lego"}}).status_code == 422
    assert c.put(I + "/resync/settings", json={"words": {"x": "maybe"}}).status_code == 422


def test_a_big_change_must_be_confirmed(w):
    c, I, a = w["c"], w["I"], w["a"]["id"]
    for i in range(2, 13):
        c.post(I + "/items", json={"application_id": a, "attributes": {"host": "srv%d" % i, "os": "RHEL7"}})
    text = "Host\tOS\tSWCI\tStatus\n" + "\n".join("srv%d\tRHEL7\tAT-1\tClosed" % i for i in range(1, 13))
    p = c.post(I + "/resync/preview", json=_body(w, text)).json()
    assert p["guard"] and p["guard"]["moving"] == 12 and p["guard"]["of"] == 12
    r = c.post(I + "/resync/apply", json=_body(w, text))
    assert r.status_code == 409 and "Confirm" in r.json()["error"]["message"]
    assert _rows(w)["srv1"]["status"] != "done"                                    # nothing was written
    assert c.post(I + "/resync/apply", json=_body(w, text, confirm_big=True)).status_code == 200
    assert _rows(w)["srv1"]["status"] == "done"
