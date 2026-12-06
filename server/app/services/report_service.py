"""Scheduled / on-demand risk reports from filter templates."""
from __future__ import annotations

import calendar
import json
import os
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import RowMapping

from app.core.context import correlation_id, new_correlation_id, today, utcnow
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed, field_error
from app.core.settings import Settings
from app.db.engine import Database
from app.db.report_seed import install_report_templates
from app.db.tables import (
    app_user, application, crew, crew_member, notification_setting, report_run, report_schedule, report_template, swci_lead,
    team, team_member,
)
from app.security.principal import Principal
from app.services import audit
from app.services import streams as walls
from app.services.email_group_service import EmailGroupService
from app.services.analytics import Analytics
from app.services.email_brand import LOGO_CID, lego_mark_png, report_html, tower_digest_html
from app.services.mail_queue import record
from app.services.notify_channels import EmailChannelSettings, send_email
from app.services.risk_query import RiskFilters, parse_filters
from app.services.risk_service import RiskService

PREVIEW_CAP = 100
SEND_CAP = 2000
NO_CREW = "-"       # "no crew" in a crew filter, as in the browser (lib/crews.svelte.ts)


def _crews_in(raw) -> list[str]:
    """A crew filter as sent: names, "-" for SWCIs in no crew. Empty: every crew."""
    return sorted({str(x).strip() for x in (raw or []) if str(x).strip()})


def _crew_ok(row: dict, crews: list[str]) -> bool:
    return not crews or (row.get("_crew") or NO_CREW) in crews


def _stream_ok(row: dict, streams: list[str]) -> bool:
    return not streams or str(row.get("_stream")) in streams


