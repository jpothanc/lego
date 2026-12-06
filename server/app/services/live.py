"""Live updates: a person's open Lego tabs hear at once when something lands in their inbox.

Server-Sent Events over the normal HTTPS connection (GET /api/v1/events). The API runs as one process, so the hub is
in memory: each open stream is a subscriber with its own queue, keyed by user. ``notify()`` (services/inbox.py)
queues an event on the transaction; ``Database.begin()`` hands it to the hub only after the commit, so nobody hears
about a change that was rolled back, or reloads before it is saved.

Events say little on purpose ("your inbox changed", with the notice's own title): the browser then reads the details
through the normal, permission-checked API. Lost events cost nothing: the browser also checks every few minutes.

More processes or servers later: replace ``Hub.publish`` with a shared channel (e.g. Redis pub/sub or a database
table polled by each process); the endpoint and the browser stay the same.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from dataclasses import dataclass, field
from typing import Iterable

from app.core.context import utcnow

log = logging.getLogger("lego.live")

QUEUE_SIZE = 50          # per open stream; a slow tab drops its oldest events, never blocks the sender
HEARTBEAT_S = 25         # keeps proxies from closing an idle stream
MAX_PER_USER = 20        # open streams one person may hold (tabs, devices)
PENDING = "lego_live"    # key in Connection.info for events waiting for the commit
EVERYONE = "*"
# Changes that make open screens reload (silently): what the lists of work show.
WORK_ENTITIES = ("work_priority", "initiative_item", "initiative", "application")


@dataclass(eq=False)
class Subscriber:
    user: str
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(QUEUE_SIZE))
    since: str = field(default_factory=lambda: utcnow().isoformat() + "Z")


class Hub:
    """Who is listening, and delivery to them. Thread-safe: publish is called from the API's worker threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: dict[str, set[Subscriber]] = {}
        self.sent = 0
        self.dropped = 0

    def subscribe(self, user: str) -> Subscriber:
        sub = Subscriber(user=user.lower(), loop=asyncio.get_running_loop())
        with self._lock:
            mine = self._subs.setdefault(sub.user, set())
            if len(mine) >= MAX_PER_USER:          # the oldest stream gives way
                old = min(mine, key=lambda s: s.since)
                mine.discard(old)
                self._put(old, None)
            mine.add(sub)
        return sub

    def unsubscribe(self, sub: Subscriber) -> None:
        with self._lock:
            mine = self._subs.get(sub.user)
            if mine:
                mine.discard(sub)
                if not mine:
                    del self._subs[sub.user]

    def publish(self, users: Iterable[str], event: dict) -> int:
        """Send one event to every open stream of these people ("*": everyone connected). Returns how many streams got it."""
        with self._lock:
            want = {u.lower() for u in users if u}
            targets = [s for mine in self._subs.values() for s in mine] if EVERYONE in want else [s for u in want for s in self._subs.get(u, ())]
        for s in targets:
            self._put(s, event)
        self.sent += len(targets)
        return len(targets)

    def close_all(self) -> None:
        """Server going down: end every stream (the browsers reconnect when it is back)."""
        with self._lock:
            subs = [s for mine in self._subs.values() for s in mine]
            self._subs.clear()
        for s in subs:
            self._put(s, None)

    def stats(self) -> dict:
        with self._lock:
            return {"people": len(self._subs), "streams": sum(len(m) for m in self._subs.values()),
                    "sent": self.sent, "dropped": self.dropped}

    def _put(self, sub: Subscriber, event: dict | None) -> None:
        def put() -> None:
            q = sub.queue
            if q.full():
                try:
                    q.get_nowait()
                    self.dropped += 1
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(event)
        try:
            sub.loop.call_soon_threadsafe(put)
        except RuntimeError:                       # its event loop is gone
            pass


hub = Hub()


# ── after the commit ─────────────────────────────────────────────────────

def queue(conn, users: Iterable[str], event: dict) -> None:
    """Called inside a transaction: the event goes out when (and only if) it commits."""
    conn.info.setdefault(PENDING, []).append((sorted({u.lower() for u in users if u}), event))


def changed(conn, what: str) -> None:
    """Something on screens of work changed: once per transaction, every open tab is nudged to reload what it shows.
    The nudge carries nothing; each screen reads again through the normal, permission-checked API."""
    pending = conn.info.setdefault(PENDING, [])
    if not any(e.get("type") == "changed" for _, e in pending):
        pending.append(([EVERYONE], {"type": "changed", "what": what}))


def take(conn) -> list:
    return conn.info.pop(PENDING, None) or []


def deliver(pending: list) -> None:
    for users, event in pending:
        try:
            hub.publish(users, event)
        except Exception:  # noqa: BLE001 - a live update must never break the change that caused it
            log.exception("live update failed")


# ── the stream ──────────────────────────────────────────────────────────

def sse(event: str, data: dict | None = None, *, id_: str | None = None) -> str:
    lines = []
    if id_:
        lines.append("id: %s" % id_)
    lines.append("event: %s" % event)
    lines.append("data: %s" % json.dumps(data or {}, separators=(",", ":"), ensure_ascii=False))
    return "\n".join(lines) + "\n\n"


async def stream(request, user: str, *, heartbeat_s: float | None = None):
    """The body of GET /api/v1/events for one person: hello, then events as they come, a comment as heartbeat."""
    heartbeat_s = heartbeat_s or HEARTBEAT_S
    sub = hub.subscribe(user)
    try:
        yield "retry: 5000\n\n"
        yield sse("hello", {"user": sub.user, "at": sub.since, "heartbeat_s": heartbeat_s})
        while True:
            try:
                event = await asyncio.wait_for(sub.queue.get(), timeout=heartbeat_s)
            except asyncio.TimeoutError:
                if await request.is_disconnected():
                    break
                yield ": ping\n\n"
                continue
            if event is None:                    # closed by the server
                break
            yield sse(event.get("type", "message"), event)
    finally:
        hub.unsubscribe(sub)
