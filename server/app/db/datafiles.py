"""data/: one CSV file per table, to carry a configuration and sample data to another environment.

    data/config   lists, statuses, templates, roles: for every environment
    data/sample   people, streams, SWCIs, initiatives and work: to try Lego out

Never exported: the audit log, emails, connection details, sign-ins and anybody's saved views.
Loading checks every value first, then writes everything in one transaction or nothing.
"""
from __future__ import annotations

import base64
import binascii
import csv
import io
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from sqlalchemy.exc import DBAPIError
from sqlalchemy import (BigInteger, Boolean, Date, DateTime, Integer, LargeBinary, String, func, insert, select)

from app.core.context import today, utcnow
from app.db.engine import Database
from app.db.tables import metadata

ROOT = Path(__file__).resolve().parents[3] / "data"
CONFIG = ("app_setting", "category", "severity", "status", "status_transition", "tag", "field_definition", "value_list", "value_list_item",
          "role_permission", "notification_setting", "notification_rule", "report_template", "schema_template")
SAMPLE = ("app_user", "team", "team_member", "crew", "crew_member", "application", "application_access", "swci_lead", "initiative", "initiative_owner", "initiative_schema",
          "initiative_item", "work_priority", "work_update", "swci_score", "swci_score_note", "inbox_item", "email_group", "email_group_member",
          "report_schedule", "risk", "risk_application", "risk_tag", "risk_initiative", "risk_comment", "risk_evidence", "risk_evidence_file",
          "risk_follow", "risk_approval")
SETS = {"config": CONFIG, "sample": SAMPLE}
# Belong to one environment or one person: left out of the files.
BLANK = {"notification_setting": ("smtp_host", "smtp_user", "smtp_password", "teams_webhook_url"), "app_user": ("last_seen_at", "password_hash", "password_set_at", "locked_until"),
         "report_schedule": ("last_run_at", "last_status"), "risk_evidence": ("storage_key",)}
# Whatever the file says: a loaded environment sends nothing until somebody turns it on.
OFF = {"notification_setting": {"enabled": False, "email_enabled": False, "teams_enabled": False, "base_url": ""}, "report_schedule": {"enabled": False}}
EMPTY = "''"            # an empty text, where nothing at all (an empty cell) means something else
MAX_SHOWN = 40
MANIFEST = "manifest.json"


class DataError(Exception):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("\n".join(problems[:MAX_SHOWN] + (["... and %d more" % (len(problems) - MAX_SHOWN)] if len(problems) > MAX_SHOWN else [])))


def _tables(names) -> list:
    """In the order they can be written: what others refer to comes first."""
    return [t for t in metadata.sorted_tables if t.name in names]


# ── export ────────────────────────────────────────────────────────────────

def _cell(v, col) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (bytes, memoryview)):
        return base64.b64encode(bytes(v)).decode()
    if v == "" and col.nullable:
        return EMPTY
    return str(v)


def export(db: Database, root: Path = ROOT, sets=("config", "sample")) -> dict[str, int]:
    from app.services.config_service import LOCAL
    files, n = {}, {}
    with db.read() as conn:
        rows = {t.name: [dict(r) for r in conn.execute(select(t).order_by(*t.primary_key.columns)).mappings()]
                for s in sets for t in _tables(SETS[s])}
    if "app_user" in rows:      # the development sign-in: an admin anybody could claim elsewhere
        rows["app_user"] = [r for r in rows["app_user"] if r["user_id"].lower() != "dev.admin"]
    if "app_setting" in rows:
        rows["app_setting"] = [r for r in rows["app_setting"] if not r["key"].startswith(LOCAL)]
    for t in _tables(rows):
        for fk in t.foreign_keys:       # rows that point at nothing can't be loaded anywhere
            if fk.column.table.name in rows:
                have = {r[fk.column.name] for r in rows[fk.column.table.name]}
                rows[t.name] = [r for r in rows[t.name] if r[fk.parent.name] is None or r[fk.parent.name] in have]
        for r in rows[t.name]:
            r.update({k: None for k in BLANK.get(t.name, ())}, **OFF.get(t.name, {}))
        if "app_user" in rows and t.name in ("swci_lead", "team_member", "initiative_owner", "application_access", "email_group_member", "inbox_item", "risk_follow"):
            people = {r["user_id"].lower() for r in rows["app_user"]}
            rows[t.name] = [r for r in rows[t.name] if not r["user_id"] or r["user_id"].lower() in people]
        if t.name == "app_user":
            for r in rows[t.name]:
                r.pop("id")             # nothing refers to it; the new database gives its own
    for s in sets:
        for t in _tables(SETS[s]):
            cols = [c for c in t.columns if not (t.name == "app_user" and c.name == "id") and c.name not in BLANK.get(t.name, ())]
            out = io.StringIO()
            w = csv.writer(out, lineterminator="\n")
            w.writerow([c.name for c in cols])
            for r in rows[t.name]:
                w.writerow([_cell(r[c.name], c) for c in cols])
            files[Path(s) / (t.name + ".csv")] = out.getvalue()
            n[t.name] = len(rows[t.name])
        files[Path(s) / MANIFEST] = json.dumps({"as_of": today().isoformat(), "note": "The day these dates are relative to. data load --sample moves them forward by whole weeks."}, indent=2) + "\n"
    for f, body in files.items():
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        # With a byte order mark, or Excel reads names like Müller wrongly.
        (root / f).write_text(body, encoding="utf-8" if f.suffix == ".json" else "utf-8-sig", newline="\n")
    return n


