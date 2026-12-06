"""Administration > Settings: what used to be in app.yaml, in the database.

Only values that differ from the defaults are stored. They are put onto the running Settings object,
so every service sees a change at once (other server processes within 30 seconds).
A value set on the server (environment variable) wins and can't be changed here.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time

from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import DBAPIError

from app.core.context import utcnow
from app.core.errors import Conflict, ValidationFailed, field_error
from app.core.settings import Settings
from app.db.engine import Database
from app.db.tables import app_setting
from app.security.principal import Principal
from app.services import audit

log = logging.getLogger("lego.settings")
ORIGIN = re.compile(r"https?://[A-Za-z0-9.\-]+(:\d{1,5})?")


def _int(lo, hi):
    return lambda v: isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _text(n, pattern=None, empty=True):
    return lambda v: isinstance(v, str) and len(v) <= n and (bool(v) or empty) and (not v or not pattern or bool(re.fullmatch(pattern, v)))


ATTR = r"[A-Za-z][A-Za-z0-9\-]*"
# key -> is this value allowed? Anything not listed here can't be set in the database: not the sign-in mode, not a password.
KEYS = {
    "auth.passwords": lambda v: isinstance(v, bool),
    "auth.session_hours": _int(1, 168),
    "features.risks": lambda v: isinstance(v, bool),
    "policy.require_reason_on_due_date_extension": lambda v: isinstance(v, bool),
    "policy.due_windows": lambda v: isinstance(v, list) and 1 <= len(v) <= 6 and len(set(map(str, v))) == len(v) and all(_int(1, 365)(x) for x in v),
    "directory.provider": lambda v: v in ("local", "ldap"),
    "directory.ldap.url": _text(300, r"ldaps?://[^\s/]+"),
    "directory.ldap.base_dn": _text(400),
    "directory.ldap.bind_dn": _text(400),
    "directory.ldap.user_id_attr": _text(60, ATTR, empty=False),
    "directory.ldap.display_name_attr": _text(60, ATTR, empty=False),
    "directory.ldap.email_attr": _text(60, ATTR, empty=False),
    "directory.ldap.department_attr": _text(60, ATTR),
    "directory.ldap.search_filter": lambda v: _text(1000, empty=False)(v) and "{q}" in v and v.count("(") == v.count(")"),
    "directory.ldap.page_size": _int(1, 200),
    "directory.ldap.timeout_seconds": _int(1, 60),
    "cors_origins": lambda v: isinstance(v, list) and len(v) <= 20 and all(isinstance(x, str) and ORIGIN.fullmatch(x) for x in v),
    "support.url": _text(500, r"https?://\S+|(mailto:)?[^\s@]+@[^\s@]+\.[^\s@]+"),
    "chase.escalate_after": _int(0, 90),
}
WANTED = {"policy.due_windows": "1 to 6 different numbers of days, each 1 to 365", "directory.ldap.url": "An address like ldaps://dc01.example.com:636",
          "directory.ldap.search_filter": "Has to contain {q} and have matching brackets", "directory.ldap.page_size": "1 to 200",
          "directory.ldap.timeout_seconds": "1 to 60", "auth.session_hours": "1 to 168 hours", "cors_origins": "Addresses like https://lego.example.com, without a path",
          "support.url": "A web address (https://…) or an email address",
          "chase.escalate_after": "0 (off) to 90 days"}
ENV = {"auth.passwords": "LEGO_AUTH_PASSWORDS", "features.risks": "LEGO_RISKS", "directory.provider": "LEGO_DIRECTORY_PROVIDER", "directory.ldap.url": "LEGO_LDAP_URL",
       "directory.ldap.base_dn": "LEGO_LDAP_BASE_DN", "directory.ldap.bind_dn": "LEGO_LDAP_BIND_DN", "cors_origins": "LEGO_CORS_ORIGINS"}
# Belong to one environment: never exported to another.
LOCAL = ("auth.", "directory.", "cors_origins")


def get_at(s: Settings, key: str):
    for part in key.split("."):
        s = getattr(s, part)
    return s


def _set_at(s: Settings, key: str, v) -> None:
    *path, last = key.split(".")
    for part in path:
        s = getattr(s, part)
    setattr(s, last, v)


def _locked(key: str) -> str | None:
    return ENV[key] if key in ENV and os.environ.get(ENV[key]) else None


class ConfigService:
    def __init__(self, db: Database, settings: Settings):
        self.db, self.settings = db, settings
        self._at, self._stamp, self._applied = 0.0, None, set()
        self.refresh()

    def refresh(self, every_s: float = 0) -> None:
        if time.monotonic() - self._at < every_s:
            return
        self._at = time.monotonic()
        try:
            with self.db.read() as conn:
                rows = conn.execute(select(app_setting.c.key, app_setting.c.value, app_setting.c.updated_at)).all()
        except DBAPIError as e:      # not migrated yet, or the database is briefly away: carry on with what we have
            log.warning("settings not read: %s", str(e.orig)[:200])
            return
        stamp = sorted((k, v) for k, v, _ in rows)
        if stamp == self._stamp:
            return
        base = Settings()
        want = {}
        for k, v, _ in rows:
            try:
                x = json.loads(v)
                if not KEYS[k](x):
                    raise ValueError("not allowed")
            except (KeyError, ValueError) as e:
                log.error("setting %s ignored: %s", k, e)
                continue
            if not _locked(k):
                want[k] = x
        for k in self._applied - set(want):
            _set_at(self.settings, k, get_at(base, k))
        for k, x in want.items():
            _set_at(self.settings, k, x)
        self._stamp, self._applied = stamp, set(want)

    @staticmethod
    def _ver(conn) -> str:
        n, at = conn.execute(select(func.count(), func.max(app_setting.c.updated_at))).one()
        return "%d|%s" % (n, at)

    def get(self, p: Principal) -> dict:
        p.require("admin.meta")
        self.refresh()
        base = Settings()
        with self.db.read() as conn:
            last = conn.execute(select(app_setting.c.updated_at, app_setting.c.updated_by).order_by(app_setting.c.updated_at.desc())).first()
            ver = self._ver(conn)
        u = self.db.engine.url
        host = None if self.db.is_sqlite else dict(
            x.split("=", 1) for x in (u.query.get("odbc_connect") or "").split(";") if "=" in x)
        # Never the connection string itself: it can hold a password.
        return {"values": {k: get_at(self.settings, k) for k in KEYS}, "defaults": {k: get_at(base, k) for k in KEYS},
                "locked": {k: _locked(k) for k in KEYS if _locked(k)}, "version": ver,
                "changed_at": last[0].isoformat() + "Z" if last else None, "changed_by": last[1] if last else None,
                "auth_mode": self.settings.auth.mode, "ldap_password": bool(self.settings.directory.ldap.bind_password),
                "database": {"server": (host or {}).get("SERVER") or u.host, "name": (host or {}).get("DATABASE") or u.database if host is not None else "SQLite",
                             "schema": self.db.schema}}

    def update(self, p: Principal, values: dict, version: str | None) -> dict:
        p.require("admin.meta")
        errs = [field_error(k, "Set on the server (%s)" % _locked(k) if _locked(k) else "Not a setting" if k not in KEYS else
                            WANTED.get(k, "Not allowed")) for k, v in values.items() if k not in KEYS or _locked(k) or not KEYS[k](v)]
        if errs:
            raise ValidationFailed("Please fix the highlighted settings.", errs)
        base, now = Settings(), utcnow()
        with self.db.begin() as conn:
            if version is not None and version != self._ver(conn):
                raise Conflict("Someone else changed the settings. They have been reloaded.")
            old = {k: json.loads(v) for k, v in conn.execute(select(app_setting.c.key, app_setting.c.value)).all()}
            changes = []
            for k, v in values.items():
                if k == "policy.due_windows":
                    v = sorted(v)
                was = old.get(k, get_at(base, k))
                if v == was:
                    continue
                changes.append({"field": k, "old": was, "new": v})
                conn.execute(delete(app_setting).where(app_setting.c.key == k))
                if v != get_at(base, k):
                    conn.execute(insert(app_setting).values(key=k, value=json.dumps(v), updated_at=now, updated_by=p.user_id))
            if changes:
                audit.write(conn, actor=p.user_id, entity_type="settings", entity_id="app", action="updated", changes=changes)
        return self.get(p)
