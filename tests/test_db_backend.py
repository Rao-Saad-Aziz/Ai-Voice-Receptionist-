"""Database layer: SQLite fallback + Postgres (Supabase) dialect support."""
import sqlite3

import pytest

from app import config, db


class FakeCursor:
    def __init__(self):
        self.queries = []

    def fetchone(self):
        return None

    def fetchall(self):
        return []


class FakeConn:
    """Minimal psycopg-like connection that records what it was asked to run."""

    def __init__(self):
        self.queries = []

    def execute(self, sql, params=()):
        self.queries.append((sql, params))
        return FakeCursor()


def test_sqlite_is_the_default_backend():
    assert db.using_postgres() is False
    assert db.adapt_sql("SELECT * FROM calls WHERE id = ?") == "SELECT * FROM calls WHERE id = ?"


def test_placeholders_are_translated_for_postgres(monkeypatch):
    monkeypatch.setattr(config, "USE_POSTGRES", True)
    assert db.adapt_sql("SELECT * FROM calls WHERE id = ?") == "SELECT * FROM calls WHERE id = %s"


def test_pg_wrapper_translates_every_statement(monkeypatch):
    monkeypatch.setattr(config, "USE_POSTGRES", True)
    fake = FakeConn()
    conn = db._PgConn(fake)

    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE "
                 "SET value = excluded.value", ("a", "b"))
    conn.executescript("CREATE TABLE a (id TEXT); CREATE TABLE b (id TEXT);")

    assert fake.queries[0] == (
        "INSERT INTO settings (key, value) VALUES (%s, %s) ON CONFLICT(key) DO UPDATE "
        "SET value = excluded.value", ("a", "b"))
    assert [sql for sql, _ in fake.queries[1:]] == ["CREATE TABLE a (id TEXT)", " CREATE TABLE b (id TEXT)"]


def test_schemas_use_the_right_auto_increment():
    assert "AUTOINCREMENT" in db.SQLITE_SCHEMA
    assert "BIGSERIAL" in db.POSTGRES_SCHEMA
    assert "AUTOINCREMENT" not in db.POSTGRES_SCHEMA
    for table in ("calls", "messages", "bookings", "settings"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in db.SQLITE_SCHEMA
        assert f"CREATE TABLE IF NOT EXISTS {table}" in db.POSTGRES_SCHEMA


def test_integrity_error_helper_covers_sqlite():
    assert db.is_integrity_error(sqlite3.IntegrityError("UNIQUE constraint failed"))
    assert not db.is_integrity_error(ValueError("nope"))


def test_init_creates_all_tables_on_sqlite():
    db.init()
    with db.connect() as c:
        rows = c.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    names = {row["name"] for row in rows}
    assert {"calls", "messages", "bookings", "settings"} <= names


def test_postgres_url_is_normalized(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@db.example.com:5432/postgres")
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
    import importlib

    reloaded = importlib.reload(config)
    try:
        assert reloaded.DATABASE_URL.startswith("postgresql://")
        assert reloaded.USE_POSTGRES is True
    finally:
        monkeypatch.undo()
        importlib.reload(config)


def test_supabase_url_gets_ssl_require(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://postgres:x@aws-0-ap-south-1.pooler.supabase.com:5432/postgres")
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
    import importlib

    reloaded = importlib.reload(config)
    try:
        assert "sslmode=require" in reloaded.DATABASE_URL
    finally:
        monkeypatch.undo()
        importlib.reload(config)


def test_bad_database_url_is_rejected(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "mysql://nope")
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
    import importlib

    with pytest.raises(RuntimeError):
        importlib.reload(config)
    monkeypatch.undo()
    importlib.reload(config)
