import os
import tempfile

# app import hone se pehle test settings (asli .env / database use nahi hoti)
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["STAFF_PASSWORD"] = "pw"
os.environ["CALL_LANGUAGE"] = "en"
os.environ["OPEN_HOUR"], os.environ["CLOSE_HOUR"] = "9", "18"
os.environ["TELEGRAM_BOT_TOKEN"] = ""
