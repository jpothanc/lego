"""Streams are walls: what each person may see. Everything that lists or opens data asks here.

Admins ("see all streams") see everything, or one stream while they have it
selected. Everyone else sees only the streams they are a member of, whatever
their access level; a SWCI lead only their SWCIs. The Crew access level works as risk
team, and only on the SWCIs of the crews they belong to. An initiative belongs to one
stream, or (no stream) is shared: everyone sees it, but only their streams' rows.
"""
from __future__ import annotations

from sqlalchemy import and_, func, or_, select, union

from app.db.tables import app_user, application, application_access, crew, crew_member, initiative, initiative_item, swci_lead, team, team_member
from app.security.principal import Principal

LEADS = ("stream_lead", "risk_lead")


def everything(p: Principal) -> bool:
    return p.stream is None and (p.sees_all_risks or p.can("admin.meta"))


def mine(p: Principal):
    """Ids of the streams the caller works in: the selected one, or all they are a member of."""
    if p.stream is not None and (p.can("risk.read_all") or p.can("admin.meta")):
        return select(team.c.id).where(team.c.id == p.stream)
    q = _seats(p)
    if p.stream is None:
        return q
    if not p.is_crew:
        return q.where(team_member.c.team_id == p.stream)
    s = q.subquery()
    return select(s.c.team_id).where(s.c.team_id == p.stream)


def _seats(p: Principal):
    """The streams someone is a member of; for the Crew access level, also their crews' streams."""
    uid = p.user_id.lower()
    q = select(team_member.c.team_id).where(team_member.c.user_id == uid)
    if not p.is_crew:
        return q
    via = select(crew.c.stream_id.label("team_id")).select_from(crew_member.join(crew, crew.c.id == crew_member.c.crew_id)).where(
        crew_member.c.user_id == uid, crew.c.active == True)  # noqa: E712
    u = union(q, via).subquery()
    return select(u.c.team_id)


def ids(conn, p: Principal) -> set[int]:
    return {r[0] for r in conn.execute(mine(p))}


def led(conn, p: Principal) -> set[int]:
    """Active streams the caller leads."""
    q = select(team_member.c.team_id).select_from(team_member.join(team, team.c.id == team_member.c.team_id)).where(
        team_member.c.user_id == p.user_id.lower(), team.c.active == True, team_member.c.role.in_(LEADS))  # noqa: E712
    return {r[0] for r in conn.execute(q if p.stream is None else q.where(team.c.id == p.stream))}


def administered(conn, p: Principal) -> set[int]:
    """Active streams the caller is stream admin of: Users & access for those streams' people."""
    return {r[0] for r in conn.execute(select(team_member.c.team_id).select_from(team_member.join(team, team.c.id == team_member.c.team_id)).where(
        team_member.c.user_id == p.user_id.lower(), team.c.active == True, team_member.c.stream_admin == True))}  # noqa: E712


def _my_apps(p: Principal):
    return select(swci_lead.c.application_id).where(swci_lead.c.user_id == p.user_id.lower())


def my_crews(p: Principal):
    """Active crews the caller belongs to."""
    return select(crew.c.id).select_from(crew_member.join(crew, crew.c.id == crew_member.c.crew_id)).where(
        crew_member.c.user_id == p.user_id.lower(), crew.c.active == True)  # noqa: E712


def in_crew(conn, p: Principal, crew_id: int | None) -> bool:
    return bool(crew_id) and bool(conn.execute(select(crew_member.c.crew_id).where(
        crew_member.c.crew_id == crew_id, crew_member.c.user_id == p.user_id.lower())).first())


def apps(p: Principal):
    """Condition for the SWCIs whose work the caller may see; None = all."""
    if p.is_swci_lead:
        return application.c.id.in_(_my_apps(p))
    if everything(p):
        return None
    if p.is_crew:
        # Only the SWCIs of the crews they are in, not the rest of the stream.
        c = application.c.crew_id.in_(my_crews(p))
        return and_(c, application.c.stream_id == p.stream) if p.stream is not None else c
    c = application.c.stream_id.in_(mine(p))
    return c if p.stream is not None else or_(c, application.c.id.in_(_my_apps(p)))


def profiles(p: Principal):
    """The same for the application register, where owners and people given access see theirs too."""
    c = apps(p)
    if c is None or p.is_swci_lead or p.is_crew or p.stream is not None:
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
    """Who works in a stream: its members, and Crew-access people in its crews."""
    out = {r[0].lower() for r in conn.execute(select(team_member.c.user_id).where(team_member.c.team_id == stream_id))}
    return out | {r[0].lower() for r in conn.execute(select(crew_member.c.user_id).select_from(
        crew_member.join(crew, crew.c.id == crew_member.c.crew_id).join(app_user, func.lower(app_user.c.user_id) == crew_member.c.user_id)).where(
        crew.c.stream_id == stream_id, crew.c.active == True, app_user.c.role == "crew"))}  # noqa: E712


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
        q = q.where(team.c.id.in_(_seats(p)))
    return [{"id": i, "name": n, "color": c} for i, n, c in conn.execute(q)]
