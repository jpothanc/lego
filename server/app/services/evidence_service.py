"""Risk evidence: labeled HTTP links and uploaded files."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import delete, insert, select

from app.core.context import utcnow
from app.core.errors import Forbidden, NotFound, ValidationFailed, field_error
from app.core.settings import SERVER_DIR, Settings
from app.db.engine import Database
from app.db.tables import risk_evidence, risk_evidence_file
from app.security.principal import Principal
from app.services import audit
from app.services.risk_service import RiskService

MAX_FILE_BYTES = 15 * 1024 * 1024
MAX_LINKS_BATCH = 20
ALLOWED_EXT = {
    ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".txt", ".csv",
    ".xlsx", ".xls", ".docx", ".doc", ".zip", ".json", ".log",
}
_URL_RE = re.compile(r"^https?://", re.I)


def evidence_root(settings: Settings | None = None) -> Path:
    """Where files were kept before they moved into the database (0029). Only read and cleaned up."""
    env = __import__("os").environ.get("LEGO_EVIDENCE_DIR")
    root = Path(env) if env else (SERVER_DIR / "data" / "evidence")
    return root.resolve()


def _out(r) -> dict:
    return {
        "id": r["id"], "risk_id": r["risk_id"], "kind": r["kind"], "label": r["label"],
        "url": r["url"], "file_name": r["file_name"], "content_type": r["content_type"],
        "size_bytes": r["size_bytes"],
        "created_at": r["created_at"].isoformat() + "Z", "created_by": r["created_by"],
        "download_path": f"/api/v1/risks/{r['risk_id']}/evidence/{r['id']}/download" if r["kind"] == "file" else None,
    }


def _clean_label(raw: str) -> str:
    return (raw or "").strip()[:200]


def _validate_url(url: str) -> str:
    u = (url or "").strip()
    if not _URL_RE.match(u):
        raise ValidationFailed("URL must start with http:// or https://.", [field_error("url", "http(s) only")])
    parsed = urlparse(u)
    if not parsed.netloc:
        raise ValidationFailed("URL is incomplete.", [field_error("url", "missing host")])
    if len(u) > 2000:
        raise ValidationFailed("URL is too long.", [field_error("url", "max 2000 characters")])
    return u


class EvidenceService:
    def __init__(self, db: Database, settings: Settings, risks: RiskService | None = None):
        self.db = db
        self.settings = settings
        self.risks = risks or RiskService(db, settings)

    @property
    def root(self) -> Path:
        return evidence_root(self.settings)

    def list(self, p: Principal, risk_id: int) -> list[dict]:
        with self.db.read() as conn:
            self.risks._load_visible(conn, p, risk_id)
            rows = conn.execute(
                select(risk_evidence).where(risk_evidence.c.risk_id == risk_id)
                .order_by(risk_evidence.c.created_at.desc(), risk_evidence.c.id.desc())
            ).mappings()
            return [_out(r) for r in rows]

    def count(self, conn, risk_id: int) -> int:
        from sqlalchemy import func
        return int(conn.execute(select(func.count()).select_from(risk_evidence)
                                .where(risk_evidence.c.risk_id == risk_id)).scalar() or 0)

    def add_links(self, p: Principal, risk_id: int, items: list[dict]) -> list[dict]:
        p.require("risk.update")
        if not items:
            raise ValidationFailed("Add at least one link.", [field_error("links", "required")])
        if len(items) > MAX_LINKS_BATCH:
            raise ValidationFailed("Too many links at once.", [field_error("links", f"max {MAX_LINKS_BATCH}")])
        cleaned = []
        errs = []
        for i, it in enumerate(items):
            label = _clean_label(it.get("label") or "")
            url = (it.get("url") or "").strip()
            if not label:
                errs.append(field_error(f"links[{i}].label", "required"))
            if not url:
                errs.append(field_error(f"links[{i}].url", "required"))
            else:
                try:
                    url = _validate_url(url)
                except ValidationFailed as e:
                    for d in e.details or []:
                        errs.append(field_error(f"links[{i}].url", d.get("message", "invalid")))
            if label and url and _URL_RE.match(url):
                cleaned.append({"label": label, "url": url})
        if errs:
            raise ValidationFailed("Fix the highlighted links.", errs)

        now = utcnow()
        out = []
        with self.db.begin() as conn:
            self.risks._load_visible(conn, p, risk_id)
            for it in cleaned:
                eid = conn.execute(insert(risk_evidence).values(
                    risk_id=risk_id, kind="link", label=it["label"], url=it["url"],
                    file_name=None, content_type=None, size_bytes=None, storage_key=None,
                    created_at=now, created_by=p.user_id,
                )).inserted_primary_key[0]
                row = conn.execute(select(risk_evidence).where(risk_evidence.c.id == eid)).mappings().one()
                out.append(_out(row))
            audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=risk_id, action="evidence_added",
                        changes=[{"field": "evidence_links", "old": None, "new": len(cleaned)}],
                        reason=", ".join(x["label"] for x in cleaned)[:500])
        return out

    def add_file(self, p: Principal, risk_id: int, *, filename: str, content_type: str | None,
                 data: bytes, label: str | None = None) -> dict:
        p.require("risk.update")
        name = (filename or "upload").strip() or "upload"
        # strip path components
        name = Path(name).name[:260]
        ext = Path(name).suffix.lower()
        if ext not in ALLOWED_EXT:
            raise ValidationFailed(
                f"File type {ext or '(none)'} is not allowed.",
                [field_error("file", "allowed: " + ", ".join(sorted(ALLOWED_EXT)))])
        if len(data) > MAX_FILE_BYTES:
            raise ValidationFailed("File is too large (max 15 MB).", [field_error("file", "max 15MB")])
        if not data:
            raise ValidationFailed("File is empty.", [field_error("file", "empty")])
        lbl = _clean_label(label) or Path(name).stem[:200]

        now = utcnow()
        with self.db.begin() as conn:
            self.risks._load_visible(conn, p, risk_id)
            eid = conn.execute(insert(risk_evidence).values(
                risk_id=risk_id, kind="file", label=lbl, url=None,
                file_name=name, content_type=(content_type or "application/octet-stream")[:120],
                size_bytes=len(data), storage_key=None,
                created_at=now, created_by=p.user_id,
            )).inserted_primary_key[0]
            conn.execute(insert(risk_evidence_file).values(evidence_id=eid, content=data))
            audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=risk_id, action="evidence_added",
                        changes=[{"field": "evidence_file", "old": None, "new": name}],
                        reason=lbl)
            row = conn.execute(select(risk_evidence).where(risk_evidence.c.id == eid)).mappings().one()
            return _out(row)

    def add_links_on_conn(self, conn, *, risk_id: int, actor: str, items: list[dict], now=None) -> int:
        """Used inside a transition transaction. Assumes items already validated."""
        now = now or utcnow()
        n = 0
        for it in items:
            conn.execute(insert(risk_evidence).values(
                risk_id=risk_id, kind="link", label=it["label"], url=it["url"],
                file_name=None, content_type=None, size_bytes=None, storage_key=None,
                created_at=now, created_by=actor,
            ))
            n += 1
        return n

    def file(self, p: Principal, risk_id: int, evidence_id: int) -> tuple[bytes, str, str | None]:
        with self.db.read() as conn:
            self.risks._load_visible(conn, p, risk_id)
            row = conn.execute(select(risk_evidence).where(
                risk_evidence.c.id == evidence_id, risk_evidence.c.risk_id == risk_id)).mappings().first()
            if not row or row["kind"] != "file":
                raise NotFound("Evidence file not found.")
            name = row["file_name"] or "evidence"
            data = conn.execute(select(risk_evidence_file.c.content).where(risk_evidence_file.c.evidence_id == evidence_id)).scalar()
            if data is not None:
                return bytes(data), name, row["content_type"]
            path = (self.root / (row["storage_key"] or "")).resolve()
            if self.root not in path.parents or not path.is_file():
                raise NotFound("Evidence file missing.")
            return path.read_bytes(), name, row["content_type"]

    def delete(self, p: Principal, risk_id: int, evidence_id: int) -> None:
        with self.db.begin() as conn:
            self.risks._load_visible(conn, p, risk_id)
            row = conn.execute(select(risk_evidence).where(
                risk_evidence.c.id == evidence_id, risk_evidence.c.risk_id == risk_id)).mappings().first()
            if not row:
                raise NotFound("Evidence not found.")
            is_author = (row["created_by"] or "").lower() == (p.user_id or "").lower()
            if not is_author and not p.can("risk.update"):
                raise Forbidden("You can only remove evidence you added.")
            conn.execute(delete(risk_evidence_file).where(risk_evidence_file.c.evidence_id == evidence_id))
            conn.execute(delete(risk_evidence).where(risk_evidence.c.id == evidence_id))
            audit.write(conn, actor=p.user_id, entity_type="risk", entity_id=risk_id, action="evidence_removed",
                        changes=[{"field": "evidence", "old": row["label"], "new": None}],
                        reason=row["kind"])
            key = row["storage_key"]
        if key:
            path = self.root / key
            try:
                if path.is_file():
                    path.unlink()
            except OSError:
                pass


def normalize_link_items(raw: list | None) -> list[dict]:
    """Validate transition evidence_links payload → [{label,url}]."""
    items = raw or []
    if not isinstance(items, list):
        raise ValidationFailed("evidence_links must be a list.", [field_error("evidence_links", "invalid")])
    out = []
    errs = []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            errs.append(field_error(f"evidence_links[{i}]", "object required"))
            continue
        label = _clean_label(it.get("label") or "")
        url = (it.get("url") or "").strip()
        if not label and not url:
            continue
        if not label:
            errs.append(field_error(f"evidence_links[{i}].label", "required"))
        if not url:
            errs.append(field_error(f"evidence_links[{i}].url", "required"))
        else:
            try:
                url = _validate_url(url)
            except ValidationFailed as e:
                for d in e.details or []:
                    errs.append(field_error(f"evidence_links[{i}].url", d.get("message", "invalid")))
                continue
        if label and url:
            out.append({"label": label, "url": url})
    if errs:
        raise ValidationFailed("Fix evidence links.", errs)
    return out
