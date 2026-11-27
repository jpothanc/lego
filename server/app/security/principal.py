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

    def can(self, perm: str) -> bool:
        return perm in self.permissions

    def require(self, perm: str) -> None:
        if perm not in self.permissions:
            raise Forbidden("You do not have permission to do this (%s)." % perm, {"permission": perm})

    @property
    def sees_all_risks(self) -> bool:
        return self.can("risk.read_all")
