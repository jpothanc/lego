"""Resync an initiative with a fresh extract from the source system.

The rows are matched by the initiative's identifying columns (one, or several together). Every row of the
extract is one of:

    new         not in Lego yet: added (as done if the source already shows it closed)
    closed      the source shows it closed but Lego doesn't: the row is done; SWCI work waiting for the external
                check is finished, any other open work is taken back from the SWCI leads (they are told)
    reopened    the source still shows it open but Lego has it done, or the SWCI lead reported it done: the report
                goes back to the SWCI lead as in progress, a done row without open work is not prioritised again
    changed     other values differ (columns, SWCI, owner, due date): updated
    unchanged   nothing to do
    error       can't be used; the rest still can

Lego rows the extract doesn't have are listed as "missing": kept, or closed like the source closed them.

Preview and apply run the same code; apply writes everything in one transaction or nothing.
"""
from __future__ import annotations

import json
import re
from datetime import date

from sqlalchemy import and_, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from app.core.context import utcnow
from app.core.errors import Conflict, Forbidden, ValidationFailed, field_error
from app.db.tables import audit_event, initiative, initiative_item, initiative_owner, initiative_schema, swci_lead, work_priority as wp, work_update
from app.security.principal import Principal
from app.services import audit
from app.services.explorer import REPORTED, latest_work, stage_of
from app.services.import_service import MAX_ROWS, _norm, parse_date
from app.services.inbox import notify
from app.services.initiative_data import (BUILTINS, MAX_KEYS, NEED_SWCI, InitiativeData, _clean_attrs, _coerce, _defs, _key_value,
                                          _Resolver, can_edit, key_cols)

KINDS = ("new", "closed", "reopened", "changed", "unchanged", "recent", "missing", "error")
OUTCOMES = ("open", "closed", "ignore")      # what a source status word means; ignore = never closes or reopens
BIG_SHARE, BIG_MISSING, BIG_MIN = 0.3, 0.5, 10   # a resync that would close/reopen more than this asks to be confirmed
# Source values that mean finished. Anything else is still open; the preview lets you flip a value either way.
CLOSED_WORDS = re.compile(r"^(done|closed?|complete[d]?|finish(ed)?|resolved|fixed|remediated|mitigated|retired|decommissioned|"
                          r"migrated|cancell?ed|withdrawn|rejected|accepted|riskaccepted|notapplicable|na|n/a|exempt(ed)?|"
                          r"falsepositive|compliant|passed|verified|obsolete|removed|deleted|inactive)$")
SOURCE = "source_status"
STATUS_HEAD = re.compile(r"^(status|state|sourcestatus|externalstatus|extstatus|progress|lifecycle|stage)$")
TARGETS = ("application", "owner", "due_date", SOURCE)
REASON_CLOSED = "Closed in the source system (resync)"
REASON_OPEN = "The source system still shows it open (resync)"


def looks_closed(v: str) -> bool:
    return bool(CLOSED_WORDS.match(_norm(v).replace("/", "")) or CLOSED_WORDS.match(v.strip().lower()))


