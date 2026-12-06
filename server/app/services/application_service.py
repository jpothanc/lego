"""Application (SWCI) registry and Application 360."""
from __future__ import annotations

import json
import re

from sqlalchemy import and_, case, func, insert, or_, select, true, update
from sqlalchemy.exc import IntegrityError

from app.core.context import today, utcnow
from app.core.errors import Conflict, NotFound, ValidationFailed, field_error
from app.core.settings import Settings
from app.db.engine import Database
from app.db.tables import application, risk, risk_application
from app.domain.fields import validate_attributes
from app.security.principal import Principal
from app.services import audit, crews, streams
from app.services.analytics import Analytics
from app.services.meta_service import load_lookups
from app.services.risk_query import RiskFilters, build_conditions, scope_condition, where_or_true

CORE = ("swci", "name", "description", "owner", "engineering_team", "business_area", "region",
        "criticality", "lifecycle", "stream_id")      # crew / crew_id: services/crews.py
SWCI_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,59}$")
SORTS = {"swci": application.c.swci, "name": application.c.name, "owner": application.c.owner,
         "region": application.c.region, "business_area": application.c.business_area}


def _row(r) -> dict:
    d = dict(r)
    d["attributes"] = json.loads(d.get("attributes") or "{}")
    for k in ("created_at", "updated_at"):
        if d.get(k):
            d[k] = d[k].isoformat() + "Z"
    return d


