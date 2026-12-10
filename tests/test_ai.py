"""LLM ke JSON error par call tootni nahi chahiye."""
from types import SimpleNamespace

import httpx
from groq import BadRequestError

from app import ai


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
