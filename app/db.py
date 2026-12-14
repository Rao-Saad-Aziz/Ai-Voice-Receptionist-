"""SQLite store: calls, messages aur bookings."""
import hashlib
import json
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import config

_local = threading.local()

SCHEMA = """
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


@contextmanager
def connect():
    """Thread-local connection re-use.

    Har op ke liye naya connection kholna mehnga tha: connection band karte waqt
    SQLite WAL ko main DB mein checkpoint karta hai (Windows par ~100 ms).
    Ek thread apna connection rakhta hai, is liye commit ~0 ms ka ho jata hai.
    """
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(config.DB_PATH, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")   # persistent setting
        conn.execute("PRAGMA synchronous=NORMAL")  # per-connection
        conn.execute("PRAGMA busy_timeout=5000")   # lock par error ki jagah wait
        _local.conn = conn
    try:
        with conn:
            yield conn
    except Exception:
        conn.rollback()
        raise


def init():
    with connect() as c:
        c.executescript(SCHEMA)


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
    # Column names sirf hamare apne code se aate hain, user input se nahi.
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
    """business_info.md se default document (agar settings mein override na ho)."""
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
