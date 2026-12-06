"""Follows + in-app inbox.

Every audited change to a risk flows through ``on_risk_event`` (called by
``audit.write``), which:
  * auto-follows the people involved (creator, risk owner, remediation owner,
    whoever comments or edits);
  * notifies followers of what changed (never the person who made the change);
  * sends targeted notices: "assigned to you", "new item in your team's
    queue", "@mentioned you".
Approval requests/decisions and acceptance expiry use ``notify`` directly.
"""
from __future__ import annotations

import re
from typing import Iterable

from sqlalchemy import and_, delete, func, insert, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from app.core.context import utcnow
from app.db.tables import app_user, inbox_item, risk, risk_follow, team, team_member
from app.security.principal import Principal
from app.services import live

MENTION_RE = re.compile(r"@([A-Za-z0-9][A-Za-z0-9._\-\\]{1,127})")
FIELD_NAMES = {"status_code": "status", "severity_code": "severity", "category_code": "category",
               "remediation_owner": "remediation owner", "risk_owner": "risk owner", "due_date": "due date",
               "assigned_team_id": "team", "inherent_score": "inherent score", "residual_score": "residual score"}
ACTION_TEXT = {"created": "raised", "updated": "updated", "status_changed": "moved", "owner_changed": "reassigned",
               "due_date_changed": "changed the due date of", "commented": "commented on",
               "approval_requested": "asked for approval on", "approval_approved": "approved",
               "approval_rejected": "rejected the request on", "acceptance_expired": "acceptance expired for"}


def _follow(conn: Connection, risk_id: int, user_ids: Iterable[str]) -> None:
    users = {u.strip().lower() for u in user_ids if u and not u.startswith("system")}
    if not users:
        return
    have = {r[0] for r in conn.execute(select(risk_follow.c.user_id).where(
        risk_follow.c.risk_id == risk_id, risk_follow.c.user_id.in_(list(users))))}
    now = utcnow()
    for u in users - have:
        try:
            conn.execute(insert(risk_follow).values(risk_id=risk_id, user_id=u, created_at=now))
        except IntegrityError:
            pass


def notify(conn: Connection, users: Iterable[str], *, kind: str, risk_id: int | None, title: str,
           body: str | None = None, actor: str | None = None) -> int:
    uniq = sorted({u.strip().lower() for u in users if u and (not actor or u.lower() != actor.lower())})
    # One notice per person per risk per transaction: the first (most specific) wins,
    # so an approval decision isn't followed by a generic "changed" for the same act.
    tx = conn.get_transaction()
    seen_key, seen = conn.info.get("lego_notified", (None, set()))
    if seen_key is not tx:
        seen = set()
    uniq = [u for u in uniq if (u, risk_id) not in seen]
    seen.update((u, risk_id) for u in uniq)
    conn.info["lego_notified"] = (tx, seen)
    if not uniq:
        return 0
    now = utcnow()
    conn.execute(insert(inbox_item), [{"user_id": u, "kind": kind, "risk_id": risk_id, "title": title[:300],
                                       "body": (body or None) and body[:1000], "actor": actor, "created_at": now}
                                      for u in uniq])
    # Their open tabs hear about it once this commits (services/live.py).
    live.queue(conn, uniq, {"type": "inbox", "kind": kind, "title": title[:300], "actor": actor, "at": now.isoformat() + "Z"})
    return len(uniq)


def _describe(changes: list[dict] | None) -> str:
    parts = []
    for c in (changes or [])[:4]:
        f = c.get("field", "")
        if f.startswith("attributes."):
            f = f[11:].replace("_", " ")
        name = FIELD_NAMES.get(f, f.replace("_", " "))
        if f in ("evidence", "evidence_links", "comment"):
            continue
        new = c.get("new")
        parts.append("%s → %s" % (name, "—" if new in (None, "", []) else new) if not isinstance(new, list) else name)
    return "; ".join(parts)


