"""What Lego emails, how it looks, and sending the queue.

- initiative: a risk team member was assigned to an initiative
- work / moved: items were prioritised for a SWCI, or their date changed
Reminders are in work_priority.reminders. All of it is governed by Administration > Email.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, or_, select, update

from app.core.context import today, utcnow
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed, field_error
from app.db.tables import app_user, initiative, initiative_item, initiative_owner, mail_queue, work_update
from app.security.principal import Principal
from app.services import audit, streams
from app.services.email_brand import LOGO_CID, _mini_table, _shell, esc, lego_mark_png, logo_src
from app.services.mail_queue import OFF, mail_settings, record, trail, wanted
from app.services.notify_channels import send_email

log = logging.getLogger("lego.mail")
MAX_LOG = 5000              # rows shown at once; narrow the filter for more
SETTLE_S = 15               # wait this long, so a bulk assignment becomes one email per person
MAX_ATTEMPTS, RETRY_MIN, STALE_H, STUCK_MIN = 5, 5, 24, 15
PRIORITY = {1: "Critical", 2: "High", 3: "Medium", 4: "Low"}
STALE, STUCK = "Not sent within a day", "Interrupted while sending; it may have been delivered."
LABELS = {"initiative": "Initiative assigned", "work": "Items prioritised", "moved": "Date changed", "chase": "Chased", "notice": "Changes emailed", "reminder": "Reminder",
          "manual": "Sent by hand", "report": "Report", "risk": "Risk notification", "test": "Test", "escalation": "Escalated", "alert": "Alert"}
SAID = {"chase": "chased", "alert": "alerted"}       # mail kind -> the history entry holding the sender's note
EMAIL_RE = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+")


def deliver(cfg, to: str | list[str], subject: str, mail: dict) -> None:
    send_email(cfg, to=[to] if isinstance(to, str) else to, subject=" ".join(subject.split()), body=mail["text"], html=mail["html"],
               inline_images={LOGO_CID: (lego_mark_png(), "image/png")})


def initiative_mail(inis: list[dict], *, by: str | None, base: str, preview: bool, message: str | None = None) -> dict:
    one = inis[0] if len(inis) == 1 else None
    title = "%s has been assigned to you" % (one["name"] if one else "%d initiatives" % len(inis))
    intro = message or "%s assigned %s to you in Lego. Prioritise its SWCI work, follow it up, and mark it complete when every item is done." % (
        by or "A risk lead", "this initiative" if one else "these initiatives")
    text, html = [title, "", intro, ""], []
    for x in inis:
        link = "%s/initiatives/%d" % (base, x["id"]) if base and x.get("id") else ""
        facts = [("Priority", PRIORITY.get(x["priority"], "")), ("Target date", x["target_date"].strftime("%d %b %Y") if x["target_date"] else "Not set"),
                 ("Assigned to", ", ".join(x["owners"]))]
        if x.get("items"):
            facts.append(("Scope", "%d item%s on %d SWCI%s" % (x["items"], "" if x["items"] == 1 else "s", x["swcis"], "" if x["swcis"] == 1 else "s")))
        facts += [(k["label"], k["url"]) for k in x["links"]]
        text += [x["name"]] + ([x["note"]] if x["note"] else []) + ["  %s: %s" % f for f in facts] + (["  " + link] if link else []) + [""]
        urls = {k["label"] for k in x["links"]}
        html.append(_mini_table([x["name"], "\u00a0"], ([["What", esc(x["note"]).replace("\n", "<br>")]] if x["note"] else []) + [
            [esc(k), '<a href="%s" style="color:#c40000;">%s</a>' % (esc(v), esc(v)) if k in urls and v.startswith(("http://", "https://")) else esc(v)] for k, v in facts]))
    cta = (base + ("/initiatives/%d" % one["id"] if one and one.get("id") else "/initiatives")) if base else ""
    return {"text": "\n".join(text), "subject": "Lego · %s" % title, "html": _shell(
        title=title, intro=intro, body_inner='<div style="height:14px"></div>'.join(html), base_url=base, logo=logo_src(for_preview=preview), cta_href=cta,
        cta_label="Open the initiative" if one else "Open Lego", subtitle="Initiatives and SWCIs")}


class Mailer:
    def __init__(self, db, settings, prio):
        self.db, self.settings, self.prio = db, settings, prio

    # ── initiatives ──────────────────────────────────────────────────

    @staticmethod
    def _links(raw) -> list[dict]:
        xs = json.loads(raw or "[]") if not isinstance(raw, list) else raw
        return [{"label": str(x.get("label") or ""), "url": str(x.get("url") or "")} for x in xs if x.get("url")]

    def _inis(self, conn, ids: list[int]) -> list[dict]:
        out = []
        for r in conn.execute(select(initiative).where(initiative.c.id.in_(ids or [-1])).order_by(initiative.c.priority, initiative.c.name)).mappings().all():
            n = conn.execute(select(func.count(), func.count(initiative_item.c.application_id.distinct())).where(initiative_item.c.initiative_id == r["id"])).first()
            who = conn.execute(select(app_user.c.user_id, app_user.c.display_name, app_user.c.email, app_user.c.active).where(func.lower(app_user.c.user_id).in_(
                select(func.lower(initiative_owner.c.user_id)).where(initiative_owner.c.initiative_id == r["id"])))).all()
            out.append({"id": r["id"], "name": r["name"], "note": r["note"], "priority": r["priority"], "target_date": r["target_date"], "links": self._links(r["links"]),
                        "items": n[0], "swcis": n[1], "owners": [w[1] for w in who], "people": {w[2].strip(): w[1] for w in who if w[2] and w[3]},
                        "open": r["archived_at"] is None and bool(r["active"])})
        return out

    @staticmethod
    def _may(conn, p: Principal, iid: int | None = None) -> None:
        from app.services.initiative_data import can_define
        if iid and not streams.sees_initiative(conn, p, iid):
            raise NotFound("Initiative not found.")
        if not can_define(conn, p, iid):
            raise Forbidden("Only admins, stream leads and risk leads can email the assignees of an initiative.")

    def _answer(self, s: dict, kind: str, to: dict[str, str], mail: dict, *, none: str) -> dict:
        return {"subject": mail["subject"], "recipients": [{"email": e, "name": n} for e, n in sorted(to.items())], "auto": wanted(s, kind), "on": s["on"],
                "blocked": none if not to else OFF if not s["on"] else None, "html": mail["html"], "text": mail["text"], "count": len(to)}

    def draft_initiative(self, p: Principal, body: dict) -> dict:
        """What assigning it would send, before it is saved."""
        with self.db.read() as conn:
            self._may(conn, p, body.get("id"))
            s = mail_settings(conn)
            ids = [u.lower() for u in body.get("owners") or []]
            who = conn.execute(select(app_user.c.display_name, app_user.c.email).where(
                func.lower(app_user.c.user_id).in_(ids or [""]), app_user.c.active == True)).all()  # noqa: E712
            iid = body.get("id")
            kept = next(iter(self._inis(conn, [iid])), None) if iid else None
        td = body.get("target_date")
        x = {"id": iid, "name": (body.get("name") or "").strip() or "New initiative", "note": body.get("note"), "priority": body.get("priority") or 2,
             "target_date": date.fromisoformat(td[:10]) if td else None, "links": self._links(body.get("links") or []), "owners": [w[0] for w in who],
             "items": kept["items"] if kept else 0, "swcis": kept["swcis"] if kept else 0}
        before = {e.lower() for e in (kept or {}).get("people", {})}       # only new assignees are told
        to = {w[1].strip(): w[0] for w in who if w[1] and w[1].strip().lower() not in before}
        return self._answer(s, "initiative", to, initiative_mail([x], by=p.display_name, base=s["base"], preview=True),
                            none="Nobody new to tell: choose someone with an email address who isn't assigned yet.")

    def initiative(self, p: Principal, iid: int, body: dict, *, send: bool) -> dict:
        """Preview, or send now, to the people assigned to it."""
        msg = (body.get("message") or "").strip()[:2000] or None
        with self.db.read() as conn:
            self._may(conn, p, iid)
            s = mail_settings(conn)
            x = next(iter(self._inis(conn, [iid])), None)
        if not x:
            raise NotFound("Initiative not found.")
        to = x["people"]
        mail = initiative_mail([x], by=p.display_name, base=s["base"], preview=not send, message=msg)
        out = self._answer(s, "initiative", to, mail, none="Nobody assigned has an email address.")
        if not send:
            return out
        if out["blocked"]:
            raise ValidationFailed(out["blocked"], [field_error("email", out["blocked"])])
        if sorted(body.get("confirm_recipients") or []) != sorted(to):
            raise Conflict("The recipients changed since you previewed. Check the list and send again.")
        self._send_now(s, p, "manual", sorted(to), mail, [iid], "initiative", iid, msg)
        return out

    def _send_now(self, s, p, kind, to, mail, refs, entity, eid, msg=None) -> None:
        try:
            deliver(s["cfg"], to, mail["subject"], mail)
        except Exception as exc:  # noqa: BLE001 - tell the person who clicked Send
            log.exception("email failed kind=%s", kind)
            with self.db.begin() as conn:
                record(conn, kind, to, mail["subject"], p.user_id, refs=refs, ok=False, detail=str(exc), body=mail["html"])
            raise ValidationFailed("The email could not be sent: %s" % str(exc)[:200], [field_error("email", "send failed")])
        with self.db.begin() as conn:
            record(conn, kind, to, mail["subject"], p.user_id, refs=refs, body=mail["html"])
            audit.write(conn, actor=p.user_id, entity_type=entity, entity_id=eid, action="emailed", changes=[
                {"field": "recipients", "old": None, "new": to}], reason=msg)

    def flags(self) -> dict:
        """What is sent by itself, for the forms that offer to email."""
        with self.db.read() as conn:
            s = mail_settings(conn)
        return {"on": s["on"], "initiative": bool(s["mail_initiative"]), "work": bool(s["mail_work"])}

    # ── administration ───────────────────────────────────────────────

    def sample(self, p: Principal, kind: str, preview: bool = True) -> dict:
        """How each automatic email looks, with made-up content and the saved settings."""
        p.require("admin.meta")
        if kind not in ("initiative", "work", "reminder"):
            raise NotFound("There is no such email.")
        with self.db.read() as conn:
            s = mail_settings(conn)
        t0 = today()
        if kind == "initiative":
            return initiative_mail([{"id": None, "name": "Password Rotation", "note": "Rotate service account passwords that are older than policy allows.", "priority": 1,
                                     "target_date": t0 + timedelta(days=30), "links": [], "items": 7, "swcis": 5, "owners": ["Sample Person"]}],
                                   by=p.display_name, base=s["base"], preview=preview)
        rows = [{"id": None, "application_id": None, "swci": "SWCI-0000", "app_name": "Sample Service", "label": "Password Rotation", "title": t, "due_date": t0 + timedelta(days=d),
                 "rank": i, "note": "Please do this before the audit" if i == 1 else None, "status": "assigned", "assignee": None, "assignee_name": "Sample Lead",
                 "initiative": None, "fields": [{"label": "Account", "value": t}, {"label": "System", "value": "Oracle"}, {"label": "Environment", "value": "PROD"}]}
                for i, (t, d) in enumerate((("svc_sample_db", 3), ("svc_sample_mq", -2 if kind == "reminder" else 10)), 1)]
        return self.prio.work_mail(rows, kind, base=s["base"], preview=preview, by=p.display_name)

    def test(self, p: Principal, to: str) -> dict:
        p.require("admin.meta")
        to = (to or "").strip()
        if not EMAIL_RE.fullmatch(to):
            raise ValidationFailed("Enter one email address.", [field_error("to", "not an email address")])
        with self.db.read() as conn:
            s = mail_settings(conn)
        mail = dict(self.sample(p, "work", preview=False), subject="Lego · test email")
        self._send_now(s, p, "test", [to], mail, [], "notification_setting", "1")
        return {"sent": to}

    def log(self, p: Principal, days: int | None = 7, kind: str | None = None, status: str | None = None, q: str | None = None,
            since: date | None = None, until: date | None = None) -> dict:
        """The email audit. ``days``: the last N days (None = all); ``since``/``until`` (server days) instead, if given."""
        p.require("admin.meta")
        M, cond = mail_queue.c, []
        if since or until:
            for d, after in ((since, True), (until, False)):
                if d:
                    t = datetime.combine(d if after else d + timedelta(days=1), time()).astimezone(timezone.utc).replace(tzinfo=None)
                    cond.append(M.at >= t if after else M.at < t)
        elif days is not None:
            cond.append(M.at >= utcnow() - timedelta(days=days))
        if kind:
            cond.append(M.kind.in_(kind.split(",")))
        for w in (q or "").split():
            cond.append(or_(M.recipient.contains(w, autoescape=True), M.subject.contains(w, autoescape=True), M.actor.contains(w, autoescape=True)))
        with self.db.read() as conn:
            # Numbers are over everything that matches; the status only narrows the list.
            stats = conn.execute(select(M.at, M.status, M.recipient).where(*cond)).all()
            lst = select(*[c for c in mail_queue.c if c.name not in ("body", "refs")]).where(*cond)
            if status:
                lst = lst.where(M.status.in_({"queued": ("queued", "sending")}.get(status, (status,))))
            rows = conn.execute(lst.order_by(M.at.desc(), M.id.desc()).limit(MAX_LOG)).mappings().all()
            actors = sorted({r["actor"].lower() for r in rows})
            names = {u.lower(): n for i in range(0, len(actors), 900) for u, n in conn.execute(
                select(app_user.c.user_id, app_user.c.display_name).where(func.lower(app_user.c.user_id).in_(actors[i:i + 900])))}
        counts, per = {"queued": 0, "sent": 0, "failed": 0, "cancelled": 0}, {}
        for at, st, _ in stats:
            st = "queued" if st == "sending" else st
            counts[st] += 1
            d = per.setdefault(at.replace(tzinfo=timezone.utc).astimezone().date().isoformat(), {"sent": 0, "failed": 0})
            if st in d:
                d[st] += 1
        return {"counts": counts, "people": len({e.lower() for _, st, e in stats if st == "sent"}), "truncated": len(rows) >= MAX_LOG, "today": today().isoformat(),
                "per_day": [{"day": k, **v} for k, v in sorted(per.items())], "kinds": [{"value": k, "label": v} for k, v in LABELS.items()],
                "items": [{"id": r["id"], "kind": r["kind"], "label": LABELS.get(r["kind"], r["kind"]), "recipient": r["recipient"], "subject": r["subject"],
                           "status": r["status"], "actor": r["actor"], "actor_name": "Lego" if r["actor"].startswith("system") else names.get(r["actor"].lower(), r["actor"]),
                           "at": r["at"].isoformat() + "Z", "created_at": r["created_at"].isoformat() + "Z", "detail": r["detail"],
                           "attempts": r["attempts"] if r["attempts"] < 99 else 1,
                           "can_retry": r["status"] == "failed" and r["kind"] in ("initiative", "work", "moved", "chase")} for r in rows]}

    def sent_mail(self, p: Principal, mid: int) -> dict:
        """One email as it was sent, and its history from the append-only audit."""
        p.require("admin.meta")
        with self.db.read() as conn:
            r = conn.execute(select(mail_queue).where(mail_queue.c.id == mid)).mappings().first()
            if not r:
                raise NotFound("That email is not in the log.")
            events = audit.history(conn, "email", mid)
        body = r["body"] or ""
        # The logo travels with the email; here it has to be in the page. Plain-text emails are shown as they are.
        html = body.replace("cid:" + LOGO_CID, logo_src(for_preview=True)) if body.lstrip().startswith("<") else (
            '<pre style="font:14px/1.5 sans-serif;white-space:pre-wrap;padding:16px">%s</pre>' % esc(body) if body else "")
        return {"id": mid, "subject": r["subject"], "html": html, "recipients": [{"email": r["recipient"], "name": r["recipient"]}], "text": "",
                "blocked": None if body else "The text isn't kept for this one: it was not sent yet, or dropped.",
                "events": [{"at": e["at"], "action": e["action"], "actor": e["actor"], "detail": e["reason"]} for e in events]}

    def retry(self, p: Principal, mid: int) -> dict:
        p.require("admin.meta")
        now = utcnow()
        with self.db.begin() as conn:
            n = conn.execute(update(mail_queue).where(mail_queue.c.id == mid, mail_queue.c.status == "failed", mail_queue.c.kind.in_(("initiative", "work", "moved", "chase")))
                             .values(status="queued", attempts=0, created_at=now, at=now, detail=None)).rowcount
            if not n:
                raise Conflict("That email isn't waiting to be retried.")
            audit.write(conn, actor=p.user_id, entity_type="mail", entity_id=mid, action="retried", changes=[])
        return self.log(p)

    # ── the queue ────────────────────────────────────────────────────

    def flush(self, *, settle_s: int = SETTLE_S) -> dict:
        """Send what is waiting: one email per person, kind and sender. Safe in several processes at once."""
        now, done = utcnow(), {"sent": 0, "failed": 0, "cancelled": 0}
        M = mail_queue.c
        with self.db.begin() as conn:
            s = mail_settings(conn)
            # Crashed while sending: it may have gone out, so never again by itself.
            for x in conn.execute(select(M.id, M.kind, M.recipient, M.actor).where(M.status == "sending", M.at < now - timedelta(minutes=STUCK_MIN))).all():
                if conn.execute(update(mail_queue).where(M.id == x[0], M.status == "sending").values(status="failed", attempts=99, detail=STUCK)).rowcount:
                    trail(conn, x[0], x[1], x[2], None, "failed", x[3], STUCK)
            # Not sent for a day (email off, or no mail server): old news would only confuse.
            for x in conn.execute(select(M.id, M.kind, M.recipient, M.actor).where(
                    M.status.in_(("queued", "failed")), M.attempts < MAX_ATTEMPTS, M.created_at < now - timedelta(hours=STALE_H)).limit(2000)).all():
                if conn.execute(update(mail_queue).where(M.id == x[0], M.status.in_(("queued", "failed"))).values(status="cancelled", at=now, detail=STALE)).rowcount:
                    done["cancelled"] += 1
                    trail(conn, x[0], x[1], x[2], None, "cancelled", x[3], STALE)
        if not s["on"]:
            return done
        with self.db.read() as conn:
            rows = [dict(r) for r in conn.execute(select(mail_queue).where(((M.status == "queued") & (M.at <= now - timedelta(seconds=settle_s))) | (
                (M.status == "failed") & (M.attempts < MAX_ATTEMPTS) & (M.at < now - timedelta(minutes=RETRY_MIN)))).order_by(M.id).limit(2000)).mappings()]
        groups: dict[tuple, list[dict]] = {}
        for r in rows:
            groups.setdefault((r["recipient"].lower(), r["kind"], r["actor"].lower()), []).append(r)
        for (_, kind, actor), xs in groups.items():
            got = []
            with self.db.begin() as conn:
                for x in xs:
                    if conn.execute(update(mail_queue).where(M.id == x["id"], M.status == x["status"], M.attempts == x["attempts"]).values(
                            status="sending", attempts=x["attempts"] + 1, at=now)).rowcount:
                        got.append(x)
            if not got:
                continue
            refs = sorted({i for x in got for i in json.loads(x["refs"])})
            status, subject, detail, body = "sent", None, None, None
            try:
                mail = self._build(s, kind, got[0]["recipient"], refs, actor)
                if mail is None:
                    status, detail = "cancelled", "Nothing left to tell: it was taken back or done"
                else:
                    subject, body = mail["subject"], mail["html"]
                    deliver(s["cfg"], got[0]["recipient"], subject, mail)
            except Exception as exc:  # noqa: BLE001 - one bad address must not stop the others
                status, detail = "failed", str(exc)[:500]
                log.warning("email failed kind=%s: %s", kind, detail)
            done[status] += 1
            with self.db.begin() as conn:
                conn.execute(update(mail_queue).where(M.id.in_([x["id"] for x in got])).values(
                    status=status, at=utcnow(), subject=(subject or None) and subject[:300], detail=detail, body=body))
                for x in got:
                    trail(conn, x["id"], kind, x["recipient"], subject, status, x["actor"], detail)
        return done

    def _build(self, s: dict, kind: str, to: str, refs: list[int], actor: str) -> dict | None:
        with self.db.read() as conn:
            by = None if actor.startswith("system") else (
                conn.execute(select(app_user.c.display_name).where(func.lower(app_user.c.user_id) == actor)).scalar() or actor)
            if kind == "initiative":
                xs = [x for i in range(0, len(refs), 500) for x in self._inis(conn, refs[i:i + 500])
                      if x["open"] and to.lower() in {e.lower() for e in x["people"]}]
                return initiative_mail(xs, by=by, base=s["base"], preview=False) if xs else None
            rows = self.prio.mail_rows(conn, refs)
            # A chase or an alert carries the sender's note: the newest one they wrote on these items.
            said = conn.execute(select(work_update.c.comment).where(
                work_update.c.priority_id.in_(refs[:900] or [-1]), work_update.c.action == SAID[kind], func.lower(work_update.c.actor) == actor,
                work_update.c.comment.isnot(None)).order_by(work_update.c.id.desc()).limit(1)).scalar() if kind in SAID and by else None
        return self.prio.work_mail(rows, kind, base=s["base"], preview=False, by=by, said=said) if rows else None

