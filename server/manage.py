"""Lego admin CLI.

    python manage.py migrate            # create the tables, or upgrade them
    python manage.py data load          # lists, statuses, templates from data/config (--sample: data/sample too)
    python manage.py data export        # write data/config and data/sample from this database
    python manage.py add-admin LOGIN    # let somebody in as Admin
    python manage.py schema-sql         # all tables as one script, schema/lego_schema.sql
    python manage.py seed               # default lifecycle/lookups/fields + sample data
    python manage.py seed --config-only # just the configuration, no sample risks
    python manage.py seed --reset       # wipe Lego data first (asks for confirmation)
    python manage.py snapshot           # record today's risk snapshot
    python manage.py expire-acceptances # send lapsed acceptances / deferrals back for review
    python manage.py work-reminders     # email reminders for prioritised work (--dry-run to only count)
    python manage.py notify             # evaluate reminder / escalation rules
    python manage.py notify --dry-run   # match + log without sending
    python manage.py reports            # run due report schedules
    python manage.py reports --dry-run  # scheduled reports without sending
    python manage.py demo [--reset]     # small data set in its own schema, lego_demo
    python manage.py serve [--port N]   # run the API (dev reload)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def _env():
    """Settings as the API would see them, and the database."""
    from app.core.settings import get_settings
    from app.db.engine import Database
    from app.services.config_service import ConfigService
    s = get_settings()
    db = Database(s.database)
    ConfigService(db, s)
    return s, db


def cmd_migrate(_args) -> int:
    from app.core.settings import get_settings
    from app.db import build
    from app.db.engine import Database
    if build.create_empty(Database(get_settings().database)):
        print("Created every table, version %s. Next: manage.py data load" % build.head())
        return 0
    from alembic import command
    from alembic.config import Config
    cfg = Config(str(HERE / "alembic.ini"))
    cfg.set_main_option("script_location", str(HERE / "migrations"))
    command.upgrade(cfg, "head")
    print("Database is at the latest schema.")
    return 0


def cmd_seed(args) -> int:
    from app.core.settings import get_settings
    from app.db.engine import Database
    from app.db import seed
    db = Database(get_settings().database)
    if args.reset:
        if not args.yes:
            ans = input("This deletes ALL Lego data in %s. Type 'reset' to continue: " % (db.schema or db.cfg.url))
            if ans.strip() != "reset":
                print("Cancelled.")
                return 1
        seed.reset(db)
    if not seed.is_empty(db):
        print("Database already has configuration; use --reset to start over.")
        return 1
    seed.seed_config(db)
    print("Seeded lifecycle, severities, categories, tags and custom fields.")
    if not args.config_only:
        seed.seed_samples(db)
        print("Seeded sample applications and risks.")
    return 0


def cmd_schema_sql(args) -> int:
    """Write every table as one SQL Server script."""
    from app.db import build
    out = Path(args.out) if args.out else HERE.parent / "schema" / "lego_schema.sql"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build.script(args.schema), encoding="utf-8", newline="\n")
    print("Wrote %s (version %s)." % (out, build.head()))
    return 0


def cmd_dump_sql(args) -> int:
    """Every table and every row as one SQL Server script, to start a new database from this one."""
    from app.core.settings import get_settings
    from app.db import build, dump
    from app.db.engine import Database
    db = Database(get_settings().database)
    if db.is_sqlite:
        print("dump-sql reads a SQL Server database; this one is sqlite.")
        return 1
    if build.version(db) != build.head():
        print("This database is not at version %s. Run manage.py migrate first." % build.head())
        return 1
    out = Path(args.out) if args.out else HERE.parent / "schema" / "lego_full.sql"
    body, counts = dump.script(db, args.schema or db.schema or "lego", args.database or None)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(body, encoding="utf-8", newline="\n")
    print("Wrote %s: %d rows in %d tables (version %s)." % (out, sum(counts.values()), sum(1 for n in counts.values() if n), build.head()))
    print("It holds people's names, emails and password hashes; don't commit or share it.")
    return 0


def cmd_schema_doc(_args) -> int:
    from app.db import describe
    for f in describe.write():
        print("Wrote %s" % f)
    return 0


def cmd_data(args) -> int:
    from app.core.settings import get_settings
    from app.db import build, datafiles
    from app.db.engine import Database
    db = Database(get_settings().database)
    root = Path(args.dir).resolve() if args.dir else datafiles.ROOT
    if build.version(db) != build.head():
        print("This database is not at version %s. Run manage.py migrate first." % build.head())
        return 1
    if args.what == "export":
        sets = [s for s in datafiles.SETS if not args.only or s == args.only]
        have = [s for s in sets if (root / s).is_dir() and any((root / s).glob("*.csv"))]
        if have and not args.yes:
            print("%s already has files; export replaces them. Add --yes to go ahead." % ", ".join(str(root / s) for s in have))
            return 1
        n = datafiles.export(db, root, sets)
        print("Wrote %d rows in %d files to %s" % (sum(n.values()), len(n), root))
        return 0
    try:
        r = datafiles.load(db, root, sample=args.sample, shift=not args.keep_dates, check_only=args.check)
    except datafiles.DataError as e:
        print("Nothing was loaded.\n" + str(e))
        return 1
    print("%s %d rows in %d tables (%s)." % ("These files are fine:" if args.check else "Loaded", sum(r["rows"].values()), len(r["rows"]), " + ".join(r["sets"])))
    if r["weeks"]:
        print("Sample dates moved %d weeks forward." % r["weeks"])
    if not args.check:
        if args.sample:
            s, db = _env()
            from app.services.scores import Scores
            from app.services.work_priority import WorkPriorities
            Scores(db, WorkPriorities(db, s)).freeze_due()
        print("Email is off. Turn it on in Administration > Email.")
    return 0


def cmd_add_admin(args) -> int:
    from sqlalchemy import func, insert, select, update
    from app.core.context import utcnow
    from app.db.tables import app_user
    from app.services import audit
    from app.services.user_service import USER_ID_RE
    _, db = _env()
    uid, now = args.login.strip().lower(), utcnow()
    if not USER_ID_RE.match(uid) or uid == "dev.admin":
        print("Not a login people can have: %s" % args.login)
        return 1
    with db.begin() as conn:
        row = conn.execute(select(app_user).where(func.lower(app_user.c.user_id) == uid)).mappings().first()
        if row:
            conn.execute(update(app_user).where(app_user.c.id == row["id"]).values(
                role="admin", active=True, updated_at=now, updated_by="system:cli", version=row["version"] + 1))
        else:
            conn.execute(insert(app_user).values(user_id=uid, display_name=args.name or uid, email=args.email, role="admin", active=True, created_at=now,
                                                 created_by="system:cli", updated_at=now, updated_by="system:cli", version=1))
        audit.write(conn, actor="system:cli", entity_type="user", entity_id=uid, action="updated" if row else "created",
                    changes=[{"field": "role", "old": row["role"] if row else None, "new": "admin"}], reason="manage.py add-admin")
    print("%s is an Admin." % uid)
    return 0


def cmd_reset_password(args) -> int:
    """Clear someone's password (by login name or user id): they choose a new one at their next sign-in."""
    from sqlalchemy import delete, func, or_, select, update
    from app.db.tables import app_user, user_session
    from app.services import audit
    _, db = _env()
    who = args.login.strip().lower()
    with db.begin() as conn:
        row = conn.execute(select(app_user).where(or_(app_user.c.login_name == who, func.lower(app_user.c.user_id) == who))).mappings().first()
        if not row:
            print("Nobody has the login %s" % args.login)
            return 1
        conn.execute(update(app_user).where(app_user.c.id == row["id"]).values(password_hash=None, password_set_at=None, failed_logins=0, locked_until=None))
        conn.execute(delete(user_session).where(user_session.c.user_id == row["user_id"].lower()))
        audit.write(conn, actor="system:cli", entity_type="user", entity_id=row["user_id"], action="password_reset", reason="manage.py reset-password")
    print("%s (%s) chooses a new password at their next sign-in." % (row["login_name"] or row["user_id"], row["display_name"]))
    return 0


