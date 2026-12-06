"""Big lists, sent fast.

Plain JSON without the generic encoder, gzipped once, with an ETag so an unchanged list is a 304, and kept
for a few seconds so several screens (or the minute's refresh) share one calculation.

A kept answer belongs to one caller with exactly these rights and this stream, and is dropped as soon as
anything is written: every change writes an audit row, so the newest audit id says whether there was one.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import threading
import time
from collections import OrderedDict

from fastapi import Request, Response
from sqlalchemy import func, select

from app.core.context import today
from app.db.tables import audit_event
from app.security.principal import Principal

KEEP_S = 15                         # also the longest a change made outside Lego can go unseen
MAX_BYTES = 128 * 1024 * 1024
GZIP_FROM = 2048


class FastLists:
    def __init__(self, db):
        self.db = db
        self._lock = threading.Lock()
        self._kept: OrderedDict[tuple, tuple] = OrderedDict()
        self._size = 0
        self._memo: OrderedDict[tuple, tuple] = OrderedDict()
        self._busy: dict[tuple, threading.Lock] = {}

    def _stamp(self) -> tuple:
        with self.db.read() as conn:
            return (conn.execute(select(func.max(audit_event.c.id))).scalar(), today())

    def _find(self, key, stamp):
        with self._lock:
            x = self._kept.get(key)
            if x and x[0] == stamp and time.monotonic() - x[1] < KEEP_S:
                self._kept.move_to_end(key)
                return x
        return None

    def send(self, request: Request, p: Principal, fn) -> Response:
        """``fn`` returns the data. It must depend only on the caller, the address and what is in the database."""
        key = (p.user_id.lower(), p.roles, p.permissions, p.stream, request.url.path, request.url.query)
        stamp = self._stamp()
        hit = self._find(key, stamp)
        if not hit:
            # Several requests for the same list at once: one works it out, the others wait for it.
            with self._lock:
                turn = self._busy.setdefault(key, threading.Lock())
            with turn:
                hit = self._find(key, stamp)
                if not hit:
                    body = json.dumps(fn(), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    tag = '"%s"' % hashlib.blake2b(body, digest_size=12).hexdigest()
                    packed = gzip.compress(body, 4) if len(body) >= GZIP_FROM else None
                    hit = (stamp, time.monotonic(), tag, body, packed)
                    with self._lock:
                        old = self._kept.pop(key, None)
                        self._size += self._len(hit) - (self._len(old) if old else 0)
                        self._kept[key] = hit
                        while self._size > MAX_BYTES and len(self._kept) > 1:
                            self._size -= self._len(self._kept.popitem(last=False)[1])
            with self._lock:
                self._busy.pop(key, None)
        _, _, tag, body, packed = hit
        # The answer depends on who asks, so no shared cache may keep it and nobody may use it unchecked.
        h = {"ETag": tag, "Cache-Control": "private, no-cache", "Vary": "Accept-Encoding, X-User, X-Roles, X-Stream, X-Act-As"}
        seen = [x.strip().removeprefix("W/") for x in (request.headers.get("if-none-match") or "").split(",")]
        if tag in seen:
            return Response(status_code=304, headers=h)
        if packed and "gzip" in (request.headers.get("accept-encoding") or ""):
            return Response(packed, media_type="application/json", headers={**h, "Content-Encoding": "gzip"})
        return Response(body, media_type="application/json", headers=h)

    def memo(self, p: Principal, name: str, fn):
        """The same for a calculation several lists need. Treat what comes back as read-only."""
        key, stamp = (p.user_id.lower(), p.roles, p.permissions, p.stream, name), self._stamp()
        with self._lock:
            x = self._memo.get(key)
        if x and x[0] == stamp and time.monotonic() - x[1] < KEEP_S:
            return x[2]
        v = fn()
        with self._lock:
            self._memo[key] = (stamp, time.monotonic(), v)
            while len(self._memo) > 16:
                self._memo.popitem(last=False)
        return v

    @staticmethod
    def _len(x) -> int:
        return len(x[3]) + len(x[4] or b"")
