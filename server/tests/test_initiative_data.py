"""Initiative schemas, templates, rows, bulk paste, and who sees/does what."""
import io

import pytest

from tests.conftest import as_user

LEAD, MEM, OUT = as_user("r.lead", ["user"]), as_user("m.ember", ["user"]), as_user("o.ther", ["user"])
COLS = [{"label": "Hostname", "type": "text", "required": True},
        {"label": "OS", "type": "dropdown", "options": ["RHEL7", "RHEL8"]},
        {"label": "Cores", "type": "number"}, {"label": "Cutover", "type": "date"}]


@pytest.fixture()
def w(client):
    c = client
    for u in ("r.lead", "m.ember", "o.ther"):
        assert c.post("/api/v1/admin/users", json={"user_id": u, "display_name": u.upper()}).status_code == 201
    at = c.post("/api/v1/admin/teams", json={"name": "Agency Trading"}).json()
    ce = c.post("/api/v1/admin/teams", json={"name": "Cash Equities"}).json()
    for t, u, r in ((at, "r.lead", "risk_lead"), (at, "m.ember", "member"), (ce, "o.ther", "member")):
        assert c.post("/api/v1/streams/%d/members" % t["id"], json={"user_id": u, "role": r}).status_code == 200
    a1 = c.post("/api/v1/applications", json={"swci": "AT-1", "name": "A", "stream_id": at["id"]}).json()
    a2 = c.post("/api/v1/applications", json={"swci": "CE-1", "name": "B", "stream_id": ce["id"]}).json()
    ini = c.post("/api/v1/initiatives", json={"name": "RHEL migration"}).json()
    return {"c": c, "at": at, "ce": ce, "a1": a1, "a2": a2, "i": "/api/v1/initiatives/%d" % ini["id"], "iid": ini["id"]}


