"""Store: calls, messages and bookings (SQLite by default, Postgres on Supabase)."""
import hashlib
import json
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import config

_local = threading.local()
_pg = None


class DatabaseNotConfigured(RuntimeError):
    """Postgres is required for the Vercel deployment."""

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id TEXT PRIMARY KEY, started_at TEXT, ended_at TEXT,
    intent TEXT DEFAULT 'unknown', lead TEXT DEFAULT '{}',
    score TEXT DEFAULT 'cold', summary TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, call_id TEXT, role TEXT, content TEXT
);
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT, call_id TEXT UNIQUE,
    name TEXT, phone TEXT, service TEXT, slot TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY, value TEXT
);
"""

POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id TEXT PRIMARY KEY, started_at TEXT, ended_at TEXT,
    intent TEXT DEFAULT 'unknown', lead TEXT DEFAULT '{}',
    score TEXT DEFAULT 'cold', summary TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS messages (
    id BIGSERIAL PRIMARY KEY, call_id TEXT, role TEXT, content TEXT
);
CREATE TABLE IF NOT EXISTS bookings (
    id BIGSERIAL PRIMARY KEY, call_id TEXT UNIQUE,
    name TEXT, phone TEXT, service TEXT, slot TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY, value TEXT
);
"""


def using_postgres() -> bool:
    """True when DATABASE_URL / SUPABASE_DB_URL points at a Postgres server."""
    return config.USE_POSTGRES


def adapt_sql(sql: str) -> str:
    """Our SQL is written with SQLite-style ? placeholders; Postgres wants %s."""
    return sql.replace("?", "%s") if using_postgres() else sql


def _psycopg():
    global _pg
    if _pg is None:
        try:
            import psycopg
            import psycopg.rows  # noqa: F401  (dict_row lives here)
        except ImportError as exc:
            raise RuntimeError(
                'Postgres is configured but psycopg is missing. '
                'Install it with: pip install "psycopg[binary]"'
            ) from exc
        _pg = psycopg
    return _pg


class _PgConn:
    """Thin wrapper so the rest of the code can keep using ? placeholders."""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, params=()):
        return self._conn.execute(adapt_sql(sql), params)

    def executemany(self, sql, seq):
        return self._conn.executemany(adapt_sql(sql), seq)

    def executescript(self, script):
        for statement in script.split(";"):
            if statement.strip():
                self._conn.execute(statement)


def _pg_conn():
    psycopg = _psycopg()

    conn = getattr(_local, "pg", None)
    if conn is not None and (conn.closed or conn.broken):
        try:
            conn.close()
        except Exception:
            pass
        conn = None
    if conn is None:
        conn = psycopg.connect(
            config.DATABASE_URL,
            row_factory=psycopg.rows.dict_row,
            connect_timeout=10,
            prepare_threshold=None,  # required for Supabase's transaction pooler (port 6543)
            application_name="voicedesk",
        )
        _local.pg = conn
    return conn


