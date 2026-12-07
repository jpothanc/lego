"""Data under an initiative: user-defined columns, templates, rows, bulk paste.

- A schema is a list of columns (same types and rules as custom fields). Each
  initiative owns its copy; templates are copied in, never linked.
- Every row has a SWCI (application). A row (initiative_item) has fixed tracking fields (status, owner, due date,
  application, linked risk) plus ``attributes`` validated by the schema.
- Visibility: a row belongs to its application's stream (falling back to its
  own stream_id). People see their streams' rows plus rows they own; admins all.
  The Crew access level sees only rows on the SWCIs of the crews they belong to.
- Who: admins, stream leads and risk leads define schemas and templates;
  anyone with risk.update works on rows they can see.
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
from datetime import date

from sqlalchemy import and_, delete, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.core.context import client_ip, correlation_id, today, user_agent, utcnow
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed, field_error
from app.db.tables import (app_user, application, audit_event, initiative, initiative_item, initiative_owner,
                           initiative_schema, risk, schema_template, swci_lead, team, team_member, work_priority, work_update)
from app.domain.fields import DATA_TYPES, KEY_RE, FieldDef, coerce_value, validate_attributes
from app.security.principal import Principal
from app.services import audit, streams
from app.services.inbox import notify
from app.services.import_service import MAX_BYTES, MAX_ROWS, _norm, _read_csv, _read_xlsx, parse_date
from app.services.explorer import STAGES, latest_work, stage_of
from app.services.risk_query import scope_condition

MAX_COLUMNS = 60
MAX_TEXT = 4000
MAX_LIST = 20000
NEED_SWCI = "Choose a SWCI"     # it decides the lead, so a row without one could never be worked on
STATUSES = {"todo": "To do", "in_progress": "In progress", "blocked": "Blocked", "done": "Done"}
STATUS_WORDS = {"todo": "todo", "notstarted": "todo", "open": "todo", "new": "todo", "pending": "todo", "planned": "todo",
                "inprogress": "in_progress", "started": "in_progress", "wip": "in_progress", "ongoing": "in_progress",
                "blocked": "blocked", "onhold": "blocked", "stuck": "blocked",
                "done": "done", "complete": "done", "completed": "done", "closed": "done", "finished": "done",
                "migrated": "done", "remediated": "done"}
BUILTINS = {"status": ("Status", ("status", "state", "progress")),
            "owner": ("Owner", ("owner", "assignee", "assignedto", "responsible")),
            "due_date": ("Due date", ("duedate", "due", "targetdate", "deadline")),
            "application": ("SWCI", ("swci", "application", "app", "swciid"))}
MAX_SHEET_COLUMNS = 400   # a sheet with more columns than the initiative: only its own are taken
HEADER_SCAN = 25          # rows looked at for the header row (titles and notes above it are skipped)
MAX_KEYS = 5            # columns that together identify a row
KEY_HINT = re.compile(r"(host|server|^id$|id$|key|ref|name|number|cve|ticket)")


# ── who ──────────────────────────────────────────────────────────────────

_my_streams = streams.mine


def can_define(conn, p: Principal, iid: int | None = None) -> bool:
    """Admins, and stream/risk leads: for an initiative, those of its stream. A shared one only
    while it holds no rows of a stream they don't lead."""
    if p.can("admin.meta"):
        return True
    led = streams.led(conn, p)
    if iid is None or not led:
        return bool(led)
    own = conn.execute(select(initiative.c.stream_id).where(initiative.c.id == iid)).scalar()
    return own in led if own is not None else not streams.outside(conn, iid, led)


def can_edit(conn, p: Principal, iid: int) -> bool:
    """Change an initiative's details (name, note, date, assignees, complete or reopen): those who define it, and the
    risk team of its stream. A shared one only while it holds no rows of a stream they aren't risk team in."""
    if can_define(conn, p, iid):
        return True
    if not p.is_risk_member or p.restricted:
        return False
    mine = streams.ids(conn, p)
    if not mine:
        return False
    own = conn.execute(select(initiative.c.stream_id).where(initiative.c.id == iid)).scalar()
    return own in mine if own is not None else not streams.outside(conn, iid, mine)


def _need_define(conn, p: Principal, iid: int | None = None) -> None:
    if not can_define(conn, p, iid):
        raise Forbidden("Only admins, stream leads and risk leads can define schemas and templates.")


# ── columns ──────────────────────────────────────────────────────────────

def _defs(cols: list[dict]) -> list[FieldDef]:
    return [FieldDef(id=0, entity="item", field_key=c["key"], label=c["label"], data_type=c["type"],
                     required=bool(c.get("required")), validation={"max_length": MAX_TEXT, "integer": True},   # whole numbers stay 4, not 4.0
                     options=[{"value": o} for o in c.get("options") or []], active=c.get("active", True)) for c in cols]


def _slug(label: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:40] or "column"
    if not base[0].isalpha() or len(base) < 2:
        base = "c_" + base
    key, n = base, 2
    while key in taken:
        key, n = "%s_%d" % (base, n), n + 1
    return key


def key_cols(key: str | None) -> list[str]:
    """The columns that identify a row: one, or several stored as "a,b" (column keys never hold a comma)."""
    return [k for k in (key or "").split(",") if k]


def key_label(cols: list[dict], key: str | None) -> str:
    by = {c["key"]: c["label"] for c in cols}
    return " + ".join(by.get(k, k) for k in key_cols(key))


def clean_columns(raw: list[dict], key_column, keep: list[dict] | None = None) -> tuple[list[dict], str | None]:
    """Validate a column list. ``keep``: existing columns; any not sent back are
    hidden rather than dropped, so their data survives. ``key_column``: the column (or a list of
    columns) that identifies a row, each a key or (for a brand-new column) its label."""
    errs, out = [], []
    taken = {c["key"] for c in (keep or [])} | {str(c.get("key")) for c in raw if c.get("key")}
    seen_keys: set[str] = set()
    seen_labels: set[str] = set()
    if len(raw) > MAX_COLUMNS:
        raise ValidationFailed("A schema can have at most %d columns." % MAX_COLUMNS, [field_error("columns", "too many")])
    for i, c in enumerate(raw):
        at = "columns.%d" % i
        label = str(c.get("label") or "").strip()[:120]
        typ = c.get("type") or "text"
        if not label:
            errs.append(field_error(at + ".label", "Give the column a name"))
        elif label.lower() in seen_labels and c.get("active", True):
            errs.append(field_error(at + ".label", "Two columns are called “%s”" % label))
        if c.get("active", True):
            seen_labels.add(label.lower())
        if typ not in DATA_TYPES:
            errs.append(field_error(at + ".type", "Unknown type"))
        opts: list[str] = []
        if typ in ("dropdown", "multiselect"):
            opts = list(dict.fromkeys(str(o).strip() for o in (c.get("options") or []) if str(o).strip()))
            if not opts:
                errs.append(field_error(at + ".options", "Add at least one choice"))
            if typ == "multiselect" and any("," in o for o in opts):
                errs.append(field_error(at + ".options", "Choices can't contain commas"))
        key = c.get("key") or _slug(label, taken)
        taken.add(key)
        if not KEY_RE.match(str(key)) or key in seen_keys:
            errs.append(field_error(at + ".key", "Invalid or repeated key"))
        seen_keys.add(key)
        out.append({"key": key, "label": label, "type": typ, "required": bool(c.get("required")), "options": opts,
                    "help": (str(c.get("help") or "").strip()[:300] or None), "active": bool(c.get("active", True))})
    for c in keep or []:
        if c["key"] not in seen_keys:
            out.append(dict(c, active=False))
    key = None
    if isinstance(key_column, str):
        # A label may hold a comma; a list of keys never matches one whole.
        whole = any(c["active"] and key_column in (c["key"], c["label"]) for c in out)
        key_column = [key_column] if whole else [k.strip() for k in key_column.split(",") if k.strip()]
    wanted = list(dict.fromkeys(str(k) for k in (key_column or []) if str(k).strip()))
    if len(wanted) > MAX_KEYS:
        errs.append(field_error("key_column", "At most %d columns can identify a row" % MAX_KEYS))
    keys = []
    for want in wanted[:MAX_KEYS]:
        hit = next((c for c in out if c["active"] and want in (c["key"], c["label"])), None)
        if not hit:
            errs.append(field_error("key_column", "Choose one of the columns"))
        elif hit["type"] in ("multiselect", "boolean"):
            errs.append(field_error("key_column", "A %s column can't identify rows" % hit["type"]))
        else:
            keys.append(hit["key"])
            hit["required"] = True
    if keys:
        key = ",".join(dict.fromkeys(keys))
    if errs:
        raise ValidationFailed(errs[0]["message"], errs)
    return out, key


