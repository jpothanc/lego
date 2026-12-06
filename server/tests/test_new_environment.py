"""A new environment: tables from nothing, settings in the database, configuration and sample data from files."""
import json
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, insert, select

from app.core.settings import Settings, load_settings
from app.db import build, datafiles
from app.db.engine import Database
from app.db.tables import app_setting, app_user, audit_event, initiative_item, metadata, notification_setting, swci_score, work_priority
from app.main import create_app
from tests.conftest import as_user


@pytest.fixture()
def empty(settings):
    d = Database(settings.database)
    assert build.create_empty(d)
    return d


# ── tables ────────────────────────────────────────────────────────────────

def test_empty_database_gets_everything_once(empty):
    assert build.version(empty) == build.head()
    assert build.create_empty(empty) is False
    with empty.read() as c:
        assert all(c.execute(select(func.count()).select_from(t)).scalar() == 0 for t in metadata.tables.values())


def test_sql_script_is_current():
    """Fails when the tables or migrations change: run manage.py schema-sql."""
    f = datafiles.ROOT.parent / "schema" / "lego_schema.sql"
    sql = f.read_text(encoding="utf-8")
    assert sql == build.script()
    assert "NTEXT" not in sql and "trg_audit_event_immutable" in sql and "N'%s'" % build.head() in sql
    assert sql.count(" DATE ") == sum(c.type.__class__.__name__ == "Date" for t in metadata.tables.values() for c in t.columns) > 0
    assert sql.count("CREATE TABLE [lego]") == len(metadata.tables) + 1
    assert "[x1].app_user" in build.script("x1") and "[lego]" not in build.script("x1")
    with pytest.raises(SystemExit):
        build.script("a]; DROP TABLE x")


# ── sign-in ───────────────────────────────────────────────────────────────

def test_safe_by_default(monkeypatch, db, settings):
    monkeypatch.delenv("LEGO_AUTH_MODE")
    s = load_settings()
    assert s.auth.mode == "header" and s.auth.bootstrap_admins == []
    s.database = settings.database
    c = TestClient(create_app(s, db))
    assert c.get("/api/v1/me").status_code == 401
    # the development admin is in the database, and still can't be signed in as
    assert c.get("/api/v1/me", headers={"X-User": "Dev.Admin"}).status_code == 403


def test_sign_in_can_not_be_set_in_the_database(client, db, settings):
    from app.core.context import utcnow
    for k in ("auth.mode", "directory.ldap.bind_password", "database.url"):
        assert client.patch("/api/v1/admin/settings", json={"values": {k: "dev"}}).status_code == 422
        with db.begin() as c:
            c.execute(insert(app_setting).values(key=k, value='"dev"', updated_at=utcnow(), updated_by="x"))
    s = Settings(database=settings.database)
    create_app(s, db)
    assert s.auth.mode == "header" and s.directory.ldap.bind_password == ""


# ── settings ──────────────────────────────────────────────────────────────

def test_settings_apply_at_once_and_are_audited(client, db, settings):
    r = client.get("/api/v1/admin/settings").json()
    assert "url" not in json.dumps(r["database"]) and r["defaults"]["policy.due_windows"] == [7, 15, 30]
    r2 = client.patch("/api/v1/admin/settings", json={"values": {"policy.due_windows": [60, 14], "cors_origins": ["https://lego.example.com"]}, "version": r["version"]})
    assert r2.status_code == 200 and r2.json()["values"]["policy.due_windows"] == [14, 60]
    assert client.get("/api/v1/meta").json()["policy"]["due_windows"] == [14, 60]
    assert client.get("/health", headers={"Origin": "https://lego.example.com"}).headers["access-control-allow-origin"] == "https://lego.example.com"
    assert "access-control-allow-origin" not in client.get("/health", headers={"Origin": "https://evil.example.com"}).headers
    assert client.patch("/api/v1/admin/settings", json={"values": {"features.risks": False}, "version": r["version"]}).status_code == 409
    with db.read() as c:
        ch = json.loads(c.execute(select(audit_event.c.changes).where(audit_event.c.entity_type == "settings")).scalar())
    assert {x["field"] for x in ch} == {"policy.due_windows", "cors_origins"}
    # another server process picks it up
    s = Settings(database=settings.database)
    other = create_app(s, db)
    assert s.policy.due_windows == [14, 60]
    # back to the default: nothing stored, and the other one follows
    client.patch("/api/v1/admin/settings", json={"values": {"policy.due_windows": [7, 15, 30]}})
    other.state.services.config.refresh()
    assert s.policy.due_windows == [7, 15, 30]
    with db.read() as c:
        assert [x[0] for x in c.execute(select(app_setting.c.key))] == ["cors_origins"]


@pytest.mark.parametrize("k,v", [("policy.due_windows", []), ("policy.due_windows", [7, 7]), ("policy.due_windows", [True]), ("features.risks", "yes"),
                                 ("cors_origins", ["*"]), ("cors_origins", ["https://a.b/path"]), ("directory.provider", "x"),
                                 ("directory.ldap.url", "http://x"), ("directory.ldap.search_filter", "(a=b)"), ("directory.ldap.page_size", 0), ("nope", 1)])
