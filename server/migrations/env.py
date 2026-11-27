"""Alembic environment: reuses the app's Database so the URL, schema mapping
and SQL Server schema creation are identical to runtime."""
from __future__ import annotations

import sys
from pathlib import Path

from alembic import context

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.settings import get_settings  # noqa: E402
from app.db.engine import Database  # noqa: E402
from app.db.tables import metadata  # noqa: E402

settings = get_settings()
db = Database(settings.database)


def run_migrations_online() -> None:
    db.ensure_schema()
    with db.engine.connect() as conn:
        context.configure(
            connection=conn,
            target_metadata=metadata,
            version_table_schema=db.schema,
            compare_type=True,
            render_as_batch=db.is_sqlite,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("Offline SQL generation is not supported; run against a database.")
run_migrations_online()
