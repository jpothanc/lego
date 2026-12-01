"""Reminder / escalation engine.

Config (channels + rules) lives in MSSQL. ``manage.py notify`` (or the admin
Run now action) evaluates active rules, respects cooldowns via
``notification_delivery``, and sends email / Teams digests with deep links.
"""
from __future__ import annotations

import json
import os
import re
import re
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, delete, insert, select, update
from sqlalchemy.engine import Connection, RowMapping

from app.core.context import correlation_id, new_correlation_id, today, utcnow
from app.core.errors import Conflict, NotFound, ValidationFailed, field_error
from app.core.settings import Settings
from app.db.engine import Database
from app.db.tables import (
    app_user, application, notification_delivery, notification_rule, notification_setting,
    risk, risk_application, status,
)
from app.services.email_group_service import EmailGroupService
from app.db.notify_seed import install_notifications
from app.security.principal import Principal
from app.services import audit
from app.services.mail_queue import record
from app.services.notify_channels import EmailChannelSettings, TeamsChannelSettings, send_email, send_teams

RECIPIENT_ROLES = ("remediation_owner", "risk_owner", "application_owner")
KINDS = ("due_within", "overdue")
CHANNELS = ("email", "teams")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _jlist(raw: Any) -> list:
    if raw is None or raw == "":
        return []
    if isinstance(raw, list):
        return raw
    try:
        v = json.loads(raw)
        return v if isinstance(v, list) else []
    except (TypeError, json.JSONDecodeError):
        return []


MAIL_FLAGS = ("mail_initiative", "mail_work", "mail_reminders")
MAIL_DAYS = {"remind_before": (0, 60), "remind_every": (1, 30), "remind_late_every": (0, 30)}
URL_RE = re.compile(r"https?://[^\s\"'<>?#]+")
FROM_RE = re.compile(r"[^@\s<>]+@[^@\s<>]+")


def _rule_out(r: RowMapping) -> dict:
    return {
        "id": r["id"], "rule_key": r["rule_key"], "name": r["name"], "kind": r["kind"],
        "days": r["days"], "min_days_overdue": r["min_days_overdue"],
        "channels": _jlist(r["channels"]), "recipients": _jlist(r["recipients"]),
        "also_notify": _jlist(r["also_notify"]), "email_groups": _jlist(r.get("email_groups")),
        "severities": _jlist(r["severities"]),
        "categories": _jlist(r["categories"]), "cooldown_days": r["cooldown_days"],
        "sort_order": r["sort_order"], "active": bool(r["active"]), "version": r["version"],
        "updated_at": r["updated_at"].isoformat() + "Z" if r["updated_at"] else None,
    }


def _settings_out(r: RowMapping) -> dict:
    return {
        "enabled": bool(r["enabled"]),
        "base_url": r["base_url"] or "",
        "email_enabled": bool(r["email_enabled"]),
        "sendmail_path": r["sendmail_path"] or "/usr/sbin/sendmail",
        "from_address": r["from_address"] or "",
        "teams_enabled": bool(r["teams_enabled"]),
        "teams_webhook_set": bool(r["teams_webhook_url"]),
        **{k: bool(r[k]) for k in MAIL_FLAGS}, **{k: r[k] for k in MAIL_DAYS},
        # Set on the server: wins over what is saved here.
        "base_url_env": (os.environ.get("LEGO_BASE_URL") or "").rstrip("/") or None,
        "version": r["version"],
        "updated_at": r["updated_at"].isoformat() + "Z" if r["updated_at"] else None,
    }


