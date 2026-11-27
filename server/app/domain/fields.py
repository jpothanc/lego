"""Dynamic field engine.

A FieldDef is one row of ``field_definition``. ``validate_attributes`` turns a
raw dict from the client into a clean, typed, JSON-safe dict, enforcing
required / type / validation rules / options / category applicability, and
returns field errors instead of raising one at a time.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import urlparse

from app.core.errors import ValidationFailed, field_error

DATA_TYPES = ("text", "number", "date", "boolean", "dropdown", "multiselect", "url", "user")
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,59}$")
ENTITIES = ("risk", "application")


def _loads(raw, default):
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    return json.loads(raw)


@dataclass
class FieldDef:
    id: int
    entity: str
    field_key: str
    label: str
    data_type: str
    required: bool = False
    help_text: str | None = None
    default_value: Any = None
    validation: dict | None = None
    options: list | None = None
    categories: list | None = None
    sort_order: int = 0
    searchable: bool = False
    filterable: bool = False
    show_in_grid: bool = False
    active: bool = True
    version: int = 1

    @classmethod
    def from_row(cls, row) -> "FieldDef":
        m = row._mapping if hasattr(row, "_mapping") else row
        return cls(
            id=m["id"], entity=m["entity"], field_key=m["field_key"], label=m["label"],
            data_type=m["data_type"], required=bool(m["required"]), help_text=m["help_text"],
            default_value=_loads(m["default_value"], None),
            validation=_loads(m["validation"], None) or {},
            options=_loads(m["options"], None) or [],
            categories=_loads(m["categories"], None),
            sort_order=m["sort_order"], searchable=bool(m["searchable"]),
            filterable=bool(m["filterable"]), show_in_grid=bool(m["show_in_grid"]),
            active=bool(m["active"]), version=m["version"],
        )

    def applies_to(self, category_code: str | None) -> bool:
        return not self.categories or category_code in self.categories

    def option_values(self) -> list[str]:
        return [str(o.get("value")) for o in (self.options or [])]

    def to_api(self) -> dict:
        return {
            "id": self.id, "entity": self.entity, "key": self.field_key, "label": self.label,
            "help_text": self.help_text, "data_type": self.data_type, "required": self.required,
            "default_value": self.default_value, "validation": self.validation or {},
            "options": self.options or [], "categories": self.categories,
            "sort_order": self.sort_order, "searchable": self.searchable,
            "filterable": self.filterable, "show_in_grid": self.show_in_grid,
            "active": self.active, "version": self.version,
        }


def _empty(v) -> bool:
    return v is None or v == "" or v == []


def coerce_value(fd: FieldDef, value: Any) -> Any:
    """Coerce one value to the field's JSON representation or raise ValueError."""
    t = fd.data_type
    rules = fd.validation or {}
    if t in ("text", "user"):
        s = str(value).strip()
        if rules.get("max_length") and len(s) > int(rules["max_length"]):
            raise ValueError("must be at most %s characters" % rules["max_length"])
        if rules.get("regex") and not re.fullmatch(rules["regex"], s):
            raise ValueError(rules.get("regex_message") or "has an invalid format")
        return s
    if t == "number":
        if isinstance(value, bool):
            raise ValueError("must be a number")
        try:
            n = float(value)
        except (TypeError, ValueError):
            raise ValueError("must be a number")
        if rules.get("min") is not None and n < float(rules["min"]):
            raise ValueError("must be ≥ %s" % rules["min"])
        if rules.get("max") is not None and n > float(rules["max"]):
            raise ValueError("must be ≤ %s" % rules["max"])
        return int(n) if n.is_integer() and rules.get("integer") else n
    if t == "date":
        try:
            return date.fromisoformat(str(value)[:10]).isoformat()
        except ValueError:
            raise ValueError("must be a date (YYYY-MM-DD)")
    if t == "boolean":
        if isinstance(value, bool):
            return value
        s = str(value).strip().lower()
        if s in ("true", "1", "yes", "y"):
            return True
        if s in ("false", "0", "no", "n"):
            return False
        raise ValueError("must be true or false")
    if t == "url":
        s = str(value).strip()
        p = urlparse(s)
        if p.scheme not in ("http", "https") or not p.netloc:
            raise ValueError("must be an http(s) URL")
        return s
    if t == "dropdown":
        s = str(value)
        if s not in fd.option_values():
            raise ValueError("'%s' is not one of the allowed options" % s)
        return s
    if t == "multiselect":
        vals = value if isinstance(value, list) else [v.strip() for v in str(value).split(",") if v.strip()]
        allowed = fd.option_values()
        bad = [str(v) for v in vals if str(v) not in allowed]
        if bad:
            raise ValueError("not allowed: %s" % ", ".join(bad))
        return [str(v) for v in dict.fromkeys(vals)]
    raise ValueError("unknown data type %s" % t)


