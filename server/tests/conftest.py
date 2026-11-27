import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.settings import load_settings  # noqa: E402
from app.db import seed  # noqa: E402
from app.db.engine import Database  # noqa: E402
from app.db.tables import metadata  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture()
def settings():
    s = load_settings()
    s.database.url = "sqlite://"
    s.auth.mode = "dev"
    return s


@pytest.fixture()
def db(settings):
    d = Database(settings.database)
    metadata.create_all(d.engine)
    seed.seed_config(d)
    return d


@pytest.fixture()
def seeded(db):
    seed.seed_samples(db, n_risks=60)
    return db


def _client(settings, db):
    return TestClient(create_app(settings, db))


@pytest.fixture()
def client(settings, db):
    return _client(settings, db)


@pytest.fixture()
def sclient(settings, seeded):
    return _client(settings, seeded)


def as_user(user, roles):
    return {"X-User": user, "X-Roles": ",".join(roles)}
