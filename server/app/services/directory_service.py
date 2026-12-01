"""Org directory for people pickers (local users + optional Active Directory).

Set up under Administration > Settings (or LEGO_LDAP_* on the server; the password only
there, LEGO_LDAP_BIND_PASSWORD) when IT provides connection details. Until then, search uses registered Lego users only.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy import or_, select

from app.core.settings import DirectorySettings, Settings
from app.db.engine import Database
from app.db.tables import app_user

log = logging.getLogger("lego.directory")

_LDAP_SPECIAL = re.compile(r"([\\*\(\)\x00])")


def ldap_escape(value: str) -> str:
    """Escape a value for use inside an LDAP filter."""
    return _LDAP_SPECIAL.sub(
        lambda m: {"\\": r"\5c", "*": r"\2a", "(": r"\28", ")": r"\29", "\x00": r"\00"}[m.group(1)],
        value,
    )


def _person(user_id: str, display_name: str, *, email: str | None = None,
            department: str | None = None, source: str) -> dict[str, Any]:
    return {
        "user_id": (user_id or "").strip(),
        "display_name": (display_name or user_id or "").strip() or user_id,
        "email": (email or None),
        "department": (department or None),
        "source": source,  # local | ldap
    }


class DirectoryService:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings

    @property
    def cfg(self) -> DirectorySettings:
        return self.settings.directory

    def status(self) -> dict[str, Any]:
        provider = (self.cfg.provider or "local").lower()
        ldap_ready = self._ldap_configured()
        if provider == "ldap" and ldap_ready:
            return {
                "provider": "ldap",
                "configured": True,
                "label": "Active Directory",
                "message": "People pickers search Active Directory (plus registered Lego users).",
            }
        if provider == "ldap" and not ldap_ready:
            return {
                "provider": "ldap",
                "configured": False,
                "label": "Active Directory (not connected)",
                "message": "AD is selected but connection details are missing - using registered Lego users for now.",
            }
        return {
            "provider": "local",
            "configured": True,
            "label": "Lego users",
            "message": "People pickers search registered Lego users.",
        }

    def _ldap_configured(self) -> bool:
        ldap = self.cfg.ldap
        return bool((ldap.url or "").strip() and (ldap.base_dn or "").strip() and (ldap.bind_dn or "").strip())

    def search(self, q: str, *, limit: int = 25) -> list[dict]:
        q = (q or "").strip()
        limit = max(1, min(int(limit or 25), 50))
        local = self._search_local(q, limit=limit)
        provider = (self.cfg.provider or "local").lower()
        if provider != "ldap" or not self._ldap_configured():
            return local[:limit]
        try:
            remote = self._search_ldap(q, limit=limit)
        except Exception as e:
            log.warning("LDAP directory search failed: %s", e)
            return local[:limit]
        return self._merge(local, remote, limit)

    def _search_local(self, q: str, *, limit: int) -> list[dict]:
        with self.db.read() as conn:
            stmt = select(
                app_user.c.user_id, app_user.c.display_name, app_user.c.email,
            ).where(app_user.c.active == True)  # noqa: E712
            if q:
                like = f"%{q}%"
                stmt = stmt.where(or_(
                    app_user.c.user_id.ilike(like),
                    app_user.c.display_name.ilike(like),
                    app_user.c.email.ilike(like),
                ))
            rows = conn.execute(stmt.order_by(app_user.c.display_name).limit(limit)).all()
        return [_person(r[0], r[1], email=r[2], source="local") for r in rows]

    def _search_ldap(self, q: str, *, limit: int) -> list[dict]:
        if not q or len(q) < 2:
            return []
        try:
            from ldap3 import SUBTREE, Connection, Server
        except ImportError as e:
            raise RuntimeError("ldap3 is not installed. Add it to the server environment.") from e

        ldap = self.cfg.ldap
        filt = (ldap.search_filter or "").replace("{q}", ldap_escape(q))
        attrs = [ldap.user_id_attr, ldap.display_name_attr, ldap.email_attr, ldap.department_attr]
        attrs = [a for a in attrs if a]

        server = Server(ldap.url, connect_timeout=ldap.timeout_seconds, get_info=None)
        conn = Connection(
            server,
            user=ldap.bind_dn,
            password=ldap.bind_password or "",
            auto_bind=True,
            receive_timeout=ldap.timeout_seconds,
        )
        try:
            conn.search(
                search_base=ldap.base_dn,
                search_filter=filt,
                search_scope=SUBTREE,
                attributes=attrs,
                size_limit=limit,
            )
            out = []
            for entry in conn.entries:
                uid = _attr(entry, ldap.user_id_attr)
                if not uid:
                    continue
                out.append(_person(
                    uid,
                    _attr(entry, ldap.display_name_attr) or uid,
                    email=_attr(entry, ldap.email_attr),
                    department=_attr(entry, ldap.department_attr),
                    source="ldap",
                ))
            return out
        finally:
            try:
                conn.unbind()
            except Exception:
                pass

    @staticmethod
    def _merge(local: list[dict], remote: list[dict], limit: int) -> list[dict]:
        seen: set[str] = set()
        out: list[dict] = []
        for item in local + remote:
            key = (item.get("user_id") or "").lower()
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(item)
            if len(out) >= limit:
                break
        return out


def _attr(entry, name: str) -> str | None:
    if not name:
        return None
    try:
        val = entry[name].value
    except Exception:
        return None
    if val is None:
        return None
    if isinstance(val, (list, tuple)):
        val = val[0] if val else None
    s = str(val).strip() if val is not None else ""
    return s or None