# ── load ──────────────────────────────────────────────────────────────────

YES, NO = {"yes", "true", "1", "y"}, {"no", "false", "0", "n"}


def _value(raw: str, col):
    """The cell as Python, or ValueError saying what is wrong."""
    t = col.type
    if raw == EMPTY:
        return ""
    if isinstance(t, Boolean):
        if raw.lower() in YES | NO:
            return raw.lower() in YES
        raise ValueError("'%s' should be yes or no" % raw)
    if isinstance(t, (Integer, BigInteger)):
        if not re.fullmatch(r"-?\d{1,18}", raw) or (not isinstance(t, BigInteger) and abs(int(raw)) > 2147483647):
            raise ValueError("'%s' is not a whole number" % raw)
        return int(raw)
    try:
        if isinstance(t, DateTime):
            v = datetime.fromisoformat(raw.replace("Z", ""))
            return v.replace(tzinfo=None)
        if isinstance(t, Date):
            return date.fromisoformat(raw)
    except ValueError:
        raise ValueError("'%s' is not a date like 2026-12-31 (Excel may have changed it: save the column as text)" % raw) from None
    if isinstance(t, LargeBinary):
        try:
            return base64.b64decode(raw, validate=True)
        except binascii.Error:
            raise ValueError("is not base64") from None
    if isinstance(t, String) and t.length and len(raw) > t.length:
        raise ValueError("is %d characters long, at most %d fit" % (len(raw), t.length))
    return raw


def _read(root: Path, sets, problems: list[str]) -> dict[str, list[tuple[int, dict]]]:
    csv.field_size_limit(64 * 1024 * 1024)
    out: dict[str, list[tuple[int, dict]]] = {}
    now = utcnow()
    auto = {"created_at": now, "updated_at": now, "added_at": now, "created_by": "system:data", "updated_by": "system:data", "added_by": "system:data"}
    for s in sets:
        if not (root / s).is_dir():
            problems.append("%s is missing." % (root / s))
            continue
        for f in sorted((root / s).glob("*.csv")):
            if f.stem not in SETS[s]:
                problems.append("%s/%s: not a table of this folder." % (s, f.name))
        for t in _tables(SETS[s]):
            f = root / s / (t.name + ".csv")
            out[t.name] = []
            if not f.is_file():
                continue
            try:
                text = f.read_bytes().decode("utf-8-sig")
            except UnicodeDecodeError:
                problems.append("%s/%s: not saved as UTF-8 (in Excel: CSV UTF-8)." % (s, f.name))
                continue
            rd = csv.reader(io.StringIO(text, newline=""), strict=True)
            try:
                head = [h.strip() for h in next(rd, [])]
                bad = [h for h in head if h not in t.columns] + sorted({h for h in head if head.count(h) > 1})
                if bad:
                    problems.append("%s/%s: unknown or repeated column %s." % (s, f.name, ", ".join(bad)))
                    continue
                for cells in rd:
                    if not any(c.strip() for c in cells):
                        continue
                    at = "%s/%s line %d" % (s, f.name, rd.line_num)
                    if len(cells) != len(head):
                        problems.append("%s: %d cells, but %d columns (is a comma inside a text without quotes?)." % (at, len(cells), len(head)))
                        continue
                    r = {}
                    for h, raw in zip(head, cells):
                        col = t.columns[h]
                        if raw == "":
                            continue
                        try:
                            r[h] = _value(raw if isinstance(col.type, String) else raw.strip(), col)
                        except ValueError as e:
                            problems.append("%s, %s %s." % (at, h, e))
                            r[h] = None
                    for c in t.columns:
                        if c.name in r:
                            continue
                        if c.nullable:
                            r[c.name] = None
                        elif c.name in auto:
                            r[c.name] = auto[c.name]
                        elif c.server_default is not None:
                            d = str(getattr(c.server_default.arg, "text", c.server_default.arg))
                            r[c.name] = _value(d, c) if d != "" else ""
                        elif t.name == "app_user" and c.name == "id":
                            continue
                        elif c.primary_key and c.autoincrement is True:
                            r[c.name] = None            # numbered below
                        else:
                            problems.append("%s: %s is required." % (at, c.name))
                            r[c.name] = None
                    r.update({k: None for k in BLANK.get(t.name, ())}, **OFF.get(t.name, {}))
                    if t.name == "app_user":
                        r.pop("id", None)
                        r["user_id"] = (r.get("user_id") or "").strip().lower()
                        if r["user_id"] == "dev.admin":
                            problems.append("%s: dev.admin is the development sign-in and can't be loaded. Use manage.py add-admin." % at)
                    for c in t.columns:
                        # Text that holds JSON has to stay readable: one bad cell would break a screen.
                        if isinstance(r.get(c.name), str) and c.name in JSONS.get(t.name, ()):
                            try:
                                json.loads(r[c.name])
                            except ValueError:
                                problems.append("%s, %s is not valid JSON." % (at, c.name))
                    out[t.name].append((rd.line_num, r))
            except csv.Error as e:
                problems.append("%s/%s line %d: %s." % (s, f.name, rd.line_num, e))
            pk = [c for c in t.primary_key.columns]
            if len(pk) == 1 and pk[0].autoincrement is True and t.name != "app_user":
                top = max([r[pk[0].name] or 0 for _, r in out[t.name]], default=0)
                for _, r in out[t.name]:
                    if r[pk[0].name] is None:
                        top += 1
                        r[pk[0].name] = top
    return out


