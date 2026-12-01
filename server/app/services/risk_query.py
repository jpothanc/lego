"""One filter model for every risk read path: Explorer, export, dashboards and
Application 360 all build their WHERE clause here, so a filter means the same
thing on every screen. Row-level visibility (scope) is always ANDed in."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any, Mapping

from sqlalchemy import and_, exists, func, or_, select, true, union

from app.core.context import today
from app.core.errors import ValidationFailed, field_error
from app.db.engine import Database
from app.db.tables import (application, application_access, risk, risk_application, risk_approval, risk_initiative,
                           risk_tag, tag, team_member)
from app.security.principal import Principal
from app.services import streams
from app.services.meta_service import Lookups

LIST_KEYS = ("status", "severity", "category", "application_id", "tag", "initiative", "region", "business_area", "team",
             "likelihood", "impact", "residual_likelihood", "residual_impact")
INT_LIST_KEYS = ("application_id", "initiative", "likelihood", "impact", "residual_likelihood", "residual_impact")


@dataclass
class RiskFilters:
    q: str | None = None
    status: list[str] = field(default_factory=list)
    severity: list[str] = field(default_factory=list)
    category: list[str] = field(default_factory=list)
    application_id: list[int] = field(default_factory=list)
    tag: list[str] = field(default_factory=list)
    initiative: list[int] = field(default_factory=list)
    region: list[str] = field(default_factory=list)
    business_area: list[str] = field(default_factory=list)
    team: list[str] = field(default_factory=list)   # team ids, or 'none'
    owner: str | None = None             # risk OR remediation owner
    risk_owner: str | None = None
    remediation_owner: str | None = None
    open: bool | None = None
    overdue: bool | None = None
    due_within: int | None = None        # open + due in the next N days (not overdue)
    due_from: date | None = None
    due_to: date | None = None
    unassigned: bool | None = None       # no remediation owner
    mine: bool | None = None
    my_teams: bool | None = None          # assigned to a team I belong to
    closed_within: int | None = None     # closed in the last N days
    likelihood: list[int] = field(default_factory=list)
    impact: list[int] = field(default_factory=list)
    residual_likelihood: list[int] = field(default_factory=list)
    residual_impact: list[int] = field(default_factory=list)
    score_min: int | None = None          # inherent score at least N (1–25)
    residual_min: int | None = None
    unscored: bool | None = None          # no inherent score yet
    accepted_within: int | None = None    # acceptance/deferral ends in the next N days
    awaiting_approval: bool | None = None # has a pending approval request
    attrs: dict[str, list[str]] = field(default_factory=dict)

    def to_api(self) -> dict:
        out = {}
        for k, v in self.__dict__.items():
            if v in (None, [], {}):
                continue
            out[k] = v.isoformat() if isinstance(v, date) else v
        return out


def _bool(v: str | None) -> bool | None:
    if v is None or v == "":
        return None
    return v.lower() in ("1", "true", "yes", "y", "on")


def _split(values: list[str]) -> list[str]:
    out = []
    for v in values:
        out.extend(x.strip() for x in v.split(",") if x.strip())
    return out


def parse_filters(params: Mapping[str, Any], getlist=None) -> RiskFilters:
    """Build filters from query params. List params accept repeats and/or CSV.
    Custom field filters are ``attr.<key>=value``."""
    getlist = getlist or (lambda k: [params[k]] if k in params else [])
    f = RiskFilters()
    errs = []
    f.q = (params.get("q") or "").strip() or None
    for k in LIST_KEYS:
        vals = _split(getlist(k))
        if k in INT_LIST_KEYS:
            try:
                vals = [int(v) for v in vals]
            except ValueError:
                errs.append(field_error(k, "must be numbers"))
                vals = []
        setattr(f, k, vals)
    for k in ("owner", "risk_owner", "remediation_owner"):
        setattr(f, k, (params.get(k) or "").strip() or None)
    for k in ("open", "overdue", "unassigned", "mine", "my_teams", "unscored", "awaiting_approval"):
        setattr(f, k, _bool(params.get(k)))
    for k in ("due_within", "closed_within", "score_min", "residual_min", "accepted_within"):
        if params.get(k):
            try:
                setattr(f, k, max(0, int(params[k])))
            except ValueError:
                errs.append(field_error(k, "must be a whole number"))
    for k in ("due_from", "due_to"):
        if params.get(k):
            try:
                setattr(f, k, date.fromisoformat(params[k]))
            except ValueError:
                errs.append(field_error(k, "must be YYYY-MM-DD"))
    for k in params.keys():
        if k.startswith("attr."):
            f.attrs[k[5:]] = _split(getlist(k))
    if errs:
        raise ValidationFailed("Invalid filter.", errs)
    return f


def scope_condition(p: Principal):
    """Rows the principal may see. None = unrestricted (admins: "see all streams").

    Everyone else sees every risk in their streams (any stream role), plus the
    specific risks they are named on: raised it, risk owner, remediation owner,
    pending approver, or owner/grantee of a linked application.

    Written as ``id IN (UNION of index seeks)`` rather than an OR of EXISTS:
    SQL Server can't use indexes across the OR, which made scoped dashboards
    ~7x slower than admin ones at 60k risks."""
    if p.sees_all_risks:
        return None
    uid = p.user_id
    lid = uid.lower()
    if p.stream is not None:        # one stream selected: that one only
        return risk.c.assigned_team_id.in_(streams.mine(p))
    my_streams = streams.mine(p)
    visible = union(
        select(risk.c.id).where(risk.c.assigned_team_id.in_(my_streams)),
        select(risk.c.id).where(risk.c.risk_owner == uid),
        select(risk.c.id).where(risk.c.remediation_owner == uid),
        select(risk.c.id).where(risk.c.created_by == uid),
        select(risk_approval.c.risk_id).where(risk_approval.c.status == "pending", risk_approval.c.approver == lid),
        select(risk_application.c.risk_id).select_from(
            risk_application.join(application, application.c.id == risk_application.c.application_id))
        .where(application.c.owner == uid),
        select(risk_application.c.risk_id).select_from(
            risk_application.join(application_access,
                                  application_access.c.application_id == risk_application.c.application_id))
        .where(application_access.c.user_id == uid),
    )
    return risk.c.id.in_(visible)


def build_conditions(db: Database, lk: Lookups, f: RiskFilters, p: Principal) -> list:
    conds = []
    # Soft-deleted risks live in the admin archive only.
    conds.append(risk.c.archived_at.is_(None))
    sc = scope_condition(p)
    if sc is not None:
        conds.append(sc)
    t0 = today()
    open_codes = lk.open_statuses or ["__none__"]

    if f.q:
        q = f.q
        # One pre-lowered column (services/search_index.py) instead of seven
        # LIKEs + JSON parsing; SWCI / application name via a small IN-subquery.
        apps = select(application.c.id).where(or_(application.c.swci.contains(q, autoescape=True),
                                                   application.c.name.contains(q, autoescape=True)))
        conds.append(or_(
            risk.c.search_text.contains(q.lower(), autoescape=True),
            risk.c.id.in_(select(risk_application.c.risk_id).where(risk_application.c.application_id.in_(apps))),
        ))
    if f.status:
        conds.append(risk.c.status_code.in_(f.status))
    if f.severity:
        conds.append(risk.c.severity_code.in_(f.severity))
    if f.category:
        conds.append(risk.c.category_code.in_(f.category))
    if f.application_id:
        conds.append(exists(select(1).where(
            risk_application.c.risk_id == risk.c.id, risk_application.c.application_id.in_(f.application_id))))
    if f.region or f.business_area:
        app_conds = [risk_application.c.risk_id == risk.c.id]
        if f.region:
            app_conds.append(application.c.region.in_(f.region))
        if f.business_area:
            app_conds.append(application.c.business_area.in_(f.business_area))
        conds.append(exists(
            select(1).select_from(risk_application.join(application, application.c.id == risk_application.c.application_id))
            .where(*app_conds)))
    if f.tag:
        conds.append(exists(
            select(1).select_from(risk_tag.join(tag, tag.c.id == risk_tag.c.tag_id))
            .where(risk_tag.c.risk_id == risk.c.id, tag.c.code.in_(f.tag))))
    if f.initiative:
        conds.append(exists(select(1).where(
            risk_initiative.c.risk_id == risk.c.id, risk_initiative.c.initiative_id.in_(f.initiative))))
    if f.team:
        ids = [int(t) for t in f.team if str(t).isdigit()]
        tconds = [risk.c.assigned_team_id.in_(ids)] if ids else []
        if "none" in f.team:
            tconds.append(risk.c.assigned_team_id.is_(None))
        if tconds:
            conds.append(or_(*tconds))
    if f.my_teams:
        conds.append(risk.c.assigned_team_id.in_(
            select(team_member.c.team_id).where(func.lower(team_member.c.user_id) == p.user_id.lower())))
    if f.owner:
        conds.append(or_(risk.c.risk_owner == f.owner, risk.c.remediation_owner == f.owner))
    if f.risk_owner:
        conds.append(risk.c.risk_owner == f.risk_owner)
    if f.remediation_owner:
        conds.append(risk.c.remediation_owner == f.remediation_owner)
    if f.mine:
        conds.append(or_(risk.c.risk_owner == p.user_id, risk.c.remediation_owner == p.user_id))
    if f.open is True:
        conds.append(risk.c.status_code.in_(open_codes))
    elif f.open is False:
        conds.append(risk.c.status_code.notin_(open_codes))
    if f.overdue is True:
        conds.append(and_(risk.c.status_code.in_(open_codes), risk.c.due_date < t0))
    elif f.overdue is False:
        conds.append(or_(risk.c.status_code.notin_(open_codes), risk.c.due_date.is_(None), risk.c.due_date >= t0))
    if f.due_within is not None:
        conds.append(and_(risk.c.status_code.in_(open_codes), risk.c.due_date >= t0,
                          risk.c.due_date <= t0 + timedelta(days=f.due_within)))
    if f.due_from:
        conds.append(risk.c.due_date >= f.due_from)
    if f.due_to:
        conds.append(risk.c.due_date <= f.due_to)
    if f.unassigned is True:
        conds.append(or_(risk.c.remediation_owner.is_(None), risk.c.remediation_owner == ""))
    for col in ("likelihood", "impact", "residual_likelihood", "residual_impact"):
        vals = getattr(f, col)
        if vals:
            conds.append(getattr(risk.c, col).in_(vals))
    if f.score_min is not None:
        conds.append(risk.c.inherent_score >= f.score_min)
    if f.residual_min is not None:
        conds.append(risk.c.residual_score >= f.residual_min)
    if f.unscored is True:
        conds.append(risk.c.inherent_score.is_(None))
    elif f.unscored is False:
        conds.append(risk.c.inherent_score.isnot(None))
    if f.accepted_within is not None:
        conds.append(and_(risk.c.accepted_until.isnot(None),
                          risk.c.accepted_until <= t0 + timedelta(days=f.accepted_within)))
    if f.awaiting_approval is not None:
        pending = exists(select(1).where(risk_approval.c.risk_id == risk.c.id, risk_approval.c.status == "pending"))
        conds.append(pending if f.awaiting_approval else ~pending)
    if f.closed_within is not None:
        since = datetime.combine(t0 - timedelta(days=f.closed_within), time.min)
        conds.append(risk.c.closed_at >= since)

    errs = []
    for i, (key, values) in enumerate(f.attrs.items()):
        fd = lk.field("risk", key)
        if not fd or not fd.filterable:
            errs.append(field_error("attr." + key, "is not a filterable field"))
            continue
        if not values:
            continue
        if fd.data_type == "multiselect":
            conds.append(or_(*[
                db.json_array_contains("risk", "attributes", key, "av_%d_%d" % (i, j), v)
                for j, v in enumerate(values)]))
        elif fd.data_type == "boolean":
            want = values[0].lower() in ("1", "true", "yes")
            jv = db.json_value(risk.c.attributes, key)
            # JSON_VALUE returns 'true'/'false'; SQLite json_extract returns 1/0.
            if db.is_sqlite:
                conds.append(jv == (1 if want else 0))
            else:
                conds.append(jv == ("true" if want else "false"))
        else:
            conds.append(db.json_value(risk.c.attributes, key).in_(values))
    if errs:
        raise ValidationFailed("Invalid filter.", errs)
    return conds


def where_or_true(conds: list):
    return and_(true(), *conds)
