"""Scheduled / on-demand risk reports from filter templates."""
from __future__ import annotations

import calendar
import json
import os
from datetime import datetime
from typing import Any

from sqlalchemy import delete, insert, select, update
from sqlalchemy.engine import RowMapping

from app.core.context import correlation_id, new_correlation_id, today, utcnow
from app.core.errors import Conflict, NotFound, ValidationFailed, field_error
from app.core.settings import Settings
from app.db.engine import Database
from app.db.report_seed import install_report_templates
from app.db.tables import (
    app_user, notification_setting, report_run, report_schedule, report_template,
)
from app.security.principal import Principal
from app.services import audit
from app.services.email_group_service import EmailGroupService
from app.services.analytics import Analytics
from app.services.email_brand import LOGO_CID, lego_mark_png, report_html, tower_digest_html
from app.services.mail_queue import record
from app.services.notify_channels import EmailChannelSettings, send_email
from app.services.risk_query import RiskFilters, parse_filters
from app.services.risk_service import RiskService

PREVIEW_CAP = 100
SEND_CAP = 2000


def _j(raw: Any) -> Any:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {}


def _jlist(raw: Any) -> list:
    v = _j(raw)
    return v if isinstance(v, list) else []


def _template_out(r: RowMapping) -> dict:
    return {
        "id": r["id"], "template_key": r["template_key"], "name": r["name"],
        "description": r["description"], "definition": _j(r["definition"]),
        "sort_order": r["sort_order"], "active": bool(r["active"]), "system": bool(r["system"]),
        "version": r["version"],
    }


def _schedule_out(r: RowMapping, template: RowMapping | None = None) -> dict:
    out = {
        "id": r["id"], "template_id": r["template_id"], "name": r["name"],
        "cadence": r["cadence"], "weekday": r["weekday"], "hour_local": r["hour_local"],
        "email_groups": _jlist(r["email_groups"]), "enabled": bool(r["enabled"]),
        "last_run_at": r["last_run_at"].isoformat() + "Z" if r["last_run_at"] else None,
        "last_status": r["last_status"], "version": r["version"],
    }
    if template is not None:
        out["template_key"] = template["template_key"]
        out["template_name"] = template["name"]
    return out


