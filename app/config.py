import os
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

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
STAFF_PASSWORD = os.getenv("STAFF_PASSWORD", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

TTS_VOICES = {"en": "en-US-AriaNeural", "ur": "ur-PK-UzmaNeural"}
TTS_VOICE = TTS_VOICES.get(CALL_LANGUAGE, "en-US-AriaNeural")


def tts_voice_for(lang: str | None = None) -> str:
    return TTS_VOICES.get(lang or CALL_LANGUAGE, "en-US-AriaNeural")


def greeting_for(business_name: str, lang: str | None = None) -> str:
    active_lang = lang or CALL_LANGUAGE
    return {
        "en": f"Hello, thank you for calling {business_name}. I am the AI receptionist. How can I help you?",
        "ur": f"السلام علیکم، {business_name} میں کال کرنے کا شکریہ۔ میں اے آئی ریسیپشنسٹ ہوں۔ میں آپ کی کیا مدد کر سکتی ہوں؟",
    }.get(active_lang, f"Hello, thank you for calling {business_name}. I am the AI receptionist. How can I help you?")


GREETING = greeting_for(BUSINESS_NAME)
