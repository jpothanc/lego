"""Per-request context (correlation id) and clock."""
from __future__ import annotations

import contextvars
import uuid
from datetime import date, datetime, timezone

correlation_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("correlation_id", default=None)
# Who/where a change came from, recorded on every audit row.
client_ip: contextvars.ContextVar[str | None] = contextvars.ContextVar("client_ip", default=None)
user_agent: contextvars.ContextVar[str | None] = contextvars.ContextVar("user_agent", default=None)
# An Admin making changes as the person they view (View as, with "Make changes" on): {"by": admin user_id}. A holder,
# set per request by the middleware and filled by the access check, so it reaches the endpoint's worker thread too.
acting: contextvars.ContextVar[dict | None] = contextvars.ContextVar("acting", default=None)


def new_correlation_id() -> str:
    return uuid.uuid4().hex[:16]


def utcnow() -> datetime:
    """Naive UTC (stored as DATETIME2 without offset)."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def today() -> date:
    """Business calendar date (server local). Due dates are calendar dates, so
    'overdue' must flip at local midnight, not UTC midnight. Timestamps
    (created/updated/closed) stay in UTC."""
    return date.today()