class Resync:
    def __init__(self, db, idata: InitiativeData):
        self.db, self.idata = db, idata

    # ── who ──────────────────────────────────────────────────────────

    def _need(self, conn, p: Principal, iid: int) -> None:
        p.require("risk.update")
        if can_edit(conn, p, iid):
            return
        if conn.execute(select(initiative_owner.c.user_id).where(initiative_owner.c.initiative_id == iid,
                                                                 func.lower(initiative_owner.c.user_id) == p.user_id.lower())).first():
            return
        raise Forbidden("Only the initiative's leads, its risk team and its assignees can resync it.")

    def last(self, conn, iid: int) -> dict | None:
        r = conn.execute(select(audit_event.c.occurred_at.label("at"), audit_event.c.actor, audit_event.c.changes).where(
            audit_event.c.entity_type == "initiative", audit_event.c.entity_id == str(iid), audit_event.c.action == "resynced")
            .order_by(audit_event.c.occurred_at.desc(), audit_event.c.id.desc()).limit(1)).mappings().first()
        if not r:
            return None
        ch = {c["field"]: c["new"] for c in json.loads(r["changes"] or "[]")}
        return {"at": r["at"].isoformat() + "Z", "by": r["actor"], "counts": ch}

    @staticmethod
    def _find_key(conn, iid: int, sch: dict, rows, mapping: list[str], defs: dict) -> list[str]:
        """A column Lego can match rows by: every row of the extract has a value, no two the same, and the same holds for
        the rows already here. Likely names (host, id, ref, number...) first."""
        from app.services.initiative_data import KEY_HINT
        have = [json.loads(r[0] or "{}") for r in conn.execute(select(initiative_item.c.attributes).where(initiative_item.c.initiative_id == iid))]
        cands = []
        for i, m in enumerate(mapping):
            d = defs.get(m)
            if not d or d.data_type not in ("text", "number", "url", "dropdown", "date", "user"):
                continue
            vals = [(r[i] if i < len(r) else "").strip().casefold() for r in rows if any((c or "").strip() for c in r)]
            if not vals or not all(vals) or len(set(vals)) != len(vals):
                continue
            old = [str(a.get(d.field_key) or "").strip().casefold() for a in have]
            if old and (not all(old) or len(set(old)) != len(old)):
                continue
            cands.append((not KEY_HINT.search(_norm(d.label)), d.data_type == "dropdown", i, d.field_key))
        return [min(cands)[3]] if cands else []

    # ── preview / apply ─────────────────────────────────────────────

    def run(self, p: Principal, iid: int, body: dict, *, commit: bool) -> dict:
        rows, mapping = body.get("rows") or [], list(body.get("mapping") or [])
        if len(rows) > MAX_ROWS:
            raise ValidationFailed("Resync at most %d rows at a time." % MAX_ROWS, [field_error("rows", "too many")])
        missing_mode = body.get("missing") or "keep"
        if missing_mode not in ("keep", "close"):
            raise ValidationFailed("Unknown option.", [field_error("missing", "keep or close")])
        mapping = [SOURCE if m == "status" else m for m in mapping]      # in a resync the status column is the source's
        heads = [str(h or "") for h in (body.get("headers") or [])]
        auto = bool(heads) and body.get("auto", True) and body.get("closed_values") is None
        extract_date = None
        if body.get("extract_date"):
            try:
                extract_date = date.fromisoformat(str(body["extract_date"])[:10])
            except ValueError:
                raise ValidationFailed("That isn't a date.", [field_error("extract_date", "YYYY-MM-DD")])

        with (self.db.begin() if commit else self.db.read()) as conn:
            self._need(conn, p, iid)
            sch = self.idata._schema_row(conn, iid)
            self.idata._need_schema(sch)
            if sch["version"] != body.get("schema_version"):
                raise Conflict("The columns changed while you were resyncing. Close this and start again.")
            cfg = sch.get("resync") or {}
            if auto:
                # What this initiative's extracts have taught Lego: header names that were renamed, and the status column.
                own = {c["key"] for c in sch["columns"] if c.get("active", True)}
                for i, h in enumerate(heads):
                    k = (cfg.get("aliases") or {}).get(_norm(h))
                    if i < len(mapping) and not mapping[i] and k in own and "attr." + k not in mapping:
                        mapping[i] = "attr." + k
                if SOURCE not in mapping:
                    known = _norm(cfg.get("status_column") or "")
                    hit = next((i for i, h in enumerate(heads) if i < len(mapping) and not mapping[i] and known and _norm(h) == known), None)
                    if hit is None:
                        # A Status column whose words Lego doesn't know (Decommissioned, Migrated...) is still the source's status.
                        hit = next((i for i, h in enumerate(heads) if i < len(mapping) and not mapping[i] and STATUS_HEAD.match(_norm(h))), None)
                    if hit is not None:
                        mapping[hit] = SOURCE
            owners = {k: v for k, v in (cfg.get("owners") or {}).items() if v in ("source", "lego")}
            blank_clears = bool(cfg.get("blank_clears"))
            grown = self.idata._grow_choices(conn, p, iid, sch, mapping, rows)
            defs = {("attr." + d.field_key): d for d in _defs(sch["columns"]) if d.active}
            labels = {c["key"]: c["label"] for c in sch["columns"]}
            used = [m for m in mapping if m]
            bad = [m for m in used if m not in defs and m not in TARGETS]
            if bad or len(set(used)) != len(used):
                raise ValidationFailed("Check the column mapping.", [field_error(
                    "mapping", "Two columns go to the same place" if not bad else "unknown: %s" % ", ".join(bad))])

            # What identifies a row: what was asked, else what the initiative keeps.
            want = [str(k) for k in (body.get("key_columns") or key_cols(sch["key_column"]))]
            want = list(dict.fromkeys(want))
            picked = False
            if not want:
                # Nothing kept yet: the first matched column that is filled in and unique, in the extract and in Lego.
                want = self._find_key(conn, iid, sch, rows, mapping, defs)
                picked = bool(want)
            if not want:
                raise ValidationFailed("No column of the extract is unique on its own. Choose the columns that together identify a row.",
                                       [field_error("key_columns", "required")])
            if len(want) > MAX_KEYS:
                raise ValidationFailed("At most %d columns can identify a row." % MAX_KEYS, [field_error("key_columns", "too many")])
            for k in want:
                d = defs.get("attr." + k)
                if not d:
                    raise ValidationFailed("Choose the identifying columns from this initiative's columns.", [field_error("key_columns", "unknown: %s" % k)])
                if d.data_type in ("multiselect", "boolean"):
                    raise ValidationFailed("A %s column can't identify rows." % d.data_type.replace("multiselect", "multiple choice").replace("boolean", "yes/no"),
                                           [field_error("key_columns", d.label)])
                if "attr." + k not in used:
                    raise ValidationFailed("Match a column of the extract to “%s”: it identifies the rows." % d.label,
                                           [field_error("mapping", "%s isn't matched" % d.label)])
            kc = ",".join(want)
            key_changed = kc != (sch["key_column"] or "")
            key_text = " + ".join(labels.get(k, k) for k in want)

            res = _Resolver(conn, p, iid)
            visible = {r["id"]: dict(r) for r in conn.execute(self.idata._select(p, iid)).mappings()}
            existing: dict[str, dict] = {}
            hidden: set[str] = set()
            unkeyed: list[dict] = []
            dups = 0
            for r in conn.execute(select(initiative_item).where(initiative_item.c.initiative_id == iid)).mappings():
                kv = _key_value(json.loads(r["attributes"] or "{}"), kc) if key_changed else r["key_value"]
                if kv is None:
                    if r["id"] in visible:
                        unkeyed.append(visible[r["id"]])
                    continue
                if kv in existing or kv in hidden:
                    dups += 1
                if r["id"] in visible:
                    existing[kv] = visible[r["id"]]
                else:
                    hidden.add(kv)
            if key_changed and (dups or unkeyed):
                raise ValidationFailed("%s can't identify the rows already here." % key_text, [field_error(
                    "key_columns", "%d existing row(s) repeat a value and %d leave it blank" % (dups, len(unkeyed)))])

            ids = [r["id"] for r in existing.values()]
            works: dict = {}
            for i in range(0, len(ids), 1000):
                works.update(latest_work(conn, wp.c.ref_id.in_(ids[i:i + 1000])))
            open_work: dict[int, dict] = {}
            for i in range(0, len(ids), 1000):
                for w in conn.execute(select(wp).where(wp.c.kind == "item", wp.c.state == "open", wp.c.ref_id.in_(ids[i:i + 1000]))).mappings():
                    open_work[w["ref_id"]] = dict(w)

            # The source's statuses, and which of them mean closed.
            si = mapping.index(SOURCE) if SOURCE in mapping else None
            counts: dict[str, int] = {}
            first: dict[str, str] = {}
            if si is not None:
                for raw in rows:
                    v = (raw[si] if si < len(raw) else "").strip()
                    if v:
                        counts[v.casefold()] = counts.get(v.casefold(), 0) + 1
                        first.setdefault(v.casefold(), v)
            # What each word means: what was said now, else what this initiative learned, else Lego's guess.
            saved = {str(k).casefold(): v for k, v in (cfg.get("words") or {}).items() if v in OUTCOMES}
            given: dict[str, str] = {}
            if body.get("status_words") is not None:
                given = {str(k).strip().casefold(): v for k, v in body["status_words"].items() if v in OUTCOMES}
            elif body.get("closed_values") is not None:
                closed = {str(v).strip().casefold() for v in body["closed_values"]}
                given = {k: ("closed" if k in closed else "open") for k in first}

            def outcome(k: str) -> str:
                return given.get(k) or saved.get(k) or ("closed" if looks_closed(first.get(k, k)) else "open")
            status_values = [{"value": first[k], "count": n, "outcome": outcome(k), "closed": outcome(k) == "closed", "known": k in saved}
                             for k, n in sorted(counts.items(), key=lambda x: -x[1])]

            alldefs = _defs(sch["columns"])
            now = utcnow()
            out, inserts, updates, seen = [], [], [], {}
            summary = {k: 0 for k in KINDS}
            summary["total"] = 0
            effects = {"withdraw": 0, "finish": 0, "send_back": 0}

            def show_key(attrs):
                return " · ".join(str(attrs.get(k, "")) for k in want)

            def newer(at) -> bool:
                """Lego moved on after the extract was taken: the source can't know yet, so it mustn't undo it."""
                return bool(extract_date and at and at.date() >= extract_date)

            def status_plan(r: dict, src: str | None) -> tuple[str | None, str | None, bool]:
                """(new row status, what happens to its SWCI work, left alone because Lego is newer) for what the source says."""
                w = open_work.get(r["id"])
                if src == "closed":
                    if w:
                        return "done", ("finish" if w["status"] == "verify" else "withdraw"), False
                    return ("done" if r["status"] != "done" else None), None, False
                if src == "open":
                    if w and (w["status"] == "verify" or w["status"] in REPORTED):
                        if newer(w.get("status_at")):
                            return None, None, True
                        return ("in_progress" if r["status"] == "done" else None), "send_back", False
                    if not w and r["status"] == "done":
                        if newer(r.get("updated_at")):
                            return None, None, True
                        return "todo", None, False
                return None, None, False

            for n, raw in enumerate(rows):
                if not any((c or "").strip() for c in raw):
                    continue
                summary["total"] += 1
                errors: list[str] = []
                attrs: dict = {}
                vals: dict = {}
                src_raw = app_raw = None
                blanks: set[str] = set()
                for i, target in enumerate(mapping):
                    v = (raw[i] if i < len(raw) else "").strip()
                    if target in defs and not v:
                        blanks.add(defs[target].field_key)
                    if not target or not v:
                        continue            # a blank cell keeps what is there (unless blank cells clear, below)
                    try:
                        if target in defs:
                            attrs[defs[target].field_key] = _coerce(defs[target], v)
                        elif target == SOURCE:
                            src_raw = v
                        elif target == "owner":
                            vals["owner"] = res.owner(v)
                        elif target == "due_date":
                            vals["due_date"] = date.fromisoformat(parse_date(v))
                        elif target == "application":
                            vals["application_id"] = res.app(v)
                            app_raw = v
                    except ValueError as exc:
                        errors.append("%s: %s" % (defs[target].label, exc) if target in defs else str(exc))
                src = None if src_raw is None else outcome(src_raw.casefold())
                entry = {"row": n + 1, "kind": "error", "key": show_key(attrs), "item_id": None, "swci": None, "stage": None,
                         "source_status": src_raw, "changes": [], "work": None, "errors": errors}
                try:
                    kv = _key_value(attrs, kc)
                    if errors:
                        # A bad value elsewhere: still say which Lego row it is, and don't call that row missing.
                        if kv is not None and kv not in seen and kv in existing:
                            seen[kv] = n + 1
                            x = existing[kv]
                            entry.update(item_id=x["id"], swci=x["swci"], stage=stage_of(x["status"], works.get((x["id"], x["application_id"]))))
                        kv = None
                    elif kv is None:
                        errors.append("%s is blank" % key_text)
                    elif kv is not None and kv in seen:
                        errors.append("Same as row %d of the extract" % seen[kv])
                    elif kv is not None and kv in hidden:
                        errors.append("Already here, in a stream you can't see")
                    elif kv is not None:
                        seen[kv] = n + 1
                        hit = existing.get(kv)
                        if hit is None:
                            if not vals.get("application_id"):
                                raise ValidationFailed("SWCI is blank" if "application" in used else NEED_SWCI)
                            full = _clean_attrs(alldefs, attrs, None, False)
                            sid = res.check_place(vals["application_id"], body.get("stream_id"))
                            ins = {"initiative_id": iid, "status": "done" if src == "closed" else "todo", "owner": vals.get("owner"),
                                   "due_date": vals.get("due_date"), "application_id": vals["application_id"], "stream_id": sid,
                                   "key_value": kv, "attributes": json.dumps(full), "created_at": now, "created_by": p.user_id,
                                   "updated_at": now, "updated_by": p.user_id, "version": 1}
                            if src in ("open", "closed"):
                                ins.update(external_status=src, external_checked_at=now, external_checked_by=p.user_id,
                                           external_note=("Source: %s" % src_raw)[:1000])
                            inserts.append(ins)
                            entry.update(kind="new", swci=app_raw,
                                         changes=[{"field": "status", "label": "Status", "old": None, "new": ins["status"]}] if src == "closed" else [])
                        else:
                            entry.update(item_id=hit["id"], swci=hit["swci"], stage=stage_of(hit["status"], works.get((hit["id"], hit["application_id"]))))
                            if not hit["application_id"] and not vals.get("application_id"):
                                raise ValidationFailed(NEED_SWCI)
                            old = json.loads(hit["attributes"] or "{}")
                            filled = lambda v: v not in (None, "", [])
                            # Columns Lego owns: the source only fills them while they are empty.
                            attrs = {k: v for k, v in attrs.items() if not (owners.get(k) == "lego" and filled(old.get(k)))}
                            merged = _clean_attrs(alldefs, attrs, old, True)
                            cleared = set()
                            if blank_clears:
                                req = {d.field_key for d in alldefs if d.required}
                                cleared = {k for k in blanks if owners.get(k) != "lego" and k not in want and k not in req and filled(old.get(k))}
                                for k in cleared:
                                    merged.pop(k, None)
                            ch = [{"field": "attributes." + k, "label": labels.get(k, k), "old": old.get(k), "new": merged.get(k)}
                                  for k in list(attrs) + sorted(cleared) if old.get(k) != merged.get(k)]
                            for f, lab in (("application_id", "SWCI"), ("owner", "Owner"), ("due_date", "Due date")):
                                if f in vals and owners.get(f) == "lego" and hit[f] is not None:
                                    vals.pop(f)
                                if f in vals and vals[f] != hit[f]:
                                    if f == "application_id":
                                        if not p.sees_all_risks and hit["eff_stream"] not in res.mine:
                                            raise ValidationFailed("Only people in this row's stream can move it to another SWCI.")
                                        res.check_place(vals[f], hit["stream_id"])
                                    ch.append({"field": f, "label": lab, "old": hit[f].isoformat() if isinstance(hit[f], date) else hit[f],
                                               "new": vals[f].isoformat() if isinstance(vals[f], date) else vals[f]})
                            new_status, effect, recent = status_plan(hit, src)
                            if new_status:
                                ch.append({"field": "status", "label": "Status", "old": hit["status"], "new": new_status})
                            kind = ("closed" if src == "closed" else "reopened") if (new_status or effect) else "recent" if recent else "changed" if ch else "unchanged"
                            ext = src in ("open", "closed") and not recent and (
                                hit["external_status"] != src or (hit["external_note"] or "") != ("Source: %s" % src_raw)[:1000])
                            entry.update(kind=kind, changes=ch, work=effect)
                            if effect:
                                effects[effect] += 1
                            if ch or effect or ext or (key_changed and kv != hit["key_value"]):
                                updates.append({"hit": hit, "attrs": merged, "kv": kv, "vals": {f: vals[f] for f in vals if vals[f] != hit[f]},
                                                "status": new_status, "effect": effect, "src": None if recent else src, "src_raw": src_raw, "changes": ch})
                except ValidationFailed as exc:
                    errors += [d["message"] for d in (exc.details or [])] or [exc.message]
                if errors:
                    entry.update(kind="error", errors=errors, work=None)
                summary[entry["kind"]] += 1
                out.append(entry)

            # Lego rows the extract doesn't mention.
            for kv, r in list(existing.items()) + [(None, r) for r in unkeyed]:
                if kv is not None and kv in seen:
                    continue
                attrs = json.loads(r["attributes"] or "{}")
                entry = {"row": None, "kind": "missing", "key": show_key(attrs), "item_id": r["id"], "swci": r["swci"],
                         "stage": stage_of(r["status"], works.get((r["id"], r["application_id"]))), "source_status": None,
                         "changes": [], "work": None, "errors": []}
                if missing_mode == "close":
                    new_status, effect, _recent = status_plan(r, "closed")
                    if new_status:
                        entry["changes"] = [{"field": "status", "label": "Status", "old": r["status"], "new": new_status}]
                    entry["work"] = effect
                    if effect:
                        effects[effect] += 1
                    if new_status or effect:
                        updates.append({"hit": r, "attrs": attrs, "kv": r["key_value"] if not key_changed else kv, "vals": {},
                                        "status": new_status, "effect": effect, "src": "closed", "src_raw": None, "changes": entry["changes"],
                                        "missing": True})
                summary["missing"] += 1
                out.append(entry)

            # A wrong or partial file shows as a large share of rows closing, reopening or missing: ask before applying.
            here = len(existing) + len(unkeyed)
            moving = summary["closed"] + summary["reopened"] + (summary["missing"] if missing_mode == "close" else 0)
            guard = None
            if here >= BIG_MIN and (moving / here > BIG_SHARE or summary["missing"] / here > BIG_MISSING):
                guard = {"moving": moving, "missing": summary["missing"], "of": here,
                         "message": "This would close or reopen %d and finds %d missing of the %d rows here. Check it is the right, complete extract."
                         % (moving, summary["missing"], here)}
            if commit:
                if guard and not body.get("confirm_big"):
                    raise Conflict(guard["message"] + " Confirm to apply it anyway.", [field_error("confirm_big", "required")])
                self._write(conn, p, iid, sch, kc, key_changed, inserts, updates, open_work, summary, effects)
                self._learn(conn, iid, cfg, sch, heads, mapping, si, first, outcome, missing_mode)
            order = {k: i for i, k in enumerate(("error", "closed", "reopened", "new", "changed", "recent", "missing", "unchanged"))}
            out.sort(key=lambda e: (order[e["kind"]], e["row"] or 10 ** 9))
            return {"summary": summary, "effects": effects, "mapping": mapping, "results": out, "status_values": status_values, "has_status": si is not None,
                    "key_columns": want, "key_label": key_text, "key_changed": key_changed, "key_picked": picked, "new_choices": grown, "missing": missing_mode,
                    "guard": guard, "extract_date": extract_date.isoformat() if extract_date else None, "settings": cfg,
                    "last": self.last(conn, iid), "committed": commit}

    # ── remembered settings ─────────────────────────────────────────

    def _learn(self, conn, iid: int, cfg: dict, sch: dict, heads, mapping, si, first, outcome, missing_mode) -> None:
        """What this resync taught Lego, for the next one: the status column, what its words mean, renamed headers."""
        new = dict(cfg)
        if si is not None and si < len(heads) and heads[si].strip():
            new["status_column"] = heads[si].strip()
        words = dict(cfg.get("words") or {})
        words.update({first[k]: outcome(k) for k in first})
        new["words"] = {k: v for k, v in words.items() if v in OUTCOMES}
        names = {c["key"]: c for c in sch["columns"]}
        aliases = dict(cfg.get("aliases") or {})
        for i, m in enumerate(mapping):
            if m.startswith("attr.") and i < len(heads) and heads[i].strip():
                c = names.get(m[5:])
                if c and _norm(heads[i]) not in (_norm(c["label"]), _norm(c["key"])):
                    aliases[_norm(heads[i])] = c["key"]
        new["aliases"] = aliases
        new["missing"] = missing_mode
        if new != cfg:
            conn.execute(update(initiative_schema).where(initiative_schema.c.initiative_id == iid).values(resync=json.dumps(new)))

    def settings(self, p: Principal, iid: int) -> dict:
        with self.db.read() as conn:
            self._need(conn, p, iid)
            sch = self.idata._schema_row(conn, iid)
            return {"settings": sch.get("resync") or {}, "columns": [{"key": c["key"], "label": c["label"]} for c in sch["columns"] if c.get("active", True)]}

    def save_settings(self, p: Principal, iid: int, body: dict) -> dict:
        """Edit what Lego remembers: the status column, each word's meaning, header names, column owners, blank cells."""
        with self.db.begin() as conn:
            self._need(conn, p, iid)
            sch = self.idata._schema_row(conn, iid)
            if not sch["version"]:
                raise ValidationFailed("Set up this initiative's columns first.", [field_error("columns", "no columns yet")])
            keys = {c["key"] for c in sch["columns"]} | {"owner", "due_date"}
            words = {str(k).strip()[:200]: v for k, v in (body.get("words") or {}).items() if str(k).strip()}
            if any(v not in OUTCOMES for v in words.values()):
                raise ValidationFailed("Each word means open, closed or leave as is.", [field_error("words", "open, closed or ignore")])
            owners = body.get("owners") or {}
            if any(k not in keys or v not in ("source", "lego") for k, v in owners.items()):
                raise ValidationFailed("Each column is owned by the source or by Lego.", [field_error("owners", "source or lego")])
            aliases = {_norm(k): v for k, v in (body.get("aliases") or {}).items() if _norm(k)}
            if any(v not in keys for v in aliases.values()):
                raise ValidationFailed("A header name must point at one of this initiative's columns.", [field_error("aliases", "unknown column")])
            missing = body.get("missing") or "keep"
            if missing not in ("keep", "close"):
                raise ValidationFailed("Unknown option.", [field_error("missing", "keep or close")])
            new = {"status_column": (str(body.get("status_column") or "").strip()[:200] or None), "words": words, "aliases": aliases,
                   "owners": {k: v for k, v in owners.items() if v == "lego"}, "blank_clears": bool(body.get("blank_clears")), "missing": missing}
            old = sch.get("resync") or {}
            conn.execute(update(initiative_schema).where(initiative_schema.c.initiative_id == iid).values(resync=json.dumps(new)))
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="resync_settings",
                        changes=[{"field": k, "old": old.get(k), "new": v} for k, v in new.items() if old.get(k) != v])
        return self.settings(p, iid)

    # ── writing ──────────────────────────────────────────────────────

    def _write(self, conn, p: Principal, iid: int, sch: dict, kc: str, key_changed: bool, inserts, updates, open_work, summary, effects) -> None:
        now = utcnow()
        if sch.get("_grown"):
            self.idata._save_choices(conn, p, iid, sch)
        if key_changed:
            # The initiative keeps the new key; rows get their values under it (refuses if anything wouldn't fit).
            self.idata._migrate_rows(conn, p, iid, sch, sch["columns"], kc)
            if not conn.execute(update(initiative_schema).where(initiative_schema.c.initiative_id == iid, initiative_schema.c.version == sch["version"])
                                .values(key_column=kc, version=sch["version"] + 1, updated_at=now, updated_by=p.user_id)).rowcount:
                raise Conflict("Someone changed the columns meanwhile. Nothing was saved; start again.")
            audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="schema_changed",
                        changes=[{"field": "key_column", "old": sch["key_column"], "new": kc}], reason="Resync")
        withdraw, finish, send_back = [], [], []
        try:
            before = conn.execute(select(func.max(initiative_item.c.id))).scalar() or 0
            if inserts:
                conn.execute(insert(initiative_item), inserts)
            for u in updates:
                h = u["hit"]
                cur = conn.execute(select(initiative_item.c.version).where(initiative_item.c.id == h["id"])).scalar()
                vals = dict(u["vals"], attributes=json.dumps(u["attrs"]), updated_at=now, updated_by=p.user_id, version=cur + 1)
                if not key_changed:
                    vals["key_value"] = u["kv"]
                if u["status"]:
                    vals["status"] = u["status"]
                if u["src"] in ("open", "closed"):
                    vals.update(external_status=u["src"], external_checked_at=now, external_checked_by=p.user_id,
                                external_note=("Source: %s" % u["src_raw"])[:1000] if u["src_raw"] else "Not in the source extract any more")
                # The row may only have moved on through our own key update above; anything else means someone edited it.
                if cur not in ({h["version"], h["version"] + 1} if key_changed else {h["version"]}):
                    raise Conflict("Some rows changed while you were resyncing. Nothing was saved; preview again.")
                conn.execute(update(initiative_item).where(initiative_item.c.id == h["id"], initiative_item.c.version == cur).values(**vals))
                if u["effect"] == "withdraw":
                    withdraw.append(h["id"])
                elif u["effect"] == "finish":
                    finish.append(open_work[h["id"]])
                elif u["effect"] == "send_back":
                    send_back.append(open_work[h["id"]])
        except IntegrityError:
            raise Conflict("Someone added the same rows while you were resyncing. Nothing was saved; preview again.")

        taken: dict[str, int] = {}
        if withdraw:
            self.idata._withdraw(conn, p, withdraw, reason=REASON_CLOSED, told=taken)
        told: dict[str, list[str]] = {u: ["withdrawn"] * k for u, k in taken.items()}
        for w, action, status, reason in [(w, "completed", None, REASON_CLOSED) for w in finish] + [(w, "external_open", "in_progress", REASON_OPEN) for w in send_back]:
            vals = {"version": w["version"] + 1}
            if action == "completed":
                vals.update(state="done", signed_by=p.user_id, signed_at=now, **({"status": w["reported_status"]} if w["reported_status"] else {}))
            else:
                vals.update(status="in_progress", status_by=p.user_id, status_at=now, reported_status=None, signed_by=None, signed_at=None)
            if not conn.execute(update(wp).where(wp.c.id == w["id"], wp.c.version == w["version"], wp.c.state == "open").values(**vals)).rowcount:
                raise Conflict("Some SWCI work changed while you were resyncing. Nothing was saved; preview again.")
            conn.execute(insert(work_update).values(priority_id=w["id"], at=now, actor=p.user_id, action=action, status=status or w["status"], comment=reason))
            audit.write(conn, actor=p.user_id, entity_type="work_priority", entity_id=w["id"], action=action, reason=reason,
                        changes=[{"field": "state", "old": "open", "new": "done"}] if action == "completed" else
                        [{"field": "status", "old": w["status"], "new": "in_progress"}])
            people = [w["assignee"]] if w["assignee"] else [r[0] for r in conn.execute(select(swci_lead.c.user_id).where(swci_lead.c.application_id == w["application_id"]))]
            for u in people:
                told.setdefault(u, []).append(action)
        # One notice per person (the inbox keeps one per transaction), saying all of it.
        name = conn.execute(select(initiative.c.name).where(initiative.c.id == iid)).scalar()
        for u, acts in told.items():
            n = {a: acts.count(a) for a in ("external_open", "completed", "withdrawn")}
            bits = [txt % (k, "" if k == 1 else "s") for txt, k in (
                ("%d item%s still open in the source system: sent back to you", n["external_open"]),
                ("%d item%s closed in the source system: done", n["completed"]),
                ("%d item%s closed in the source system: taken back, nothing left to do", n["withdrawn"])) if k]
            notify(conn, [u], kind="work", risk_id=None, actor=p.user_id, title="%s resynced with its source: %s" % (name, bits[0]),
                   body="; ".join(bits) + (". Please check the items sent back and update them." if n["external_open"] else "."))

        new_ids = [r[0] for r in conn.execute(select(initiative_item.c.id).where(and_(
            initiative_item.c.initiative_id == iid, initiative_item.c.id > before, initiative_item.c.created_by == p.user_id,
            initiative_item.c.created_at == now)).order_by(initiative_item.c.id))] if inserts else []
        log = [(i, "created", [{"field": "initiative", "old": None, "new": iid}, {"field": "source", "old": None, "new": "resync"}]) for i in new_ids]
        log += [(u["hit"]["id"], "updated", [{"field": "initiative", "old": iid, "new": iid}] + [
            {"field": c["field"], "old": c["old"], "new": c["new"]} for c in u["changes"]]) for u in updates if u["changes"]]
        self.idata._audit_many(conn, p, log)
        audit.write(conn, actor=p.user_id, entity_type="initiative", entity_id=iid, action="resynced", reason="Resync from the source system",
                    changes=[{"field": k, "old": None, "new": summary[k]} for k in ("new", "closed", "reopened", "changed", "unchanged", "missing", "error")]
                    + [{"field": "work_" + k, "old": None, "new": v} for k, v in effects.items()])
