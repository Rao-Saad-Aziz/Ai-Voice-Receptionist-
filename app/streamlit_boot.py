"""Shared bootstrap for the Streamlit pages.

Streamlit Community Cloud hands configuration to the app through ``st.secrets``,
not through the process environment, while ``app/config.py`` reads the
environment at import time. So secrets are copied into ``os.environ`` here
*before* any module that reads configuration is imported.

Both entry points (``streamlit_app.py`` and ``pages/1_Staff.py``) start with::

    from app.streamlit_boot import bootstrap, now_iso, tts
    bootstrap()
"""
import asyncio
import logging
import os
from datetime import datetime

import streamlit as st

log = logging.getLogger("voicedesk.streamlit")

# Every setting the FastAPI app takes from .env and the Streamlit app may take
# from st.secrets (Streamlit Cloud) or .streamlit/secrets.toml (local).
SECRET_KEYS = (
    "GROQ_API_KEY", "LLM_MODEL", "STT_MODEL",
    "CALL_LANGUAGE", "BUSINESS_NAME", "BUSINESS_SERVICES", "OPEN_HOUR", "CLOSE_HOUR",
    "TIMEZONE", "STAFF_PASSWORD", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID",
    "DB_PATH", "DATABASE_URL", "SUPABASE_DB_URL",
    "TTS_ENGINE", "PIPER_VOICES_DIR", "PIPER_VOICE_EN", "PIPER_VOICE_UR",
    "BUSINESS_INFO_FILE", "KNOWLEDGE_MAX_CHARS",
)

_initialised = False


def _secrets():
    try:
        return st.secrets
    except Exception:  # no secrets file at all
        return {}


def bootstrap() -> None:
    """Move Streamlit secrets into the environment and create the tables once."""
    secrets = _secrets()
    for key in SECRET_KEYS:
        try:
            value = secrets[key]
        except Exception:
            continue
        if value not in (None, "") and not os.environ.get(key):
            os.environ[key] = str(value)

    global _initialised
    if _initialised:
        return

    from . import db

    try:
        db.init()
    except Exception as exc:
        raise RuntimeError(
            f"Could not initialise the database ({type(exc).__name__}: {exc}). "
            "Check DATABASE_URL, or leave it empty to use the local SQLite file."
        ) from exc
    _initialised = True


def now_iso() -> str:
    """Current time in the business timezone (same format as the FastAPI app)."""
    from . import db

    return datetime.now(db.get_tz()).isoformat(timespec="seconds")


def _edge_synthesize(sentence: str, lang: str) -> tuple[bytes, str]:
    """Plain edge-tts render, used when the local Piper model is not available."""
    import edge_tts

    from . import config

    voice = config.tts_voice_for(lang)
    audio = bytearray()

    async def stream():
        async for chunk in edge_tts.Communicate(sentence, voice).stream():
            if chunk["type"] == "audio":
                audio.extend(chunk["data"])

    asyncio.run(stream())
    return bytes(audio), "audio/mpeg"


@st.cache_data(show_spinner=False, max_entries=256, ttl=86400)
def _synth(sentence: str, lang: str) -> tuple[bytes, str]:
    """Render one sentence to audio. Failures are not cached, so the next call retries."""
    from . import ai, config

    try:
        return asyncio.run(ai.speak(sentence)), ai.audio_mime()
    except Exception:
        if config.TTS_ENGINE == "edge":
            raise
        # voices/ is gitignored, so Streamlit Cloud has no local model: use edge-tts
        # for this sentence instead of going silent.
        log.warning("Piper TTS failed, falling back to edge-tts", exc_info=True)
        return _edge_synthesize(sentence, lang)


def tts(sentence: str, lang: str):
    """Return ``(audio_bytes, mime)`` for a sentence, or ``None`` when TTS fails."""
    sentence = (sentence or "").strip()
    if not sentence:
        return None
    try:
        return _synth(sentence, lang)
    except Exception:
        log.warning("TTS failed for %r", sentence[:60], exc_info=True)
        return None
