"""VoiceDesk latency benchmark.

Measured on this machine against real services (Groq Whisper/LLM + edge-tts).
Uses a throwaway SQLite DB so your real voicedesk.db is not touched.

Run:  .venv\\Scripts\\python.exe scripts\\benchmark.py
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import statistics
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BENCH_DB = Path(tempfile.gettempdir()) / "voicedesk-bench.db"
os.environ["DB_PATH"] = str(BENCH_DB)
for suffix in ("", "-journal", "-wal", "-shm"):
    path = Path(str(BENCH_DB) + suffix)
    if path.exists():
        path.unlink()

from fastapi.testclient import TestClient  # noqa: E402

from app import ai, config, db, main  # noqa: E402


def stats(samples: list[float]) -> dict:
    return {
        "n": len(samples),
        "min": round(min(samples), 1),
        "median": round(statistics.median(samples), 1),
        "mean": round(statistics.fmean(samples), 1),
        "max": round(max(samples), 1),
    }


def timed(fn, *args, **kwargs):
    start = time.perf_counter()
    value = fn(*args, **kwargs)
    return (time.perf_counter() - start) * 1000, value


results: dict = {}
client = TestClient(main.app)


# ---------------------------------------------------------------- local: DB
def db_bench(iterations: int = 100) -> None:
    """SQLite cost per operation type (each op = own connection + commit)."""
    buckets: dict[str, list[float]] = {
        "insert call": [], "insert message": [], "select call": [],
        "select messages": [], "update call": [], "list calls (100 rows)": [],
    }
    for i in range(iterations):
        call_id = f"bench-{i:04d}"
        ms, _ = timed(db.create_call, call_id, "2026-01-01T10:00:00")
        buckets["insert call"].append(ms)
        ms, _ = timed(db.add_message, call_id, "user", "I want to book a dental appointment")
        buckets["insert message"].append(ms)
        ms, _ = timed(db.get_call, call_id)
        buckets["select call"].append(ms)
        ms, _ = timed(db.get_messages, call_id)
        buckets["select messages"].append(ms)
        lead = {"name": "Ali", "phone": "03001234567", "service": "dental"}
        ms, _ = timed(db.update_call, call_id, intent="booking", lead=lead, score="hot")
        buckets["update call"].append(ms)
        ms, _ = timed(db.list_calls)
        buckets["list calls (100 rows)"].append(ms)
    for name, samples in buckets.items():
        results[f"db: {name}"] = stats(samples)


# ---------------------------------------------------- local: crypto + HTTP
def local_bench() -> None:
    hashing, verifying = [], []
    for _ in range(5):
        ms, stored = timed(db.hash_password, "newpass123")
        hashing.append(ms)
        db.save_settings({"staff_password_hash": stored})
        ms, ok = timed(db.verify_staff_password, "newpass123")
        verifying.append(ms)
        assert ok
    results["scrypt: hash_password"] = stats(hashing)
    results["scrypt: verify_password (login)"] = stats(verifying)

    page = []
    for _ in range(5):
        ms, _ = timed(client.get, "/")
        page.append(ms)
    results["http: GET / (call page)"] = stats(page)

    login = []
    for _ in range(5):
        ms, res = timed(client.post, "/api/staff/login", json={"username": "staff", "password": "newpass123"})
        assert res.status_code == 200, res.text
        login.append(ms)
        client.post("/api/staff/logout")
    results["http: POST /api/staff/login"] = stats(login)

    listing = []
    for _ in range(5):
        ms, _ = timed(client.get, "/api/calls")
        listing.append(ms)
    results["http: GET /api/calls"] = stats(listing)

    tts = []
    for _ in range(3):
        ms, audio = timed(asyncio.run, ai.speak("Hello, thank you for calling City Care Clinic."))
        tts.append(ms)
    results[f"tts: ai.speak ({config.TTS_ENGINE}, 1 short sentence)"] = stats(tts)

    phrase = "Thank you, your appointment is confirmed."
    first_ms, _ = timed(asyncio.run, main.voice(phrase))
    repeat = []
    for _ in range(3):
        ms, _ = timed(asyncio.run, main.voice(phrase))
        repeat.append(ms)
    results["tts: cached phrase (app.voice)"] = {
        "first_call_ms": round(first_ms, 1), **stats(repeat),
    }


# ------------------------------------------------------- calls: TTS + turns
TEXTS = [
    "I would like to book a dental appointment for tomorrow at ten am.",
    "My name is Ali Khan and my number is zero three hundred one two three four five six seven.",
    "Yes please go ahead and confirm it.",
]


def call_bench() -> str:
    starts, calls = [], []
    for _ in range(3):
        ms, res = timed(client.post, "/api/call/start")
        assert res.status_code == 200, res.text
        starts.append(ms)
        calls.append(res.json()["call_id"])
    results["http: POST /api/call/start (greeting + TTS)"] = stats(starts)

    turns = []
    call_id = calls[0]
    for text in TEXTS:
        ms, res = timed(client.post, f"/api/call/{call_id}/text", json={"text": text})
        assert res.status_code == 200, res.text
        turns.append(ms)
    results["http: POST /api/call/{id}/text (LLM + TTS)"] = stats(turns)

    ms, res = timed(client.post, f"/api/call/{call_id}/end")
    assert res.status_code == 200, res.text
    results["http: POST /api/call/{id}/end (LLM summary)"] = stats([ms])
    return calls[1]


# --------------------------------------------- audio turn: STT + LLM + TTS
def audio_bench() -> None:
    spoken = "I want to book a dental appointment for tomorrow at ten am."
    audio = base64.b64decode(asyncio.run(ai.speak(spoken)))

    stt = []
    for _ in range(3):
        ms, text = timed(ai.transcribe, audio, "speech.mp3")
        stt.append(ms)
    results["stt: Groq whisper-large-v3-turbo (mp3 clip)"] = stats(stt)

    # full browser audio path: multipart upload -> STT -> LLM -> booking -> TTS
    call_id = client.post("/api/call/start").json()["call_id"]
    ms, res = timed(
        client.post,
        f"/api/call/{call_id}/audio",
        files={"file": ("speech.webm", audio, "audio/webm")},
    )
    entry = {"ms": round(ms, 1), "status": res.status_code}
    if res.status_code != 200:
        entry["error"] = res.text[:160]
    results["http: POST /api/call/{id}/audio (STT + LLM + TTS)"] = entry


# ------------------------------------------------------------ concurrency
def concurrency_bench() -> None:
    history = [
        {"role": "assistant", "content": "Hello, thank you for calling City Care Clinic. How can I help you?"},
        {"role": "user", "content": "What services do you offer?"},
    ]

    def one(_):
        return timed(ai.next_turn, history, {}, False)[0]

    with ThreadPoolExecutor(max_workers=3) as pool:
        parallel = list(pool.map(one, range(3)))
    results["llm: 3 parallel turns (same process)"] = stats(parallel)


def main_benchmark() -> None:
    print(f"Python {sys.version.split()[0]} | LLM={config.LLM_MODEL} | STT={config.STT_MODEL}")
    print(f"TTS voice={config.TTS_VOICE} | temp DB={BENCH_DB}\n")

    print("warming up services...")
    try:
        timed(ai.next_turn, [{"role": "user", "content": "hi"}], {}, False)
        timed(asyncio.run, ai.speak("warm up"))
    except Exception as error:  # noqa: BLE001
        print(f"warm-up failed: {error}")

    print("DB operations...")
    db_bench()
    print("local crypto/HTTP/TTS...")
    local_bench()
    print("call flow (start / text turns / end)...")
    call_bench()
    print("audio turn (STT + full pipeline)...")
    audio_bench()
    print("concurrency...")
    concurrency_bench()

    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main_benchmark()