def on_risk_event(conn: Connection, *, risk_id, actor: str, action: str, changes: list[dict] | None,
                  reason: str | None) -> None:
    try:
        rid = int(risk_id)
    except (TypeError, ValueError):
        return
    row = conn.execute(select(risk.c.risk_key, risk.c.title, risk.c.created_by, risk.c.risk_owner,
                              risk.c.remediation_owner).where(risk.c.id == rid)).mappings().first()
    if not row:
        return
    changes = changes or []
    by_field = {c.get("field"): c for c in changes}
    involved = [row["created_by"], row["risk_owner"], row["remediation_owner"]]
    if action in ("updated", "owner_changed", "status_changed", "commented", "due_date_changed", "created"):
        involved.append(actor)
    _follow(conn, rid, involved)

    key = row["risk_key"] or "#%d" % rid
    who = actor
    targeted: set[str] = set()

    # Assigned to a person
    ro = by_field.get("remediation_owner")
    if ro and ro.get("new"):
        notify(conn, [ro["new"]], kind="assigned", risk_id=rid, actor=actor,
               title="%s · assigned to you" % key, body="%s assigned you: %s" % (who, row["title"]))
        targeted.add(str(ro["new"]).lower())
    # New item in a team's queue
    tm = by_field.get("assigned_team_id")
    if tm and tm.get("new"):
        members = [r[0] for r in conn.execute(select(team_member.c.user_id).where(team_member.c.team_id == int(tm["new"])))]
        tname = conn.execute(select(team.c.name).where(team.c.id == int(tm["new"]))).scalar() or "your team"
        notify(conn, [m for m in members if m.lower() not in targeted], kind="team", risk_id=rid, actor=actor,
               title="%s · new in %s" % (key, tname), body=row["title"])
        targeted |= {m.lower() for m in members}
    # @mentions in comments
    if action == "commented":
        text = " ".join(str(c.get("new") or "") for c in changes)
        mentioned = {m.lower().rstrip(".") for m in MENTION_RE.findall(text)}
        if mentioned:
            real = [r[0] for r in conn.execute(select(app_user.c.user_id).where(
                func.lower(app_user.c.user_id).in_(list(mentioned)), app_user.c.active == True))]  # noqa: E712
            notify(conn, real, kind="mention", risk_id=rid, actor=actor,
                   title="%s · %s mentioned you" % (key, who), body=text[:300])
            _follow(conn, rid, real)
            targeted |= {u.lower() for u in real}
    # Everyone following, about the change itself
    followers = [r[0] for r in conn.execute(select(risk_follow.c.user_id).where(risk_follow.c.risk_id == rid))]
    detail = _describe(changes) if action not in ("created", "commented") else (
        row["title"] if action == "created" else (" ".join(str(c.get("new") or "") for c in changes))[:200])
    if reason and action not in ("commented",):
        detail = (detail + " — “%s”" % reason) if detail else "“%s”" % reason
    notify(conn, [f for f in followers if f.lower() not in targeted], kind="change", risk_id=rid, actor=actor,
           title="%s · %s %s it" % (key, who, ACTION_TEXT.get(action, action.replace("_", " "))), body=detail or None)


class InboxService:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def _mine(p: Principal) -> list:
        """A SWCI lead only gets notices about prioritised work: risk notices quote comments and
        values from risks they may not open (e.g. after an @mention, or from before they were restricted)."""
        c = [inbox_item.c.user_id == p.user_id.lower()]
        return c + [inbox_item.c.kind == "work"] if p.restricted else c

    def list(self, p: Principal, unread_only: bool = False, limit: int = 50) -> dict:
        with self.db.read() as conn:
            q = select(inbox_item, risk.c.risk_key).select_from(
                inbox_item.outerjoin(risk, risk.c.id == inbox_item.c.risk_id)).where(*self._mine(p))
            if unread_only:
                q = q.where(inbox_item.c.read_at.is_(None))
            rows = conn.execute(q.order_by(inbox_item.c.created_at.desc(), inbox_item.c.id.desc()).limit(min(limit, 200))).mappings()
            items = [{"id": r["id"], "kind": r["kind"], "risk_id": r["risk_id"], "risk_key": r["risk_key"],
                      "title": r["title"], "body": r["body"], "actor": r["actor"],
                      "created_at": r["created_at"].isoformat() + "Z", "read": r["read_at"] is not None} for r in rows]
            unread = conn.execute(select(func.count()).select_from(inbox_item).where(
                *self._mine(p), inbox_item.c.read_at.is_(None))).scalar()
        return {"items": items, "unread": int(unread or 0)}

    def unread_count(self, p: Principal) -> int:
        with self.db.read() as conn:
            return int(conn.execute(select(func.count()).select_from(inbox_item).where(
                *self._mine(p), inbox_item.c.read_at.is_(None))).scalar() or 0)

    def mark_read(self, p: Principal, ids: list[int] | None = None, risk_id: int | None = None) -> int:
        conds = [*self._mine(p), inbox_item.c.read_at.is_(None)]
        if ids:
            conds.append(inbox_item.c.id.in_(ids[:500]))
        if risk_id:
            conds.append(inbox_item.c.risk_id == risk_id)
        with self.db.begin() as conn:
            return conn.execute(update(inbox_item).where(and_(*conds)).values(read_at=utcnow())).rowcount

    # ── follows ──────────────────────────────────────────────────────

    def follow(self, p: Principal, risk_id: int, on: bool) -> dict:
        uid = p.user_id.lower()
        with self.db.begin() as conn:
            if on:
                _follow(conn, risk_id, [uid])
            else:
                conn.execute(delete(risk_follow).where(risk_follow.c.risk_id == risk_id, risk_follow.c.user_id == uid))
            return self._state(conn, risk_id, uid)

    def state(self, p: Principal, risk_id: int) -> dict:
        with self.db.read() as conn:
            return self._state(conn, risk_id, p.user_id.lower())

    @staticmethod
    def _state(conn, risk_id: int, uid: str) -> dict:
        users = [r[0] for r in conn.execute(select(risk_follow.c.user_id).where(risk_follow.c.risk_id == risk_id))]
        return {"following": uid in users, "followers": len(users)}
