import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ["LEGO_AUTH_MODE"] = "dev"     # before anything reads the settings

from app.core.settings import load_settings  # noqa: E402
from app.db import seed  # noqa: E402
from app.db.engine import Database  # noqa: E402
from app.db.tables import metadata  # noqa: E402
from app.main import create_app  # noqa: E402
from app.api import fast  # noqa: E402

fast.KEEP_S = 0     # tests change rows directly; test_fast.py covers the keeping


@pytest.fixture()
def settings():
    s = load_settings()
    s.database.url = "sqlite://"
    s.auth.mode = "dev"
    s.auth.dev_user_anywhere = True     # header tests sign in as the seeded admin; test_new_environment.py covers the refusal
    s.features.risks = True      # the risk register's own tests; test_explorer.py covers it hidden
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
