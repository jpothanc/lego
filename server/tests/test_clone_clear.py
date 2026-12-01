"""Cloning an initiative with its rows, and clearing an initiative's data."""
from datetime import date

import pytest
from sqlalchemy import select, update

from app.db.tables import audit_event, initiative_item, work_priority as wp
from tests import test_initiative_data as base
from tests.test_initiative_data import COLS, LEAD, MEM, OUT, _import, _items, _schema
from tests.test_work_priority import RL, SW, _prio, mails, w  # noqa: F401 - fixtures


@pytest.fixture()
def d(client):
    return base.w.__wrapped__(client)


def _fill(d):
    _schema(d)
    assert _import(d, "Hostname\tOS\tCores\nh1\tRHEL7\t4\nh2\tRHEL8\t8\nh3\tRHEL8\t2").json()["summary"]["create"] == 3


def _rows(d, iid):
    return d["c"].get("/api/v1/initiatives/%d/items" % iid).json()["items"]


def _clone(d, **body):
    return d["c"].post(d["i"] + "/clone", json=dict({"name": "Next"}, **body))


def test_clone_with_data_starts_afresh(d, db):
    _fill(d)
    with db.begin() as conn:
        conn.execute(update(initiative_item).values(status="done", due_date=date(2028, 2, 29), external_status="closed", external_note="x"))
    rows = _rows(d, _clone(d, with_data=True).json()["id"])
    assert [(r["attributes"]["hostname"], r["attributes"]["cores"], r["status"], r["stage"], r["due_date"], r["external_status"]) for r in rows] == [
        ("h1", 4, "todo", "unprioritised", None, None), ("h2", 8, "todo", "unprioritised", None, None), ("h3", 2, "todo", "unprioritised", None, None)]
    assert all(r["application"]["swci"] == "AT-1" for r in rows) and len(_items(d)["items"]) == 3
    assert {r["due_date"] for r in _rows(d, _clone(d, with_data=True, due_dates="keep").json()["id"])} == {"2028-02-29"}
    assert {r["due_date"] for r in _rows(d, _clone(d, with_data=True, due_dates="year").json()["id"])} == {"2029-02-28"}
    assert _rows(d, _clone(d).json()["id"]) == [] == _rows(d, _clone(d, with_data=False).json()["id"])
    assert _clone(d, with_data=True, due_dates="nope").status_code == 422
    assert d["c"].post(d["i"] + "/clone", json={"name": "Next", "with_data": True}, headers=MEM).status_code == 403


def test_a_lead_clones_the_rows_they_see(d):
    _fill(d)
    assert _import(d, "Hostname\tSWCI\nh9\tCE-1").json()["summary"]["create"] == 1
    n = d["c"].post(d["i"] + "/clone", json={"name": "Mine", "with_data": True}, headers=LEAD).json()["id"]
    assert {r["attributes"]["hostname"] for r in _rows(d, n)} == {"h1", "h2", "h3"}


def test_clear_needs_the_name_and_the_number(d, db):
    _fill(d)
    c, url = d["c"], d["i"] + "/clear"
    assert c.get(url).json() == {"rows": 3, "done": 0, "swcis": 1, "open_work": 0, "open_work_done": 0}
    ok = {"scope": "all", "count": 3, "confirm": "RHEL migration"}
    for bad, code in (({"confirm": "RHEL"}, 422), ({"count": 2}, 409), ({"scope": "x"}, 422), ({"scope": "done"}, 422)):
        assert c.post(url, json=dict(ok, **bad)).status_code == code, bad
    for h in (MEM, OUT):
        assert c.get(url, headers=h).status_code == 403 and c.post(url, json=ok, headers=h).status_code == 403
    assert len(_items(d)["items"]) == 3
    assert c.post(url, json=ok, headers=LEAD).json() == {"deleted": 3, "withdrawn": 0}
    assert _items(d)["items"] == [] and len(c.get(d["i"] + "/schema").json()["columns"]) == len(COLS) and c.get(d["i"]).status_code == 200
    with db.read() as conn:
        log = conn.execute(select(audit_event.c.entity_type, audit_event.c.changes).where(audit_event.c.action.in_(("deleted", "data_cleared")))).all()
    assert sorted(t for t, _ in log) == ["initiative"] + ["initiative_item"] * 3 and any("h2" in x and "AT-1" in x for _, x in log)
    assert c.post(url, json=dict(ok, count=0)).status_code == 422
    assert _import(d, "Hostname\tOS\tCores\nh1\tRHEL7\t4").json()["summary"]["create"] == 1           # and it can be filled again


def test_clear_only_the_finished(d):
    _fill(d)
    r = _items(d)["items"][0]
    assert d["c"].patch(d["i"] + "/items/%d" % r["id"], json={"status": "done", "version": r["version"]}).status_code == 200
    assert d["c"].post(d["i"] + "/clear", json={"scope": "done", "count": 1, "confirm": "RHEL migration"}).json()["deleted"] == 1
    assert len(_items(d)["items"]) == 2


def test_a_lead_cannot_clear_other_streams_rows(d):
    _fill(d)
    assert _import(d, "Hostname\tSWCI\nh9\tCE-1").json()["summary"]["create"] == 1
    assert d["c"].get(d["i"] + "/clear", headers=LEAD).status_code == 403
    assert d["c"].post(d["i"] + "/clear", json={"count": 4, "confirm": "RHEL migration"}, headers=LEAD).status_code == 403
    assert len(_items(d)["items"]) == 4


def test_work_under_way_is_taken_back_and_the_lead_told(w):  # noqa: F811
    c = w["c"]
    ids = _prio(w).json()["ids"]
    assert c.get(w["I"] + "/clear", headers=RL).json()["open_work"] == 1
    assert c.post(w["I"] + "/clear", json={"count": 1, "confirm": "RHEL"}, headers=RL).json() == {"deleted": 1, "withdrawn": 1}
    with w["db"].read() as conn:
        assert {k: s for k, s in conn.execute(select(wp.c.kind, wp.c.state)).all()} == {"risk": "open", "item": "withdrawn"}
    assert "taken back" in c.get("/api/v1/inbox", headers=SW).text
    assert [i["id"] for i in c.get("/api/v1/work/mine", headers=SW).json()["items"]] == [ids[0]]


def test_deleting_one_row_takes_its_work_back_too(w):  # noqa: F811
    _prio(w)
    assert w["c"].post(w["I"] + "/items/bulk", json={"ids": [w["row"]["id"]], "delete": True}, headers=RL).status_code == 200
    with w["db"].read() as conn:
        assert conn.execute(select(wp.c.state).where(wp.c.kind == "item")).scalar() == "withdrawn"
