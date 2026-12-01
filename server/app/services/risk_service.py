"""Risk use-cases: explore, read, create, update, lifecycle, bulk, comments.

Every write runs in one transaction with its audit rows, checks permissions
and row visibility before touching data, and uses the row ``version`` for
optimistic concurrency.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from sqlalchemy import and_, case, delete, func, insert, or_, select, update
from sqlalchemy.engine import Connection

from app.core.context import today, utcnow
from app.core.errors import Conflict, Forbidden, InvalidTransition, NotFound, ValidationFailed, field_error
from app.core.settings import Settings
from app.db.engine import Database
from app.db.tables import (
    application, inbox_item, initiative, notification_delivery, risk, risk_application, risk_approval,
    risk_comment, risk_evidence, risk_follow, risk_initiative, risk_snapshot, risk_tag, severity, status, tag,
)
from app.domain.fields import validate_attributes
from app.security.principal import Principal
from app.services import audit, search_index
from app.services.meta_service import Lookups, load_lookups
from app.services.risk_query import RiskFilters, build_conditions, scope_condition, where_or_true

CORE_FIELDS = ("title", "description", "category_code", "severity_code", "risk_owner",
               "remediation_owner", "remediation_plan", "due_date", "source_ref", "assigned_team_id",
               "likelihood", "impact", "residual_likelihood", "residual_impact")
SCORE_INPUTS = ("likelihood", "impact", "residual_likelihood", "residual_impact")
SCORE_PAIRS = (("inherent_score", "likelihood", "impact"),
               ("residual_score", "residual_likelihood", "residual_impact"))
OWNER_FIELDS = ("risk_owner", "remediation_owner")
BULK_FIELDS = ("category_code", "severity_code", "risk_owner", "remediation_owner", "due_date", "assigned_team_id")
MAX_PAGE = 500


def _sort_columns():
    return {
        "risk_key": [risk.c.risk_key],
        "title": [risk.c.title],
        "severity": [severity.c.rank],
        "status": [status.c.sort_order],
        "category": [risk.c.category_code],
        "due_date": [case((risk.c.due_date.is_(None), 1), else_=0), risk.c.due_date],
        "updated_at": [risk.c.updated_at],
        "created_at": [risk.c.created_at],
        "closed_at": [risk.c.closed_at],
        "risk_owner": [risk.c.risk_owner],
        "remediation_owner": [risk.c.remediation_owner],
        "team": [risk.c.assigned_team_id],
        "inherent_score": [case((risk.c.inherent_score.is_(None), 0), else_=1), risk.c.inherent_score],
        "residual_score": [case((risk.c.residual_score.is_(None), 0), else_=1), risk.c.residual_score],
        "accepted_until": [case((risk.c.accepted_until.is_(None), 1), else_=0), risk.c.accepted_until],
    }


def parse_sort(sort: str | None) -> list:
    cols = _sort_columns()
    spec = sort or "-severity,due_date"
    order = []
    seen: set[str] = set()
    for part in [s.strip() for s in spec.split(",") if s.strip()]:
        desc = part.startswith("-")
        key = part.lstrip("-+")
        if key in seen:  # SQL Server rejects a column repeated in ORDER BY
            continue
        seen.add(key)
        if key not in cols:
            raise ValidationFailed("Cannot sort by '%s'." % key,
                                   [field_error("sort", "allowed: %s" % ", ".join(sorted(cols)))])
        for i, c in enumerate(cols[key]):
            # NULLS-LAST helpers never flip, so unset values stay at the bottom.
            if i == 0 and key in ("due_date", "accepted_until"):
                order.append(c)
            elif i == 0 and key in ("inherent_score", "residual_score"):
                order.append(c.desc())
            else:
                order.append(c.desc() if desc else c)
    order.append(risk.c.id.desc())
    return order


def _iso(v):
    return v.isoformat() if isinstance(v, date) else v


class RiskService:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings

    # ── reads ────────────────────────────────────────────────────────

    def _base_select(self):
        return (
            select(risk, severity.c.rank.label("severity_rank"))
            .select_from(
                risk.join(severity, severity.c.code == risk.c.severity_code)
                .join(status, status.c.code == risk.c.status_code))
        )

    def _decorate(self, conn: Connection, lk: Lookups, rows: list[dict]) -> list[dict]:
        if not rows:
            return []
        ids = [r["id"] for r in rows]
        apps: dict[int, list] = {i: [] for i in ids}
        for chunk_start in range(0, len(ids), 1000):
            chunk = ids[chunk_start:chunk_start + 1000]
            for a in conn.execute(
                select(risk_application.c.risk_id, risk_application.c.is_primary,
                       application.c.id, application.c.swci, application.c.name, application.c.owner)
                .select_from(risk_application.join(application, application.c.id == risk_application.c.application_id))
                .where(risk_application.c.risk_id.in_(chunk))
                .order_by(risk_application.c.is_primary.desc(), application.c.swci)
            ).mappings():
                apps[a["risk_id"]].append({"id": a["id"], "swci": a["swci"], "name": a["name"],
                                           "owner": a["owner"], "is_primary": bool(a["is_primary"])})
        tags: dict[int, list] = {i: [] for i in ids}
        initiatives: dict[int, list] = {i: [] for i in ids}
        for chunk_start in range(0, len(ids), 1000):
            chunk = ids[chunk_start:chunk_start + 1000]
            for t in conn.execute(
                select(risk_tag.c.risk_id, tag.c.code)
                .select_from(risk_tag.join(tag, tag.c.id == risk_tag.c.tag_id))
                .where(risk_tag.c.risk_id.in_(chunk)).order_by(tag.c.label)
            ):
                tags[t[0]].append(t[1])
            for ini in conn.execute(
                select(risk_initiative.c.risk_id, initiative.c.id, initiative.c.code, initiative.c.name,
                       initiative.c.color, initiative.c.priority, initiative.c.target_date)
                .select_from(risk_initiative.join(initiative, initiative.c.id == risk_initiative.c.initiative_id))
                .where(risk_initiative.c.risk_id.in_(chunk))
                .order_by(initiative.c.priority, initiative.c.name)
            ).mappings():
                initiatives[ini["risk_id"]].append({
                    "id": ini["id"], "code": ini["code"], "name": ini["name"], "color": ini["color"],
                    "priority": int(ini["priority"] or 2),
                    "target_date": ini["target_date"].isoformat() if ini["target_date"] else None,
                })
        open_codes = set(lk.open_statuses)
        t0 = today()
        out = []
        for r in rows:
            d = {k: _iso(r[k]) for k in r.keys() if k not in ("attributes",)}
            for k in ("created_at", "updated_at", "closed_at", "archived_at"):
                if r.get(k):
                    d[k] = r[k].isoformat() + "Z"
            d["attributes"] = json.loads(r["attributes"] or "{}")
            d["applications"] = apps.get(r["id"], [])
            d["tags"] = tags.get(r["id"], [])
            d["initiatives"] = initiatives.get(r["id"], [])
            t = lk.team(r.get("assigned_team_id"))
            d["team"] = {"id": t["id"], "code": t["code"], "name": t["name"], "color": t["color"]} if t else None
            is_open = r["status_code"] in open_codes
            d["is_open"] = is_open
            due = r["due_date"]
            d["days_to_due"] = (due - t0).days if (due and is_open) else None
            d["is_overdue"] = bool(due and is_open and due < t0)
            out.append(d)
        return out

    def list(self, p: Principal, f: RiskFilters, *, sort: str | None = None,
             page: int = 1, page_size: int = 50) -> dict:
        page = max(1, page)
        page_size = max(1, min(MAX_PAGE, page_size))
        with self.db.read() as conn:
            lk = load_lookups(conn)
            where = where_or_true(build_conditions(self.db, lk, f, p))
            total = conn.execute(select(func.count()).select_from(risk).where(where)).scalar()
            stmt = (self._base_select().where(where).order_by(*parse_sort(sort))
                    .offset((page - 1) * page_size).limit(page_size))
            rows = [dict(r) for r in conn.execute(stmt).mappings()]
            return {"items": self._decorate(conn, lk, rows), "total": total,
                    "page": page, "page_size": page_size, "filters": f.to_api()}

    def iter_all(self, p: Principal, f: RiskFilters, sort: str | None = None, cap: int = 50000) -> list[dict]:
        with self.db.read() as conn:
            lk = load_lookups(conn)
            where = where_or_true(build_conditions(self.db, lk, f, p))
            rows = [dict(r) for r in conn.execute(
                self._base_select().where(where).order_by(*parse_sort(sort)).limit(cap)).mappings()]
            return self._decorate(conn, lk, rows)

    def _load_visible(self, conn: Connection, p: Principal, risk_id: int, *, include_archived: bool = False) -> dict:
        stmt = self._base_select().where(risk.c.id == risk_id)
        if not include_archived:
            stmt = stmt.where(risk.c.archived_at.is_(None))
        sc = scope_condition(p)
        if sc is not None:
            stmt = stmt.where(sc)
        row = conn.execute(stmt).mappings().first()
        if not row:
            raise NotFound("Risk %s not found or not visible to you." % risk_id)
        return dict(row)

    def get(self, p: Principal, risk_id: int) -> dict:
        with self.db.read() as conn:
            lk = load_lookups(conn)
            row = self._load_visible(conn, p, risk_id)
            d = self._decorate(conn, lk, [row])[0]
            d["allowed_transitions"] = self._allowed_transitions(lk, p, row["status_code"])
            d["can_edit"] = p.can("risk.update")
            d["can_archive"] = p.can("risk.archive") or p.can("risk.update")
            d["pending_approval"] = self._pending_for(conn, p, risk_id)
            return d

    def _pending_for(self, conn: Connection, p: Principal, risk_id: int) -> dict | None:
        r = conn.execute(select(risk_approval).where(risk_approval.c.risk_id == risk_id,
                                                     risk_approval.c.status == "pending")).mappings().first()
        if not r:
            return None
        me = p.user_id.lower()
        return {"id": r["id"], "from_status": r["from_status"], "to_status": r["to_status"],
                "requested_by": r["requested_by"], "requested_at": r["requested_at"].isoformat() + "Z",
                "approver": r["approver"], "reason": r["reason"], "evidence": r["evidence"],
                "expires_on": r["expires_on"].isoformat() if r["expires_on"] else None,
                "can_decide": r["requested_by"].lower() != me and (r["approver"].lower() == me or p.can("admin.meta")),
                "can_cancel": r["requested_by"].lower() == me or p.can("admin.meta")}

    def get_by_key(self, p: Principal, key: str) -> dict:
        with self.db.read() as conn:
            row = conn.execute(select(risk.c.id).where(
                func.upper(risk.c.risk_key) == key.strip().upper(),
                risk.c.archived_at.is_(None))).first()
        if not row:
            raise NotFound("No risk %s." % key)
        return self.get(p, row[0])   # applies visibility

    def _allowed_transitions(self, lk: Lookups, p: Principal, code: str) -> list[dict]:
        if not p.can("risk.transition"):
            return []
        out = []
        for t in lk.transitions_from(code):
            # Four-eyes steps: anyone may propose; the approver needs the permission.
            if t["permission"] and not p.can(t["permission"]) and not t.get("requires_approval"):
                continue
            to = lk.status(t["to_status"])
            if not to or not to["active"]:
                continue
            out.append({"to_status": t["to_status"], "label": t["label"] or to["label"],
                        "requires_reason": t["requires_reason"], "requires_evidence": t["requires_evidence"],
                        "requires_approval": bool(t.get("requires_approval")),
                        "requires_expiry": bool(t.get("requires_expiry")),
                        "color": to["color"]})
        return out

    # ── validation helpers ───────────────────────────────────────────

    def _clean_core(self, lk: Lookups, payload: dict, *, creating: bool) -> tuple[dict, list]:
        errs = []
        vals: dict[str, Any] = {}
        for k in CORE_FIELDS:
            if k not in payload:
                continue
            v = payload[k]
            if isinstance(v, str):
                v = v.strip()
                if v == "" and k != "title":
                    v = None
            vals[k] = v
        if creating or "title" in vals:
            t = vals.get("title") or ""
            if not t:
                errs.append(field_error("title", "Title is required"))
            elif len(t) > 300:
                errs.append(field_error("title", "Title must be at most 300 characters"))
        active_cat = {c["code"] for c in lk.categories if c["active"]}
        active_sev = {s["code"] for s in lk.severities if s["active"]}
        if creating or "category_code" in vals:
            if vals.get("category_code") not in active_cat:
                errs.append(field_error("category_code", "Choose an active category"))
        if creating or "severity_code" in vals:
            if vals.get("severity_code") not in active_sev:
                errs.append(field_error("severity_code", "Choose an active severity"))
        if vals.get("due_date"):
            try:
                vals["due_date"] = date.fromisoformat(str(vals["due_date"])[:10])
            except ValueError:
                errs.append(field_error("due_date", "Due date must be YYYY-MM-DD"))
        for k in OWNER_FIELDS:
            if vals.get(k) and len(vals[k]) > 128:
                errs.append(field_error(k, "must be at most 128 characters"))
        if vals.get("assigned_team_id") is not None:
            try:
                tid = int(vals["assigned_team_id"])
            except (TypeError, ValueError):
                tid = None
            t = lk.team(tid) if tid is not None else None
            if not t or not t["active"]:
                errs.append(field_error("assigned_team_id", "Choose an active team"))
            else:
                vals["assigned_team_id"] = tid
        for k in SCORE_INPUTS:
            if vals.get(k) is None:
                continue
            try:
                n = vals[k] if isinstance(vals[k], int) else int(str(vals[k]).strip()[:1])
            except (TypeError, ValueError):
                n = 0
            if not 1 <= n <= 5:
                errs.append(field_error(k, "Choose 1–5"))
            else:
                vals[k] = n
        return vals, errs

    @staticmethod
    def _scores(merged: dict) -> dict:
        """Score = likelihood × impact (1–25); both inputs needed, else unscored."""
        out = {}
        for score, l_key, i_key in SCORE_PAIRS:
            l, i = merged.get(l_key), merged.get(i_key)
            out[score] = int(l) * int(i) if l and i else None
        return out

    def _check_apps(self, conn: Connection, ids: list) -> tuple[list[int], list]:
        try:
            ids = list(dict.fromkeys(int(i) for i in ids))
        except (TypeError, ValueError):
            return [], [field_error("application_ids", "must be numeric ids")]
        if not ids:
            return [], []
        found = {r[0] for r in conn.execute(select(application.c.id).where(application.c.id.in_(ids)))}
        missing = [i for i in ids if i not in found]
        if missing:
            return ids, [field_error("application_ids", "unknown application(s): %s" % missing)]
        return ids, []

    def _check_tags(self, lk: Lookups, codes: list) -> tuple[list[int], list]:
        by_code = {t["code"]: t for t in lk.tags}
        ids, bad = [], []
        for c in dict.fromkeys(codes or []):
            t = by_code.get(c)
            if not t or not t["active"]:
                bad.append(c)
            else:
                ids.append(t["id"])
        return ids, ([field_error("tags", "unknown or inactive tag(s): %s" % ", ".join(bad))] if bad else [])

    def _check_initiatives(self, lk: Lookups, ids_in: list) -> tuple[list[int], list]:
        by_id = {i["id"]: i for i in lk.initiatives}
        ids, bad = [], []
        for raw in dict.fromkeys(ids_in or []):
            try:
                iid = int(raw)
            except (TypeError, ValueError):
                bad.append(raw)
                continue
            ini = by_id.get(iid)
            if not ini or not ini["active"]:
                bad.append(iid)
            else:
                ids.append(iid)
        return ids, ([field_error("initiative_ids", "unknown or inactive initiative(s): %s" % ", ".join(map(str, bad)))]
                     if bad else [])

    def _set_links(self, conn: Connection, risk_id: int, app_ids: list[int] | None, tag_ids: list[int] | None,
                   initiative_ids: list[int] | None = None):
        if app_ids is not None:
            conn.execute(delete(risk_application).where(risk_application.c.risk_id == risk_id))
            if app_ids:
                conn.execute(insert(risk_application), [
                    {"risk_id": risk_id, "application_id": a, "is_primary": i == 0} for i, a in enumerate(app_ids)])
        if tag_ids is not None:
            conn.execute(delete(risk_tag).where(risk_tag.c.risk_id == risk_id))
            if tag_ids:
                conn.execute(insert(risk_tag), [{"risk_id": risk_id, "tag_id": t} for t in tag_ids])
        if initiative_ids is not None:
            conn.execute(delete(risk_initiative).where(risk_initiative.c.risk_id == risk_id))
            if initiative_ids:
                conn.execute(insert(risk_initiative),
                             [{"risk_id": risk_id, "initiative_id": i} for i in initiative_ids])

    def _links(self, conn: Connection, risk_id: int) -> tuple[list[int], list[str], list[int]]:
        apps = [r[0] for r in conn.execute(
            select(risk_application.c.application_id).where(risk_application.c.risk_id == risk_id)
            .order_by(risk_application.c.is_primary.desc(), risk_application.c.application_id))]
        tags = [r[0] for r in conn.execute(
            select(tag.c.code).select_from(risk_tag.join(tag, tag.c.id == risk_tag.c.tag_id))
            .where(risk_tag.c.risk_id == risk_id).order_by(tag.c.code))]
        inis = [r[0] for r in conn.execute(
            select(risk_initiative.c.initiative_id).where(risk_initiative.c.risk_id == risk_id)
            .order_by(risk_initiative.c.initiative_id))]
        return apps, tags, inis

    # ── create ───────────────────────────────────────────────────────

    def create(self, p: Principal, payload: dict) -> dict:
        p.require("risk.create")
        with self.db.begin() as conn:
            rid = self.create_on(conn, load_lookups(conn), p, payload)
        return self.get(p, rid)

    def create_on(self, conn: Connection, lk: Lookups, p: Principal, payload: dict, *, dry_run: bool = False) -> int | None:
        """Validate and (unless dry_run) insert on the caller's transaction.
        Shared by the API and bulk import so both apply identical rules."""
        vals, errs = self._clean_core(lk, payload, creating=True)
        app_ids, e2 = self._check_apps(conn, payload.get("application_ids") or [])
        tag_ids, e3 = self._check_tags(lk, payload.get("tags") or [])
        ini_ids, e4 = self._check_initiatives(lk, payload.get("initiative_ids") or [])
        errs += e2 + e3 + e4
        if not app_ids and not e2:
            errs.append(field_error("application_ids", "Link at least one application (SWCI)"))
        try:
            attrs = validate_attributes(lk.fields_for("risk"), payload.get("attributes"),
                                        category_code=vals.get("category_code"), apply_defaults=True)
        except ValidationFailed as exc:
            errs += exc.details
            attrs = {}
        if errs:
            raise ValidationFailed("Please fix the highlighted fields.", errs)
        if not p.sees_all_risks:
            self._require_app_write(conn, p, app_ids)
        if dry_run:
            return None
        if not vals.get("assigned_team_id"):
            # Route to the stream that owns the primary application.
            sid = conn.execute(select(application.c.stream_id).where(application.c.id == app_ids[0])).scalar()
            if sid and (lk.team(sid) or {}).get("active"):
                vals["assigned_team_id"] = sid
        if not vals.get("due_date"):
            sev = lk.severity(vals["severity_code"])
            if sev and sev.get("sla_days"):
                vals["due_date"] = today() + timedelta(days=int(sev["sla_days"]))
        vals.update(self._scores(vals))
        now = utcnow()
        vals.update(status_code=lk.initial_status, attributes=json.dumps(attrs),
                    created_at=now, created_by=p.user_id, updated_at=now, updated_by=p.user_id, version=1)
        rid = conn.execute(insert(risk).values(**vals)).inserted_primary_key[0]
        key = "RSK-%05d" % rid
        conn.execute(update(risk).where(risk.c.id == rid).values(risk_key=key))
        self._set_links(conn, rid, app_ids, tag_ids, ini_ids)
        search_index.refresh(conn, lk, [rid])
        snapshot = {k: _iso(vals.get(k)) for k in CORE_FIELDS + ("status_code", "inherent_score", "residual_score")}
        snapshot.update(applications=app_ids, tags=sorted(payload.get("tags") or []),
                        initiative_ids=ini_ids, attributes=attrs)
        audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=rid, action="created",
                    changes=[{"field": k, "old": None, "new": v} for k, v in snapshot.items() if v not in (None, [], {})])
        return rid

    def _require_app_write(self, conn: Connection, p: Principal, app_ids: list[int]) -> None:
        """Scoped users may only file risks against applications they own or were granted."""
        from app.db.tables import application_access
        owned = {r[0] for r in conn.execute(select(application.c.id).where(
            application.c.id.in_(app_ids), application.c.owner == p.user_id))}
        granted = {r[0] for r in conn.execute(select(application_access.c.application_id).where(
            application_access.c.application_id.in_(app_ids), application_access.c.user_id == p.user_id,
            application_access.c.access == "write"))}
        from app.db.tables import team_member
        in_stream = {r[0] for r in conn.execute(select(application.c.id).where(
            application.c.id.in_(app_ids), application.c.stream_id.in_(
                select(team_member.c.team_id).where(func.lower(team_member.c.user_id) == p.user_id.lower()))))}
        missing = [a for a in app_ids if a not in owned | granted | in_stream]
        if missing:
            raise Forbidden("You can only raise risks on your streams' applications, or ones you own or were granted.",
                            {"application_ids": missing})

    # ── update ───────────────────────────────────────────────────────

    def update(self, p: Principal, risk_id: int, payload: dict) -> dict:
        p.require("risk.update")
        if payload.get("version") is None:
            raise ValidationFailed("version is required for updates.", [field_error("version", "is required")])
        if "status_code" in payload:
            raise ValidationFailed("Change status through a lifecycle transition.",
                                   [field_error("status_code", "use POST /risks/{id}/transition")])
        with self.db.begin() as conn:
            lk = load_lookups(conn)
            self.update_on(conn, lk, p, risk_id, payload)
            return self._get_on(conn, lk, p, risk_id)

    def update_on(self, conn: Connection, lk: Lookups, p: Principal, risk_id: int, payload: dict,
                  *, dry_run: bool = False) -> list[dict]:
        """Validate and (unless dry_run) apply a partial update on the caller's
        transaction. Returns the field changes (empty = nothing to change)."""
        reason = (payload.get("reason") or "").strip() or None
        cur = self._load_visible(conn, p, risk_id)
        vals, errs = self._clean_core(lk, payload, creating=False)
        app_ids = tag_ids = ini_ids = None
        if "application_ids" in payload:
            app_ids, e = self._check_apps(conn, payload.get("application_ids") or [])
            errs += e
            if not app_ids and not e:
                errs.append(field_error("application_ids", "Link at least one application (SWCI)"))
        if "tags" in payload:
            tag_ids, e = self._check_tags(lk, payload.get("tags") or [])
            errs += e
        if "initiative_ids" in payload:
            ini_ids, e = self._check_initiatives(lk, payload.get("initiative_ids") or [])
            errs += e
        cur_attrs = json.loads(cur["attributes"] or "{}")
        new_attrs = cur_attrs
        cat = vals.get("category_code", cur["category_code"])
        if "attributes" in payload or "category_code" in vals:
            try:
                new_attrs = validate_attributes(lk.fields_for("risk"), payload.get("attributes") or {},
                                                category_code=cat, existing=cur_attrs, partial=True)
            except ValidationFailed as exc:
                errs += exc.details
        old_due, new_due = cur["due_date"], vals.get("due_date", cur["due_date"])
        extended = "due_date" in vals and old_due is not None and (new_due is None or new_due > old_due)
        if extended and self.settings.policy.require_reason_on_due_date_extension and not reason:
            errs.append(field_error("reason", "Give a reason for pushing the due date out"))
        if errs:
            raise ValidationFailed("Please fix the highlighted fields.", errs)
        if app_ids is not None and not p.sees_all_risks:
            self._require_app_write(conn, p, app_ids)

        if any(k in vals for k in SCORE_INPUTS):
            vals.update(self._scores({k: vals.get(k, cur.get(k)) for k in SCORE_INPUTS}))
        old_apps, old_tags, old_inis = self._links(conn, risk_id)
        changes = audit.diff(cur, vals, vals.keys())
        if new_attrs != cur_attrs:
            for k in sorted(set(cur_attrs) | set(new_attrs)):
                if cur_attrs.get(k) != new_attrs.get(k):
                    changes.append({"field": "attributes." + k, "old": cur_attrs.get(k), "new": new_attrs.get(k)})
        if app_ids is not None and app_ids != old_apps:
            changes.append({"field": "applications", "old": old_apps, "new": app_ids})
        new_tag_codes = sorted(payload.get("tags") or []) if tag_ids is not None else None
        if new_tag_codes is not None and new_tag_codes != old_tags:
            changes.append({"field": "tags", "old": old_tags, "new": new_tag_codes})
        if ini_ids is not None and ini_ids != old_inis:
            changes.append({"field": "initiatives", "old": old_inis, "new": ini_ids})
        if not changes or dry_run:
            return changes

        upd = dict(vals)
        upd.update(attributes=json.dumps(new_attrs), updated_at=utcnow(), updated_by=p.user_id,
                   version=cur["version"] + 1)
        self._cas_update(conn, risk_id, int(payload["version"]), upd)
        self._set_links(conn, risk_id, app_ids, tag_ids, ini_ids)
        search_index.refresh(conn, lk, [risk_id])
        self._audit_changes(conn, p, risk_id, changes, reason)
        return changes

    def _cas_update(self, conn: Connection, risk_id: int, expected: int, values: dict) -> None:
        res = conn.execute(update(risk).where(risk.c.id == risk_id, risk.c.version == expected).values(**values))
        if not res.rowcount:
            current = conn.execute(select(risk.c.version, risk.c.updated_by, risk.c.updated_at)
                                   .where(risk.c.id == risk_id)).mappings().first()
            raise Conflict("This risk was changed by %s since you opened it. Reload to see their changes."
                           % (current["updated_by"] if current else "someone else"),
                           {"current_version": current["version"] if current else None})

    def _audit_changes(self, conn, p: Principal, risk_id: int, changes: list[dict], reason: str | None):
        """Split one edit into typed events so history can be filtered by kind."""
        groups = {"due_date_changed": [], "owner_changed": [], "updated": []}
        for c in changes:
            if c["field"] == "due_date":
                groups["due_date_changed"].append(c)
            elif c["field"] in OWNER_FIELDS:
                groups["owner_changed"].append(c)
            else:
                groups["updated"].append(c)
        for action, ch in groups.items():
            if ch:
                audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=risk_id,
                            action=action, changes=ch, reason=reason)

    def _get_on(self, conn: Connection, lk: Lookups, p: Principal, risk_id: int) -> dict:
        row = self._load_visible(conn, p, risk_id)
        d = self._decorate(conn, lk, [row])[0]
        d["allowed_transitions"] = self._allowed_transitions(lk, p, row["status_code"])
        d["can_edit"] = p.can("risk.update")
        d["can_archive"] = p.can("risk.archive") or p.can("risk.update")
        d["pending_approval"] = self._pending_for(conn, p, risk_id)
        return d

    # ── lifecycle ────────────────────────────────────────────────────

    @property
    def approvals(self):
        from app.services.approval_service import ApprovalService
        return ApprovalService(self.db, self.settings, self)

    def _execute_transition(self, conn: Connection, lk: Lookups, actor: str, cur: dict, to: str, *,
                            reason: str | None, evidence: str | None, link_items, extra: dict | None = None,
                            audit_extra: list | None = None, action: str = "status_changed",
                            expected_version: int | None = None) -> None:
        """Apply a validated status change on the caller's transaction (direct
        moves, approved requests and acceptance expiry all land here)."""
        risk_id, frm = cur["id"], cur["status_code"]
        to_s = lk.status(to)
        now = utcnow()
        upd = {"status_code": to, "updated_at": now, "updated_by": actor, "version": cur["version"] + 1}
        if to_s["is_closed"] and not cur["closed_at"]:
            upd["closed_at"] = now
        elif not to_s["is_closed"] and cur["closed_at"]:
            upd["closed_at"] = None
        if to_s["is_open"] and cur.get("accepted_until") and not (extra and "accepted_until" in extra):
            upd["accepted_until"] = None   # back in play: the old acceptance no longer applies
        if extra:
            upd.update(extra)
        self._cas_update(conn, risk_id, cur["version"] if expected_version is None else expected_version, upd)
        if evidence:
            conn.execute(insert(risk_comment).values(risk_id=risk_id, body=evidence, kind="evidence",
                                                     created_at=now, created_by=actor))
        if link_items:
            from app.services.evidence_service import EvidenceService
            EvidenceService(self.db, self.settings, self).add_links_on_conn(
                conn, risk_id=risk_id, actor=actor, items=link_items, now=now)
        ch = [{"field": "status_code", "old": frm, "new": to}]
        if "accepted_until" in upd and _iso(upd["accepted_until"]) != _iso(cur.get("accepted_until")):
            ch.append({"field": "accepted_until", "old": _iso(cur.get("accepted_until")),
                       "new": _iso(upd["accepted_until"])})
        if evidence:
            ch.append({"field": "evidence", "old": None, "new": evidence})
        if link_items:
            ch.append({"field": "evidence_links", "old": None, "new": len(link_items)})
        ch += audit_extra or []
        audit.write(conn, actor=actor, entity_type="risk", entity_id=risk_id, action=action, changes=ch, reason=reason)

    def transition(self, p: Principal, risk_id: int, payload: dict) -> dict:
        p.require("risk.transition")
        to = payload.get("to_status")
        reason = (payload.get("reason") or "").strip() or None
        evidence = (payload.get("evidence") or "").strip() or None
        from app.services.evidence_service import normalize_link_items
        from app.db.tables import risk_evidence
        from sqlalchemy import func
        link_items = normalize_link_items(payload.get("evidence_links"))
        if payload.get("version") is None:
            raise ValidationFailed("version is required.", [field_error("version", "is required")])
        with self.db.begin() as conn:
            lk = load_lookups(conn)
            cur = self._load_visible(conn, p, risk_id)
            frm = cur["status_code"]
            t = next((x for x in lk.transitions_from(frm) if x["to_status"] == to), None)
            if not t:
                allowed = [x["to_status"] for x in lk.transitions_from(frm)]
                raise InvalidTransition("Cannot move from %s to %s." % (frm, to), {"allowed": allowed})
            if t["permission"] and not t.get("requires_approval"):
                p.require(t["permission"])
            existing_ev = int(conn.execute(
                select(func.count()).select_from(risk_evidence)
                .where(risk_evidence.c.risk_id == risk_id)).scalar() or 0)
            errs = []
            if t["requires_reason"] and not reason:
                errs.append(field_error("reason", "A reason is required for this step"))
            if t["requires_evidence"] and not evidence and not link_items and existing_ev == 0:
                errs.append(field_error(
                    "evidence",
                    "Add labeled links, upload a file, or leave a short evidence note"))
            if errs:
                raise ValidationFailed("Please complete the required details.", errs)
            if int(payload["version"]) != cur["version"]:
                raise Conflict("This risk was changed by %s since you opened it. Reload to see their changes."
                               % (cur.get("updated_by") or "someone else"), {"current_version": cur["version"]})
            if t.get("requires_approval"):
                # Four-eyes: park it as a request; the approver's decision runs the move.
                if link_items:
                    from app.services.evidence_service import EvidenceService
                    EvidenceService(self.db, self.settings, self).add_links_on_conn(
                        conn, risk_id=risk_id, actor=p.user_id, items=link_items, now=utcnow())
                self.approvals.request_on(conn, lk, p, cur, t, payload)
                return self._get_on(conn, lk, p, risk_id)
            extra = None
            if t.get("requires_expiry"):
                exp = self.approvals.validate_expiry(payload.get("expires_on"))
                extra = {"accepted_until": exp}
            self._execute_transition(conn, lk, p.user_id, cur, to, reason=reason, evidence=evidence,
                                     link_items=link_items, extra=extra, expected_version=int(payload["version"]))
            return self._get_on(conn, lk, p, risk_id)

    # ── bulk ─────────────────────────────────────────────────────────

    def bulk_update(self, p: Principal, payload: dict) -> dict:
        """Apply the same change to many risks. All-or-nothing: one invalid or
        invisible risk aborts the whole batch."""
        p.require("risk.update")
        ids = list(dict.fromkeys(int(i) for i in (payload.get("ids") or [])))
        if not ids:
            raise ValidationFailed("Select at least one risk.", [field_error("ids", "is empty")])
        if len(ids) > 1000:
            raise ValidationFailed("Bulk updates are limited to 1000 risks.", [field_error("ids", "too many")])
        changes_in = {k: v for k, v in (payload.get("set") or {}).items() if k in BULK_FIELDS}
        add_tags = payload.get("add_tags") or []
        remove_tags = payload.get("remove_tags") or []
        reason = (payload.get("reason") or "").strip() or None
        if not changes_in and not add_tags and not remove_tags:
            raise ValidationFailed("Nothing to change.", [field_error("set", "choose at least one change")])
        with self.db.begin() as conn:
            lk = load_lookups(conn)
            vals, errs = self._clean_core(lk, changes_in, creating=False)
            add_ids, e1 = self._check_tags(lk, add_tags)
            rem_ids = [t["id"] for t in lk.tags if t["code"] in set(remove_tags)]
            errs += e1
            if "due_date" in vals and self.settings.policy.require_reason_on_due_date_extension and not reason:
                errs.append(field_error("reason", "Give a reason when changing due dates in bulk"))
            if errs:
                raise ValidationFailed("Please fix the highlighted fields.", errs)
            updated = 0
            for rid in ids:
                cur = self._load_visible(conn, p, rid)
                ch = audit.diff(cur, vals, vals.keys())
                _, old_tags, _ = self._links(conn, rid)
                if add_ids or rem_ids:
                    if rem_ids:
                        conn.execute(delete(risk_tag).where(risk_tag.c.risk_id == rid, risk_tag.c.tag_id.in_(rem_ids)))
                    existing = {r[0] for r in conn.execute(select(risk_tag.c.tag_id).where(risk_tag.c.risk_id == rid))}
                    new_links = [{"risk_id": rid, "tag_id": t} for t in add_ids if t not in existing]
                    if new_links:
                        conn.execute(insert(risk_tag), new_links)
                    _, new_tags, _ = self._links(conn, rid)
                    if new_tags != old_tags:
                        ch.append({"field": "tags", "old": old_tags, "new": new_tags})
                if not ch:
                    continue
                upd = dict(vals)
                upd.update(updated_at=utcnow(), updated_by=p.user_id, version=cur["version"] + 1)
                conn.execute(update(risk).where(risk.c.id == rid).values(**upd))
                search_index.refresh(conn, lk, [rid])
                self._audit_changes(conn, p, rid, ch, reason or "Bulk update")
                updated += 1
            return {"requested": len(ids), "updated": updated}

    # ── comments & history ───────────────────────────────────────────

    def comments(self, p: Principal, risk_id: int) -> list[dict]:
        with self.db.read() as conn:
            self._load_visible(conn, p, risk_id)
            rows = conn.execute(select(risk_comment).where(risk_comment.c.risk_id == risk_id)
                                .order_by(risk_comment.c.created_at.desc(), risk_comment.c.id.desc())).mappings()
            return [{"id": r["id"], "body": r["body"], "kind": r["kind"],
                     "created_at": r["created_at"].isoformat() + "Z", "created_by": r["created_by"]} for r in rows]

    def add_comment(self, p: Principal, risk_id: int, body: str) -> dict:
        body = (body or "").strip()
        if not body:
            raise ValidationFailed("Comment is empty.", [field_error("body", "is required")])
        if len(body) > 4000:
            raise ValidationFailed("Comment is too long.", [field_error("body", "max 4000 characters")])
        with self.db.begin() as conn:
            self._load_visible(conn, p, risk_id)
            now = utcnow()
            cid = conn.execute(insert(risk_comment).values(
                risk_id=risk_id, body=body, kind="comment", created_at=now, created_by=p.user_id)).inserted_primary_key[0]
            audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=risk_id, action="commented",
                        changes=[{"field": "comment", "old": None, "new": body[:200]}])
            return {"id": cid, "body": body, "kind": "comment", "created_at": now.isoformat() + "Z", "created_by": p.user_id}

    def delete_comment(self, p: Principal, risk_id: int, comment_id: int) -> None:
        """Author may remove their own discussion comments. Evidence notes stay."""
        with self.db.begin() as conn:
            self._load_visible(conn, p, risk_id)
            row = conn.execute(select(risk_comment).where(
                risk_comment.c.id == comment_id, risk_comment.c.risk_id == risk_id)).mappings().first()
            if not row:
                raise NotFound("Comment not found.")
            if row["kind"] == "evidence":
                raise Forbidden("Evidence notes cannot be deleted — they are part of the control record.")
            if (row["created_by"] or "").lower() != (p.user_id or "").lower():
                raise Forbidden("You can only delete your own comments.")
            conn.execute(delete(risk_comment).where(risk_comment.c.id == comment_id))
            audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=risk_id, action="comment_removed",
                        changes=[{"field": "comment", "old": (row["body"] or "")[:200], "new": None}])

    def history(self, p: Principal, risk_id: int) -> list[dict]:
        with self.db.read() as conn:
            self._load_visible(conn, p, risk_id)
            return audit.history(conn, "risk", risk_id)

    # ── archive (soft delete) ────────────────────────────────────────

    def archive(self, p: Principal, risk_id: int) -> dict:
        """Hide a risk from normal lists. Admins can restore or purge later."""
        if not (p.can("risk.archive") or p.can("risk.update")):
            p.require("risk.archive")
        now = utcnow()
        with self.db.begin() as conn:
            cur = self._load_visible(conn, p, risk_id)
            conn.execute(update(risk).where(risk.c.id == risk_id).values(
                archived_at=now, archived_by=p.user_id,
                updated_at=now, updated_by=p.user_id, version=cur["version"] + 1))
            audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=risk_id, action="archived",
                        changes=[{"field": "archived", "old": False, "new": True}],
                        reason=cur.get("risk_key"))
            return {"id": risk_id, "risk_key": cur.get("risk_key"), "archived_at": now.isoformat() + "Z",
                    "archived_by": p.user_id}

    def list_archived(self, p: Principal, *, q: str | None = None, page: int = 1, page_size: int = 50) -> dict:
        p.require("admin.archive")
        page = max(1, page)
        page_size = max(1, min(MAX_PAGE, page_size))
        with self.db.read() as conn:
            lk = load_lookups(conn)
            conds = [risk.c.archived_at.is_not(None)]
            if q:
                like = f"%{q.strip()}%"
                conds.append(or_(
                    risk.c.risk_key.ilike(like),
                    risk.c.title.ilike(like),
                    risk.c.archived_by.ilike(like),
                ))
            where = and_(*conds)
            total = conn.execute(select(func.count()).select_from(risk).where(where)).scalar() or 0
            rows = [dict(r) for r in conn.execute(
                self._base_select().where(where)
                .order_by(risk.c.archived_at.desc(), risk.c.id.desc())
                .offset((page - 1) * page_size).limit(page_size)
            ).mappings()]
            items = self._decorate(conn, lk, rows)
            return {"items": items, "total": int(total), "page": page, "page_size": page_size}

    def restore(self, p: Principal, risk_id: int) -> dict:
        p.require("admin.archive")
        now = utcnow()
        with self.db.begin() as conn:
            cur = self._load_visible(conn, p, risk_id, include_archived=True)
            if not cur.get("archived_at"):
                raise ValidationFailed("This risk is not archived.", [field_error("id", "not archived")])
            conn.execute(update(risk).where(risk.c.id == risk_id).values(
                archived_at=None, archived_by=None,
                updated_at=now, updated_by=p.user_id, version=cur["version"] + 1))
            audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=risk_id, action="restored",
                        changes=[{"field": "archived", "old": True, "new": False}],
                        reason=cur.get("risk_key"))
            lk = load_lookups(conn)
            return self._get_on(conn, lk, p, risk_id)

    def purge(self, p: Principal, risk_id: int) -> None:
        """Permanently delete an archived risk and its related rows."""
        p.require("admin.archive")
        storage_keys: list[str] = []
        with self.db.begin() as conn:
            cur = self._load_visible(conn, p, risk_id, include_archived=True)
            if not cur.get("archived_at"):
                raise ValidationFailed("Archive the risk before permanently deleting it.",
                                       [field_error("id", "not archived")])
            storage_keys = [r[0] for r in conn.execute(
                select(risk_evidence.c.storage_key).where(
                    risk_evidence.c.risk_id == risk_id,
                    risk_evidence.c.storage_key.is_not(None))).all() if r[0]]
            from app.db.tables import risk_evidence_file
            conn.execute(delete(risk_evidence_file).where(risk_evidence_file.c.evidence_id.in_(
                select(risk_evidence.c.id).where(risk_evidence.c.risk_id == risk_id))))
            for tbl in (risk_evidence, risk_comment, risk_tag, risk_initiative, risk_application, risk_approval,
                        risk_follow, risk_snapshot, inbox_item, notification_delivery):
                conn.execute(delete(tbl).where(tbl.c.risk_id == risk_id))
            conn.execute(delete(risk).where(risk.c.id == risk_id))
            audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=risk_id, action="purged",
                        changes=[{"field": "risk", "old": cur.get("risk_key"), "new": None}],
                        reason="permanent delete from archive")
        if storage_keys:
            try:
                from app.services.evidence_service import evidence_root
                root = evidence_root(self.settings)
                for key in storage_keys:
                    path = root / key
                    try:
                        if path.is_file():
                            path.unlink()
                    except OSError:
                        pass
            except Exception:
                pass
