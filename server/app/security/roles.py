"""A person's access levels: one main level (app_user.role) plus extras (app_user.extra_roles).

Someone who is both Admin and Risk team holds two levels but acts in one at a time: the header
switch sends X-Act-As, and ``UserService.resolve`` honours it only for a level the person really
holds. Lists of people ("who is Risk team?", "who may approve?") count extras too, through
``has_role``.
"""
from __future__ import annotations

from sqlalchemy import or_

from app.db.tables import app_user
from app.security.permissions import ROLE_ADMIN, ROLE_RISK_MEMBER

# The levels that may sit on top of another one. SWCI lead and Crew are whole ways of working, never extras.
EXTRA_ROLES = (ROLE_ADMIN, ROLE_RISK_MEMBER)


def parse(value) -> list[str]:
    """The stored text ("admin,risk_member") as a list, keeping only known extras."""
    return [x for x in (s.strip() for s in (value or "").split(",")) if x in EXTRA_ROLES]


def store(main: str, extras) -> str | None:
    """What goes in the column: known extras other than the main level, in a fixed order; None when there are none."""
    want = set(extras or ()) - {main}
    return ",".join(r for r in EXTRA_ROLES if r in want) or None


def of(row) -> list[str]:
    """Every level a person holds, main first."""
    main = row["role"]
    extra = row.get("extra_roles") if hasattr(row, "get") else row["extra_roles"]
    return [main] + [r for r in parse(extra) if r != main]


def has_role(*roles):
    """SQL condition: holds any of these levels, as the main one or as an extra."""
    conds = [app_user.c.role.in_(roles)]
    # Extras are only admin / risk_member, and neither name contains the other, so LIKE is exact enough.
    conds += [app_user.c.extra_roles.like("%" + r + "%") for r in roles if r in EXTRA_ROLES]
    return or_(*conds)
