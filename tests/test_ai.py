"""A JSON error from the LLM must not break the call + Piper TTS wiring."""
import asyncio
import io
import wave
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from groq import BadRequestError

from app import ai, config


def failing_client(calls):
    def create(**kwargs):
        calls.append(kwargs)
        response = httpx.Response(400, request=httpx.Request("POST", "https://x"))
        body = {"error": {"code": "json_validate_failed", "failed_generation": "What time?"}}
        raise BadRequestError("Error code: 400 - json_validate_failed", response=response, body=body)
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def test_plain_text_reply_is_used(monkeypatch):
    calls = []
    monkeypatch.setattr(ai, "client", lambda: failing_client(calls))
    result = ai.next_turn([{"role": "user", "content": "hi"}], {}, False)
    assert result["reply"] == "What time?" and result["confirmed"] is False
    assert len(calls) == 2
    assert calls[0]["response_format"]["json_schema"]["strict"] is True


def test_audio_mime_follows_engine(monkeypatch):
    monkeypatch.setattr(config, "TTS_ENGINE", "piper")
    assert ai.audio_mime() == "audio/wav"
    monkeypatch.setattr(config, "TTS_ENGINE", "edge")
    assert ai.audio_mime() == "audio/mpeg"


def test_piper_output_is_valid_wav():
    pytest.importorskip("piper_tts", reason="piper-tts is not installed")
    model = Path(config.piper_voice_for("en"))
    if not model.exists():
        pytest.skip("piper voice is not downloaded (scripts/download_voices.py)")

    audio = ai._piper_speak("Hello, how can I help you today?", str(model))
    with wave.open(io.BytesIO(audio)) as wav:
        assert wav.getnchannels() == 1
        assert wav.getframerate() > 0
        assert wav.getnframes() > 1000


def test_missing_piper_voice_raises(monkeypatch, tmp_path):
    from app import db

    db.init()
    monkeypatch.setattr(config, "TTS_ENGINE", "piper")
    monkeypatch.setattr(config, "PIPER_VOICES", {"en": str(tmp_path / "nope.onnx")})
    with pytest.raises(RuntimeError, match="Piper voice not found"):
        asyncio.run(ai.speak("hello"))