JSONS = {"app_setting": ("value",), "application": ("attributes",), "initiative_item": ("attributes",), "initiative_schema": ("columns",),
         "schema_template": ("columns",), "risk": ("attributes",), "report_template": ("definition",), "swci_score": ("detail",),
         "field_definition": ("default_value", "validation", "options", "categories"),
         "notification_rule": ("channels", "recipients", "also_notify", "email_groups", "severities", "categories"), "report_schedule": ("email_groups", "crews", "audiences", "streams", "days", "hours")}


def _key(v):
    return v.lower() if isinstance(v, str) else v       # SQL Server compares text this way


def _check(conn, data, problems: list[str]) -> None:
    where = {n: s for s in SETS for n in SETS[s]}
    for name, rows in data.items():
        t = metadata.tables[name]
        uniq = [[c.name for c in t.primary_key.columns]] if name != "app_user" else [["user_id"]]
        uniq += [[c.name for c in u.columns] for u in t.constraints if u.__class__.__name__ == "UniqueConstraint"]
        uniq += [[c.name for c in i.columns] for i in t.indexes if i.unique and i.dialect_options["mssql"]["where"] is None]
        uniq += [[c.name] for c in t.columns if c.unique]
        for cols in {tuple(u) for u in uniq}:
            seen: dict[tuple, int] = {}
            for line, r in rows:
                k = tuple(_key(r.get(c)) for c in cols)
                if None not in k and k in seen:
                    problems.append("%s/%s.csv line %d: the same %s as line %d." % (where[name], name, line, " + ".join(cols), seen[k]))
                seen.setdefault(k, line)
        for fk in t.foreign_keys:
            to = fk.column.table
            have = {_key(r[fk.column.name]) for _, r in data.get(to.name, [])} | {_key(x[0]) for x in conn.execute(select(fk.column))}
            for line, r in rows:
                v = r.get(fk.parent.name)
                if v is not None and _key(v) not in have:
                    problems.append("%s/%s.csv line %d: %s %s is not in %s." % (where[name], name, line, fk.parent.name, v, to.name))
    # Not linked in the database, but just as broken if it points at nothing.
    for name, col, to, tcol in (("application", "stream_id", "team", "id"), ("initiative", "stream_id", "team", "id"), ("initiative_item", "application_id", "application", "id"),
                                ("initiative_item", "initiative_id", "initiative", "id"), ("work_priority", "application_id", "application", "id"),
                                ("work_update", "priority_id", "work_priority", "id"), ("swci_lead", "application_id", "application", "id"),
                                ("swci_lead", "user_id", "app_user", "user_id"), ("team_member", "user_id", "app_user", "user_id"),
                                ("initiative_owner", "user_id", "app_user", "user_id"), ("work_priority", "assignee", "app_user", "user_id"),
                                ("swci_score", "application_id", "application", "id")):
        if to not in data or any(fk.parent.name == col for fk in metadata.tables[name].foreign_keys):
            continue
        have = {_key(r[tcol]) for _, r in data[to]}
        for line, r in data.get(name, []):
            if r.get(col) is not None and _key(r[col]) not in have:
                problems.append("sample/%s.csv line %d: %s %s is not in %s.csv." % (name, line, col, r[col], to))
    if "work_priority" in data:
        have = {r["id"] for _, r in data.get("initiative_item", [])}
        for line, r in data["work_priority"]:
            if r["kind"] == "item" and r["ref_id"] not in have:
                problems.append("sample/work_priority.csv line %d: ref_id %s is not in initiative_item.csv." % (line, r["ref_id"]))
    from app.services.config_service import KEYS
    for line, r in data.get("app_setting", []):
        try:
            ok = KEYS[r["key"]](json.loads(r["value"]))
        except (KeyError, ValueError, TypeError):
            ok = False
        if not ok:
            problems.append("config/app_setting.csv line %d: not a setting, or not a value it can have." % line)


ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _later(v, d: timedelta):
    if isinstance(v, (datetime, date)):
        return v + d
    if isinstance(v, str) and ISO_DAY.fullmatch(v):
        try:
            return (date.fromisoformat(v) + d).isoformat()
        except ValueError:
            return v
    if isinstance(v, dict):
        return {k: _later(x, d) for k, x in v.items()}
    return [_later(x, d) for x in v] if isinstance(v, list) else v


