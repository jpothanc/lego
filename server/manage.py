"""Lego admin CLI.

    python manage.py migrate            # apply Alembic migrations (creates schema)
    python manage.py seed               # default lifecycle/lookups/fields + sample data
    python manage.py seed --config-only # just the configuration, no sample risks
    python manage.py seed --reset       # wipe Lego data first (asks for confirmation)
    python manage.py snapshot           # record today's risk snapshot
    python manage.py expire-acceptances # send lapsed acceptances / deferrals back for review
    python manage.py notify             # evaluate reminder / escalation rules
    python manage.py notify --dry-run   # match + log without sending
    python manage.py reports            # run due report schedules
    python manage.py reports --dry-run  # scheduled reports without sending
    python manage.py serve [--port N]   # run the API (dev reload)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def cmd_migrate(_args) -> int:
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
    """Write a full SQL Server DDL script for empty-DB provisioning (Dev→UAT)."""
    import runpy
    from pathlib import Path
    out = Path(args.out) if args.out else HERE / "deploy" / "lego_full_schema_mssql.sql"
    ns = runpy.run_path(str(HERE / "scripts" / "export_schema_mssql.py"))
    head = args.head or ns["ALEMBIC_HEAD"]
    out.parent.mkdir(parents=True, exist_ok=True)
    sql = ns["render"](schema=args.schema, head=head)
    out.write_text(sql, encoding="utf-8")
    print("Wrote %s (%d lines)." % (out, len(sql.splitlines())))
    print("Apply to an empty UAT database, then: manage.py seed --config-only")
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
    s = get_settings()
    n = Analytics(Database(s.database), s).take_snapshot()
    print("Snapshot rows written: %d" % n)
    return 0


def cmd_expire(_args) -> int:
    from app.core.settings import get_settings
    from app.db.engine import Database
    from app.services.approval_service import ApprovalService
    from app.services.risk_service import RiskService
    s = get_settings()
    db = Database(s.database)
    n = ApprovalService(db, s, RiskService(db, s)).expire_due()
    print("Acceptances expired: %d" % n)
    return 0


def cmd_notify(args) -> int:
    import json
    from app.core.settings import get_settings
    from app.db.engine import Database
    from app.services.notify_service import NotifyService
    s = get_settings()
    summary = NotifyService(Database(s.database), s).run(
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
    s = get_settings()
    summary = ReportService(Database(s.database), s).run_due_schedules(
        dry_run=args.dry_run, force=args.force)
    print(json.dumps(summary, indent=2, default=str))
    failed = [r for r in summary.get("ran", []) if r.get("status") == "failed"]
    return 2 if failed else 0


def cmd_serve(args) -> int:
    import uvicorn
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
    ss = sub.add_parser("schema-sql", help="Export full SQL Server DDL for empty Dev→UAT provisioning")
    ss.add_argument("--schema", default="lego")
    ss.add_argument("--head", default=None, help="Alembic revision to stamp (default: current head)")
    ss.add_argument("--out", default=None, help="Output .sql path (default: deploy/lego_full_schema_mssql.sql)")
    ss.set_defaults(fn=cmd_schema_sql)
    sub.add_parser("snapshot").set_defaults(fn=cmd_snapshot)
    sub.add_parser("expire-acceptances").set_defaults(fn=cmd_expire)
    nv = sub.add_parser("notify", help="Run reminder / escalation rules (configure in Administration)")
    nv.add_argument("--dry-run", action="store_true", help="match and log without sending")
    nv.add_argument("--force", action="store_true", help="run even when notifications are disabled")
    nv.set_defaults(fn=cmd_notify)
    rp = sub.add_parser("reports", help="Run due report schedules (configure under Reports)")
    rp.add_argument("--dry-run", action="store_true")
    rp.add_argument("--force", action="store_true", help="run all enabled schedules now")
    rp.set_defaults(fn=cmd_reports)
    sv = sub.add_parser("serve")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=5080)
    sv.add_argument("--reload", action="store_true")
    sv.set_defaults(fn=cmd_serve)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