# Who a work report can go to, besides email groups: each person only gets the rows they look after.
AUDIENCES = {
    "crew_leads": ("Crew leads", "Their crews' SWCIs"),
    "risk_leads": ("Risk leads", "Their streams"),
    "stream_leads": ("Stream leads", "Their streams"),
    "risk_team": ("Risk team", "Their streams"),
    "swci_leads": ("SWCI leads", "The SWCIs they lead or cover"),
}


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
        "email_groups": _jlist(r["email_groups"]), "audiences": _jlist(r.get("audiences")), "crews": _jlist(r.get("crews")),
        "streams": _jlist(r.get("streams")),
        "days": _jlist(r.get("days")) or ([r["weekday"]] if r["weekday"] is not None and r["cadence"] != "daily" else []),
        "hours": _jlist(r.get("hours")) or [r["hour_local"]],
        "skip_empty": bool(r.get("skip_empty", True)),
        "enabled": bool(r["enabled"]),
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

    def may_use(self, p: Principal) -> None:
        """Crew has no reports. Everyone else may preview what they can already see."""
        if p.is_crew:
            raise Forbidden("Reports are not part of the Crew view.")

    def can_send(self, p: Principal) -> bool:
        """Send and schedule: admins, stream risk leads, and the Risk team. Not Crew."""
        if p.is_crew:
            return False
        if p.can("admin.meta") or "risk_member" in p.roles:
            return True
        with self.db.read() as conn:
            return bool(conn.execute(select(team_member.c.team_id).where(
                team_member.c.user_id == p.user_id.lower(), team_member.c.role == "risk_lead").limit(1)).first())

    def may_send(self, p: Principal) -> None:
        self.may_use(p)
        if not self.can_send(p):
            raise Forbidden("Only risk leads and the Risk team can send or schedule reports.")

    # ── templates ─────────────────────────────────────────────────────────

    def list_templates(self, p: Principal) -> list[dict]:
        # Anyone but Crew can browse templates; row data stays scoped.
        self.may_use(p)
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

    def preview(self, p: Principal, template_id: int, *, limit: int = PREVIEW_CAP, crews: list[str] | None = None,
                streams: list[str] | None = None) -> dict:
        self.may_use(p)
        tmpl = self._load_template(template_id)
        definition = _j(tmpl["definition"])
        if definition.get("kind") == "digest":
            return self._preview_digest(p, tmpl, definition)
        if definition.get("kind") == "work":
            cols, every = self.explorer.report(p, definition.get("rule") or {})
            crews, streams = _crews_in(crews), self._scope_streams(p, streams)
            rows = [r for r in every if _crew_ok(r, crews) and _stream_ok(r, streams)]
            every = [r for r in every if _stream_ok(r, streams if not self._picks_streams(p) else [])]
            shown = rows[:min(limit, PREVIEW_CAP)]
            stream_opts, crew_choices = self._filter_choices(p)
            # "-" (no crew) when some SWCIs of the report are in none.
            no_crew = [{"value": NO_CREW, "label": "No crew", "stream": None}] if crew_choices and any(not r.get("_crew") for r in every) else []
            crew_choices += no_crew
            return {"template": _template_out(tmpl), "kind": "list", "total": len(rows), "shown": len(shown), "columns": cols, "rows": shown,
                    "crew_options": list(dict.fromkeys(c["value"] for c in crew_choices)), "crew_choices": crew_choices,
                    "crews": crews, "streams": streams if self._picks_streams(p) else [], "stream_options": stream_opts,
                    "pick_stream": self._picks_streams(p),
                    "audiences": [{"key": k, "label": a[0], "scope": a[1]} for k, a in AUDIENCES.items()],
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

    @staticmethod
    def _picks_streams(p: Principal) -> bool:
        """Only admins choose streams for a work report; everyone else reports on their own streams, by crew."""
        return p.can("admin.meta")

    def _own_streams(self, p: Principal) -> list[str]:
        """A non-admin's work reports cover the streams they lead (risk / stream lead), else the streams they work in."""
        with self.db.read() as conn:
            return sorted(str(i) for i in (walls.led(conn, p) or walls.ids(conn, p)))

    def _scope_streams(self, p: Principal, streams) -> list[str]:
        """The streams a work report of the caller covers: an admin's choice (none: all); for anyone else always within
        their own streams, never everything ("-1" when they have none: no rows)."""
        streams = _crews_in(streams)
        if self._picks_streams(p):
            return streams
        own = self._own_streams(p)
        return [s for s in streams if s in own] or own or ["-1"]

    def _filter_choices(self, p: Principal) -> tuple[list[dict], list[dict]]:
        """Admins: the streams to choose from (every active one, or the selected one), with each stream's active crews.
        Anyone else: no stream choice, just the crews of their own streams. A crew is always inside one stream."""
        with self.db.read() as conn:
            q = select(team.c.id, team.c.name).where(team.c.active == True)  # noqa: E712
            if not self._picks_streams(p):
                q = q.where(team.c.id.in_([int(s) for s in self._own_streams(p)] or [-1]))
            elif not walls.everything(p):
                q = q.where(team.c.id.in_(walls.mine(p)))
            sts = conn.execute(q.order_by(team.c.name)).all()
            sids = [i for i, _ in sts]
            crews = conn.execute(select(crew.c.name, crew.c.stream_id).where(
                crew.c.active == True, crew.c.stream_id.in_(sids or [-1])).order_by(crew.c.name)).all()  # noqa: E712
        return ([{"value": str(i), "label": n} for i, n in sts] if self._picks_streams(p) else [],
                [{"value": n, "label": n, "stream": str(s)} for n, s in crews])

    def email_preview(self, p: Principal, template_id: int, email_groups: list[str] | None = None, *,
                      audiences: list[str] | None = None, crews: list[str] | None = None, streams: list[str] | None = None,
                      person: str | None = None) -> dict:
        """The email, and who gets what: one line per person with their rows. person: show that person's own email."""
        self.may_send(p)
        data = self.preview(p, template_id, limit=25, crews=crews, streams=streams)
        tmpl = self._load_template(template_id)
        plan = self._plan(p, tmpl, _j(tmpl["definition"]), email_groups or [], audiences or [], crews, streams, preview=True)
        data["recipients"] = sorted(plan["groups"].keys())
        data["recipient_count"] = len(plan["outbox"])
        data["deliveries"] = plan["deliveries"]
        data["gaps"] = plan["gaps"]
        if person:
            msg = dict(plan["outbox"]).get(person.strip().lower())
            if msg is None:
                raise NotFound("That person gets nothing from this report.")
            data["email"] = msg
            data["person"] = person.strip().lower()
        return data

    def send(self, p: Principal, template_id: int, *, email_groups: list[str], dry_run: bool = False,
             audiences: list[str] | None = None, crews: list[str] | None = None, streams: list[str] | None = None,
             skip_empty: bool = True) -> dict:
        """To email groups (the whole report) and/or audiences (crew leads, risk leads, …: each person only their own rows).
        crews / streams: only those rows, for everyone ("-" = SWCIs in no crew)."""
        self.may_send(p)
        if not email_groups and not audiences:
            raise ValidationFailed("Choose who gets it: an audience or an email group.", [field_error("email_groups", "required")])
        tmpl = self._load_template(template_id)
        plan = self._plan(p, tmpl, _j(tmpl["definition"]), email_groups, audiences or [], crews, streams, preview=False)
        email, outbox, row_count, truncated = plan["email"], plan["outbox"], plan["row_count"], plan["truncated"]
        if skip_empty and row_count == 0:
            return self._skipped(p, template_id, tmpl, email, plan)
        if email_groups and not plan["groups"]:
            raise ValidationFailed("No deliverable emails in the selected groups.",
                                   [field_error("email_groups", "groups have no members with email")])
        if not outbox:
            raise ValidationFailed("Nobody would get anything: no one in these audiences has rows in this report and an email address.",
                                   [field_error("audiences", "nothing to send")])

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
                for addr, msg in outbox:
                    try:
                        send_email(
                            cfg, to=[addr], subject=msg["subject"], body=msg["text"],
                            html=msg.get("html_send") or msg["html"],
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

        if audiences and not detail:
            n = sum(1 for d in plan["deliveries"] if d["via"] == "audience")
            detail = ("%s: %d %s" % (", ".join(AUDIENCES[a][0] for a in audiences), n, "person" if n == 1 else "people")
                      + ("; not reached: " + "; ".join(plan["gaps"]) if plan["gaps"] else ""))[:500]
        with self.db.begin() as conn:
            msg_of = dict(outbox)
            for addr, why in mailed:
                m = msg_of.get(addr, email)
                record(conn, "report", [addr], m["subject"], p.user_id, refs=[template_id], ok=why is None, detail=why, body=m.get("html_send") or m["html"])
            conn.execute(insert(report_run).values(
                template_id=template_id, schedule_id=None, triggered_by=p.user_id,
                kind="send", recipient_count=len(outbox), row_count=row_count,
                status=status, detail=detail, ran_at=utcnow(), correlation_id=cid,
            ))
            if status == "sent":
                audit.write(conn, actor=p.user_id, entity_type="report_template",
                            entity_id=tmpl["template_key"], action="notified",
                            changes=[{"field": "recipients", "old": None, "new": len(outbox)},
                                     {"field": "rows", "old": None, "new": row_count}],
                            reason=email["subject"])

        return {
            "status": status, "row_count": row_count, "recipient_count": len(outbox),
            "recipients": sorted(plan["groups"].keys()), "email": email, "detail": detail,
            "deliveries": plan["deliveries"], "gaps": plan["gaps"], "correlation_id": cid, "truncated": truncated,
        }

    def _skipped(self, p: Principal, template_id: int, tmpl: dict, email: dict, plan: dict) -> dict:
        """Nothing to report: nobody is emailed, and the run says so."""
        cid = new_correlation_id()
        with self.db.begin() as conn:
            conn.execute(insert(report_run).values(
                template_id=template_id, schedule_id=None, triggered_by=p.user_id, kind="send", recipient_count=0, row_count=0,
                status="skipped", detail="Nothing to report: not sent", ran_at=utcnow(), correlation_id=cid))
        return {"status": "skipped", "row_count": 0, "recipient_count": 0, "recipients": [], "email": email, "detail": "Nothing to report: not sent",
                "deliveries": [], "gaps": [], "correlation_id": cid, "truncated": False}

    def _plan(self, p: Principal, tmpl: dict, definition: dict, email_groups: list[str], audiences: list[str],
              crews, streams, *, preview: bool) -> dict:
        """Everything one delivery needs: the whole email (for email groups), one email per audience person with only
        their rows, who gets what, and who the audiences would miss (a crew without a crew lead's email, …)."""
        audiences = [a for a in dict.fromkeys(audiences) if a]
        bad = [a for a in audiences if a not in AUDIENCES]
        if bad:
            raise ValidationFailed("Unknown audience.", [field_error("audiences", "one of " + ", ".join(AUDIENCES))])
        crews, streams = _crews_in(crews), _crews_in(streams)
        kind = definition.get("kind")
        if (audiences or crews or streams) and kind != "work":
            raise ValidationFailed("Only work reports can go by audience, crew or stream.",
                                   [field_error("audiences", "only work reports")])
        cap = 25 if preview else SEND_CAP
        rows: list[dict] = []
        if kind == "digest":
            built = self._preview_digest(p, tmpl, definition)
            email, row_count, truncated = built["email"], int(built["total"]), False
        elif kind == "work":
            streams = self._scope_streams(p, streams)
            cols, every = self.explorer.report(p, definition.get("rule") or {})
            rows = [r for r in every if _crew_ok(r, crews) and _stream_ok(r, streams)]
            row_count, truncated = len(rows), len(rows) > SEND_CAP
            definition = {**definition, "columns": cols}
            email = self._compose_email(tmpl, definition, rows[:cap], row_count, sample=preview)
        else:
            f = self._filters(definition)
            items = self.risks.iter_all(p, f, sort=definition.get("sort") or "-severity,due_date", cap=SEND_CAP)
            rows = [self._row_view(it, definition.get("columns") or []) for it in items]
            email = self._compose_email(tmpl, definition, rows[:cap], len(items), sample=preview)
            row_count, truncated = len(items), len(items) >= SEND_CAP
        groups = self._resolve_group_emails(email_groups) if email_groups else {}
        people, gaps = self._audience_split(rows, audiences) if audiences else ({}, [])
        outbox = [(a, email) for a in groups]
        deliveries = [{"email": a, "name": n or a, "via": "group", "scope": "The whole report", "rows": row_count, "roles": []}
                      for a, n in sorted(groups.items())]
        base_subject = definition.get("subject") or "Lego report ({count})"
        for addr, x in sorted(people.items(), key=lambda kv: kv[1]["name"].lower()):
            if addr in groups:          # the whole report from a group already: no second email
                continue
            short = x["short"]
            mine = {**definition, "subject": "%s · %s" % (base_subject, short),
                    "intro": "%s Only the rows for %s." % (definition.get("intro") or tmpl["name"], short)}
            outbox.append((addr, self._compose_email(tmpl, mine, x["rows"][:cap], len(x["rows"]), sample=preview)))
            deliveries.append({"email": addr, "name": x["name"], "via": "audience", "scope": short, "rows": len(x["rows"]), "roles": x["roles"]})
        return {"email": email, "row_count": row_count, "truncated": truncated, "groups": groups, "outbox": outbox,
                "deliveries": deliveries, "gaps": gaps}

    # ── schedules ─────────────────────────────────────────────────────────

    def list_schedules(self, p: Principal) -> list[dict]:
        self.may_send(p)
        with self.db.read() as conn:
            schedules = list(conn.execute(select(report_schedule).order_by(report_schedule.c.name)).mappings())
            templates = {t["id"]: t for t in conn.execute(select(report_template)).mappings()}
            return [_schedule_out(s, templates.get(s["template_id"])) for s in schedules]

    def create_schedule(self, p: Principal, payload: dict) -> dict:
        self.may_send(p)
        vals = self._validate_schedule(payload, p)
        now = utcnow()
        with self.db.begin() as conn:
            if not conn.execute(select(report_template.c.id).where(
                    report_template.c.id == vals["template_id"])).first():
                raise NotFound("Report template not found.")
            store = {**vals, "email_groups": json.dumps(vals["email_groups"]), "crews": json.dumps(vals["crews"]), "audiences": json.dumps(vals["audiences"]), "streams": json.dumps(vals["streams"]), "days": json.dumps(vals["days"]), "hours": json.dumps(vals["hours"]),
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
        self.may_send(p)
        with self.db.begin() as conn:
            cur = conn.execute(select(report_schedule).where(report_schedule.c.id == schedule_id)).mappings().first()
            if not cur:
                raise NotFound("Schedule not found.")
            if "version" in payload and int(payload["version"]) != int(cur["version"]):
                raise Conflict("This schedule was changed. Reload and try again.")
            payload = dict(payload)
            # A single time or day sent the old way replaces the lists.
            if payload.get("hour_local") is not None and not payload.get("hours"):
                payload["hours"] = [payload["hour_local"]]
            if payload.get("weekday") is not None and not payload.get("days"):
                payload["days"] = [payload["weekday"]]
            merged = {**_schedule_out(cur), **payload}
            vals = self._validate_schedule(merged, p)
            store = {**vals, "email_groups": json.dumps(vals["email_groups"]), "crews": json.dumps(vals["crews"]), "audiences": json.dumps(vals["audiences"]), "streams": json.dumps(vals["streams"]), "days": json.dumps(vals["days"]), "hours": json.dumps(vals["hours"]),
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
        self.may_send(p)
        with self.db.begin() as conn:
            cur = conn.execute(select(report_schedule).where(report_schedule.c.id == schedule_id)).mappings().first()
            if not cur:
                raise NotFound("Schedule not found.")
            conn.execute(update(report_run).where(report_run.c.schedule_id == schedule_id).values(schedule_id=None))
            conn.execute(delete(report_schedule).where(report_schedule.c.id == schedule_id))
            audit.write(conn, actor=p.user_id, entity_type="report_schedule", entity_id=str(schedule_id),
                        action="deleted")

    def recent_runs(self, p: Principal, limit: int = 50) -> list[dict]:
        self.may_send(p)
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
            # Not twice for the same time (the job runs hourly; a schedule can go out several times a day).
            if not force and sch["last_run_at"] and utcnow() - sch["last_run_at"] < timedelta(minutes=50):
                summary["skipped"] += 1
                continue
            try:
                result = self.send(
                    system, sch["template_id"],
                    email_groups=_jlist(sch["email_groups"]), dry_run=dry_run,
                    audiences=_jlist(sch.get("audiences")), crews=_jlist(sch.get("crews")), streams=_jlist(sch.get("streams")),
                    skip_empty=bool(sch.get("skip_empty", True)))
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

    def _audience_split(self, rows: list[dict], audiences: list[str]) -> tuple[dict[str, dict], list[str]]:
        """Each person in the audiences, with an email -> {name, roles, short, rows}: only the rows they look after
        (crew leads: their crews' SWCIs; risk leads, stream leads, risk team: their streams; SWCI leads: their SWCIs).
        One person in several audiences gets one email with all of theirs. Also what nobody would hear about."""
        apps = sorted({r["_app"] for r in rows if r.get("_app")})
        sids = sorted({r["_stream"] for r in rows if r.get("_stream") is not None})
        people: dict[str, dict] = {}
        gaps: list[str] = []
        with self.db.read() as conn:
            users = {u["user_id"].lower(): u for u in conn.execute(select(app_user.c.user_id, app_user.c.display_name, app_user.c.email)
                                                                   .where(app_user.c.active == True)).mappings()  # noqa: E712
                     if (u["email"] or "").strip()}

            def give(uid: str, role: str, kind: str, label: str, mine: list[dict]) -> bool:
                u = users.get((uid or "").lower())
                if not u or not mine:
                    return False
                x = people.setdefault(u["email"].strip().lower(), {"name": u["display_name"], "roles": [], "areas": {}, "rows": {}})
                if role not in x["roles"]:
                    x["roles"].append(role)
                x["areas"].setdefault(kind, [])
                if label not in x["areas"][kind]:
                    x["areas"][kind].append(label)
                x["rows"].update((id(r), r) for r in mine)
                return True

            if "crew_leads" in audiences and apps:
                crew_of = dict(conn.execute(select(application.c.id, application.c.crew_id).where(
                    application.c.id.in_(apps), application.c.crew_id.is_not(None))).all())
                cnames = dict(conn.execute(select(crew.c.id, crew.c.name).where(
                    crew.c.id.in_(sorted(set(crew_of.values())) or [-1]), crew.c.active == True)).all())  # noqa: E712
                leads: dict[int, list[str]] = {}
                for cid, uid in conn.execute(select(crew_member.c.crew_id, crew_member.c.user_id).where(
                        crew_member.c.crew_id.in_(list(cnames) or [-1]), crew_member.c.role == "crew_lead")).all():
                    leads.setdefault(cid, []).append(uid)
                for cid in sorted(cnames, key=lambda c: cnames[c]):
                    mine = [r for r in rows if crew_of.get(r.get("_app")) == cid]
                    if mine and not [give(u, "Crew lead", "crew", cnames[cid], mine) for u in leads.get(cid, [])].count(True):
                        gaps.append("%s has no crew lead with an email" % cnames[cid])
            stream_roles = [(a, r, lbl) for a, r, lbl in (("risk_leads", "risk_lead", "Risk lead"), ("stream_leads", "stream_lead", "Stream lead"),
                                                          ("risk_team", "member", "Risk team")) if a in audiences]
            if stream_roles and sids:
                snames = dict(conn.execute(select(team.c.id, team.c.name).where(team.c.id.in_(sids))).all())
                seats = conn.execute(select(team_member.c.team_id, team_member.c.user_id, team_member.c.role).where(
                    team_member.c.team_id.in_(sids))).all()
                for a, role, lbl in stream_roles:
                    for sid in sorted(sids, key=lambda x: snames.get(x, "")):
                        mine = [r for r in rows if r.get("_stream") == sid]
                        if mine and not [give(u, lbl, "stream", snames.get(sid, "?"), mine) for t, u, rl in seats if t == sid and rl == role].count(True):
                            gaps.append("%s has no %s with an email" % (snames.get(sid, "?"), lbl.lower()))
            if "swci_leads" in audiences and apps:
                swci = dict(conn.execute(select(application.c.id, application.c.swci).where(application.c.id.in_(apps))).all())
                by_app: dict[int, list[str]] = {}
                for aid, uid in conn.execute(select(swci_lead.c.application_id, swci_lead.c.user_id).where(swci_lead.c.application_id.in_(apps))).all():
                    by_app.setdefault(aid, []).append(uid)
                lost = []
                for aid in apps:
                    mine = [r for r in rows if r.get("_app") == aid]
                    if not [give(u, "SWCI lead", "swci", swci.get(aid, "?"), mine) for u in by_app.get(aid, [])].count(True):
                        lost.append(swci.get(aid, "?"))
                if lost:
                    gaps.append("%d SWCI%s with no SWCI lead email: %s" % (len(lost), "" if len(lost) == 1 else "s", ", ".join(sorted(lost)[:6]) + (" …" if len(lost) > 6 else "")))
        order = {id(r): n for n, r in enumerate(rows)}
        out = {}
        for addr, x in people.items():
            parts = []
            for kind in ("crew", "stream", "swci"):
                names = x["areas"].get(kind) or []
                if not names:
                    continue
                parts.append(", ".join(names) if len(names) <= 2 or kind != "swci" else "%d SWCIs" % len(names))
            out[addr] = {"name": x["name"], "roles": x["roles"], "short": " · ".join(parts),
                         "rows": sorted(x["rows"].values(), key=lambda r: order.get(id(r), 0))}
        return out, gaps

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

    def _validate_schedule(self, payload: dict, p: Principal | None = None) -> dict:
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
        # Several days and times: days are weekdays 0=Mon..6=Sun (weekly) or days of the month 1-31 (monthly).
        def ints(v) -> list[int] | None:
            try:
                return sorted({int(x) for x in (v or [])})
            except (TypeError, ValueError):
                return None
        days = ints(payload["days"]) if payload.get("days") is not None else ([int(payload["weekday"])] if payload.get("weekday") is not None else [])
        hours = ints(payload["hours"]) if payload.get("hours") is not None else [int(payload["hour_local"]) if payload.get("hour_local") is not None else 8]
        days = [] if days is None else days
        if payload.get("days") is not None and ints(payload["days"]) is None:
            errs.append(field_error("days", "whole numbers"))
        if cadence == "weekly" and (not days or any(d < 0 or d > 6 for d in days)):
            errs.append(field_error("days", "choose at least one day of the week"))
        elif cadence == "monthly" and (not days or any(d < 1 or d > 31 for d in days)):
            errs.append(field_error("days", "choose at least one day of the month (1-31)"))
        if cadence == "daily":
            days = []
        if hours is None or not hours or any(h < 0 or h > 23 for h in hours):
            errs.append(field_error("hours", "choose at least one time (0-23)"))
            hours = [8]
        elif len(hours) > 12:
            errs.append(field_error("hours", "at most 12 times a day"))
        days = days or []
        weekday, hour = (days[0] if days else None), hours[0]
        groups = [str(x).strip().lower() for x in (payload.get("email_groups") or []) if str(x).strip()]
        auds = [a for a in dict.fromkeys(str(x).strip() for x in (payload.get("audiences") or [])) if a]
        crews, streams = _crews_in(payload.get("crews")), _crews_in(payload.get("streams"))
        if [a for a in auds if a not in AUDIENCES]:
            errs.append(field_error("audiences", "one of " + ", ".join(AUDIENCES)))
        if not groups and not auds:
            errs.append(field_error("email_groups", "choose who gets it: an audience or an email group"))
        d = {}
        if tid:
            with self.db.read() as conn:
                d = _j(conn.execute(select(report_template.c.definition).where(report_template.c.id == tid)).scalar() or "{}")
        if (auds or crews or streams) and tid and d.get("kind") != "work":
            errs.append(field_error("audiences", "only work reports can go by audience, crew or stream"))
        # Schedules run as the system: a non-admin's work schedule keeps their own streams, never everything.
        if p is not None and d.get("kind") == "work" and not self._picks_streams(p):
            streams = self._scope_streams(p, streams)
            if streams == ["-1"]:
                errs.append(field_error("streams", "you lead no stream to report on"))
        if errs:
            raise ValidationFailed("Invalid schedule.", errs)
        return {
            "template_id": tid, "name": name[:160], "cadence": cadence, "weekday": weekday,
            "hour_local": hour, "days": days, "hours": hours, "skip_empty": bool(payload.get("skip_empty", True)),
            "email_groups": groups, "audiences": auds, "crews": crews, "streams": streams,
            "enabled": bool(payload.get("enabled", True)),
        }

    @staticmethod
    def _schedule_due(sch: RowMapping, now: datetime) -> bool:
        """Due at any of its hours, on any of its days (weekly: weekdays Mon=0; monthly: days of the month, the
        last day standing in for days a short month lacks)."""
        hours = [int(h) for h in _jlist(sch.get("hours"))] or [int(sch["hour_local"])]
        if now.hour not in hours:
            return False
        days = [int(d) for d in _jlist(sch.get("days"))] or ([int(sch["weekday"])] if sch["weekday"] is not None else [])
        if sch["cadence"] == "weekly":
            return now.weekday() in days
        if sch["cadence"] == "monthly":
            last = calendar.monthrange(now.year, now.month)[1]
            return any(now.day == min(d, last) for d in days)
        return True

