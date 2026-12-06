"""Who is calling, and what they may do.

``UserService.resolve`` (app/services/user_service.py) turns a request into a
Principal: identity from the auth layer, role and permissions from Lego's own
Users & access data. Services only ever see the Principal.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.core.errors import Forbidden


@dataclass(frozen=True)
class Principal:
    user_id: str
    display_name: str
    roles: tuple[str, ...]
    permissions: frozenset[str] = field(default_factory=frozenset)
    stream: int | None = None       # the one stream they chose to look at (header switch); never widens what they may see
    can_act_as: tuple[str, ...] = ()    # every level they hold; ``roles`` is the one they act in now (security/roles.py)
    viewed_by: str | None = None        # an Admin looking at Lego as this person (read-only; services/user_service.py)

    def can(self, perm: str) -> bool:
        return perm in self.permissions

    def require(self, perm: str) -> None:
        if perm not in self.permissions:
            raise Forbidden("You do not have permission to do this (%s)." % perm, {"permission": perm})

    @property
    def restricted(self) -> bool:
        """SWCI lead: only the allow-list in api/deps. Risk team and Crew share the risk-lead view."""
        return "swci_lead" in self.roles

    @property
    def is_crew(self) -> bool:
        return "crew" in self.roles

    @property
    def is_risk_member(self) -> bool:
        """Risk team, or Crew (risk team in their crews' streams, with a crew view on top)."""
        return "risk_member" in self.roles or "crew" in self.roles

    @property
    def is_swci_lead(self) -> bool:
        return "swci_lead" in self.roles

    @property
    def sees_all_risks(self) -> bool:
        return self.can("risk.read_all") and self.stream is None