class NotifyService:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings

    def ensure_defaults(self) -> None:
        with self.db.begin() as conn:
            install_notifications(conn)

    # ── admin: settings ───────────────────────────────────────────────────

    def get_settings(self, p: Principal) -> dict:
        p.require("admin.meta")
        with self.db.read() as conn:
            self._ensure(conn)
            row = conn.execute(select(notification_setting).where(notification_setting.c.id == 1)).mappings().one()
            return _settings_out(row)

    def update_settings(self, p: Principal, payload: dict) -> dict:
        p.require("admin.meta")
        with self.db.begin() as conn:
            self._ensure(conn)
            cur = conn.execute(select(notification_setting).where(notification_setting.c.id == 1)).mappings().one()
            if "version" in payload and int(payload["version"]) != int(cur["version"]):
                raise Conflict("Notification settings changed. Reload and try again.")
            vals: dict[str, Any] = {}
            for k in ("enabled", "base_url", "email_enabled", "sendmail_path", "from_address", "teams_enabled", *MAIL_FLAGS, *MAIL_DAYS):
                if payload.get(k) is not None:
                    vals[k] = payload[k].strip() if isinstance(payload[k], str) else payload[k]
            errs = [field_error(k, "%d to %d" % (lo, hi)) for k, (lo, hi) in MAIL_DAYS.items() if k in vals and not lo <= vals[k] <= hi]
            if vals.get("base_url"):
                vals["base_url"] = vals["base_url"].rstrip("/")
                if not URL_RE.fullmatch(vals["base_url"]) or len(vals["base_url"]) > 300:
                    errs.append(field_error("base_url", "An address like https://lego.example.com"))
            if vals.get("from_address") and not FROM_RE.fullmatch(vals["from_address"]):
                errs.append(field_error("from_address", "An address like lego@example.com"))
            if errs:
                raise ValidationFailed("Please fix the highlighted fields.", errs)
            if "sendmail_path" in vals:
                vals["sendmail_path"] = (vals["sendmail_path"] or "").strip() or "/usr/sbin/sendmail"
            if "teams_webhook_url" in payload:
                vals["teams_webhook_url"] = payload["teams_webhook_url"] or None
            if vals:
                vals.update(updated_at=utcnow(), updated_by=p.user_id, version=int(cur["version"]) + 1)
                conn.execute(update(notification_setting).where(
                    notification_setting.c.id == 1,
                    notification_setting.c.version == cur["version"]).values(**vals))
                audit.write(conn, actor=p.user_id, entity_type="notification_setting", entity_id="1",
                            action="updated", changes=audit.diff(dict(cur), {**dict(cur), **vals},
                                                                [k for k in vals if k not in ("updated_at", "updated_by", "version")]))
            row = conn.execute(select(notification_setting).where(notification_setting.c.id == 1)).mappings().one()
            return _settings_out(row)

    # ── admin: rules ──────────────────────────────────────────────────────

    def list_rules(self, p: Principal) -> list[dict]:
        p.require("admin.meta")
        with self.db.read() as conn:
            self._ensure(conn)
            rows = conn.execute(select(notification_rule).order_by(
                notification_rule.c.sort_order, notification_rule.c.id)).mappings()
            return [_rule_out(r) for r in rows]

    def create_rule(self, p: Principal, payload: dict) -> dict:
        p.require("admin.meta")
        vals = self._validate_rule(payload, creating=True)
        now = utcnow()
        store = self._rule_store(vals)
        with self.db.begin() as conn:
            self._ensure(conn)
            if conn.execute(select(notification_rule.c.id).where(
                    notification_rule.c.rule_key == vals["rule_key"])).first():
                raise ValidationFailed("Invalid rule.", [field_error("rule_key", "already exists")])
            rid = conn.execute(insert(notification_rule).values(
                **store, created_at=now, created_by=p.user_id, updated_at=now, updated_by=p.user_id, version=1
            )).inserted_primary_key[0]
            audit.write(conn, actor=p.user_id, entity_type="notification_rule", entity_id=vals["rule_key"],
                        action="created",
                        changes=[{"field": k, "old": None, "new": v} for k, v in vals.items()])
            row = conn.execute(select(notification_rule).where(notification_rule.c.id == rid)).mappings().one()
            return _rule_out(row)

    def update_rule(self, p: Principal, rule_id: int, payload: dict) -> dict:
        p.require("admin.meta")
        with self.db.begin() as conn:
            cur = conn.execute(select(notification_rule).where(notification_rule.c.id == rule_id)).mappings().first()
            if not cur:
                raise NotFound("Rule not found.")
            if "version" in payload and int(payload["version"]) != int(cur["version"]):
                raise Conflict("This rule was changed. Reload and try again.")
            merged = {**_rule_out(cur), **payload}
            vals = self._validate_rule(merged, creating=False)
            store = self._rule_store(vals)
            store.update(updated_at=utcnow(), updated_by=p.user_id, version=int(cur["version"]) + 1)
            conn.execute(update(notification_rule).where(
                notification_rule.c.id == rule_id, notification_rule.c.version == cur["version"]).values(**store))
            audit.write(conn, actor=p.user_id, entity_type="notification_rule", entity_id=cur["rule_key"],
                        action="updated",
                        changes=audit.diff(_rule_out(cur), {**_rule_out(cur), **vals}, vals.keys()) or None)
            row = conn.execute(select(notification_rule).where(notification_rule.c.id == rule_id)).mappings().one()
            return _rule_out(row)

    def delete_rule(self, p: Principal, rule_id: int) -> None:
        p.require("admin.meta")
        with self.db.begin() as conn:
            cur = conn.execute(select(notification_rule).where(notification_rule.c.id == rule_id)).mappings().first()
            if not cur:
                raise NotFound("Rule not found.")
            conn.execute(delete(notification_rule).where(notification_rule.c.id == rule_id))
            audit.write(conn, actor=p.user_id, entity_type="notification_rule", entity_id=cur["rule_key"],
                        action="deleted")

    def recent_deliveries(self, p: Principal, limit: int = 100) -> list[dict]:
        p.require("admin.meta")
        with self.db.read() as conn:
            rows = conn.execute(
                select(notification_delivery, risk.c.risk_key, risk.c.title)
                .select_from(notification_delivery.outerjoin(risk, risk.c.id == notification_delivery.c.risk_id))
                .order_by(notification_delivery.c.sent_at.desc(), notification_delivery.c.id.desc())
                .limit(limit)
            ).mappings()
            return [{
                "id": r["id"], "rule_key": r["rule_key"], "risk_id": r["risk_id"],
                "risk_key": r["risk_key"], "title": r["title"],
                "recipient": r["recipient"], "channel": r["channel"],
                "sent_at": r["sent_at"].isoformat() + "Z", "status": r["status"],
                "detail": r["detail"], "correlation_id": r["correlation_id"],
            } for r in rows]

    # ── run ───────────────────────────────────────────────────────────────

    def run(self, *, dry_run: bool = False, actor: str = "system:notify",
            force: bool = False) -> dict:
        """Evaluate all active rules and send (or simulate). Returns a summary."""
        cid = new_correlation_id()
        correlation_id.set(cid)
        summary = {"dry_run": dry_run, "correlation_id": cid, "rules": [],
                   "emails": 0, "teams": 0, "skipped": 0, "failed": 0, "matched_risks": 0}

        with self.db.begin() as conn:
            self._ensure(conn)
            cfg = conn.execute(select(notification_setting).where(notification_setting.c.id == 1)).mappings().one()
            if not cfg["enabled"] and not force and not dry_run:
                summary["disabled"] = True
                summary["message"] = "Notifications are disabled in Administration."
                return summary

            rules = [r for r in conn.execute(select(notification_rule).where(
                notification_rule.c.active == True).order_by(  # noqa: E712
                notification_rule.c.sort_order)).mappings()]
            open_codes = [s[0] for s in conn.execute(
                select(status.c.code).where(status.c.is_open == True))]  # noqa: E712
            users = {u["user_id"].lower(): dict(u) for u in conn.execute(
                select(app_user).where(app_user.c.active == True)).mappings()}  # noqa: E712

            email_cfg = self._email_cfg(cfg)
            teams_cfg = self._teams_cfg(cfg)
            base_url = (os.environ.get("LEGO_BASE_URL") or cfg["base_url"] or "").rstrip("/")

            for rule in rules:
                rule_sum = {"rule_key": rule["rule_key"], "name": rule["name"], "matched": 0,
                            "emails": 0, "teams": 0, "skipped": 0, "failed": 0}
                risks = self._match_risks(conn, rule, open_codes)
                rule_sum["matched"] = len(risks)
                summary["matched_risks"] += len(risks)
                if not risks:
                    summary["rules"].append(rule_sum)
                    continue

                channels = _jlist(rule["channels"])
                if "email" in channels and (cfg["email_enabled"] or dry_run):
                    sent, skipped, failed = self._send_emails(
                        conn, rule=rule, risks=risks, users=users, cfg=email_cfg,
                        base_url=base_url, dry_run=dry_run or not cfg["email_enabled"],
                        actor=actor, cid=cid)
                    rule_sum["emails"] += sent
                    rule_sum["skipped"] += skipped
                    rule_sum["failed"] += failed
                    summary["emails"] += sent
                    summary["skipped"] += skipped
                    summary["failed"] += failed

                if "teams" in channels and (cfg["teams_enabled"] or dry_run):
                    sent, skipped, failed = self._send_teams(
                        conn, rule=rule, risks=risks, users=users, cfg=teams_cfg,
                        base_url=base_url, dry_run=dry_run or not cfg["teams_enabled"],
                        actor=actor, cid=cid)
                    rule_sum["teams"] += sent
                    rule_sum["skipped"] += skipped
                    rule_sum["failed"] += failed
                    summary["teams"] += sent
                    summary["skipped"] += skipped
                    summary["failed"] += failed

                summary["rules"].append(rule_sum)
        return summary

    # ── internals ─────────────────────────────────────────────────────────

    def _ensure(self, conn: Connection) -> None:
        install_notifications(conn)

    @staticmethod
    def _rule_store(vals: dict) -> dict:
        store = dict(vals)
        for k in ("channels", "recipients", "also_notify", "email_groups", "severities", "categories"):
            if k in store and not isinstance(store[k], str):
                store[k] = json.dumps(store[k])
        return store

    def _validate_rule(self, payload: dict, *, creating: bool) -> dict:
        errs = []
        key = (payload.get("rule_key") or "").strip().lower().replace(" ", "_")
        name = (payload.get("name") or "").strip()
        kind = (payload.get("kind") or "").strip()
        if creating and not key:
            errs.append(field_error("rule_key", "required"))
        if creating and key and not re.match(r"^[a-z][a-z0-9_]{1,78}$", key):
            errs.append(field_error("rule_key", "use lowercase letters, numbers, underscores"))
        if not name:
            errs.append(field_error("name", "required"))
        if kind not in KINDS:
            errs.append(field_error("kind", "must be due_within or overdue"))
        days = payload.get("days")
        min_od = payload.get("min_days_overdue")
        if kind == "due_within":
            try:
                days = int(days)
                if days < 0:
                    raise ValueError()
            except (TypeError, ValueError):
                errs.append(field_error("days", "required whole number of days"))
                days = None
            min_od = None
        else:
            days = None
            if min_od in ("", None):
                min_od = None
            else:
                try:
                    min_od = int(min_od)
                    if min_od < 0:
                        raise ValueError()
                except (TypeError, ValueError):
                    errs.append(field_error("min_days_overdue", "must be a whole number of days"))
        channels = [c for c in (payload.get("channels") or []) if c in CHANNELS]
        if not channels:
            errs.append(field_error("channels", "pick email and/or teams"))
        recipients = [r for r in (payload.get("recipients") or []) if r in RECIPIENT_ROLES]
        also = [str(x).strip() for x in (payload.get("also_notify") or []) if str(x).strip()]
        groups = [str(x).strip().lower() for x in (payload.get("email_groups") or []) if str(x).strip()]
        if not recipients and not also and not groups:
            errs.append(field_error("recipients", "pick a role, email group, or also_notify"))
        try:
            cooldown = max(0, int(payload.get("cooldown_days", 1)))
        except (TypeError, ValueError):
            errs.append(field_error("cooldown_days", "must be a whole number"))
            cooldown = 1
        if errs:
            raise ValidationFailed("Invalid rule.", errs)
        out = {
            "name": name[:160],
            "kind": kind,
            "days": days,
            "min_days_overdue": min_od,
            "channels": channels,
            "recipients": recipients,
            "also_notify": also,
            "email_groups": groups,
            "severities": list(payload.get("severities") or []),
            "categories": list(payload.get("categories") or []),
            "cooldown_days": cooldown,
            "sort_order": int(payload.get("sort_order") or 0),
            "active": bool(payload.get("active", True)),
        }
        if creating:
            out["rule_key"] = key
        return out

    def _match_risks(self, conn: Connection, rule: RowMapping, open_codes: list[str]) -> list[dict]:
        t0 = today()
        conds = [risk.c.status_code.in_(open_codes or ["__none__"]), risk.c.due_date.isnot(None)]
        kind = rule["kind"]
        if kind == "due_within":
            days = int(rule["days"] or 0)
            conds.append(and_(risk.c.due_date >= t0, risk.c.due_date <= t0 + timedelta(days=days)))
        else:
            min_od = rule["min_days_overdue"]
            if min_od:
                conds.append(risk.c.due_date <= t0 - timedelta(days=int(min_od)))
            else:
                conds.append(risk.c.due_date < t0)
        sevs = _jlist(rule["severities"])
        cats = _jlist(rule["categories"])
        if sevs:
            conds.append(risk.c.severity_code.in_(sevs))
        if cats:
            conds.append(risk.c.category_code.in_(cats))

        rows = conn.execute(
            select(
                risk.c.id, risk.c.risk_key, risk.c.title, risk.c.severity_code, risk.c.status_code,
                risk.c.category_code, risk.c.due_date, risk.c.risk_owner, risk.c.remediation_owner,
                application.c.swci, application.c.name.label("app_name"), application.c.owner.label("app_owner"),
                risk_application.c.is_primary,
            )
            .select_from(
                risk.outerjoin(risk_application, risk_application.c.risk_id == risk.c.id)
                .outerjoin(application, application.c.id == risk_application.c.application_id))
            .where(and_(*conds))
            .order_by(risk.c.due_date, risk.c.id, risk_application.c.is_primary.desc())
        ).mappings()
        # One row per risk — prefer primary SWCI when several are linked.
        by_id: dict[int, dict] = {}
        for r in rows:
            d = dict(r)
            d.pop("is_primary", None)
            if r["id"] not in by_id:
                by_id[r["id"]] = d
        return list(by_id.values())

    def _resolve_emails(self, conn, risk_row: dict, rule: RowMapping, users: dict[str, dict]) -> dict[str, str]:
        """email → display label for this risk + rule."""
        out: dict[str, str] = {}
        for role in _jlist(rule["recipients"]):
            uid = None
            if role == "remediation_owner":
                uid = risk_row.get("remediation_owner")
            elif role == "risk_owner":
                uid = risk_row.get("risk_owner")
            elif role == "application_owner":
                uid = risk_row.get("app_owner")
            if not uid:
                continue
            u = users.get(str(uid).lower())
            if u and u.get("email"):
                out[u["email"].strip()] = u.get("display_name") or uid
            elif _EMAIL_RE.match(str(uid)):
                out[str(uid).strip()] = str(uid)
        for extra in _jlist(rule["also_notify"]):
            if _EMAIL_RE.match(extra):
                out[extra] = extra
            else:
                u = users.get(extra.lower())
                if u and u.get("email"):
                    out[u["email"].strip()] = u.get("display_name") or extra
        out.update(EmailGroupService(self.db).resolve_emails(conn, _jlist(rule.get("email_groups")), users))
        return out

    def _in_cooldown(self, conn: Connection, *, rule_key: str, risk_id: int, recipient: str,
                     channel: str, cooldown_days: int) -> bool:
        if cooldown_days <= 0:
            return False
        since = utcnow() - timedelta(days=cooldown_days)
        row = conn.execute(
            select(notification_delivery.c.id).where(
                notification_delivery.c.rule_key == rule_key,
                notification_delivery.c.risk_id == risk_id,
                notification_delivery.c.recipient == recipient,
                notification_delivery.c.channel == channel,
                notification_delivery.c.status.in_(("sent", "dry_run")),
                notification_delivery.c.sent_at >= since,
            ).limit(1)
        ).first()
        return row is not None

    def _log(self, conn: Connection, *, rule_key: str, risk_id: int, recipient: str, channel: str,
             status: str, detail: str | None, cid: str) -> None:
        conn.execute(insert(notification_delivery).values(
            rule_key=rule_key, risk_id=risk_id, recipient=recipient, channel=channel,
            sent_at=utcnow(), status=status, detail=(detail or "")[:1000] or None, correlation_id=cid,
        ))

    def _send_emails(self, conn, *, rule, risks, users, cfg, base_url, dry_run, actor, cid):
        # Group by recipient email.
        buckets: dict[str, list[dict]] = {}
        skipped = 0
        for r in risks:
            for email in self._resolve_emails(conn, r, rule, users):
                if self._in_cooldown(conn, rule_key=rule["rule_key"], risk_id=r["id"],
                                     recipient=email, channel="email",
                                     cooldown_days=int(rule["cooldown_days"] or 0)):
                    skipped += 1
                    continue
                buckets.setdefault(email, []).append(r)

        sent = failed = 0
        for email, items in buckets.items():
            subject = f"Lego · {rule['name']} · {len(items)} risk{'s' if len(items) != 1 else ''}"
            lines = [
                f"{rule['name']}",
                "",
                f"You have {len(items)} open risk item(s) matching this rule:",
                "",
            ]
            for r in items[:50]:
                due = r["due_date"].isoformat() if r["due_date"] else "—"
                link = f"{base_url}/risks/{r['id']}" if base_url else f"/risks/{r['id']}"
                lines.append(f"- {r['risk_key']}  {r['title']}")
                lines.append(f"  Due {due} · {r['severity_code']} · {r.get('swci') or '—'}")
                lines.append(f"  {link}")
                lines.append("")
            if len(items) > 50:
                lines.append(f"…and {len(items) - 50} more.")
            body = "\n".join(lines)
            status = "dry_run"
            detail = None
            try:
                if not dry_run:
                    send_email(cfg, to=[email], subject=subject, body=body)
                    status = "sent"
                    record(conn, "risk", [email], subject, actor, refs=[r["id"] for r in items], body=body)
                for r in items:
                    self._log(conn, rule_key=rule["rule_key"], risk_id=r["id"], recipient=email,
                              channel="email", status=status, detail=detail, cid=cid)
                    if status == "sent":
                        audit.write(conn, actor=actor, entity_type="risk", entity_id=r["id"],
                                    action="notified",
                                    changes=[{"field": "channel", "old": None, "new": "email"},
                                             {"field": "recipient", "old": None, "new": email},
                                             {"field": "rule", "old": None, "new": rule["rule_key"]}],
                                    reason=rule["name"])
                sent += 1
            except Exception as exc:  # noqa: BLE001 — isolate per recipient
                failed += 1
                detail = str(exc)[:500]
                record(conn, "risk", [email], subject, actor, refs=[r["id"] for r in items], ok=False, detail=detail, body=body)
                for r in items:
                    self._log(conn, rule_key=rule["rule_key"], risk_id=r["id"], recipient=email,
                              channel="email", status="failed", detail=detail, cid=cid)
        return sent, skipped, failed

    def _send_teams(self, conn, *, rule, risks, users, cfg, base_url, dry_run, actor, cid):
        to_send = []
        skipped = 0
        for r in risks:
            if self._in_cooldown(conn, rule_key=rule["rule_key"], risk_id=r["id"],
                                 recipient="teams", channel="teams",
                                 cooldown_days=int(rule["cooldown_days"] or 0)):
                skipped += 1
                continue
            to_send.append(r)
        if not to_send:
            return 0, skipped, 0

        facts = []
        for r in to_send[:15]:
            due = r["due_date"].isoformat() if r["due_date"] else "—"
            facts.append({"name": r["risk_key"], "value": f"{r['title']} · due {due} · {r.get('swci') or '—'}"})
        text = f"{len(to_send)} open risk(s) match **{rule['name']}**."
        if len(to_send) > 15:
            text += f" Showing 15 of {len(to_send)}."
        link = f"{base_url}/risks?open=true&overdue=true" if base_url else None
        status = "dry_run"
        detail = None
        try:
            if not dry_run:
                send_teams(cfg, title=f"Lego · {rule['name']}", text=text, facts=facts, link=link)
                status = "sent"
            for r in to_send:
                self._log(conn, rule_key=rule["rule_key"], risk_id=r["id"], recipient="teams",
                          channel="teams", status=status, detail=detail, cid=cid)
                if status == "sent":
                    audit.write(conn, actor=actor, entity_type="risk", entity_id=r["id"],
                                action="notified",
                                changes=[{"field": "channel", "old": None, "new": "teams"},
                                         {"field": "rule", "old": None, "new": rule["rule_key"]}],
                                reason=rule["name"])
            return 1, skipped, 0
        except Exception as exc:  # noqa: BLE001
            detail = str(exc)[:500]
            for r in to_send:
                self._log(conn, rule_key=rule["rule_key"], risk_id=r["id"], recipient="teams",
                          channel="teams", status="failed", detail=detail, cid=cid)
            return 0, skipped, 1

    def _email_cfg(self, row: RowMapping) -> EmailChannelSettings:
        path = os.environ.get("LEGO_SENDMAIL") or row["sendmail_path"] or "/usr/sbin/sendmail"
        return EmailChannelSettings(
            enabled=bool(row["email_enabled"]),
            from_address=row["from_address"] or "lego@example.com",
            sendmail_path=path,
        )

    def _teams_cfg(self, row: RowMapping) -> TeamsChannelSettings:
        url = os.environ.get("LEGO_TEAMS_WEBHOOK") or (row["teams_webhook_url"] or "")
        return TeamsChannelSettings(enabled=bool(row["teams_enabled"]), webhook_url=url)
