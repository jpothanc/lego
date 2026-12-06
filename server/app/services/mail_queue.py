"""Email settings, and the queue automatic emails go through.

``queue`` is called inside the transaction of what caused the email, so neither can
happen without the other. A row holds what the email is about, not its text: it is
written when it is sent, from what is true then. See services/mailer.py.
"""
from __future__ import annotations

import json
import os
from typing import Iterable

from sqlalchemy import insert, select

from app.core.context import utcnow
from app.db.tables import mail_queue, notification_setting
from app.services import audit
from app.services.notify_channels import EmailChannelSettings

# kind -> the switch in Administration > Email that governs it
SWITCH = {"initiative": "mail_initiative", "work": "mail_work", "moved": "mail_work", "chase": "mail_work", "alert": "mail_work", "reminder": "mail_reminders"}
DEFAULTS = {"mail_initiative": True, "mail_work": True, "mail_reminders": True, "remind_before": 5, "remind_every": 1, "remind_late_every": 1}
OFF = "Email is turned off in Administration → Email."


def mail_settings(conn) -> dict:
    """on, base, cfg (for send_email) and the preferences."""
    r = conn.execute(select(notification_setting).where(notification_setting.c.id == 1)).mappings().first()
    r = dict(r) if r else {}
    cfg = EmailChannelSettings(enabled=bool(r.get("email_enabled")), from_address=r.get("from_address") or "lego@example.com",
                               sendmail_path=os.environ.get("LEGO_SENDMAIL") or r.get("sendmail_path") or "/usr/sbin/sendmail")
    return {"on": cfg.enabled, "cfg": cfg, "base": (os.environ.get("LEGO_BASE_URL") or r.get("base_url") or "").rstrip("/"),
            **{k: r.get(k) if r.get(k) is not None else v for k, v in DEFAULTS.items()}}


def wanted(s: dict, kind: str, override: bool | None = None) -> bool:
    """Whether to email. ``override``: what the person chose for this one, over the setting."""
    return bool(s["on"] and (s[SWITCH[kind]] if override is None else override))


def queue(conn, kind: str, to: Iterable[str], refs: list[int], actor: str) -> list[str]:
    now, out = utcnow(), sorted({e.strip().lower(): e.strip() for e in to if e and e.strip()}.values())
    if out and refs:
        conn.execute(insert(mail_queue), [dict(kind=kind, recipient=e, refs=json.dumps(sorted(set(refs))), status="queued", attempts=0, actor=actor,
                                               created_at=now, at=now) for e in out])
    return out


def trail(conn, mid: int, kind: str, to: str, subject: str | None, status: str, actor: str, detail: str | None = None) -> None:
    """The append-only audit: every email that was sent, failed or dropped."""
    audit.write(conn, actor=actor, entity_type="email", entity_id=mid, action=status, reason=detail, changes=[
        {"field": f, "old": None, "new": v} for f, v in (("kind", kind), ("to", to), ("subject", subject)) if v])


def record(conn, kind: str, to: Iterable[str], subject: str, actor: str, *, refs=(), ok: bool = True, detail: str | None = None,
           body: str | None = None) -> None:
    """An email sent directly (manual, reminder, report, test): into the log and the audit."""
    now, status = utcnow(), "sent" if ok else "failed"
    for e in to:
        mid = conn.execute(insert(mail_queue).values(
            kind=kind, recipient=e[:256], refs=json.dumps(list(refs)), subject=subject[:300], status=status, attempts=99, actor=actor, created_at=now, at=now,
            detail=(detail or None) and detail[:500], body=body)).inserted_primary_key[0]
        trail(conn, mid, kind, e, subject, status, actor, detail)
