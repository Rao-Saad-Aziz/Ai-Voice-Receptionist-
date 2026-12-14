"""Copy local SQLite data into the Postgres/Supabase database.

Usage (PowerShell):
    $env:DATABASE_URL = "postgresql://postgres.<ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require"
    .venv\\Scripts\\python.exe scripts\\migrate_sqlite_to_postgres.py            # dry run
    .venv\\Scripts\\python.exe scripts\\migrate_sqlite_to_postgres.py --apply    # wipe + copy

The target tables are emptied first, so run it only against a database you own.
Settings are copied too, which means the staff password hash moves with them.
"""
import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TABLES = ("calls", "messages", "bookings", "settings")
COLUMNS = {
    "calls": ("id", "started_at", "ended_at", "intent", "lead", "score", "summary"),
    "messages": ("id", "call_id", "role", "content"),
    "bookings": ("id", "call_id", "name", "phone", "service", "slot"),
    "settings": ("key", "value"),
}
SEQUENCES = """
SELECT setval(pg_get_serial_sequence('messages', 'id'),
              COALESCE((SELECT MAX(id) FROM messages), 0) + 1, false);
SELECT setval(pg_get_serial_sequence('bookings', 'id'),
              COALESCE((SELECT MAX(id) FROM bookings), 0) + 1, false);
"""


def read_sqlite(path: Path) -> dict:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    data = {}
    try:
        for table in TABLES:
            try:
                rows = conn.execute(f"SELECT * FROM {table}").fetchall()
            except sqlite3.OperationalError:
                rows = []
            data[table] = [dict(row) for row in rows]
    finally:
        conn.close()
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="Move SQLite data into Postgres.")
    parser.add_argument("--sqlite", help="SQLite file to read (default: DB_PATH or voicedesk.db)")
    parser.add_argument("--apply", action="store_true",
                        help="wipe the Postgres tables and copy the rows")
    args = parser.parse_args()

    from app import config, db

    if not db.using_postgres():
        print("DATABASE_URL is not set, so the app is still on SQLite. "
              "Set it to your Supabase connection string first.", file=sys.stderr)
        return 1

    source = Path(args.sqlite or config.DB_PATH)
    if not source.exists():
        print(f"SQLite file not found: {source}", file=sys.stderr)
        return 1

    data = read_sqlite(source)
    print(f"Source: {source}")
    for table in TABLES:
        print(f"  {table}: {len(data[table])} rows")
    print(f"Target: {config.DATABASE_URL.split('@')[-1]}")

    if not args.apply:
        print("\nDry run only. Re-run with --apply to wipe the Postgres tables and copy these rows.")
        return 0

    db.init()
    with db.connect() as c:
        c.executescript("TRUNCATE messages, bookings, calls, settings;")
        for table in TABLES:
            columns = COLUMNS[table]
            placeholders = ", ".join("?" for _ in columns)
            for row in data[table]:
                c.execute(
                    f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
                    tuple(row.get(column) for column in columns),
                )
        c.executescript(SEQUENCES)

    print("Done: rows copied and id sequences reset.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
