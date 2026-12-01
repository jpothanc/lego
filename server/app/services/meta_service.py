"""Administration metadata: categories, severities, statuses, transitions,
tags and custom field definitions. All of it is data, so changes take effect on
the next request without a redeploy."""
from __future__ import annotations

import json
import re
import threading
import time
from functools import wraps
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from app.core.context import utcnow
from app.core.errors import Conflict, NotFound, ValidationFailed, field_error
from app.db.engine import Database
from app.db.tables import (
    application, category, field_definition, risk, risk_tag, severity, status, status_transition, tag,
    value_list, value_list_item,
)
from app.db.value_lists import LIST_COLUMNS
from app.domain.fields import FieldDef, validate_definition
from app.security.principal import Principal
from app.services import audit

CODE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_\-]{0,39}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


@dataclass
class Lookups:
    categories: list[dict] = field(default_factory=list)
    severities: list[dict] = field(default_factory=list)
    statuses: list[dict] = field(default_factory=list)
    transitions: list[dict] = field(default_factory=list)
    tags: list[dict] = field(default_factory=list)
    initiatives: list[dict] = field(default_factory=list)
    fields: list[FieldDef] = field(default_factory=list)
    lists: dict = field(default_factory=dict)   # list_key -> {label, strict, system, items: [...]}
    teams: list[dict] = field(default_factory=list)  # [{id, code, name, color, active}]

    def team(self, tid):
        return next((t for t in self.teams if t["id"] == tid), None)

    def list_values(self, key: str, active_only: bool = True) -> list[str]:
        lst = self.lists.get(key)
        if not lst:
            return []
        return [i["value"] for i in lst["items"] if i["active"] or not active_only]

    def codes(self, kind: str) -> set[str]:
        return {r["code"] for r in getattr(self, kind)}

    @property
    def open_statuses(self) -> list[str]:
        return [s["code"] for s in self.statuses if s["is_open"]]

    @property
    def closed_statuses(self) -> list[str]:
        return [s["code"] for s in self.statuses if s["is_closed"]]

    @property
    def initial_status(self) -> str | None:
        for s in self.statuses:
            if s["is_initial"] and s["active"]:
                return s["code"]
        return self.statuses[0]["code"] if self.statuses else None

    def status(self, code: str) -> dict | None:
        return next((s for s in self.statuses if s["code"] == code), None)

    def severity(self, code: str) -> dict | None:
        return next((s for s in self.severities if s["code"] == code), None)

    def fields_for(self, entity: str) -> list[FieldDef]:
        return [f for f in self.fields if f.entity == entity]

    def field(self, entity: str, key: str) -> FieldDef | None:
        return next((f for f in self.fields if f.entity == entity and f.field_key == key), None)

    def transitions_from(self, code: str) -> list[dict]:
        return [t for t in self.transitions if t["from_status"] == code]

    def to_api(self) -> dict:
        return {
            "categories": self.categories,
            "severities": self.severities,
            "statuses": self.statuses,
            "transitions": self.transitions,
            "tags": self.tags,
            "initiatives": self.initiatives,
            "fields": [f.to_api() for f in self.fields],
            "lists": self.lists,
            "teams": self.teams,
        }


def _rows(conn, stmt) -> list[dict]:
    return [dict(r) for r in conn.execute(stmt).mappings()]


def _bools(rows: list[dict], *keys: str) -> list[dict]:
    for r in rows:
        for k in keys:
            if k in r and r[k] is not None:
                r[k] = bool(r[k])
    return rows


# Lookups (categories, severities, statuses, transitions, tags, fields, value
# lists) are read on nearly every request but change rarely. Cache them per
# engine; every admin write invalidates immediately, and a short TTL bounds
# staleness if another process changes them.
_LOOKUP_TTL = 30.0
_lookup_cache: dict[int, tuple[float, int, "Lookups"]] = {}
_lookup_gen = 0
_lookup_lock = threading.Lock()


def invalidate_lookups() -> None:
    global _lookup_gen
    with _lookup_lock:
        _lookup_gen += 1
        _lookup_cache.clear()


