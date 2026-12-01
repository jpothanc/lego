"""SQL Server smoke test (opt-in).

SQLite accepts some SQL that SQL Server rejects (duplicate ORDER BY columns,
GROUP BY expressions with bound parameters, ...). This runs the main read
endpoints against a real SQL Server schema and checks they all succeed.

    LEGO_TEST_MSSQL_SCHEMA=lego_perf py -m pytest tests/test_mssql_smoke.py -q

Read-only: it never writes. Skipped unless LEGO_TEST_MSSQL_SCHEMA is set.
"""
import os

import pytest

SCHEMA = os.environ.get("LEGO_TEST_MSSQL_SCHEMA")
pytestmark = pytest.mark.skipif(not SCHEMA, reason="set LEGO_TEST_MSSQL_SCHEMA to run against SQL Server")

GETS = [
    "/api/v1/me", "/api/v1/meta", "/api/v1/users",
    "/api/v1/risks?page_size=100", "/api/v1/risks?q=tls&page_size=50",
    "/api/v1/risks?overdue=true&sort=-severity,due_date", "/api/v1/risks?due_within=30",
    "/api/v1/risks?attr.regulation=SOX", "/api/v1/risks?attr.environments=prod",
    "/api/v1/risks?attr.customer_impact=true", "/api/v1/risks?unassigned=true&open=true",
    "/api/v1/risks?sort=risk_key", "/api/v1/risks?sort=-title,due_date", "/api/v1/risks?closed_within=30",
    "/api/v1/dashboard/summary", "/api/v1/dashboard/summary?severity=CRITICAL&region=EMEA",
    "/api/v1/applications?page_size=500", "/api/v1/applications?sort=swci", "/api/v1/applications?sort=-overdue",
    "/api/v1/audit?page_size=100", "/api/v1/audit?q=RSK", "/api/v1/audit/facets",
    "/api/v1/admin/users", "/api/v1/admin/roles", "/api/v1/imports", "/api/v1/views",
    "/api/v1/teams", "/api/v1/admin/teams", "/api/v1/risks?team=none", "/api/v1/risks?my_teams=true",
    "/api/v1/risks?sort=-inherent_score", "/api/v1/risks?sort=residual_score", "/api/v1/risks?sort=accepted_until",
    "/api/v1/risks?score_min=12&likelihood=4,5", "/api/v1/risks?awaiting_approval=true", "/api/v1/risks?accepted_within=30",
    "/api/v1/risks?unscored=true", "/api/v1/me/work", "/api/v1/inbox", "/api/v1/inbox/count",
    "/api/v1/teams/overview", "/api/v1/explorer", "/api/v1/tower", "/api/v1/team", "/api/v1/team?days=30", "/api/v1/scores", "/api/v1/scores?period=2026", "/api/v1/scores/mine", "/api/v1/admin/mail/log", "/api/v1/admin/mail/log?days=17&q=a&kind=work&status=sent", "/api/v1/admin/mail/log?since=2026-01-01&until=2026-12-31", "/api/v1/admin/mail/sample/work", "/api/v1/admin/notifications/settings", "/api/v1/initiatives/board", "/api/v1/work/mine", "/api/v1/work/overview", "/api/v1/work/items", "/api/v1/work/contacts",
    "/api/v1/risks?sort=team", "/api/v1/risks/key/RSK-000001",
]


@pytest.fixture(scope="module")
def mssql_client():
    from fastapi.testclient import TestClient
    from app.core.settings import load_settings
    from app.db.engine import Database
    from app.main import create_app
    s = load_settings()
    s.database.schema_name = SCHEMA
    s.auth.mode = "dev"
    return TestClient(create_app(s, Database(s.database)))


@pytest.mark.parametrize("url", GETS)
def test_endpoint_works_on_sql_server(mssql_client, url):
    r = mssql_client.get(url)
    assert r.status_code == 200, (url, r.text[:300])


def test_first_application_360(mssql_client):
    app = mssql_client.get("/api/v1/applications?page_size=1").json()["items"][0]
    assert mssql_client.get("/api/v1/applications/%d/overview" % app["id"]).status_code == 200


def test_trend_is_consistent(mssql_client):
    k = mssql_client.get("/api/v1/dashboard/summary").json()
    last = k["trend"][-1]
    # Backlog at the end of the current month (today) equals the open+parked count
    # of everything raised and not yet closed.
    open_now = mssql_client.get("/api/v1/risks?page_size=1").json()["total"] - \
        mssql_client.get("/api/v1/risks?page_size=1&closed_within=100000").json()["total"]
    assert last["open"] == open_now
