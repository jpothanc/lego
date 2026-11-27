"""Bootstrap settings: config/app.yaml + config/roles.yaml, with env overrides.

Day-to-day config (lookups, fields, lifecycle, notification rules/channels)
lives in the database and is edited through Administration.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

SERVER_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = Path(os.environ.get("LEGO_CONFIG_DIR", SERVER_DIR / "config"))


class DatabaseSettings(BaseModel):
    url: str = "sqlite:///./lego-dev.db"
    schema_name: str | None = Field(default="lego", alias="schema")
    pool_size: int = 5
    echo: bool = False

    model_config = {"populate_by_name": True}


class AuthSettings(BaseModel):
    mode: str = "dev"  # dev | header | entra
    dev_user: str = "dev.admin"
    dev_user_name: str = "Dev Admin"
    dev_roles: list[str] = ["admin"]
    # Logins created as Admin on first sign-in if they don't exist yet, so a
    # fresh install always has someone who can add users.
    bootstrap_admins: list[str] = ["dev.admin"]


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


class Settings(BaseModel):
    database: DatabaseSettings = DatabaseSettings()
    auth: AuthSettings = AuthSettings()
    directory: DirectorySettings = DirectorySettings()
    policy: PolicySettings = PolicySettings()
    cors_origins: list[str] = []
    roles: dict[str, list[str]] = {}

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
    raw = _read_yaml(cdir / "app.yaml")
    raw["roles"] = (_read_yaml(cdir / "roles.yaml").get("roles") or {})
    # Ignore any leftover notifications: block in app.yaml — channels/rules are DB.
    raw.pop("notifications", None)

    db = raw.setdefault("database", {})
    if os.environ.get("LEGO_DB_URL"):
        db["url"] = os.environ["LEGO_DB_URL"]
    if os.environ.get("LEGO_DB_SCHEMA"):
        db["schema"] = os.environ["LEGO_DB_SCHEMA"]
    auth = raw.setdefault("auth", {})
    for env, key in (("LEGO_AUTH_MODE", "mode"), ("LEGO_DEV_USER", "dev_user")):
        if os.environ.get(env):
            auth[key] = os.environ[env]
    if os.environ.get("LEGO_DEV_ROLES"):
        auth["dev_roles"] = [r.strip() for r in os.environ["LEGO_DEV_ROLES"].split(",") if r.strip()]
    if os.environ.get("LEGO_CORS_ORIGINS"):
        raw["cors_origins"] = [o.strip() for o in os.environ["LEGO_CORS_ORIGINS"].split(",") if o.strip()]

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
