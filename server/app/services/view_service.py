"""Saved Explorer views (filters + columns + sort), personal or shared."""
from __future__ import annotations

import json

from sqlalchemy import delete, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.core.context import utcnow
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed, field_error
from app.db.engine import Database
from app.db.tables import saved_view
from app.security.principal import Principal
from app.services import audit


def _out(r, p: Principal) -> dict:
    return {"id": r["id"], "name": r["name"], "surface": r["surface"], "owner": r["owner"],
            "shared": bool(r["shared"]), "definition": json.loads(r["definition"]),
            "mine": r["owner"] == p.user_id, "created_at": r["created_at"].isoformat() + "Z"}


class ViewService:
    def __init__(self, db: Database):
        self.db = db

    def list(self, p: Principal, surface: str = "risks") -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(select(saved_view).where(
                saved_view.c.surface == surface,
                or_(saved_view.c.owner == p.user_id, saved_view.c.shared == True))  # noqa: E712
                .order_by(saved_view.c.name)).mappings()
            return [_out(r, p) for r in rows]

    def save(self, p: Principal, payload: dict, view_id: int | None = None) -> dict:
        name = (payload.get("name") or "").strip()
        if view_id is None and not name:
            raise ValidationFailed("Name the view.", [field_error("name", "is required")])
        definition = payload.get("definition")
        if view_id is None and not isinstance(definition, dict):
            raise ValidationFailed("Nothing to save.", [field_error("definition", "is required")])
        shared = bool(payload.get("shared"))
        if shared and not p.sees_all_risks:
            raise Forbidden("Only risk leads and administrators can share views.")
        with self.db.begin() as conn:
            try:
                if view_id is None:
                    view_id = conn.execute(insert(saved_view).values(
                        owner=p.user_id, surface=payload.get("surface") or "risks", name=name[:120],
                        definition=json.dumps(definition), shared=shared, created_at=utcnow())).inserted_primary_key[0]
                    audit.write(conn, actor=p.user_id, entity_type="saved_view", entity_id=view_id, action="created",
                                changes=[{"field": "name", "old": None, "new": name}, {"field": "shared", "old": None, "new": shared}])
                else:
                    cur = conn.execute(select(saved_view).where(saved_view.c.id == view_id)).mappings().first()
                    if not cur:
                        raise NotFound("View not found.")
                    if cur["owner"] != p.user_id:
                        raise Forbidden("You can only change your own views.")
                    vals = {}
                    if name:
                        vals["name"] = name[:120]
                    if isinstance(definition, dict):
                        vals["definition"] = json.dumps(definition)
                    if "shared" in payload:
                        vals["shared"] = shared
                    if vals:
                        conn.execute(update(saved_view).where(saved_view.c.id == view_id).values(**vals))
                        audit.write(conn, actor=p.user_id, entity_type="saved_view", entity_id=view_id, action="updated",
                                    changes=audit.diff(dict(cur), vals, [k for k in vals if k != "definition"]) or None)
            except IntegrityError:
                raise Conflict("You already have a view called '%s'." % name)
            return _out(conn.execute(select(saved_view).where(saved_view.c.id == view_id)).mappings().one(), p)

    def delete(self, p: Principal, view_id: int) -> None:
        with self.db.begin() as conn:
            cur = conn.execute(select(saved_view).where(saved_view.c.id == view_id)).mappings().first()
            if not cur:
                raise NotFound("View not found.")
            if cur["owner"] != p.user_id and not p.can("admin.meta"):
                raise Forbidden("You can only delete your own views.")
            conn.execute(delete(saved_view).where(saved_view.c.id == view_id))
            audit.write(conn, actor=p.user_id, entity_type="saved_view", entity_id=view_id, action="deleted",
                        changes=[{"field": "name", "old": cur["name"], "new": None}])