class ReportService:
    def __init__(self, db: Database, settings: Settings, risks: RiskService | None = None,
                 analytics: Analytics | None = None, explorer=None):
        self.explorer = explorer
        self.db = db
        self.settings = settings
        self.risks = risks or RiskService(db, settings)
        self.analytics = analytics or Analytics(db, settings)
        self.groups = EmailGroupService(db)

    def ensure_defaults(self) -> None:
        with self.db.begin() as conn:
            install_report_templates(conn)

    # ── templates ─────────────────────────────────────────────────────────

    def list_templates(self, p: Principal) -> list[dict]:
        # Any signed-in user can browse templates; row data stays scoped.
        _ = p.user_id
        self.ensure_defaults()
        with self.db.read() as conn:
            rows = conn.execute(select(report_template).where(report_template.c.active == True)  # noqa: E712
                                .order_by(report_template.c.sort_order, report_template.c.id)).mappings()
            out = [_template_out(r) for r in rows]
            # Risk reports go with the risk screens; the others are always there.
            return [t for t in out if self.settings.features.risks or t["definition"].get("kind") == "work" or not t["system"]]

    def get_template(self, p: Principal, template_id: int) -> dict:
        return _template_out(self._load_template(template_id))

    # ── preview / email preview / send ────────────────────────────────────

    def preview(self, p: Principal, template_id: int, *, limit: int = PREVIEW_CAP) -> dict:
        tmpl = self._load_template(template_id)
        definition = _j(tmpl["definition"])
        if definition.get("kind") == "digest":
            return self._preview_digest(p, tmpl, definition)
        if definition.get("kind") == "work":
            cols, rows = self.explorer.report(p, definition.get("rule") or {})
            shown = rows[:min(limit, PREVIEW_CAP)]
            return {"template": _template_out(tmpl), "kind": "list", "total": len(rows), "shown": len(shown), "columns": cols, "rows": shown,
                    "email": self._compose_email(tmpl, {**definition, "columns": cols}, shown, len(rows), sample=True)}
        f = self._filters(definition)
        sort = definition.get("sort") or "-severity,due_date"
        items = self.risks.iter_all(p, f, sort=sort, cap=min(limit, PREVIEW_CAP))
        # cheap total via list page_size 1
        total = self.risks.list(p, f, sort=sort, page=1, page_size=1)["total"]
        cols = definition.get("columns") or []
        rows = [self._row_view(it, cols) for it in items]
        return {
            "template": _template_out(tmpl),
            "kind": "list",
            "total": total,
            "shown": len(rows),
            "columns": cols,
            "rows": rows,
            "email": self._compose_email(tmpl, definition, rows, total, sample=True),
        }

    def email_preview(self, p: Principal, template_id: int, email_groups: list[str] | None = None) -> dict:
        data = self.preview(p, template_id, limit=25)
        recipients = self._resolve_group_emails(email_groups or [])
        data["recipients"] = sorted(recipients.keys())
        data["recipient_count"] = len(recipients)
        return data

    def send(self, p: Principal, template_id: int, *, email_groups: list[str],
             dry_run: bool = False) -> dict:
        p.require("admin.meta")
        if not email_groups:
            raise ValidationFailed("Pick at least one email group.", [field_error("email_groups", "required")])
        tmpl = self._load_template(template_id)
        definition = _j(tmpl["definition"])
        if definition.get("kind") == "digest":
            built = self._preview_digest(p, tmpl, definition)
            email = built["email"]
            row_count = int(built["total"])
            truncated = False
        elif definition.get("kind") == "work":
            cols, rows = self.explorer.report(p, definition.get("rule") or {})
            row_count, truncated = len(rows), len(rows) > SEND_CAP
            email = self._compose_email(tmpl, {**definition, "columns": cols}, rows[:SEND_CAP], row_count, sample=False)
        else:
            f = self._filters(definition)
            sort = definition.get("sort") or "-severity,due_date"
            items = self.risks.iter_all(p, f, sort=sort, cap=SEND_CAP)
            cols = definition.get("columns") or []
            rows = [self._row_view(it, cols) for it in items]
            email = self._compose_email(tmpl, definition, rows, len(items), sample=False)
            row_count = len(items)
            truncated = len(items) >= SEND_CAP

        recipients = self._resolve_group_emails(email_groups)
        if not recipients:
            raise ValidationFailed("No deliverable emails in the selected groups.",
                                   [field_error("email_groups", "groups have no members with email")])

        cid = new_correlation_id()
        correlation_id.set(cid)
        status = "dry_run"
        detail = None
        mailed: list[tuple[str, str | None]] = []
        try:
            if not dry_run:
                cfg = self._email_cfg()
                if not cfg.enabled:
                    raise ValidationFailed("Email is disabled.",
                                           [field_error("email", "enable sendmail under Notifications")])
                html_body = email.get("html_send") or email["html"]
                for addr in recipients:
                    try:
                        send_email(
                            cfg, to=[addr], subject=email["subject"], body=email["text"],
                            html=html_body,
                            inline_images={LOGO_CID: (lego_mark_png(), "image/png")},
                        )
                        mailed.append((addr, None))
                    except Exception as exc:
                        mailed.append((addr, str(exc)))
                        raise
                status = "sent"
        except ValidationFailed:
            raise
        except Exception as exc:  # noqa: BLE001
            status = "failed"
            detail = str(exc)[:500]

        with self.db.begin() as conn:
            for addr, why in mailed:
                record(conn, "report", [addr], email["subject"], p.user_id, refs=[template_id], ok=why is None, detail=why, body=email.get("html_send") or email["html"])
            conn.execute(insert(report_run).values(
                template_id=template_id, schedule_id=None, triggered_by=p.user_id,
                kind="send", recipient_count=len(recipients), row_count=row_count,
                status=status, detail=detail, ran_at=utcnow(), correlation_id=cid,
            ))
            if status == "sent":
                audit.write(conn, actor=p.user_id, entity_type="report_template",
                            entity_id=tmpl["template_key"], action="notified",
                            changes=[{"field": "recipients", "old": None, "new": len(recipients)},
                                     {"field": "rows", "old": None, "new": row_count}],
                            reason=email["subject"])

        return {
            "status": status, "row_count": row_count, "recipient_count": len(recipients),
            "recipients": sorted(recipients.keys()), "email": email, "detail": detail,
            "correlation_id": cid, "truncated": truncated,
        }

    # ── schedules ─────────────────────────────────────────────────────────

    def list_schedules(self, p: Principal) -> list[dict]:
        p.require("admin.meta")
        with self.db.read() as conn:
            schedules = list(conn.execute(select(report_schedule).order_by(report_schedule.c.name)).mappings())
            templates = {t["id"]: t for t in conn.execute(select(report_template)).mappings()}
            return [_schedule_out(s, templates.get(s["template_id"])) for s in schedules]

    def create_schedule(self, p: Principal, payload: dict) -> dict:
        p.require("admin.meta")
        vals = self._validate_schedule(payload)
        now = utcnow()
        with self.db.begin() as conn:
            if not conn.execute(select(report_template.c.id).where(
                    report_template.c.id == vals["template_id"])).first():
                raise NotFound("Report template not found.")
            store = {**vals, "email_groups": json.dumps(vals["email_groups"]),
                     "created_at": now, "created_by": p.user_id, "updated_at": now,
                     "updated_by": p.user_id, "version": 1, "last_run_at": None, "last_status": None}
            sid = conn.execute(insert(report_schedule).values(**store)).inserted_primary_key[0]
            audit.write(conn, actor=p.user_id, entity_type="report_schedule", entity_id=str(sid),
                        action="created", changes=[{"field": k, "old": None, "new": v} for k, v in vals.items()])
            row = conn.execute(select(report_schedule).where(report_schedule.c.id == sid)).mappings().one()
            tmpl = conn.execute(select(report_template).where(
                report_template.c.id == row["template_id"])).mappings().one()
            return _schedule_out(row, tmpl)

    def update_schedule(self, p: Principal, schedule_id: int, payload: dict) -> dict:
        p.require("admin.meta")
        with self.db.begin() as conn:
            cur = conn.execute(select(report_schedule).where(report_schedule.c.id == schedule_id)).mappings().first()
            if not cur:
                raise NotFound("Schedule not found.")
            if "version" in payload and int(payload["version"]) != int(cur["version"]):
                raise Conflict("This schedule was changed. Reload and try again.")
            merged = {**_schedule_out(cur), **payload}
            vals = self._validate_schedule(merged)
            store = {**vals, "email_groups": json.dumps(vals["email_groups"]),
                     "updated_at": utcnow(), "updated_by": p.user_id, "version": int(cur["version"]) + 1}
            conn.execute(update(report_schedule).where(
                report_schedule.c.id == schedule_id, report_schedule.c.version == cur["version"]).values(**store))
            audit.write(conn, actor=p.user_id, entity_type="report_schedule", entity_id=str(schedule_id),
                        action="updated",
                        changes=audit.diff(_schedule_out(cur), {**_schedule_out(cur), **vals}, vals.keys()) or None)
            row = conn.execute(select(report_schedule).where(report_schedule.c.id == schedule_id)).mappings().one()
            tmpl = conn.execute(select(report_template).where(
                report_template.c.id == row["template_id"])).mappings().one()
            return _schedule_out(row, tmpl)

    def delete_schedule(self, p: Principal, schedule_id: int) -> None:
        p.require("admin.meta")
        with self.db.begin() as conn:
            cur = conn.execute(select(report_schedule).where(report_schedule.c.id == schedule_id)).mappings().first()
            if not cur:
                raise NotFound("Schedule not found.")
            conn.execute(update(report_run).where(report_run.c.schedule_id == schedule_id).values(schedule_id=None))
            conn.execute(delete(report_schedule).where(report_schedule.c.id == schedule_id))
            audit.write(conn, actor=p.user_id, entity_type="report_schedule", entity_id=str(schedule_id),
                        action="deleted")

    def recent_runs(self, p: Principal, limit: int = 50) -> list[dict]:
        p.require("admin.meta")
        with self.db.read() as conn:
            rows = conn.execute(
                select(report_run, report_template.c.template_key, report_template.c.name)
                .select_from(report_run.join(report_template, report_template.c.id == report_run.c.template_id))
                .order_by(report_run.c.ran_at.desc()).limit(limit)
            ).mappings()
            return [{
                "id": r["id"], "template_id": r["template_id"], "template_key": r["template_key"],
                "template_name": r["name"], "schedule_id": r["schedule_id"],
                "triggered_by": r["triggered_by"], "kind": r["kind"],
                "recipient_count": r["recipient_count"], "row_count": r["row_count"],
                "status": r["status"], "detail": r["detail"],
                "ran_at": r["ran_at"].isoformat() + "Z", "correlation_id": r["correlation_id"],
            } for r in rows]

    def run_due_schedules(self, *, dry_run: bool = False, force: bool = False,
                          now: datetime | None = None) -> dict:
        """Called by manage.py reports — runs enabled schedules that match local hour/weekday."""
        now = now or datetime.now()
        cid = new_correlation_id()
        correlation_id.set(cid)
        summary = {"dry_run": dry_run, "ran": [], "skipped": 0, "correlation_id": cid}

        # System principal with full risk visibility for scheduled jobs.
        from app.security.principal import Principal as P
        from app.security.permissions import ALL_PERMISSIONS
        system = P(user_id="system:reports", display_name="Reports", roles=("admin",),
                   permissions=frozenset(ALL_PERMISSIONS))

        self.ensure_defaults()
        with self.db.read() as conn:
            schedules = list(conn.execute(
                select(report_schedule).where(report_schedule.c.enabled == True)  # noqa: E712
            ).mappings())

        for sch in schedules:
            if not force and not self._schedule_due(sch, now):
                summary["skipped"] += 1
                continue
            # Avoid double-run same local day
            if not force and sch["last_run_at"] and sch["last_run_at"].date() == now.date():
                summary["skipped"] += 1
                continue
            try:
                result = self.send(
                    system, sch["template_id"],
                    email_groups=_jlist(sch["email_groups"]), dry_run=dry_run)
                with self.db.begin() as conn:
                    conn.execute(update(report_schedule).where(report_schedule.c.id == sch["id"]).values(
                        last_run_at=utcnow(), last_status=result["status"],
                        updated_at=utcnow(), updated_by="system:reports",
                        version=int(sch["version"]) + 1,
                    ))
                    # stamp schedule_id on latest run
                    conn.execute(update(report_run).where(
                        report_run.c.correlation_id == result["correlation_id"]).values(schedule_id=sch["id"]))
                summary["ran"].append({"schedule_id": sch["id"], "name": sch["name"], **{
                    k: result[k] for k in ("status", "row_count", "recipient_count")}})
            except Exception as exc:  # noqa: BLE001
                with self.db.begin() as conn:
                    conn.execute(update(report_schedule).where(report_schedule.c.id == sch["id"]).values(
                        last_run_at=utcnow(), last_status="failed",
                        updated_at=utcnow(), updated_by="system:reports",
                        version=int(sch["version"]) + 1,
                    ))
                summary["ran"].append({"schedule_id": sch["id"], "name": sch["name"],
                                       "status": "failed", "detail": str(exc)[:300]})
        return summary

    # ── internals ─────────────────────────────────────────────────────────

    def _load_template(self, template_id: int) -> dict:
        self.ensure_defaults()
        with self.db.read() as conn:
            r = conn.execute(select(report_template).where(report_template.c.id == template_id)).mappings().first()
            if not r or not r["active"]:
                raise NotFound("Report template not found.")
            return dict(r)

    def _filters(self, definition: dict) -> RiskFilters:
        raw = definition.get("filters") or {}
        # parse_filters expects stringy query params; normalize
        params: dict[str, Any] = {}
        getlist_vals: dict[str, list] = {}
        for k, v in raw.items():
            if isinstance(v, list):
                getlist_vals[k] = [str(x) for x in v]
                params[k] = ",".join(str(x) for x in v)
            elif isinstance(v, bool):
                params[k] = "true" if v else "false"
            elif v is None:
                continue
            else:
                params[k] = str(v)
        return parse_filters(params, lambda k: getlist_vals.get(k) or ([params[k]] if k in params else []))

    def _row_view(self, item: dict, columns: list[dict]) -> dict:
        apps = item.get("applications") or []
        primary = next((a for a in apps if a.get("is_primary")), apps[0] if apps else None)
        flat = {
            **item,
            "swci": primary["swci"] if primary else None,
            "app_name": primary["name"] if primary else None,
        }
        out = {}
        for c in columns:
            key = c["key"]
            out[key] = flat.get(key)
        out["_id"] = item.get("id")
        out["_href"] = f"/risks/{item.get('id')}"
        return out

    def _preview_digest(self, p: Principal, tmpl: dict, definition: dict) -> dict:
        # Same scoped summary the Control Tower page uses (no extra filters).
        summary = self.analytics.summary(p, RiskFilters(), include_apps=True)
        digest = self._digest_payload(summary)
        email = self._compose_digest_email(tmpl, definition, digest, for_preview_pair=True)
        return {
            "template": _template_out(tmpl),
            "kind": "digest",
            "total": digest["open"],
            "shown": len(digest.get("upcoming") or []),
            "columns": [],
            "rows": [],
            "digest": digest,
            "email": email,
        }

    def _digest_payload(self, summary: dict) -> dict:
        k = summary.get("kpis") or {}
        kpi_tiles = [
            {"label": "Open", "value": k.get("open", 0)},
            {"label": "Overdue", "value": k.get("overdue", 0)},
            {"label": "Unassigned", "value": k.get("unassigned", 0)},
            {"label": "Closed · 30d", "value": k.get("closed_30d", 0)},
        ]
        for w in (k.get("due_windows") or [])[:2]:
            kpi_tiles.append({"label": f"Due ≤ {w['days']}d", "value": w.get("count", 0)})
        apps = ((summary.get("by_application") or {}).get("applications")) or []
        return {
            "as_of": summary.get("as_of") or today().isoformat(),
            "open": int(k.get("open") or 0),
            "overdue": int(k.get("overdue") or 0),
            "kpis": kpi_tiles,
            "by_severity": summary.get("by_severity") or [],
            "top_apps": apps,
            "upcoming": summary.get("upcoming") or [],
        }

    def _compose_digest_email(self, tmpl: dict, definition: dict, digest: dict,
                              *, for_preview_pair: bool) -> dict:
        title = tmpl.get("name") or "Control Tower digest"
        intro = definition.get("intro") or title
        subject = (definition.get("subject") or "Lego · Control Tower ({open} open · {overdue} overdue)")
        subject = subject.replace("{open}", str(digest["open"])).replace("{overdue}", str(digest["overdue"]))
        subject = subject.replace("{count}", str(digest["open"]))
        base = self._base_url()
        lines = [
            f"Lego · {title}", "", intro, "",
            f"As of {digest['as_of']}", "",
        ]
        for k in digest["kpis"]:
            lines.append(f"{k['label']}: {k['value']}")
        lines += ["", "Open by severity:"]
        for s in digest["by_severity"]:
            lines.append(f"  {s.get('label') or s.get('key')}: {s.get('count', 0)}")
        lines += ["", "Top applications:"]
        for a in digest["top_apps"][:8]:
            lines.append(f"  {a.get('swci')} {a.get('name')}: {a.get('open')} open ({a.get('overdue')} overdue)")
        lines += ["", "Upcoming deadlines:"]
        for u in digest["upcoming"][:8]:
            lines.append(f"  {u.get('risk_key')} · due {u.get('due_date')} · {u.get('title')}")
        if base:
            lines += ["", f"Open Control Tower: {base}/"]
        html_preview = tower_digest_html(
            title=title, intro=intro, as_of=digest["as_of"], kpis=digest["kpis"],
            by_severity=digest["by_severity"], top_apps=digest["top_apps"],
            upcoming=digest["upcoming"], base_url=base, for_preview=True,
        )
        html_send = tower_digest_html(
            title=title, intro=intro, as_of=digest["as_of"], kpis=digest["kpis"],
            by_severity=digest["by_severity"], top_apps=digest["top_apps"],
            upcoming=digest["upcoming"], base_url=base, for_preview=False,
        ) if for_preview_pair else html_preview
        return {
            "subject": subject, "text": "\n".join(lines),
            "html": html_preview, "html_send": html_send,
        }

    def _compose_email(self, tmpl: dict, definition: dict, rows: list[dict], total: int,
                       *, sample: bool) -> dict:
        cols = definition.get("columns") or []
        subject = (definition.get("subject") or "Lego report ({count})").replace("{count}", str(total))
        intro = definition.get("intro") or tmpl.get("name") or "Lego report"
        title = tmpl.get("name") or "Lego report"
        base = self._base_url()
        lines = [f"Lego · {title}", "", intro, "", f"Rows in scope: {total}" + (" (preview sample below)" if sample else ""), ""]
        labels = [c.get("label") or c["key"] for c in cols]
        if labels:
            lines.append(" | ".join(labels))
            lines.append("-+-".join("-" * max(3, len(l)) for l in labels))
        for r in rows[:50]:
            lines.append(" | ".join(
                ("—" if r.get(c["key"]) in (None, "") else str(r.get(c["key"]))) for c in cols))
        if total > len(rows):
            lines.append("")
            lines.append(f"…and {total - len(rows)} more not shown in this message.")
        if base:
            lines.append("")
            lines.append(f"Open Lego: {base}/%s" % ("explorer" if definition.get("kind") == "work" else "risks"))
        path = "explorer" if definition.get("kind") == "work" else "risks"
        # Preview uses data-URI logo; sent mail uses cid: + inline attachment.
        html_preview = report_html(
            title=title, intro=intro, total=total, columns=cols, rows=rows,
            base_url=base, sample=sample, for_preview=True, path=path,
        )
        html_send = report_html(
            title=title, intro=intro, total=total, columns=cols, rows=rows,
            base_url=base, sample=sample, for_preview=False, path=path,
        )
        return {
            "subject": subject, "text": "\n".join(lines),
            "html": html_preview, "html_send": html_send,
        }

    def _resolve_group_emails(self, group_keys: list[str]) -> dict[str, str]:
        with self.db.read() as conn:
            users = {u["user_id"].lower(): dict(u) for u in conn.execute(
                select(app_user).where(app_user.c.active == True)).mappings()}  # noqa: E712
            return self.groups.resolve_emails(conn, group_keys, users)

    def _email_cfg(self) -> EmailChannelSettings:
        with self.db.read() as conn:
            row = conn.execute(select(notification_setting).where(notification_setting.c.id == 1)).mappings().first()
        if not row:
            return EmailChannelSettings(enabled=False)
        path = os.environ.get("LEGO_SENDMAIL") or row["sendmail_path"] or "/usr/sbin/sendmail"
        return EmailChannelSettings(
            enabled=bool(row["email_enabled"]),
            from_address=row["from_address"] or "lego@example.com",
            sendmail_path=path,
        )

    def _base_url(self) -> str:
        env = os.environ.get("LEGO_BASE_URL")
        if env:
            return env.rstrip("/")
        with self.db.read() as conn:
            row = conn.execute(select(notification_setting.c.base_url).where(
                notification_setting.c.id == 1)).first()
        return (row[0] if row else "").rstrip("/")

    def _validate_schedule(self, payload: dict) -> dict:
        errs = []
        try:
            tid = int(payload.get("template_id"))
        except (TypeError, ValueError):
            errs.append(field_error("template_id", "required"))
            tid = 0
        name = (payload.get("name") or "").strip()
        if not name:
            errs.append(field_error("name", "required"))
        cadence = (payload.get("cadence") or "daily").strip()
        if cadence not in ("daily", "weekly", "monthly"):
            errs.append(field_error("cadence", "daily, weekly, or monthly"))
        weekday = payload.get("weekday")
        if cadence == "weekly":
            try:
                weekday = int(weekday)
                if weekday < 0 or weekday > 6:
                    raise ValueError()
            except (TypeError, ValueError):
                errs.append(field_error("weekday", "0=Mon … 6=Sun required for weekly"))
        elif cadence == "monthly":
            try:
                weekday = int(weekday)
                if weekday < 1 or weekday > 31:
                    raise ValueError()
            except (TypeError, ValueError):
                errs.append(field_error("weekday", "day of month 1–31 required for monthly"))
        else:
            weekday = None
        try:
            hour = int(payload.get("hour_local", 8))
            if hour < 0 or hour > 23:
                raise ValueError()
        except (TypeError, ValueError):
            errs.append(field_error("hour_local", "0–23"))
            hour = 8
        groups = [str(x).strip().lower() for x in (payload.get("email_groups") or []) if str(x).strip()]
        if not groups:
            errs.append(field_error("email_groups", "pick at least one group"))
        if errs:
            raise ValidationFailed("Invalid schedule.", errs)
        return {
            "template_id": tid, "name": name[:160], "cadence": cadence, "weekday": weekday,
            "hour_local": hour, "email_groups": groups, "enabled": bool(payload.get("enabled", True)),
        }

    @staticmethod
    def _schedule_due(sch: RowMapping, now: datetime) -> bool:
        if int(sch["hour_local"]) != now.hour:
            return False
        if sch["cadence"] == "weekly":
            # Python weekday: Mon=0
            return sch["weekday"] is not None and int(sch["weekday"]) == now.weekday()
        if sch["cadence"] == "monthly":
            if sch["weekday"] is None:
                return False
            day = int(sch["weekday"])
            last = calendar.monthrange(now.year, now.month)[1]
            return now.day == min(day, last)
        return True

