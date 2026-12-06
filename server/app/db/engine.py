"""Engine factory, schema mapping and dialect helpers.

All SQL goes through SQLAlchemy Core. ``Database.begin()`` yields a connection
inside one transaction: a service call either commits every write (including
its audit rows) or none.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event, func, text
from sqlalchemy.engine import Connection, Engine

from app.core.settings import DatabaseSettings


class Database:
    def __init__(self, cfg: DatabaseSettings):
        self.cfg = cfg
        self.is_sqlite = cfg.url.startswith("sqlite")
        kwargs = {"echo": cfg.echo, "future": True}
        if self.is_sqlite:
            kwargs["connect_args"] = {"check_same_thread": False}
            if ":memory:" in cfg.url or cfg.url in ("sqlite://", "sqlite:///"):
                from sqlalchemy.pool import StaticPool
                kwargs["poolclass"] = StaticPool
        else:
            kwargs.update(pool_size=cfg.pool_size, pool_pre_ping=True, fast_executemany=True)
        engine = create_engine(cfg.url, **kwargs)
        self.schema = None if self.is_sqlite else (cfg.schema_name or None)
        if self.schema:
            engine = engine.execution_options(schema_translate_map={None: self.schema})
        if self.is_sqlite:
            @event.listens_for(engine, "connect")
            def _fk_on(dbapi_conn, _rec):  # pragma: no cover - trivial
                dbapi_conn.execute("PRAGMA foreign_keys=ON")
        self.engine: Engine = engine

    @contextmanager
    def begin(self) -> Iterator[Connection]:
        """A transaction. Live updates queued in it (services/live.py) go out only after it commits."""
        from app.services import live
        pending: list = []
        with self.engine.begin() as conn:
            live.take(conn)                   # pooled connections keep .info: start clean
            try:
                yield conn
            finally:
                pending = live.take(conn)     # taken on rollback too, so they are dropped, not sent later
        live.deliver(pending)                 # reached only when the commit succeeded

    @contextmanager
    def read(self) -> Iterator[Connection]:
        with self.engine.connect() as conn:
            yield conn

    def ensure_schema(self) -> None:
        if not self.schema:
            return
        with self.engine.begin() as conn:
            conn.execute(text(
                "IF SCHEMA_ID(:s) IS NULL EXEC('CREATE SCHEMA [' + :s + ']')"
            ), {"s": self.schema})

    def ping(self) -> bool:
        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True

    # ── dialect helpers ────────────────────────────────────────────────

    def json_value(self, column, key: str):
        """Scalar JSON lookup: JSON_VALUE on SQL Server, json_extract on SQLite."""
        path = "$.%s" % key
        if self.is_sqlite:
            return func.json_extract(column, path)
        return func.json_value(column, path)

    def json_array_contains(self, table_name: str, column_name: str, key: str, param_name: str, value):
        """WHERE fragment: the JSON array at ``key`` contains ``value``.

        ``key`` must already be validated against field definitions (it is
        interpolated into the JSON path); ``value`` is always bound."""
        path = "$.%s" % key
        col = "%s.%s" % (table_name, column_name)
        if self.is_sqlite:
            sql = "EXISTS (SELECT 1 FROM json_each(%s, '%s') je WHERE je.value = :%s)" % (col, path, param_name)
        else:
            sql = "EXISTS (SELECT 1 FROM OPENJSON(%s, '%s') je WHERE je.value = :%s)" % (col, path, param_name)
        return text(sql).bindparams(**{param_name: value})
