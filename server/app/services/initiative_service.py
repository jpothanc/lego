"""Focused initiatives — priority workstreams risks can be grouped under.

Each initiative has a name, optional note (e.g. "due Jan 2027"), priority,
optional target date and colour. Risks attach many-to-many. The board view
returns every active initiative with the open risks under it.
"""
from __future__ import annotations

import dataclasses
import json
import re
from datetime import date

from sqlalchemy import case, delete, func, insert, select, update  # noqa: F401 — func used by owner lookups

from app.core.context import today, utcnow
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed, field_error
from app.db.engine import Database
from app.db.tables import (app_user, application, initiative, initiative_item, initiative_owner,
                           initiative_schema, risk, risk_application, risk_initiative, status, team,
                           work_priority, work_reminder, work_update)
from app.security.permissions import ROLE_CREW, ROLE_RISK_MEMBER
from app.security import roles as levels
from app.security.principal import Principal
from app.services import audit, streams
from app.services.inbox import notify
from app.services.mail_queue import mail_settings, queue, wanted
from app.services.meta_service import invalidate_lookups, load_lookups
from app.services.risk_query import RiskFilters, build_conditions, scope_condition, where_or_true

CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{1,59}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
PRIORITY_LABEL = {1: "Critical", 2: "High", 3: "Normal", 4: "Low"}
STATUSES = ("active", "complete")
MAX_LINKS = 20


def _iso(v):
    return v.isoformat() + "Z" if v else None


def _date(v):
    if not v:
        return None
    return v if isinstance(v, str) else v.isoformat()


def _parse_links(raw) -> list[dict]:
    if not raw:
        return []
    if isinstance(raw, list):
        return [{"label": str(x.get("label") or ""), "url": str(x.get("url") or "")} for x in raw if isinstance(x, dict)]
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [{"label": str(x.get("label") or ""), "url": str(x.get("url") or "")} for x in data if isinstance(x, dict)]


def _clean_links(raw, errs: list) -> str:
    """Validate labeled links → JSON text for storage."""
    from app.services.evidence_service import _clean_label, _validate_url
    if raw is None:
        return "[]"
    if not isinstance(raw, list):
        errs.append(field_error("links", "Send a list of {label, url}"))
        return "[]"
    if len(raw) > MAX_LINKS:
        errs.append(field_error("links", "At most %d links" % MAX_LINKS))
        raw = raw[:MAX_LINKS]
    out = []
    for i, it in enumerate(raw):
        if not isinstance(it, dict):
            errs.append(field_error("links[%d]" % i, "object required"))
            continue
        label = _clean_label(it.get("label") or "")
        url = (it.get("url") or "").strip()
        if not label and not url:
            continue
        if not label:
            errs.append(field_error("links[%d].label" % i, "required"))
        if not url:
            errs.append(field_error("links[%d].url" % i, "required"))
        else:
            try:
                url = _validate_url(url)
            except ValidationFailed as e:
                for d in e.details or []:
                    errs.append(field_error("links[%d].url" % i, d.get("message", "invalid")))
                continue
        if label and url:
            out.append({"label": label, "url": url})
    return json.dumps(out)


