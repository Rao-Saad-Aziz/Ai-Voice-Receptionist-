import os
import tempfile

# Test settings before importing the app (the real .env / database is not used)
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
# Tests always run on SQLite, even if the shell has a Postgres URL set.
os.environ.pop("DATABASE_URL", None)
os.environ.pop("SUPABASE_DB_URL", None)
os.environ["STAFF_PASSWORD"] = "pw"
os.environ["CALL_LANGUAGE"] = "en"
os.environ["OPEN_HOUR"], os.environ["CLOSE_HOUR"] = "9", "18"
os.environ["TELEGRAM_BOT_TOKEN"] = ""