class ApplicationService:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings
        self.analytics = Analytics(db, settings)

    def list(self, p: Principal, *, q: str | None = None, region: str | None = None,
             business_area: str | None = None, owner: str | None = None, stream: str | None = None,
             sort: str = "-open", page: int = 1, page_size: int = 100) -> dict:
        page = max(1, page)
        page_size = max(1, min(500, page_size))
        with self.db.read() as conn:
            lk = load_lookups(conn)
            t0 = today()
            open_codes = lk.open_statuses or ["__none__"]
            is_open = risk.c.status_code.in_(open_codes)
            top = [s["code"] for s in lk.severities[:2]]
            sc = scope_condition(p)
            join_cond = and_(risk.c.id == risk_application.c.risk_id, *( [sc] if sc is not None else []))
            stats = (
                select(risk_application.c.application_id.label("aid"),
                       func.sum(case((is_open, 1), else_=0)).label("open"),
                       func.sum(case((and_(is_open, risk.c.due_date < t0), 1), else_=0)).label("overdue"),
                       func.sum(case((and_(is_open, risk.c.severity_code.in_(top or ["__none__"])), 1), else_=0)).label("high"),
                       func.count().label("total"))
                .select_from(risk_application.join(risk, join_cond))
                .group_by(risk_application.c.application_id)
            ).subquery()
            conds = []
            if q:
                conds.append(or_(application.c.swci.contains(q, autoescape=True),
                                 application.c.name.contains(q, autoescape=True),
                                 application.c.owner.contains(q, autoescape=True),
                                 application.c.engineering_team.contains(q, autoescape=True)))
            if region:
                conds.append(application.c.region == region)
            if business_area:
                conds.append(application.c.business_area == business_area)
            if owner:
                conds.append(application.c.owner == owner)
            if stream == "none":
                conds.append(application.c.stream_id.is_(None))
            elif stream and stream.isdigit():
                conds.append(application.c.stream_id == int(stream))
            own = streams.profiles(p)
            if own is not None:
                conds.append(own)
            where = and_(true(), *conds)
            total = conn.execute(select(func.count()).select_from(application).where(where)).scalar()
            desc = sort.startswith("-")
            key = sort.lstrip("-")
            open_col = func.coalesce(stats.c.open, 0)
            sortable = dict(SORTS, open=open_col, overdue=func.coalesce(stats.c.overdue, 0))
            col = sortable.get(key)
            if col is None:
                raise ValidationFailed("Cannot sort by '%s'." % key, [field_error("sort", "unknown column")])
            rows = conn.execute(
                select(application, open_col.label("open_risks"),
                       func.coalesce(stats.c.overdue, 0).label("overdue_risks"),
                       func.coalesce(stats.c.high, 0).label("high_risks"),
                       func.coalesce(stats.c.total, 0).label("total_risks"))
                .select_from(application.outerjoin(stats, stats.c.aid == application.c.id))
                .where(where).order_by(col.desc() if desc else col, application.c.id)
                .offset((page - 1) * page_size).limit(page_size)).mappings()
            items = []
            for r in rows:
                d = _row(r)
                for k in ("open_risks", "overdue_risks", "high_risks", "total_risks"):
                    d[k] = int(d[k] or 0)
                items.append(d)
            facets = {
                "regions": sorted({r[0] for r in conn.execute(select(application.c.region).where(*([] if own is None else [own])).distinct()) if r[0]}),
                "business_areas": sorted({r[0] for r in conn.execute(select(application.c.business_area).where(*([] if own is None else [own])).distinct()) if r[0]}),
            }
            return {"items": items, "total": total, "page": page, "page_size": page_size, "facets": facets}

    def get(self, p: Principal, app_id: int) -> dict:
        with self.db.read() as conn:
            r = conn.execute(select(application).where(application.c.id == app_id)).mappings().first()
            if not r or not streams.sees_app(conn, p, app_id):
                raise NotFound("Application %s not found." % app_id)
            d = _row(r)
            d["can_edit"] = p.can("application.write")
            return d

    def overview(self, p: Principal, app_id: int) -> dict:
        """Application 360: profile + scoped risk summary + recent closures."""
        app = self.get(p, app_id)
        f = RiskFilters(application_id=[app_id])
        summary = self.analytics.summary(p, f, include_apps=False)
        with self.db.read() as conn:
            lk = load_lookups(conn)
            where = where_or_true(build_conditions(self.db, lk, f, p))
            recent = conn.execute(
                select(risk.c.id, risk.c.risk_key, risk.c.title, risk.c.severity_code, risk.c.status_code,
                       risk.c.closed_at, risk.c.updated_by)
                .where(where, risk.c.closed_at.isnot(None))
                .order_by(risk.c.closed_at.desc()).limit(8)).mappings()
            recently_closed = [{**dict(x), "closed_at": x["closed_at"].isoformat() + "Z"} for x in recent]
            owners = conn.execute(
                select(risk.c.remediation_owner, func.count())
                .where(where, risk.c.status_code.in_(lk.open_statuses or ["__none__"]))
                .group_by(risk.c.remediation_owner).order_by(func.count().desc())).all()
            risk_owners = conn.execute(
                select(risk.c.risk_owner, func.count())
                .where(where, risk.c.status_code.in_(lk.open_statuses or ["__none__"]))
                .group_by(risk.c.risk_owner).order_by(func.count().desc())).all()
        return {
            "application": app,
            "summary": summary,
            "recently_closed": recently_closed,
            "remediation_owners": [{"owner": o or None, "open": int(n)} for o, n in owners],
            "risk_owners": [{"owner": o or None, "open": int(n)} for o, n in risk_owners],
        }

    # ── writes ───────────────────────────────────────────────────────

    def _clean(self, payload: dict, creating: bool, lk=None) -> tuple[dict, list]:
        vals, errs = {}, []
        for k in CORE:
            if k in payload:
                v = payload[k]
                vals[k] = v.strip() if isinstance(v, str) else v
                if vals[k] == "":
                    vals[k] = None
        if creating or "swci" in vals:
            if not SWCI_RE.match(vals.get("swci") or ""):
                errs.append(field_error("swci", "SWCI is required (letters, digits, . _ -)"))
        if creating or "name" in vals:
            if not vals.get("name"):
                errs.append(field_error("name", "Name is required"))
        if "lifecycle" in vals and vals["lifecycle"] is None:
            vals["lifecycle"] = "active"
        if vals.get("stream_id") is not None:
            try:
                sid = int(vals["stream_id"])
            except (TypeError, ValueError):
                sid = None
            st = lk.team(sid) if (lk is not None and sid is not None) else None
            if not st or not st["active"]:
                errs.append(field_error("stream_id", "Choose an active stream"))
            else:
                vals["stream_id"] = sid
        # Values governed by admin-managed lists: strict lists must match.
        if lk is not None:
            from app.db.value_lists import LIST_COLUMNS
            for list_key, col in LIST_COLUMNS.items():
                lst = lk.lists.get(list_key)
                v = vals.get(col)
                if lst and lst["strict"] and v and v not in lk.list_values(list_key):
                    errs.append(field_error(col, "'%s' is not in the %s list" % (v, lst["label"])))
        return vals, errs

    def create(self, p: Principal, payload: dict) -> dict:
        p.require("application.write")
        with self.db.begin() as conn:
            lk = load_lookups(conn)
            vals, errs = self._clean(payload, True, lk)
            try:
                attrs = validate_attributes(lk.fields_for("application"), payload.get("attributes"), apply_defaults=True)
            except ValidationFailed as exc:
                errs += exc.details
                attrs = {}
            if errs:
                raise ValidationFailed("Please fix the highlighted fields.", errs)
            if conn.execute(select(application.c.id).where(application.c.swci == vals["swci"])).first():
                raise Conflict("SWCI '%s' is already registered." % vals["swci"])
            vals.update(crews.values(conn, vals.get("stream_id"), payload))
            now = utcnow()
            vals.update(attributes=json.dumps(attrs), created_at=now, created_by=p.user_id,
                        updated_at=now, updated_by=p.user_id, version=1)
            vals.setdefault("lifecycle", "active")
            aid = conn.execute(insert(application).values(**vals)).inserted_primary_key[0]
            audit.write(conn, actor=p.user_id, entity_type="application", entity_id=aid, action="created",
                        changes=[{"field": k, "old": None, "new": v} for k, v in vals.items()
                                 if (k in CORE or k == "crew") and v is not None])
        return self.get(p, aid)

    def update(self, p: Principal, app_id: int, payload: dict) -> dict:
        p.require("application.write")
        if payload.get("version") is None:
            raise ValidationFailed("version is required for updates.", [field_error("version", "is required")])
        with self.db.begin() as conn:
            lk = load_lookups(conn)
            cur = conn.execute(select(application).where(application.c.id == app_id)).mappings().first()
            if not cur:
                raise NotFound("Application %s not found." % app_id)
            vals, errs = self._clean(payload, False, lk)
            cur_attrs = json.loads(cur["attributes"] or "{}")
            new_attrs = cur_attrs
            if "attributes" in payload:
                try:
                    new_attrs = validate_attributes(lk.fields_for("application"), payload["attributes"],
                                                    existing=cur_attrs, partial=True)
                except ValidationFailed as exc:
                    errs += exc.details
            if errs:
                raise ValidationFailed("Please fix the highlighted fields.", errs)
            vals.update(crews.values(conn, vals["stream_id"] if "stream_id" in vals else cur["stream_id"], payload, dict(cur)))
            changes = audit.diff(dict(cur), vals, [k for k in vals if k != "crew_id"])
            for k in sorted(set(cur_attrs) | set(new_attrs)):
                if cur_attrs.get(k) != new_attrs.get(k):
                    changes.append({"field": "attributes." + k, "old": cur_attrs.get(k), "new": new_attrs.get(k)})
            if changes:
                vals.update(attributes=json.dumps(new_attrs), updated_at=utcnow(), updated_by=p.user_id,
                            version=cur["version"] + 1)
                try:
                    res = conn.execute(update(application).where(
                        application.c.id == app_id, application.c.version == int(payload["version"])).values(**vals))
                except IntegrityError:
                    raise Conflict("SWCI '%s' is already registered." % vals.get("swci"))
                if not res.rowcount:
                    raise Conflict("This application was changed by %s since you opened it. Reload and try again."
                                   % cur["updated_by"])
                audit.write(conn, actor=p.user_id, entity_type="application", entity_id=app_id,
                            action="owner_changed" if [c["field"] for c in changes] == ["owner"] else "updated",
                            changes=changes, reason=(payload.get("reason") or None))
        return self.get(p, app_id)

    def assign_stream(self, p: Principal, app_ids: list[int], stream_id: int | None, move_risks: str = "unassigned") -> dict:
        """Put applications in a stream. ``move_risks``: "unassigned" moves their
        risks that have no stream yet, "all" moves every risk primarily on them,
        "none" leaves risks alone."""
        p.require("application.write")
        ids = list(dict.fromkeys(int(i) for i in app_ids or []))[:1000]
        if not ids:
            raise ValidationFailed("Pick at least one application.", [field_error("application_ids", "is empty")])
        if move_risks not in ("unassigned", "all", "none"):
            raise ValidationFailed("Invalid option.", [field_error("move_risks", "unassigned, all or none")])
        with self.db.begin() as conn:
            lk = load_lookups(conn)
            if stream_id is not None and not (lk.team(stream_id) or {}).get("active"):
                raise ValidationFailed("Choose an active stream.", [field_error("stream_id", "unknown or inactive")])
            now, moved = utcnow(), 0
            for chunk in (ids[i:i + 500] for i in range(0, len(ids), 500)):
                cur = conn.execute(select(application.c.id, application.c.stream_id).where(application.c.id.in_(chunk))).all()
                for aid, old in cur:
                    if old == stream_id:
                        continue
                    conn.execute(update(application).where(application.c.id == aid).values(
                        stream_id=stream_id, updated_at=now, updated_by=p.user_id, version=application.c.version + 1))
                    audit.write(conn, actor=p.user_id, entity_type="application", entity_id=aid, action="updated",
                                changes=[{"field": "stream_id", "old": old, "new": stream_id}], reason="Assigned to stream")
                crews.follow_stream(conn, p.user_id, chunk, stream_id)
                if move_risks != "none" and stream_id is not None:
                    q = select(risk.c.id, risk.c.assigned_team_id).select_from(
                        risk.join(risk_application, and_(risk_application.c.risk_id == risk.c.id,
                                                         risk_application.c.is_primary == True))).where(  # noqa: E712
                        risk_application.c.application_id.in_(chunk), risk.c.archived_at.is_(None))
                    if move_risks == "unassigned":
                        q = q.where(risk.c.assigned_team_id.is_(None))
                    for rid, old_team in conn.execute(q).all():
                        if old_team == stream_id:
                            continue
                        conn.execute(update(risk).where(risk.c.id == rid).values(
                            assigned_team_id=stream_id, updated_at=now, updated_by=p.user_id, version=risk.c.version + 1))
                        audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=rid, action="updated",
                                    changes=[{"field": "assigned_team_id", "old": old_team, "new": stream_id}],
                                    reason="Application moved to stream")
                        moved += 1
            return {"applications": len(ids), "risks_moved": moved}

    def history(self, p: Principal, app_id: int) -> list[dict]:
        self.get(p, app_id)
        with self.db.read() as conn:
            return audit.history(conn, "application", app_id)