def test_settings_are_checked(client, k, v):
    r = client.patch("/api/v1/admin/settings", json={"values": {k: v}})
    assert r.status_code == 422 and r.json()["error"]["details"][0]["field"] == k


def test_settings_are_for_admins_and_the_server_wins(client, monkeypatch):
    for u, roles in (("x", ["risk_lead"]), ("y", ["swci_lead"])):
        assert client.get("/api/v1/admin/settings", headers=as_user(u, roles)).status_code == 403
        assert client.patch("/api/v1/admin/settings", json={"values": {}}, headers=as_user(u, roles)).status_code == 403
    monkeypatch.setenv("LEGO_LDAP_URL", "ldaps://fixed")
    assert client.get("/api/v1/admin/settings").json()["locked"] == {"directory.ldap.url": "LEGO_LDAP_URL"}
    assert client.patch("/api/v1/admin/settings", json={"values": {"directory.ldap.url": "ldaps://other"}}).status_code == 422


def test_works_before_the_migration(db, settings):
    with db.begin() as c:
        c.exec_driver_sql("DROP TABLE app_setting")
    assert TestClient(create_app(settings, db)).get("/api/v1/me").status_code == 200


# ── data folder ───────────────────────────────────────────────────────────

def _rows(db, t):
    with db.read() as c:
        return [dict(r) for r in c.execute(select(t).order_by(*t.primary_key.columns)).mappings()]


def test_shipped_files_load_and_come_back_the_same(empty, tmp_path):
    r = datafiles.load(empty, sample=True, shift=False)
    assert r["sets"] == ["config", "sample"] and r["rows"]["initiative_item"] > 100
    datafiles.export(empty, tmp_path)
    for s in datafiles.SETS:
        for f in (datafiles.ROOT / s).glob("*.csv"):
            assert (tmp_path / s / f.name).read_bytes().replace(b"\r\n", b"\n") == f.read_bytes().replace(b"\r\n", b"\n"), f.name
    n = _rows(empty, notification_setting)[0]
    assert not n["email_enabled"] and not n["enabled"] and not n["base_url"]
    for again in (True, False):
        with pytest.raises(datafiles.DataError):
            datafiles.load(empty, sample=again)


def test_shipped_files_hold_nothing_private():
    for f in datafiles.ROOT.rglob("*.csv"):
        t = f.read_text(encoding="utf-8-sig")
        assert set(re.findall(r"[\w.+-]+@([\w-]+\.[\w.]+)", t)) <= {"example.internal", "example.com"}, f
        assert not re.search(r"password\s*=|pwd=|webhook\.office|://[^/\s]+:[^/\s]+@", t, re.I), f
    assert "dev.admin" not in [x.split(",")[0] for x in (datafiles.ROOT / "sample/app_user.csv").read_text(encoding="utf-8-sig").splitlines()]


def test_config_first_sample_later_people_kept(empty, settings):
    from app.core.context import utcnow
    with empty.begin() as c:
        c.execute(insert(app_user).values(user_id="b.lee", display_name="The real one", role="admin", active=True, created_at=utcnow(), created_by="x",
                                          updated_at=utcnow(), updated_by="x", version=1))
    assert datafiles.load(empty)["sets"] == ["config"]
    assert datafiles.load(empty, sample=True)["sets"] == ["sample"]
    assert [x["display_name"] for x in _rows(empty, app_user) if x["user_id"] == "b.lee"] == ["The real one"]
    c = TestClient(create_app(settings, empty))
    assert c.get("/api/v1/explorer").status_code == 200 and c.get("/api/v1/work/mine", headers={"X-User": "e.novak"}).status_code == 200


def _copy(tmp_path):
    import shutil
    shutil.copytree(datafiles.ROOT, tmp_path / "d")
    return tmp_path / "d"


def test_sample_dates_move_by_whole_weeks(empty, tmp_path):
    root = _copy(tmp_path)
    datafiles.load(empty, root, sample=True, shift=False)
    was = _rows(empty, work_priority)[0], next(x for x in _rows(empty, initiative_item) if "expires_on" in x["attributes"])
    other = Database(empty.cfg)
    build.create_empty(other)
    (root / "sample" / "manifest.json").write_text(json.dumps({"as_of": (date.today() - timedelta(days=24)).isoformat()}))
    assert datafiles.load(other, root, sample=True)["weeks"] == 3
    now = _rows(other, work_priority)[0], next(x for x in _rows(other, initiative_item) if "expires_on" in x["attributes"])
    assert now[0]["due_date"] - was[0]["due_date"] == timedelta(days=21) and now[0]["assigned_at"] - was[0]["assigned_at"] == timedelta(days=21)
    a, b = (json.loads(x["attributes"])["expires_on"] for x in (was[1], now[1]))
    assert date.fromisoformat(b) - date.fromisoformat(a) == timedelta(days=21)
    assert _rows(other, swci_score) == []       # worked out again from the moved work


