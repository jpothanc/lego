"""Data for scoring / approvals / follows (migration 0013 and fresh seeds)."""
from __future__ import annotations

from sqlalchemy import insert, select, update

from app.core.context import utcnow
from app.db.tables import risk, risk_follow, status, status_transition
from app.db.value_lists import install_system_lists


def flag_acceptance_steps(conn) -> None:
    """Steps into a closed, non-validated status that need the accept
    permission (risk acceptance) get four-eyes approval and an expiry date."""
    accept_targets = [r[0] for r in conn.execute(select(status.c.code).where(status.c.code == "RISK_ACCEPTED"))]
    if accept_targets:
        conn.execute(update(status_transition).where(status_transition.c.to_status.in_(accept_targets))
                     .values(requires_approval=True, requires_expiry=True))
    deferred = [r[0] for r in conn.execute(select(status.c.code).where(status.c.code == "DEFERRED"))]
    if deferred:
        conn.execute(update(status_transition).where(status_transition.c.to_status.in_(deferred))
                     .values(requires_expiry=True))


def backfill_follows(conn) -> None:
    """Everyone already named on a risk follows it."""
    have = {(r[0], r[1]) for r in conn.execute(select(risk_follow.c.risk_id, risk_follow.c.user_id))}
    rows, now = [], utcnow()
    for rid, a, b, c in conn.execute(select(risk.c.id, risk.c.created_by, risk.c.risk_owner, risk.c.remediation_owner)):
        for u in {x.lower() for x in (a, b, c) if x and not x.startswith("system")}:
            if (rid, u) not in have:
                rows.append({"risk_id": rid, "user_id": u, "created_at": now})
                have.add((rid, u))
    for i in range(0, len(rows), 1000):
        conn.execute(insert(risk_follow), rows[i:i + 1000])


def upgrade_data(conn) -> None:
    install_system_lists(conn)      # adds the likelihood / impact scales
    flag_acceptance_steps(conn)
    backfill_follows(conn)
