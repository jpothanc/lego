"""Keyword search index: one lower-cased ``risk.search_text`` column per risk.

Why: a "contains" search over seven text columns plus JSON custom fields
costs ~700 ms at 60k risks on SQL Server, mostly in linguistic collation
comparisons. One pre-lowered column with a binary collation (BIN2) answers the
same query in ~40 ms and needs no full-text feature on the server.

What goes in: risk key, title, owners, source, remediation plan, searchable
custom fields, and the start of the description. Rebuilt on every write to a
risk, and fully when an admin changes which custom fields are searchable.
"""
from __future__ import annotations

import json
from typing import Iterable

from sqlalchemy import bindparam, select, update
from sqlalchemy.engine import Connection

from app.db.tables import risk

MAX_LEN = 1000
DESC_CHARS = 400


def _searchable_keys(lk) -> list[str]:
    return [f.field_key for f in lk.fields_for("risk") if f.active and f.searchable]


def build(row: dict, keys: list[str]) -> str:
    try:
        attrs = json.loads(row.get("attributes") or "{}")
    except (TypeError, ValueError):
        attrs = {}
    parts = [row.get("risk_key"), row.get("title"), row.get("risk_owner"), row.get("remediation_owner"),
             row.get("source_ref"), (row.get("remediation_plan") or "")[:200]]
    for k in keys:
        v = attrs.get(k)
        if isinstance(v, list):
            parts.extend(str(x) for x in v)
        elif v not in (None, ""):
            parts.append(str(v))
    parts.append((row.get("description") or "")[:DESC_CHARS])
    return " ".join(str(p) for p in parts if p).lower()[:MAX_LEN]


_COLS = (risk.c.id, risk.c.risk_key, risk.c.title, risk.c.risk_owner, risk.c.remediation_owner,
         risk.c.source_ref, risk.c.remediation_plan, risk.c.description, risk.c.attributes)


def refresh(conn: Connection, lk, ids: Iterable[int]) -> None:
    """Recompute search_text for the given risks (call inside the write transaction)."""
    ids = list(ids)
    if not ids:
        return
    keys = _searchable_keys(lk)
    for i in range(0, len(ids), 1000):
        rows = conn.execute(select(*_COLS).where(risk.c.id.in_(ids[i:i + 1000]))).mappings().all()
        _write(conn, [{"rid": r["id"], "st": build(dict(r), keys)} for r in rows])


def reindex_all(conn: Connection, lk, batch: int = 2000) -> int:
    keys = _searchable_keys(lk)
    n, last = 0, 0
    while True:
        rows = conn.execute(select(*_COLS).where(risk.c.id > last).order_by(risk.c.id).limit(batch)).mappings().all()
        if not rows:
            return n
        _write(conn, [{"rid": r["id"], "st": build(dict(r), keys)} for r in rows])
        n += len(rows)
        last = rows[-1]["id"]


def _write(conn: Connection, params: list[dict]) -> None:
    if params:
        conn.execute(update(risk).where(risk.c.id == bindparam("rid")).values(search_text=bindparam("st")), params)
