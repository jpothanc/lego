"""Distribution lists (email groups) for reminders and future scheduled reports."""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import delete, insert, select, update
from sqlalchemy.engine import RowMapping

from app.core.context import utcnow
from app.core.errors import Conflict, NotFound, ValidationFailed, field_error
from app.db.engine import Database
from app.db.tables import app_user, email_group, email_group_member
from app.security.principal import Principal
from app.services import audit

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,78}$")


def _group_out(r: RowMapping, members: list[dict] | None = None) -> dict:
    out = {
        "id": r["id"], "group_key": r["group_key"], "name": r["name"],
        "description": r["description"], "active": bool(r["active"]), "version": r["version"],
        "updated_at": r["updated_at"].isoformat() + "Z" if r["updated_at"] else None,
        "member_count": len(members) if members is not None else None,
    }
    if members is not None:
        out["members"] = members
    return out


def _member_out(r: RowMapping, names: dict[str, str] | None = None) -> dict:
    uid = r["user_id"]
    return {
        "id": r["id"], "kind": r["kind"], "user_id": uid, "email": r["email"],
        "display_name": (names or {}).get((uid or "").lower()) if uid else None,
    }


class EmailGroupService:
    def __init__(self, db: Database):
        self.db = db

    def list(self, p: Principal, *, readers: bool = False) -> list[dict]:
        # readers: risk leads and Risk team picking a group when they send a report. They cannot edit groups.
        if not readers:
            p.require("admin.meta")
        with self.db.read() as conn:
            groups = list(conn.execute(select(email_group).order_by(
                email_group.c.name, email_group.c.id)).mappings())
            counts = {}
            for gid, in conn.execute(select(email_group_member.c.group_id)):
                counts[gid] = counts.get(gid, 0) + 1
            out = []
            for g in groups:
                row = _group_out(g, [])
                row["member_count"] = counts.get(g["id"], 0)
                row.pop("members", None)
                out.append(row)
            return out

    def get(self, p: Principal, group_id: int) -> dict:
        p.require("admin.meta")
        with self.db.read() as conn:
            g = conn.execute(select(email_group).where(email_group.c.id == group_id)).mappings().first()
            if not g:
                raise NotFound("Email group not found.")
            members, names = self._members(conn, group_id)
            return _group_out(g, members)

    def create(self, p: Principal, payload: dict) -> dict:
        p.require("admin.meta")
        vals = self._validate_group(payload, creating=True)
        now = utcnow()
        with self.db.begin() as conn:
            if conn.execute(select(email_group.c.id).where(
                    email_group.c.group_key == vals["group_key"])).first():
                raise ValidationFailed("Invalid group.", [field_error("group_key", "already exists")])
            gid = conn.execute(insert(email_group).values(
                **vals, created_at=now, created_by=p.user_id, updated_at=now, updated_by=p.user_id, version=1
            )).inserted_primary_key[0]
            audit.write(conn, actor=p.user_id, entity_type="email_group", entity_id=vals["group_key"],
                        action="created", changes=[{"field": k, "old": None, "new": v} for k, v in vals.items()])
            g = conn.execute(select(email_group).where(email_group.c.id == gid)).mappings().one()
            return _group_out(g, [])

    def update(self, p: Principal, group_id: int, payload: dict) -> dict:
        p.require("admin.meta")
        with self.db.begin() as conn:
            cur = conn.execute(select(email_group).where(email_group.c.id == group_id)).mappings().first()
            if not cur:
                raise NotFound("Email group not found.")
            if "version" in payload and int(payload["version"]) != int(cur["version"]):
                raise Conflict("This group was changed. Reload and try again.")
            vals = self._validate_group({**dict(cur), **payload}, creating=False)
            vals.pop("group_key", None)  # immutable
            store = {**vals, "updated_at": utcnow(), "updated_by": p.user_id, "version": int(cur["version"]) + 1}
            conn.execute(update(email_group).where(
                email_group.c.id == group_id, email_group.c.version == cur["version"]).values(**store))
            audit.write(conn, actor=p.user_id, entity_type="email_group", entity_id=cur["group_key"],
                        action="updated",
                        changes=audit.diff(dict(cur), {**dict(cur), **vals}, vals.keys()) or None)
            g = conn.execute(select(email_group).where(email_group.c.id == group_id)).mappings().one()
            members, _ = self._members(conn, group_id)
            return _group_out(g, members)

    def delete(self, p: Principal, group_id: int) -> None:
        p.require("admin.meta")
        with self.db.begin() as conn:
            cur = conn.execute(select(email_group).where(email_group.c.id == group_id)).mappings().first()
            if not cur:
                raise NotFound("Email group not found.")
            conn.execute(delete(email_group_member).where(email_group_member.c.group_id == group_id))
            conn.execute(delete(email_group).where(email_group.c.id == group_id))
            audit.write(conn, actor=p.user_id, entity_type="email_group", entity_id=cur["group_key"],
                        action="deleted")

    def add_member(self, p: Principal, group_id: int, payload: dict) -> dict:
        p.require("admin.meta")
        kind = (payload.get("kind") or "").strip()
        user_id = (payload.get("user_id") or "").strip().lower() or None
        email = (payload.get("email") or "").strip() or None
        errs = []
        if kind not in ("user", "email"):
            errs.append(field_error("kind", "must be user or email"))
        if kind == "user":
            if not user_id:
                errs.append(field_error("user_id", "required"))
            email = None
        else:
            if not email or not _EMAIL_RE.match(email):
                errs.append(field_error("email", "valid email required"))
            user_id = None
        if errs:
            raise ValidationFailed("Invalid member.", errs)

        with self.db.begin() as conn:
            g = conn.execute(select(email_group).where(email_group.c.id == group_id)).mappings().first()
            if not g:
                raise NotFound("Email group not found.")
            if kind == "user":
                u = conn.execute(select(app_user).where(app_user.c.user_id == user_id)).mappings().first()
                if not u:
                    raise ValidationFailed("Invalid member.", [field_error("user_id", "not a registered user")])
                if conn.execute(select(email_group_member.c.id).where(
                        email_group_member.c.group_id == group_id,
                        email_group_member.c.user_id == user_id)).first():
                    raise ValidationFailed("Invalid member.", [field_error("user_id", "already in this group")])
            else:
                if conn.execute(select(email_group_member.c.id).where(
                        email_group_member.c.group_id == group_id,
                        email_group_member.c.email == email)).first():
                    raise ValidationFailed("Invalid member.", [field_error("email", "already in this group")])

            mid = conn.execute(insert(email_group_member).values(
                group_id=group_id, kind=kind, user_id=user_id, email=email,
                created_at=utcnow(), created_by=p.user_id,
            )).inserted_primary_key[0]
            audit.write(conn, actor=p.user_id, entity_type="email_group", entity_id=g["group_key"],
                        action="item_added",
                        changes=[{"field": "member", "old": None, "new": user_id or email}])
            row = conn.execute(select(email_group_member).where(email_group_member.c.id == mid)).mappings().one()
            names = {}
            if user_id:
                names[user_id] = conn.execute(select(app_user.c.display_name).where(
                    app_user.c.user_id == user_id)).scalar() or user_id
            return _member_out(row, names)

    def add_emails_bulk(self, p: Principal, group_id: int, text: str) -> dict:
        """Paste many: one email per line (commas/semicolons also accepted)."""
        p.require("admin.meta")
        raw = text or ""
        parts: list[str] = []
        for line in raw.replace(";", "\n").replace(",", "\n").splitlines():
            e = line.strip()
            if e:
                parts.append(e)
        # de-dupe preserving order
        seen: set[str] = set()
        emails: list[str] = []
        for e in parts:
            low = e.lower()
            if low in seen:
                continue
            seen.add(low)
            emails.append(e)

        invalid = [e for e in emails if not _EMAIL_RE.match(e)]
        if invalid:
            raise ValidationFailed("Invalid email list.", [
                field_error("emails", "not a valid email: " + ", ".join(invalid[:5])
                            + ("…" if len(invalid) > 5 else ""))
            ])
        if not emails:
            raise ValidationFailed("Invalid email list.", [field_error("emails", "paste at least one address")])

        with self.db.begin() as conn:
            g = conn.execute(select(email_group).where(email_group.c.id == group_id)).mappings().first()
            if not g:
                raise NotFound("Email group not found.")
            existing = {((r[0] or "").lower()) for r in conn.execute(
                select(email_group_member.c.email).where(
                    email_group_member.c.group_id == group_id,
                    email_group_member.c.kind == "email"))}
            added = 0
            skipped = 0
            now = utcnow()
            for e in emails:
                if e.lower() in existing:
                    skipped += 1
                    continue
                conn.execute(insert(email_group_member).values(
                    group_id=group_id, kind="email", user_id=None, email=e,
                    created_at=now, created_by=p.user_id,
                ))
                existing.add(e.lower())
                added += 1
            if added:
                audit.write(conn, actor=p.user_id, entity_type="email_group", entity_id=g["group_key"],
                            action="item_added",
                            changes=[{"field": "emails_added", "old": None, "new": added}])
            return {"added": added, "skipped": skipped, "total": len(emails)}

    def remove_member(self, p: Principal, group_id: int, member_id: int) -> None:
        p.require("admin.meta")
        with self.db.begin() as conn:
            g = conn.execute(select(email_group).where(email_group.c.id == group_id)).mappings().first()
            if not g:
                raise NotFound("Email group not found.")
            m = conn.execute(select(email_group_member).where(
                email_group_member.c.id == member_id, email_group_member.c.group_id == group_id)).mappings().first()
            if not m:
                raise NotFound("Member not found.")
            conn.execute(delete(email_group_member).where(email_group_member.c.id == member_id))
            audit.write(conn, actor=p.user_id, entity_type="email_group", entity_id=g["group_key"],
                        action="item_deleted",
                        changes=[{"field": "member", "old": m["user_id"] or m["email"], "new": None}])

    def resolve_emails(self, conn, group_keys: list[str], users: dict[str, dict]) -> dict[str, str]:
        """Expand active groups to email → label. Used by the notify engine."""
        if not group_keys:
            return {}
        keys = [k.strip().lower() for k in group_keys if k and str(k).strip()]
        if not keys:
            return {}
        groups = list(conn.execute(
            select(email_group).where(email_group.c.group_key.in_(keys), email_group.c.active == True)  # noqa: E712
        ).mappings())
        if not groups:
            return {}
        ids = [g["id"] for g in groups]
        members = list(conn.execute(
            select(email_group_member).where(email_group_member.c.group_id.in_(ids))
        ).mappings())
        out: dict[str, str] = {}
        for m in members:
            if m["kind"] == "email" and m["email"]:
                out[m["email"].strip()] = m["email"].strip()
            elif m["kind"] == "user" and m["user_id"]:
                u = users.get(m["user_id"].lower())
                if u and u.get("email"):
                    out[u["email"].strip()] = u.get("display_name") or m["user_id"]
        return out

    def _members(self, conn, group_id: int) -> tuple[list[dict], dict[str, str]]:
        rows = list(conn.execute(select(email_group_member).where(
            email_group_member.c.group_id == group_id).order_by(email_group_member.c.id)).mappings())
        uids = [r["user_id"] for r in rows if r["user_id"]]
        names: dict[str, str] = {}
        if uids:
            for u, n in conn.execute(select(app_user.c.user_id, app_user.c.display_name).where(
                    app_user.c.user_id.in_(uids))):
                names[u.lower()] = n
        return [_member_out(r, names) for r in rows], names

    def _validate_group(self, payload: dict, *, creating: bool) -> dict:
        errs = []
        key = (payload.get("group_key") or "").strip().lower().replace(" ", "_")
        name = (payload.get("name") or "").strip()
        if creating and not key:
            errs.append(field_error("group_key", "required"))
        if creating and key and not _KEY_RE.match(key):
            errs.append(field_error("group_key", "use lowercase letters, numbers, underscores"))
        if not name:
            errs.append(field_error("name", "required"))
        if errs:
            raise ValidationFailed("Invalid group.", errs)
        out: dict[str, Any] = {
            "name": name[:160],
            "description": ((payload.get("description") or "")[:500] or None),
            "active": bool(payload.get("active", True)),
        }
        if creating:
            out["group_key"] = key
        return out
