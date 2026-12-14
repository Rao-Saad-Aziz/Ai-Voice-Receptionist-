"""Postgres branch of the store, exercised with a fake psycopg module (no server needed)."""
import sqlite3
import threading

import pytest

from app import config, db


class FakeCursor:
    def __init__(self):
        self.rows = []

    def fetchone(self):
        return {"id": "x"}

    def fetchall(self):
        return self.rows


class FakePgConnection:
    def __init__(self):
        self.executed = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False
        self.broken = False

    def execute(self, sql, params=()):
        self.executed.append((sql, params))
        return FakeCursor()

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class FakePsycopg:
    class IntegrityError(Exception):
        pass

    class rows:
        dict_row = object()

    def __init__(self):
        self.connects = []
        self.conns = []

    def connect(self, *args, **kwargs):
        self.connects.append((args, kwargs))
        conn = FakePgConnection()
        self.conns.append(conn)
        return conn

    @property
    def conn(self):
        return self.conns[-1]


@pytest.fixture
def pg(monkeypatch):
    fake = FakePsycopg()
    monkeypatch.setattr(config, "USE_POSTGRES", True)
    monkeypatch.setattr(config, "DATABASE_URL", "postgresql://u:p@localhost:5432/db")
    monkeypatch.setattr(db, "_pg", fake)
    monkeypatch.setattr(db, "_local", threading.local())
    yield fake


def test_connection_is_reused_and_committed(pg):
    with db.connect() as c:
        c.execute("UPDATE calls SET score = ? WHERE id = ?", ("hot", "abc"))

    assert len(pg.connects) == 1
    assert pg.conn.executed[0] == (
        "UPDATE calls SET score = %s WHERE id = %s", ("hot", "abc"))
    assert pg.conn.commits == 1

    with db.connect() as c:
        c.execute("SELECT 1")
    assert len(pg.connects) == 1, "second block must reuse the thread's connection"
    assert pg.conn.commits == 2


def test_failed_block_rolls_back(pg):
    with pytest.raises(RuntimeError):
        with db.connect():
            raise RuntimeError("boom")

    assert pg.conn.rollbacks == 1
    assert pg.conn.commits == 0


def test_broken_connection_is_dropped(pg):
    with db.connect():
        pass
    pg.conn.broken = True

    with db.connect():
        pass

    assert len(pg.connects) == 2, "a broken connection must be replaced"
    assert pg.conns[0].closed
    assert pg.conn.commits == 1


def test_init_runs_postgres_schema(pg):
    db.init()
    statements = [sql for sql, _ in pg.conn.executed]
    assert any("CREATE TABLE IF NOT EXISTS messages" in sql for sql in statements)
    assert any("BIGSERIAL" in sql for sql in statements)
    assert not any("AUTOINCREMENT" in sql for sql in statements)


def test_integrity_error_helper_covers_postgres(pg):
    assert db.is_integrity_error(FakePsycopg.IntegrityError("duplicate key"))
    assert not db.is_integrity_error(ValueError("nope"))


def test_integrity_error_helper_still_covers_sqlite(pg):
    assert db.is_integrity_error(sqlite3.IntegrityError("UNIQUE constraint failed"))