class InitiativeService:
    def __init__(self, db: Database):
        self.db = db

    def _can_manage(self, p: Principal, iid: int | None = None) -> None:
        from app.services.initiative_data import can_define
        with self.db.read() as conn:
            if not can_define(conn, p, iid):
                if iid is not None and can_define(conn, p):
                    raise Forbidden("Only admins and the leads of this initiative's stream can do this.")
                raise Forbidden("Only admins, stream leads and risk leads can set up initiatives.")

    def _is_owner(self, r: dict, p: Principal) -> bool:
        owners = r.get("owners") or ([] if not r.get("owner") else [r["owner"]])
        return any((o or "").lower() == p.user_id.lower() for o in owners)

    def _can_drive(self, p: Principal, r: dict) -> bool:
        """Leads and the stream's risk team edit; assignees drive day-to-day (prioritise / complete)."""
        from app.services.initiative_data import can_edit
        with self.db.read() as conn:
            return can_edit(conn, p, r["id"]) or self._is_owner(r, p)

    def _owners_of(self, conn, iid: int) -> list[str]:
        return [r[0] for r in conn.execute(
            select(initiative_owner.c.user_id).where(initiative_owner.c.initiative_id == iid)
            .order_by(initiative_owner.c.user_id))]

    def _owners_map(self, conn, ids: list[int]) -> dict[int, list[str]]:
        out: dict[int, list[str]] = {i: [] for i in ids}
        if not ids:
            return out
        for iid, uid in conn.execute(
            select(initiative_owner.c.initiative_id, initiative_owner.c.user_id)
            .where(initiative_owner.c.initiative_id.in_(ids))
            .order_by(initiative_owner.c.user_id)):
            out[iid].append(uid)
        return out

    def _set_owners(self, conn, iid: int, owners: list[str]) -> None:
        conn.execute(delete(initiative_owner).where(initiative_owner.c.initiative_id == iid))
        if owners:
            conn.execute(insert(initiative_owner),
                         [{"initiative_id": iid, "user_id": u} for u in owners])

    @staticmethod
    def _mail(conn, p: Principal, iid: int, users: list[str], override: bool | None = None) -> list[str]:
        """Email people newly assigned, unless it's off. Never the person who did it."""
        ids = [u.lower() for u in users if u.lower() != p.user_id.lower()]
        if not ids or not wanted(mail_settings(conn), "initiative", override):
            return []
        return queue(conn, "initiative", [r[0] for r in conn.execute(select(app_user.c.email).where(
            func.lower(app_user.c.user_id).in_(ids), app_user.c.active == True)).all()], [iid], p.user_id)  # noqa: E712

    def _clean_owners(self, conn, raw, errs: list, stream_id: int | None = None) -> list[str]:
        if raw is None or raw == "":
            return []
        if isinstance(raw, str):
            raw = [raw]
        if not isinstance(raw, (list, tuple)):
            errs.append(field_error("owners", "Send a list of Risk team people"))
            return []
        seats = streams.seated(conn, stream_id) if stream_id is not None else None
        seen, out = set(), []
        for item in raw:
            if item is None or item == "":
                continue
            uid = str(item).strip().lower()
            if uid in seen:
                continue
            seen.add(uid)
            row = conn.execute(select(app_user.c.user_id, app_user.c.role, app_user.c.active, app_user.c.extra_roles).where(
                func.lower(app_user.c.user_id) == uid)).mappings().first()
            if not row or not row["active"]:
                errs.append(field_error("owners", "Choose active Risk team people"))
                continue
            if not {ROLE_RISK_MEMBER, ROLE_CREW} & set(levels.of(row)):
                errs.append(field_error("owners", "Assignees must be Risk team"))
                continue
            if seats is not None and uid not in seats:
                errs.append(field_error("owners", "%s isn't in this initiative's stream" % row["user_id"]))
                continue
            out.append(row["user_id"])
        return out

    @staticmethod
    def _stream_for(conn, p: Principal, payload: dict, default: int | None) -> int | None:
        """Whose initiative it becomes. Leads: one of the streams they lead. Admins: any, or shared (null)."""
        sid = payload["stream_id"] if "stream_id" in payload else default
        if sid is None and p.stream is not None:
            sid = p.stream
        led = streams.led(conn, p)
        if not p.can("admin.meta"):
            if sid is None and len(led) == 1:
                sid = next(iter(led))
            if sid not in led:
                raise ValidationFailed("Choose the initiative's stream.", [field_error("stream_id", "Choose one of the streams you lead")])
        elif sid is not None and not conn.execute(select(team.c.id).where(team.c.id == sid, team.c.active == True)).first():  # noqa: E712
            raise ValidationFailed("Choose the initiative's stream.", [field_error("stream_id", "Choose an active stream")])
        return sid

    def _complete_gate(self, conn, iid: int) -> tuple[bool, str | None]:
        return self._complete_gates(conn, [iid])[iid]

    def _complete_gates(self, conn, ids: list[int]) -> dict[int, tuple[bool, str | None]]:
        """True when every row is done and no open SWCI work remains for those rows."""
        if not ids:
            return {}
        at = initiative_item.c.initiative_id
        rows = dict(conn.execute(select(at, func.count()).where(at.in_(ids), initiative_item.c.status != "done").group_by(at)).all())
        work = dict(conn.execute(select(at, func.count()).select_from(
            work_priority.join(initiative_item, initiative_item.c.id == work_priority.c.ref_id)).where(
            work_priority.c.kind == "item", work_priority.c.state == "open", at.in_(ids)).group_by(at)).all())
        out = {}
        for i in ids:
            parts = ["%d %s%s still open" % (n, what, "" if n == 1 else "s") for n, what in ((rows.get(i, 0), "row"), (work.get(i, 0), "SWCI task")) if n]
            out[i] = (False, "Finish everything first: " + ", ".join(parts) + ".") if parts else (True, None)
        return out

    def _clean(self, payload: dict, creating: bool, conn=None, stream_id: int | None = None) -> dict:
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
        if creating or "links" in payload:
            vals["links"] = _clean_links(payload.get("links"), errs)
        elif creating:
            vals["links"] = "[]"
        if creating or "priority" in payload:
            try:
                pr = int(payload.get("priority", 2))
            except (TypeError, ValueError):
                pr = 0
            if pr not in PRIORITY_LABEL:
                errs.append(field_error("priority", "Use 1 (critical) to 4 (low)"))
            vals["priority"] = pr
        if creating or "target_date" in payload:
            raw = payload.get("target_date") or None
            if raw is None or raw == "":
                vals["target_date"] = None
            else:
                try:
                    vals["target_date"] = raw if isinstance(raw, date) else date.fromisoformat(str(raw)[:10])
                except ValueError:
                    errs.append(field_error("target_date", "Use a date like 2027-12-01"))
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
        if "owners" in payload or "owner" in payload:
            raw = payload["owners"] if "owners" in payload else payload.get("owner")
            if conn is None:
                with self.db.read() as c:
                    vals["_owners"] = self._clean_owners(c, raw, errs, stream_id)
            else:
                vals["_owners"] = self._clean_owners(conn, raw, errs, stream_id)
        if creating:
            vals.setdefault("status", "active")
        if errs:
            raise ValidationFailed("Please fix the highlighted fields.", errs)
        return vals

    def _names(self, conn, owners: list[str]) -> dict[str, str]:
        if not owners:
            return {}
        return {r[0].lower(): r[1] for r in conn.execute(select(app_user.c.user_id, app_user.c.display_name).where(
            func.lower(app_user.c.user_id).in_([o.lower() for o in owners])))}

    def _row(self, r: dict, counts: dict | None = None, *, owners: list[dict] | None = None,
             mine: bool = False, can_manage: bool = False, can_edit: bool = False, can_complete: bool | None = None,
             complete_blocked_reason: str | None = None) -> dict:
        pr = int(r["priority"] or 2)
        c = (counts or {}).get(r["id"], {})
        st = r.get("status") or "active"
        owners = owners or []
        first = owners[0] if owners else None
        return {
            "id": r["id"], "code": r["code"], "name": r["name"], "note": r["note"],
            "links": _parse_links(r.get("links")),
            "priority": pr, "priority_label": PRIORITY_LABEL.get(pr, "Normal"),
            "target_date": _date(r["target_date"]), "color": r["color"],
            "active": bool(r["active"]), "status": st,
            "owners": owners,
            "owner": first["user_id"] if first else None,
            "owner_name": first["display_name"] if first else None,
            "mine": mine,
            "sort_order": int(r["sort_order"] or 0), "stream_id": r["stream_id"],
            "can_manage": can_manage, "can_edit": can_edit or can_manage, "can_complete": can_complete, "complete_blocked_reason": complete_blocked_reason,
            "open_count": int(c.get("open", 0)), "overdue_count": int(c.get("overdue", 0)),
            "total_count": int(c.get("total", 0)),
            "archived_at": _iso(r.get("archived_at")), "archived_by": r.get("archived_by"),
            "created_at": _iso(r.get("created_at")), "created_by": r.get("created_by"),
            "updated_at": _iso(r["updated_at"]), "updated_by": r["updated_by"], "version": r["version"],
        }

    def _decorate(self, conn, p: Principal, rows: list[dict], counts: dict | None = None) -> list[dict]:
        omap = self._owners_map(conn, [r["id"] for r in rows])
        names = self._names(conn, [u for ids in omap.values() for u in ids])
        out = []
        # Asked once for all of them: a page of initiatives must not mean a query for each.
        admin, led = p.can("admin.meta"), set()
        if not admin:
            led = streams.led(conn, p)
        shared = [r["id"] for r in rows if led and r["stream_id"] is None]
        outside: set[int] = set()
        if shared:
            q = select(initiative_item.c.initiative_id, func.coalesce(application.c.stream_id, initiative_item.c.stream_id)).select_from(
                initiative_item.outerjoin(application, application.c.id == initiative_item.c.application_id)).where(
                initiative_item.c.initiative_id.in_(shared)).distinct()
            outside = {i for i, sid in conn.execute(q).all() if sid not in led}
        define = {r["id"]: admin or (bool(led) and (r["stream_id"] in led if r["stream_id"] is not None else r["id"] not in outside)) for r in rows}
        # The stream's risk team edits details too (not columns, templates or deleting).
        team = streams.ids(conn, p) if p.is_risk_member and not p.restricted else set()
        edit = dict(define)
        if team:
            shared_t = [r["id"] for r in rows if r["stream_id"] is None and not define[r["id"]]]
            out_t: set[int] = set()
            if shared_t:
                q = select(initiative_item.c.initiative_id, func.coalesce(application.c.stream_id, initiative_item.c.stream_id)).select_from(
                    initiative_item.outerjoin(application, application.c.id == initiative_item.c.application_id)).where(
                    initiative_item.c.initiative_id.in_(shared_t)).distinct()
                out_t = {i for i, sid in conn.execute(q).all() if sid not in team}
            for r in rows:
                if not edit[r["id"]]:
                    edit[r["id"]] = r["stream_id"] in team if r["stream_id"] is not None else r["id"] not in out_t
        gate = [r["id"] for r in rows if (r.get("status") or "active") != "complete" and (edit[r["id"]] or any(
            (o or "").lower() == p.user_id.lower() for o in omap.get(r["id"], [])))]
        gates = self._complete_gates(conn, gate)
        for r in rows:
            r["owners"] = omap.get(r["id"], [])
            ok, reason = gates.get(r["id"], (None, None))
            people = [{"user_id": u, "display_name": names.get(u.lower(), u)} for u in r["owners"]]
            out.append(self._row(r, counts, owners=people, mine=self._is_owner(r, p), can_manage=define[r["id"]],
                                 can_edit=edit[r["id"]], can_complete=ok, complete_blocked_reason=reason))
        return out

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

    def _visible_q(self, p: Principal, *, include_inactive: bool = False, archived: bool = False):
        # The board of the caller's streams plus what is shared; ``mine`` marks what is assigned to them.
        # Archived initiatives are hidden unless the archive view is requested.
        # sort_order is the board layout (risk leads arrange it by drag-and-drop).
        q = select(initiative).order_by(initiative.c.sort_order, initiative.c.priority, initiative.c.name)
        if archived:
            q = q.where(initiative.c.archived_at.is_not(None))
        else:
            q = q.where(initiative.c.archived_at.is_(None))
            if not include_inactive:
                q = q.where(initiative.c.active == True)  # noqa: E712
        sc = streams.initiatives(p)
        return q if sc is None else q.where(sc)

    def _load(self, conn, iid: int, *, include_archived: bool = False) -> dict:
        r = conn.execute(select(initiative).where(initiative.c.id == iid)).mappings().first()
        if not r:
            raise NotFound("Initiative not found")
        row = dict(r)
        if not include_archived and row.get("archived_at"):
            raise NotFound("Initiative not found")
        row["owners"] = self._owners_of(conn, iid)
        return row

    def _sort_for(self, p: Principal, items: list[dict]) -> list[dict]:
        # Keep the board layout; for Risk team, "mine" only breaks ties.
        items.sort(key=lambda d: (d.get("sort_order", 0),
                                  0 if (p.is_risk_member and d.get("mine")) else 1,
                                  d["priority"], (d.get("name") or "").lower()))
        return items

    def list(self, p: Principal, *, include_inactive: bool = False, archived: bool = False) -> list[dict]:
        if archived:
            self._can_manage(p)
        with self.db.read() as conn:
            rows = [dict(r) for r in conn.execute(
                self._visible_q(p, include_inactive=include_inactive or archived, archived=archived)).mappings()]
            counts = self._counts(conn, [r["id"] for r in rows], p)
            return self._sort_for(p, self._decorate(conn, p, rows, counts))

    def get(self, p: Principal, iid: int, *, include_archived: bool = False) -> dict:
        with self.db.read() as conn:
            row = self._load(conn, iid, include_archived=include_archived)
            return self._decorate(conn, p, [row], self._counts(conn, [iid], p))[0]

    def overview(self, p: Principal, iid: int, analytics) -> dict:
        """Progress view: KPIs, status mix, apps touched, and the linked risk list."""
        with self.db.read() as conn:
            self._load(conn, iid)  # hide archived from normal overview
            lk = load_lookups(conn)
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
            "initiative": self.get(p, iid),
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

    def board(self, p: Principal, *, archived: bool = False) -> dict:
        """Initiatives as cards, each with the open risks under it. Archive view is leads/admins only."""
        if archived:
            self._can_manage(p)
        with self.db.read() as conn:
            rows = [dict(r) for r in conn.execute(
                self._visible_q(p, include_inactive=archived, archived=archived)).mappings()]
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
            # Data rows the caller may see, so a card isn't "empty" when its work is rows rather than risks.
            from app.services.explorer import STAGES, late, latest_work, stage_of
            from app.services.initiative_data import InitiativeData
            data = InitiativeData(self.db)
            sc = data._scope(p)
            q = select(initiative_item.c.initiative_id, initiative_item.c.id, initiative_item.c.application_id,
                       initiative_item.c.status, initiative_item.c.due_date, initiative_item.c.updated_at,
                       application.c.crew).select_from(data._from())
            works = latest_work(conn)
            nrows: dict[int, dict] = {}
            # The facts on each card: how many rows have a SWCI, how many SWCIs, crews, what's late, what's next.
            facts: dict[int, dict] = {}
            for iid, rid, aid, st, due, upd, crew in conn.execute(q if sc is None else q.where(sc)):
                w = works.get((rid, aid))
                x, k = nrows.setdefault(iid, {}), stage_of(st, w)
                x[k] = x.get(k, 0) + 1
                due = w["due_date"] if w and w["state"] == "open" else due      # the priority's date while it is open, as Explorer
                f = facts.setdefault(iid, {"with": 0, "apps": set(), "crews": set(), "overdue": 0, "next": None, "last": None})
                if aid:
                    f["with"] += 1
                    f["apps"].add(aid)
                if crew:
                    f["crews"].add(crew)
                if late(k, due, t0):
                    f["overdue"] += 1
                elif due and k not in ("done", "signoff", "verify") and (f["next"] is None or due < f["next"]):
                    f["next"] = due
                if upd and (f["last"] is None or upd > f["last"]):
                    f["last"] = upd
            decorated = self._decorate(conn, p, rows, counts)
            items = []
            for d in decorated:
                d["risks"] = risks_by.get(d["id"], [])
                x = nrows.get(d["id"], {})
                d["rows"] = {"total": sum(x.values()), **{k: x.get(k, 0) for k in STAGES}}
                f = facts.get(d["id"])
                d["facts"] = {
                    "swci_rows": f["with"] if f else 0, "swcis": len(f["apps"]) if f else 0,
                    "no_swci": (d["rows"]["total"] - f["with"]) if f else 0, "crews": len(f["crews"]) if f else 0,
                    "overdue": f["overdue"] if f else 0, "next_due": _date(f["next"]) if f else None,
                    "last_activity": _iso(f["last"]) if f else None,
                }
                items.append(d)
            return {"items": self._sort_for(p, items), "as_of": t0.isoformat()}

    def create(self, p: Principal, payload: dict) -> dict:
        self._can_manage(p)
        with self.db.begin() as conn:
            sid = self._stream_for(conn, p, payload, None)
            vals = dict(self._clean(payload, True, conn, sid), stream_id=sid)
            owners = vals.pop("_owners", [])
            vals.setdefault("active", True)
            vals.setdefault("status", "active")
            if "sort_order" not in vals:
                mx = conn.execute(select(func.max(initiative.c.sort_order)).where(
                    initiative.c.archived_at.is_(None))).scalar()
                vals["sort_order"] = int(mx or 0) + 10
            now = utcnow()
            if conn.execute(select(initiative.c.id).where(initiative.c.code == vals["code"])).first():
                raise Conflict("An initiative with code '%s' already exists." % vals["code"])
            iid = conn.execute(insert(initiative).values(
                **vals,
                created_at=now, created_by=p.user_id, updated_at=now, updated_by=p.user_id, version=1
            )).inserted_primary_key[0]
            self._set_owners(conn, iid, owners)
            changes = [{"field": k, "old": None, "new": v} for k, v in vals.items()]
            if owners:
                changes.append({"field": "owners", "old": None, "new": owners})
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="created",
                        changes=changes)
            if owners:
                notify(conn, owners, kind="work", risk_id=None, actor=p.user_id,
                       title="Initiative assigned · %s" % vals.get("name"), body=vals.get("note"))
            sent = self._mail(conn, p, iid, owners, payload.get("email"))
        invalidate_lookups()
        return dict(self.get(p, iid), emailed=sent)

    def clone(self, p: Principal, iid: int, payload: dict | None = None) -> dict:
        """Copy meta + columns, and with ``with_data`` the rows the caller sees, all not started again.
        Never copies linked risks, prioritised work or external checks."""
        self._can_manage(p)
        payload = payload or {}
        due_mode = payload.get("due_dates") or "none"
        if due_mode not in ("none", "keep", "year"):
            raise ValidationFailed("Please fix the highlighted fields.", [field_error("due_dates", "none, keep or year")])
        with self.db.begin() as conn:
            src = self._load(conn, iid)
            src_owners = src["owners"]
            sch = conn.execute(select(initiative_schema).where(
                initiative_schema.c.initiative_id == iid)).mappings().first()
            body = {
                "name": payload["name"] if payload.get("name") else "%s (copy)" % src["name"],
                "note": payload["note"] if "note" in payload else src["note"],
                "links": payload["links"] if "links" in payload else _parse_links(src.get("links")),
                "priority": payload["priority"] if "priority" in payload else src["priority"],
                # New cycle usually needs a new target; don't carry last year's date unless asked.
                "target_date": payload["target_date"] if "target_date" in payload else None,
                "color": payload["color"] if "color" in payload else src["color"],
            }
            if payload.get("code"):
                body["code"] = payload["code"]
            if "owners" in payload or "owner" in payload:
                body["owners"] = payload["owners"] if "owners" in payload else payload.get("owner")
            else:
                body["owners"] = src_owners
            led = streams.led(conn, p)
            own = src["stream_id"] if p.can("admin.meta") or src["stream_id"] in led else None
            sid = self._stream_for(conn, p, payload, own)
            if "owners" not in payload and "owner" not in payload and sid is not None and sid != src["stream_id"]:
                body["owners"] = [u for u in src_owners if u.lower() in streams.seated(conn, sid)]
            vals = dict(self._clean(body, True, conn, sid), stream_id=sid)
            owners = vals.pop("_owners", [])
            vals.setdefault("active", True)
            vals["status"] = "active"
            if "sort_order" not in vals:
                mx = conn.execute(select(func.max(initiative.c.sort_order)).where(
                    initiative.c.archived_at.is_(None))).scalar()
                vals["sort_order"] = int(mx or 0) + 10
            base = vals["code"]
            code, n = base, 2
            while conn.execute(select(initiative.c.id).where(initiative.c.code == code)).first():
                suffix = "-%d" % n
                code = (base[: 60 - len(suffix)] + suffix)
                n += 1
            vals["code"] = code
            now = utcnow()
            nid = conn.execute(insert(initiative).values(
                **vals, created_at=now, created_by=p.user_id, updated_at=now, updated_by=p.user_id, version=1
            )).inserted_primary_key[0]
            self._set_owners(conn, nid, owners)
            if sch:
                conn.execute(insert(initiative_schema).values(
                    initiative_id=nid, columns=sch["columns"], key_column=sch["key_column"],
                    template_name=(sch["template_name"] or src["name"])[:160],
                    created_at=now, created_by=p.user_id, updated_at=now, updated_by=p.user_id, version=1))
            changes = [{"field": "cloned_from", "old": None, "new": iid},
                       {"field": "name", "old": src["name"], "new": vals["name"]}]
            if sch:
                changes.append({"field": "schema", "old": None, "new": "columns copied"})
            if owners:
                changes.append({"field": "owners", "old": None, "new": owners})
            if payload.get("with_data"):
                n = self._copy_rows(conn, p, iid, nid, due_mode, now, sid)
                changes.append({"field": "rows", "old": None, "new": "%d copied, due dates: %s" % (n, {"none": "empty", "keep": "kept", "year": "a year later"}[due_mode])})
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=nid, action="cloned",
                        changes=changes)
            if owners:
                notify(conn, owners, kind="work", risk_id=None, actor=p.user_id,
                       title="Initiative assigned · %s" % vals.get("name"), body=vals.get("note"))
            sent = self._mail(conn, p, nid, owners, payload.get("email"))
        invalidate_lookups()
        return dict(self.get(p, nid), emailed=sent)

    @staticmethod
    def _copy_rows(conn, p: Principal, iid: int, nid: int, due_mode: str, now, sid: int | None) -> int:
        from app.services.initiative_data import InitiativeData

        def due(d):
            if not d or due_mode == "none":
                return None
            if due_mode == "keep":
                return d
            return d.replace(year=d.year + 1, day=28 if (d.month, d.day) == (2, 29) else d.day)
        rows = conn.execute(InitiativeData(None)._select(p, iid).order_by(initiative_item.c.id)).mappings().all()
        made = [dict(initiative_id=nid, application_id=r["application_id"], stream_id=r["stream_id"], status="todo", owner=r["owner"], due_date=due(r["due_date"]),
                     key_value=r["key_value"], attributes=r["attributes"], created_at=now, created_by=p.user_id, updated_at=now, updated_by=p.user_id, version=1) for r in rows if sid is None or r["eff_stream"] == sid]
        if made:
            conn.execute(insert(initiative_item), made)
        return len(made)

    def update(self, p: Principal, iid: int, payload: dict) -> dict:
        version = payload.get("version")
        if version is None:
            raise ValidationFailed("Please fix the highlighted fields.", [field_error("version", "required")])
        payload, email, sent = {k: v for k, v in payload.items() if k != "email"}, payload.get("email"), []
        with self.db.begin() as conn:
            cur = self._load(conn, iid)
            from app.services.initiative_data import can_edit
            lead = can_edit(conn, p, iid)
            owner_only = self._is_owner(cur, p) and not lead
            if not lead and not owner_only:
                raise Forbidden("Only admins, stream leads, the risk team or an assignee can update this initiative.")
            # Assignees may not reassign or redefine the initiative — only leads set owners / meta.
            if owner_only:
                allowed = {k: payload[k] for k in ("note", "version") if k in payload}
                if set(payload.keys()) - {"note", "version", "status"}:
                    raise Forbidden("Ask a risk lead to change ownership or initiative settings.")
                payload = allowed
            sid = cur["stream_id"]
            if "stream_id" in payload and payload["stream_id"] != sid:
                sid = self._stream_for(conn, dataclasses.replace(p, stream=None), {"stream_id": payload["stream_id"]}, None)
                if sid is not None and (n := streams.outside(conn, iid, {sid})):
                    raise Conflict("%d row%s of other streams. Remove them first, or leave the initiative shared." % (
                        n, " is of a SWCI" if n == 1 else "s are of SWCIs"))
                if "owners" not in payload and "owner" not in payload:
                    payload = dict(payload, owners=cur["owners"])
            vals = self._clean(payload, False, conn, sid)
            owners = vals.pop("_owners", None)
            if sid != cur["stream_id"]:
                vals["stream_id"] = sid
            if "status" in payload and payload["status"] in STATUSES and lead:
                # Prefer dedicated complete/reopen endpoints; allow lead reopen via patch.
                if payload["status"] == "complete":
                    ok, reason = self._complete_gate(conn, iid)
                    if not ok:
                        raise Conflict(reason or "Cannot complete yet.")
                vals["status"] = payload["status"]
            changes = [{"field": k, "old": cur[k] if k != "target_date" else _date(cur[k]),
                        "new": vals[k] if k != "target_date" else _date(vals[k])}
                       for k in vals if cur.get(k) != vals[k]]
            if owners is not None and sorted(o.lower() for o in owners) != sorted(o.lower() for o in cur["owners"]):
                changes.append({"field": "owners", "old": cur["owners"], "new": owners})
            if not changes:
                return self.get(p, iid)
            res = conn.execute(update(initiative).where(initiative.c.id == iid, initiative.c.version == int(version))
                               .values(**vals, updated_at=utcnow(), updated_by=p.user_id, version=cur["version"] + 1))
            if not res.rowcount:
                raise Conflict("This initiative was changed by someone else. Reload and try again.")
            if owners is not None:
                self._set_owners(conn, iid, owners)
                added = [u for u in owners if u.lower() not in {o.lower() for o in cur["owners"]}]
                if added:
                    notify(conn, added, kind="work", risk_id=None, actor=p.user_id,
                           title="Initiative assigned · %s" % cur["name"], body=cur.get("note"))
                sent = self._mail(conn, p, iid, added, email)
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="updated", changes=changes)
        invalidate_lookups()
        return dict(self.get(p, iid), emailed=sent)

    def complete(self, p: Principal, iid: int, payload: dict | None = None) -> dict:
        payload = payload or {}
        with self.db.begin() as conn:
            cur = self._load(conn, iid)
            if not self._can_drive(p, cur):
                raise Forbidden("Only an assignee or a risk/stream lead can mark this complete.")
            if (cur.get("status") or "active") == "complete":
                return self.get(p, iid)
            ok, reason = self._complete_gate(conn, iid)
            if not ok:
                raise Conflict(reason or "Cannot complete yet.")
            version = payload.get("version", cur["version"])
            res = conn.execute(update(initiative).where(initiative.c.id == iid, initiative.c.version == int(version))
                               .values(status="complete", updated_at=utcnow(), updated_by=p.user_id, version=cur["version"] + 1))
            if not res.rowcount:
                raise Conflict("This initiative was changed by someone else. Reload and try again.")
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="completed",
                        changes=[{"field": "status", "old": cur.get("status") or "active", "new": "complete"}])
        invalidate_lookups()
        return self.get(p, iid)

    def reopen(self, p: Principal, iid: int, payload: dict | None = None) -> dict:
        from app.services.initiative_data import can_edit
        payload = payload or {}
        with self.db.begin() as conn:
            if not can_edit(conn, p, iid):
                raise Forbidden("Only admins, stream leads and the risk team can reopen this initiative.")
            cur = self._load(conn, iid)
            if (cur.get("status") or "active") == "active":
                return self.get(p, iid)
            version = payload.get("version", cur["version"])
            res = conn.execute(update(initiative).where(initiative.c.id == iid, initiative.c.version == int(version))
                               .values(status="active", updated_at=utcnow(), updated_by=p.user_id, version=cur["version"] + 1))
            if not res.rowcount:
                raise Conflict("This initiative was changed by someone else. Reload and try again.")
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="reopened",
                        changes=[{"field": "status", "old": "complete", "new": "active"}])
        invalidate_lookups()
        return self.get(p, iid)

    def reorder(self, p: Principal, ids: list[int]) -> dict:
        """Risk leads arrange the board: set sort_order from the given id list."""
        self._can_manage(p)
        if not ids:
            raise ValidationFailed("Send the board order.", [field_error("ids", "required")])
        if len(ids) != len(set(ids)):
            raise ValidationFailed("Duplicate initiatives in the order.", [field_error("ids", "duplicates")])
        with self.db.begin() as conn:
            have = [r["id"] for r in conn.execute(self._visible_q(p)).mappings()]
            # Only the caller's own are moved; those of other streams keep their place between them.
            slots = sorted(int(s or 0) for (s,) in conn.execute(select(initiative.c.sort_order).where(initiative.c.id.in_(have or [-1]))))
            for i in range(1, len(slots)):
                slots[i] = max(slots[i], slots[i - 1] + 1)
            if set(ids) != set(have) or len(ids) != len(have):
                raise Conflict("The board changed while you were rearranging. Reload and try again.")
            now = utcnow()
            for i, iid in enumerate(ids):
                conn.execute(update(initiative).where(initiative.c.id == iid).values(
                    sort_order=slots[i], updated_at=now, updated_by=p.user_id))
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=ids[0], action="reordered",
                        changes=[{"field": "order", "old": have, "new": ids}])
        invalidate_lookups()
        return {"ok": True, "ids": ids}

    def archive(self, p: Principal, iid: int) -> dict:
        """Hide an initiative from the board. Risk leads / admins can restore or purge later."""
        self._can_manage(p, iid)
        now = utcnow()
        with self.db.begin() as conn:
            cur = self._load(conn, iid)
            conn.execute(update(initiative).where(initiative.c.id == iid).values(
                archived_at=now, archived_by=p.user_id,
                updated_at=now, updated_by=p.user_id, version=cur["version"] + 1))
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="archived",
                        changes=[{"field": "archived", "old": False, "new": True}], reason=cur["name"])
        invalidate_lookups()
        return self.get(p, iid, include_archived=True)

    def restore(self, p: Principal, iid: int) -> dict:
        """Put an archived initiative back on the board."""
        self._can_manage(p, iid)
        now = utcnow()
        with self.db.begin() as conn:
            cur = self._load(conn, iid, include_archived=True)
            if not cur.get("archived_at"):
                raise ValidationFailed("This initiative is not archived.", [field_error("id", "not archived")])
            conn.execute(update(initiative).where(initiative.c.id == iid).values(
                archived_at=None, archived_by=None,
                updated_at=now, updated_by=p.user_id, version=cur["version"] + 1))
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="restored",
                        changes=[{"field": "archived", "old": True, "new": False}], reason=cur["name"])
        invalidate_lookups()
        return self.get(p, iid)

    def purge(self, p: Principal, iid: int) -> None:
        """Permanently delete an archived initiative and its rows / SWCI work."""
        self._can_manage(p, iid)
        with self.db.begin() as conn:
            cur = self._load(conn, iid, include_archived=True)
            if not cur.get("archived_at"):
                raise ValidationFailed("Archive the initiative before permanently deleting it.",
                                       [field_error("id", "not archived")])
            item_ids = [r[0] for r in conn.execute(
                select(initiative_item.c.id).where(initiative_item.c.initiative_id == iid)).all()]
            if item_ids:
                pids = [r[0] for r in conn.execute(
                    select(work_priority.c.id).where(
                        work_priority.c.kind == "item", work_priority.c.ref_id.in_(item_ids))).all()]
                if pids:
                    conn.execute(delete(work_reminder).where(work_reminder.c.priority_id.in_(pids)))
                    conn.execute(delete(work_update).where(work_update.c.priority_id.in_(pids)))
                    conn.execute(delete(work_priority).where(work_priority.c.id.in_(pids)))
                conn.execute(delete(initiative_item).where(initiative_item.c.initiative_id == iid))
            conn.execute(delete(initiative_schema).where(initiative_schema.c.initiative_id == iid))
            conn.execute(delete(initiative_owner).where(initiative_owner.c.initiative_id == iid))
            conn.execute(delete(risk_initiative).where(risk_initiative.c.initiative_id == iid))
            conn.execute(delete(initiative).where(initiative.c.id == iid))
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="purged",
                        changes=[{"field": "initiative", "old": cur["name"], "new": None}],
                        reason="permanent delete from archive")
        invalidate_lookups()
