"""Prioritised work per application (SWCI).

Risk leads pick risks and initiative rows of an application, order them and set
a date. SWCI leads see exactly those items, report progress, and the risk lead
signs off or sends back. Nobody signs off what they reported themselves.

- Manage (prioritise, sign off, email, contacts): admins, and stream / risk
  leads of the application's stream.
- SWCI leads get a read-only snapshot of each prioritised item. They gain no
  other access: this deliberately does not touch risk_query.scope_condition.
- Signing off a completed initiative row marks the row done. A risk keeps its
  own lifecycle (evidence, approvals); only the priority is closed.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
from datetime import date, timedelta

from sqlalchemy import and_, case, delete, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.core.context import today, utcnow
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed, field_error
from app.db.tables import (app_user, application, application_access, crew_member, email_group, inbox_item, initiative, initiative_item,
                           initiative_owner, initiative_schema, risk, risk_application, severity,
                           status, swci_lead, team, team_member, work_priority as wp, work_reminder, work_update)
from app.security.principal import Principal
from app.services import audit, crews
from app.services.application_service import SWCI_RE
from app.services.email_brand import LOGO_CID, _shell, esc, lego_mark_png, logo_src
from app.services.email_group_service import EmailGroupService
from app.services.inbox import notify
from app.services.initiative_data import _my_streams
from app.services import streams
from app.services.mail_queue import OFF, mail_settings, queue, record, wanted
from app.services.notify_channels import send_email
from app.services.risk_query import scope_condition

log = logging.getLogger("lego.work")
STATUSES = {"assigned": "Not started", "in_progress": "In progress", "blocked": "Blocked",
            "completed": "Completed", "affirmed": "Affirmed", "closed": "Closed (not needed)",
            "verify": "Verify externally"}
REPORTED = ("completed", "affirmed", "closed")          # waiting for a risk lead to sign off
QUIET_ACTIONS = ("assigned", "changed", "emailed", "alerted", "chased", "verify_undone", "escalated", "discussed")      # not a word on progress
CHASE_GAP = timedelta(hours=1)               # one chase per item per hour, whoever chases
CHASEABLE = ("assigned", "in_progress", "blocked")
MENTION = re.compile(r"(?<![\w.])@([A-Za-z0-9._\-]{2,64})")
NEED_COMMENT = ("blocked", "closed")        # a note is welcome on the others, never required
EXTERNAL = ("open", "closed")               # Risk team check in the external system
MAX_OPEN = 200
MAX_ITEMS = 50000
LOGIN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@\-]{1,127}")
MAX_ATTEMPTS = 5
MAIL_ITEMS = 80                             # more than this, and the email points to Lego for the rest
DONE_DAYS = 90                              # finished work stays in the lists this long


def _iso(v):
    return v.isoformat() + "Z" if v else None


class WorkPriorities:
    def __init__(self, db, settings):
        self.db = db
        self.settings = settings
        self.groups = EmailGroupService(db)

    # ── who ──────────────────────────────────────────────────────────

    def _led(self, conn, p: Principal) -> set[int]:
        if p.restricted:
            return set()
        return streams.led(conn, p)

    def _team(self, conn, p: Principal) -> set[int]:
        """The streams in which the caller is risk team: there they prioritise like a risk lead."""
        return streams.ids(conn, p) if p.is_risk_member else set()

    def _is_admin(self, p: Principal) -> bool:
        return p.can("admin.meta")

    def roles(self, p: Principal) -> dict:
        """For the menu: does this person run a stream, or lead a SWCI?"""
        with self.db.read() as conn:
            return {"leads_stream": bool(self._led(conn, p)), "leads_swci": bool(self._my_apps(conn, p))}

    def _app(self, conn, app_id: int):
        a = conn.execute(select(application).where(application.c.id == app_id)).mappings().first()
        if not a:
            raise NotFound("Application not found.")
        return a

    def _can_manage(self, conn, p: Principal, app) -> bool:
        # The Crew access level prioritises only its own crews' SWCIs. Risk team does every SWCI of its streams.
        if p.is_crew:
            return streams.in_crew(conn, p, app["crew_id"])
        return self._is_admin(p) or (app["stream_id"] is not None and app["stream_id"] in (
            self._led(conn, p) | self._team(conn, p)))

    def _owns_item(self, conn, p: Principal, ref_id: int) -> bool:
        """True when the caller is a risk-team assignee of the item's initiative, for a SWCI of their streams."""
        return bool(conn.execute(select(initiative_owner.c.user_id).select_from(
            initiative_item.join(initiative_owner,
                                 initiative_owner.c.initiative_id == initiative_item.c.initiative_id)
            .join(application, application.c.id == initiative_item.c.application_id)).where(
            initiative_item.c.id == int(ref_id), or_(application.c.stream_id.is_(None), application.c.stream_id.in_(_my_streams(p))),
            *([application.c.crew_id.in_(streams.my_crews(p))] if p.is_crew else []),
            func.lower(initiative_owner.c.user_id) == p.user_id.lower())).first())

    @staticmethod
    def _crews_led(conn, p: Principal) -> set[int]:
        """Crews the caller is crew lead of: they may chase those SWCIs' leads, as the risk team does."""
        return {c for (c,) in conn.execute(select(crew_member.c.crew_id).where(
            crew_member.c.user_id == p.user_id.lower(), crew_member.c.role == "crew_lead"))}

    def _can_chase(self, conn, p: Principal, r) -> bool:
        return self._can_manage_priority(conn, p, r) or (r.get("crew_id") is not None and r["crew_id"] in self._crews_led(conn, p))

    def _can_manage_priority(self, conn, p: Principal, r) -> bool:
        if self._can_manage(conn, p, r):
            return True
        return r.get("kind") == "item" and self._owns_item(conn, p, r["ref_id"])

    def _need_manage(self, conn, p: Principal, app, *, entries: list | None = None) -> None:
        if self._can_manage(conn, p, app):
            return
        # Initiative assignee may prioritise only item rows they own.
        if entries and all(e.get("kind") == "item" and e.get("ref_id") and self._owns_item(conn, p, e["ref_id"]) for e in entries):
            return
        raise Forbidden("Only admins, stream leads, or the initiative's assignee can do this.")

    def _my_apps(self, conn, p: Principal) -> set[int]:
        return {r[0] for r in conn.execute(select(swci_lead.c.application_id).where(swci_lead.c.user_id == p.user_id.lower()))}

    def _in_stream(self, conn, p: Principal, app) -> bool:
        return not p.restricted and (streams.everything(p) or (
            app["stream_id"] is not None and app["stream_id"] in streams.ids(conn, p)))

    # ── contacts (central: who leads each SWCI) ──────────────────────

    def contacts(self, p: Principal) -> dict:
        with self.db.read() as conn:
            led, admin = self._led(conn, p), self._is_admin(p)
            leads = self._leads(conn)
            groups = {g["id"]: g for g in conn.execute(select(email_group.c.id, email_group.c.name, email_group.c.active)).mappings()}
            items = []
            va = self._visible_apps(conn, p)
            q = select(application).order_by(application.c.swci)
            for a in conn.execute(q if va is None else q.where(va)).mappings():
                g = groups.get(a["email_group_id"])
                items.append({"id": a["id"], "swci": a["swci"], "name": a["name"], "owner": a["owner"], "crew": a["crew"],
                              "stream_id": a["stream_id"], "leads": leads.get(a["id"], []),
                              "email_group": {"id": g["id"], "name": g["name"], "active": bool(g["active"])} if g else None,
                              "can_manage": admin or a["stream_id"] in led, "version": a["version"],
                              "lifecycle": a["lifecycle"], "updated_at": _iso(a["updated_at"]), "updated_by": a["updated_by"]})
            return {"items": items, "can_write": p.can("application.write"), "can_manage_any": admin or bool(led),
                    "groups": [{"id": g["id"], "name": g["name"]} for g in groups.values() if g["active"]] if admin or led else []}

    def _leads(self, conn, app_id: int | None = None) -> dict[int, list[dict]]:
        q = select(swci_lead.c.application_id, swci_lead.c.user_id, app_user.c.display_name, app_user.c.email, app_user.c.active,
                   swci_lead.c.is_default).select_from(
            swci_lead.outerjoin(app_user, func.lower(app_user.c.user_id) == swci_lead.c.user_id)).order_by(swci_lead.c.is_default.desc(), app_user.c.display_name)
        if app_id is not None:
            q = q.where(swci_lead.c.application_id == app_id)
        out: dict[int, list[dict]] = {}
        for a, u, name, email, active, default in conn.execute(q).all():
            out.setdefault(a, []).append({"user_id": u, "display_name": name or u, "has_email": bool(email), "active": bool(active), "is_default": bool(default)})
        return out

    def set_contacts(self, p: Principal, body: dict) -> dict:
        """One change for one or many applications. ``mode`` replace | add for leads."""
        ids = list(dict.fromkeys(body.get("application_ids") or []))
        if not ids or len(ids) > 500:
            raise ValidationFailed("Choose 1 to 500 applications.", [field_error("application_ids", "choose some applications")])
        mode = body.get("mode") or "replace"
        if mode not in ("replace", "add"):
            raise ValidationFailed("Unknown option.", [field_error("mode", "replace or add")])
        with self.db.begin() as conn:
            leads = None
            if body.get("leads") is not None:
                leads = list(dict.fromkeys(u.strip().lower() for u in body["leads"] if u.strip()))
                known = {r[0].lower() for r in conn.execute(select(app_user.c.user_id).where(app_user.c.active == True))}  # noqa: E712
                bad = [u for u in leads if u not in known]
                if bad:
                    raise ValidationFailed("Unknown people.", [field_error("leads", "Not active Lego users: %s" % ", ".join(bad))])
            if body.get("email_group_id") is not None and not conn.execute(select(email_group.c.id).where(
                    email_group.c.id == body["email_group_id"], email_group.c.active == True)).first():  # noqa: E712
                raise ValidationFailed("Unknown email group.", [field_error("email_group_id", "choose an active email group")])
            want = (body.get("default_lead") or "").strip().lower() or None
            now, changed = utcnow(), 0
            for aid in ids:
                a = self._app(conn, aid)
                self._need_manage(conn, p, a)
                ch, vals = [], {}
                if leads is not None or want:
                    flags = {r[0]: bool(r[1]) for r in conn.execute(select(swci_lead.c.user_id, swci_lead.c.is_default)
                                                                    .where(swci_lead.c.application_id == aid))}
                    old = sorted(flags)
                    if leads is None:
                        leads_here, keep = [], True
                    else:
                        leads_here, keep = leads, mode == "add"
                    new = sorted(set(leads_here) | (set(old) if keep else set()))
                    if want and want not in new:
                        raise ValidationFailed("Choose the default from the leads.", [field_error(
                            "default_lead", "%s isn't a SWCI lead of %s" % (want, a["swci"]))])
                    was = next((u for u, f in flags.items() if f), None)
                    # Keep the current default if still a lead; otherwise the first one given.
                    default = want or (was if was in new else next((u for u in leads_here if u in new), new[0] if new else None))
                    if new != old:
                        gone = set(old) - set(new)
                        if gone:
                            conn.execute(delete(swci_lead).where(swci_lead.c.application_id == aid, swci_lead.c.user_id.in_(gone)))
                        for u in set(new) - set(old):
                            conn.execute(insert(swci_lead).values(application_id=aid, user_id=u, added_at=now, added_by=p.user_id))
                        ch.append({"field": "swci_leads", "old": old, "new": new})
                    if default != was:
                        conn.execute(update(swci_lead).where(swci_lead.c.application_id == aid).values(is_default=False))
                        if default:
                            conn.execute(update(swci_lead).where(swci_lead.c.application_id == aid, swci_lead.c.user_id == default)
                                         .values(is_default=True))
                        ch.append({"field": "default_lead", "old": was, "new": default})
                if "email_group_id" in body and a["email_group_id"] != body["email_group_id"]:
                    vals["email_group_id"] = body["email_group_id"]
                    ch.append({"field": "email_group_id", "old": a["email_group_id"], "new": body["email_group_id"]})
                if "crew_id" in body or "crew" in body:
                    k = crews.values(conn, a["stream_id"], body)
                    if k["crew_id"] != a["crew_id"]:
                        vals.update(k)
                        ch.append({"field": "crew", "old": a["crew"], "new": k["crew"]})
                if ch:
                    conn.execute(update(application).where(application.c.id == aid).values(
                        updated_at=now, updated_by=p.user_id, version=application.c.version + 1, **vals))
                    audit.write(conn, actor=p.user_id, entity_type="application", entity_id=aid, action="contacts_changed", changes=ch)
                    changed += 1
        return {"changed": changed}

    # ── SWCI register: ID, name, lead, delegates ─────────────────────

    def _active_users(self, conn) -> dict[str, str]:
        """login / name / email (lower) -> login, for active users; ambiguous names are left out."""
        out, dup = {}, set()
        for uid, name, email in conn.execute(select(app_user.c.user_id, app_user.c.display_name, app_user.c.email)
                                             .where(app_user.c.active == True)):  # noqa: E712
            for k in {uid.lower(), (name or "").lower(), (email or "").lower()} - {""}:
                if out.get(k, uid.lower()) != uid.lower():
                    dup.add(k)
                out[k] = uid.lower()
        return {k: v for k, v in out.items() if k not in dup}

    def _set_people(self, conn, p: Principal, aid: int, lead: str | None, delegates: list[str]) -> list[dict]:
        """Replace lead + delegates. The lead is the default assignee; delegates cover."""
        rows = conn.execute(select(swci_lead.c.user_id, swci_lead.c.is_default).where(swci_lead.c.application_id == aid)).all()
        was_lead = next((r[0] for r in rows if r[1]), None)
        was = sorted(r[0] for r in rows if not r[1])
        delegates = sorted(set(delegates) - {lead})
        if (was_lead, was) == (lead, delegates):
            return []
        now, keep = utcnow(), {r[0] for r in rows}
        want = set(delegates) | ({lead} if lead else set())
        if keep - want:
            conn.execute(delete(swci_lead).where(swci_lead.c.application_id == aid, swci_lead.c.user_id.in_(keep - want)))
        for u in want - keep:
            conn.execute(insert(swci_lead).values(application_id=aid, user_id=u, is_default=False, added_at=now, added_by=p.user_id))
        conn.execute(update(swci_lead).where(swci_lead.c.application_id == aid).values(is_default=False))
        if lead:
            conn.execute(update(swci_lead).where(swci_lead.c.application_id == aid, swci_lead.c.user_id == lead).values(is_default=True))
        return [{"field": f, "old": o, "new": n} for f, o, n in (("lead", was_lead, lead), ("delegates", was, delegates)) if o != n]

    def _save(self, conn, p: Principal, a, body: dict) -> tuple[int, list[dict]]:
        """Create (a is None) or update one SWCI on the caller's transaction; returns id and changes."""
        errs, vals = [], {}
        for k, label, n in (("swci", "SWCI ID", 60), ("name", "SWCI name", 200)):
            if k in body:
                v = (body[k] or "").strip() or None
                if not v:
                    errs.append(field_error(k, "%s is required" % label))
                elif v and len(v) > n:
                    errs.append(field_error(k, "At most %d characters" % n))
                elif k == "swci" and not SWCI_RE.match(v):
                    errs.append(field_error(k, "Letters, digits, dot, dash or underscore"))
                vals[k] = v
            elif a is None:
                errs.append(field_error(k, "%s is required" % label))
        for k, tbl in (("stream_id", team), ("email_group_id", email_group)):
            if k in body:
                if body[k] is not None and (a is None or body[k] != a[k]) and not conn.execute(
                        select(tbl.c.id).where(tbl.c.id == body[k], tbl.c.active == True)).first():  # noqa: E712
                    errs.append(field_error(k, "Choose an active one"))
                vals[k] = body[k]
        try:
            vals.update(crews.values(conn, vals["stream_id"] if "stream_id" in vals else (a or {}).get("stream_id"), body,
                                     None if a is None else dict(a)))
        except ValidationFailed as e:
            errs += e.details
        if vals.get("swci"):
            hit = conn.execute(select(application.c.id).where(func.lower(application.c.swci) == vals["swci"].lower())).scalar()
            if hit and (a is None or hit != a["id"]):
                errs.append(field_error("swci", "%s already exists" % vals["swci"]))
        changed = {k: v for k, v in vals.items() if a is None or a[k] != v}
        if a is None or set(changed) & {"swci", "name", "stream_id"}:
            p.require("application.write")
        elif not (self._can_manage(conn, p, a) or p.can("application.write")):
            raise Forbidden("Only admins and the leads of this SWCI's stream can change it.")
        lead, dels = None, None
        if "lead" in body or "delegates" in body:
            # Reading the current pair lets either be changed on its own.
            cur = [] if a is None else conn.execute(select(swci_lead.c.user_id, swci_lead.c.is_default)
                                                    .where(swci_lead.c.application_id == a["id"])).all()
            have = {r[0] for r in cur}
            lead = next((r[0] for r in cur if r[1]), None)
            dels = [r[0] for r in cur if not r[1]]
            active = set(self._active_users(conn).values())
            if "lead" in body:
                lead = (body["lead"] or "").strip().lower() or None
                if lead and lead not in active and lead not in have:
                    errs.append(field_error("lead", "Not an active Lego user"))
            if "delegates" in body:
                dels = list(dict.fromkeys(d.strip().lower() for d in body["delegates"] or [] if d.strip()))
                bad = [d for d in dels if d not in active and d not in have]
                if bad:
                    errs.append(field_error("delegates", "Not active Lego users: %s" % ", ".join(bad)))
            if lead and lead in (body.get("delegates") or []):
                errs.append(field_error("delegates", "The lead can't also be the delegate"))
            if dels and not lead:
                errs.append(field_error("lead", "Choose a lead before a delegate"))
        if errs:
            raise ValidationFailed("Please fix the highlighted fields.", errs)
        now = utcnow()
        if a is None:
            aid = conn.execute(insert(application).values(
                lifecycle="active", attributes="{}", created_at=now, created_by=p.user_id, updated_at=now, updated_by=p.user_id,
                version=1, **vals)).inserted_primary_key[0]
            ch = [{"field": k, "old": None, "new": v} for k, v in vals.items() if v is not None and k != "crew_id"]
        else:
            aid = a["id"]
            ch = [{"field": k, "old": a[k], "new": v} for k, v in changed.items() if k != "crew_id"]
        if dels is not None:
            ch += self._set_people(conn, p, aid, lead, dels)
        if ch:
            if a is not None:
                q = update(application).where(application.c.id == aid)
                if body.get("version") is not None:
                    q = q.where(application.c.version == int(body["version"]))
                if not conn.execute(q.values(updated_at=now, updated_by=p.user_id, version=application.c.version + 1, **changed)).rowcount:
                    raise Conflict("%s was changed by %s since you opened it. Reload and try again." % (a["swci"], a["updated_by"]))
            audit.write(conn, actor=p.user_id, entity_type="application", entity_id=aid, action="created" if a is None else "updated", changes=ch)
        return aid, ch

    def save_swci(self, p: Principal, app_id: int | None, body: dict) -> dict:
        if app_id is not None and body.get("version") is None:
            raise ValidationFailed("version is required.", [field_error("version", "is required")])
        try:
            with self.db.begin() as conn:
                a = self._app(conn, app_id) if app_id is not None else None
                aid, ch = self._save(conn, p, a, body)
        except IntegrityError:
            raise Conflict("That SWCI ID was just taken. Reload and try again.")
        return {"id": aid, "changed": bool(ch)}

    def delete_swci(self, p: Principal, app_id: int) -> None:
        p.require("application.write")
        if not self._is_admin(p):
            raise Forbidden("Only admins can delete a SWCI.")
        with self.db.begin() as conn:
            a = self._app(conn, app_id)
            used = {k: conn.execute(select(func.count()).select_from(t).where(t.c.application_id == app_id)).scalar() for k, t in (
                ("risk", risk_application), ("initiative row", initiative_item), ("priority", wp))}
            if any(used.values()):
                raise Conflict("%s can't be deleted: it has %s." % (a["swci"], ", ".join(
                    "%d %s%s" % (n, k if n == 1 else {"priority": "priorities"}.get(k, k + "s"), "") for k, n in used.items() if n)))
            for t in (swci_lead, application_access):
                conn.execute(delete(t).where(t.c.application_id == app_id))
            conn.execute(delete(application).where(application.c.id == app_id))
            audit.write(conn, actor=p.user_id, entity_type="application", entity_id=app_id, action="deleted",
                        changes=[{"field": "swci", "old": "%s %s" % (a["swci"], a["name"]), "new": None}])

    def paste_swcis(self, p: Principal, body: dict) -> dict:
        """Columns: SWCI ID, name, lead, delegate. With a header row they may be in any order."""
        p.require("application.write")
        make, commit = bool(body.get("create_people")), bool(body.get("commit"))
        if make:
            p.require("admin.users")
        text = body.get("text") or ""
        if len(text) > 1_000_000:
            raise ValidationFailed("That's too much to paste at once.", [field_error("text", "at most 1 MB")])
        first = text.split("\n", 1)[0]
        rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text, newline=""), csv.excel_tab if "\t" in first or "," not in first else csv.excel)]
        rows = [r for r in rows if any(r)]
        if not rows or len(rows) > 2001:
            raise ValidationFailed("Paste 1 to 2,000 rows.", [field_error("text", "no rows" if not rows else "too many rows")])
        names = {"swci": ("swci", "swciid", "id", "swcicode"), "name": ("name", "swciname", "application", "applicationname"),
                 "lead": ("lead", "swcilead", "owner"), "delegate": ("delegate", "swcidelegate", "deputy", "backup")}
        norm = [re.sub(r"[^a-z]", "", c.lower()) for c in rows[0]]
        col = {k: next((i for i, n in enumerate(norm) if n in alts), None) for k, alts in names.items()}
        if col["swci"] is not None and sum(v is not None for v in col.values()) > 1:
            body_rows, offset = rows[1:], 2
        else:
            col, body_rows, offset = {k: i for i, k in enumerate(("swci", "name", "lead", "delegate"))}, rows, 1
        out, sums, seen, new_people = [], {"create": 0, "update": 0, "unchanged": 0, "error": 0}, set(), {}
        conn = self.db.engine.connect()
        tx = conn.begin()
        try:
            now = utcnow()
            for n, r in enumerate(body_rows):
                v = {k: (r[i] if i is not None and i < len(r) else "") for k, i in col.items()}
                errors, action = [], "error"
                users = self._active_users(conn)
                people = {}
                for k in ("lead", "delegate"):
                    if not v[k]:
                        continue
                    u = users.get(v[k].lower())
                    if not u and make and LOGIN_RE.fullmatch(v[k]):
                        u = v[k].lower()
                        if conn.execute(select(app_user.c.id).where(func.lower(app_user.c.user_id) == u)).first():
                            errors.append("%s is deactivated" % v[k])
                            continue
                        new_people[u] = v[k]
                        conn.execute(insert(app_user).values(user_id=u, display_name=v[k], email=u if "@" in u else None, role="swci_lead",
                                                             active=True, created_at=now, created_by=p.user_id, updated_at=now,
                                                             updated_by=p.user_id, version=1))
                        audit.write(conn, actor=p.user_id, entity_type="user", entity_id=u, action="created",
                                    changes=[{"field": "role", "old": None, "new": "swci_lead"}], reason="SWCI list paste")
                    if not u:
                        errors.append("%s “%s” isn't a Lego user" % (k.capitalize(), v[k]))
                    people[k] = u
                if v["swci"].lower() in seen:
                    errors.append("%s is listed twice" % v["swci"])
                seen.add(v["swci"].lower())
                if not errors:
                    a = conn.execute(select(application).where(func.lower(application.c.swci) == v["swci"].lower())).mappings().first()
                    b: dict = {} if a else {"swci": v["swci"], "name": v["name"]}
                    if a and v["name"]:
                        b["name"] = v["name"]
                    if people.get("lead"):
                        b["lead"] = people["lead"]
                    if people.get("delegate"):
                        b["delegates"] = [people["delegate"]]
                    # _save checks everything before it writes, so a refused row leaves nothing behind.
                    try:
                        _, ch = self._save(conn, p, a, b)
                        action = "create" if a is None else "update" if ch else "unchanged"
                    except (ValidationFailed, Forbidden, Conflict) as exc:
                        errors = [d["message"] for d in (exc.details or [])] if isinstance(exc.details, list) and exc.details else [exc.message]
                sums[action] += 1
                out.append({"row": n + offset, "swci": v["swci"], "name": v["name"], "lead": v["lead"], "delegate": v["delegate"],
                            "action": action, "errors": errors})
            if commit:
                tx.commit()
            else:
                tx.rollback()
        except BaseException:
            tx.rollback()
            raise
        finally:
            conn.close()
        return {"rows": out, "summary": sums, "new_people": sorted(new_people), "committed": commit}

    # ── candidates: what could be prioritised ────────────────────────

    @staticmethod
    def _item_text(attrs: dict, sch: dict | None) -> tuple[str, list[dict]]:
        cols = [c for c in (sch or {}).get("columns", []) if c.get("active", True)]
        keys = [k for k in ((sch or {}).get("key_column") or "").split(",") if k]
        order = sorted(cols, key=lambda c: keys.index(c["key"]) if c["key"] in keys else len(keys))
        fields = []
        for c in order:
            v = attrs.get(c["key"])
            if v in (None, "", []):
                continue
            fields.append({"label": c["label"], "value": ", ".join(map(str, v)) if isinstance(v, list)
                           else ("Yes" if v else "No") if isinstance(v, bool) else str(v)})
        title = " · ".join(f["value"] for f in fields[:3]) or "Row"
        return title[:300], fields

    def _schemas(self, conn) -> dict[int, dict]:
        return {r["initiative_id"]: {"columns": json.loads(r["columns"]), "key_column": r["key_column"]}
                for r in conn.execute(select(initiative_schema)).mappings()}

    def _candidates(self, conn, p: Principal, app_id: int) -> list[dict]:
        out = []
        if not p.is_risk_member:
            q = (select(risk.c.id, risk.c.risk_key, risk.c.title, risk.c.due_date, risk.c.inherent_score, severity.c.label.label("sev"),
                        severity.c.rank, status.c.label.label("st"))
                 .select_from(risk.join(risk_application, risk_application.c.risk_id == risk.c.id)
                              .join(severity, severity.c.code == risk.c.severity_code).join(status, status.c.code == risk.c.status_code))
                 .where(risk_application.c.application_id == app_id, risk.c.archived_at.is_(None), status.c.is_open == True))  # noqa: E712
            sc = scope_condition(p)
            for r in conn.execute((q if sc is None else q.where(sc)).order_by(severity.c.rank.desc(), risk.c.due_date, risk.c.id)
                                  .limit(2000)).mappings():
                out.append({"kind": "risk", "ref_id": r["id"], "label": r["risk_key"], "title": r["title"], "source": "Risk",
                            "severity": r["sev"], "score": r["inherent_score"], "status": r["st"],
                            "due_date": r["due_date"].isoformat() if r["due_date"] else None})
        schemas = self._schemas(conn)
        # Rows of this application: its stream is the application's, so managing the application implies seeing them.
        # Risk team members see all rows; prioritise is still limited to initiatives they own.
        iq = select(initiative_item, initiative.c.name).select_from(
            initiative_item.join(initiative, initiative.c.id == initiative_item.c.initiative_id)).where(
            initiative_item.c.application_id == app_id, initiative_item.c.status != "done",
            initiative.c.active == True, initiative.c.archived_at.is_(None))  # noqa: E712
        sc = streams.initiatives(p)
        for r in conn.execute((iq if sc is None else iq.where(sc)).order_by(initiative.c.name, initiative_item.c.id).limit(2000)).mappings():
            title, _ = self._item_text(json.loads(r["attributes"] or "{}"), schemas.get(r["initiative_id"]))
            out.append({"kind": "item", "ref_id": r["id"], "label": r["name"], "title": title, "source": r["name"], "severity": None,
                        "score": None, "status": r["status"], "due_date": r["due_date"].isoformat() if r["due_date"] else None})
        return out

    # ── reads ────────────────────────────────────────────────────────

    def _visible_apps(self, conn, p: Principal):
        """Applications whose work the caller may look at: all for admins, a stream's for its people, SWCI leads their own."""
        return streams.apps(p)

    def overview(self, p: Principal) -> dict:
        with self.db.read() as conn:
            va, led, admin = self._visible_apps(conn, p), self._led(conn, p), self._is_admin(p)
            q = select(application).order_by(application.c.swci)
            apps = conn.execute(q if va is None else q.where(va)).mappings().all()
            mine, leads, t0 = self._my_apps(conn, p), self._leads(conn), today()

            def cnt(cond):
                return func.sum(case((cond, 1), else_=0))
            waiting = REPORTED + ("verify",)
            late = and_(wp.c.due_date < t0, wp.c.status.notin_(waiting))
            pr = {r["application_id"]: r for r in conn.execute(select(
                wp.c.application_id, func.count().label("open"), cnt(wp.c.status.in_(REPORTED)).label("signoff"),
                cnt(wp.c.status == "verify").label("verify"),
                cnt(wp.c.status == "blocked").label("blocked"), cnt(late).label("overdue"), func.min(wp.c.due_date).label("next"))
                .where(wp.c.state == "open").group_by(wp.c.application_id)).mappings()}
            done = dict(conn.execute(select(wp.c.application_id, func.count()).where(
                wp.c.state == "done", wp.c.signed_at >= utcnow() - timedelta(days=DONE_DAYS)).group_by(wp.c.application_id)).all())
            # How much there is to prioritise. Only counted for people inside the stream.
            rq = (select(risk_application.c.application_id, func.count()).select_from(
                risk_application.join(risk, risk.c.id == risk_application.c.risk_id).join(status, status.c.code == risk.c.status_code))
                .where(risk.c.archived_at.is_(None), status.c.is_open == True).group_by(risk_application.c.application_id))  # noqa: E712
            sc = scope_condition(p)
            risks = dict(conn.execute(rq if sc is None else rq.where(sc)).all())
            rows = dict(conn.execute(select(initiative_item.c.application_id, func.count()).where(
                initiative_item.c.application_id.isnot(None), initiative_item.c.status != "done")
                .group_by(initiative_item.c.application_id)).all())
            # Not prioritised yet: the same rows as _candidates, counted.
            taken = select(wp.c.id).where(wp.c.kind == "item", wp.c.state == "open", wp.c.ref_id == initiative_item.c.id,
                                          wp.c.application_id == initiative_item.c.application_id).exists()
            vi = streams.initiatives(p)
            tq = (select(initiative_item.c.application_id, func.count()).select_from(
                initiative_item.join(initiative, initiative.c.id == initiative_item.c.initiative_id)).where(
                initiative_item.c.application_id.isnot(None), initiative_item.c.status != "done", initiative.c.active == True,  # noqa: E712
                initiative.c.archived_at.is_(None), ~taken).group_by(initiative_item.c.application_id))
            todo = dict(conn.execute(tq if vi is None else tq.where(vi)).all())
            my_streams, team = streams.ids(conn, p), self._team(conn, p)
            items = []
            for a in apps:
                x = pr.get(a["id"])
                inside = va is None or a["stream_id"] in my_streams
                items.append({"id": a["id"], "swci": a["swci"], "name": a["name"], "crew": a["crew"], "stream_id": a["stream_id"],
                              "leads": leads.get(a["id"], []), "has_group": a["email_group_id"] is not None,
                              "can_manage": admin or a["stream_id"] in led or a["stream_id"] in team, "i_lead": a["id"] in mine,
                              "risks": int(risks.get(a["id"], 0)) if inside else 0, "rows": int(rows.get(a["id"], 0)) if inside else 0, "todo": int(todo.get(a["id"], 0)) if inside else 0,
                              "open": int(x["open"]) if x else 0, "signoff": int(x["signoff"] or 0) if x else 0,
                              "verify": int(x["verify"] or 0) if x else 0,
                              "blocked": int(x["blocked"] or 0) if x else 0, "overdue": int(x["overdue"] or 0) if x else 0,
                              "done": int(done.get(a["id"], 0)), "next_due": x["next"].isoformat() if x and x["next"] else None})
            return {"items": items, "can_manage_any": admin or bool(led) or bool(team), "leads_any": bool(mine),
                    "initiatives": self._initiatives(conn, p, va, vi)}

    def _initiatives(self, conn, p: Principal, va, vi) -> list[dict]:
        """Each open initiative the caller may see, with whose it is and where its work stands: what is still to
        prioritise, what the SWCI leads have yet to accept, are doing, are stuck on or have finished."""
        q = select(initiative.c.id, initiative.c.name, initiative.c.color, initiative.c.stream_id, initiative.c.target_date).where(
            initiative.c.active == True, initiative.c.archived_at.is_(None)).order_by(initiative.c.priority, initiative.c.name)  # noqa: E712
        inis = conn.execute(q if vi is None else q.where(vi)).mappings().all()
        if not inis:
            return []
        ids = [i["id"] for i in inis]
        owners: dict[int, list] = {}
        for i, u in conn.execute(select(initiative_owner.c.initiative_id, initiative_owner.c.user_id).where(
                initiative_owner.c.initiative_id.in_(ids)).order_by(initiative_owner.c.user_id)):
            owners.setdefault(i, []).append(u)
        me = p.user_id.lower()

        def cnt(cond):
            return func.sum(case((cond, 1), else_=0))
        # SQL Server allows no subquery inside an aggregate, so the open work is joined, not asked with EXISTS.
        given = wp.alias("given")
        rows_of = initiative_item.join(application, application.c.id == initiative_item.c.application_id).outerjoin(given, and_(
            given.c.kind == "item", given.c.state == "open", given.c.ref_id == initiative_item.c.id,
            given.c.application_id == initiative_item.c.application_id))
        free = given.c.id.is_(None)
        base = [initiative_item.c.initiative_id.in_(ids), initiative_item.c.status != "done"] + ([] if va is None else [va])
        rows = {r[0]: r for r in conn.execute(select(
            initiative_item.c.initiative_id, func.count(func.distinct(initiative_item.c.application_id)),
            cnt(free), cnt(and_(free, initiative_item.c.due_date < today()))).select_from(rows_of).where(*base)
            .group_by(initiative_item.c.initiative_id))}
        t0, waiting = today(), REPORTED + ("verify",)
        recent = and_(wp.c.state == "done", wp.c.signed_at >= utcnow() - timedelta(days=DONE_DAYS))
        wq = (select(initiative_item.c.initiative_id, cnt(and_(wp.c.state == "open", wp.c.status == "assigned")),
                     cnt(and_(wp.c.state == "open", wp.c.status == "in_progress")), cnt(and_(wp.c.state == "open", wp.c.status == "blocked")),
                     cnt(and_(wp.c.state == "open", wp.c.status.in_(waiting))),
                     cnt(and_(wp.c.state == "open", wp.c.due_date < t0, wp.c.status.notin_(waiting))), cnt(recent),
                     func.min(case((wp.c.state == "open", wp.c.due_date)))).select_from(
            wp.join(initiative_item, and_(wp.c.kind == "item", initiative_item.c.id == wp.c.ref_id))
            .join(application, application.c.id == wp.c.application_id))
            .where(initiative_item.c.initiative_id.in_(ids), or_(wp.c.state == "open", recent)).group_by(initiative_item.c.initiative_id))
        work = {r[0]: r for r in conn.execute(wq if va is None else wq.where(va))}
        out = []
        for i in inis:
            r, w = rows.get(i["id"]), work.get(i["id"])
            n = lambda x, k: int(x[k] or 0) if x else 0  # noqa: E731
            out.append({"id": i["id"], "name": i["name"], "color": i["color"], "stream_id": i["stream_id"],
                        "target_date": i["target_date"].isoformat() if i["target_date"] else None,
                        "owners": owners.get(i["id"], []), "mine": any(u.lower() == me for u in owners.get(i["id"], [])),
                        "swcis": n(r, 1), "todo": n(r, 2), "todo_late": n(r, 3),
                        "to_accept": n(w, 1), "in_progress": n(w, 2), "blocked": n(w, 3), "to_sign": n(w, 4),
                        "overdue": n(w, 5), "done": n(w, 6), "next_due": w[7].isoformat() if w and w[7] else None})
        return out

    def _out(self, conn, p: Principal, rows, *, detail: bool = False) -> list[dict]:
        rows = [dict(r) for r in rows]
        if not rows:
            return []
        led, admin, mine, t0 = self._led(conn, p), self._is_admin(p), self._my_apps(conn, p), today()
        seats, chases = self._team(conn, p), self._crews_led(conn, p)
        waiting = REPORTED + ("verify",)
        ext: dict[int, dict] = {}
        item_ids = [r["ref_id"] for r in rows if r["kind"] == "item"]
        for i in range(0, len(item_ids), 1000):
            for x in conn.execute(select(
                initiative_item.c.id, initiative_item.c.initiative_id, initiative_item.c.external_status, initiative_item.c.external_checked_at,
                initiative_item.c.external_checked_by, initiative_item.c.external_note).where(
                initiative_item.c.id.in_(item_ids[i:i + 1000]))).mappings():
                ext[x["id"]] = dict(x)
        # Initiatives the caller is on: asked once, not per row.
        owned = {i for i, in conn.execute(select(initiative_owner.c.initiative_id).where(func.lower(initiative_owner.c.user_id) == p.user_id.lower()))}
        mine_streams = streams.ids(conn, p) if owned else set()
        out = []
        for r in rows:
            # Stream risk leads / admins run the SWCI board. Risk team may prioritise
            # and verify, but assignments (Accept) are SWCI leads only; sign-off is leads.
            lead = admin or (r["stream_id"] is not None and r["stream_id"] in led)
            own = r["kind"] == "item" and ext.get(r["ref_id"], {}).get("initiative_id") in owned and (r["stream_id"] is None or r["stream_id"] in mine_streams)
            team = r["stream_id"] in seats
            manage = lead or own or team
            swci = r["application_id"] in mine
            reported = r["state"] == "open" and r["status"] in REPORTED
            verifying = r["state"] == "open" and r["status"] == "verify"
            e = ext.get(r["ref_id"]) if r["kind"] == "item" else None
            closed_ext = r["state"] == "done" and r["kind"] == "item" and (e or {}).get("external_status") == "closed"
            out.append({
                "id": r["id"], "application": {"id": r["application_id"], "swci": r["swci"], "name": r["app_name"], "crew": r["crew"]},
                "stream_id": r["stream_id"], "kind": r["kind"], "ref_id": r["ref_id"], "label": r["label"], "title": r["title"],
                "rank": r["rank"], "assignee": r["assignee"], "due_date": r["due_date"].isoformat(), "note": r["note"], "state": r["state"], "status": r["status"],
                "overdue": r["state"] == "open" and r["due_date"] < t0 and r["status"] not in waiting,
                "assigned_by": r["assigned_by"], "assigned_at": _iso(r["assigned_at"]), "status_by": r["status_by"],
                "status_at": _iso(r["status_at"]), "signed_by": r["signed_by"], "signed_at": _iso(r["signed_at"]), "version": r["version"],
                "external_status": (e or {}).get("external_status"),
                "external_checked_at": _iso((e or {}).get("external_checked_at")),
                "external_checked_by": (e or {}).get("external_checked_by"),
                "external_note": (e or {}).get("external_note"),
                "can_manage": manage,
                # The caller's own: on an initiative they are assigned, or a risk they gave out themselves.
                "initiative_id": (e or {}).get("initiative_id"),
                "mine": ext.get(r["ref_id"], {}).get("initiative_id") in owned if r["kind"] == "item" else (r["assigned_by"] or "").lower() == p.user_id.lower(),
                "can_report": r["state"] == "open" and (swci or lead),
                "reported_status": r["reported_status"],
                "can_chase": r["state"] == "open" and r["status"] in CHASEABLE and (manage or r.get("crew_id") in chases),
                "can_undo_verify": closed_ext and (lead or team or own),
                # Newly prioritised: only that SWCI's leads accept or send back — not the Risk team.
                "can_ack": r["state"] == "open" and r["status"] == "assigned" and swci,
                "can_sign": reported and lead and (r["status_by"] or "").lower() != p.user_id.lower(),
                "can_verify": verifying and (lead or team or own),
                "can_complete": verifying and (lead or team or own) and (e or {}).get("external_status") == "closed"})
        # Latest word on progress for list views, not what the risk team sent out.
        ids = [r["id"] for r in rows]
        last: dict[int, str] = {}
        if len(ids) > 4000:         # cheaper to read the last comment of each once than to ask for them by the thousand
            want = set(ids)
            newest = select(func.max(work_update.c.id)).where(work_update.c.comment.isnot(None), work_update.c.action.notin_(QUIET_ACTIONS)).group_by(
                work_update.c.priority_id).subquery()
            for pid, text in conn.execute(select(work_update.c.priority_id, work_update.c.comment).where(work_update.c.id.in_(select(newest)))).all():
                if pid in want:
                    last[pid] = text
        else:
            for i in range(0, len(ids), 1000):
                for u in conn.execute(select(work_update.c.priority_id, work_update.c.comment).where(
                        work_update.c.priority_id.in_(ids[i:i + 1000]), work_update.c.comment.isnot(None),
                        work_update.c.action.notin_(QUIET_ACTIONS)).order_by(work_update.c.id)).all():
                    last[u[0]] = u[1]
        chased: dict[int, list] = {}
        for i in range(0, len(ids), 1000):
            for pid, n, at in conn.execute(select(work_update.c.priority_id, func.count(), func.max(work_update.c.at)).where(
                    work_update.c.priority_id.in_(ids[i:i + 1000]), work_update.c.action == "chased").group_by(work_update.c.priority_id)).all():
                chased[pid] = [n, at]
        for o in out:
            o["last_comment"] = last.get(o["id"])
            n, at = chased.get(o["id"], [0, None])
            o["chased"], o["chased_at"] = n, _iso(at)
        return out

    def _select(self):
        return select(wp, application.c.swci, application.c.name.label("app_name"), application.c.crew, application.c.crew_id, application.c.stream_id).select_from(
            wp.join(application, application.c.id == wp.c.application_id))

    def items(self, p: Principal, app_id: int | None = None, *, only: str = "", person: str = "", done: bool = True) -> dict:
        """What is prioritised and the caller may see: open work and, with ``done``, what finished recently.
        only="attention": to sign off, to verify or blocked. ``person``: what is theirs to do."""
        with self.db.read() as conn:
            va = self._visible_apps(conn, p)
            q = self._select()
            recent = and_(wp.c.state == "done", wp.c.signed_at >= utcnow() - timedelta(days=DONE_DAYS))
            if only == "attention":
                q = q.where(wp.c.state == "open", wp.c.status.in_((*REPORTED, "verify", "blocked")))
            else:
                q = q.where(or_(wp.c.state == "open", recent) if done else wp.c.state == "open")
            if person:
                lead_of = select(swci_lead.c.application_id).where(func.lower(swci_lead.c.user_id) == person.lower(), swci_lead.c.is_default == True)  # noqa: E712
                q = q.where(or_(func.lower(wp.c.assignee) == person.lower(), and_(wp.c.assignee.is_(None), wp.c.application_id.in_(lead_of))))
            if va is not None:
                q = q.where(va)
            if app_id is not None:
                q = q.where(wp.c.application_id == app_id)
            rows = conn.execute(q.order_by(wp.c.state.desc(), wp.c.due_date, wp.c.rank, wp.c.id).limit(MAX_ITEMS)).mappings().all()
            return {"items": self._out(conn, p, rows), "statuses": STATUSES, "done_days": DONE_DAYS, "truncated": len(rows) == MAX_ITEMS}

    def app_view(self, p: Principal, app_id: int) -> dict:
        with self.db.read() as conn:
            a = self._app(conn, app_id)
            lead = app_id in self._my_apps(conn, p)
            if not (lead or self._is_admin(p) or self._in_stream(conn, p, a)):
                raise NotFound("Application not found, or its work is not visible to you.")
            manage = self._can_manage(conn, p, a)
            g = conn.execute(select(email_group.c.name).where(email_group.c.id == a["email_group_id"])).scalar() if a["email_group_id"] else None
            cand = []
            if manage:
                taken = {(r[0], r[1]) for r in conn.execute(select(wp.c.kind, wp.c.ref_id).where(
                    wp.c.application_id == app_id, wp.c.state == "open"))}
                cand = [c for c in self._candidates(conn, p, app_id) if (c["kind"], c["ref_id"]) not in taken]
            out = {"application": {"id": a["id"], "swci": a["swci"], "name": a["name"], "crew": a["crew"], "stream_id": a["stream_id"],
                                   "email_group": g}, "leads": self._leads(conn, app_id).get(app_id, []),
                   "can_manage": manage, "i_lead": lead, "candidates": cand}
        out.update(self.items(p, app_id))
        return out

    def _load(self, conn, p: Principal, pid: int) -> dict:
        va = self._visible_apps(conn, p)
        q = self._select().where(wp.c.id == pid, wp.c.state != "withdrawn")
        r = conn.execute(q if va is None else q.where(va)).mappings().first()
        if not r:
            raise NotFound("Not found, or not visible to you.")
        return dict(r)

    def detail(self, p: Principal, pid: int) -> dict:
        with self.db.read() as conn:
            r = self._load(conn, p, pid)
            o = self._out(conn, p, [r])[0]
            o["leads"] = self._leads(conn, r["application_id"]).get(r["application_id"], [])
            o["updates"] = [{"at": _iso(u["at"]), "actor": u["actor"], "action": u["action"], "status": u["status"], "comment": u["comment"]}
                            for u in conn.execute(select(work_update).where(work_update.c.priority_id == pid)
                                                  .order_by(work_update.c.id.desc())).mappings()]
            o["subject"] = self._subject(conn, p, r)
            o["names"] = self._people_names(conn, [o], [u["actor"] for u in o["updates"]])
            o["mentionable"] = self._mentionable(conn, r)
            return o

    def _mentionable(self, conn, r: dict) -> list[dict]:
        """Who may be @mentioned on an item: the people who can see it and work on it. Never the whole directory."""
        crew_id = conn.execute(select(application.c.crew_id).where(application.c.id == r["application_id"])).scalar()
        users = {x["user_id"].lower() for x in self._leads(conn, r["application_id"]).get(r["application_id"], [])}
        if r["stream_id"]:
            users |= {u.lower() for (u,) in conn.execute(select(team_member.c.user_id).where(team_member.c.team_id == r["stream_id"]))}
        if crew_id:
            users |= {u.lower() for (u,) in conn.execute(select(crew_member.c.user_id).where(crew_member.c.crew_id == crew_id))}
        users |= {u.lower() for (u,) in conn.execute(select(work_update.c.actor).where(
            work_update.c.priority_id == r["id"], work_update.c.action == "discussed")).all()}
        users |= {r["assigned_by"].lower()} if r["assigned_by"] else set()
        return [{"user_id": u.lower(), "display_name": n} for u, n in conn.execute(
            select(app_user.c.user_id, app_user.c.display_name).where(func.lower(app_user.c.user_id).in_(sorted(users) or [""]),
                                                                    app_user.c.active == True).order_by(app_user.c.display_name))]  # noqa: E712

    def discuss(self, p: Principal, pid: int, text: str | None) -> dict:
        """A comment on an item, from anyone who can see it. @login tells that person; the SWCI lead, whoever
        prioritised it and earlier commenters hear about it too. It is talk, so it never counts as progress or in a score."""
        text = self._note(text, 2000)
        if not text:
            raise ValidationFailed("Write a comment.", [field_error("body", "Required")])
        with self.db.begin() as conn:
            r = self._load(conn, p, pid)
            people = {x["user_id"] for x in self._mentionable(conn, r)}
            named = {m.lower().rstrip(".-") for m in MENTION.findall(text)} & people
            talked = {u.lower() for (u,) in conn.execute(select(work_update.c.actor).where(
                work_update.c.priority_id == pid, work_update.c.action == "discussed")).all()}
            self._log(conn, pid, p, "discussed", r["status"], text)
            audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=pid, action="commented", reason=text[:1000])
            where = "%s · %s" % (r["swci"], r["label"])
            me = conn.execute(select(app_user.c.display_name).where(func.lower(app_user.c.user_id) == p.user_id.lower())).scalar() or p.display_name
            notify(conn, named, kind="work", risk_id=None, actor=p.user_id, title="%s mentioned you · %s" % (me, where), body=text[:1000])
            rest = ({u.lower() for u in self._who(conn, r)} | talked | ({r["assigned_by"].lower()} if r["assigned_by"] else set())) & people
            notify(conn, rest - named, kind="work", risk_id=None, actor=p.user_id, title="%s commented · %s" % (me, where), body=text[:1000])
        return self.detail(p, pid)

    def _subject(self, conn, p: Principal, r: dict) -> dict | None:
        """Read-only snapshot. None when the item left this application (moved, archived, deleted):
        a SWCI lead must not keep reading something that is no longer theirs."""
        if r["kind"] == "risk":
            x = conn.execute(select(risk, severity.c.label.label("sev"), status.c.label.label("st")).select_from(
                risk.join(risk_application, and_(risk_application.c.risk_id == risk.c.id,
                                                 risk_application.c.application_id == r["application_id"]))
                .join(severity, severity.c.code == risk.c.severity_code).join(status, status.c.code == risk.c.status_code))
                .where(risk.c.id == r["ref_id"], risk.c.archived_at.is_(None))).mappings().first()
            if not x:
                return None
            sc = scope_condition(p)
            can_open = not p.restricted and (sc is None or bool(conn.execute(select(risk.c.id).where(risk.c.id == x["id"], sc)).first()))
            return {"title": x["title"], "href": "/risks/%d" % x["id"] if can_open else None, "description": x["description"], "fields": [
                {"label": k, "value": str(v)} for k, v in (("Severity", x["sev"]), ("Status", x["st"]), ("Risk due date", x["due_date"]),
                                                           ("Remediation plan", x["remediation_plan"])) if v]}
        x = conn.execute(select(initiative_item).where(
            initiative_item.c.id == r["ref_id"], initiative_item.c.application_id == r["application_id"])).mappings().first()
        if not x:
            return None
        title, fields = self._item_text(json.loads(x["attributes"] or "{}"), self._schemas(conn).get(x["initiative_id"]))
        inside = self._in_stream(conn, p, {"stream_id": r["stream_id"]})
        return {"title": title, "href": "/initiatives/%d" % x["initiative_id"] if inside else None, "description": None, "fields": fields}

    # ── risk lead actions ────────────────────────────────────────────

    @staticmethod
    def _date(v, where="due_date") -> date:
        try:
            d = date.fromisoformat(str(v)[:10])
        except ValueError:
            raise ValidationFailed("Choose a date.", [field_error(where, "Use YYYY-MM-DD")])
        if d < today():
            raise ValidationFailed("The date can't be in the past.", [field_error(where, "Choose today or later")])
        if d > today() + timedelta(days=730):
            raise ValidationFailed("That date is too far away.", [field_error(where, "At most 2 years ahead")])
        return d

    @staticmethod
    def _note(v, n=1000) -> str | None:
        v = (v or "").strip()
        if len(v) > n:
            raise ValidationFailed("That text is too long.", [field_error("comment", "at most %d characters" % n)])
        return v or None

    def _log(self, conn, pid: int, p: Principal, action: str, st: str | None = None, comment: str | None = None) -> None:
        conn.execute(insert(work_update).values(priority_id=pid, at=utcnow(), actor=p.user_id, action=action, status=st, comment=comment))

    def _people(self, conn, app_id: int) -> list[str]:
        return [x["user_id"] for x in self._leads(conn, app_id).get(app_id, []) if x["active"]]

    def _who(self, conn, r: dict) -> list[str]:
        """The lead an item is for. If they left or were deactivated, every lead, so it is never orphaned."""
        all_leads = self._people(conn, r["application_id"])
        return [r["assignee"]] if r["assignee"] in all_leads else all_leads

    def _assignee(self, conn, app_id: int, value, where: str = "assignee") -> str | None:
        v = (value or "").strip().lower()
        if not v:
            return None
        if v not in self._people(conn, app_id):
            raise ValidationFailed("Choose one of the SWCI leads.", [field_error(where, "Not an active SWCI lead of this application")])
        return v

    def prioritise(self, p: Principal, app_id: int, body: dict) -> dict:
        entries = body.get("entries") or []
        if not entries:
            raise ValidationFailed("Choose at least one item.", [field_error("entries", "nothing selected")])
        due, note = self._date(body.get("due_date")), self._note(body.get("note"))
        dates = [self._date(e["due_date"], "entries.%d.due_date" % i) if e.get("due_date") else due for i, e in enumerate(entries)]
        with self.db.begin() as conn:
            a = self._app(conn, app_id)
            self._need_manage(conn, p, a, entries=entries)
            cand = {(c["kind"], c["ref_id"]): c for c in self._candidates(conn, p, app_id)}
            n = conn.execute(select(func.count(), func.max(wp.c.rank)).where(wp.c.application_id == app_id, wp.c.state == "open")).first()
            if n[0] + len(entries) > MAX_OPEN:
                raise ValidationFailed("An application can have at most %d open priorities." % MAX_OPEN, [field_error("entries", "too many")])
            rank, now, ids = n[1] or 0, utcnow(), []
            default = next((x["user_id"] for x in self._leads(conn, app_id).get(app_id, []) if x["is_default"] and x["active"]), None)
            base = self._assignee(conn, app_id, body.get("assignee")) or default
            told: dict[str, list[date]] = {}
            for i, (e, due) in enumerate(zip(entries, dates)):
                who = self._assignee(conn, app_id, e.get("assignee"), "entries.%d.assignee" % i) or base
                c = cand.get((e.get("kind"), e.get("ref_id")))
                if not c:
                    raise NotFound("Some of those items are closed, no longer on this application, or not visible to you. Reload and try again.")
                rank += 1
                try:
                    pid = conn.execute(insert(wp).values(
                        application_id=app_id, kind=c["kind"], ref_id=c["ref_id"], label=c["label"][:200], title=c["title"][:300], rank=rank,
                        due_date=due, original_due=due, agreed_due=due, note=note, state="open", status="assigned", assignee=who, assigned_by=p.user_id, assigned_at=now,
                        version=1)).inserted_primary_key[0]
                except IntegrityError:
                    raise Conflict("%s is already prioritised." % c["label"])
                self._log(conn, pid, p, "assigned", "assigned", note)
                ids.append(pid)
                audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=pid, action="created", changes=[
                    {"field": "application", "old": None, "new": a["swci"]}, {"field": "item", "old": None, "new": "%s %s" % (c["label"], c["title"])},
                    {"field": "due_date", "old": None, "new": due.isoformat()},
                    {"field": "assignee", "old": None, "new": who}], reason=note)
                for u in self._who(conn, {"application_id": app_id, "assignee": who}):
                    told.setdefault(u, []).append(due)
            for u, ds in told.items():
                notify(conn, [u], kind="work", risk_id=None, actor=p.user_id, title="%s · %d item%s for you, %s %s" % (
                    a["swci"], len(ds), "" if len(ds) == 1 else "s", "by" if len(set(ds)) == 1 else "first due", min(ds).isoformat()), body=note)
            made = [dict(x) for x in conn.execute(select(wp.c.id, wp.c.application_id, wp.c.assignee).where(wp.c.id.in_(ids))).mappings()]
            # In Lego at once; the email waits for "Notify SWCI leads" (only what changed since they were last emailed).
            return {"ids": ids, "notified": sorted(told), "emailed": []}

    def _cas(self, conn, r: dict, version, vals: dict) -> None:
        if version is None:
            raise ValidationFailed("version is required.", [field_error("version", "is required")])
        res = conn.execute(update(wp).where(wp.c.id == r["id"], wp.c.version == int(version), wp.c.state == "open").values(
            version=r["version"] + 1, **vals))
        if not res.rowcount:
            raise Conflict("This item was changed by someone else. Reload and try again.")

    def change(self, p: Principal, pid: int, body: dict) -> dict:
        with self.db.begin() as conn:
            r = self._load(conn, p, pid)
            if not self._can_manage_priority(conn, p, r):
                raise Forbidden("Only admins, stream leads, or the initiative's assignee can do this.")
            vals = {}
            if body.get("due_date") and str(body["due_date"])[:10] != r["due_date"].isoformat():
                vals["due_date"] = self._date(body["due_date"])
                # Moving a date that hasn't passed is a new agreement; moving one that has doesn't undo being late.
                if today() <= (r["agreed_due"] or r["due_date"]):
                    vals["agreed_due"] = vals["due_date"]
            if "note" in body:
                vals["note"] = self._note(body["note"])
            if body.get("assignee"):
                vals["assignee"] = self._assignee(conn, r["application_id"], body["assignee"])
            ch = audit.diff(r, vals, [k for k in vals if k != "agreed_due"])
            if ch:
                self._cas(conn, r, body.get("version"), vals)
                self._log(conn, pid, p, "changed", None, "; ".join(
                    "Due %s → %s" % (c["old"], c["new"]) if c["field"] == "due_date" else
                    "Lead %s → %s" % (c["old"] or "all", c["new"]) if c["field"] == "assignee" else "Note: %s" % (c["new"] or "removed") for c in ch)[:2000])
                audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=pid, action="updated", changes=ch)
                now_for = dict(r, **vals)
                if any(c["field"] == "assignee" for c in ch):
                    # The new lead needs to know, and so does the one who can stop.
                    notify(conn, [vals["assignee"]], kind="work", risk_id=None, actor=p.user_id, title="%s · %s is now yours, due %s" % (
                        r["swci"], r["label"], now_for["due_date"].isoformat()), body=r["title"])
                    notify(conn, set(self._who(conn, r)) - {vals["assignee"]}, kind="work", risk_id=None, actor=p.user_id,
                           title="%s · %s was given to %s" % (r["swci"], r["label"], vals["assignee"]), body=r["title"])
                elif "due_date" in vals:
                    notify(conn, self._who(conn, now_for), kind="work", risk_id=None, actor=p.user_id,
                           title="%s · %s is now due %s" % (r["swci"], r["label"], vals["due_date"].isoformat()), body=r["title"])
        return self.detail(p, pid)

    def reorder(self, p: Principal, app_id: int, ids: list[int]) -> dict:
        with self.db.begin() as conn:
            self._need_manage(conn, p, self._app(conn, app_id))
            have = {r[0] for r in conn.execute(select(wp.c.id).where(wp.c.application_id == app_id, wp.c.state == "open"))}
            if set(ids) != have or len(ids) != len(have):
                raise Conflict("The list changed while you were reordering. Reload and try again.")
            for i, pid in enumerate(ids):
                conn.execute(update(wp).where(wp.c.id == pid).values(rank=i + 1))
            audit.write(conn, actor=p.user_id, entity_type="application", entity_id=app_id, action="work_reordered",
                        changes=[{"field": "order", "old": None, "new": ids}])
        return {"ok": True}

    def withdraw(self, p: Principal, pid: int, body: dict) -> None:
        with self.db.begin() as conn:
            r = self._load(conn, p, pid)
            if not self._can_manage_priority(conn, p, r):
                raise Forbidden("Only admins, stream leads, or the initiative's assignee can do this.")
            why = self._note(body.get("comment"))
            self._cas(conn, r, body.get("version"), {"state": "withdrawn"})
            self._log(conn, pid, p, "withdrawn", None, why)
            audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=pid, action="withdrawn",
                        changes=[{"field": "state", "old": "open", "new": "withdrawn"}], reason=why)
            notify(conn, self._who(conn, r), kind="work", risk_id=None, actor=p.user_id,
                   title="%s · %s is no longer a priority" % (r["swci"], r["label"]), body=why or r["title"])

    def withdraw_many(self, p: Principal, body: dict) -> dict:
        """Pull back many at once (prioritised by mistake): each goes back to To prioritise, one reason for all.
        Each item on its own, with the same checks as one at a time, so one that changed meanwhile doesn't stop the rest."""
        refs = body.get("items") or []
        if not refs or len(refs) > 500:
            raise ValidationFailed("Choose 1 to 500 items.", [field_error("items", "1 to 500 items")])
        done, failed = [], []
        for ref in refs:
            try:
                self.withdraw(p, int(ref["id"]), {"version": ref.get("version"), "comment": body.get("comment")})
                done.append(int(ref["id"]))
            except (Conflict, Forbidden, NotFound, ValidationFailed) as e:
                failed.append({"id": int(ref["id"]), "error": e.message})
        return {"done": done, "failed": failed}

    # ── my work, and alerts from the risk team ───────────────────────

    def _people_names(self, conn, items: list[dict], extra=()) -> dict[str, str]:
        want = {x[k].lower() for x in items for k in ("assignee", "assigned_by", "status_by", "signed_by") if x.get(k)} | {u.lower() for u in extra}
        return {u.lower(): n for u, n in conn.execute(select(app_user.c.user_id, app_user.c.display_name)) if u.lower() in want}

    def mine(self, p: Principal) -> dict:
        """What the risk team prioritised for the SWCIs this person leads or covers, with the names needed to show it."""
        with self.db.read() as conn:
            apps = self._my_apps(conn, p)
            rows = conn.execute(self._select().where(wp.c.application_id.in_(apps or [-1]), or_(wp.c.state == "open", and_(
                wp.c.state == "done", wp.c.signed_at >= utcnow() - timedelta(days=DONE_DAYS)))).order_by(wp.c.due_date, wp.c.rank, wp.c.id)
            ).mappings().all()
            items = self._out(conn, p, rows)
            leads = self._leads(conn)
            mine = conn.execute(select(application).where(application.c.id.in_(apps or [-1])).order_by(application.c.swci)).mappings().all()
            return {"items": items, "names": self._people_names(conn, items), "swcis": [
                {"id": a["id"], "swci": a["swci"], "name": a["name"], "role": "lead" if any(
                    l["is_default"] and l["user_id"] == p.user_id.lower() for l in leads.get(a["id"], [])) else "delegate",
                 "people": [{"display_name": l["display_name"], "is_default": l["is_default"]} for l in leads.get(a["id"], [])]} for a in mine]}

    def _alerted(self, conn, p: Principal, body: dict) -> tuple[list[int], dict[str, list[dict]]]:
        """The SWCIs of an alert and, per SWCI lead, their open items in them (only ``items``, when given)."""
        ids = list(dict.fromkeys(body.get("application_ids") or []))
        if not ids or len(ids) > 500:
            raise ValidationFailed("Choose 1 to 500 SWCIs.", [field_error("application_ids", "choose some SWCIs")])
        only = {int(x) for x in body.get("items") or []}
        per: dict[str, list[dict]] = {}
        for aid in ids:
            a = self._app(conn, aid)
            self._need_manage(conn, p, a)
            for r in self._email_rows(conn, aid, None):
                if only and r["id"] not in only:
                    continue
                for u in self._who(conn, r):
                    per.setdefault(u, []).append(r)
        return ids, per

    def alert_preview(self, p: Principal, body: dict) -> dict:
        """The email an alert would send, as the first lead would get it, with everyone it would go to."""
        msg = self._note(body.get("message"))
        with self.db.read() as conn:
            ids, per = self._alerted(conn, p, body)
            s = mail_settings(conn)
            rows = list({r["id"]: r for xs in per.values() for r in xs}.values())
            to: dict[str, str] = {}
            for aid in ids:
                xs = [r for r in rows if r["application_id"] == aid]
                if xs:
                    to.update(self._recipients(conn, self._app(conn, aid), xs))
            first = min(per) if per else None
            name = first and (conn.execute(select(app_user.c.display_name).where(func.lower(app_user.c.user_id) == first)).scalar() or first)
        mail = self.work_mail(per[first] if first else [], "alert", base=s["base"], preview=True, by=p.display_name, said=msg) if first else \
            {"subject": "Lego · alert", "html": "", "text": ""}
        return dict(mail, recipients=[{"email": e, "name": n} for e, n in sorted(to.items())], leads=len(per), sample=name,
                    blocked="Nothing open to alert about." if not rows else "No one to send to: these SWCIs have no lead with an email." if not to
                    else OFF if not s["on"] else None)

    def alert(self, p: Principal, body: dict) -> dict:
        """Alert: each SWCI lead gets one notice in Lego covering all their open items in the chosen SWCIs, and with
        ``email`` also an email of them with the message."""
        msg, t0 = self._note(body.get("message")), today()
        with self.db.begin() as conn:
            ids, per = self._alerted(conn, p, body)
            told = []
            for u, rows in sorted(per.items()):
                late = sum(1 for r in rows if r["due_date"] < t0)
                title = "%d item%s to work on%s, next due %s" % (len(rows), "" if len(rows) == 1 else "s", " (%d overdue)" % late if late else "",
                                                                 min(r["due_date"] for r in rows).isoformat())
                if notify(conn, [u], kind="work", risk_id=None, actor=p.user_id, title=title,
                          body=msg or "; ".join("%s %s" % (r["swci"], r["label"]) for r in rows[:8])):
                    told.append(u)
            for pid in {r["id"] for rows in per.values() for r in rows}:
                self._log(conn, pid, p, "alerted", None, msg)
            audit.write(conn, actor=p.user_id, entity_type="application", entity_id=ids[0], action="work_alerted", changes=[
                {"field": "applications", "old": None, "new": ids}, {"field": "people", "old": None, "new": told}], reason=msg)
            rows = list({r["id"]: r for xs in per.values() for r in xs}.values())
            emailed = self._queue(conn, p, "alert", rows, override=True) if body.get("email") else []
            return {"notified": told, "items": len(rows), "emailed": emailed}

    # ── SWCI lead reports, risk lead signs off ───────────────────────

    def acknowledge(self, p: Principal, pid: int, body: dict) -> dict:
        """SWCI lead accepts a new priority (starts work) or sends it back to the risk team."""
        accept, comment = bool(body.get("accept")), self._note(body.get("comment"), 2000)
        with self.db.begin() as conn:
            r = self._load(conn, p, pid)
            # Assignments are for the SWCI leads — Risk team prioritises and signs off, they don't Accept.
            if r["application_id"] not in self._my_apps(conn, p):
                raise Forbidden("Only this application's SWCI leads can accept or send back a new priority.")
            if r["state"] != "open" or r["status"] != "assigned":
                raise Conflict("This item isn't waiting for the SWCI lead to accept it.")
            if not accept and not comment:
                raise ValidationFailed("Say why you are sending it back.", [
                    field_error("comment", "A reason is required to send it back")])
            now = utcnow()
            if accept:
                self._cas(conn, r, body.get("version"), {"status": "in_progress", "status_by": p.user_id, "status_at": now})
                self._log(conn, pid, p, "accepted", "in_progress", comment)
                audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=pid, action="accepted",
                            changes=[{"field": "status", "old": "assigned", "new": "in_progress"}], reason=comment)
                notify(conn, {r["assigned_by"]} | self._stream_leads(conn, r["stream_id"]), kind="work", risk_id=None,
                       actor=p.user_id, title="%s · %s accepted" % (r["swci"], r["label"]), body=comment or r["title"])
            else:
                self._cas(conn, r, body.get("version"), {"state": "withdrawn"})
                self._log(conn, pid, p, "sent_back", None, comment)
                audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=pid, action="sent_back",
                            changes=[{"field": "state", "old": "open", "new": "withdrawn"}], reason=comment)
                notify(conn, {r["assigned_by"]} | self._stream_leads(conn, r["stream_id"]), kind="work", risk_id=None,
                       actor=p.user_id, title="%s · %s sent back" % (r["swci"], r["label"]), body=comment)
                return {"id": pid, "state": "withdrawn", "gone": True}
        return self.detail(p, pid)

    def report(self, p: Principal, pid: int, body: dict) -> dict:
        st, comment = body.get("status"), self._note(body.get("comment"), 2000)
        with self.db.begin() as conn:
            r = self._load(conn, p, pid)
            if not (r["application_id"] in self._my_apps(conn, p) or self._can_manage(conn, p, r)):
                raise Forbidden("Only this application's SWCI leads and risk leads can update its work.")
            reportable = {k: v for k, v in STATUSES.items() if k != "verify"}
            if st not in reportable:
                raise ValidationFailed("Choose a status.", [field_error("status", "unknown status")])
            if st in NEED_COMMENT and not comment:
                raise ValidationFailed("Add a comment.", [field_error(
                    "comment", "Say what is blocking it" if st == "blocked" else "Say why it isn't needed")])
            # An initiative row the SWCI lead reports finished goes straight to the Risk team's Verify queue (no separate
            # sign-off): what they reported is kept in reported_status. Prioritised risks still wait for a lead's sign-off.
            to_verify = r["kind"] == "item" and st in REPORTED
            now_st = "verify" if to_verify else st
            was = r["reported_status"] if r["status"] == "verify" else r["status"]
            if st == was and not comment:
                raise ValidationFailed("Nothing to save.", [field_error("comment", "Change the status or add a comment")])
            vals = {"status": now_st, "reported_status": st if to_verify else None}
            if st != was:
                vals.update(status_by=p.user_id, status_at=utcnow())
            self._cas(conn, r, body.get("version"), vals)
            self._log(conn, pid, p, "status" if st != was else "comment", st, comment)
            audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=pid,
                        action="status_changed" if st != was else "commented",
                        changes=[{"field": "status", "old": r["status"], "new": now_st}] + ([{"field": "reported", "old": None, "new": st}] if to_verify else []),
                        reason=comment)
            if st != was and (st in REPORTED or st == "blocked"):
                to = {r["assigned_by"]} | self._stream_leads(conn, r["stream_id"]) | (self._verifiers(conn, r) if to_verify else set())
                notify(conn, to, kind="work", risk_id=None, actor=p.user_id, title="%s · %s: %s%s" % (
                    r["swci"], r["label"], STATUSES[st], " — please verify externally" if to_verify else " — please sign off" if st in REPORTED else ""), body=comment)
        return self.detail(p, pid)

    def _verifiers(self, conn, r) -> set[str]:
        """Who checks an initiative row in the external system: the initiative's assignees (Risk team)."""
        if r["kind"] != "item":
            return set()
        iid = conn.execute(select(initiative_item.c.initiative_id).where(initiative_item.c.id == r["ref_id"])).scalar()
        return {u for u, in conn.execute(select(initiative_owner.c.user_id).where(initiative_owner.c.initiative_id == iid))} if iid else set()

    def report_many(self, p: Principal, body: dict) -> dict:
        """A SWCI lead sets the same status on many items at once (one comment for all). Each item on its own, with
        the same checks as one at a time, so one that changed meanwhile doesn't stop the rest."""
        refs = body.get("items") or []
        if not refs or len(refs) > 500:
            raise ValidationFailed("Choose 1 to 500 items.", [field_error("items", "1 to 500 items")])
        st, comment = body.get("status"), self._note(body.get("comment"), 2000)
        if st not in STATUSES or st == "verify":
            raise ValidationFailed("Choose a status.", [field_error("status", "unknown status")])
        if st in NEED_COMMENT and not comment:
            raise ValidationFailed("Add a comment.", [field_error("comment", "Say what is blocking them" if st == "blocked" else "Say why they aren't needed")])
        done, failed = [], []
        for ref in refs:
            try:
                self.report(p, int(ref["id"]), {"version": ref.get("version"), "status": st, "comment": comment})
                done.append(int(ref["id"]))
            except (Conflict, Forbidden, NotFound, ValidationFailed) as e:
                failed.append({"id": int(ref["id"]), "error": e.message})
        return {"done": done, "failed": failed, "status": st}

    def chase(self, p: Principal, body: dict) -> dict:
        """The Risk team chases SWCI leads on work not yet reported (not started, in progress, blocked): each item's lead
        gets an in-app notice and an email, and the chase is kept in its history (it shows on the SWCI's scorecard)."""
        refs = [int(x["id"] if isinstance(x, dict) else x) for x in (body.get("items") or [])]
        note = self._note(body.get("note"), 1000)
        if not refs or len(refs) > 500:
            raise ValidationFailed("Choose 1 to 500 items.", [field_error("items", "1 to 500 items")])
        done, failed, rows = [], [], []
        now = utcnow()
        with self.db.begin() as conn:
            last = {pid: at for pid, at in conn.execute(select(work_update.c.priority_id, func.max(work_update.c.at)).where(
                work_update.c.priority_id.in_(refs), work_update.c.action == "chased").group_by(work_update.c.priority_id)).all()}
            led = self._crews_led(conn, p)
            for pid in refs:
                try:
                    try:
                        r = self._load(conn, p, pid)
                    except NotFound:            # a crew lead outside the stream still chases their crew's SWCIs
                        r = dict(conn.execute(self._select().where(wp.c.id == pid, wp.c.state != "withdrawn")).mappings().first() or {})
                        if not r or r["crew_id"] not in led:
                            raise
                    if not self._can_chase(conn, p, r):
                        raise Forbidden("Only the risk team, stream leads, crew leads and admins can chase.")
                    if r["state"] != "open" or r["status"] not in CHASEABLE:
                        raise Conflict("Only work that is not reported yet can be chased.")
                    if last.get(pid) and now - last[pid] < CHASE_GAP:
                        raise Conflict("Chased less than an hour ago.")
                    self._log(conn, pid, p, "chased", r["status"], note)
                    audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=pid, action="chased", reason=note)
                    notify(conn, set(self._who(conn, r)), kind="work", risk_id=None, actor=p.user_id,
                           title="%s · %s: the risk team is chasing this — please update it" % (r["swci"], r["label"]), body=note or r["title"])
                    rows.append(r)
                    done.append(pid)
                except (Conflict, Forbidden, NotFound) as e:
                    failed.append({"id": pid, "error": e.message})
            emailed = self._queue(conn, p, "chase", rows)
        return {"done": done, "failed": failed, "emailed": emailed}

    def undo_verify(self, p: Principal, pid: int, body: dict) -> dict:
        """A "closed externally" made by mistake: the item goes back to Verify (open), with the reason on record."""
        reason = self._note(body.get("reason") or body.get("comment"), 1000)
        if not reason:
            raise ValidationFailed("Say why it is not verified.", [field_error("reason", "A reason is required")])
        with self.db.begin() as conn:
            r = self._load(conn, p, pid)
            if not self._can_manage_priority(conn, p, r):
                raise Forbidden("Only the risk team, stream leads and admins can do this.")
            x = conn.execute(select(initiative_item).where(initiative_item.c.id == r["ref_id"])).mappings().first() if r["kind"] == "item" else None
            if r["state"] != "done" or not x or x["external_status"] != "closed":
                raise Conflict("Only an item closed externally can be put back to Verify.")
            now = utcnow()
            if body.get("version") is None:
                raise ValidationFailed("version is required.", [field_error("version", "is required")])
            # Its own check: the shared one (_cas) only changes open work, and this one is done.
            if not conn.execute(update(wp).where(wp.c.id == pid, wp.c.version == int(body["version"]), wp.c.state == "done").values(
                    version=r["version"] + 1, state="open", status="verify", reported_status=r["reported_status"] or r["status"],
                    signed_by=None, signed_at=None)).rowcount:
                raise Conflict("This item was changed by someone else. Reload and try again.")
            conn.execute(update(initiative_item).where(initiative_item.c.id == r["ref_id"]).values(
                external_status=None, external_checked_at=None, external_checked_by=None, external_note=None,
                status="in_progress" if x["status"] == "done" else x["status"], updated_at=now, updated_by=p.user_id, version=initiative_item.c.version + 1))
            audit.write(conn, actor=p.user_id, entity_type="initiative_item", entity_id=r["ref_id"], action="updated", reason="Verification undone: " + reason,
                        changes=[{"field": "external_status", "old": "closed", "new": None}, {"field": "external_note", "old": x["external_note"], "new": None}])
            self._log(conn, pid, p, "verify_undone", "verify", reason)
            audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=pid, action="verify_undone", reason=reason,
                        changes=[{"field": "state", "old": "done", "new": "open"}, {"field": "status", "old": r["status"], "new": "verify"}])
            notify(conn, set(self._who(conn, r)) | {x["external_checked_by"]} | self._verifiers(conn, r), kind="work", risk_id=None, actor=p.user_id,
                   title="%s · %s back to Verify: the external check was undone" % (r["swci"], r["label"]), body=reason)
        return self.detail(p, pid)

    def undo_verify_many(self, p: Principal, body: dict) -> dict:
        refs = body.get("items") or []
        if not refs or len(refs) > 500:
            raise ValidationFailed("Choose 1 to 500 items.", [field_error("items", "1 to 500 items")])
        done, failed = [], []
        for ref in refs:
            try:
                self.undo_verify(p, int(ref["id"]), {"version": ref.get("version"), "reason": body.get("reason")})
                done.append(int(ref["id"]))
            except (Conflict, Forbidden, NotFound) as e:
                failed.append({"id": int(ref["id"]), "error": e.message})
            except ValidationFailed:
                raise
        return {"done": done, "failed": failed}

    @staticmethod
    def _stream_leads(conn, sid: int | None) -> set[str]:
        return {x[0] for x in conn.execute(select(team_member.c.user_id).where(
            team_member.c.team_id == sid, team_member.c.role == "risk_lead"))} if sid else set()

    def sign_off(self, p: Principal, pid: int, body: dict) -> dict:
        accept, comment = bool(body.get("accept")), self._note(body.get("comment"), 2000)
        with self.db.begin() as conn:
            r = self._load(conn, p, pid)
            # Sign-off is stream risk leads / admins — not Risk team assignees (they do Verify next).
            if not (self._is_admin(p) or (r["stream_id"] is not None and r["stream_id"] in self._led(conn, p))):
                raise Forbidden("Only admins and stream risk leads can sign off.")
            if r["state"] != "open" or r["status"] not in REPORTED:
                raise Conflict("This item isn't waiting for sign-off.")
            if (r["status_by"] or "").lower() == p.user_id.lower():
                raise Forbidden("You reported this yourself, so another lead has to sign it off.")
            if not accept and not comment:
                raise ValidationFailed("Say what is missing.", [field_error("comment", "A reason is required to send it back")])
            now = utcnow()
            # Initiative rows that SWCI marked completed/affirmed go to Verify (external check);
            # risks and "closed (not needed)" still finish on accept.
            needs_verify = accept and r["kind"] == "item" and r["status"] in ("completed", "affirmed")
            if accept and needs_verify:
                self._cas(conn, r, body.get("version"), {"status": "verify", "signed_by": p.user_id, "signed_at": now})
                new_status = "verify"
                action, title_verb = "accepted", "accepted — verify externally"
            elif accept:
                self._cas(conn, r, body.get("version"), {"state": "done", "signed_by": p.user_id, "signed_at": now})
                new_status = r["status"]
                action, title_verb = "signed_off", "signed off"
            else:
                self._cas(conn, r, body.get("version"), {"status": "in_progress", "status_by": p.user_id, "status_at": now})
                new_status = "in_progress"
                action, title_verb = "sent_back", "sent back"
            self._log(conn, pid, p, action, new_status if not (accept and not needs_verify) else r["status"], comment)
            audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=pid, action=action,
                        changes=[{"field": "status", "old": r["status"], "new": new_status}], reason=comment)
            notify(conn, set(self._who(conn, r)) | {r["status_by"]}, kind="work", risk_id=None, actor=p.user_id,
                   title="%s · %s %s" % (r["swci"], r["label"], title_verb), body=comment or r["title"])
        return self.detail(p, pid)

    def external_check(self, p: Principal, pid: int, body: dict) -> dict:
        """Risk team checks the external system. Closed there: the item is done, in one step.
        Still open: back to the SWCI lead as in progress, with the reason."""
        st, note = (body.get("status") or "").strip().lower(), self._note(body.get("note") or body.get("comment"), 1000)
        if st not in EXTERNAL:
            raise ValidationFailed("Choose open or closed.", [field_error("status", "open or closed")])
        with self.db.begin() as conn:
            r = self._load(conn, p, pid)
            if not self._can_manage_priority(conn, p, r):
                raise Forbidden("Only admins, stream leads, or the initiative's assignee can do this.")
            if r["kind"] != "item":
                raise Conflict("Only initiative rows have an external check.")
            if r["state"] != "open" or r["status"] != "verify":
                raise Conflict("This item isn't waiting for external verification.")
            if st == "open" and not note:
                raise ValidationFailed("Say what is still open externally.", [
                    field_error("note", "A reason is required when the external system still shows open")])
            now = utcnow()
            x = conn.execute(select(initiative_item).where(
                initiative_item.c.id == r["ref_id"], initiative_item.c.application_id == r["application_id"])).mappings().first()
            if not x:
                raise Conflict("The initiative row is no longer on this application.")
            conn.execute(update(initiative_item).where(initiative_item.c.id == r["ref_id"]).values(
                external_status=st, external_checked_at=now, external_checked_by=p.user_id, external_note=note,
                updated_at=now, updated_by=p.user_id, version=initiative_item.c.version + 1))
            audit.write(conn, actor=p.user_id, entity_type="initiative_item", entity_id=r["ref_id"], action="updated",
                        changes=[{"field": "external_status", "old": x["external_status"], "new": st},
                                 {"field": "external_note", "old": x["external_note"], "new": note}],
                        reason="External system check")
            if st == "open":
                self._cas(conn, r, body.get("version"), {"status": "in_progress", "status_by": p.user_id, "status_at": now, "reported_status": None})
                self._log(conn, pid, p, "external_open", "in_progress", note)
                audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=pid, action="external_open",
                            changes=[{"field": "status", "old": "verify", "new": "in_progress"}], reason=note)
                notify(conn, set(self._who(conn, r)), kind="work", risk_id=None, actor=p.user_id,
                       title="%s · %s still open externally — sent back" % (r["swci"], r["label"]), body=note)
            else:
                self._log(conn, pid, p, "external_closed", "verify", note)
                audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=pid, action="external_closed",
                            changes=[{"field": "external_status", "old": x["external_status"], "new": "closed"}], reason=note)
                self._finish(conn, p, pid, r, x, body.get("version"), note)
        return self.detail(p, pid)

    def verify_many(self, p: Principal, body: dict) -> dict:
        """The Verify queue: close many items externally (they are done), or send them back as still open.
        Each item on its own, so one that changed meanwhile doesn't stop the rest."""
        st, note = (body.get("status") or "").strip().lower(), self._note(body.get("note"), 1000)
        if st not in EXTERNAL:
            raise ValidationFailed("Choose open or closed.", [field_error("status", "open or closed")])
        if st == "open" and not note:
            raise ValidationFailed("Say what is still open externally.", [
                field_error("note", "A reason is required when the external system still shows open")])
        refs = body.get("items") or []
        if not refs or len(refs) > 500:
            raise ValidationFailed("Choose 1 to 500 items.", [field_error("items", "1 to 500 items")])
        done, failed = [], []
        for ref in refs:
            try:
                self.external_check(p, int(ref["id"]), {"version": ref.get("version"), "status": st, "note": note})
                done.append(int(ref["id"]))
            except (Conflict, Forbidden, NotFound, ValidationFailed) as e:
                failed.append({"id": int(ref["id"]), "error": e.message})
        return {"done": done, "failed": failed, "status": st}

    def sign_off_many(self, p: Principal, body: dict) -> dict:
        """Sign off many reported items at once (accept), or send them all back with one reason. Each item goes through
        the same checks as one at a time (stream risk lead or admin, not your own report, unchanged since you looked),
        on its own, so one that changed meanwhile doesn't stop the rest."""
        accept, comment = bool(body.get("accept")), self._note(body.get("comment"), 2000)
        if not accept and not comment:
            raise ValidationFailed("Say what is missing.", [field_error("comment", "A reason is required to send them back")])
        refs = body.get("items") or []
        if not refs or len(refs) > 500:
            raise ValidationFailed("Choose 1 to 500 items.", [field_error("items", "1 to 500 items")])
        done, failed = [], []
        for ref in refs:
            try:
                self.sign_off(p, int(ref["id"]), {"version": ref.get("version"), "accept": accept, "comment": comment})
                done.append(int(ref["id"]))
            except (Conflict, Forbidden, NotFound, ValidationFailed) as e:
                failed.append({"id": int(ref["id"]), "error": e.message})
        return {"done": done, "failed": failed, "accept": accept}

    def _finish(self, conn, p: Principal, pid: int, r, x, version, comment: str | None) -> None:
        """The item is done: closed externally and checked by the Risk team."""
        now = utcnow()
        self._cas(conn, r, version, {"state": "done", "signed_by": p.user_id, "signed_at": now,
                                     **({"status": r["reported_status"]} if r["status"] == "verify" and r["reported_status"] else {})})
        if x["status"] != "done":
            conn.execute(update(initiative_item).where(initiative_item.c.id == r["ref_id"]).values(
                status="done", updated_at=now, updated_by=p.user_id, version=initiative_item.c.version + 1))
            audit.write(conn, actor=p.user_id, entity_type="initiative_item", entity_id=r["ref_id"], action="updated",
                        changes=[{"field": "status", "old": x["status"], "new": "done"}], reason="External verify complete")
        self._log(conn, pid, p, "completed", r["status"], comment)
        audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=pid, action="completed",
                    changes=[{"field": "state", "old": "open", "new": "done"}], reason=comment)
        notify(conn, set(self._who(conn, r)) | {r["status_by"], r["signed_by"]}, kind="work", risk_id=None, actor=p.user_id,
               title="%s · %s closed externally, done" % (r["swci"], r["label"]), body=comment or r["title"])

    def complete_item(self, p: Principal, pid: int, body: dict) -> dict:
        """Finish a row recorded as external closed before closing became one step (external_check now finishes it)."""
        comment = self._note(body.get("comment"), 2000)
        with self.db.begin() as conn:
            r = self._load(conn, p, pid)
            if not self._can_manage_priority(conn, p, r):
                raise Forbidden("Only admins, stream leads, or the initiative's assignee can do this.")
            if r["kind"] != "item" or r["state"] != "open" or r["status"] != "verify":
                raise Conflict("This item isn't ready to mark complete.")
            x = conn.execute(select(initiative_item).where(
                initiative_item.c.id == r["ref_id"], initiative_item.c.application_id == r["application_id"])).mappings().first()
            if not x or x["external_status"] != "closed":
                raise Conflict("Confirm the external system shows closed before marking complete.")
            self._finish(conn, p, pid, r, x, body.get("version"), comment)
        return self.detail(p, pid)

    # ── email ────────────────────────────────────────────────────────

    def _recipients(self, conn, a, rows: list[dict] | None = None) -> dict[str, str]:
        """email -> name: the application's email group plus the leads these items are for (active users only)."""
        users = {u["user_id"].lower(): dict(u) for u in conn.execute(select(app_user).where(app_user.c.active == True)).mappings()}  # noqa: E712
        out: dict[str, str] = {}
        if a["email_group_id"]:
            key = conn.execute(select(email_group.c.group_key).where(email_group.c.id == a["email_group_id"])).scalar()
            out.update(self.groups.resolve_emails(conn, [key] if key else [], users))
        for u in (sorted({u for r in rows for u in self._who(conn, r)}) if rows else self._people(conn, a["id"])):
            x = users.get(u)
            if x and x["email"]:
                out.setdefault(x["email"].strip(), x["display_name"])
        seen: dict[str, tuple[str, str]] = {}
        for e, n in out.items():
            seen.setdefault(e.lower(), (e, n))
        return dict(seen.values())

    @staticmethod
    def _names(conn, rows: list[dict]) -> None:
        ids = {r["assignee"] for r in rows if r["assignee"]}
        names = {u.lower(): n for u, n in conn.execute(select(app_user.c.user_id, app_user.c.display_name))} if ids else {}
        for r in rows:
            r["assignee_name"] = names.get(r["assignee"] or "", r["assignee"] or "All leads")

    def mail_rows(self, conn, ids: list[int] | None = None, cond=None) -> list[dict]:
        """Open, unreported work with everything an email says about it."""
        rows: list[dict] = []
        for i in range(0, len(ids) if ids is not None else 1, 900):
            q = self._select().where(wp.c.state == "open", wp.c.status.notin_(REPORTED + ("verify",)))
            q = q.where(wp.c.id.in_(ids[i:i + 900])) if ids is not None else q.where(cond)
            rows += [dict(r) for r in conn.execute(q).mappings()]
        return self._detail(conn, rows)

    def _detail(self, conn, rows: list[dict]) -> list[dict]:
        self._names(conn, rows)
        refs, info = sorted({r["ref_id"] for r in rows if r["kind"] == "item"}), {}
        schemas = self._schemas(conn) if refs else {}
        for i in range(0, len(refs), 900):
            for x in conn.execute(select(initiative_item.c.id, initiative_item.c.attributes, initiative_item.c.initiative_id, initiative.c.name).select_from(
                    initiative_item.join(initiative, initiative.c.id == initiative_item.c.initiative_id)).where(initiative_item.c.id.in_(refs[i:i + 900]))):
                info[x[0]] = (x[3], self._item_text(json.loads(x[1] or "{}"), schemas.get(x[2]))[1])
        for r in rows:
            r["initiative"], r["fields"] = info.get(r["ref_id"], (None, [])) if r["kind"] == "item" else (None, [])
        return rows

    def work_mail(self, rows: list[dict], kind: str, *, base: str, preview: bool, by: str | None = None, message: str | None = None,
                  title: str | None = None, said: str | None = None) -> dict:
        """The email about prioritised items: each with its date, lead, note and all its details."""
        rows = sorted(rows, key=lambda r: (r["due_date"], r["swci"], r["rank"]))
        t0, n = today(), len(rows)
        swcis = sorted({r["swci"] for r in rows})
        where = swcis[0] if len(swcis) == 1 else "%d SWCIs" % len(swcis)
        items = "%d item%s" % (n, "" if n == 1 else "s")
        late = sum(1 for r in rows if r["due_date"] < t0)
        who = by or "The risk team"
        these, they = ("this item", "it moves") if n == 1 else ("these items", "they move")
        head, intro, subject = {
            "work": ("%s to work on · %s" % (items, where), "%s prioritised %s for you in Lego. Please accept, and keep the status up to date until done." % (who, these),
                     "%s · %s to work on" % (where, items)),
            "moved": ("New date · %s" % where, "%s changed the date of %s." % (who, these), "%s · new date for %s" % (where, items)),
            "chase": ("Chased · %s" % items, "%s is chasing %s. Please update the status in Lego, or report it done if it is." % (who, these),
                      "%s · chased: %s" % (where, items)),
            "reminder": ("Reminder · %s" % items, "%s %s due soon or overdue. Update the status in Lego when %s." % (these.capitalize(), "is" if n == 1 else "are", they),
                         "reminder · %s%s" % (items, " (%d overdue)" % late if late else " due soon")),
            "escalate": ("Escalated · %s overdue" % items, "", "escalated: %s overdue, not reported · %s" % (items, where)),
            "alert": ("Alert · %s to work on%s" % (items, " (%d overdue)" % late if late else ""),
                      "%s sent you an alert about %s. Please update the status in Lego, or report %s done if %s." % (
                          who, these, "it" if n == 1 else "them", "it is" if n == 1 else "they are"),
                      "%s · alert: %s open%s" % (where, items, " (%d overdue)" % late if late else "")),
        }[kind]
        intro = message or intro
        # With the risk register on, /my is another page for everyone but SWCI leads. Escalations go to stream leads.
        path = "/work" if self.settings.features.risks or kind == "escalate" else "/my"
        link = base + path if base else ""

        def when(r):
            d = (r["due_date"] - t0).days
            return r["due_date"].strftime("%d %b %Y") + (" (%d day%s overdue)" % (-d, "" if d == -1 else "s") if d < 0
                                                         else " (today)" if d == 0 else " (in %d day%s)" % (d, "" if d == 1 else "s"))

        def facts(r):
            out = [("Due", when(r)), ("Lead", r["assignee_name"]), ("Status", STATUSES[r["status"]])] + ([("Note", r["note"])] if r["note"] else [])
            return out + [(f["label"], f["value"]) for f in r["fields"]]
        text, html_parts, shown = [title or head, "", intro, ""], [], rows[:MAIL_ITEMS]
        if said:        # in the sender's own words, before the items
            text[3:3] = ["%s wrote:" % who, said, ""]
            html_parts.append('<div style="margin:0 0 16px;padding:12px 16px;border-left:3px solid #c40000;background:#fff7f7;border-radius:6px;">'
                              '<div style="font-size:12px;color:#6b7280;margin-bottom:4px;">%s wrote</div>'
                              '<div style="font-size:14px;color:#111827;white-space:pre-wrap;">%s</div></div>' % (esc(who), esc(said)))

        def url_of(r):
            return "%s%s?item=%d" % (base, path, r["id"]) if base and r["id"] and path == "/my" else link
        for i, r in enumerate(shown, 1):
            text.append("%d. [%s] %s: %s" % (i, r["swci"], r["initiative"] or r["label"], r["title"]))
            text += ["   %s: %s" % f for f in facts(r)] + (["   " + url_of(r)] if url_of(r) else [])
        html_parts.append(self._mail_card(shown[0], facts(shown[0]), url_of(shown[0]), t0) if len(shown) == 1 else
                          self._mail_rows(shown, when, url_of, t0, show_status=kind != "work") if shown else "")
        if n > MAIL_ITEMS:
            more = "and %d more: see them in Lego" % (n - MAIL_ITEMS)
            text.append(more)
            html_parts.append('<p style="margin:0;font-size:13px;color:#6b7280;">%s</p>' % more)
        if link:
            text += ["", "Open Lego: " + link]
        html = _shell(title=title or head, intro=intro, body_inner="".join(html_parts), base_url=base, logo=logo_src(for_preview=preview), cta_href=link,
                      cta_label="Open Priorities" if kind == "escalate" else "Open my work", subtitle="Initiatives and SWCIs")
        return {"text": "\n".join(text), "html": html, "subject": "Lego · " + " ".join(subject.split())}

    @staticmethod
    def _mail_card(r: dict, facts: list[tuple[str, str]], url: str, t0) -> str:
        """One item alone: all its values, one under the other."""
        name = esc(r["title"])
        name = '<a href="%s" style="color:#111827;text-decoration:none;">%s</a>' % (esc(url), name) if url else name
        color = "#c40000" if r["due_date"] < t0 else "#111827"
        cells = "".join('<tr><td style="padding:3px 14px 3px 0;font-size:12px;color:#6b7280;vertical-align:top;white-space:nowrap;">%s</td>'
                        '<td style="padding:3px 0;font-size:13px;color:%s;%s">%s</td></tr>' % (
                            esc(k), color if k == "Due" else "#1a1f26", "font-weight:700;" if k == "Due" else "", esc(v)) for k, v in facts)
        return ('<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" style="margin:0 0 12px;border:1px solid #e5e7eb;border-radius:8px;'
                'border-collapse:separate;"><tr><td style="padding:14px 16px;"><div style="font-size:12px;color:#6b7280;"><span style="color:#c40000;font-weight:700;">%s</span>'
                ' %s · %s</div><div style="font-size:15px;font-weight:700;margin:2px 0 8px;">%s</div><table role="presentation" cellpadding="0" cellspacing="0">%s</table>'
                '</td></tr></table>' % (esc(r["swci"]), esc(r["app_name"]), esc(r["initiative"] or r["label"]), name, cells))

    @staticmethod
    def _mail_rows(rows: list[dict], when, url_of, t0, *, show_status: bool) -> str:
        """Several items: a row each, under their SWCI and initiative. What is the same for all is said once, above."""
        leads, notes = {r["assignee_name"] for r in rows}, {r["note"] for r in rows}
        out = []
        if len(leads) == 1 or (len(notes) == 1 and rows[0]["note"]):
            said = (["<b>Lead</b> %s" % esc(rows[0]["assignee_name"])] if len(leads) == 1 else []) + (
                ["<b>Note</b> %s" % esc(rows[0]["note"])] if len(notes) == 1 and rows[0]["note"] else [])
            out.append('<p style="margin:0 0 14px;padding:10px 14px;background:#f8fafc;border-radius:8px;font-size:13px;color:#1a1f26;">%s</p>' % "<br>".join(said))
        groups: dict[tuple, list[dict]] = {}
        for r in sorted(rows, key=lambda r: (r["swci"], r["initiative"] or "", r["due_date"], r["rank"])):
            groups.setdefault((r["swci"], r["app_name"], r["initiative"] or ("Risks" if r.get("kind") == "risk" else r["label"])), []).append(r)
        td = "padding:8px 12px;border-top:1px solid #eef1f4;vertical-align:top;font-size:13px;"
        th = "padding:7px 12px;text-align:left;font-size:11px;font-weight:600;color:#6b7280;background:#f4f6f8;"
        for (swci, app, what), xs in groups.items():
            cols = [xs[0]["fields"][0]["label"] if xs[0]["fields"] else "Item", "Due"] + (["Lead"] if len(leads) > 1 else []) + (["Status"] if show_status else [])
            body = []
            for r in xs:
                f = r["fields"]
                name = esc(f[0]["value"] if f else r["title"])
                name = '<a href="%s" style="color:#111827;text-decoration:none;font-weight:700;">%s</a>' % (esc(url_of(r)), name) if url_of(r) else "<b>%s</b>" % name
                small = " · ".join("%s: %s" % (esc(x["label"]), esc(x["value"])) for x in f[1:]) if f else (esc(r["label"]) if r["label"] != what else "")
                if r["note"] and len(notes) > 1:
                    small += ("<br>" if small else "") + "<i>%s</i>" % esc(r["note"])
                cells = [name + ('<div style="font-size:11px;line-height:1.45;color:#6b7280;margin-top:2px;">%s</div>' % small if small else ""),
                         '<span style="white-space:nowrap;%s">%s</span>' % ("color:#c40000;font-weight:700;" if r["due_date"] < t0 else "", esc(when(r)))]
                cells += [esc(r["assignee_name"])] if len(leads) > 1 else []
                cells += [esc(STATUSES[r["status"]])] if show_status else []
                body.append("<tr>%s</tr>" % "".join('<td style="%s">%s</td>' % (td, c) for c in cells))
            out.append('<div style="margin:0 0 6px;font-size:13px;color:#4b5563;"><b style="color:#c40000;">%s</b> %s · <b style="color:#111827;">%s</b> (%d)</div>'
                       '<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" style="margin:0 0 18px;border:1px solid #e5e7eb;border-radius:8px;border-collapse:separate;">'
                       "<tr>%s</tr>%s</table>" % (esc(swci), esc(app), esc(what), len(xs), "".join('<th style="%s">%s</th>' % (th, esc(c)) for c in cols), "".join(body)))
        return "".join(out)

    def _queue(self, conn, p: Principal, kind: str, rows: list[dict], override: bool | None = None) -> list[str]:
        """Email the people these items are for, unless it's off. Never the person who did it."""
        s = mail_settings(conn)
        if not rows or not wanted(s, kind, override):
            return []
        mine = (conn.execute(select(app_user.c.email).where(func.lower(app_user.c.user_id) == p.user_id.lower())).scalar() or "").strip().lower()
        to: dict[str, list[int]] = {}
        seen: dict[tuple, dict] = {}
        for r in rows:
            k = (r["application_id"], r["assignee"])
            if k not in seen:
                seen[k] = self._recipients(conn, self._app(conn, r["application_id"]), [r])
            for e in seen[k]:
                if e.lower() != mine:
                    to.setdefault(e, []).append(r["id"])
        for e, ids in to.items():
            queue(conn, kind, [e], ids, p.user_id)
        return sorted(to)

    def draft_mail(self, p: Principal, app_id: int, body: dict) -> dict:
        """What prioritising these entries would send, before it is done."""
        with self.db.read() as conn:
            a = self._app(conn, app_id)
            self._need_manage(conn, p, a, entries=body.get("entries") or [])
            s = mail_settings(conn)
            cand = {(c["kind"], c["ref_id"]): c for c in self._candidates(conn, p, app_id)}
            default = next((x["user_id"] for x in self._leads(conn, app_id).get(app_id, []) if x["is_default"] and x["active"]), None)
            rows = []
            for i, e in enumerate(body.get("entries") or []):
                c = cand.get((e.get("kind"), e.get("ref_id")))
                if c:
                    rows.append({"id": None, "application_id": app_id, "swci": a["swci"], "app_name": a["name"], "kind": c["kind"], "ref_id": c["ref_id"],
                                 "label": c["label"], "title": c["title"], "rank": i, "due_date": self._date(e.get("due_date") or body.get("due_date")),
                                 "note": self._note(body.get("note")), "status": "assigned",
                                 "assignee": (e.get("assignee") or body.get("assignee") or default or "").lower() or None})
            if not rows:
                raise ValidationFailed("Choose at least one item.", [field_error("entries", "nothing selected")])
            to = self._recipients(conn, a, rows)
            self._detail(conn, rows)
        mail = self.work_mail(rows, "work", base=s["base"], preview=True, by=p.display_name)
        return dict(mail, recipients=[{"email": e, "name": n} for e, n in sorted(to.items())], count=len(rows), on=s["on"], auto=wanted(s, "work"),
                    blocked="No one to send to: give this SWCI a lead or an email group with addresses." if not to else OFF if not s["on"] else None)

    def _email_rows(self, conn, app_id: int, ids: list[int] | None) -> list[dict]:
        rows = self.mail_rows(conn, cond=wp.c.application_id == app_id)
        return [r for r in rows if not ids or r["id"] in set(ids)]

    def email(self, p: Principal, app_id: int, body: dict, *, send: bool) -> dict:
        """Preview, or send now, the open priorities of one application."""
        with self.db.read() as conn:
            a = self._app(conn, app_id)
            self._need_manage(conn, p, a)
            s = mail_settings(conn)
            rows = self._email_rows(conn, app_id, body.get("ids"))
            to = self._recipients(conn, a, rows)
        msg = self._note(body.get("message"), 2000)
        mail = self.work_mail(rows, "work", base=s["base"], preview=not send, title="%s: prioritised work" % a["name"],
                              message=msg or "These are the items prioritised for %s (%s)." % (a["name"], a["swci"]))
        subject = mail["subject"]
        why = ("Nothing is open to send." if not rows else
               "No one to send to: give this application SWCI leads or an email group with addresses." if not to else
               OFF if not s["on"] else None)
        out = {"subject": subject, "recipients": [{"email": e, "name": n} for e, n in sorted(to.items())], "count": len(rows),
               "blocked": why}
        if not send:
            return dict(out, **mail)
        if why:
            raise ValidationFailed(why, [field_error("email", why)])
        # The sender confirmed a specific list. If it changed since, show it again rather than mail someone unexpected.
        if sorted(body.get("confirm_recipients") or []) != sorted(to):
            raise Conflict("The recipients changed since you previewed. Check the list and send again.")
        try:
            send_email(s["cfg"], to=sorted(to), subject=subject, body=mail["text"], html=mail["html"],
                       inline_images={LOGO_CID: (lego_mark_png(), "image/png")})
        except Exception as exc:  # noqa: BLE001 - surface any mail failure to the person who clicked Send
            log.exception("work email failed app=%s", app_id)
            with self.db.begin() as conn:
                record(conn, "manual", sorted(to), subject, p.user_id, refs=[r["id"] for r in rows], ok=False, detail=str(exc), body=mail["html"])
            raise ValidationFailed("The email could not be sent: %s" % str(exc)[:200], [field_error("email", "send failed")])
        with self.db.begin() as conn:
            for r in rows:
                self._log(conn, r["id"], p, "emailed", None, msg)
            record(conn, "manual", sorted(to), subject, p.user_id, refs=[r["id"] for r in rows], body=mail["html"])
            audit.write(conn, actor=p.user_id, entity_type="application", entity_id=app_id, action="work_emailed", changes=[
                {"field": "recipients", "old": None, "new": sorted(to)}, {"field": "items", "old": None, "new": [r["id"] for r in rows]}], reason=msg)
        return out

    # ── emails wait for "Notify SWCI leads": only what changed since each lead was last emailed ──

    NOTICE_REMIND_AFTER = timedelta(hours=4)

    def _notice_rows(self, conn, app_ids: list[int] | None = None) -> list[dict]:
        """Work whose SWCI leads haven't been emailed what it is now: new, changed (date, lead, note) or removed."""
        due_changed = or_(wp.c.notified_due.is_(None), wp.c.notified_due != wp.c.due_date)
        lead_changed = func.coalesce(wp.c.notified_assignee, "") != func.coalesce(wp.c.assignee, "")
        note_changed = func.coalesce(wp.c.notified_note, "") != func.coalesce(wp.c.note, "")
        q = self._select().where(or_(
            and_(wp.c.state == "open", wp.c.notified_at.is_(None), wp.c.status.in_(CHASEABLE)),
            and_(wp.c.state == "open", wp.c.notified_at.is_not(None), or_(due_changed, lead_changed, note_changed)),
            and_(wp.c.state == "withdrawn", wp.c.notified_at.is_not(None))))
        if app_ids is not None:
            q = q.where(wp.c.application_id.in_(app_ids or [-1]))
        return [dict(r) for r in conn.execute(q.order_by(wp.c.application_id, wp.c.due_date, wp.c.rank)).mappings()]

    def _notices(self, conn, p: Principal, app_ids: list[int] | None = None) -> list[dict]:
        """Per SWCI the caller runs: what changed, and per person what their email would say."""
        users = {u["user_id"].lower(): dict(u) for u in conn.execute(select(app_user).where(app_user.c.active == True)).mappings()}  # noqa: E712
        names = {k: u["display_name"] for k, u in users.items()}
        out, by_app = [], {}
        for r in self._notice_rows(conn, app_ids):
            by_app.setdefault(r["application_id"], []).append(r)
        for aid, rows in by_app.items():
            a = self._app(conn, aid)
            try:
                self._need_manage(conn, p, a)
            except (Forbidden, NotFound):
                continue
            group = self._recipients(conn, a, []) if a["email_group_id"] else {}
            group = {e: n for e, n in group.items() if e.lower() not in {(u.get("email") or "").lower() for u in users.values()}} if group else {}
            people: dict[str, dict] = {}

            def give(user_or_email: str | None, line: dict, *, email: str | None = None):
                if email is None:
                    u = users.get((user_or_email or "").lower())
                    if not u or not (u.get("email") or "").strip():
                        return
                    email, name = u["email"].strip(), u["display_name"]
                else:
                    name = user_or_email or email
                x = people.setdefault(email.lower(), {"email": email, "name": name, "lines": []})
                x["lines"].append(line)
            items = []
            for r in rows:
                was = []
                if r["state"] == "withdrawn":
                    change = "removed"
                elif r["notified_at"] is None:
                    change = "new"
                else:
                    change = "changed"
                    if r["notified_due"] != r["due_date"]:
                        was.append("due %s → %s" % (r["notified_due"].isoformat() if r["notified_due"] else "—", r["due_date"].isoformat()))
                    if (r["notified_assignee"] or "") != (r["assignee"] or ""):
                        was.append("lead %s → %s" % (names.get((r["notified_assignee"] or "").lower(), r["notified_assignee"] or "all leads"),
                                                     names.get((r["assignee"] or "").lower(), r["assignee"] or "all leads")))
                    if (r["notified_note"] or "") != (r["note"] or ""):
                        was.append("note changed")
                line = {"id": r["id"], "change": change, "swci": r["swci"], "label": r["label"], "title": r["title"],
                        "due": r["due_date"].isoformat(), "was": "; ".join(was), "note": r["note"]}
                items.append(line)
                now_for = self._who(conn, r) if r["state"] == "open" else ([r["notified_assignee"]] if r["notified_assignee"] else self._people(conn, aid))
                for u in now_for:
                    give(u, line)
                old = (r["notified_assignee"] or "").lower()
                if change == "changed" and old and old != (r["assignee"] or "").lower():
                    give(old, dict(line, change="handed_over", was="given to %s" % names.get((r["assignee"] or "").lower(), r["assignee"] or "all leads")))
                for e, n in group.items():
                    give(n, line, email=e)
            counts = {k: sum(1 for i in items if i["change"] == k) for k in ("new", "changed", "removed")}
            out.append({"application": {"id": aid, "swci": a["swci"], "name": a["name"]}, **counts, "items": items,
                        "people": sorted(people.values(), key=lambda x: x["name"].lower()),
                        "since": min((r["assigned_at"] for r in rows), default=None)})
        return out

    def notices(self, p: Principal, app_id: int | None = None) -> dict:
        with self.db.read() as conn:
            s = mail_settings(conn)
            got = self._notices(conn, p, [app_id] if app_id else None)
        total = sum(len(x["items"]) for x in got)
        return {"items": [dict(x, since=x["since"].isoformat() + "Z" if x["since"] else None) for x in got], "total": total,
                "people": len({pp["email"].lower() for x in got for pp in x["people"]}), "on": s["on"], "off_reason": None if s["on"] else OFF}

    def _notice_mail(self, person: dict, base: str, by: str, message: str | None, preview: bool) -> dict:
        lines = person["lines"]
        t0 = today()
        groups = [("new", "New for you"), ("changed", "Changed"), ("handed_over", "Given to someone else"), ("removed", "Taken off your list")]
        n = {k: sum(1 for x in lines if x["change"] == k) for k, _ in groups}
        bits = [("%d new" % n["new"]) if n["new"] else "", ("%d changed" % n["changed"]) if n["changed"] else "",
                ("%d removed" % (n["removed"] + n["handed_over"])) if n["removed"] + n["handed_over"] else ""]
        summary = ", ".join(b for b in bits if b)
        swcis = sorted({x["swci"] for x in lines})
        where = swcis[0] if len(swcis) == 1 else "%d SWCIs" % len(swcis)
        subject = "%s · %s" % (where, summary)
        intro = message or "%s updated what the risk team has prioritised for you. Here is what changed since the last email." % by
        th = "padding:6px 8px;text-align:left;font-size:11px;color:#6b7280;border-bottom:1px solid #e5e7eb;"
        td = "padding:7px 8px;font-size:13px;border-bottom:1px solid #f1f5f9;vertical-align:top;"
        path = "/work" if self.settings.features.risks else "/my"
        html_parts, text = [], [subject, "", intro, ""]
        for k, label in groups:
            xs = [x for x in lines if x["change"] == k]
            if not xs:
                continue
            html_parts.append('<h3 style="margin:18px 0 6px;font-size:14px;color:#111827;">%s <span style="color:#9ca3af;font-weight:500">%d</span></h3>' % (esc(label), len(xs)))
            def item(x):     # straight to the item where SWCI leads have their own page
                return ('<a href="%s%s?item=%d" style="color:#111827">%s</a>' % (esc(base), path, x["id"], esc(x["label"]))
                        if base and path == "/my" and k != "removed" and k != "handed_over" else esc(x["label"]))
            rows_html = "".join('<tr><td style="%s"><b>%s</b></td><td style="%s">%s<br><span style="color:#6b7280">%s</span></td><td style="%s;white-space:nowrap">%s</td><td style="%s;color:#6b7280">%s</td></tr>' % (
                td, esc(x["swci"]), td, item(x), esc(x["title"]), td, esc(x["due"]), td, esc(x["was"] or (x["note"] or ""))) for x in xs)
            html_parts.append('<table role="presentation" cellpadding="0" cellspacing="0" style="width:100%%;border-collapse:collapse"><tr><th style="%s">SWCI</th><th style="%s">Item</th><th style="%s">Due</th><th style="%s">%s</th></tr>%s</table>' % (
                th, th, th, th, "What changed" if k != "new" else "Note", rows_html))
            text.append(label + ":")
            text += ["  - [%s] %s: %s (due %s)%s" % (x["swci"], x["label"], x["title"], x["due"], " — " + x["was"] if x["was"] else "") for x in xs]
            text.append("")
        link = base + path if base else ""
        if link:
            text.append("Open Lego: " + link)
        html = _shell(title="Your priorities changed", intro=intro, body_inner="".join(html_parts), base_url=base, logo=logo_src(for_preview=preview),
                      cta_href=link, cta_label="Open my work in Lego")
        return {"subject": "Lego · " + subject, "text": "\n".join(text), "html": html}

    def notice_preview(self, p: Principal, body: dict) -> dict:
        app_ids = [int(x) for x in body.get("app_ids") or []] or None
        msg = self._note(body.get("message"), 2000)
        with self.db.read() as conn:
            s = mail_settings(conn)
            got = self._notices(conn, p, app_ids)
        people: dict[str, dict] = {}
        for x in got:
            for pp in x["people"]:
                y = people.setdefault(pp["email"].lower(), {"email": pp["email"], "name": pp["name"], "lines": []})
                y["lines"] += pp["lines"]
        out = []
        for y in sorted(people.values(), key=lambda v: v["name"].lower()):
            m = self._notice_mail(y, s["base"], p.display_name, msg, True)
            out.append({"email": y["email"], "name": y["name"], "count": len(y["lines"]), "subject": m["subject"], "html": m["html"]})
        return {"people": out, "items": sum(len(x["items"]) for x in got), "on": s["on"], "off_reason": None if s["on"] else OFF}

    def notice_send(self, p: Principal, body: dict) -> dict:
        """Email each person only their changes; then what they were told becomes the new baseline."""
        app_ids = [int(x) for x in body.get("app_ids") or []] or None
        msg = self._note(body.get("message"), 2000)
        with self.db.read() as conn:
            s = mail_settings(conn)
            got = self._notices(conn, p, app_ids)
        if not got:
            raise ValidationFailed("Nothing has changed since the SWCI leads were last emailed.", [field_error("items", "nothing to send")])
        if not s["on"]:
            raise ValidationFailed(OFF, [field_error("email", OFF)])
        people: dict[str, dict] = {}
        for x in got:
            for pp in x["people"]:
                y = people.setdefault(pp["email"].lower(), {"email": pp["email"], "name": pp["name"], "lines": []})
                y["lines"] += pp["lines"]
        sent, failed = [], []
        mails = {k: self._notice_mail(y, s["base"], p.display_name, msg, False) for k, y in people.items()}
        for k, y in people.items():
            m = mails[k]
            try:
                send_email(s["cfg"], to=[y["email"]], subject=m["subject"], body=m["text"], html=m["html"], inline_images={LOGO_CID: (lego_mark_png(), "image/png")})
                sent.append(y["email"])
            except Exception as exc:  # noqa: BLE001 - one bad address must not stop the others
                failed.append({"email": y["email"], "error": str(exc)[:300]})
        told_ids = sorted({line["id"] for k, y in people.items() if y["email"] in sent for line in y["lines"]})
        all_ids = sorted({i["id"] for x in got for i in x["items"]})
        # Items nobody could be emailed about (no lead with an address) also count as told: there is no one to tell.
        nobody = [i for i in all_ids if not any(i in {ln["id"] for ln in y["lines"]} for y in people.values())]
        done_ids = sorted(set(told_ids) | set(nobody))
        now = utcnow()
        with self.db.begin() as conn:
            for k, y in people.items():
                m = mails[k]
                record(conn, "notice", [y["email"]], m["subject"], p.user_id, refs=[ln["id"] for ln in y["lines"]],
                       ok=y["email"] in sent, detail=next((f["error"] for f in failed if f["email"] == y["email"]), None), body=m["html"])
            if done_ids:
                for r in conn.execute(select(wp.c.id, wp.c.state, wp.c.due_date, wp.c.assignee, wp.c.note).where(wp.c.id.in_(done_ids))).mappings().all():
                    vals = ({"notified_at": None, "notified_due": None, "notified_assignee": None, "notified_note": None} if r["state"] == "withdrawn" else
                            {"notified_at": now, "notified_due": r["due_date"], "notified_assignee": r["assignee"], "notified_note": r["note"]})
                    conn.execute(update(wp).where(wp.c.id == r["id"]).values(**vals))
                    if r["state"] == "open":
                        self._log(conn, r["id"], p, "emailed", None, msg)
            audit.write(conn, actor=p.user_id, entity_type="work_notice", entity_id=now.strftime("%Y%m%d%H%M%S"), action="notified", reason=msg,
                        changes=[{"field": "people", "old": None, "new": sent}, {"field": "items", "old": None, "new": done_ids}])
        return {"sent": sent, "failed": failed, "items": len(done_ids)}

    def notice_reminders(self) -> int:
        """Changes not emailed for a while: a gentle in-app reminder to whoever made them (once a day). Never emails SWCI leads."""
        now, n = utcnow(), 0
        with self.db.begin() as conn:
            rows = self._notice_rows(conn)
            who: dict[str, int] = {}
            for r in rows:
                if r["assigned_at"] and now - r["assigned_at"] >= self.NOTICE_REMIND_AFTER and r["assigned_by"]:
                    who[r["assigned_by"].lower()] = who.get(r["assigned_by"].lower(), 0) + 1
            day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
            for u, k in who.items():
                seen = conn.execute(select(func.count()).select_from(inbox_item).where(func.lower(inbox_item.c.user_id) == u, inbox_item.c.created_at >= day0,
                                                                                        inbox_item.c.title.like("Not emailed yet%"))).scalar()
                if not seen:
                    notify(conn, [u], kind="work", risk_id=None, actor="system:lego",
                           title="Not emailed yet: %d change%s for SWCI leads" % (k, "" if k == 1 else "s"),
                           body="They see them in Lego. Send the email with Notify SWCI leads on Priorities when you are done.")
                    n += 1
        return n

    def reminders(self, *, dry_run: bool = False) -> dict:
        """Automatic reminders as dates approach and pass. Each (item, threshold, person) is claimed in
        the database before sending, so several API processes or a re-run never send it twice."""
        t0, now = today(), utcnow()
        summary = {"dry_run": dry_run, "due": 0, "emails": 0, "failed": 0, "enabled": True}
        with self.db.read() as conn:
            s = mail_settings(conn)
            if not (s["on"] and s["mail_reminders"]) and not dry_run:
                return dict(summary, enabled=False)
            first, every, every_late = int(s["remind_before"]), max(1, int(s["remind_every"])), int(s["remind_late_every"])
            rows = self.mail_rows(conn, cond=wp.c.due_date <= t0 + timedelta(days=first))
            people: dict[tuple, dict[str, str]] = {}
            mails: dict[str, list[tuple[dict, str]]] = {}
            for r in rows:
                left = (r["due_date"] - t0).days
                if left < 0:
                    if not every_late:
                        continue
                    reason = "late:%s:%d/%d" % (r["due_date"].isoformat(), (-left - 1) // every_late, every_late)
                else:
                    if r["assigned_at"] > now - timedelta(hours=20):
                        continue                    # they were told when it was assigned
                    # From the first day on, every so many days, and always on the day itself.
                    reason = "due:%s:%s" % (r["due_date"].isoformat(), "day" if not left else "%d/%d/%d" % ((first - left) // every, every, first))
                k = (r["application_id"], r["assignee"])
                if k not in people:
                    people[k] = self._recipients(conn, self._app(conn, r["application_id"]), [r])
                for e in people[k]:
                    mails.setdefault(e, []).append((r, reason))
        for e, entries in sorted(mails.items()):
            if dry_run:
                with self.db.read() as conn:
                    todo = [x for x in entries if not conn.execute(select(work_reminder.c.id).where(
                        work_reminder.c.priority_id == x[0]["id"], work_reminder.c.reason == x[1], work_reminder.c.recipient == e.lower(),
                        work_reminder.c.status != "failed")).first()]
                summary["due"] += len(todo)
                summary["emails"] += 1 if todo else 0
                continue
            got = [x for x in entries if self._claim(x[0]["id"], x[1], e.lower(), now)]
            if not got:
                continue
            summary["due"] += len(got)
            mail = self.work_mail([r for r, _ in got], "reminder", base=s["base"], preview=False)
            subject = mail["subject"]
            ok, detail = True, None
            try:
                send_email(s["cfg"], to=[e], subject=subject, body=mail["text"], html=mail["html"],
                           inline_images={LOGO_CID: (lego_mark_png(), "image/png")})
                summary["emails"] += 1
            except Exception as exc:  # noqa: BLE001 - one bad mailbox must not stop the others; retried next run
                ok, detail = False, str(exc)[:500]
                summary["failed"] += 1
                log.warning("work reminder failed: %s", detail)
            with self.db.begin() as conn:
                record(conn, "reminder", [e], subject, "system:reminders", refs=[r["id"] for r, _ in got], ok=ok, detail=detail, body=mail["html"])
                for r, reason in got:
                    conn.execute(update(work_reminder).where(
                        work_reminder.c.priority_id == r["id"], work_reminder.c.reason == reason, work_reminder.c.recipient == e.lower())
                        .values(status="sent" if ok else "failed", detail=detail))
        return summary

    def _claim(self, pid: int, reason: str, recipient: str, now) -> bool:
        try:
            with self.db.begin() as conn:
                conn.execute(insert(work_reminder).values(priority_id=pid, reason=reason, recipient=recipient, status="sending", attempts=1, at=now))
            return True
        except IntegrityError:
            pass
        with self.db.begin() as conn:       # a failed one may be retried, a limited number of times
            return bool(conn.execute(update(work_reminder).where(
                work_reminder.c.priority_id == pid, work_reminder.c.reason == reason, work_reminder.c.recipient == recipient,
                work_reminder.c.status == "failed", work_reminder.c.attempts < MAX_ATTEMPTS)
                .values(status="sending", attempts=work_reminder.c.attempts + 1, at=now)).rowcount)

    def escalate(self) -> dict:
        """Administration > Email > Reminders, Escalate. Work overdue and not reported that long: the stream's leads are told
        (the SWCI lead already has the overdue reminders). Each (item, person) is claimed first, so a re-run never repeats one."""
        after, t0, now = self.settings.chase.escalate_after, today(), utcnow()
        out = {"escalated": 0, "emails": 0, "failed": 0}
        if not after:
            return out
        with self.db.read() as conn:
            rows = [dict(r) for r in conn.execute(self._select().where(
                wp.c.state == "open", wp.c.status.in_(CHASEABLE), wp.c.due_date <= t0 - timedelta(days=after))).mappings()]
            leads_of = {sid: self._escalate_to(conn, sid) for sid in {r["stream_id"] for r in rows if r["stream_id"]}}
        esc, claims = {}, []
        for r in rows:
            r["late_days"] = (t0 - r["due_date"]).days
            for u in leads_of.get(r["stream_id"], ()):
                why = "escalate:%s" % r["due_date"].isoformat()
                if self._claim(r["id"], why, u, now):
                    esc.setdefault(u, []).append(r)
                    claims.append((r["id"], why, u))
        if not claims:
            return out
        system = Principal(user_id="system:lego", display_name="Lego", roles=())
        with self.db.begin() as conn:
            for r in {r["id"]: r for rs in esc.values() for r in rs}.values():
                who = sorted(u for u, rs in esc.items() if r in rs)
                self._log(conn, r["id"], system, "escalated", r["status"], "%d days overdue: told %s" % (r["late_days"], ", ".join(who)))
            for u, rs in esc.items():
                notify(conn, [u], kind="work", risk_id=None, actor=system.user_id,
                       title="Escalated · %d item%s over %d days overdue, not reported" % (len(rs), "" if len(rs) == 1 else "s", after),
                       body="; ".join("%s · %s (%d days)" % (r["swci"], r["label"], r["late_days"]) for r in rs[:12]) + (" and more" if len(rs) > 12 else ""))
            for pid, why, u in claims:
                conn.execute(update(work_reminder).where(work_reminder.c.priority_id == pid, work_reminder.c.reason == why,
                                                         work_reminder.c.recipient == u).values(status="sent"))
        out["escalated"] = len({r["id"] for rs in esc.values() for r in rs})
        self._escalation_mail(esc, out)
        return out

    def _escalate_to(self, conn, sid: int) -> list[str]:
        """Who hears about work long overdue in a stream: its stream leads and risk leads, active ones."""
        return sorted({u.lower() for (u,) in conn.execute(select(team_member.c.user_id).select_from(
            team_member.join(app_user, func.lower(app_user.c.user_id) == func.lower(team_member.c.user_id))).where(
            team_member.c.team_id == sid, team_member.c.role.in_(("stream_lead", "risk_lead")), app_user.c.active == True))})  # noqa: E712

    def _escalation_mail(self, esc: dict[str, list[dict]], out: dict) -> None:
        with self.db.read() as conn:
            s = mail_settings(conn)
            if not (s["on"] and s["mail_reminders"]):
                return
            emails = {u.lower(): (e or "").strip() for u, e in conn.execute(select(app_user.c.user_id, app_user.c.email).where(
                func.lower(app_user.c.user_id).in_(list(esc)), app_user.c.active == True))}  # noqa: E712
            rows = {r["id"]: r for r in self.mail_rows(conn, [r["id"] for rs in esc.values() for r in rs])}
        for u, rs in esc.items():
            to, mine = emails.get(u), [rows[r["id"]] for r in rs if r["id"] in rows]
            if not to or not mine:
                continue
            mail = self.work_mail(mine, "escalate", base=s["base"], preview=False,
                                  message="Not reported by the SWCI lead, more than %d days after the date. You lead this stream, so Lego lets you know."
                                  % self.settings.chase.escalate_after)
            ok, detail = True, None
            try:
                send_email(s["cfg"], to=[to], subject=mail["subject"], body=mail["text"], html=mail["html"],
                           inline_images={LOGO_CID: (lego_mark_png(), "image/png")})
                out["emails"] += 1
            except Exception as exc:  # noqa: BLE001 - one bad mailbox must not stop the others
                ok, detail = False, str(exc)[:500]
                out["failed"] += 1
                log.warning("escalation email failed: %s", detail)
            with self.db.begin() as conn:
                record(conn, "escalation", [to], mail["subject"], "system:lego", refs=[r["id"] for r in mine], ok=ok, detail=detail, body=mail["html"])
