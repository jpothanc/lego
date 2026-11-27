"""Focused initiatives — priority workstreams risks can be grouped under.

Each initiative has a name, optional note (e.g. "due Jan 2027"), priority,
optional target date and colour. Risks attach many-to-many. The board view
returns every active initiative with the open risks under it.
"""
from __future__ import annotations

import re

from sqlalchemy import case, delete, func, insert, select, update

from app.core.context import today, utcnow
from app.core.errors import Conflict, NotFound, ValidationFailed, field_error
from app.db.engine import Database
from app.db.tables import application, initiative, risk, risk_application, risk_initiative, status
from app.security.principal import Principal
from app.services import audit
from app.services.meta_service import invalidate_lookups, load_lookups
from app.services.risk_query import RiskFilters, build_conditions, scope_condition, where_or_true

CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{1,59}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
PRIORITY_LABEL = {1: "Critical", 2: "High", 3: "Normal", 4: "Low"}


def _iso(v):
    return v.isoformat() + "Z" if v else None


def _date(v):
    return v.isoformat() if v else None


class InitiativeService:
    def __init__(self, db: Database):
        self.db = db

    def _can_manage(self, p: Principal) -> None:
        if not (p.can("risk.update") or p.can("admin.meta")):
            p.require("risk.update")

    def _clean(self, payload: dict, creating: bool) -> dict:
        errs, vals = [], {}
        if creating:
            code = (payload.get("code") or re.sub(r"[^a-z0-9]+", "-", (payload.get("name") or "").lower()).strip("-"))[:60]
            if not CODE_RE.match(code or ""):
                errs.append(field_error("code", "lowercase letters, digits, - or _"))
            vals["code"] = code
        if creating or "name" in payload:
            name = (payload.get("name") or "").strip()
            if not name:
                errs.append(field_error("name", "Name is required"))
            vals["name"] = name[:160]
        if creating or "note" in payload:
            note = (payload.get("note") or "").strip() or None
            vals["note"] = note[:1000] if note else None
        if creating or "priority" in payload:
            try:
                pr = int(payload.get("priority", 2))
            except (TypeError, ValueError):
                pr = 0
            if pr not in PRIORITY_LABEL:
                errs.append(field_error("priority", "Use 1 (critical) to 4 (low)"))
            vals["priority"] = pr
        if creating or "target_date" in payload:
            vals["target_date"] = payload.get("target_date") or None
        if creating or "color" in payload:
            color = (payload.get("color") or "#e60000").strip()
            if not COLOR_RE.match(color):
                errs.append(field_error("color", "Use a hex colour like #e60000"))
            vals["color"] = color
        if "active" in payload:
            vals["active"] = bool(payload["active"])
        if "sort_order" in payload:
            try:
                vals["sort_order"] = int(payload.get("sort_order") or 0)
            except (TypeError, ValueError):
                errs.append(field_error("sort_order", "must be a whole number"))
        if errs:
            raise ValidationFailed("Please fix the highlighted fields.", errs)
        return vals

    def _row(self, r: dict, counts: dict | None = None) -> dict:
        pr = int(r["priority"] or 2)
        c = (counts or {}).get(r["id"], {})
        return {
            "id": r["id"], "code": r["code"], "name": r["name"], "note": r["note"],
            "priority": pr, "priority_label": PRIORITY_LABEL.get(pr, "Normal"),
            "target_date": _date(r["target_date"]), "color": r["color"],
            "active": bool(r["active"]), "sort_order": int(r["sort_order"] or 0),
            "open_count": int(c.get("open", 0)), "overdue_count": int(c.get("overdue", 0)),
            "total_count": int(c.get("total", 0)),
            "updated_at": _iso(r["updated_at"]), "updated_by": r["updated_by"], "version": r["version"],
        }

    def _counts(self, conn, ids: list[int], p: Principal) -> dict[int, dict]:
        if not ids:
            return {}
        open_codes = [r[0] for r in conn.execute(select(status.c.code).where(status.c.is_open == True))]  # noqa: E712
        t0 = today()
        q = (select(risk_initiative.c.initiative_id, risk.c.status_code, risk.c.due_date, func.count())
             .select_from(risk_initiative.join(risk, risk.c.id == risk_initiative.c.risk_id))
             .where(risk_initiative.c.initiative_id.in_(ids), risk.c.archived_at.is_(None))
             .group_by(risk_initiative.c.initiative_id, risk.c.status_code, risk.c.due_date))
        sc = scope_condition(p)
        if sc is not None:
            q = q.where(sc)
        out: dict[int, dict] = {i: {"open": 0, "overdue": 0, "total": 0} for i in ids}
        for iid, st, due, n in conn.execute(q):
            n = int(n)
            out[iid]["total"] += n
            if st in open_codes:
                out[iid]["open"] += n
                if due and due < t0:
                    out[iid]["overdue"] += n
        return out

    def list(self, p: Principal, *, include_inactive: bool = False) -> list[dict]:
        with self.db.read() as conn:
            q = select(initiative).order_by(initiative.c.priority, initiative.c.sort_order, initiative.c.name)
            if not include_inactive:
                q = q.where(initiative.c.active == True)  # noqa: E712
            rows = [dict(r) for r in conn.execute(q).mappings()]
            counts = self._counts(conn, [r["id"] for r in rows], p)
            return [self._row(r, counts) for r in rows]

    def get(self, p: Principal, iid: int) -> dict:
        with self.db.read() as conn:
            r = conn.execute(select(initiative).where(initiative.c.id == iid)).mappings().first()
            if not r:
                raise NotFound("Initiative not found")
            return self._row(dict(r), self._counts(conn, [iid], p))

    def overview(self, p: Principal, iid: int, analytics) -> dict:
        """Progress view: KPIs, status mix, apps touched, and the linked risk list."""
        with self.db.read() as conn:
            row = conn.execute(select(initiative).where(initiative.c.id == iid)).mappings().first()
            if not row:
                raise NotFound("Initiative not found")
            lk = load_lookups(conn)
            counts = self._counts(conn, [iid], p)
            ini = self._row(dict(row), counts)
            f = RiskFilters(initiative=[iid])
            where = where_or_true(build_conditions(self.db, lk, f, p))
            summary = analytics._summary(conn, lk, where, include_apps=False)

            closed_codes = set(lk.closed_statuses)
            open_codes = set(lk.open_statuses)
            by_status = summary.get("by_status") or []
            closed = sum(int(b["count"]) for b in by_status if b.get("key") in closed_codes)
            open_n = sum(int(b["count"]) for b in by_status if b.get("key") in open_codes)
            blocked = sum(int(b["count"]) for b in by_status
                          if (b.get("key") or "").upper() == "BLOCKED"
                          or "block" in (b.get("label") or "").lower())
            total = int((summary.get("kpis") or {}).get("total") or 0)
            progress_pct = int(round(100 * closed / total)) if total else 0

            apps_q = (
                select(application.c.id, application.c.swci, application.c.name,
                       func.count(func.distinct(risk.c.id)).label("risks"),
                       func.sum(case((risk.c.status_code.in_(list(open_codes) or ["__none__"]), 1), else_=0)).label("open_risks"))
                .select_from(risk_initiative
                             .join(risk, risk.c.id == risk_initiative.c.risk_id)
                             .join(risk_application, risk_application.c.risk_id == risk.c.id)
                             .join(application, application.c.id == risk_application.c.application_id))
                .where(risk_initiative.c.initiative_id == iid, risk.c.archived_at.is_(None))
                .group_by(application.c.id, application.c.swci, application.c.name)
                .order_by(func.count(func.distinct(risk.c.id)).desc(), application.c.swci)
            )
            sc = scope_condition(p)
            if sc is not None:
                apps_q = apps_q.where(sc)
            apps = [{
                "id": a["id"], "swci": a["swci"], "name": a["name"],
                "risks": int(a["risks"] or 0), "open_risks": int(a["open_risks"] or 0),
            } for a in conn.execute(apps_q).mappings()]

            t0 = today()
            risks_q = (
                select(risk.c.id, risk.c.risk_key, risk.c.title, risk.c.severity_code, risk.c.status_code,
                       risk.c.due_date, risk.c.remediation_owner, risk.c.risk_owner)
                .select_from(risk_initiative.join(risk, risk.c.id == risk_initiative.c.risk_id))
                .where(risk_initiative.c.initiative_id == iid, risk.c.archived_at.is_(None))
                .order_by(case((risk.c.status_code.in_(list(open_codes) or ["__none__"]), 0), else_=1),
                          case((risk.c.due_date.is_(None), 1), else_=0),
                          risk.c.due_date, risk.c.risk_key)
                .limit(500)
            )
            if sc is not None:
                risks_q = risks_q.where(sc)
            risks = []
            for r in conn.execute(risks_q).mappings():
                due = r["due_date"]
                is_open = r["status_code"] in open_codes
                risks.append({
                    "id": r["id"], "risk_key": r["risk_key"], "title": r["title"],
                    "severity_code": r["severity_code"], "status_code": r["status_code"],
                    "due_date": _date(due), "remediation_owner": r["remediation_owner"],
                    "risk_owner": r["risk_owner"], "is_open": is_open,
                    "is_overdue": bool(due and is_open and due < t0),
                    "days_to_due": (due - t0).days if (due and is_open) else None,
                })

        return {
            "initiative": ini,
            "kpis": {
                "total": total,
                "open": open_n,
                "closed": closed,
                "blocked": blocked,
                "overdue": int((summary.get("kpis") or {}).get("overdue") or 0),
                "apps": len(apps),
                "progress_pct": progress_pct,
            },
            "summary": summary,
            "applications": apps,
            "risks": risks,
        }

    def board(self, p: Principal) -> dict:
        """Active initiatives as cards, each with the open risks under it."""
        with self.db.read() as conn:
            rows = [dict(r) for r in conn.execute(
                select(initiative).where(initiative.c.active == True)  # noqa: E712
                .order_by(initiative.c.priority, initiative.c.sort_order, initiative.c.name)).mappings()]
            ids = [r["id"] for r in rows]
            counts = self._counts(conn, ids, p)
            open_codes = [r[0] for r in conn.execute(select(status.c.code).where(status.c.is_open == True))]  # noqa: E712
            t0 = today()
            risks_by: dict[int, list] = {i: [] for i in ids}
            if ids:
                q = (select(risk_initiative.c.initiative_id,
                            risk.c.id, risk.c.risk_key, risk.c.title, risk.c.severity_code,
                            risk.c.status_code, risk.c.due_date, risk.c.remediation_owner)
                     .select_from(risk_initiative.join(risk, risk.c.id == risk_initiative.c.risk_id))
                     .where(risk_initiative.c.initiative_id.in_(ids),
                            risk.c.archived_at.is_(None),
                            risk.c.status_code.in_(open_codes or ["__none__"]))
                     .order_by(case((risk.c.due_date.is_(None), 1), else_=0),
                               risk.c.due_date, risk.c.risk_key))
                sc = scope_condition(p)
                if sc is not None:
                    q = q.where(sc)
                for r in conn.execute(q).mappings():
                    due = r["due_date"]
                    risks_by[r["initiative_id"]].append({
                        "id": r["id"], "risk_key": r["risk_key"], "title": r["title"],
                        "severity_code": r["severity_code"], "status_code": r["status_code"],
                        "due_date": _date(due), "remediation_owner": r["remediation_owner"],
                        "is_overdue": bool(due and due < t0),
                        "days_to_due": (due - t0).days if due else None,
                    })
            items = []
            for r in rows:
                d = self._row(r, counts)
                d["risks"] = risks_by.get(r["id"], [])
                items.append(d)
            return {"items": items, "as_of": t0.isoformat()}

    def create(self, p: Principal, payload: dict) -> dict:
        self._can_manage(p)
        vals = self._clean(payload, True)
        vals.setdefault("active", True)
        vals.setdefault("sort_order", 0)
        now = utcnow()
        with self.db.begin() as conn:
            if conn.execute(select(initiative.c.id).where(initiative.c.code == vals["code"])).first():
                raise Conflict("An initiative with code '%s' already exists." % vals["code"])
            iid = conn.execute(insert(initiative).values(
                **vals,
                created_at=now, created_by=p.user_id, updated_at=now, updated_by=p.user_id, version=1
            )).inserted_primary_key[0]
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="created",
                        changes=[{"field": k, "old": None, "new": v} for k, v in vals.items()])
        invalidate_lookups()
        return self.get(p, iid)

    def update(self, p: Principal, iid: int, payload: dict) -> dict:
        self._can_manage(p)
        vals = self._clean(payload, False)
        version = payload.get("version")
        if version is None:
            raise ValidationFailed("Please fix the highlighted fields.", [field_error("version", "required")])
        with self.db.begin() as conn:
            cur = conn.execute(select(initiative).where(initiative.c.id == iid)).mappings().first()
            if not cur:
                raise NotFound("Initiative not found")
            changes = [{"field": k, "old": cur[k] if k != "target_date" else _date(cur[k]),
                        "new": vals[k] if k != "target_date" else _date(vals[k])}
                       for k in vals if cur[k] != vals[k]]
            if not changes:
                return self.get(p, iid)
            res = conn.execute(update(initiative).where(initiative.c.id == iid, initiative.c.version == int(version))
                               .values(**vals, updated_at=utcnow(), updated_by=p.user_id, version=cur["version"] + 1))
            if not res.rowcount:
                raise Conflict("This initiative was changed by someone else. Reload and try again.")
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="updated", changes=changes)
        invalidate_lookups()
        return self.get(p, iid)

    def delete(self, p: Principal, iid: int) -> None:
        self._can_manage(p)
        with self.db.begin() as conn:
            cur = conn.execute(select(initiative).where(initiative.c.id == iid)).mappings().first()
            if not cur:
                raise NotFound("Initiative not found")
            conn.execute(delete(risk_initiative).where(risk_initiative.c.initiative_id == iid))
            conn.execute(delete(initiative).where(initiative.c.id == iid))
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="deleted",
                        changes=[{"field": "initiative", "old": cur["name"], "new": None}])
        invalidate_lookups()
