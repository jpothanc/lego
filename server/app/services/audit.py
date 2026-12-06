"""Append-only audit trail. Always written on the caller's connection so the
audit row commits (or rolls back) with the change it describes."""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Iterable

from sqlalchemy import insert, select
from sqlalchemy.engine import Connection

from app.services import live
from app.core.context import acting, client_ip, correlation_id, user_agent, utcnow
from app.db.tables import audit_event


def _jsonable(v: Any) -> Any:
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v


def diff(old: dict, new: dict, keys: Iterable[str]) -> list[dict]:
    out = []
    for k in keys:
        o, n = _jsonable(old.get(k)), _jsonable(new.get(k))
        if o != n:
            out.append({"field": k, "old": o, "new": n})
    return out


def write(
    conn: Connection,
    *,
    actor: str,
    entity_type: str,
    entity_id: Any,
    action: str,
    changes: list[dict] | None = None,
    reason: str | None = None,
) -> None:
    conn.execute(insert(audit_event).values(
        occurred_at=utcnow(),
        actor=actor,
        entity_type=entity_type,
        entity_id=str(entity_id),
        action=action,
        changes=json.dumps(changes, default=str) if changes else None,
        reason=reason,
        correlation_id=correlation_id.get(),
        client_ip=client_ip.get(),
        user_agent=user_agent.get(),
        acted_by=(acting.get() or {}).get("by"),
    ))
    if entity_type in live.WORK_ENTITIES:
        live.changed(conn, entity_type)          # open screens reload once this commits
    if entity_type == "risk":
        # Same transaction: followers, assignees and @mentions hear about it.
        from app.services import inbox
        inbox.on_risk_event(conn, risk_id=entity_id, actor=actor, action=action, changes=changes, reason=reason)


def history(conn: Connection, entity_type: str, entity_id: Any, limit: int = 500) -> list[dict]:
    rows = conn.execute(
        select(audit_event)
        .where(audit_event.c.entity_type == entity_type, audit_event.c.entity_id == str(entity_id))
        .order_by(audit_event.c.occurred_at.desc(), audit_event.c.id.desc())
        .limit(limit)
    ).mappings()
    out = []
    for r in rows:
        out.append({
            "id": r["id"],
            "at": r["occurred_at"].isoformat() + "Z",
            "actor": r["actor"],
            "acted_by": r.get("acted_by"),
            "action": r["action"],
            "changes": json.loads(r["changes"]) if r["changes"] else [],
            "reason": r["reason"],
            "correlation_id": r["correlation_id"],
        })
    return out