def load_lookups(conn: Connection) -> "Lookups":
    key = id(conn.engine)
    now = time.monotonic()
    with _lookup_lock:
        hit = _lookup_cache.get(key)
        gen = _lookup_gen
        if hit and hit[1] == gen and now - hit[0] < _LOOKUP_TTL:
            return hit[2]
    lk = _load_lookups_db(conn)
    with _lookup_lock:
        if gen == _lookup_gen:  # don't cache a read that raced an invalidation
            _lookup_cache[key] = (now, gen, lk)
    return lk


def _load_lookups_db(conn: Connection) -> Lookups:
    return Lookups(
        categories=_bools(_rows(conn, select(category).order_by(category.c.sort_order, category.c.label)), "active"),
        severities=_bools(_rows(conn, select(severity).order_by(severity.c.rank.desc())), "active"),
        statuses=_bools(_rows(conn, select(status).order_by(status.c.sort_order, status.c.label)),
                        "active", "is_open", "is_closed", "is_initial"),
        transitions=_bools(_rows(conn, select(status_transition).order_by(status_transition.c.id)),
                           "requires_reason", "requires_evidence", "requires_approval", "requires_expiry"),
        tags=_bools(_rows(conn, select(tag).order_by(tag.c.label)), "active"),
        initiatives=_load_initiatives(conn),
        fields=[FieldDef.from_row(r) for r in conn.execute(
            select(field_definition).order_by(field_definition.c.entity, field_definition.c.sort_order, field_definition.c.label))],
        lists=_load_lists(conn),
        teams=_load_teams(conn),
    )


def _load_teams(conn: Connection) -> list[dict]:
    from app.db.tables import team
    return [{"id": r["id"], "code": r["code"], "name": r["name"], "color": r["color"], "active": bool(r["active"])}
            for r in conn.execute(select(team).order_by(team.c.name)).mappings()]


def _load_initiatives(conn: Connection) -> list[dict]:
    from app.db.tables import initiative
    return [{
        "id": r["id"], "code": r["code"], "name": r["name"], "note": r["note"],
        "priority": int(r["priority"] or 2), "target_date": r["target_date"].isoformat() if r["target_date"] else None,
        "color": r["color"], "active": bool(r["active"]), "sort_order": int(r["sort_order"] or 0), "stream_id": r["stream_id"],
    } for r in conn.execute(
        select(initiative).where(initiative.c.archived_at.is_(None))
        .order_by(initiative.c.priority, initiative.c.sort_order, initiative.c.name)).mappings()]


def _load_lists(conn: Connection) -> dict:
    out: dict = {}
    for r in conn.execute(select(value_list).order_by(value_list.c.label)).mappings():
        out[r["list_key"]] = {"key": r["list_key"], "label": r["label"], "description": r["description"],
                              "strict": bool(r["strict"]), "system": bool(r["system"]), "items": []}
    for r in conn.execute(select(value_list_item).order_by(value_list_item.c.list_key, value_list_item.c.sort_order,
                                                           value_list_item.c.label)).mappings():
        if r["list_key"] in out:
            out[r["list_key"]]["items"].append({"id": r["id"], "value": r["value"], "label": r["label"],
                                                "color": r["color"], "sort_order": r["sort_order"],
                                                "active": bool(r["active"])})
    return out


# Simple lookup tables share one CRUD path. Columns listed are the only
# writable ones; anything else in the payload is ignored.
LOOKUP_SPECS: dict[str, dict[str, Any]] = {
    "categories": {"table": category, "cols": ["label", "description", "sort_order", "active"],
                   "ref": risk.c.category_code},
    "severities": {"table": severity, "cols": ["label", "rank", "color", "sla_days", "active"],
                   "ref": risk.c.severity_code},
    "statuses": {"table": status, "cols": ["label", "description", "is_open", "is_closed", "is_initial",
                                           "color", "sort_order", "active"],
                 "ref": risk.c.status_code},
}