def _shift(data, d: timedelta) -> None:
    for name in SAMPLE:
        for _, r in data.get(name, []):
            for c, v in r.items():
                if isinstance(v, (datetime, date)):
                    r[c] = v + d
                elif c == "attributes" and isinstance(v, str):
                    r[c] = json.dumps(_later(json.loads(v), d))
    # Scores belong to fixed quarters; they are worked out again from the moved work.
    data["swci_score"], data["swci_score_note"] = [], []


def load(db: Database, root: Path = ROOT, sample: bool = False, shift: bool = True, check_only: bool = False) -> dict:
    """Config when there is none yet, and with sample=True the sample data too. Returns what was written."""
    from app.services import audit
    from app.services.meta_service import invalidate_lookups
    problems: list[str] = []
    with db.read() as conn:
        filled = {n for n in CONFIG + SAMPLE if n != "app_user" and conn.execute(select(func.count()).select_from(metadata.tables[n])).scalar()}
    sets = ([] if filled & set(CONFIG) - {"app_setting"} else ["config"]) + (["sample"] if sample else [])
    if not sets:
        raise DataError(["This database already has a configuration. Nothing was loaded."])
    if sample and filled & set(SAMPLE):
        raise DataError(["This database already has data (%s...). Sample data only goes into an empty one." % sorted(filled & set(SAMPLE))[0]])
    data = _read(root, sets, problems)
    if "config" in sets and not data.get("status") and not problems:
        problems.append("config/status.csv is empty; Lego can't work without it.")
    if problems:
        raise DataError(problems)
    weeks = 0
    if sample and shift and (root / "sample" / MANIFEST).is_file():
        try:
            as_of = date.fromisoformat(json.loads((root / "sample" / MANIFEST).read_text(encoding="utf-8"))["as_of"])
        except (ValueError, KeyError, TypeError):
            raise DataError(["sample/%s: as_of should be a date like 2026-12-31." % MANIFEST]) from None
        weeks = max(0, (today() - as_of).days // 7)
    with db.begin() as conn:
        _check(conn, data, problems)
        if problems:
            raise DataError(problems)
        if weeks:
            _shift(data, timedelta(weeks=weeks))
        n = {k: len(v) for k, v in data.items() if v}
        if check_only:
            return {"rows": n, "weeks": weeks, "sets": sets}
        if "app_setting" in filled:
            data.pop("app_setting", None)
        people = {u.lower() for u, in conn.execute(select(metadata.tables["app_user"].c.user_id))}
        for t in _tables(data):
            rows = [r for _, r in data[t.name] if t.name != "app_user" or r["user_id"] not in people]
            if rows:
                try:
                    conn.execute(insert(t), rows)
                except DBAPIError as e:         # a rule only the database knows; the transaction is undone
                    raise DataError(["%s.csv: %s" % (t.name, str(e.orig)[:400])]) from None
        audit.write(conn, actor="system:data", entity_type="settings", entity_id="data", action="loaded", changes=[
            {"field": k, "old": 0, "new": v} for k, v in n.items()], reason=" + ".join(sets) + (", dates moved %d weeks" % weeks if weeks else ""))
        from app.services.meta_service import _load_lookups_db
        from app.services.search_index import reindex_all
        reindex_all(conn, _load_lookups_db(conn))
    invalidate_lookups()
    return {"rows": n, "weeks": weeks, "sets": sets}