def cmd_seed_initiatives(_args) -> int:
    from app.core.settings import get_settings
    from app.db.engine import Database
    from app.db import seed
    summary = seed.seed_initiatives(Database(get_settings().database))
    print("Initiatives: %(initiatives)d (new %(created)d) · risk links: %(links)d" % summary)
    return 0


def cmd_snapshot(_args) -> int:
    from app.core.settings import get_settings
    from app.db.engine import Database
    from app.services.analytics import Analytics
    s, db = _env()
    n = Analytics(db, s).take_snapshot()
    print("Snapshot rows written: %d" % n)
    return 0


def cmd_expire(_args) -> int:
    from app.core.settings import get_settings
    from app.db.engine import Database
    from app.services.approval_service import ApprovalService
    from app.services.risk_service import RiskService
    s, db = _env()
    n = ApprovalService(db, s, RiskService(db, s)).expire_due()
    print("Acceptances expired: %d" % n)
    return 0


def cmd_work(args) -> int:
    from app.core.settings import get_settings
    from app.db.engine import Database
    from app.services.work_priority import WorkPriorities
    s, db = _env()
    r = WorkPriorities(db, s).reminders(dry_run=args.dry_run)
    print(r if r["enabled"] else "Email is turned off in Administration > Email; nothing sent.")
    return 2 if r["failed"] else 0


