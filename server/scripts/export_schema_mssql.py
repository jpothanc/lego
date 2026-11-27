"""Emit a full SQL Server DDL script for the Lego schema (empty database).

Usage (from server/):
  .venv\\Scripts\\python scripts/export_schema_mssql.py
  .venv\\Scripts\\python scripts/export_schema_mssql.py --schema lego --out deploy/lego_full_schema_mssql.sql

Preferred for most environments: point UAT at an empty DB and run
  manage.py migrate
This script is for DBAs who need a single .sql file (SSMS / sqlcmd).
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy.dialects import mssql  # noqa: E402
from sqlalchemy.schema import CreateIndex, CreateTable  # noqa: E402

from app.db.tables import metadata  # noqa: E402

# Keep in sync with `alembic heads`
ALEMBIC_HEAD = "0016"


def _compile(ddl, dialect) -> str:
    return str(ddl.compile(dialect=dialect)).strip()


def render(schema: str = "lego", head: str = ALEMBIC_HEAD) -> str:
    dialect = mssql.dialect()
    lines: list[str] = []
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines += [
        "/*",
        " * Lego - full SQL Server schema (platform)",
        f" * Generated: {ts}",
        f" * Target schema: [{schema}]",
        f" * Alembic head: {head}",
        " *",
        " * Apply to an EMPTY database (UAT / new env):",
        " *   sqlcmd -S <server> -d <database> -E -i lego_full_schema_mssql.sql",
        " *",
        " * Creates objects only (no seed / config / sample data).",
        " * After apply, run:  manage.py seed --config-only",
        " * (or full seed on non-prod) and start the API.",
        " *",
        " * For an existing DB that already has older Lego objects, prefer",
        " *   manage.py migrate",
        " * instead of this script.",
        " */",
        "",
        f"IF SCHEMA_ID(N'{schema}') IS NULL EXEC(N'CREATE SCHEMA [{schema}]');",
        "GO",
        "",
    ]

    # Temporarily qualify every table with the target schema for DDL rendering.
    originals: list[tuple] = []
    try:
        for table in metadata.tables.values():
            originals.append((table, table.schema))
            table.schema = schema

        for table in metadata.sorted_tables:
            lines.append(f"-- --- {table.name} ---")
            lines.append(_compile(CreateTable(table), dialect) + ";")
            lines.append("GO")
            lines.append("")
            for idx in sorted(table.indexes, key=lambda i: i.name or ""):
                lines.append(_compile(CreateIndex(idx), dialect) + ";")
                lines.append("GO")
                lines.append("")

        # Alembic version stamp so future manage.py migrate is a no-op.
        lines += [
            f"-- --- alembic_version (stamp {head}) ---",
            f"IF OBJECT_ID(N'[{schema}].[alembic_version]', N'U') IS NULL",
            "BEGIN",
            f"  CREATE TABLE [{schema}].[alembic_version] (",
            "    version_num VARCHAR(32) NOT NULL,",
            f"    CONSTRAINT pk_alembic_version PRIMARY KEY (version_num)",
            "  );",
            "END;",
            "GO",
            "",
            f"DELETE FROM [{schema}].[alembic_version];",
            f"INSERT INTO [{schema}].[alembic_version] (version_num) VALUES (N'{head}');",
            "GO",
            "",
            "PRINT N'Lego schema applied.';",
            "GO",
            "",
        ]
    finally:
        for table, sch in originals:
            table.schema = sch

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Export Lego SQL Server DDL")
    ap.add_argument("--schema", default="lego")
    ap.add_argument("--head", default=ALEMBIC_HEAD, help="Alembic revision to stamp")
    ap.add_argument("--out", default=str(ROOT / "deploy" / "lego_full_schema_mssql.sql"))
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    sql = render(schema=args.schema, head=args.head)
    out.write_text(sql, encoding="utf-8")
    print(f"Wrote {out} ({len(sql.splitlines())} lines, schema={args.schema}, head={args.head})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