class MetaService:
    def __init__(self, db: Database):
        self.db = db

    def lookups(self) -> Lookups:
        with self.db.read() as conn:
            return load_lookups(conn)

    # ── categories / severities / statuses ───────────────────────────

    def _check_lookup(self, kind: str, payload: dict, creating: bool) -> dict:
        errs = []
        spec = LOOKUP_SPECS[kind]
        vals = {k: payload[k] for k in spec["cols"] if k in payload}
        if creating:
            code = (payload.get("code") or "").strip()
            if not CODE_RE.match(code):
                errs.append(field_error("code", "letters, digits, _ or -, starting with a letter (max 40)"))
            vals["code"] = code
        if creating or "label" in vals:
            if not (vals.get("label") or "").strip():
                errs.append(field_error("label", "is required"))
        if "color" in vals and vals["color"] and not COLOR_RE.match(vals["color"]):
            errs.append(field_error("color", "must be a hex colour like #a78bfa"))
        if kind == "severities" and creating and vals.get("rank") is None:
            errs.append(field_error("rank", "is required"))
        if errs:
            raise ValidationFailed("Please fix the highlighted fields.", errs)
        return vals

    def create_lookup(self, p: Principal, kind: str, payload: dict) -> dict:
        p.require("admin.meta")
        spec = LOOKUP_SPECS[kind]
        vals = self._check_lookup(kind, payload, creating=True)
        with self.db.begin() as conn:
            if conn.execute(select(spec["table"].c.code).where(spec["table"].c.code == vals["code"])).first():
                raise Conflict("'%s' already exists." % vals["code"])
            if kind == "statuses" and vals.get("is_initial"):
                conn.execute(update(status).values(is_initial=False))
            conn.execute(insert(spec["table"]).values(**vals))
            audit.write(conn, actor=p.user_id, entity_type=kind,
                        entity_id=vals["code"], action="created", changes=[{"field": k, "old": None, "new": v} for k, v in vals.items()])
            return dict(conn.execute(select(spec["table"]).where(spec["table"].c.code == vals["code"])).mappings().one())

    def update_lookup(self, p: Principal, kind: str, code: str, payload: dict) -> dict:
        p.require("admin.meta")
        spec = LOOKUP_SPECS[kind]
        t = spec["table"]
        vals = self._check_lookup(kind, payload, creating=False)
        with self.db.begin() as conn:
            old = conn.execute(select(t).where(t.c.code == code)).mappings().first()
            if not old:
                raise NotFound("'%s' not found." % code)
            if kind == "statuses" and vals.get("is_initial"):
                conn.execute(update(status).where(status.c.code != code).values(is_initial=False))
            if vals:
                conn.execute(update(t).where(t.c.code == code).values(**vals))
            new = dict(conn.execute(select(t).where(t.c.code == code)).mappings().one())
            ch = audit.diff(dict(old), new, vals.keys())
            if ch:
                audit.write(conn, actor=p.user_id, entity_type=kind, entity_id=code, action="updated", changes=ch)
            return new

    def delete_lookup(self, p: Principal, kind: str, code: str) -> None:
        p.require("admin.meta")
        spec = LOOKUP_SPECS[kind]
        t = spec["table"]
        with self.db.begin() as conn:
            used = conn.execute(select(func.count()).select_from(risk).where(spec["ref"] == code)).scalar()
            if used:
                raise Conflict("'%s' is used by %d risk item(s). Deactivate it instead." % (code, used),
                               {"in_use": used})
            if kind == "statuses":
                conn.execute(delete(status_transition).where(
                    (status_transition.c.from_status == code) | (status_transition.c.to_status == code)))
            if not conn.execute(delete(t).where(t.c.code == code)).rowcount:
                raise NotFound("'%s' not found." % code)
            audit.write(conn, actor=p.user_id, entity_type=kind, entity_id=code, action="deleted")

    # ── transitions ──────────────────────────────────────────────────

    def create_transition(self, p: Principal, payload: dict) -> dict:
        p.require("admin.meta")
        with self.db.begin() as conn:
            codes = {r[0] for r in conn.execute(select(status.c.code))}
            errs = []
            for k in ("from_status", "to_status"):
                if payload.get(k) not in codes:
                    errs.append(field_error(k, "unknown status"))
            if payload.get("from_status") and payload.get("from_status") == payload.get("to_status"):
                errs.append(field_error("to_status", "must differ from the starting status"))
            if errs:
                raise ValidationFailed("Please fix the highlighted fields.", errs)
            vals = {k: payload.get(k) for k in ("from_status", "to_status", "label", "permission")}
            vals["requires_reason"] = bool(payload.get("requires_reason"))
            vals["requires_evidence"] = bool(payload.get("requires_evidence"))
            vals["requires_approval"] = bool(payload.get("requires_approval"))
            vals["requires_expiry"] = bool(payload.get("requires_expiry"))
            try:
                res = conn.execute(insert(status_transition).values(**vals))
            except IntegrityError:
                raise Conflict("That transition already exists.")
            tid = res.inserted_primary_key[0]
            audit.write(conn, actor=p.user_id, entity_type="transition", entity_id=tid, action="created",
                        changes=[{"field": k, "old": None, "new": v} for k, v in vals.items()])
            return dict(conn.execute(select(status_transition).where(status_transition.c.id == tid)).mappings().one())

    def delete_transition(self, p: Principal, tid: int) -> None:
        p.require("admin.meta")
        with self.db.begin() as conn:
            if not conn.execute(delete(status_transition).where(status_transition.c.id == tid)).rowcount:
                raise NotFound("Transition not found.")
            audit.write(conn, actor=p.user_id, entity_type="transition", entity_id=tid, action="deleted")

    # ── tags ─────────────────────────────────────────────────────────

    def save_tag(self, p: Principal, payload: dict, tag_id: int | None = None) -> dict:
        p.require("admin.meta")
        errs = []
        label = (payload.get("label") or "").strip()
        if tag_id is None or "label" in payload:
            if not label:
                errs.append(field_error("label", "is required"))
        color = payload.get("color")
        if color and not COLOR_RE.match(color):
            errs.append(field_error("color", "must be a hex colour like #a78bfa"))
        code = (payload.get("code") or re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-"))[:60]
        if tag_id is None and not code:
            errs.append(field_error("code", "is required"))
        if errs:
            raise ValidationFailed("Please fix the highlighted fields.", errs)
        vals = {k: payload[k] for k in ("label", "color", "description", "active") if k in payload}
        with self.db.begin() as conn:
            if tag_id is None:
                if conn.execute(select(tag.c.id).where(tag.c.code == code)).first():
                    raise Conflict("A tag with code '%s' already exists." % code)
                vals["code"] = code
                tag_id = conn.execute(insert(tag).values(**vals)).inserted_primary_key[0]
                audit.write(conn, actor=p.user_id, entity_type="tag", entity_id=tag_id, action="created",
                            changes=[{"field": k, "old": None, "new": v} for k, v in vals.items()])
            else:
                old = conn.execute(select(tag).where(tag.c.id == tag_id)).mappings().first()
                if not old:
                    raise NotFound("Tag not found.")
                if vals:
                    conn.execute(update(tag).where(tag.c.id == tag_id).values(**vals))
                new = conn.execute(select(tag).where(tag.c.id == tag_id)).mappings().one()
                ch = audit.diff(dict(old), dict(new), vals.keys())
                if ch:
                    audit.write(conn, actor=p.user_id, entity_type="tag", entity_id=tag_id, action="updated", changes=ch)
            row = dict(conn.execute(select(tag).where(tag.c.id == tag_id)).mappings().one())
            row["active"] = bool(row["active"])
            return row

    def delete_tag(self, p: Principal, tag_id: int) -> None:
        p.require("admin.meta")
        with self.db.begin() as conn:
            conn.execute(delete(risk_tag).where(risk_tag.c.tag_id == tag_id))
            if not conn.execute(delete(tag).where(tag.c.id == tag_id)).rowcount:
                raise NotFound("Tag not found.")
            audit.write(conn, actor=p.user_id, entity_type="tag", entity_id=tag_id, action="deleted")

    # ── custom field definitions ─────────────────────────────────────

    @staticmethod
    def _field_values(payload: dict) -> dict:
        def dump(v):
            return None if v is None else json.dumps(v)
        vals = {}
        for k in ("label", "help_text", "data_type", "required", "sort_order",
                  "searchable", "filterable", "show_in_grid", "active"):
            if k in payload:
                vals[k] = payload[k]
        for k in ("default_value", "validation", "options", "categories"):
            if k in payload:
                v = payload[k]
                if k == "categories" and not v:
                    v = None
                vals[k] = dump(v)
        return vals

    def create_field(self, p: Principal, payload: dict) -> dict:
        p.require("admin.meta")
        with self.db.begin() as conn:
            lk = load_lookups(conn)
            entity = payload.get("entity")
            existing = {f.field_key for f in lk.fields if f.entity == entity}
            errs = validate_definition(payload, existing_keys=existing, category_codes=lk.codes("categories"))
            if errs:
                raise ValidationFailed("Please fix the highlighted fields.", errs)
            now = utcnow()
            vals = self._field_values(payload)
            vals.update(entity=entity, field_key=payload["key"], created_at=now, created_by=p.user_id,
                        updated_at=now, updated_by=p.user_id, version=1)
            fid = conn.execute(insert(field_definition).values(**vals)).inserted_primary_key[0]
            if entity == "risk" and payload.get("searchable"):
                from app.services.search_index import reindex_all
                reindex_all(conn, _load_lookups_db(conn))
            audit.write(conn, actor=p.user_id, entity_type="field", entity_id=fid, action="created",
                        changes=[{"field": "key", "old": None, "new": payload["key"]},
                                 {"field": "data_type", "old": None, "new": payload["data_type"]}])
            return FieldDef.from_row(conn.execute(select(field_definition).where(field_definition.c.id == fid)).one()).to_api()

    def update_field(self, p: Principal, fid: int, payload: dict) -> dict:
        p.require("admin.meta")
        with self.db.begin() as conn:
            row = conn.execute(select(field_definition).where(field_definition.c.id == fid)).first()
            if not row:
                raise NotFound("Field not found.")
            cur = FieldDef.from_row(row)
            if "data_type" in payload and payload["data_type"] != cur.data_type:
                raise ValidationFailed("A field's data type cannot change once created.",
                                       [field_error("data_type", "create a new field instead")])
            lk = load_lookups(conn)
            merged = dict(cur.to_api())
            merged.update(payload)
            merged["key"] = cur.field_key
            errs = validate_definition(merged, existing_keys=set(), category_codes=lk.codes("categories"))
            if errs:
                raise ValidationFailed("Please fix the highlighted fields.", errs)
            vals = self._field_values(payload)
            vals.pop("data_type", None)
            expected = payload.get("version")
            vals.update(updated_at=utcnow(), updated_by=p.user_id, version=cur.version + 1)
            stmt = update(field_definition).where(field_definition.c.id == fid)
            if expected is not None:
                stmt = stmt.where(field_definition.c.version == int(expected))
            if not conn.execute(stmt.values(**vals)).rowcount:
                raise Conflict("This field was changed by someone else. Reload and try again.")
            new = FieldDef.from_row(conn.execute(select(field_definition).where(field_definition.c.id == fid)).one())
            if cur.entity == "risk" and (cur.searchable != new.searchable or cur.active != new.active):
                # Which custom fields feed keyword search changed: rebuild the index.
                from app.services.search_index import reindex_all
                reindex_all(conn, _load_lookups_db(conn))
            ch = audit.diff(cur.to_api(), new.to_api(), [k for k in payload if k not in ("version",)])
            if ch:
                audit.write(conn, actor=p.user_id, entity_type="field", entity_id=fid, action="updated", changes=ch)
            return new.to_api()


    # ── reorder (categories / statuses: sort_order; severities: rank) ──

    def reorder_lookup(self, p: Principal, kind: str, codes: list[str]) -> None:
        p.require("admin.meta")
        t = LOOKUP_SPECS[kind]["table"]
        with self.db.begin() as conn:
            existing = {r[0] for r in conn.execute(select(t.c.code))}
            if set(codes) != existing:
                raise ValidationFailed("Send every code exactly once.", [field_error("codes", "must list all values")])
            n = len(codes)
            for i, code in enumerate(codes):
                vals = {"rank": n - i} if kind == "severities" else {"sort_order": (i + 1) * 10}
                conn.execute(update(t).where(t.c.code == code).values(**vals))
            audit.write(conn, actor=p.user_id, entity_type=kind, entity_id="*", action="reordered",
                        changes=[{"field": "order", "old": None, "new": codes}])

    # ── value lists ──────────────────────────────────────────────────

    def save_list(self, p: Principal, payload: dict, key: str | None = None) -> dict:
        p.require("admin.meta")
        with self.db.begin() as conn:
            if key is None:
                key = (payload.get("key") or "").strip().lower()
                if not re.match(r"^[a-z][a-z0-9_]{1,59}$", key):
                    raise ValidationFailed("Please fix the highlighted fields.",
                                           [field_error("key", "lowercase letters, digits and _ (start with a letter)")])
                if not (payload.get("label") or "").strip():
                    raise ValidationFailed("Please fix the highlighted fields.", [field_error("label", "is required")])
                if conn.execute(select(value_list.c.list_key).where(value_list.c.list_key == key)).first():
                    raise Conflict("A list called '%s' already exists." % key)
                conn.execute(insert(value_list).values(list_key=key, label=payload["label"].strip(),
                                                       description=payload.get("description"),
                                                       strict=bool(payload.get("strict")), system=False))
                audit.write(conn, actor=p.user_id, entity_type="value_list", entity_id=key, action="created")
            else:
                cur = conn.execute(select(value_list).where(value_list.c.list_key == key)).mappings().first()
                if not cur:
                    raise NotFound("List '%s' not found." % key)
                vals = {k: payload[k] for k in ("label", "description", "strict") if k in payload}
                if "label" in vals and not (vals["label"] or "").strip():
                    raise ValidationFailed("Please fix the highlighted fields.", [field_error("label", "is required")])
                if vals:
                    conn.execute(update(value_list).where(value_list.c.list_key == key).values(**vals))
                    audit.write(conn, actor=p.user_id, entity_type="value_list", entity_id=key, action="updated",
                                changes=audit.diff(dict(cur), vals, vals.keys()))
            return _load_lists(conn)[key]

    def delete_list(self, p: Principal, key: str) -> None:
        p.require("admin.meta")
        with self.db.begin() as conn:
            cur = conn.execute(select(value_list).where(value_list.c.list_key == key)).mappings().first()
            if not cur:
                raise NotFound("List '%s' not found." % key)
            if cur["system"]:
                raise Conflict("'%s' is a system list and can't be deleted." % cur["label"])
            conn.execute(delete(value_list_item).where(value_list_item.c.list_key == key))
            conn.execute(delete(value_list).where(value_list.c.list_key == key))
            audit.write(conn, actor=p.user_id, entity_type="value_list", entity_id=key, action="deleted")

    def save_list_item(self, p: Principal, key: str, payload: dict, item_id: int | None = None) -> dict:
        p.require("admin.meta")
        with self.db.begin() as conn:
            if not conn.execute(select(value_list.c.list_key).where(value_list.c.list_key == key)).first():
                raise NotFound("List '%s' not found." % key)
            errs = []
            vals = {k: payload[k] for k in ("value", "label", "color", "sort_order", "active") if k in payload}
            if "value" in vals:
                vals["value"] = (vals["value"] or "").strip()
            if item_id is None or "value" in vals:
                if not vals.get("value"):
                    errs.append(field_error("value", "is required"))
            if item_id is None and not (vals.get("label") or "").strip():
                vals["label"] = vals.get("value") or ""
            if vals.get("color") and not COLOR_RE.match(vals["color"]):
                errs.append(field_error("color", "must be a hex colour like #e60000"))
            if errs:
                raise ValidationFailed("Please fix the highlighted fields.", errs)
            try:
                if item_id is None:
                    if "sort_order" not in vals:
                        top = conn.execute(select(func.coalesce(func.max(value_list_item.c.sort_order), 0))
                                           .where(value_list_item.c.list_key == key)).scalar() or 0
                        vals["sort_order"] = top + 10
                    vals.setdefault("active", True)
                    item_id = conn.execute(insert(value_list_item).values(list_key=key, **vals)).inserted_primary_key[0]
                    audit.write(conn, actor=p.user_id, entity_type="value_list", entity_id=key, action="item_added",
                                changes=[{"field": "value", "old": None, "new": vals["value"]}])
                else:
                    cur = conn.execute(select(value_list_item).where(value_list_item.c.id == item_id,
                                                                     value_list_item.c.list_key == key)).mappings().first()
                    if not cur:
                        raise NotFound("Value not found.")
                    if "value" in vals and vals["value"] != cur["value"] and key in LIST_COLUMNS:
                        # Renaming a value in use would orphan records: rename them too.
                        col = application.c[LIST_COLUMNS[key]]
                        conn.execute(update(application).where(col == cur["value"]).values({col: vals["value"]}))
                    conn.execute(update(value_list_item).where(value_list_item.c.id == item_id).values(**vals))
                    ch = audit.diff(dict(cur), vals, vals.keys())
                    if ch:
                        audit.write(conn, actor=p.user_id, entity_type="value_list", entity_id=key,
                                    action="item_updated", changes=ch)
            except IntegrityError:
                raise Conflict("'%s' is already in this list." % vals.get("value"))
            return next(i for i in _load_lists(conn)[key]["items"] if i["id"] == item_id)

    def delete_list_item(self, p: Principal, key: str, item_id: int) -> None:
        p.require("admin.meta")
        with self.db.begin() as conn:
            cur = conn.execute(select(value_list_item).where(value_list_item.c.id == item_id,
                                                             value_list_item.c.list_key == key)).mappings().first()
            if not cur:
                raise NotFound("Value not found.")
            if key in LIST_COLUMNS:
                col = application.c[LIST_COLUMNS[key]]
                used = conn.execute(select(func.count()).select_from(application).where(col == cur["value"])).scalar()
                if used:
                    raise Conflict("'%s' is used by %d application(s). Deactivate it instead." % (cur["label"], used),
                                   {"in_use": used})
            conn.execute(delete(value_list_item).where(value_list_item.c.id == item_id))
            audit.write(conn, actor=p.user_id, entity_type="value_list", entity_id=key, action="item_deleted",
                        changes=[{"field": "value", "old": cur["value"], "new": None}])

    def reorder_list(self, p: Principal, key: str, ids: list[int]) -> None:
        p.require("admin.meta")
        with self.db.begin() as conn:
            existing = {r[0] for r in conn.execute(select(value_list_item.c.id).where(value_list_item.c.list_key == key))}
            if set(ids) != existing:
                raise ValidationFailed("Send every value exactly once.", [field_error("ids", "must list all values")])
            old = [r[0] for r in conn.execute(select(value_list_item.c.value).where(value_list_item.c.list_key == key)
                                              .order_by(value_list_item.c.sort_order))]
            for i, iid in enumerate(ids):
                conn.execute(update(value_list_item).where(value_list_item.c.id == iid).values(sort_order=(i + 1) * 10))
            new = [r[0] for r in conn.execute(select(value_list_item.c.value).where(value_list_item.c.list_key == key)
                                              .order_by(value_list_item.c.sort_order))]
            audit.write(conn, actor=p.user_id, entity_type="value_list", entity_id=key, action="reordered",
                        changes=[{"field": "order", "old": old, "new": new}])



# Every MetaService write changes lookups: invalidate the cache afterwards.
def _invalidating(fn):
    @wraps(fn)
    def inner(*a, **kw):
        try:
            return fn(*a, **kw)
        finally:
            invalidate_lookups()
    return inner


for _name in ("create_lookup", "update_lookup", "delete_lookup", "reorder_lookup", "create_transition",
              "delete_transition", "save_tag", "delete_tag", "create_field", "update_field", "save_list",
              "delete_list", "save_list_item", "delete_list_item", "reorder_list"):
    setattr(MetaService, _name, _invalidating(getattr(MetaService, _name)))
