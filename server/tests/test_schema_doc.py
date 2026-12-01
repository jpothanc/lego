"""docs/schema.*: complete, and current. Run manage.py schema-doc after changing tables or settings."""
import re

from app.core.settings import SERVER_DIR
from app.db import describe
from app.db.datafiles import CONFIG, SAMPLE
from app.db.tables import metadata
from app.services.config_service import ENV, KEYS

DESCRIBED = {n for _, _, ts in describe.GROUPS for n in ts}


def test_everything_has_a_meaning():
    assert DESCRIBED == set(metadata.tables) | {"alembic_version"}
    assert set(describe.SETTING) == set(KEYS) and set(CONFIG + SAMPLE) <= DESCRIBED


def test_every_variable_the_server_reads_is_listed():
    used = set()
    for f in (SERVER_DIR / "app").rglob("*.py"):
        if f.name != "describe.py":
            t = f.read_text(encoding="utf-8")
            used |= set(re.findall(r"[\"'](LEGO_[A-Z_]+)[\"']", t))
    assert used | set(ENV.values()) == {k for k, _, _ in describe.ENV}


def test_files_are_current():
    assert (describe.DOCS / "schema.md").read_text(encoding="utf-8") == describe.markdown()
    assert (describe.DOCS / "schema.html").read_text(encoding="utf-8") == describe.page()