def _coerce(fd: FieldDef, v):
    """coerce_value plus the JSON/number edge cases that matter for pasted data."""
    if fd.data_type == "number" and isinstance(v, str):
        v = v.replace(",", "").replace(" ", "")
    if fd.data_type == "date" and isinstance(v, str):
        v = parse_date(v)
    if fd.data_type == "dropdown" and isinstance(v, str):
        v = next((o for o in fd.option_values() if o.lower() == v.strip().lower()), v)
    if fd.data_type == "multiselect":
        parts = v if isinstance(v, list) else re.split(r"[,;|\n]", str(v))
        low = {o.lower(): o for o in fd.option_values()}
        v = [low.get(str(x).strip().lower(), str(x).strip()) for x in parts if str(x).strip()]
    out = coerce_value(fd, v)
    if isinstance(out, float):
        if not math.isfinite(out):
            raise ValueError("must be a number")
        if out.is_integer() and abs(out) < 1e15:
            out = int(out)
    return out


def _clean_attrs(defs: list[FieldDef], incoming: dict, existing: dict | None, partial: bool) -> dict:
    errs, vals = [], {}
    by = {d.field_key: d for d in defs if d.active}
    for k, v in (incoming or {}).items():
        fd = by.get(k)
        if fd is None or v is None or v == "" or v == []:
            vals[k] = v
            continue
        try:
            vals[k] = _coerce(fd, v)
        except ValueError as exc:
            errs.append(field_error("attributes." + k, "%s: %s" % (fd.label, exc)))
    if errs:
        raise ValidationFailed("Please fix the highlighted fields.", errs)
    try:
        return validate_attributes(defs, vals, existing=existing, partial=partial)
    except ValidationFailed as exc:
        if not partial:
            raise
        # A column made required later must not block editing other cells.
        hard = [d for d in exc.details if d["field"][11:] in vals]
        if hard:
            raise ValidationFailed("Please fix the highlighted fields.", hard)
        relaxed = [FieldDef(**dict(d.__dict__, required=d.required and d.field_key in vals)) for d in defs]
        return validate_attributes(relaxed, vals, existing=existing, partial=True)


def _key_value(attrs: dict, key: str | None) -> str | None:
    """What identifies the row, compared without case. Several columns: their values joined; blank if any is blank."""
    ks = key_cols(key)
    if not ks or any(attrs.get(k) in (None, "") for k in ks):
        return None
    v = "\x1f".join(str(attrs[k]).strip().casefold() for k in ks)
    if len(v) > 400:
        raise ValidationFailed("The identifying value is too long.", [field_error("attributes." + ks[0], "at most 400 characters")])
    return v


# ── reading pasted cells ─────────────────────────────────────────────────

def _table(rows: list[list[str]], has_header: bool, wide: bool = False) -> tuple[list[str], list[list[str]]]:
    """wide: the initiative has its columns already, so a sheet may have any number more (they are left out)."""
    rows = [[str(c or "").strip() for c in r] for r in rows]
    rows = [r for r in rows if any(r)]
    if not rows or (has_header and len(rows) < 2):
        raise ValidationFailed("There are no rows to read.", [field_error("text", "Paste a header row and at least one data row")])
    width = max(len(r) for r in rows)
    while width > 1 and not any(len(r) >= width and r[width - 1] for r in rows):
        width -= 1          # Excel's empty columns on the right
    rows = [r[:width] for r in rows]
    if width > (MAX_SHEET_COLUMNS if wide else MAX_COLUMNS + len(BUILTINS)):
        raise ValidationFailed("That has %d columns; the limit is %d." % (width, MAX_COLUMNS), [field_error("text", "too many columns")])
    rows = [r + [""] * (width - len(r)) for r in rows]
    body = rows[1:] if has_header else rows
    if len(body) > MAX_ROWS:
        raise ValidationFailed("Paste at most %d rows at a time." % MAX_ROWS, [field_error("text", "too many rows")])
    heads = [(rows[0][i] if has_header else "") or "Column %d" % (i + 1) for i in range(width)]
    return heads, body


def _is_num(v: str) -> bool:
    return bool(re.fullmatch(r"-?(0|[1-9]\d*|[1-9]\d{0,2}(,\d{3})+)(\.\d+)?", v))   # 007 stays text


def _is_date(v: str) -> bool:
    try:
        return bool(parse_date(v))
    except ValueError:
        return False


TEXT_NAMES = re.compile(r"(version|release|build|patch|code|ref|id$|^id|number|no$|zip|postcode|phone|account|serial)")


def infer_column(label: str, values: list[str]) -> dict:
    vals = [v for v in values if v]
    typ, opts = "text", []
    if vals:
        if all(v.lower() in ("yes", "no", "true", "false", "y", "n") for v in vals):
            typ = "boolean"
        elif all(_is_num(v) for v in vals) and not TEXT_NAMES.search(_norm(label)):     # 8.10 is a version, not 8.1
            typ = "number"
        elif all(_is_date(v) for v in vals):
            typ = "date"
        elif all(re.match(r"https?://\S+$", v) for v in vals):
            typ = "url"
        else:
            uniq = list(dict.fromkeys(v.strip() for v in vals))
            low = {u.lower() for u in uniq}
            if 2 <= len(uniq) <= 12 and len(vals) >= 2 * len(uniq) and len(low) == len(uniq) and max(map(len, uniq)) <= 60:
                typ, opts = "dropdown", sorted(uniq, key=str.lower)
    return {"label": label[:120], "type": typ, "required": False, "options": opts, "active": True}


def _read_sheets(data: bytes) -> list[tuple[str, list[list], bool]]:
    """Every tab of a workbook: (name, rows, hidden)."""
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise ValidationFailed("Could not read the Excel file.", [field_error("file", str(exc)[:200])])
    out = []
    try:
        for ws in wb.worksheets:
            if not hasattr(ws, "iter_rows"):
                continue        # a chart sheet
            rows = [[_xcell(c) for c in r] for r in ws.iter_rows(values_only=True)]
            while rows and not any(rows[-1]):
                rows.pop()
            out.append((ws.title, rows, getattr(ws, "sheet_state", "visible") != "visible"))
    finally:
        wb.close()
    return out


def _xcell(v) -> str:
    from app.services.import_service import _cell
    return _cell(v)


def _header_row(rows: list[list], active: list[dict]) -> tuple[int, int, list[str]]:
    """The row (0-based) that holds the headers, how many of the initiative's columns it has, and their labels.
    Titles, notes and blank rows above a table are skipped. With nothing to match: the first row with two headers."""
    want = {}
    for c in active:
        want[_norm(c["label"])] = c["label"]
        want.setdefault(_norm(c["key"]), c["label"])
    for k, (label, alts) in BUILTINS.items():
        for a in alts:
            want.setdefault(a, label)
    best, first = (-1, 0, []), None
    for i, r in enumerate(rows[:HEADER_SCAN]):
        cells = [_norm(c) for c in r if str(c or "").strip()]
        if len(cells) < 2:
            continue
        if first is None:
            first = i
        hit = []
        for n in cells:
            lab = want.get(n) or next((v for k, v in want.items() if len(k) >= 4 and len(n) >= 4 and (k in n or n in k)), None)
            if lab and lab not in hit:
                hit.append(lab)
        mine = [h for h in hit if h in {c["label"] for c in active}]
        score = len(mine) * 10 + (len(hit) - len(mine))      # the initiative's own columns count most
        if score > best[0] or (score == best[0] and best[0] <= 0 and i == first):
            best = (score, i, mine)
    if best[0] <= 0:
        return (first or 0), 0, []
    return best[1], best[0], best[2]