def cmd_notify(args) -> int:
    import json
    from app.core.settings import get_settings
    from app.db.engine import Database
    from app.services.notify_service import NotifyService
    s, db = _env()
    summary = NotifyService(db, s).run(
        dry_run=args.dry_run, force=args.force, actor="system:notify")
    print(json.dumps(summary, indent=2, default=str))
    if summary.get("failed"):
        return 2
    if summary.get("disabled") and not args.dry_run:
        return 1
    return 0


def cmd_reports(args) -> int:
    import json
    from app.core.settings import get_settings
    from app.db.engine import Database
    from app.services.report_service import ReportService
    s, db = _env()
    summary = ReportService(db, s).run_due_schedules(
        dry_run=args.dry_run, force=args.force)
    print(json.dumps(summary, indent=2, default=str))
    failed = [r for r in summary.get("ran", []) if r.get("status") == "failed"]
    return 2 if failed else 0


def cmd_demo(args) -> int:
    import runpy
    print("Demo ready in schema lego_demo: " + runpy.run_path(str(HERE / "scripts" / "demo_data.py"))["add_history" if args.history else "add_stream" if args.streams else "build"](*([] if args.history or args.streams else [args.reset])))
    print("Run the app on it with LEGO_DB_SCHEMA=lego_demo (demo.bat does).")
    return 0


def cmd_scores(_args) -> int:
    from app.core.settings import get_settings
    from app.db.engine import Database
    from app.services.scores import Scores
    from app.services.work_priority import WorkPriorities
    s, db = _env()
    print("Scores frozen: %d" % Scores(db, WorkPriorities(db, s)).freeze_due())
    return 0