@pytest.mark.parametrize("file,change,says", [
    ("sample/work_priority.csv", lambda t: re.sub(r"2026-12-\d\d", "31/12/2026", t, count=1), "not a date like"),
    ("sample/app_user.csv", lambda t: t + "x.y,X,,user,,maybe,,,,,,,\n", "should be yes or no"),
    ("sample/app_user.csv", lambda t: t + "B.LEE,Twice,,user,,yes,,,,,,,\n", "the same user_id"),
    ("sample/app_user.csv", lambda t: t + "dev.admin,D,,admin,,yes,,,,,,,\n", "development sign-in"),
    ("sample/app_user.csv", lambda t: t + "x.y,X,user\n", "cells, but"),
    ("sample/app_user.csv", lambda t: t + "x.y,,,user,,yes,,,,,,,\n", "display_name is required"),
    ("sample/app_user.csv", lambda t: t + "x.y,%s,,user,,yes,,,,,,,\n" % ("X" * 300), "at most 200 fit"),
    ("sample/team_member.csv", lambda t: t.replace("b.lee", "nobody", 1), "user_id nobody is not in app_user.csv"),
    ("sample/initiative_item.csv", lambda t: t.replace('"{', '"{{', 1), "not valid JSON"),
    ("config/status.csv", lambda t: t.replace("code,", "kode,", 1), "unknown or repeated column kode"),
    ("config/app_setting.csv", lambda t: t + "auth.mode,\"\"\"dev\"\"\",,\n", "not a setting"),
    ("config/made_up.csv", lambda t: "a\n1\n", "not a table"),
])
def test_bad_files_say_where_and_load_nothing(empty, tmp_path, file, change, says):
    root = _copy(tmp_path)
    f = root / file
    f.write_text(change(f.read_text(encoding="utf-8-sig") if f.exists() else ""), encoding="utf-8")
    with pytest.raises(datafiles.DataError) as e:
        datafiles.load(empty, root, sample=True)
    assert says in str(e.value) and f.stem in str(e.value)
    with empty.read() as c:
        assert all(c.execute(select(func.count()).select_from(t)).scalar() == 0 for t in metadata.tables.values())


def test_new_rows_need_little(empty, tmp_path):
    root = _copy(tmp_path)
    for name, row in (("app_user", "x.y,Xenia Müller,,swci_lead,,yes,,,,,,,"), ):
        f = root / "sample" / (name + ".csv")
        f.write_text(f.read_text(encoding="utf-8-sig") + row + "\n", encoding="utf-8-sig")
    f = root / "sample" / "team.csv"
    head = f.read_text(encoding="utf-8-sig").splitlines()[0].split(",")
    f.write_text(f.read_text(encoding="utf-8-sig") + ",".join({"code": "new", "name": "New stream"}.get(h, "") for h in head) + "\n", encoding="utf-8-sig")
    assert datafiles.load(empty, root, sample=True, check_only=True)["rows"]["app_user"] and not _rows(empty, app_user)
    datafiles.load(empty, root, sample=True)
    assert next(x for x in _rows(empty, app_user) if x["user_id"] == "x.y")["display_name"] == "Xenia Müller"
    t = next(x for x in _rows(empty, metadata.tables["team"]) if x["code"] == "new")
    assert t["id"] and t["active"] and t["created_by"] == "system:data"


def test_secrets_stay_out_of_an_export(db, tmp_path):
    from sqlalchemy import update
    from app.core.context import utcnow
    with db.begin() as c:
        c.execute(update(notification_setting).values(smtp_password="s3cret-pw", teams_webhook_url="https://hook.example/s3cret", email_enabled=True, base_url="https://real.example"))
        c.execute(insert(app_setting), [{"key": k, "value": v, "updated_at": utcnow(), "updated_by": "x"} for k, v in
                                        (("directory.ldap.bind_dn", '"CN=svc"'), ("features.risks", "true"))])
    datafiles.export(db, tmp_path)
    all_ = "".join(f.read_text(encoding="utf-8-sig") for f in tmp_path.rglob("*.csv"))
    assert "s3cret" not in all_ and "real.example" not in all_ and "CN=svc" not in all_ and "features.risks" in all_


# ── evidence ──────────────────────────────────────────────────────────────

def test_evidence_is_in_the_database(client, db, tmp_path, monkeypatch):
    monkeypatch.setenv("LEGO_EVIDENCE_DIR", str(tmp_path))
    app = client.post("/api/v1/applications", json={"swci": "S-EV", "name": "A"}).json()
    r = client.post("/api/v1/risks", json={"title": "t", "category_code": "OPS", "severity_code": "LOW", "application_ids": [app["id"]]}).json()
    body = bytes(range(256)) * 40
    up = client.post("/api/v1/risks/%d/evidence/files" % r["id"], files={"file": ("prüfung.pdf", body, "application/pdf")}).json()
    assert not list(tmp_path.iterdir())
    d = client.get(up["download_path"])
    assert d.content == body and "pr%C3%BCfung.pdf" in d.headers["content-disposition"]
    assert client.delete("/api/v1/risks/%d/evidence/%d" % (r["id"], up["id"])).status_code == 204
    with db.read() as c:
        assert c.execute(select(func.count()).select_from(metadata.tables["risk_evidence_file"])).scalar() == 0
