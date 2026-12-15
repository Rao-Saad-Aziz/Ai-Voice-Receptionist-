import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
ON_VERCEL = os.getenv("VERCEL") == "1"

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-20b")
STT_MODEL = os.getenv("STT_MODEL", "whisper-large-v3-turbo")
CALL_LANGUAGE = os.getenv("CALL_LANGUAGE", "en")
BUSINESS_NAME = os.getenv("BUSINESS_NAME", "City Care Clinic")
SERVICES = os.getenv("BUSINESS_SERVICES", "general checkup, dental, skin consultation")
OPEN_HOUR = int(os.getenv("OPEN_HOUR", "9"))
CLOSE_HOUR = int(os.getenv("CLOSE_HOUR", "18"))
TIMEZONE_NAME = os.getenv("TIMEZONE", "Asia/Karachi")
TZ = ZoneInfo(TIMEZONE_NAME)
DB_PATH = os.getenv("DB_PATH", "voicedesk.db")
# Database: SQLite file by default. Set DATABASE_URL (or SUPABASE_DB_URL) for Postgres.
DATABASE_URL = (os.getenv("DATABASE_URL") or os.getenv("SUPABASE_DB_URL") or "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]
if ("supabase.co" in DATABASE_URL or "pooler.supabase.com" in DATABASE_URL) and "sslmode=" not in DATABASE_URL:
    DATABASE_URL += ("&" if "?" in DATABASE_URL else "?") + "sslmode=require"
if DATABASE_URL and not DATABASE_URL.startswith("postgresql://"):
    raise RuntimeError(
        "DATABASE_URL must start with postgresql:// (leave it empty to use SQLite)")
USE_POSTGRES = bool(DATABASE_URL)
STAFF_PASSWORD = os.getenv("STAFF_PASSWORD", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

TTS_VOICES = {"en": "en-US-AriaNeural", "ur": "ur-PK-UzmaNeural"}
TTS_VOICE = TTS_VOICES.get(CALL_LANGUAGE, "en-US-AriaNeural")

# TTS engine: "edge" (online, slow ~1.6s) or "piper" (local CPU, ~0.17s).
# Piper models come from scripts/download_voices.py into voices/.
TTS_ENGINE = os.getenv("TTS_ENGINE", "edge").strip().lower()
VOICES_DIR = Path(os.getenv("PIPER_VOICES_DIR") or ROOT / "voices")
PIPER_VOICES = {
    "en": os.getenv("PIPER_VOICE_EN", str(VOICES_DIR / "en_US-lessac-medium.onnx")),
    "ur": os.getenv("PIPER_VOICE_UR", str(VOICES_DIR / "ur_PK-aegis_female-medium.onnx")),
}

# Business document: the AI only talks about the business using this document + settings.
BUSINESS_INFO_FILE = Path(os.getenv("BUSINESS_INFO_FILE") or ROOT / "business_info.md")
KNOWLEDGE_MAX_CHARS = int(os.getenv("KNOWLEDGE_MAX_CHARS", "4000"))


def tts_voice_for(lang: str | None = None) -> str:
    return TTS_VOICES.get(lang or CALL_LANGUAGE, "en-US-AriaNeural")


def piper_voice_for(lang: str | None = None) -> str:
    return PIPER_VOICES.get(lang or CALL_LANGUAGE, PIPER_VOICES["en"])


def greeting_for(business_name: str, lang: str | None = None) -> str:
    active_lang = lang or CALL_LANGUAGE
    return {
        "en": f"Hello, thank you for calling {business_name}. I am the AI receptionist. How can I help you?",
        "ur": f"السلام علیکم، {business_name} میں کال کرنے کا شکریہ۔ میں اے آئی ریسیپشنسٹ ہوں۔ میں آپ کی کیا مدد کر سکتی ہوں؟",
    }.get(active_lang, f"Hello, thank you for calling {business_name}. I am the AI receptionist. How can I help you?")


GREETING = greeting_for(BUSINESS_NAME)