def cmd_serve(args) -> int:
    import uvicorn
    from app.core.settings import get_settings
    if get_settings().auth.mode == "dev" and args.host not in ("127.0.0.1", "localhost", "::1"):
        print("LEGO_AUTH_MODE=dev lets anyone be an admin, so it only runs on this machine (not on %s)." % args.host)
        return 1
    uvicorn.run("app.main:get_app", factory=True, host=args.host, port=args.port, reload=args.reload,
                app_dir=str(HERE))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="manage.py", description="Lego admin CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate").set_defaults(fn=cmd_migrate)
    sp = sub.add_parser("seed")
    sp.add_argument("--reset", action="store_true")
    sp.add_argument("--yes", action="store_true", help="skip the reset confirmation")
    sp.add_argument("--config-only", action="store_true")
    sp.set_defaults(fn=cmd_seed)
    sub.add_parser("seed-initiatives", help="Add / refresh focused initiative mock data on existing risks").set_defaults(fn=cmd_seed_initiatives)
    ss = sub.add_parser("schema-sql", help="Write all tables as one SQL Server script")
    ss.add_argument("--schema", default="lego")
    ss.add_argument("--out", default=None, help="Output .sql path (default: schema/lego_schema.sql)")
    ss.set_defaults(fn=cmd_schema_sql)
    dq = sub.add_parser("dump-sql", help="Every table and every row as one SQL Server script, to start a new database from this one")
    dq.add_argument("--database", default="CdsApps", help="database the script creates if missing and uses ('' = the one sqlcmd -d connects to)")
    dq.add_argument("--schema", default=None, help="schema in the new database (default: the same as this one)")
    dq.add_argument("--out", default=None, help="Output .sql path (default: schema/lego_full.sql)")
    dq.set_defaults(fn=cmd_dump_sql)
    sub.add_parser("schema-doc", help="Write the schema and configuration reference, docs/schema.md and .html").set_defaults(fn=cmd_schema_doc)
    da = sub.add_parser("data", help="Carry the configuration and sample data between environments (folder data/)")
    da.add_argument("what", choices=["export", "load"])
    da.add_argument("--sample", action="store_true", help="load: the sample data too. Never in production")
    da.add_argument("--check", action="store_true", help="load: only check the files")
    da.add_argument("--keep-dates", action="store_true", help="load: leave the sample dates as they are")
    da.add_argument("--only", choices=["config", "sample"], help="export: just this folder")
    da.add_argument("--yes", action="store_true", help="export: replace the files that are there")
    da.add_argument("--dir", help="another folder than data/")
    da.set_defaults(fn=cmd_data)
    ad = sub.add_parser("add-admin", help="Let somebody in as Admin (the first one, or when locked out)")
    ad.add_argument("login")
    ad.add_argument("--name")
    ad.add_argument("--email")
    ad.set_defaults(fn=cmd_add_admin)
    rpw = sub.add_parser("reset-password", help="Clear someone's password; they choose a new one at their next sign-in")
    rpw.add_argument("login", help="Login name or user id")
    rpw.set_defaults(fn=cmd_reset_password)
    sub.add_parser("snapshot").set_defaults(fn=cmd_snapshot)
    sub.add_parser("expire-acceptances").set_defaults(fn=cmd_expire)
    wr = sub.add_parser("work-reminders", help="Email reminders for prioritised work")
    wr.add_argument("--dry-run", action="store_true")
    wr.set_defaults(fn=cmd_work)
    nv = sub.add_parser("notify", help="Run reminder / escalation rules (configure in Administration)")
    nv.add_argument("--dry-run", action="store_true", help="match and log without sending")
    nv.add_argument("--force", action="store_true", help="run even when notifications are disabled")
    nv.set_defaults(fn=cmd_notify)
    rp = sub.add_parser("reports", help="Run due report schedules (configure under Reports)")
    rp.add_argument("--dry-run", action="store_true")
    rp.add_argument("--force", action="store_true", help="run all enabled schedules now")
    rp.set_defaults(fn=cmd_reports)
    dm = sub.add_parser("demo", help="Small data set to try the life cycle, in its own schema lego_demo")
    dm.add_argument("--reset", action="store_true", help="clear lego_demo first")
    dm.add_argument("--history", action="store_true", help="only add sample past quarters, for the scorecard")
    dm.add_argument("--streams", action="store_true", help="only add the second stream, with its own people and initiatives")
    dm.set_defaults(fn=cmd_demo)
    sub.add_parser("scores", help="Fix the scores of periods that have ended (the API also does this by itself)").set_defaults(fn=cmd_scores)
    sv = sub.add_parser("serve")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=5080)
    sv.add_argument("--reload", action="store_true")
    sv.set_defaults(fn=cmd_serve)
    for stream in (sys.stdout, sys.stderr):      # consoles that aren't UTF-8
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
