"""${key} placeholders in the database connection, filled the way Seek does.

    database:
      connection_string: "DRIVER={ODBC Driver 17 for SQL Server};SERVER=localhost;DATABASE=CdsApps;UID=lego;PWD=${lego.password};TrustServerCertificate=yes"
      password_properties_file: "/ubs/blue/cds/cds.password.properties"     # optional

A Java .properties file is ``key=value`` a line, ``#`` or ``!`` comments. For each ``${key}``
(for example ``lego.password=…``) the file is chosen in this order, and only when it exists:

1. ``LEGO_PROPERTIES_FILE``
2. ``database.password_properties_file`` in app.yaml (absolute, or relative to the config folder)
3. ``passwords.properties``, then ``password.properties``, in that same folder

When none of those files is there, the value written in app.yaml is used as it is.
That value may be a plain password. A leftover ``${key}`` is an error. Values are never logged.
"""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from urllib.parse import quote_plus

log = logging.getLogger("lego.secrets")

FILES = ("passwords.properties", "password.properties")
# Also as written inside an encoded odbc_connect=… URL.
PLACEHOLDER = re.compile(r"\$\{([A-Za-z0-9_.-]+)\}|%24%7B([A-Za-z0-9_.-]+)%7D", re.IGNORECASE)


def _expand(raw: str, config_dir: Path) -> Path:
    p = Path(os.path.expandvars(os.path.expanduser(raw.strip())))
    return p if p.is_absolute() else config_dir / p


def properties_path(config_dir: Path, configured: str | None = None) -> Path | None:
    """The passwords file to read, or None when app.yaml itself holds the password."""
    env = (os.environ.get("LEGO_PROPERTIES_FILE") or "").strip()
    if env:
        p = _expand(env, config_dir)
        if p.is_file():
            return p
        log.info("LEGO_PROPERTIES_FILE=%s is not a file; looking beside app.yaml", p)
    given = str(configured or "").strip()
    if given:
        p = _expand(given, config_dir)
        if p.is_file():
            return p
        log.info("database.password_properties_file %s is not a file; looking beside app.yaml", p)
    for name in FILES:
        p = config_dir / name
        if p.is_file():
            return p
    return None


def load_properties(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and line[0] not in "#!" and "=" in line:
            k, _, v = line.partition("=")
            out[k.strip()] = v.strip()
    return out


def has_placeholders(text: str | None) -> bool:
    return bool(text and PLACEHOLDER.search(text))


def fill(text: str, path: Path | None, *, encode: bool = False) -> str:
    """Every ${key} in ``text`` from the file; ``encode`` for a value going into a URL. A key not there is an error."""
    if path is None or not path.is_file():
        raise ValueError(
            "The database connection uses ${…} but no passwords file was found. "
            "Checked LEGO_PROPERTIES_FILE, database.password_properties_file, "
            "and passwords.properties next to app.yaml. "
            "A password written in app.yaml is used only when it is not a ${…} alias."
        )
    props = load_properties(path)
    missing = sorted({a or b for a, b in PLACEHOLDER.findall(text) if (a or b) not in props})
    if missing:
        raise ValueError("Not in %s: %s." % (path, ", ".join(missing)))
    log.info("database connection: %d placeholder(s) filled from %s", len(PLACEHOLDER.findall(text)), path)

    def one(m: re.Match) -> str:
        v = props[m.group(1) or m.group(2)]
        return quote_plus(v) if encode else v
    return PLACEHOLDER.sub(one, text)


def odbc_url(connection_string: str) -> str:
    return "mssql+pyodbc:///?odbc_connect=" + quote_plus(connection_string)
