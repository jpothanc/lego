"""Bootstrap settings: the database connection, from config/app.yaml.

Everything else starts at the defaults below and is changed in the database
(Administration > Settings, services/config_service.py). An environment variable
on the server wins over both. Development sign-in and the directory password are
deliberately not in the database: they can only be set on the server itself.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from app.core import secrets

SERVER_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = Path(os.environ.get("LEGO_CONFIG_DIR", SERVER_DIR / "config"))


# Roles for X-Roles in development sign-in and the tests. What people may really do is in the
# database: Users & access, and their role in a stream.
LEGACY_ROLES: dict[str, list[str]] = {
    "admin": ["risk.read_all", "risk.create", "risk.update", "risk.transition", "risk.accept", "risk.close",
              "application.write", "admin.meta", "admin.audit"],
    "risk_lead": ["risk.read_all", "risk.create", "risk.update", "risk.transition", "risk.accept", "risk.close", "application.write"],
    "app_owner": ["risk.create", "risk.update", "risk.transition"],
    "remediation_owner": ["risk.update", "risk.transition"],
    "read_only": ["risk.read_all"],
}


class DatabaseSettings(BaseModel):
    url: str = "sqlite:///./lego-dev.db"
    schema_name: str | None = Field(default="lego", alias="schema")
    pool_size: int = 5
    echo: bool = False

    model_config = {"populate_by_name": True}


class AuthSettings(BaseModel):
    # header: a trusted gateway sets X-User. dev: everyone is dev_user and can act as anyone; only with LEGO_AUTH_MODE=dev.
    mode: str = "header"  # dev | header | entra
    dev_user: str = "dev.admin"
    dev_user_name: str = "Dev Admin"
    dev_roles: list[str] = ["admin"]
    dev_user_anywhere: bool = False     # tests only
    # Password sign-in with Lego's own login names (Administration > Settings). On: whoever the gateway or
    # dev mode says, people sign in with their login name and password. LEGO_AUTH_PASSWORDS=false turns it off on a server.
    passwords: bool = False
    session_hours: int = 12

    @property
    def bootstrap_admins(self) -> list[str]:
        """Created as Admin on first sign-in. Only in development; elsewhere: manage.py add-admin."""
        return [self.dev_user] if self.mode == "dev" else []


class LdapDirectorySettings(BaseModel):
    """Active Directory / LDAP people search. Leave blank until IT provides details."""
    url: str = ""                 # ldaps://dc.corp.example.com:636
    base_dn: str = ""             # DC=corp,DC=example,DC=com
    bind_dn: str = ""             # CN=lego-svc,OU=Service Accounts,...
    bind_password: str = ""       # prefer LEGO_LDAP_BIND_PASSWORD
    user_id_attr: str = "sAMAccountName"
    display_name_attr: str = "displayName"
    email_attr: str = "mail"
    department_attr: str = "department"
    # {q} is replaced with the LDAP-escaped search term (add * yourself).
    search_filter: str = (
        "(&(objectCategory=person)(objectClass=user)"
        "(!(userAccountControl:1.2.840.113556.1.4.803:=2))"
        "(|(sAMAccountName={q}*)(mail={q}*)(displayName={q}*)(givenName={q}*)(sn={q}*)))"
    )
    page_size: int = 25
    timeout_seconds: int = 5


class DirectorySettings(BaseModel):
    # local — registered Lego users only
    # ldap  — Active Directory (falls back to local until url/bind are set)
    provider: str = "local"
    ldap: LdapDirectorySettings = LdapDirectorySettings()


class PolicySettings(BaseModel):
    require_reason_on_due_date_extension: bool = True
    due_windows: list[int] = [7, 15, 30]


class FeatureSettings(BaseModel):
    # The risk register's own screens and reports. Off: Lego is initiatives, SWCIs and their work.
    risks: bool = False


class ChaseSettings(BaseModel):
    # Days overdue and not reported before the stream's leads are told. 0: never.
    escalate_after: int = 0


class SupportSettings(BaseModel):
    # Where About and Help send people for support: a web page or an email address. Empty: no link.
    url: str = ""


class Settings(BaseModel):
    features: FeatureSettings = FeatureSettings()
    support: SupportSettings = SupportSettings()
    chase: ChaseSettings = ChaseSettings()
    database: DatabaseSettings = DatabaseSettings()
    auth: AuthSettings = AuthSettings()
    directory: DirectorySettings = DirectorySettings()
    policy: PolicySettings = PolicySettings()
    cors_origins: list[str] = []
    roles: dict[str, list[str]] = LEGACY_ROLES

    def permissions_for(self, roles: list[str]) -> set[str]:
        perms: set[str] = set()
        for role in roles:
            perms.update(self.roles.get(role, []))
        return perms


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_settings(config_dir: Path | None = None) -> Settings:
    cdir = Path(config_dir or CONFIG_DIR)
    raw = {"database": _read_yaml(cdir / "app.yaml").get("database") or {}}

    db = raw.setdefault("database", {})
    # A plain ODBC connection string, as in Seek, instead of a SQLAlchemy url.
    # ${key} comes from LEGO_PROPERTIES_FILE, else the file named here, else passwords.properties
    # beside app.yaml. With none of those, the value written in app.yaml is used as it is.
    plain, props = db.pop("connection_string", None), secrets.properties_path(cdir, db.pop("password_properties_file", None))
    if os.environ.get("LEGO_DB_URL"):
        db["url"] = os.environ["LEGO_DB_URL"]
    elif plain:
        db["url"] = secrets.odbc_url(secrets.fill(plain, props) if secrets.has_placeholders(plain) else plain)
    if secrets.has_placeholders(db.get("url")):
        db["url"] = secrets.fill(db["url"], props, encode=True)
    if os.environ.get("LEGO_DB_SCHEMA"):
        db["schema"] = os.environ["LEGO_DB_SCHEMA"]
    auth = raw.setdefault("auth", {})
    for env, key in (("LEGO_AUTH_MODE", "mode"), ("LEGO_DEV_USER", "dev_user")):
        if os.environ.get(env):
            auth[key] = os.environ[env]
    if os.environ.get("LEGO_AUTH_PASSWORDS"):
        auth["passwords"] = os.environ["LEGO_AUTH_PASSWORDS"].strip().lower() in ("1", "true", "yes", "on")
    if os.environ.get("LEGO_DEV_ROLES"):
        auth["dev_roles"] = [r.strip() for r in os.environ["LEGO_DEV_ROLES"].split(",") if r.strip()]
    if os.environ.get("LEGO_CORS_ORIGINS"):
        raw["cors_origins"] = [o.strip() for o in os.environ["LEGO_CORS_ORIGINS"].split(",") if o.strip()]

    if os.environ.get("LEGO_RISKS"):
        raw.setdefault("features", {})["risks"] = os.environ["LEGO_RISKS"].strip().lower() in ("1", "true", "yes", "on")

    directory = raw.setdefault("directory", {})
    if os.environ.get("LEGO_DIRECTORY_PROVIDER"):
        directory["provider"] = os.environ["LEGO_DIRECTORY_PROVIDER"]
    ldap = directory.setdefault("ldap", {})
    for env, key in (
        ("LEGO_LDAP_URL", "url"),
        ("LEGO_LDAP_BASE_DN", "base_dn"),
        ("LEGO_LDAP_BIND_DN", "bind_dn"),
        ("LEGO_LDAP_BIND_PASSWORD", "bind_password"),
    ):
        if os.environ.get(env):
            ldap[key] = os.environ[env]

    settings = Settings.model_validate(raw)
    unknown = [r for r in settings.auth.dev_roles if r not in settings.roles]
    if unknown:
        raise ValueError("auth.dev_roles references unknown roles: %s" % ", ".join(unknown))
    return settings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