class _Resolver:
    """Turns pasted text for the built-in fields into ids."""

    def __init__(self, conn, p: Principal, iid: int | None = None):
        self.p = p
        self.only = conn.execute(select(initiative.c.stream_id).where(initiative.c.id == iid)).scalar() if iid else None
        self.users, dup = {}, set()
        for uid, name, email in conn.execute(select(app_user.c.user_id, app_user.c.display_name, app_user.c.email)
                                             .where(app_user.c.active == True)):  # noqa: E712
            for k in {uid.lower(), (name or "").lower(), (email or "").lower()} - {""}:
                if k in self.users and self.users[k] != uid:
                    dup.add(k)
                self.users[k] = uid
        for k in dup:
            self.users.pop(k, None)     # two people with that name: ask for the login instead
        self.apps = {}
        self.app_stream = {}
        for aid, swci, stream in conn.execute(select(application.c.id, application.c.swci, application.c.stream_id)):
            self.apps[swci.lower()] = aid
            self.app_stream[aid] = stream
        self.mine = {r[0] for r in conn.execute(_my_streams(p))}
        self.streams = {r[0] for r in conn.execute(select(team.c.id).where(team.c.active == True))}  # noqa: E712

    def status(self, v: str) -> str:
        s = STATUS_WORDS.get(_norm(v))
        if not s:
            raise ValueError("Status “%s” isn't one of %s" % (v, ", ".join(STATUSES.values())))
        return s

    def owner(self, v: str) -> str:
        u = self.users.get(v.strip().lower())
        if not u:
            raise ValueError("Owner “%s” isn't a Lego user (use their login, name or email)" % v)
        return u

    def app(self, v: str) -> int:
        a = self.apps.get(v.strip().lower())
        if not a:
            raise ValueError("%s isn't a SWCI in Lego" % v)
        return a

    def check_place(self, app_id: int | None, stream_id: int | None) -> int | None:
        """The fallback stream to store; errors if the row would land outside the caller's streams."""
        eff = self.app_stream.get(app_id) if app_id else None
        if stream_id is not None and stream_id not in self.streams:
            raise ValidationFailed("Choose an active stream.", [field_error("stream_id", "unknown or inactive")])
        if eff is None and stream_id is None and len(self.mine & self.streams) == 1 and not self.p.sees_all_risks:
            stream_id = next(iter(self.mine & self.streams))
        if self.only is not None and (eff if eff is not None else stream_id) not in (None, self.only):
            raise ValidationFailed("That SWCI is in another stream than this initiative.", [field_error(
                "application_id" if eff is not None else "stream_id", "Choose a SWCI of the initiative's stream")])
        if not self.p.sees_all_risks:
            final = eff if eff is not None else stream_id
            if final is None:
                raise ValidationFailed("Choose a stream.", [field_error(
                    "stream_id", "Pick an application in your stream, or choose one of your streams")])
            if final not in self.mine:
                raise ValidationFailed("That isn't one of your streams.", [field_error(
                    "application_id" if eff is not None else "stream_id", "Rows can only go into your own streams")])
        return stream_id


