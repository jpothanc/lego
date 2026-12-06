"""Live updates (services/live.py): the right people hear at once, only after the commit, and a stream ends cleanly."""
import asyncio
import threading
import time

import pytest
from sqlalchemy import select

from app.db.tables import inbox_item
from app.services import live
from app.services.inbox import notify
from tests.conftest import as_user
from tests.test_work_priority import _prio, mails, w  # noqa: F401 - fixtures

LEAD = as_user("sw.lead", ["swci_lead"])


class Listener:
    """A subscriber on its own event loop thread, as a browser stream would be on the server's loop."""

    def __init__(self, user: str):
        self.loop = asyncio.new_event_loop()
        self.got: list = []
        ready = threading.Event()

        def run():
            asyncio.set_event_loop(self.loop)

            async def main():
                self.sub = live.hub.subscribe(user)
                ready.set()
                while True:
                    e = await self.sub.queue.get()
                    if e is None:
                        break
                    self.got.append(e)
            self.loop.run_until_complete(main())
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        ready.wait(5)

    def wait(self, n=1, timeout=3.0):
        end = time.time() + timeout
        while len(self.got) < n and time.time() < end:
            time.sleep(0.02)
        return self.got

    def close(self):
        live.hub.unsubscribe(self.sub)
        live.hub._put(self.sub, None)
        self.thread.join(3)


@pytest.fixture(autouse=True)
def clean_hub():
    live.hub.close_all()
    yield
    live.hub.close_all()


def test_the_hub_delivers_to_that_person_only_across_threads():
    a, b = Listener("Ann"), Listener("bob")
    try:
        assert live.hub.stats()["people"] == 2
        assert live.hub.publish(["ANN"], {"type": "inbox", "title": "x"}) == 1        # case does not matter
        assert a.wait() == [{"type": "inbox", "title": "x"}] and b.got == []
    finally:
        a.close(), b.close()
    assert live.hub.stats()["streams"] == 0


def test_a_slow_stream_drops_its_oldest_and_never_blocks_the_sender():
    loop = asyncio.new_event_loop()
    sub = loop.run_until_complete(_subscribe("c"))
    for i in range(live.QUEUE_SIZE + 5):
        live.hub.publish(["c"], {"n": i})
    loop.run_until_complete(asyncio.sleep(0.05))     # let the queued puts run
    q = sub.queue
    first = q.get_nowait()
    assert q.qsize() == live.QUEUE_SIZE - 1 and first["n"] == 5 and live.hub.dropped >= 5
    live.hub.unsubscribe(sub)
    loop.close()


async def _subscribe(user):
    return live.hub.subscribe(user)


def test_only_after_the_commit_and_never_after_a_rollback(db):
    who = Listener("sw.lead")
    try:
        with db.begin() as conn:
            notify(conn, ["sw.lead"], kind="work", risk_id=None, title="AT-1 · 1 item for you", actor="r.lead")
            time.sleep(0.1)
            assert who.got == []                                      # not yet: the transaction is still open
        assert who.wait()[0]["title"] == "AT-1 · 1 item for you" and who.got[0]["type"] == "inbox"
        with pytest.raises(RuntimeError):
            with db.begin() as conn:
                notify(conn, ["sw.lead"], kind="work", risk_id=None, title="never", actor="r.lead")
                raise RuntimeError("rolled back")
        time.sleep(0.1)
        assert [e["title"] for e in who.got] == ["AT-1 · 1 item for you"]
        with db.begin() as conn:                                      # nothing left behind on the pooled connection
            assert live.take(conn) == []
    finally:
        who.close()


def test_prioritising_reaches_the_swci_leads_open_tab(w):
    who = Listener("sw.lead")
    try:
        assert _prio(w).status_code == 201
        with w["db"].read() as conn:
            mine = [r[0] for r in conn.execute(select(inbox_item.c.title).where(inbox_item.c.user_id == "sw.lead"))]
        who.wait(2)
        got = [e for e in who.got if e["type"] == "inbox"]
        assert mine and got and got[-1]["title"] == mine[-1] and got[-1]["actor"] == "r.lead"
    finally:
        who.close()


def test_the_stream_says_hello_then_brings_the_event(w):
    c = w["c"]

    def later():                                   # once the lead's stream is open: a notice, then the server closes it
        end = time.time() + 5
        while live.hub.stats()["streams"] == 0 and time.time() < end:
            time.sleep(0.02)
        with w["db"].begin() as conn:
            notify(conn, ["sw.lead"], kind="work", risk_id=None, title="AT-1 · sent back", actor="r.lead")
        time.sleep(0.1)
        live.hub.close_all()
    threading.Thread(target=later, daemon=True).start()
    r = c.get("/api/v1/events", headers=LEAD)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"].startswith("no-cache") and r.headers["x-accel-buffering"] == "no"
    body = r.text
    assert body.startswith("retry: 5000") and "event: hello" in body and '"user":"sw.lead"' in body
    assert "event: inbox" in body and "AT-1 · sent back" in body
    assert live.hub.stats()["streams"] == 0                                   # unsubscribed when it ended


def test_the_heartbeat_keeps_it_open_and_stats_are_for_admins(w, monkeypatch):
    c = w["c"]
    monkeypatch.setattr(live, "HEARTBEAT_S", 0.05)

    def later():
        end = time.time() + 5
        while live.hub.stats()["streams"] == 0 and time.time() < end:
            time.sleep(0.02)
        assert c.get("/api/v1/admin/live").json()["streams"] == 1
        time.sleep(0.2)
        live.hub.close_all()
    t = threading.Thread(target=later, daemon=True)
    t.start()
    body = c.get("/api/v1/events", headers=LEAD).text
    t.join(3)
    assert ": ping" in body
    assert c.get("/api/v1/admin/live", headers=LEAD).status_code == 403


def test_any_change_to_work_nudges_every_open_screen_once_per_change(w):
    """Not only the people told: everyone with Lego open hears "changed" (no content), so their lists reload."""
    other = Listener("someone.else")
    try:
        assert _prio(w).status_code == 201                       # several audit entries in one transaction
        got = other.wait()
        time.sleep(0.2)
        changed = [e for e in other.got if e["type"] == "changed"]
        assert len(changed) == 1 and set(changed[0]) == {"type", "what"} and not [e for e in other.got if e["type"] == "inbox"]
    finally:
        other.close()
