"""${key} placeholders in the database connection, filled from a passwords.properties file, as Seek does.

    database:
      connection_string: "DRIVER={ODBC Driver 17 for SQL Server};SERVER=${lego_db_server};DATABASE=CdsApps;UID=lego;PWD=${web};TrustServerCertificate=yes"
      password_properties_file: "/ubs/blue/cds/cds.password.properties"     # optional

The file (Java .properties: ``key=value`` a line, ``#`` or ``!`` comments) is LEGO_PROPERTIES_FILE when set,
else ``database.password_properties_file`` (absolute, or relative to the config folder), else
``config/passwords.properties``. It is read only when a placeholder is used. Values are never logged.
"""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from urllib.parse import quote_plus

log = logging.getLogger("lego.secrets")

FILE = "passwords.properties"
# Also as written inside an encoded odbc_connect=… URL.
PLACEHOLDER = re.compile(r"\$\{([A-Za-z0-9_.-]+)\}|%24%7B([A-Za-z0-9_.-]+)%7D", re.IGNORECASE)


def properties_path(config_dir: Path, configured: str | None = None) -> Path:
    raw = (os.environ.get("LEGO_PROPERTIES_FILE") or configured or "").strip()
    if not raw:
        return config_dir / FILE
    p = Path(os.path.expandvars(os.path.expanduser(raw)))
    return p if p.is_absolute() else config_dir / p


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


def fill(text: str, path: Path, *, encode: bool = False) -> str:
    """Every ${key} in ``text`` from the file; ``encode`` for a value going into a URL. A key not there is an error."""
    if not path.is_file():
        raise ValueError("The database connection uses ${…} placeholders but %s is not there "
                         "(set database.password_properties_file in config/app.yaml, or LEGO_PROPERTIES_FILE)." % path)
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