def _schema(w, cols=COLS, key="Hostname", headers=None, version=0):
    r = w["c"].put(w["i"] + "/schema", json={"columns": cols, "key_column": key, "version": version}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _import(w, text, headers=None, commit=True, **kw):
    if "SWCI" not in text.split("\n")[0]:     # every row needs one
        text = "\n".join(line + ("\tSWCI" if i == 0 else "\tAT-1") for i, line in enumerate(text.split("\n")))
    r = w["c"].post(w["i"] + "/items/paste", json={"text": text}, headers=headers)
    assert r.status_code == 200, r.text
    d = r.json()
    body = {"rows": d["rows"], "mapping": d["mapping"], "schema_version": d["schema"]["version"], **kw}
    return w["c"].post(w["i"] + "/items/" + ("import" if commit else "preview"), json=body, headers=headers)


def _items(w, headers=None):
    return w["c"].get(w["i"] + "/items", headers=headers).json()


def test_only_admins_and_leads_define(w):
    c = w["c"]
    assert c.put(w["i"] + "/schema", json={"columns": COLS, "version": 0}, headers=MEM).status_code == 403
    assert c.post("/api/v1/schema-templates", json={"name": "T", "columns": COLS}, headers=MEM).status_code == 403
    assert c.post("/api/v1/initiatives", json={"name": "X"}, headers=MEM).status_code == 403
    assert _schema(w, headers=LEAD)["can_define"]
    assert c.post("/api/v1/initiatives", json={"name": "By lead"}, headers=LEAD).status_code == 201
    assert not c.get(w["i"] + "/schema", headers=MEM).json()["can_define"]


def test_templates_are_independent_copies(w):
    c = w["c"]
    t = c.post("/api/v1/schema-templates", json={"name": "Servers", "columns": COLS, "key_column": "Hostname"}).json()
    assert t["key_column"] == "hostname"
    _schema(w, t["columns"], t["key_column"])
    t2 = c.patch("/api/v1/schema-templates/%d" % t["id"], json={"version": 1, "columns": t["columns"][:1], "key_column": "hostname"}).json()
    assert len(t2["columns"]) == 1
    assert len(c.get(w["i"] + "/schema").json()["columns"]) == 4
    clone = c.post("/api/v1/schema-templates", json={"name": "Clone", "from_template": t["id"],
                                                     "columns": t2["columns"] + [{"label": "Extra", "type": "text"}]}).json()
    assert [x["label"] for x in clone["columns"]] == ["Hostname", "Extra"]
    saved = c.post("/api/v1/schema-templates", json={"name": "From initiative", "from_initiative": w["iid"]}).json()
    assert len(saved["columns"]) == 4 and saved["key_column"] == "hostname"
    assert c.post("/api/v1/schema-templates", json={"name": "servers", "columns": COLS}).status_code == 409
    assert c.patch("/api/v1/schema-templates/%d" % t["id"], json={"version": 1, "name": "x"}).status_code == 409
    assert c.delete("/api/v1/schema-templates/%d" % t["id"]).status_code == 204
    assert len(c.get(w["i"] + "/schema").json()["columns"]) == 4


def test_archive_restore_and_purge(w):
    c = w["c"]
    _schema(w)
    assert _import(w, "Hostname\tOS\tCores\nh1\tRHEL7\t4").json()["summary"]["create"] == 1
    assert c.delete(w["i"], headers=MEM).status_code == 403
    assert c.delete(w["i"] + "/purge").status_code == 422                                 # must archive first
    arc = c.delete(w["i"]).json()
    assert arc["archived_at"] and arc["archived_by"]
    assert c.get(w["i"]).status_code == 404 and c.get(w["i"] + "/items").status_code == 404
    assert all(x["id"] != w["iid"] for x in c.get("/api/v1/initiatives/board").json()["items"])
    assert any(x["id"] == w["iid"] for x in c.get("/api/v1/initiatives/board?archived=1").json()["items"])
    assert c.get("/api/v1/initiatives/board?archived=1", headers=MEM).status_code == 403
    assert c.post(w["i"] + "/restore", headers=LEAD).status_code == 200
    assert c.get(w["i"]).status_code == 200 and len(_items(w)["items"]) == 1              # rows survived
    assert c.delete(w["i"]).status_code == 200
    assert c.delete(w["i"] + "/purge", headers=LEAD).status_code == 204
    assert c.get(w["i"]).status_code == 404
    assert all(x["id"] != w["iid"] for x in c.get("/api/v1/initiatives/board?archived=1").json()["items"])


def test_clone_copies_schema_not_rows(w):
    c = w["c"]
    assert c.post("/api/v1/admin/users", json={
        "user_id": "m.risk", "display_name": "M Risk", "role": "risk_member"}).status_code == 201
    assert c.patch(w["i"], json={"version": 1, "owners": ["m.risk"], "target_date": "2026-12-01", "note": "2026 cycle"}).status_code == 200
    _schema(w)
    assert _import(w, "Hostname\tOS\tCores\nh1\tRHEL7\t4\nh2\tRHEL8\t8").json()["summary"]["create"] == 2
    assert c.post(w["i"] + "/clone", json={"name": "RHEL 2027"}, headers=MEM).status_code == 403
    made = c.post(w["i"] + "/clone", json={"name": "RHEL 2027", "target_date": "2027-12-01"}).json()
    assert made["name"] == "RHEL 2027" and made["status"] == "active" and made["target_date"] == "2027-12-01"
    assert [o["user_id"] for o in made["owners"]] == ["m.risk"] and made["note"] == "2026 cycle"
    sch = c.get("/api/v1/initiatives/%d/schema" % made["id"]).json()
    assert len(sch["columns"]) == 4 and sch["key_column"] == "hostname"
    assert c.get("/api/v1/initiatives/%d/items" % made["id"]).json()["items"] == []
    assert len(_items(w)["items"]) == 2
    # Default name and empty target when not supplied; unique code if repeated.
    again = c.post(w["i"] + "/clone", json={}).json()
    assert again["name"] == "RHEL migration (copy)" and again["target_date"] is None
    third = c.post(w["i"] + "/clone", json={"name": "RHEL migration (copy)"}).json()
    assert third["code"] != again["code"]
    assert c.post(w["i"] + "/clone", json={"name": " "}, headers=LEAD).status_code == 422


def test_row_crud_validation_and_concurrency(w):
    c = w["c"]
    assert c.post(w["i"] + "/items", json={"attributes": {}}).status_code == 422      # no columns yet
    _schema(w)
    r = c.post(w["i"] + "/items", json={"attributes": {"hostname": "h1", "os": "rhel7", "cores": "1,024"}, "status": "in_progress",
                                        "owner": "m.ember", "application_id": w["a1"]["id"], "due_date": "2020-01-01"})
    assert r.status_code == 201, r.text
    r = r.json()
    assert r["attributes"] == {"hostname": "h1", "os": "RHEL7", "cores": 1024} and r["is_overdue"]
    assert r["stream_id"] == w["at"]["id"]
    for bad in ({"attributes": {}}, {"attributes": {"hostname": "x", "cores": "nan"}}, {"attributes": {"hostname": "x", "nope": 1}},
                {"attributes": {"hostname": "x"}, "owner": "ghost"}, {"attributes": {"hostname": "x"}, "risk_key": "RSK-99999"}):
        bad["application_id"] = w["a1"]["id"]
        assert c.post(w["i"] + "/items", json=bad).status_code == 422, bad
    assert c.post(w["i"] + "/items", json={"attributes": {"hostname": " H1 "}, "application_id": w["a1"]["id"]}).status_code == 409
    u = c.patch(w["i"] + "/items/%d" % r["id"], json={"version": 1, "attributes": {"cores": None}, "status": "done"}).json()
    assert u["attributes"] == {"hostname": "h1", "os": "RHEL7"} and u["status"] == "done" and not u["is_overdue"]
    assert c.patch(w["i"] + "/items/%d" % r["id"], json={"version": 1, "status": "todo"}).status_code == 409
    assert c.patch(w["i"] + "/items/%d" % r["id"], json={"version": 2, "attributes": {"hostname": ""}}).status_code == 422
    arc = c.delete(w["i"])                                                                # archive keeps rows
    assert arc.status_code == 200 and arc.json()["archived_at"]
    assert c.get(w["i"]).status_code == 404
    assert c.post(w["i"] + "/restore").status_code == 200
    assert c.post(w["i"] + "/items/bulk", json={"ids": [r["id"]], "delete": True}).json() == {"changed": 1}
    assert c.delete(w["i"]).status_code == 200
    assert c.delete(w["i"] + "/purge").status_code == 204
    assert c.get(w["i"]).status_code == 404


def test_schema_changes_protect_data(w):
    c = w["c"]
    s = _schema(w)
    assert _import(w, "Hostname\tOS\tCores\nh1\tRHEL7\t4\nh2\tRHEL8\t8").json()["summary"]["create"] == 2
    cols = s["columns"]

    def put(change, key="hostname"):
        ver = c.get(w["i"] + "/schema").json()["version"]
        return c.put(w["i"] + "/schema", json={"columns": change, "key_column": key, "version": ver})
    assert put([dict(x, type="number") if x["key"] == "hostname" else x for x in cols]).status_code == 422
    assert put([dict(x, options=["RHEL8"]) if x["key"] == "os" else x for x in cols]).status_code == 422
    assert put([dict(x, type="text") if x["key"] == "cores" else x for x in cols]).status_code == 200
    assert [i["attributes"]["cores"] for i in _items(w)["items"]] == ["4", "8"]
    # Removing hides; data survives and comes back.
    hidden = put([x for x in cols if x["key"] not in ("os", "cores")]).json()["columns"]
    assert not next(x for x in hidden if x["key"] == "os")["active"]
    assert put([dict(x, active=True, type="text") if x["key"] == "cores" else dict(x, active=True) for x in hidden]).status_code == 200
    assert _items(w)["items"][0]["attributes"]["os"] == "RHEL7"
    assert put(cols[:1] + [dict(cols[1], required=True)] + [dict(cols[2], type="text")]).status_code == 200
    # Renaming keeps data; a repeated label and a stale version are refused.
    assert put([dict(cols[0], label="Server"), cols[1]]).json()["columns"][0]["key"] == "hostname"
    assert put([cols[0], dict(cols[1], label="Hostname")]).status_code == 422
    assert c.put(w["i"] + "/schema", json={"columns": cols, "version": 1}).status_code == 409
    # The identifying column must really be unique.
    _import(w, "Server\tOS\nh3\tRHEL8")
    cur = c.get(w["i"] + "/schema").json()["columns"]
    assert put(cur, "os").status_code == 422
    # A column made required later doesn't block editing other cells.
    put([dict(x, required=True, active=True) if x["key"] == "cores" else x for x in cur])
    h3 = next(i for i in _items(w)["items"] if i["attributes"]["hostname"] == "h3")
    assert c.patch(w["i"] + "/items/%d" % h3["id"], json={"version": h3["version"], "attributes": {"os": "RHEL7"}}).status_code == 200


def test_paste_proposes_a_schema(w):
    text = ("Host Name\tOS\tCores\tCutover\tAsset\tLive\tStatus\tSWCI\n"
            + "\n".join("srv%02d\t%s\t%d\t%02d/12/2026\t00%d\t%s\tDone\tAT-1" % (i, "RHEL7" if i % 2 else "RHEL8", i, i + 1, 100 + i,
                                                                          "Yes" if i % 2 else "No") for i in range(8)))
    d = w["c"].post(w["i"] + "/items/paste", json={"text": text}).json()
    types = {p["label"]: p["type"] for p in d["proposed"]}
    assert types == {"Host Name": "text", "OS": "dropdown", "Cores": "number", "Cutover": "date", "Asset": "text", "Live": "boolean"}
    assert d["proposed_key"] == "Host Name" and d["mapping"][6:] == ["status", "application"]
    assert next(p for p in d["proposed"] if p["label"] == "OS")["options"] == ["RHEL7", "RHEL8"]
    s = _schema(w, d["proposed"] and [{k: p[k] for k in ("label", "type", "options")} for p in d["proposed"]], d["proposed_key"])
    assert s["key_column"] == "host_name"
    res = _import(w, text).json()
    assert res["summary"]["create"] == 8 and not res["summary"]["error"]
    first = _items(w)["items"][0]
    assert first["attributes"]["cutover"] == "2026-12-01" and first["attributes"]["asset"] == "00100" and first["status"] == "done"
    assert _items(w)["counts"]["done"] == 8
    # A "Status" column that isn't progress words stays an ordinary column.
    d = w["c"].post(w["i"] + "/items/paste", json={"text": "Host Name\tStatus\nx\tEOL 2024"}).json()
    assert d["mapping"] == ["attr.host_name", ""] and d["proposed"][0]["label"] == "Status"


def test_repaste_updates_and_bad_rows_are_reported(w):
    _schema(w)
    _import(w, "Hostname\tOS\tCores\nh1\tRHEL7\t4\nh2\tRHEL7\t4")
    text = "Hostname\tOS\tCores\nH1\tRHEL8\t\nh2\tRHEL7\t4\nh3\tRHEL9\t1\nh4\tRHEL8\tmany\nh5\tRHEL8\t2\nh5\tRHEL8\t2\n\tRHEL8\t2"
    # Someone who can't change columns: RHEL9 isn't a choice of OS, so that row is an error.
    mem = _import(w, text, commit=False, headers=MEM).json()
    assert mem["summary"]["error"] == 4 and mem["new_choices"] == {}
    # A lead or admin: the new choice is added to the column instead (a later extract mustn't fail on it).
    pre = _import(w, text, commit=False).json()
    assert pre["summary"] == {"create": 2, "update": 1, "unchanged": 1, "skip": 0, "error": 3, "total": 7}
    assert pre["new_choices"] == {"OS": ["RHEL9"]}
    assert "row 5" in pre["results"][5]["errors"][0] and not pre["committed"]
    assert _items(w)["total"] == 2                                                    # preview wrote nothing
    assert _import(w, text).json()["summary"] == pre["summary"]
    by = {i["attributes"]["hostname"].lower(): i for i in _items(w)["items"]}
    assert set(by) == {"h1", "h2", "h3", "h5"} and by["h1"]["attributes"]["os"] == "RHEL8"
    assert by["h1"]["attributes"]["cores"] == 4                                       # blank cell didn't overwrite
    assert _import(w, "Hostname\tOS\nh2\tRHEL8", existing="skip").json()["summary"]["skip"] == 1
    stale = w["c"].post(w["i"] + "/items/import", json={"rows": [["z"]], "mapping": ["attr.hostname"], "schema_version": 99})
    assert stale.status_code == 409
    v = w["c"].get(w["i"] + "/schema").json()["version"]
    twice = w["c"].post(w["i"] + "/items/import", json={"rows": [["z", "y"]], "mapping": ["attr.hostname"] * 2, "schema_version": v})
    assert twice.status_code == 422


def test_paste_without_key_header_or_tabs(w):
    _schema(w, [{"label": "Finding", "type": "text"}, {"label": "Note", "type": "text"}], None)
    d = w["c"].post(w["i"] + "/items/paste", json={"text": 'a\t"two\nlines"\na\tb', "has_header": False}).json()
    assert d["rows"] == [["a", "two\nlines"], ["a", "b"]] and d["mapping"] == ["attr.finding", "attr.note"]
    r = w["c"].post(w["i"] + "/items/import", json={"rows": [x + ["AT-1"] for x in d["rows"]], "mapping": d["mapping"] + ["application"], "schema_version": 1}).json()
    assert r["summary"]["create"] == 2                                                # no key column: duplicates allowed
    d = w["c"].post(w["i"] + "/items/paste", json={"text": "Finding,Note\nx,y"}).json()
    assert d["rows"] == [["x", "y"]]
    assert w["c"].post(w["i"] + "/items/paste", json={"text": "  \n "}).status_code == 422


def test_upload_excel(w):
    from openpyxl import Workbook
    from datetime import datetime
    _schema(w)
    wb = Workbook()
    for row in (["Hostname", "Cores", "Cutover"], ["x1", 4, datetime(2026, 12, 3)]):
        wb.active.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    d = w["c"].post(w["i"] + "/items/upload", files={"file": ("s.xlsx", buf.getvalue())}).json()
    assert d["rows"] == [["x1", "4", "2026-12-03"]] and d["mapping"] == ["attr.hostname", "attr.cores", "attr.cutover"]
    assert w["c"].post(w["i"] + "/items/upload", files={"file": ("s.exe", b"x")}).status_code == 422


def test_rows_follow_their_applications_stream(w):
    c = w["c"]
    _schema(w)
    assert _import(w, "Hostname\tSWCI\tOwner\nat1\tAT-1\t\nce1\tCE-1\t\nat2\tAT-1\to.ther\nloose\t\t").json()["summary"]["create"] == 3

    def names(h=None):
        return {i["attributes"]["hostname"] for i in _items(w, h)["items"]}
    assert names() == {"at1", "ce1", "at2"}
    assert names(MEM) == names(LEAD) == {"at1", "at2"}
    assert names(OUT) == {"ce1", "at2"}                      # own stream + the row they own
    assert _items(w, OUT)["total"] == 2
    by = {i["attributes"]["hostname"]: i for i in _items(w)["items"]}
    ce1, at2 = by["ce1"], by["at2"]
    one = w["i"] + "/items/%d"
    assert c.patch(one % ce1["id"], json={"version": 1, "status": "done"}, headers=MEM).status_code == 404
    assert c.post(w["i"] + "/items/bulk", json={"ids": [ce1["id"]], "delete": True}, headers=MEM).status_code == 404
    # An owner outside the stream can work the row but not move or delete it.
    assert c.patch(one % at2["id"], json={"version": 1, "status": "done"}, headers=OUT).status_code == 200
    assert c.patch(one % at2["id"], json={"version": 2, "application_id": w["a2"]["id"]}, headers=OUT).status_code == 403
    assert c.post(w["i"] + "/items/bulk", json={"ids": [at2["id"]], "delete": True}, headers=OUT).status_code == 403
    # People can only add into their own streams.
    assert c.post(w["i"] + "/items", json={"attributes": {"hostname": "x"}, "application_id": w["a2"]["id"]}, headers=MEM).status_code == 422
    mine = c.post(w["i"] + "/items", json={"attributes": {"hostname": "mine"}, "application_id": w["a1"]["id"]}, headers=MEM).json()
    assert mine["stream_id"] == w["at"]["id"]
    # Pasting a key that exists out of sight is an error, never an overwrite.
    res = _import(w, "Hostname\tOS\nce1\tRHEL8", headers=MEM).json()
    assert res["summary"]["error"] == 1 and "can't see" in res["results"][0]["errors"][0]
    # Moving the application moves its rows' visibility.
    c.post("/api/v1/applications/stream", json={"application_ids": [w["a1"]["id"]], "stream_id": w["ce"]["id"], "move_risks": "none"})
    assert "at1" in names(OUT) and "at1" not in names(MEM)
    # A lead's refused type change doesn't leak values from rows they can't see.
    s = c.get(w["i"] + "/schema").json()
    r = c.put(w["i"] + "/schema", headers=LEAD, json={"version": s["version"], "key_column": "hostname", "columns": [
        dict(x, type="number") if x["key"] == "hostname" else x for x in s["columns"]]})
    assert r.status_code == 403 and "ce1" not in r.text       # shared, and it holds another stream's rows
    assert c.delete("/api/v1/admin/teams/%d" % w["ce"]["id"]).status_code == 409


def test_linked_risk_is_only_shown_to_people_who_can_see_it(w):
    c = w["c"]
    _schema(w)
    rk = c.post("/api/v1/risks", json={"title": "R", "category_code": "OPS", "severity_code": "HIGH",
                                       "application_ids": [w["a2"]["id"]]}).json()
    it = c.post(w["i"] + "/items", json={"attributes": {"hostname": "h"}, "application_id": w["a1"]["id"], "risk_key": rk["risk_key"].lower()})
    assert it.json()["risk"]["risk_key"] == rk["risk_key"]
    assert _items(w, MEM)["items"][0]["risk"] is None
    assert c.patch(w["i"] + "/items/%d" % it.json()["id"], headers=MEM, json={"version": 1, "risk_key": rk["risk_key"]}).status_code == 422


def test_bulk_and_audit(w):
    c = w["c"]
    _schema(w)
    _import(w, "Hostname\n" + "\n".join("h%d" % i for i in range(5)))
    ids = [i["id"] for i in _items(w)["items"]]
    assert c.post(w["i"] + "/items/bulk", json={"ids": ids, "set": {"status": "blocked", "owner": "m.ember"}}).json() == {"changed": 5}
    assert _items(w)["counts"]["blocked"] == 5
    assert c.post(w["i"] + "/items/bulk", json={"ids": ids, "set": {"status": "blocked"}}).json() == {"changed": 0}
    assert c.post(w["i"] + "/items/bulk", json={"ids": ids + [999], "delete": True}).status_code == 404
    log = c.get("/api/v1/audit?page_size=100").json()["items"]
    kinds = [(e["entity_type"], e["action"]) for e in log]
    assert kinds.count(("initiative_item", "created")) == 5 and kinds.count(("initiative_item", "updated")) == 5
    assert ("initiative", "imported") in kinds and ("initiative", "schema_changed") in kinds
    # Anyone who can see the row can read its history (not admin-audit only).
    hist = c.get(w["i"] + "/items/%d/history" % ids[0], headers=LEAD).json()["items"]
    assert [e["action"] for e in hist] == ["updated", "created"]
    assert any(ch["field"] == "status" and ch["new"] == "blocked" for e in hist for ch in e["changes"])
    assert c.get(w["i"] + "/items/%d/history" % ids[0], headers=OUT).status_code == 404
    assert c.get(w["i"] + "/items/99999/history").status_code == 404


def test_every_row_needs_a_swci(w):
    c = w["c"]
    _schema(w)
    row = {"attributes": {"hostname": "h1"}}
    for bad in (row, dict(row, application_id=None), dict(row, application_id=99999), dict(row, stream_id=w["at"]["id"])):
        for h in (None, LEAD):
            r = c.post(w["i"] + "/items", json=bad, headers=h)
            assert r.status_code == 422 and r.json()["error"]["details"][0]["field"] == "application_id"
    it = c.post(w["i"] + "/items", json=dict(row, application_id=w["a1"]["id"])).json()
    one = w["i"] + "/items/%d" % it["id"]
    assert c.patch(one, json={"version": 1, "application_id": None}).status_code == 422         # changed, never cleared
    assert c.patch(one, json={"version": 1, "application_id": w["a2"]["id"]}).json()["application"]["swci"] == "CE-1"
    # Paste: an unknown or blank SWCI is that row's error only.
    r = _import(w, "Hostname\tSWCI\nn1\tAT-1\nn2\tNOPE\nn3\t\nh1\t").json()
    assert [x["action"] for x in r["results"]] == ["create", "error", "error", "unchanged"]
    assert r["results"][1]["errors"] == ["NOPE isn't a SWCI in Lego"] and r["results"][2]["errors"] == ["SWCI is blank"]
    assert next(i for i in _items(w)["items"] if i["id"] == it["id"])["application"]["swci"] == "CE-1"     # blank cell kept it
    # No SWCI column at all: nothing new gets in, and the preview says why.
    b = {"rows": [["z1"]], "mapping": ["attr.hostname"], "schema_version": 1}
    r = c.post(w["i"] + "/items/import", json=b).json()
    assert r["summary"]["create"] == 0 and r["missing_required"] == ["SWCI"]
    assert all(i["application"] for i in _items(w)["items"])


def test_board_card_facts(w):
    """Each card says how many rows name a SWCI, how many different SWCIs, what is late and what's next."""
    c = w["c"]
    _schema(w)
    card = lambda: next(x for x in c.get("/api/v1/initiatives/board").json()["items"] if x["id"] == w["iid"])
    empty = card()
    assert empty["created_at"] and empty["created_by"]
    assert empty["facts"] == {"swci_rows": 0, "swcis": 0, "no_swci": 0, "crews": 0, "overdue": 0, "next_due": None, "last_activity": None}
    for host, app, due in (("h1", "a1", "2020-01-01"), ("h2", "a1", "2099-03-01"), ("h3", "a2", "2099-01-15"), ("h4", "a2", None)):
        r = c.post(w["i"] + "/items", json={"attributes": {"hostname": host}, "application_id": w[app]["id"], "due_date": due})
        assert r.status_code == 201, r.text
    f = card()["facts"]
    assert (f["swci_rows"], f["swcis"], f["no_swci"]) == (4, 2, 0)
    assert f["overdue"] == 1 and f["next_due"] == "2099-01-15" and f["last_activity"]


def test_card_opens_swcis_crews_and_overdue(w):
    """Clicking a board card's numbers: each SWCI with its rows, the crews behind them, and the overdue rows."""
    c = w["c"]
    _schema(w)
    crew = c.post("/api/v1/crews", json={"stream_id": w["at"]["id"], "name": "Hosts"}).json()
    assert c.put("/api/v1/crews/%d/swcis" % crew["id"], json={"application_ids": [w["a1"]["id"]], "mode": "add"}).status_code == 200
    for host, app, due in (("h1", "a1", "2020-01-01"), ("h2", "a1", "2099-03-01"), ("h3", "a2", None)):
        assert c.post(w["i"] + "/items", json={"attributes": {"hostname": host}, "application_id": w[app]["id"], "due_date": due}).status_code == 201
    d = c.get(w["i"] + "/card").json()
    assert [(s["application"]["swci"], s["rows"], s["overdue"]) for s in d["swcis"]] == [("AT-1", 2, 1), ("CE-1", 1, 0)]
    assert d["swcis"][0]["crew"] == "Hosts" and d["swcis"][0]["next_due"] == "2099-03-01"
    hosts = next(x for x in d["crews"] if x["id"] == crew["id"])
    assert hosts["swcis"] == [w["a1"]["id"]] and hosts["rows"] == 2 and hosts["overdue"] == 1
    assert d["no_crew"] == [w["a2"]["id"]] and d["can_manage_crews"]
    assert d["overdue"] == 1 and [x["item"] for x in d["swcis"][0]["items"] if x["overdue"]] == ["h1"]
    f = next(x for x in c.get("/api/v1/initiatives/board").json()["items"] if x["id"] == w["iid"])["facts"]
    assert f["overdue"] == 1 and f["swcis"] == 2 and f["crews"] == 1
    # A member of the other stream sees only their own stream's SWCI, and no crew they can't see.
    r = c.get(w["i"] + "/card", headers=OUT)
    o = r.json()
    assert r.status_code == 200 and [s["application"]["swci"] for s in o["swcis"]] == ["CE-1"]
    assert o["crews"] == [] and o["overdue"] == 0 and not o["can_manage_crews"]


def test_only_the_initiatives_columns_are_taken_from_a_sheet(w):
    """A sheet with more columns than the template: the extra ones are left out, near headers still match."""
    _schema(w)
    d = w["c"].post(w["i"] + "/items/paste", json={"text": "Hostname (FQDN)\tOS\tCost centre\tSWCI\nsrv1\tRHEL7\tCC-9\tAT-1"}).json()
    assert d["mapping"] == ["attr.hostname", "attr.os", "", "application"]
    r = w["c"].post(w["i"] + "/items/import", json={"rows": d["rows"], "mapping": d["mapping"], "schema_version": d["schema"]["version"]})
    assert r.json()["summary"]["create"] == 1
    assert _items(w)["items"][0]["attributes"] == {"hostname": "srv1", "os": "RHEL7"}


def _book(tabs):
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows, hidden in tabs:
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
        if hidden:
            ws.sheet_state = "hidden"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_a_workbook_with_many_tabs_picks_the_one_that_fits(w):
    """Risk workbooks have a cover, a summary and lists; Lego finds the tab with the initiative's columns,
    skips the title rows above its headers, and takes only its own columns."""
    _schema(w)
    wide = ["Extra %d" % i for i in range(90)]          # more columns than an initiative may have: fine, they're left out
    data = _book([
        ("Cover", [["Server estate review FY27"], ["Owner: Infrastructure risk"]], False),
        ("Summary", [["OS", "Count"], ["RHEL7", 2]], False),
        ("Lists", [["Hostname", "OS", "Cores"], ["x", "RHEL7", 1]], True),
        ("Servers", [["Exported 2026-12-01"], [], ["Hostname", "OS", "Cores", "SWCI", "Business owner"] + wide,
                     ["srv1", "RHEL7", 4, "AT-1", "Ann"] + [""] * 90, ["srv2", "RHEL8", 8, "AT-1", "Bob"] + ["v"] * 90], False),
    ])
    up = lambda **kw: w["c"].post(w["i"] + "/items/upload", files={"file": ("estate.xlsx", data)}, data=kw)
    d = up().json()
    assert d["sheet"] == d["suggested"] == "Servers"
    tabs = {t["name"]: t for t in d["sheets"]}
    assert tabs["Servers"]["header_row"] == 3 and tabs["Servers"]["rows"] == 2 and tabs["Servers"]["matched"] == ["Hostname", "OS", "Cores"]
    assert tabs["Lists"]["hidden"] and tabs["Cover"]["matched"] == []
    assert tabs["Servers"]["headers"][:5] == ["Hostname", "OS", "Cores", "SWCI", "Business owner"]
    assert d["mapping"][:4] == ["attr.hostname", "attr.os", "attr.cores", "application"] and set(d["mapping"][4:]) == {""}
    r = w["c"].post(w["i"] + "/items/import", json={"rows": d["rows"], "mapping": d["mapping"], "schema_version": d["schema"]["version"]})
    assert r.json()["summary"]["create"] == 2
    assert sorted(i["attributes"]["hostname"] for i in _items(w)["items"]) == ["srv1", "srv2"]
    # Another tab on request; one that isn't there is an error.
    s = up(sheet="Summary").json()
    assert s["sheet"] == "Summary" and s["suggested"] == "Servers" and s["headers"] == ["OS", "Count"]
    assert up(sheet="Nope").status_code == 422