class InitiativeData:
    def __init__(self, db):
        self.db = db

    # ── schema ───────────────────────────────────────────────────────

    def _initiative(self, conn, iid: int):
        r = conn.execute(select(initiative).where(initiative.c.id == iid)).mappings().first()
        if not r or r.get("archived_at"):
            raise NotFound("Initiative not found.")
        return r

    def _schema_row(self, conn, iid: int) -> dict:
        self._initiative(conn, iid)
        r = conn.execute(select(initiative_schema).where(initiative_schema.c.initiative_id == iid)).mappings().first()
        if not r:
            return {"columns": [], "key_column": None, "key_columns": [], "template_name": None, "version": 0, "resync": {}}
        return {"columns": json.loads(r["columns"]), "key_column": r["key_column"], "key_columns": key_cols(r["key_column"]),
                "template_name": r["template_name"], "version": r["version"], "resync": json.loads(r["resync"] or "{}")}

    def schema(self, p: Principal, iid: int) -> dict:
        with self.db.read() as conn:
            return dict(self._schema_row(conn, iid), can_define=can_define(conn, p, iid), can_edit=p.can("risk.update"))

    def save_schema(self, p: Principal, iid: int, body: dict) -> dict:
        with self.db.begin() as conn:
            _need_define(conn, p, iid)
            cur = self._schema_row(conn, iid)
            if int(body.get("version") or 0) != cur["version"]:
                raise Conflict("Someone else changed this schema. Reload and try again.")
            cols, key = clean_columns(body.get("columns") or [], body.get("key_column"), cur["columns"])
            self._migrate_rows(conn, p, iid, cur, cols, key)
            now = utcnow()
            vals = dict(columns=json.dumps(cols), key_column=key, updated_at=now, updated_by=p.user_id)
            if body.get("template_name"):
                vals["template_name"] = body["template_name"][:160]
            if cur["version"]:
                res = conn.execute(update(initiative_schema).where(
                    initiative_schema.c.initiative_id == iid, initiative_schema.c.version == cur["version"])
                    .values(version=cur["version"] + 1, **vals))
                if not res.rowcount:
                    raise Conflict("Someone else changed this schema. Reload and try again.")
            else:
                try:
                    conn.execute(insert(initiative_schema).values(initiative_id=iid, created_at=now, created_by=p.user_id,
                                                                  version=1, **vals))
                except IntegrityError:
                    raise Conflict("Someone else just set up this schema. Reload and try again.")
            old = {c["key"]: c for c in cur["columns"]}
            changes = [{"field": c["label"], "old": self._col_text(old.get(c["key"])), "new": self._col_text(c)}
                       for c in cols if self._col_text(old.get(c["key"])) != self._col_text(c)]
            if key != cur["key_column"]:
                changes.append({"field": "key_column", "old": cur["key_column"], "new": key})
            if changes:
                audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="schema_changed", changes=changes)
        return self.schema(p, iid)

    @staticmethod
    def _col_text(c: dict | None) -> str | None:
        if not c:
            return None
        bits = [c["label"], c["type"]]
        if c.get("options"):
            bits.append("[%s]" % ", ".join(c["options"]))
        if c.get("required"):
            bits.append("required")
        if not c.get("active", True):
            bits.append("hidden")
        return " · ".join(bits)

    def _migrate_rows(self, conn, p: Principal, iid: int, cur: dict, cols: list[dict], key: str | None) -> None:
        """Existing rows must survive the change: convert values whose column type or
        choices changed, recompute the identifying value, refuse if anything would break."""
        old = {c["key"]: c for c in cur["columns"]}
        touched = [fd for fd, c in zip(_defs(cols), cols) if c["key"] in old and c["active"]
                   and (old[c["key"]]["type"] != c["type"] or old[c["key"]].get("options") != c["options"])]
        if not touched and key == cur["key_column"]:
            return
        rows = conn.execute(select(initiative_item.c.id, initiative_item.c.attributes, initiative_item.c.key_value)
                            .where(initiative_item.c.initiative_id == iid)).all()
        bad: dict[str, list] = {}
        seen: dict[str, int] = {}
        dups, blanks, writes = 0, 0, []
        for rid, raw, kv in rows:
            attrs = json.loads(raw or "{}")
            for fd in touched:
                v = attrs.get(fd.field_key)
                if v in (None, "", []):
                    continue
                if isinstance(v, bool) and fd.data_type in ("text", "dropdown"):
                    v = "Yes" if v else "No"
                elif isinstance(v, list) and fd.data_type != "multiselect":
                    v = ", ".join(v)
                try:
                    attrs[fd.field_key] = _coerce(fd, v if isinstance(v, (str, list, bool)) else str(v))
                except ValueError:
                    bad.setdefault(fd.field_key, []).append(v)
            nkv = _key_value(attrs, key) if not bad else None
            if key and not bad:
                if nkv is None:
                    blanks += 1
                elif nkv in seen:
                    dups += 1
                seen[nkv or ""] = rid
            writes.append((rid, attrs, nkv, raw, kv))
        if bad:
            labels = {c["key"]: c["label"] for c in cols}
            idx = {c["key"]: i for i, c in enumerate(cols)}
            errs = []
            for k, vals in bad.items():
                # Leads may not see every row, so examples are for admins only.
                eg = " (e.g. %s)" % ", ".join("“%s”" % x for x in list(dict.fromkeys(map(str, vals)))[:3]) if p.sees_all_risks else ""
                errs.append(field_error("columns.%d.type" % idx[k], "%s: %d existing value(s) don't fit this change%s"
                                        % (labels[k], len(vals), eg)))
            raise ValidationFailed(errs[0]["message"], errs)
        if key and (dups or blanks):
            raise ValidationFailed("That column can't identify rows yet.", [field_error(
                "key_column", "%d row(s) repeat a value and %d are blank" % (dups, blanks))])
        changed = [w for w in writes if json.dumps(w[1]) != w[3] or w[2] != w[4]]
        # Clear first so two rows swapping values can't collide on the unique index.
        if any(w[2] != w[4] for w in changed):
            conn.execute(update(initiative_item).where(initiative_item.c.initiative_id == iid).values(key_value=None))
            changed = [w for w in writes if json.dumps(w[1]) != w[3] or w[2] is not None]
        for rid, attrs, nkv, _raw, _kv in changed:
            conn.execute(update(initiative_item).where(initiative_item.c.id == rid).values(
                attributes=json.dumps(attrs), key_value=nkv, version=initiative_item.c.version + 1))

    # ── templates ────────────────────────────────────────────────────

    @staticmethod
    def _tpl(r) -> dict:
        return {"id": r["id"], "name": r["name"], "description": r["description"], "columns": json.loads(r["columns"]),
                "key_column": r["key_column"], "key_columns": key_cols(r["key_column"]), "version": r["version"], "updated_by": r["updated_by"],
                "updated_at": r["updated_at"].isoformat() + "Z"}

    def templates(self, p: Principal) -> dict:
        with self.db.read() as conn:
            return {"items": [self._tpl(r) for r in conn.execute(select(schema_template).order_by(schema_template.c.name)).mappings()],
                    "can_define": can_define(conn, p)}

    def _tpl_row(self, conn, tid: int):
        r = conn.execute(select(schema_template).where(schema_template.c.id == tid)).mappings().first()
        if not r:
            raise NotFound("Template not found.")
        return r

    def _tpl_name(self, conn, name, skip: int | None = None) -> str:
        name = (name or "").strip()
        if not name or len(name) > 160:
            raise ValidationFailed("Name the template.", [field_error("name", "1 to 160 characters")])
        q = select(schema_template.c.id).where(func.lower(schema_template.c.name) == name.lower())
        hit = conn.execute(q).scalar()
        if hit and hit != skip:
            raise Conflict("A template called “%s” already exists." % name)
        return name

    def create_template(self, p: Principal, body: dict) -> dict:
        with self.db.begin() as conn:
            _need_define(conn, p)
            name = self._tpl_name(conn, body.get("name"))
            if body.get("from_template"):
                src = self._tpl(self._tpl_row(conn, body["from_template"]))
            elif body.get("from_initiative"):
                if not streams.sees_initiative(conn, p, body["from_initiative"]):
                    raise NotFound("Initiative not found.")
                src = self._schema_row(conn, body["from_initiative"])
            else:
                src = {"columns": [], "key_column": None}
            raw = body["columns"] if body.get("columns") is not None else src["columns"]
            key = body.get("key_column") or src["key_column"]
            cols, key = clean_columns([c for c in raw if c.get("active", True)], key)
            if not cols:
                raise ValidationFailed("A template needs at least one column.", [field_error("columns", "Add a column")])
            now = utcnow()
            tid = conn.execute(insert(schema_template).values(
                name=name, description=(body.get("description") or "").strip()[:500] or None, columns=json.dumps(cols),
                key_column=key, created_at=now, created_by=p.user_id, updated_at=now, updated_by=p.user_id,
                version=1)).inserted_primary_key[0]
            audit.write(conn, actor=p.user_id, entity_type="schema_template", entity_id=tid, action="created",
                        changes=[{"field": "name", "old": None, "new": name},
                                 {"field": "columns", "old": None, "new": [c["label"] for c in cols]}])
            return self._tpl(self._tpl_row(conn, tid))

    def update_template(self, p: Principal, tid: int, body: dict) -> dict:
        with self.db.begin() as conn:
            _need_define(conn, p)
            cur = self._tpl_row(conn, tid)
            if body.get("version") != cur["version"]:
                raise Conflict("Someone else changed this template. Reload and try again.")
            vals: dict = {}
            if "name" in body:
                vals["name"] = self._tpl_name(conn, body["name"], tid)
            if "description" in body:
                vals["description"] = (body["description"] or "").strip()[:500] or None
            if body.get("columns") is not None:
                cols, key = clean_columns([c for c in body["columns"] if c.get("active", True)], body.get("key_column"))
                if not cols:
                    raise ValidationFailed("A template needs at least one column.", [field_error("columns", "Add a column")])
                vals.update(columns=json.dumps(cols), key_column=key)
            changes = [{"field": k, "old": cur[k], "new": v} for k, v in vals.items() if cur[k] != v]
            if changes:
                res = conn.execute(update(schema_template).where(
                    schema_template.c.id == tid, schema_template.c.version == cur["version"]).values(
                    updated_at=utcnow(), updated_by=p.user_id, version=cur["version"] + 1, **vals))
                if not res.rowcount:
                    raise Conflict("Someone else changed this template. Reload and try again.")
                audit.write(conn, actor=p.user_id, entity_type="schema_template", entity_id=tid, action="updated", changes=changes)
            return self._tpl(self._tpl_row(conn, tid))

    def delete_template(self, p: Principal, tid: int) -> None:
        with self.db.begin() as conn:
            _need_define(conn, p)
            cur = self._tpl_row(conn, tid)
            conn.execute(delete(schema_template).where(schema_template.c.id == tid))
            audit.write(conn, actor=p.user_id, entity_type="schema_template", entity_id=tid, action="deleted",
                        changes=[{"field": "name", "old": cur["name"], "new": None}])

    # ── rows ─────────────────────────────────────────────────────────

    @staticmethod
    def _from():
        return initiative_item.outerjoin(application, application.c.id == initiative_item.c.application_id)

    @staticmethod
    def _eff_stream():
        return func.coalesce(application.c.stream_id, initiative_item.c.stream_id)

    def _scope(self, p: Principal):
        if streams.everything(p):
            return None
        if p.is_crew:
            # Rows on the SWCIs of their crews only.
            c = application.c.crew_id.in_(streams.my_crews(p))
            return and_(c, application.c.stream_id == p.stream) if p.stream is not None else c
        own = self._eff_stream().in_(_my_streams(p))
        if p.stream is not None:
            return own
        # Besides their streams: rows they own, and those without a stream in an initiative assigned to them.
        owned = select(initiative_owner.c.initiative_id).where(
            func.lower(initiative_owner.c.user_id) == p.user_id.lower())
        return or_(own, func.lower(initiative_item.c.owner) == p.user_id.lower(),
                   and_(self._eff_stream().is_(None), initiative_item.c.initiative_id.in_(owned)))

    def _select(self, p: Principal, iid: int, *conds):
        q = select(initiative_item, application.c.swci, application.c.name.label("app_name"), application.c.crew.label("app_crew"),
                   self._eff_stream().label("eff_stream")).select_from(self._from()).where(
            initiative_item.c.initiative_id == iid, *conds)
        sc = self._scope(p)
        return q if sc is None else q.where(sc)

    def _out(self, conn, p: Principal, rows) -> list[dict]:
        rows = [dict(r) for r in rows]
        keys: dict[int, str] = {}
        ids = list({r["risk_id"] for r in rows if r["risk_id"]})
        for i in range(0, len(ids), 1000):
            q = select(risk.c.id, risk.c.risk_key).where(risk.c.id.in_(ids[i:i + 1000]), risk.c.archived_at.is_(None))
            sc = scope_condition(p)
            keys.update(dict(conn.execute(q if sc is None else q.where(sc)).all()))
        t0 = today()
        works: dict = {}
        rids = [r["id"] for r in rows]
        for i in range(0, len(rids), 1000):
            works.update(latest_work(conn, work_priority.c.ref_id.in_(rids[i:i + 1000])))

        def work(r):
            return works.get((r["id"], r["application_id"]))
        return [{"id": r["id"], "status": r["status"], "stage": stage_of(r["status"], work(r)),
                 "work_id": (work(r) or {}).get("id"), "work_open": bool(work(r) and work(r)["state"] == "open"), "owner": r["owner"],
                 "due_date": r["due_date"].isoformat() if r["due_date"] else None,
                 "is_overdue": bool(r["due_date"] and r["due_date"] < t0 and r["status"] != "done"),
                 "external_status": r.get("external_status"), "external_checked_at": (
                     r["external_checked_at"].isoformat() + "Z" if r.get("external_checked_at") else None),
                 "external_checked_by": r.get("external_checked_by"), "external_note": r.get("external_note"),
                 "application": {"id": r["application_id"], "swci": r["swci"], "name": r["app_name"], "crew": r["app_crew"]} if r["swci"] else None,
                 "stream_id": r["eff_stream"], "risk": ({"id": r["risk_id"], "risk_key": keys[r["risk_id"]]}
                                                        if r["risk_id"] in keys else None),
                 "attributes": json.loads(r["attributes"] or "{}"), "version": r["version"],
                 "updated_at": r["updated_at"].isoformat() + "Z", "updated_by": r["updated_by"]} for r in rows]

    def items(self, p: Principal, iid: int) -> dict:
        with self.db.read() as conn:
            sch = self._schema_row(conn, iid)
            sc = self._scope(p)
            cq = select(initiative_item.c.status, func.count()).select_from(self._from()).where(
                initiative_item.c.initiative_id == iid).group_by(initiative_item.c.status)
            counts = {s: 0 for s in STATUSES}
            counts.update({k: int(n) for k, n in conn.execute(cq if sc is None else cq.where(sc))})
            od = select(func.count()).select_from(self._from()).where(
                initiative_item.c.initiative_id == iid, initiative_item.c.status != "done", initiative_item.c.due_date < today())
            overdue = conn.execute(od if sc is None else od.where(sc)).scalar()
            rows = conn.execute(self._select(p, iid).order_by(initiative_item.c.id).limit(MAX_LIST)).mappings().all()
            total = sum(counts.values())
            out = self._out(conn, p, rows)
            stages = {s: 0 for s in STAGES}
            for o in out:
                stages[o["stage"]] += 1
            return {"items": out, "stages": stages, "total": total, "truncated": total > len(rows),
                    "counts": counts, "overdue": int(overdue or 0), "statuses": STATUSES,
                    "can_edit": p.can("risk.update"), "can_define": can_define(conn, p, iid), "schema_version": sch["version"],
                    "can_resync": p.can("risk.update") and (can_edit(conn, p, iid) or bool(conn.execute(select(initiative_owner.c.user_id).where(
                        initiative_owner.c.initiative_id == iid, func.lower(initiative_owner.c.user_id) == p.user_id.lower())).first()))}

    def _get(self, conn, p: Principal, iid: int, item_id: int) -> dict:
        r = conn.execute(self._select(p, iid, initiative_item.c.id == item_id)).mappings().first()
        if not r:
            raise NotFound("Row not found, or not visible to you.")
        return dict(r)

    def history(self, p: Principal, iid: int, item_id: int) -> list[dict]:
        """Audit trail for one row. Anyone who can see the row can read it."""
        with self.db.read() as conn:
            self._initiative(conn, iid)
            self._get(conn, p, iid, item_id)
            return audit.history(conn, "initiative_item", item_id)

    def _clean_builtins(self, conn, p: Principal, res: _Resolver, body: dict) -> dict:
        errs, vals = [], {}
        if "status" in body:
            if body["status"] not in STATUSES:
                errs.append(field_error("status", "Choose a status"))
            vals["status"] = body["status"]
        if "owner" in body:
            vals["owner"] = None
            if (body["owner"] or "").strip():
                try:
                    vals["owner"] = res.owner(body["owner"])
                except ValueError as exc:
                    errs.append(field_error("owner", str(exc)))
        if "due_date" in body:
            try:
                vals["due_date"] = date.fromisoformat(str(body["due_date"])[:10]) if body["due_date"] else None
            except ValueError:
                errs.append(field_error("due_date", "Use YYYY-MM-DD"))
        if "application_id" in body:
            aid = body["application_id"]
            if aid is None:
                errs.append(field_error("application_id", NEED_SWCI))
            elif aid not in res.app_stream:
                errs.append(field_error("application_id", "Unknown SWCI"))
            vals["application_id"] = aid
        if "risk_key" in body:
            vals["risk_id"] = None
            rk = (body["risk_key"] or "").strip().upper()
            if rk:
                q = select(risk.c.id).where(func.upper(risk.c.risk_key) == rk, risk.c.archived_at.is_(None))
                sc = scope_condition(p)
                rid = conn.execute(q if sc is None else q.where(sc)).scalar()
                if not rid:
                    errs.append(field_error("risk_key", "No risk %s that you can see" % rk))
                vals["risk_id"] = rid
        if errs:
            raise ValidationFailed("Please fix the highlighted fields.", errs)
        return vals

    @staticmethod
    def _need_schema(sch: dict) -> None:
        if not any(c["active"] for c in sch["columns"]):
            raise ValidationFailed("Set up this initiative's columns first.", [field_error("columns", "no columns yet")])

    def _dup(self, key: str | None):
        return Conflict("Another row in this initiative already has that identifying value.", [
            field_error("attributes.%s" % k, "Already used by another row") for k in key_cols(key)])

    def create_item(self, p: Principal, iid: int, body: dict) -> dict:
        p.require("risk.update")
        with self.db.begin() as conn:
            sch = self._schema_row(conn, iid)
            self._need_schema(sch)
            res = _Resolver(conn, p, iid)
            vals = self._clean_builtins(conn, p, res, {"application_id": None, **body})
            attrs = _clean_attrs(_defs(sch["columns"]), body.get("attributes") or {}, None, False)
            vals["stream_id"] = res.check_place(vals.get("application_id"), body.get("stream_id"))
            now = utcnow()
            try:
                item_id = conn.execute(insert(initiative_item).values(
                    initiative_id=iid, attributes=json.dumps(attrs), key_value=_key_value(attrs, sch["key_column"]),
                    created_at=now, created_by=p.user_id, updated_at=now, updated_by=p.user_id, version=1,
                    **dict({"status": "todo"}, **vals))).inserted_primary_key[0]
            except IntegrityError:
                raise self._dup(sch["key_column"])
            audit.write(conn, actor=p.user_id, entity_type="initiative_item", entity_id=item_id, action="created",
                        changes=[{"field": "initiative", "old": None, "new": iid}]
                        + [{"field": k, "old": None, "new": v} for k, v in {**vals, **attrs}.items() if v not in (None, "", [])])
            # Admins may create rows outside their own streams; everyone else is placed in one, so this always resolves.
            return self._out(conn, p, [self._get(conn, p, iid, item_id)])[0]

    def update_item(self, p: Principal, iid: int, item_id: int, body: dict) -> dict:
        p.require("risk.update")
        if body.get("version") is None:
            raise ValidationFailed("version is required.", [field_error("version", "is required")])
        with self.db.begin() as conn:
            sch = self._schema_row(conn, iid)
            cur = self._get(conn, p, iid, item_id)
            res = _Resolver(conn, p, iid)
            vals = self._clean_builtins(conn, p, res, body)
            if "application_id" in body or "stream_id" in body:
                app_id = vals.get("application_id", cur["application_id"])
                sid = body.get("stream_id", cur["stream_id"])
                if (app_id, sid) != (cur["application_id"], cur["stream_id"]):
                    if not p.sees_all_risks and cur["eff_stream"] not in res.mine:
                        raise Forbidden("Only people in this row's stream can move it.")
                    vals["stream_id"] = res.check_place(app_id, sid)
            if vals.get("status") == "done" and cur["status"] != "done" and cur.get("external_status") not in (None, "closed"):
                # After an external check recorded "open", only the complete path (or a later closed check) may finish the row.
                raise ValidationFailed("Confirm the external system shows closed before marking done.", [
                    field_error("status", "External status is still open")])
            if vals.get("status", cur["status"]) != cur["status"]:
                self._free(conn, [item_id])
            old_attrs = json.loads(cur["attributes"] or "{}")
            attrs = old_attrs
            if body.get("attributes"):
                attrs = _clean_attrs(_defs(sch["columns"]), body["attributes"], old_attrs, True)
            changes = audit.diff(cur, vals, vals.keys())
            changes += [{"field": k, "old": old_attrs.get(k), "new": attrs.get(k)}
                        for k in sorted(set(old_attrs) | set(attrs)) if old_attrs.get(k) != attrs.get(k)]
            if changes:
                try:
                    r = conn.execute(update(initiative_item).where(
                        initiative_item.c.id == item_id, initiative_item.c.version == int(body["version"])).values(
                        attributes=json.dumps(attrs), key_value=_key_value(attrs, sch["key_column"]), updated_at=utcnow(),
                        updated_by=p.user_id, version=cur["version"] + 1, **vals))
                except IntegrityError:
                    raise self._dup(sch["key_column"])
                if not r.rowcount:
                    raise Conflict("This row was changed by %s since you opened it. Reload to see their changes." % cur["updated_by"])
                audit.write(conn, actor=p.user_id, entity_type="initiative_item", entity_id=item_id, action="updated",
                            changes=[{"field": "initiative", "old": iid, "new": iid}] + changes)
            # Handing a row to someone else can take it out of the editor's own view.
            row = conn.execute(self._select(p, iid, initiative_item.c.id == item_id)).mappings().first()
            return self._out(conn, p, [row])[0] if row else {"id": item_id, "gone": True}

    @staticmethod
    def _busy(conn, ids: list[int] | None = None) -> set[int]:
        """Rows with prioritised work under way: their status is what the SWCI lead reports."""
        out: set[int] = set()
        for i in range(0, len(ids) if ids is not None else 1, 1000):
            q = select(work_priority.c.ref_id).select_from(work_priority.join(initiative_item, and_(
                initiative_item.c.id == work_priority.c.ref_id, initiative_item.c.application_id == work_priority.c.application_id))).where(
                work_priority.c.kind == "item", work_priority.c.state == "open")
            out |= {r[0] for r in conn.execute(q if ids is None else q.where(work_priority.c.ref_id.in_(ids[i:i + 1000])))}
        return out

    def _free(self, conn, ids: list[int]) -> None:
        n = len(self._busy(conn, ids))
        if n:
            raise Conflict("%s prioritised. Its status comes from the SWCI lead's update and the sign-off." % (
                "This row is" if len(ids) == 1 else "%d of these rows are" % n))

    def _withdraw(self, conn, p: Principal, ids: list[int], reason: str = "Its row was deleted", told: dict | None = None) -> int:
        """The rows are about to go: take back what was prioritised for them, so nobody is left with work on nothing.
        ``told``: collect {person: count} for the caller to tell them, instead of telling them here."""
        n, tell, told = 0, told is None, ({} if told is None else told)
        now = utcnow()
        for i in range(0, len(ids), 1000):
            for w in conn.execute(select(work_priority.c.id, work_priority.c.assignee, work_priority.c.application_id).where(
                    work_priority.c.kind == "item", work_priority.c.state == "open", work_priority.c.ref_id.in_(ids[i:i + 1000]))).all():
                conn.execute(update(work_priority).where(work_priority.c.id == w[0]).values(state="withdrawn", version=work_priority.c.version + 1))
                conn.execute(insert(work_update).values(priority_id=w[0], at=now, actor=p.user_id, action="withdrawn", comment=reason))
                audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=w[0], action="withdrawn",
                            changes=[{"field": "state", "old": "open", "new": "withdrawn"}], reason=reason)
                n += 1
                for u in ([w[1]] if w[1] else [x[0] for x in conn.execute(select(swci_lead.c.user_id).where(swci_lead.c.application_id == w[2])).all()]):
                    told[u] = told.get(u, 0) + 1
        for u, k in (told.items() if tell else ()):
            notify(conn, [u], kind="work", risk_id=None, actor=p.user_id, title="%d prioritised item%s taken back" % (k, " was" if k == 1 else "s were"),
                   body="The row%s deleted from the initiative. There is nothing left to do." % (" was" if k == 1 else "s were"))
        return n

    @staticmethod
    def _gone(iid: int, r: dict) -> list[dict]:
        """What the audit keeps of a deleted row: enough to enter it again."""
        return [{"field": "initiative", "old": iid, "new": None}, {"field": "row", "old": json.loads(r["attributes"] or "{}"), "new": None},
                *({"field": k, "old": v, "new": None} for k, v in (("swci", r["swci"]), ("status", r["status"]), ("due_date", r["due_date"]), ("owner", r["owner"])) if v)]

    # ── clearing all of an initiative's data ─────────────────────────

    def _clearable(self, conn, p: Principal, iid: int) -> list[dict]:
        _need_define(conn, p, iid)
        self._initiative(conn, iid)
        rows = [dict(r) for r in conn.execute(select(initiative_item, application.c.swci, self._eff_stream().label("eff_stream")).select_from(
            self._from()).where(initiative_item.c.initiative_id == iid).order_by(initiative_item.c.id)).mappings()]
        if not p.sees_all_risks:
            mine = streams.ids(conn, p)
            if any(r["eff_stream"] not in mine for r in rows):
                raise Forbidden("Some rows belong to streams you don't lead. Ask an admin to clear this initiative.")
        return rows

    def clear_info(self, p: Principal, iid: int) -> dict:
        with self.db.read() as conn:
            rows = self._clearable(conn, p, iid)
            finished = [r["id"] for r in rows if r["status"] == "done"]
            return {"rows": len(rows), "done": len(finished), "swcis": len({r["application_id"] for r in rows if r["application_id"]}),
                    "open_work": len(self._busy(conn, [r["id"] for r in rows])), "open_work_done": len(self._busy(conn, finished))}

    def clear(self, p: Principal, iid: int, body: dict) -> dict:
        """Delete all rows (or the finished ones). Columns, settings and assignees stay."""
        scope = body.get("scope") or "all"
        if scope not in ("all", "done"):
            raise ValidationFailed("Choose what to clear.", [field_error("scope", "all or done")])
        with self.db.begin() as conn:
            ini = self._initiative(conn, iid)
            rows = [r for r in self._clearable(conn, p, iid) if scope == "all" or r["status"] == "done"]
            if (body.get("confirm") or "").strip() != ini["name"].strip():
                raise ValidationFailed("Type the initiative's name to confirm.", [field_error("confirm", "doesn't match the name")])
            if not rows:
                raise ValidationFailed("There is nothing to clear.", [field_error("scope", "no rows")])
            if body.get("count") != len(rows):
                raise Conflict("The data changed since you opened this. Check the numbers and try again.")
            ids = [r["id"] for r in rows]
            taken = self._withdraw(conn, p, ids)
            for i in range(0, len(ids), 1000):
                conn.execute(delete(initiative_item).where(initiative_item.c.id.in_(ids[i:i + 1000])))
            self._audit_many(conn, p, [(r["id"], "deleted", self._gone(iid, r)) for r in rows])
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="data_cleared", changes=[
                {"field": "rows", "old": len(rows), "new": 0}, {"field": "work_withdrawn", "old": None, "new": taken}], reason="finished rows" if scope == "done" else "all rows")
            return {"deleted": len(rows), "withdrawn": taken}

    def bulk(self, p: Principal, iid: int, body: dict) -> dict:
        p.require("risk.update")
        ids = list(dict.fromkeys(body.get("ids") or []))
        if not ids or len(ids) > MAX_LIST:
            raise ValidationFailed("Select some rows.", [field_error("ids", "is empty or too long")])
        with self.db.begin() as conn:
            self._initiative(conn, iid)
            res = _Resolver(conn, p, iid)
            rows = []
            for i in range(0, len(ids), 1000):
                rows += [dict(r) for r in conn.execute(self._select(p, iid, initiative_item.c.id.in_(ids[i:i + 1000]))).mappings()]
            if len(rows) != len(ids):
                raise NotFound("Some of those rows no longer exist or aren't visible to you. Reload and try again.")
            now, log = utcnow(), []
            if body.get("delete"):
                if not p.sees_all_risks and any(r["eff_stream"] not in res.mine for r in rows):
                    raise Forbidden("You can only delete rows in your own streams.")
                self._withdraw(conn, p, ids)
                for i in range(0, len(ids), 1000):
                    conn.execute(delete(initiative_item).where(initiative_item.c.id.in_(ids[i:i + 1000])))
                log = [(r["id"], "deleted", self._gone(iid, r)) for r in rows]
            else:
                given = {k: v for k, v in (body.get("set") or {}).items() if k in ("status", "owner", "due_date")}
                if not given:
                    raise ValidationFailed("Nothing to change.", [field_error("set", "choose a change")])
                vals = self._clean_builtins(conn, p, res, given)
                hit = [(r, audit.diff(r, vals, vals.keys())) for r in rows]
                hit = [(r, ch) for r, ch in hit if ch]
                if "status" in vals:
                    self._free(conn, [r["id"] for r, _ in hit if r["status"] != vals["status"]])
                hids = [r["id"] for r, _ in hit]
                for i in range(0, len(hids), 1000):
                    conn.execute(update(initiative_item).where(initiative_item.c.id.in_(hids[i:i + 1000])).values(
                        updated_at=now, updated_by=p.user_id, version=initiative_item.c.version + 1, **vals))
                log = [(r["id"], "updated", [{"field": "initiative", "old": iid, "new": iid}] + ch) for r, ch in hit]
            self._audit_many(conn, p, log)
            return {"changed": len(log)}

    @staticmethod
    def _audit_many(conn, p: Principal, log: list[tuple]) -> None:
        now = utcnow()
        rows = [{"occurred_at": now, "actor": p.user_id, "entity_type": "initiative_item", "entity_id": str(i), "action": a,
                 "changes": json.dumps(ch, default=str), "reason": None, "correlation_id": correlation_id.get(),
                 "client_ip": client_ip.get(), "user_agent": user_agent.get()} for i, a, ch in log]
        if rows:
            conn.execute(insert(audit_event), rows)

    # ── paste / upload ───────────────────────────────────────────────

    def read_paste(self, p: Principal, iid: int, text: str, has_header: bool) -> dict:
        if len(text.encode("utf-8")) > MAX_BYTES:
            raise ValidationFailed("That's more than 5 MB.", [field_error("text", "too large")])
        # Excel copies as tab-separated; a paste with no tab at all may still be CSV text.
        if "\t" in text or "," not in text.split("\n", 1)[0]:
            rows = list(csv.reader(io.StringIO(text, newline=""), csv.excel_tab))
        else:
            rows = list(csv.reader(io.StringIO(text, newline="")))
        return self._read(p, iid, rows, has_header)

    def read_file(self, p: Principal, iid: int, filename: str, data: bytes, has_header: bool, sheet: str | None = None) -> dict:
        """An Excel file may have many tabs: each is scored against the initiative's columns, the best one is read
        (or the one asked for), from its header row on. The answer lists every tab so the user can choose another."""
        if len(data) > MAX_BYTES:
            raise ValidationFailed("The file is larger than 5 MB.", [field_error("file", "too large")])
        name = filename.lower()
        if name.endswith((".xlsx", ".xlsm")):
            p.require("risk.update")
            with self.db.read() as conn:
                active = [c for c in self._schema_row(conn, iid)["columns"] if c["active"]]
            tabs = []
            for title, rows, hidden in _read_sheets(data):
                at, score, matched = _header_row(rows, active) if has_header else (0, 0, [])
                body = sum(1 for r in rows[at + (1 if has_header else 0):] if any(str(c or "").strip() for c in r))
                width = sum(1 for c in (rows[at] if rows else []) if str(c or "").strip())
                heads = [str(c or "").strip() for c in (rows[at] if rows else [])] if has_header else []
                tabs.append({"name": title, "rows": body, "columns": width, "matched": matched, "score": score,
                             "header_row": at + 1, "hidden": hidden, "headers": [h for h in heads if h][:40], "_rows": rows})
            if not any(t["rows"] for t in tabs):
                raise ValidationFailed("No tab of that workbook has rows to read.", [field_error("file", "empty")])
            if sheet is not None:
                pick = next((t for t in tabs if t["name"] == sheet), None)
                if pick is None:
                    raise ValidationFailed("That workbook has no tab called “%s”." % sheet, [field_error("sheet", "unknown tab")])
            else:
                # Most of the initiative's columns wins; with none to match (or a tie), the tab with the most data.
                pick = max((t for t in tabs if t["rows"]), key=lambda t: (t["score"], not t["hidden"], t["rows"] * max(t["columns"], 1)))
            best = max(tabs, key=lambda t: (t["score"], not t["hidden"], t["rows"] * max(t["columns"], 1)))
            out = self._read(p, iid, pick["_rows"][pick["header_row"] - 1:] if has_header else pick["_rows"], has_header)
            out.update(sheet=pick["name"], suggested=best["name"], wanted=len(active),
                       sheets=[{k: v for k, v in t.items() if k != "_rows"} for t in tabs])
            return out
        elif name.endswith((".csv", ".tsv", ".txt")):
            rows = _read_csv(data, force_tab=name.endswith(".tsv"))
        else:
            raise ValidationFailed("Upload an Excel (.xlsx) or CSV file.", [field_error("file", "unsupported type")])
        return self._read(p, iid, rows, has_header)

    def _read(self, p: Principal, iid: int, rows, has_header: bool) -> dict:
        p.require("risk.update")
        with self.db.read() as conn:
            sch = self._schema_row(conn, iid)
            res = _Resolver(conn, p, iid)
        active = [c for c in sch["columns"] if c["active"]]
        heads, body = _table(rows, has_header, wide=bool(active))
        mapping = self._suggest(heads, body, active, has_header, res)
        taken: set[str] = set()
        proposed = []
        for i, h in enumerate(heads):
            if mapping[i]:
                continue
            col = infer_column(h, [r[i] for r in body])
            if col["label"].lower() in taken:
                col["label"] = "%s (%d)" % (col["label"], i + 1)
            taken.add(col["label"].lower())
            vals = [r[i].casefold() for r in body]
            col.update(source=i, unique=bool(len(body) > 1 and all(vals) and len(set(vals)) == len(vals)
                                            and col["type"] in ("text", "number")))
            proposed.append(col)
        uniq = [c for c in proposed if c["unique"]]
        best = next((c for c in uniq if KEY_HINT.search(_norm(c["label"]))), None)
        return {"headers": heads, "rows": body, "mapping": mapping, "proposed": proposed,
                "proposed_key": best["label"] if best else None, "schema": sch,
                "targets": [{"key": "attr." + c["key"], "label": c["label"], "required": c["required"]} for c in active]
                + [{"key": k, "label": v[0], "required": k == "application"} for k, v in BUILTINS.items()]}

    @staticmethod
    def _suggest(heads, body, active, has_header, res: _Resolver) -> list[str]:
        syn: dict[str, str] = {}
        for c in active:
            syn[_norm(c["label"])] = "attr." + c["key"]
            syn.setdefault(_norm(c["key"]), "attr." + c["key"])
        if not has_header:
            return [("attr." + active[i]["key"]) if i < len(active) else "" for i in range(len(heads))]
        out, used = [], set()
        for i, h in enumerate(heads):
            n = _norm(h)
            t = syn.get(n, "")
            if not t:
                b = next((k for k, (_, alts) in BUILTINS.items() if n in alts), "")
                # Only claim a built-in when the values really are statuses/people/dates/SWCIs;
                # otherwise "Status: RHEL7 EOL" stays an ordinary column.
                fn = {"status": res.status, "owner": res.owner, "application": res.app, "due_date": parse_date}.get(b)
                vals, known = [r[i] for r in body if r[i]], False
                try:
                    if fn and vals:
                        for v in dict.fromkeys(vals):
                            try:
                                fn(v)
                                known = True
                            except ValueError:
                                # One mistyped SWCI is that row's error, not a reason to ignore the whole column.
                                if b != "application":
                                    raise
                        t = b if known or n in ("swci", "swciid") else ""
                except ValueError:
                    t = ""
            if not t and len(n) >= 4:
                # "Service name" for Service, "Licence ends (date)" for Licence ends: one column only, never a guess between two.
                near = {v for k, v in syn.items() if len(k) >= 4 and (k in n or n in k)} - used
                if len(near) == 1:
                    t = near.pop()
            if t in used:
                t = ""
            if t:
                used.add(t)
            out.append(t)
        return out

    def import_rows(self, p: Principal, iid: int, body: dict, *, commit: bool) -> dict:
        p.require("risk.update")
        rows, mapping = body["rows"], body["mapping"]
        if len(rows) > MAX_ROWS:
            raise ValidationFailed("Import at most %d rows at a time." % MAX_ROWS, [field_error("rows", "too many")])
        if body["existing"] not in ("update", "skip"):
            raise ValidationFailed("Unknown option.", [field_error("existing", "update or skip")])
        with (self.db.begin() if commit else self.db.read()) as conn:
            sch = self._schema_row(conn, iid)
            self._need_schema(sch)
            if sch["version"] != body["schema_version"]:
                raise Conflict("The columns changed while you were importing. Close this and paste again.")
            grown = self._grow_choices(conn, p, iid, sch, mapping, rows)
            defs = {("attr." + d.field_key): d for d in _defs(sch["columns"]) if d.active}
            used = [m for m in mapping if m]
            bad = [m for m in used if m not in defs and m not in BUILTINS]
            if bad or len(set(used)) != len(used):
                raise ValidationFailed("Check the column mapping.", [field_error(
                    "mapping", "Two columns go to the same place" if not bad else "unknown: %s" % ", ".join(bad))])
            if not any(m in defs for m in used):
                raise ValidationFailed("Match at least one column.", [field_error("mapping", "nothing is mapped")])
            missing = [d.label for k, d in defs.items() if d.required and k not in used]
            if "application" not in used:
                missing.insert(0, "SWCI")
            kc = sch["key_column"]
            res = _Resolver(conn, p, iid)
            existing: dict[str, dict] = {}
            hidden: set[str] = set()
            if kc:
                visible = {r["id"]: dict(r) for r in conn.execute(self._select(p, iid)).mappings()}
                for rid, kv in conn.execute(select(initiative_item.c.id, initiative_item.c.key_value).where(
                        initiative_item.c.initiative_id == iid, initiative_item.c.key_value.isnot(None))):
                    if rid in visible:
                        existing[kv] = visible[rid]
                    else:
                        hidden.add(kv)
            alldefs = _defs(sch["columns"])
            busy = self._busy(conn) if "status" in used else set()
            summary = {"create": 0, "update": 0, "unchanged": 0, "skip": 0, "error": 0, "total": 0}
            results, inserts, updates, seen = [], [], [], {}
            now = utcnow()
            for n, raw in enumerate(rows):
                if not any((c or "").strip() for c in raw):
                    continue
                summary["total"] += 1
                errors: list[str] = []
                attrs: dict = {}
                vals: dict = {}
                for i, target in enumerate(mapping):
                    v = (raw[i] if i < len(raw) else "").strip()
                    if not target or not v:
                        continue            # blank cells never overwrite
                    try:
                        if target in defs:
                            attrs[defs[target].field_key] = _coerce(defs[target], v)
                        elif target == "status":
                            vals["status"] = res.status(v)
                        elif target == "owner":
                            vals["owner"] = res.owner(v)
                        elif target == "due_date":
                            vals["due_date"] = date.fromisoformat(parse_date(v))
                        elif target == "application":
                            vals["application_id"] = res.app(v)
                    except ValueError as exc:
                        errors.append("%s: %s" % (defs[target].label, exc) if target in defs else str(exc))
                action, hit = "create", None
                try:
                    if not errors:
                        kv = _key_value(attrs, kc)
                        if kc and kv is None:
                            errors.append("%s is blank" % key_label(sch["columns"], kc))
                        elif kv is not None and kv in seen:
                            errors.append("Same as row %d in this paste" % seen[kv])
                        elif kv is not None and kv in hidden:
                            errors.append("Already exists in a stream you can't see")
                        else:
                            if kv is not None:
                                seen[kv] = n + 1
                            hit = existing.get(kv) if kv is not None else None
                            if hit and body["existing"] == "skip":
                                action = "skip"
                            elif hit:
                                if not hit["application_id"] and not vals.get("application_id"):
                                    raise ValidationFailed(NEED_SWCI)
                                if hit["id"] in busy and vals.get("status", hit["status"]) != hit["status"]:
                                    raise ValidationFailed("It's prioritised: the status comes from the SWCI lead")
                                old = json.loads(hit["attributes"] or "{}")
                                merged = _clean_attrs(alldefs, attrs, old, True)
                                ch = audit.diff(hit, vals, vals.keys()) + [
                                    {"field": k, "old": old.get(k), "new": merged.get(k)} for k in attrs if old.get(k) != merged.get(k)]
                                if "application_id" in vals and vals["application_id"] != hit["application_id"]:
                                    if not p.sees_all_risks and hit["eff_stream"] not in res.mine:
                                        raise ValidationFailed("Only people in this row's stream can move it.")
                                    res.check_place(vals["application_id"], hit["stream_id"])
                                action = "update" if ch else "unchanged"
                                if ch:
                                    updates.append((hit, merged, kv, vals, ch))
                            elif not vals.get("application_id"):
                                errors.append("SWCI is blank" if "application" in used else NEED_SWCI)
                            else:
                                full = _clean_attrs(alldefs, attrs, None, False)
                                sid = res.check_place(vals.get("application_id"), body.get("stream_id"))
                                inserts.append({"initiative_id": iid, "status": vals.get("status", "todo"), "owner": vals.get("owner"),
                                                "due_date": vals.get("due_date"), "application_id": vals.get("application_id"),
                                                "stream_id": sid, "key_value": kv, "attributes": json.dumps(full), "created_at": now,
                                                "created_by": p.user_id, "updated_at": now, "updated_by": p.user_id, "version": 1})
                except ValidationFailed as exc:
                    errors += [d["message"] for d in (exc.details or [])] or [exc.message]
                if errors:
                    action = "error"
                summary[action] += 1
                results.append({"row": n + 1, "action": action, "errors": errors, "item_id": hit["id"] if hit else None})
            if commit:
                if grown:
                    self._save_choices(conn, p, iid, sch)
                self._write_import(conn, p, iid, inserts, updates, kc)
            return {"summary": summary, "results": results, "missing_required": missing, "committed": commit, "new_choices": grown}

    def _grow_choices(self, conn, p: Principal, iid: int, sch: dict, mapping: list[str], rows) -> dict[str, list[str]]:
        """A later extract brings a choice the column doesn't have yet (Environment: UAT2): rather than reject those rows,
        the choice is added to the column, for those who may change columns. Changes ``sch`` in place; {label: [new]}."""
        cols = {"attr." + c["key"]: c for c in sch["columns"] if c.get("active", True) and c["type"] in ("dropdown", "multiselect")}
        hits = [(i, cols[m]) for i, m in enumerate(mapping) if m in cols]
        if not hits or not can_define(conn, p, iid):
            return {}
        out: dict[str, list[str]] = {}
        for i, c in hits:
            known = {o.lower() for o in c.get("options") or []}
            new: list[str] = []
            for r in rows:
                v = (r[i] if i < len(r) else "").strip()
                for part in (re.split(r"[,;|\n]", v) if c["type"] == "multiselect" else [v]):
                    part = part.strip()
                    if part and part.lower() not in known and len(part) <= 200 and len(known) < 500:
                        known.add(part.lower())
                        new.append(part)
            if new:
                c["options"] = list(c.get("options") or []) + new
                out[c["label"]] = new
        if out:
            sch["_grown"] = True
        return out

    def _save_choices(self, conn, p: Principal, iid: int, sch: dict) -> None:
        cols = [{k: v for k, v in c.items()} for c in sch["columns"]]
        if not conn.execute(update(initiative_schema).where(initiative_schema.c.initiative_id == iid, initiative_schema.c.version == sch["version"])
                            .values(columns=json.dumps(cols), version=sch["version"] + 1, updated_at=utcnow(), updated_by=p.user_id)).rowcount:
            raise Conflict("The columns changed meanwhile. Nothing was saved; start again.")
        audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="schema_changed", reason="New choices from imported data",
                    changes=[{"field": c["label"], "old": None, "new": "choices: %s" % ", ".join(c["options"])} for c in cols if c["type"] in ("dropdown", "multiselect")])
        sch["version"] += 1

    def _write_import(self, conn, p: Principal, iid: int, inserts, updates, kc) -> None:
        now = utcnow()
        try:
            before = conn.execute(select(func.max(initiative_item.c.id))).scalar() or 0
            if inserts:
                conn.execute(insert(initiative_item), inserts)
            for hit, attrs, kv, vals, _ch in updates:
                r = conn.execute(update(initiative_item).where(
                    initiative_item.c.id == hit["id"], initiative_item.c.version == hit["version"]).values(
                    attributes=json.dumps(attrs), key_value=kv, updated_at=now, updated_by=p.user_id,
                    version=hit["version"] + 1, **vals))
                if not r.rowcount:
                    raise Conflict("Some rows changed while you were importing. Nothing was saved; preview again.")
        except IntegrityError:
            raise Conflict("Someone added the same rows while you were importing. Nothing was saved; preview again.")
        ids = [r[0] for r in conn.execute(select(initiative_item.c.id).where(
            and_(initiative_item.c.initiative_id == iid, initiative_item.c.id > before,
                 initiative_item.c.created_by == p.user_id, initiative_item.c.created_at == inserts[0]["created_at"]))
            .order_by(initiative_item.c.id))] if inserts else []
        log = [(i, "created", [{"field": "initiative", "old": None, "new": iid}, {"field": "source", "old": None, "new": "bulk paste"}])
               for i in ids]
        log += [(h["id"], "updated", [{"field": "initiative", "old": iid, "new": iid}] + ch) for h, _a, _k, _v, ch in updates]
        self._audit_many(conn, p, log)
        audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="imported",
                    changes=[{"field": "created", "old": None, "new": len(inserts)},
                             {"field": "updated", "old": None, "new": len(updates)}])