def validate_attributes(
    defs: list[FieldDef],
    incoming: dict[str, Any] | None,
    *,
    category_code: str | None = None,
    existing: dict[str, Any] | None = None,
    partial: bool = False,
    apply_defaults: bool = False,
) -> dict[str, Any]:
    """Return the merged attribute dict, or raise ValidationFailed.

    ``partial``: only keys present in ``incoming`` are changed (PATCH);
    required checks still run against the merged result.
    Unknown keys are rejected so typos don't silently vanish.
    """
    incoming = dict(incoming or {})
    active = {d.field_key: d for d in defs if d.active}
    errors = []
    for k in incoming:
        if k not in active:
            errors.append(field_error("attributes." + k, "is not a defined field"))

    result = dict(existing or {}) if partial else {}
    # Keep values of inactive/retired fields so history isn't lost.
    if not partial and existing:
        for k, v in existing.items():
            if k not in active:
                result[k] = v

    for key, fd in active.items():
        applies = fd.applies_to(category_code)
        if key in incoming:
            raw = incoming[key]
            if _empty(raw):
                result.pop(key, None)
            elif not applies:
                errors.append(field_error("attributes." + key, "does not apply to this category"))
            else:
                try:
                    result[key] = coerce_value(fd, raw)
                except ValueError as exc:
                    errors.append(field_error("attributes." + key, "%s %s" % (fd.label, exc)))
        elif not partial and existing and key in existing:
            result[key] = existing[key]
        if apply_defaults and applies and key not in result and not _empty(fd.default_value):
            try:
                result[key] = coerce_value(fd, fd.default_value)
            except ValueError:
                pass
        if fd.required and applies and _empty(result.get(key)):
            errors.append(field_error("attributes." + key, "%s is required" % fd.label))

    if errors:
        raise ValidationFailed("Some custom fields are invalid.", errors)
    return result


def validate_definition(payload: dict, *, existing_keys: set[str], category_codes: set[str]) -> list[dict]:
    """Errors for a field_definition create/update payload (empty = ok)."""
    errs = []
    key = payload.get("key") or ""
    if not KEY_RE.match(key):
        errs.append(field_error("key", "use lowercase letters, digits and _ (start with a letter, 2–60 chars)"))
    elif key in existing_keys:
        errs.append(field_error("key", "a field with this key already exists"))
    if payload.get("entity") not in ENTITIES:
        errs.append(field_error("entity", "must be one of %s" % ", ".join(ENTITIES)))
    if payload.get("data_type") not in DATA_TYPES:
        errs.append(field_error("data_type", "must be one of %s" % ", ".join(DATA_TYPES)))
    if not (payload.get("label") or "").strip():
        errs.append(field_error("label", "is required"))
    if payload.get("data_type") in ("dropdown", "multiselect"):
        opts = payload.get("options") or []
        vals = [str(o.get("value", "")).strip() for o in opts if isinstance(o, dict)]
        if not vals or any(not v for v in vals):
            errs.append(field_error("options", "dropdown fields need at least one option, each with a value"))
        elif len(set(vals)) != len(vals):
            errs.append(field_error("options", "option values must be unique"))
    rx = (payload.get("validation") or {}).get("regex")
    if rx:
        try:
            re.compile(rx)
        except re.error as exc:
            errs.append(field_error("validation.regex", "invalid pattern: %s" % exc))
    bad_cats = [c for c in (payload.get("categories") or []) if c not in category_codes]
    if bad_cats:
        errs.append(field_error("categories", "unknown categories: %s" % ", ".join(bad_cats)))
    return errs
