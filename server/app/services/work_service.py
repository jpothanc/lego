"""My Work: one call that gathers everything waiting on the signed-in user."""
from __future__ import annotations

from app.security.principal import Principal
from app.services.risk_query import RiskFilters

SECTION_SIZE = 25


class WorkService:
    def __init__(self, db, risks, approvals_factory, inbox):
        self.db = db
        self.risks = risks
        self.approvals_factory = approvals_factory
        self.inbox = inbox

    def _risks(self, p: Principal, sort: str, **flt) -> dict:
        res = self.risks.list(p, RiskFilters(**flt), sort=sort, page_size=SECTION_SIZE)
        return {"items": res["items"], "total": res["total"]}

    def my_work(self, p: Principal) -> dict:
        approvals = self.approvals_factory()
        with self.db.read() as conn:
            awaiting = approvals.pending(conn, approver=p.user_id)
            requested = approvals.pending(conn, requested_by=p.user_id)
        return {
            "user": p.user_id,
            "overdue": self._risks(p, "due_date", mine=True, overdue=True),
            "due_soon": self._risks(p, "due_date", mine=True, due_within=14),
            "team_queue": self._risks(p, "-severity,due_date", my_teams=True, open=True, unassigned=True),
            "expiring": self._risks(p, "accepted_until", mine=True, accepted_within=30),
            "awaiting_my_approval": {"items": awaiting, "total": len(awaiting)},
            "my_requests": {"items": requested, "total": len(requested)},
            "inbox": self.inbox.list(p, limit=15),
        }
