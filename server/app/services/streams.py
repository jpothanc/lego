"""Streams are walls: what each person may see. Everything that lists or opens data asks here.

Admins ("see all streams") see everything, or one stream while they have it
selected. Everyone else sees only the streams they are a member of, whatever
their access level; a SWCI lead only their SWCIs. An initiative belongs to one
stream, or (no stream) is shared: everyone sees it, but only their streams' rows.
"""
from __future__ import annotations

from sqlalchemy import func, or_, select

from app.db.tables import application, application_access, initiative, initiative_item, swci_lead, team, team_member
from app.security.principal import Principal

LEADS = ("stream_lead", "risk_lead")


def everything(p: Principal) -> bool:
    return p.stream is None and (p.sees_all_risks or p.can("admin.meta"))


def mine(p: Principal):
    """Ids of the streams the caller works in: the selected one, or all they are a member of."""
    if p.stream is not None and (p.can("risk.read_all") or p.can("admin.meta")):
        return select(team.c.id).where(team.c.id == p.stream)
    q = select(team_member.c.team_id).where(team_member.c.user_id == p.user_id.lower())
    return q if p.stream is None else q.where(team_member.c.team_id == p.stream)


def ids(conn, p: Principal) -> set[int]:
    return {r[0] for r in conn.execute(mine(p))}


def led(conn, p: Principal) -> set[int]:
    """Active streams the caller leads."""
    q = select(team_member.c.team_id).select_from(team_member.join(team, team.c.id == team_member.c.team_id)).where(
        team_member.c.user_id == p.user_id.lower(), team.c.active == True, team_member.c.role.in_(LEADS))  # noqa: E712
    return {r[0] for r in conn.execute(q if p.stream is None else q.where(team.c.id == p.stream))}


def _my_apps(p: Principal):
    return select(swci_lead.c.application_id).where(swci_lead.c.user_id == p.user_id.lower())


def apps(p: Principal):
    """Condition for the SWCIs whose work the caller may see; None = all."""
    if p.is_swci_lead:
        return application.c.id.in_(_my_apps(p))
    if everything(p):
        return None
    c = application.c.stream_id.in_(mine(p))
    return c if p.stream is not None else or_(c, application.c.id.in_(_my_apps(p)))


def profiles(p: Principal):
    """The same for the application register, where owners and people given access see theirs too."""
    c = apps(p)
    if c is None or p.is_swci_lead or p.stream is not None:
        return c
    return or_(c, application.c.owner == p.user_id, application.c.id.in_(
        select(application_access.c.application_id).where(application_access.c.user_id == p.user_id)))


def initiatives(p: Principal):
    """Condition for the initiatives the caller may see; None = all."""
    return None if everything(p) else or_(initiative.c.stream_id.is_(None), initiative.c.stream_id.in_(mine(p)))


def sees_initiative(conn, p: Principal, iid: int) -> bool:
    c = initiatives(p)
    return c is None or bool(conn.execute(select(initiative.c.id).where(initiative.c.id == iid, c)).first())


def sees_app(conn, p: Principal, app_id: int) -> bool:
    c = profiles(p)
    return c is None or bool(conn.execute(select(application.c.id).where(application.c.id == app_id, c)).first())


def sees_stream(conn, p: Principal, tid: int) -> bool:
    return everything(p) or tid in ids(conn, p)


def seated(conn, stream_id: int) -> set[str]:
    return {r[0].lower() for r in conn.execute(select(team_member.c.user_id).where(team_member.c.team_id == stream_id))}


def outside(conn, iid: int, streams: set[int]) -> int:
    """How many rows of the initiative belong to none of these streams."""
    q = select(func.coalesce(application.c.stream_id, initiative_item.c.stream_id), func.count()).select_from(
        initiative_item.outerjoin(application, application.c.id == initiative_item.c.application_id)).where(
        initiative_item.c.initiative_id == iid).group_by(application.c.stream_id, initiative_item.c.stream_id)
    return sum(int(n) for s, n in conn.execute(q) if s not in streams)


def choices(conn, p: Principal) -> list[dict]:
    """The streams the caller can switch between: every active one for admins, otherwise their own."""
    q = select(team.c.id, team.c.name, team.c.color).where(team.c.active == True).order_by(team.c.name)  # noqa: E712
    if not (p.can("risk.read_all") or p.can("admin.meta")):
        q = q.where(team.c.id.in_(select(team_member.c.team_id).where(team_member.c.user_id == p.user_id.lower())))
    return [{"id": i, "name": n, "color": c} for i, n, c in conn.execute(q)]
