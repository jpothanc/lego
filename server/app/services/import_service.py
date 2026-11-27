"""Bulk import from Excel / CSV.

Flow (stateless, so a preview can be re-run as often as the user adjusts it):
  1. parse     — file -> headers + rows (strings), plus a suggested column mapping
  2. validate  — mapping + rows -> per-row action (create | update | duplicate |
                 unchanged | error) using exactly the same rules as the API,
                 run as a dry run on a rolled-back connection
  3. commit    — same evaluation, then writes valid rows in ONE transaction and
                 records an import_batch row (history)

Round trip: an Explorer export can be edited and re-imported — rows with a
Risk ID update that risk, rows without one create new risks.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, insert, select

from app.core.context import utcnow
from app.core.errors import LegoError, ValidationFailed, field_error
from app.core.settings import Settings
from app.db.engine import Database
from app.db.tables import application, import_batch, risk, risk_application
from app.security.principal import Principal
from app.services.meta_service import Lookups, load_lookups
from app.services.risk_service import RiskService
from app.services import audit

MAX_ROWS = 5000
MAX_BYTES = 5 * 1024 * 1024
IGNORE = ""

# target -> (label, header synonyms after normalisation)
CORE_TARGETS: dict[str, tuple[str, tuple[str, ...]]] = {
    "risk_key": ("Risk ID (updates an existing risk)", ("riskid", "id", "riskkey", "riskref", "riskreference")),
    "title": ("Title", ("title", "risktitle", "risk", "riskname", "summary", "name", "issue")),
    "applications": ("SWCI(s)", ("swci", "swcis", "application", "applications", "app", "apps", "swciid", "component")),
    "category_code": ("Category", ("category", "riskcategory", "type", "risktype")),
    "severity_code": ("Severity", ("severity", "rating", "risklevel", "level", "priority", "riskrating")),
    "risk_owner": ("Risk owner", ("riskowner", "owner", "accountableowner", "accountable")),
    "remediation_owner": ("Remediation owner", ("remediationowner", "actionowner", "assignee", "assignedto", "resolver")),
    "due_date": ("Due date", ("duedate", "due", "targetdate", "deadline", "remediationdate", "targetcompletiondate")),
    "description": ("Description", ("description", "details", "riskdescription", "detail")),
    "remediation_plan": ("Remediation plan", ("remediationplan", "plan", "action", "actions", "mitigation", "actionplan")),
    "source_ref": ("Source reference", ("source", "sourcereference", "sourceref", "reference", "origin")),
    "tags": ("Tags", ("tags", "tag", "labels")),
    "assigned_team_id": ("Team", ("team", "assignedteam", "remediationteam", "queue", "resolvergroup", "assignmentgroup")),
    "reason": ("Change reason (for updates)", ("reason", "changereason", "comment")),
}

DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d-%b-%Y", "%d %B %Y",
                "%Y/%m/%d", "%d/%m/%y", "%d-%b-%y")


def _norm(s: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _split(v: str) -> list[str]:
    return [x.strip() for x in re.split(r"[,;\n|]", v or "") if x.strip()]


def parse_date(v: str) -> str | None:
    v = (v or "").strip()
    if not v:
        return None
    v = v[:10] if re.match(r"^\d{4}-\d{2}-\d{2}[T ]", v) else v
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(v, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError("'%s' is not a date (use YYYY-MM-DD or DD/MM/YYYY)" % v)


# ── parsing ──────────────────────────────────────────────────────────────

def parse_file(filename: str, data: bytes) -> tuple[list[str], list[list[str]]]:
    if len(data) > MAX_BYTES:
        raise ValidationFailed("File is larger than 5 MB.", [field_error("file", "too large")])
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")):
        rows = _read_xlsx(data)
    elif name.endswith((".csv", ".txt", ".tsv")):
        rows = _read_csv(data, force_tab=name.endswith(".tsv"))
    else:
        raise ValidationFailed("Upload an Excel (.xlsx) or CSV file.", [field_error("file", "unsupported type")])
    rows = [r for r in rows if any(c for c in r)]
    if not rows:
        raise ValidationFailed("The file is empty.", [field_error("file", "no rows")])
    headers = [h or "Column %d" % (i + 1) for i, h in enumerate(rows[0])]
    body = [(r + [""] * len(headers))[:len(headers)] for r in rows[1:]]
    if not body:
        raise ValidationFailed("The file has a header row but no data.", [field_error("file", "no data rows")])
    if len(body) > MAX_ROWS:
        raise ValidationFailed("Imports are limited to %d rows per file." % MAX_ROWS, [field_error("file", "too many rows")])
    return headers, body


def _read_xlsx(data: bytes) -> list[list[str]]:
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise ValidationFailed("Could not read the Excel file.", [field_error("file", str(exc)[:200])])
    ws = wb["Risks"] if "Risks" in wb.sheetnames else wb.worksheets[0]
    out = [[_cell(c) for c in row] for row in ws.iter_rows(values_only=True)]
    wb.close()
    return out


def _read_csv(data: bytes, force_tab: bool = False) -> list[list[str]]:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValidationFailed("Could not decode the CSV file (use UTF-8).", [field_error("file", "encoding")])
    first = text.split("\n", 1)[0]
    if force_tab or "\t" in first:
        # Cells pasted from Excel are tab separated; commas inside cells are data.
        dialect = csv.excel_tab
    else:
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;|")
        except csv.Error:
            dialect = csv.excel
    return [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), dialect)]


# ── mapping ──────────────────────────────────────────────────────────────

def targets(lk: Lookups) -> list[dict]:
    out = [{"key": k, "label": v[0], "required": k in ("title", "applications", "category_code", "severity_code")}
           for k, v in CORE_TARGETS.items()]
    for f in lk.fields_for("risk"):
        if f.active:
            out.append({"key": "attr." + f.field_key, "label": f.label, "required": False, "custom": True})
    return out


def suggest_mapping(headers: list[str], lk: Lookups) -> dict[str, str]:
    syn: dict[str, str] = {}
    for key, (label, alts) in CORE_TARGETS.items():
        syn[_norm(label)] = key
        for a in alts:
            syn.setdefault(a, key)
    for f in lk.fields_for("risk"):
        if f.active:
            syn[_norm(f.field_key)] = "attr." + f.field_key
            syn[_norm(f.label)] = "attr." + f.field_key
    used: set[str] = set()
    mapping = {}
    for h in headers:
        t = syn.get(_norm(h), IGNORE)
        if t and t in used:
            t = IGNORE
        if t:
            used.add(t)
        mapping[h] = t
    return mapping


# ── evaluation ───────────────────────────────────────────────────────────

class ImportService:
    def __init__(self, db: Database, settings: Settings, risks: RiskService):
        self.db = db
        self.settings = settings
        self.risks = risks

    def parse(self, p: Principal, filename: str, data: bytes) -> dict:
        p.require("risk.create")
        headers, rows = parse_file(filename, data)
        with self.db.read() as conn:
            lk = load_lookups(conn)
        mapping = suggest_mapping(headers, lk)
        result = self.validate(p, {"filename": filename, "headers": headers, "rows": rows, "mapping": mapping})
        result.update(headers=headers, rows=rows, mapping=mapping, targets=targets(lk), filename=filename)
        return result

    def validate(self, p: Principal, body: dict) -> dict:
        p.require("risk.create")
        with self.db.engine.connect() as conn:
            trans = conn.begin()
            try:
                return self._evaluate(conn, p, body, commit=False)
            finally:
                trans.rollback()

    def commit(self, p: Principal, body: dict) -> dict:
        p.require("risk.create")
        with self.db.begin() as conn:
            res = self._evaluate(conn, p, body, commit=True)
            if res.get("mapping_error"):
                raise ValidationFailed(res["mapping_error"], [field_error("mapping", res["mapping_error"])])
            s = res["summary"]
            errors = [{"row": r["row"], **e} for r in res["results"] if r["action"] == "error" for e in r["errors"]][:500]
            batch_id = conn.execute(insert(import_batch).values(
                filename=(body.get("filename") or "upload")[:260], created_at=utcnow(), created_by=p.user_id,
                duplicate_mode=body.get("duplicate_mode") or "skip", total_rows=s["total"],
                created_count=s["create"], updated_count=s["update"],
                skipped_count=s["duplicate"] + s["unchanged"], failed_count=s["error"],
                mapping=json.dumps(body.get("mapping") or {}), errors=json.dumps(errors) if errors else None,
            )).inserted_primary_key[0]
            res["batch_id"] = batch_id
            audit.write(conn, actor=p.user_id, entity_type="import", entity_id=batch_id, action="imported",
                        changes=[{"field": "file", "old": None, "new": body.get("filename")},
                                 {"field": "created", "old": None, "new": s["create"]},
                                 {"field": "updated", "old": None, "new": s["update"]},
                                 {"field": "skipped", "old": None, "new": s["duplicate"] + s["unchanged"]},
                                 {"field": "failed", "old": None, "new": s["error"]}])
            return res

    def history(self, p: Principal, limit: int = 20) -> list[dict]:
        with self.db.read() as conn:
            q = select(import_batch).order_by(import_batch.c.created_at.desc(), import_batch.c.id.desc()).limit(limit)
            if not p.sees_all_risks:
                q = q.where(import_batch.c.created_by == p.user_id)
            out = []
            for r in conn.execute(q).mappings():
                out.append({"id": r["id"], "filename": r["filename"], "created_at": r["created_at"].isoformat() + "Z",
                            "created_by": r["created_by"], "duplicate_mode": r["duplicate_mode"],
                            "total": r["total_rows"], "created": r["created_count"], "updated": r["updated_count"],
                            "skipped": r["skipped_count"], "failed": r["failed_count"],
                            "errors": json.loads(r["errors"]) if r["errors"] else []})
            return out

    # ── core ─────────────────────────────────────────────────────────

    def _evaluate(self, conn, p: Principal, body: dict, *, commit: bool) -> dict:
        headers: list[str] = body.get("headers") or []
        rows: list[list[str]] = body.get("rows") or []
        mapping: dict[str, str] = body.get("mapping") or {}
        dup_mode = body.get("duplicate_mode") or "skip"
        filename = body.get("filename") or "upload"
        if dup_mode not in ("skip", "update"):
            raise ValidationFailed("Unknown duplicate handling.", [field_error("duplicate_mode", "skip or update")])
        if len(rows) > MAX_ROWS:
            raise ValidationFailed("Imports are limited to %d rows." % MAX_ROWS, [field_error("rows", "too many")])
        lk = load_lookups(conn)
        valid_targets = {t["key"] for t in targets(lk)}
        col: dict[str, int] = {}
        for i, h in enumerate(headers):
            t = mapping.get(h) or IGNORE
            if t and t not in valid_targets:
                raise ValidationFailed("Unknown target '%s'." % t, [field_error("mapping", h)])
            if t:
                if t in col:
                    raise ValidationFailed("Two columns are mapped to the same field.", [field_error("mapping", t)])
                col[t] = i
        has_key = "risk_key" in col
        if not has_key:
            missing = [CORE_TARGETS[k][0] for k in ("title", "applications", "category_code", "severity_code") if k not in col]
            if missing:
                # Recoverable: return so the UI shows the mapping panel with
                # what still needs mapping, instead of a dead-end error.
                return {"summary": {"total": len(rows), "create": 0, "update": 0, "duplicate": 0,
                                    "unchanged": 0, "error": 0},
                        "results": [], "committed": False,
                        "mapping_error": "Map the required columns: %s." % ", ".join(missing)}

        res = _Resolver(conn, lk)
        seen: dict[tuple[str, str], int] = {}
        out_rows, summary = [], {"total": len(rows), "create": 0, "update": 0, "duplicate": 0, "unchanged": 0, "error": 0}
        default_reason = "Bulk import: %s" % filename[:200]

        for idx, raw in enumerate(rows):
            rownum = idx + 2  # spreadsheet row (header is row 1)
            get = lambda k: (raw[col[k]] if k in col and col[k] < len(raw) else "").strip()  # noqa: E731
            item: dict[str, Any] = {"row": rownum, "action": "error", "errors": [], "title": get("title"),
                                    "swci": get("applications"), "risk_id": None, "risk_key": get("risk_key") or None}
            try:
                payload, perrs = res.payload(get, col, creating=not get("risk_key"))
                item["errors"] += perrs
                target_id = None
                if get("risk_key"):
                    target_id = res.risk_id_by_key(get("risk_key"))
                    if not target_id:
                        item["errors"].append(field_error("risk_key", "Unknown Risk ID '%s'" % get("risk_key")))
                if item["errors"]:
                    raise _RowError()

                dup_of = None
                if not target_id:
                    k = (_norm(payload.get("title")), (payload.get("_swcis") or [""])[0].lower())
                    if k in seen:
                        dup_of = ("file", seen[k])
                    else:
                        existing = res.existing_duplicate(payload)
                        if existing:
                            dup_of = ("db", existing)
                    seen.setdefault(k, rownum)
                payload.pop("_swcis", None)

                if dup_of and (dup_of[0] == "file" or dup_mode == "skip"):
                    item["action"] = "duplicate"
                    item["duplicate_of"] = ("row %d" % dup_of[1]) if dup_of[0] == "file" else dup_of[1]["risk_key"]
                    if dup_of[0] == "db":
                        item["risk_id"] = dup_of[1]["id"]
                elif dup_of:  # update the existing risk with the row's values
                    target_id = dup_of[1]["id"]

                if item["action"] != "duplicate":
                    if target_id:
                        if not p.can("risk.update"):
                            raise ValidationFailed("No permission", [field_error("risk_key", "You can't update risks")])
                        upd = {k: v for k, v in payload.items() if v not in (None, "", [], {})}
                        if "attributes" in upd:
                            upd["attributes"] = {k: v for k, v in upd["attributes"].items() if v not in (None, "", [])}
                        cur = res.current(target_id)
                        upd["version"] = cur["version"]
                        upd.setdefault("reason", default_reason)
                        changes = self.risks.update_on(conn, lk, p, target_id, upd, dry_run=not commit)
                        item["risk_id"] = target_id
                        item["risk_key"] = cur["risk_key"]
                        item["action"] = "update" if changes else "unchanged"
                        item["changes"] = [c["field"] for c in changes]
                    else:
                        payload.pop("reason", None)
                        rid = self.risks.create_on(conn, lk, p, payload, dry_run=not commit)
                        item["action"] = "create"
                        if rid:
                            item["risk_id"] = rid
                            item["risk_key"] = "RSK-%05d" % rid
            except _RowError:
                item["action"] = "error"
            except LegoError as exc:
                item["action"] = "error"
                det = exc.details if isinstance(exc.details, list) else [field_error("row", exc.message)]
                item["errors"] += [d for d in det if isinstance(d, dict)] or [field_error("row", exc.message)]
            summary[item["action"]] += 1
            out_rows.append(item)
        return {"summary": summary, "results": out_rows, "committed": commit}


class _RowError(Exception):
    pass


class _Resolver:
    """Turns spreadsheet text into API payload values (codes, ids, typed attributes)."""

    def __init__(self, conn, lk: Lookups):
        self.conn = conn
        self.lk = lk
        self.cat = self._index(lk.categories)
        self.sev = self._index(lk.severities)
        self.tags = {}
        for t in lk.tags:
            self.tags[_norm(t["code"])] = t["code"]
            self.tags[_norm(t["label"])] = t["code"]
        self.apps = {r[1].lower(): r[0] for r in conn.execute(select(application.c.id, application.c.swci))}
        self.app_swci = {v: k for k, v in self.apps.items()}

    @staticmethod
    def _index(rows):
        d = {}
        for r in rows:
            d[_norm(r["code"])] = r["code"]
            d[_norm(r["label"])] = r["code"]
        return d

    def payload(self, get, col, *, creating: bool) -> tuple[dict, list]:
        errs, p = [], {}
        for k in ("title", "description", "risk_owner", "remediation_owner", "remediation_plan", "source_ref", "reason"):
            if k in col:
                p[k] = get(k)
        if "category_code" in col and get("category_code"):
            code = self.cat.get(_norm(get("category_code")))
            if not code:
                errs.append(field_error("category_code", "Unknown category '%s'" % get("category_code")))
            p["category_code"] = code
        if "severity_code" in col and get("severity_code"):
            code = self.sev.get(_norm(get("severity_code")))
            if not code:
                errs.append(field_error("severity_code", "Unknown severity '%s'" % get("severity_code")))
            p["severity_code"] = code
        if "due_date" in col and get("due_date"):
            try:
                p["due_date"] = parse_date(get("due_date"))
            except ValueError as exc:
                errs.append(field_error("due_date", str(exc)))
        if "applications" in col and get("applications"):
            ids, swcis = [], []
            for s in _split(get("applications")):
                aid = self.apps.get(s.lower())
                if aid is None:
                    errs.append(field_error("application_ids", "Unknown SWCI '%s'" % s))
                elif aid not in ids:
                    ids.append(aid)
                    swcis.append(s)
            p["application_ids"] = ids
            p["_swcis"] = swcis
        if "assigned_team_id" in col and get("assigned_team_id"):
            want = _norm(get("assigned_team_id"))
            t = next((t for t in self.lk.teams if t["active"] and want in (_norm(t["code"]), _norm(t["name"]))), None)
            if not t:
                errs.append(field_error("assigned_team_id", "Unknown team '%s'" % get("assigned_team_id")))
            else:
                p["assigned_team_id"] = t["id"]
        if "tags" in col and get("tags"):
            codes = []
            for t in _split(get("tags")):
                c = self.tags.get(_norm(t))
                if not c:
                    errs.append(field_error("tags", "Unknown tag '%s'" % t))
                elif c not in codes:
                    codes.append(c)
            p["tags"] = codes
        attrs = {}
        for key in col:
            if key.startswith("attr."):
                v = get(key)
                if v != "":
                    fd = self.lk.field("risk", key[5:])
                    if fd and fd.data_type == "multiselect":
                        attrs[key[5:]] = self._options(fd, _split(v), errs)
                    elif fd and fd.data_type == "dropdown":
                        found = self._options(fd, [v], errs)
                        attrs[key[5:]] = found[0] if found else v
                    elif fd and fd.data_type == "date":
                        try:
                            attrs[key[5:]] = parse_date(v)
                        except ValueError as exc:
                            errs.append(field_error(key.replace("attr.", "attributes."), str(exc)))
                    else:
                        attrs[key[5:]] = v
        if attrs:
            p["attributes"] = attrs
        if creating:
            for k in ("description", "risk_owner", "remediation_owner", "remediation_plan", "source_ref"):
                if p.get(k) == "":
                    p.pop(k)
        return p, errs

    @staticmethod
    def _options(fd, values, errs) -> list[str]:
        """Accept option values or labels, case-insensitively."""
        idx = {}
        for o in fd.options or []:
            idx[_norm(o.get("value"))] = o.get("value")
            idx[_norm(o.get("label"))] = o.get("value")
        out = []
        for v in values:
            m = idx.get(_norm(v))
            if m is None:
                errs.append(field_error("attributes." + fd.field_key, "%s: '%s' is not an option" % (fd.label, v)))
            else:
                out.append(m)
        return out

    def risk_id_by_key(self, key: str) -> int | None:
        r = self.conn.execute(select(risk.c.id).where(func.upper(risk.c.risk_key) == key.strip().upper())).first()
        return r[0] if r else None

    def current(self, rid: int) -> dict:
        return dict(self.conn.execute(select(risk.c.version, risk.c.risk_key).where(risk.c.id == rid)).mappings().one())

    def existing_duplicate(self, payload: dict) -> dict | None:
        """Same title (case-insensitive) on the same primary SWCI."""
        title = (payload.get("title") or "").strip()
        apps = payload.get("application_ids") or []
        if not title or not apps:
            return None
        r = self.conn.execute(
            select(risk.c.id, risk.c.risk_key)
            .select_from(risk.join(risk_application, risk_application.c.risk_id == risk.c.id))
            .where(func.lower(risk.c.title) == title.lower(), risk_application.c.application_id == apps[0])
            .limit(1)).mappings().first()
        return dict(r) if r else None


# ── template ─────────────────────────────────────────────────────────────

def build_template(lk: Lookups, swcis: list[str]) -> bytes:
    """An .xlsx with the right headers, dropdowns for lookups, and a guide."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws = wb.active
    ws.title = "Risks"
    lists = wb.create_sheet("Lists")
    guide = wb.create_sheet("How to")

    cols = [("Title", True), ("SWCI", True), ("Category", True), ("Severity", True), ("Risk owner", False),
            ("Remediation owner", False), ("Due date", False), ("Description", False), ("Remediation plan", False),
            ("Source", False), ("Tags", False)]
    custom = [f for f in lk.fields_for("risk") if f.active]
    cols += [(f.label, f.required) for f in custom]
    red = PatternFill("solid", fgColor="E60000")
    grey = PatternFill("solid", fgColor="4D4D4D")
    for i, (name, req) in enumerate(cols, start=1):
        c = ws.cell(row=1, column=i, value=name)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = red if req else grey
        c.alignment = Alignment(vertical="center")
        ws.column_dimensions[c.column_letter].width = 34 if name in ("Title", "Description", "Remediation plan") else 18
    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 22

    def add_list(col_idx: int, title: str, values: list[str]):
        lists.cell(row=1, column=col_idx, value=title).font = Font(bold=True)
        for r, v in enumerate(values, start=2):
            lists.cell(row=r, column=col_idx, value=v)
        letter = lists.cell(row=1, column=col_idx).column_letter
        return "=Lists!$%s$2:$%s$%d" % (letter, letter, max(2, len(values) + 1))

    refs = {
        "Category": add_list(1, "Category", [c["label"] for c in lk.categories if c["active"]]),
        "Severity": add_list(2, "Severity", [s["label"] for s in lk.severities if s["active"]]),
        "SWCI": add_list(3, "SWCI", swcis),
    }
    add_list(4, "Tags (comma separate several)", [t["label"] for t in lk.tags if t["active"]])
    n = 5
    for f in custom:
        if f.data_type in ("dropdown", "boolean"):
            vals = [o.get("label") or o.get("value") for o in f.options] if f.data_type == "dropdown" else ["Yes", "No"]
            refs[f.label] = add_list(n, f.label, vals)
            n += 1
    for i, (name, _) in enumerate(cols, start=1):
        if name in refs:
            dv = DataValidation(type="list", formula1=refs[name], allow_blank=True, showErrorMessage=False)
            ws.add_data_validation(dv)
            letter = ws.cell(row=1, column=i).column_letter
            dv.add("%s2:%s%d" % (letter, letter, MAX_ROWS + 1))

    lines = [
        "How to fill this template",
        "",
        "• One risk per row on the 'Risks' sheet. Red headers are required.",
        "• SWCI: one or more SWCI codes, comma separated — the first is the primary application.",
        "• Category / Severity: pick from the dropdown (codes also work).",
        "• Due date: YYYY-MM-DD or DD/MM/YYYY. Leave empty to use the severity's target SLA.",
        "• Tags: comma separated (see the Lists sheet).",
        "• To UPDATE existing risks, add a 'Risk ID' column (e.g. RSK-00012). Blank cells are left unchanged.",
        "• Rows matching an existing risk (same title on the same primary SWCI) are flagged as duplicates.",
        "• Upload in Lego → Risk Explorer → Import. You'll see a full preview before anything is saved.",
    ]
    for r, line in enumerate(lines, start=1):
        guide.cell(row=r, column=1, value=line).font = Font(bold=(r == 1), size=13 if r == 1 else 11)
    guide.column_dimensions["A"].width = 110
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def app_swcis(db: Database) -> list[str]:
    with db.read() as conn:
        return [r[0] for r in conn.execute(select(application.c.swci).order_by(application.c.swci))]
