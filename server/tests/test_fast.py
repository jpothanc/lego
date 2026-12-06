"""Big lists: kept for a moment, never for somebody else, and gone as soon as something changes."""

from datetime import date, timedelta

import pytest

from app.api import fast
from app.services.explorer import STAGES
from tests.test_walls import ADMIN, DUE, w, who  # noqa: F401

LATER = (date.today() + timedelta(days=20)).isoformat()

LISTS = ["/explorer", "/explorer?packed=1", "/explorer?packed=1&part=open", "/tower", "/work/overview", "/work/items", "/work/contacts", "/team", "/scores",
         "/initiatives/board"]


@pytest.fixture()
def kept(monkeypatch):
    monkeypatch.setattr(fast, "KEEP_S", 600)


@pytest.mark.parametrize("path", LISTS)
def test_unchanged_is_a_304_and_only_for_the_one_who_has_it(w, kept, path):  # noqa: F811
    c, u = w["c"], "/api/v1" + path
    r = c.get(u, headers=who("a", "lead"))
    assert r.status_code == 200 and "private" in r.headers["cache-control"] and "ALFA" in r.text and "BRAVO" not in r.text
    again = c.get(u, headers=dict(who("a", "lead"), **{"If-None-Match": r.headers["etag"]}))
    assert again.status_code == 304 and not again.content
    b = c.get(u, headers=dict(who("b", "lead"), **{"If-None-Match": r.headers["etag"]}))
    assert b.status_code == 200 and "ALFA" not in b.text and "BRAVO" in b.text


@pytest.mark.parametrize("path", LISTS)
def test_every_write_is_seen_at_once(w, kept, path):  # noqa: F811
    """Prioritise, accept, report, verify, undo, chase, reorder, withdraw: the next read always has it."""
    c, h, u = w["c"], who("a", "lead"), "/api/v1" + path

    def fresh():
        seen = c.get(u, headers=h).text
        keep, fast.KEEP_S = fast.KEEP_S, 0
        try:
            return seen == c.get(u, headers=h).text
        finally:
            fast.KEEP_S = keep
    A, pid, sw, rid = "/api/v1/work/applications/%d" % w["a"]["app"], w["a"]["pid"], who("a", "swci"), w["a"]["row2"]
    assert fresh()
    new = c.post(A + "/prioritise", headers=h, json={"due_date": DUE, "entries": [{"kind": "item", "ref_id": rid}]}).json()["ids"][0]
    assert fresh()
    I = "/api/v1/work/items/%d" % pid
    for step in (lambda: c.put(A + "/order", headers=h, json={"ids": [new, pid]}),
                 lambda: c.post(I + "/ack", headers=sw, json={"version": 1, "accept": True}),
                 lambda: c.post(I + "/report", headers=sw, json={"version": 2, "status": "in_progress", "comment": "Half way"}),
                 lambda: c.post(I + "/report", headers=sw, json={"version": 3, "status": "completed"}),
                 lambda: c.post(I + "/external", headers=h, json={"version": 4, "status": "closed"}),     # reported: straight to Verify
                 lambda: c.post(I + "/undo-verify", headers=h, json={"version": 5, "reason": "Closed by mistake"}),
                 lambda: c.post("/api/v1/work/chase", headers=h, json={"items": [new], "note": "Any news?"}),
                 lambda: c.patch("/api/v1/work/items/%d" % new, headers=h, json={"version": 1, "due_date": LATER}),
                 lambda: c.post("/api/v1/work/items/%d/withdraw" % new, headers=h, json={"version": 2}),
                 lambda: c.patch("/api/v1/initiatives/%d" % w["a"]["ini"], headers=h, json={"version": 1, "name": "ALFA renamed"}),
                 lambda: c.post("/api/v1/initiatives/%d/items" % w["a"]["ini"], headers=h, json={"application_id": w["a"]["app"], "attributes": {"host": "ALFA new"}}),
                 lambda: c.put("/api/v1/work/contacts", headers=h, json={"application_ids": [w["a"]["app"]], "leads": ["swci.b"], "mode": "add"}),
                 lambda: c.post("/api/v1/work/swcis", headers=ADMIN, json={"swci": "ALFA-9", "name": "ALFA more", "lead": "swci.a", "stream_id": w["a"]["stream"]})):
        r = step()
        assert r.status_code < 300, r.text
        assert fresh(), (path, r.request.url, r.request.method)