@contextmanager
def connect():
    """Reuse one connection per thread.

    SQLite: opening a connection per operation makes the OS fsync the WAL on
    close (~100 ms on Windows). Postgres: a fresh TLS handshake to Supabase
    costs ~100-300 ms per request. Each thread keeps its own connection, so a
    commit stays cheap on both backends.
    """
    if config.ON_VERCEL and not using_postgres():
        raise DatabaseNotConfigured("Set DATABASE_URL to the Supabase Postgres connection string.")
    if using_postgres():
        conn = _pg_conn()
        try:
            yield _PgConn(conn)
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            if conn.broken:
                conn.close()
                _local.pg = None
        return

    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(config.DB_PATH, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")   # persistent setting
        conn.execute("PRAGMA synchronous=NORMAL")  # per-connection
        conn.execute("PRAGMA busy_timeout=5000")   # wait instead of failing on a lock
        _local.conn = conn
    try:
        with conn:
            yield conn
    except Exception:
        conn.rollback()
        raise


def init():
    """Create the tables on the active backend (safe to run on every start)."""
    with connect() as c:
        c.executescript(POSTGRES_SCHEMA if using_postgres() else SQLITE_SCHEMA)


def is_integrity_error(exc: BaseException) -> bool:
    """True for a constraint violation (duplicate slot, duplicate id) on either backend."""
    if isinstance(exc, sqlite3.IntegrityError):
        return True
    return using_postgres() and isinstance(exc, _psycopg().IntegrityError)


def create_call(call_id, started_at):
    with connect() as c:
        c.execute("INSERT INTO calls (id, started_at) VALUES (?, ?)", (call_id, started_at))


def get_call(call_id):
    with connect() as c:
        row = c.execute("SELECT * FROM calls WHERE id = ?", (call_id,)).fetchone()
    if not row:
        return None
    call = dict(row)
    call["lead"] = json.loads(call["lead"])
    return call


def update_call(call_id, **fields):
    # Column names come only from our own code, never from user input.
    if "lead" in fields:
        fields["lead"] = json.dumps(fields["lead"], ensure_ascii=False)
    cols = ", ".join(f"{k} = ?" for k in fields)
    with connect() as c:
        c.execute(f"UPDATE calls SET {cols} WHERE id = ?", (*fields.values(), call_id))


def add_message(call_id, role, content):
    with connect() as c:
        c.execute("INSERT INTO messages (call_id, role, content) VALUES (?, ?, ?)",
                  (call_id, role, content))


def get_messages(call_id):
    with connect() as c:
        rows = c.execute("SELECT role, content FROM messages WHERE call_id = ? ORDER BY id",
                         (call_id,)).fetchall()
    return [dict(r) for r in rows]


def get_booking(call_id):
    with connect() as c:
        row = c.execute("SELECT * FROM bookings WHERE call_id = ?", (call_id,)).fetchone()
    return dict(row) if row else None


def list_calls():
    with connect() as c:
        rows = c.execute(
            "SELECT calls.*, bookings.slot FROM calls LEFT JOIN bookings "
            "ON bookings.call_id = calls.id ORDER BY started_at DESC LIMIT 100").fetchall()
    return [{**dict(r), "lead": json.loads(r["lead"])} for r in rows]


def get_settings():
    with connect() as c:
        rows = c.execute("SELECT key, value FROM settings").fetchall()
    return {r["key"]: r["value"] for r in rows}


def save_settings(data: dict):
    with connect() as c:
        for key, value in data.items():
            c.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )


def default_business_doc() -> str:
    """Default document from business_info.md (unless settings override it)."""
    try:
        text = config.BUSINESS_INFO_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return text[: config.KNOWLEDGE_MAX_CHARS]


def get_business_settings() -> dict:
    """Return live business settings (DB overrides .env defaults)."""
    raw = get_settings()
    lang = raw.get("call_language") or config.CALL_LANGUAGE
    if lang not in ("en", "ur"):
        lang = "en"
    return {
        "business_name": raw.get("business_name") or config.BUSINESS_NAME,
        "services": raw.get("services") or config.SERVICES,
        "open_hour": int(raw["open_hour"]) if "open_hour" in raw else config.OPEN_HOUR,
        "close_hour": int(raw["close_hour"]) if "close_hour" in raw else config.CLOSE_HOUR,
        "timezone": raw.get("timezone") or config.TIMEZONE_NAME,
        "call_language": lang,
        "knowledge": (raw.get("knowledge") or "").strip() or default_business_doc(),
    }


def get_tz(tz_name: str | None = None) -> ZoneInfo:
    """Return ZoneInfo for the active business timezone."""
    name = tz_name or get_business_settings()["timezone"]
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return config.TZ


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1).hex()
    return f"scrypt${salt}${digest}"


def verify_staff_password(password: str) -> bool:
    stored = get_settings().get("staff_password_hash")
    if stored:
        try:
            _, salt, expected = stored.split("$", 2)
        except ValueError:
            return False
        digest = hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1).hex()
        return secrets.compare_digest(digest, expected)
    return bool(config.STAFF_PASSWORD and secrets.compare_digest(password.encode(), config.STAFF_PASSWORD.encode()))


def staff_secret_version() -> str:
    return get_settings().get("staff_password_hash") or config.STAFF_PASSWORD