def test_losing_access_takes_the_list_away(w, kept):  # noqa: F811
    c, h = w["c"], who("a", "lead")
    tag = c.get("/api/v1/explorer", headers=h).headers["etag"]
    assert c.delete("/api/v1/streams/%d/members/lead.a" % w["a"]["stream"], headers=ADMIN).status_code in (200, 204)
    r = c.get("/api/v1/explorer", headers=dict(h, **{"If-None-Match": tag}))
    assert r.status_code == 200 and "ALFA" not in r.text


def test_gzip_only_if_asked_and_the_same_either_way(w, monkeypatch):  # noqa: F811
    monkeypatch.setattr(fast, "GZIP_FROM", 10)
    c, h = w["c"], who("a", "lead")
    z = c.get("/api/v1/tower", headers=dict(h, **{"Accept-Encoding": "gzip"}))
    p = c.get("/api/v1/tower", headers=dict(h, **{"Accept-Encoding": "identity"}))
    assert z.headers["content-encoding"] == "gzip" and "content-encoding" not in p.headers and z.json() == p.json()


def test_the_packed_rows_are_the_rows(w):  # noqa: F811
    c, h = w["c"], who("a", "lead")
    rows, p = c.get("/api/v1/explorer", headers=h).json(), c.get("/api/v1/explorer?packed=1", headers=h).json()
    for r, x in zip(rows["items"], p["rows"], strict=True):
        assert (r["id"], r["initiative"]["id"], r["application"]["id"]) == tuple(x[:3])
        assert dict(zip(p["keys"][str(x[1])], x[3])) == r["attributes"]
        assert {k: bool(x[4] & 1 << n) for n, k in enumerate(p["flags"])} == {k: r[k] for k in p["flags"]}
        assert dict(zip(p["plain"], x[5:], strict=True)) == {k: r[k] for k in p["plain"]}
        assert set(r) == {"id", "initiative", "application", "stream_id", "attributes", *p["flags"], *p["plain"]}
    parts = {k: {x[0] for x in c.get("/api/v1/explorer?packed=1&part=" + k, headers=h).json()["rows"]} for k in ("todo", "open", "done")}
    assert parts["open"] | parts["done"] == {r["id"] for r in rows["items"]} and parts["todo"] == {w["a"]["row2"]} and STAGES
    assert c.get("/api/v1/explorer?part=x", headers=h).status_code == 422 and c.get("/api/v1/work/items?only=x", headers=h).status_code == 422


def test_lists_for_one_purpose(w):  # noqa: F811
    c, h = w["c"], who("a", "lead")

    def n(q):
        return [x["id"] for x in c.get("/api/v1/work/items" + q, headers=h).json()["items"]]
    assert n("?person=SWCI.A") == n("?done=false") == [w["a"]["pid"]] and n("?person=swci.b") == [] and n("?only=attention") == []
    c.post("/api/v1/work/items/%d/report" % w["a"]["pid"], headers=who("a", "swci"), json={"version": 1, "status": "blocked", "comment": "x"})
    assert n("?only=attention") == [w["a"]["pid"]]


def test_kept_lists_are_bounded_and_worked_out_once(w, kept, monkeypatch):  # noqa: F811
    svc = w["c"].app.state.services
    monkeypatch.setattr(fast, "MAX_BYTES", 3000)
    for d in range(1, 60):
        w["c"].get("/api/v1/team?days=%d" % d, headers=who("a", "lead"))
    assert len(svc.fast._kept) < 10 and svc.fast._size == sum(svc.fast._len(x) for x in svc.fast._kept.values()) and not svc.fast._busy
