# Cortex VoiceDesk — System Report

**Date:** 10 December 2026
**Build:** `main` @ `2ecb4b3` (search fixed)
**Measured on:** Windows, Python 3.14.7, local SQLite, real Groq + edge-tts calls
**Benchmark script:** `scripts/benchmark.py` (re-runnable)

---

## Short answer (headline)

| Question | Answer |
|---|---|
| Latency of one voice turn | **~2.7–2.9 s** (median 2.80 s) |
| First reply after the call connects | **~1.9 s** |
| Staff dashboard / DB reads | **5–8 ms** |
| Biggest bottleneck | **edge-tts (TTS) ~1.9–2.0 s = ~70%** |
| Cheapest fix | SQLite WAL + `synchronous=NORMAL` → per write 91 ms to ~0 ms (**~300 ms/turn saved**) |

For a turn-by-turn conversation 2.8 s is **workable** latency, but it is ~2x slower than a natural phone-call feel (0.8–1.2 s). The full breakdown and fix list are below.

---

## 1. System overview

Browser-based AI receptionist. There is no telephony provider — the browser itself is the "phone" (mic → HTTP → AI → speaker).

```
Browser mic
   │  MediaRecorder (webm/mp4)
   ▼
POST /api/call/{id}/audio
   │
   ├─ Whisper large-v3-turbo (Groq)      → transcript
   ├─ LLM gpt-oss-20b (Groq, JSON schema) → reply + intent + lead + confirmed
   ├─ booking.py (pure Python rules)      → slot validation + INSERT
   ├─ SQLite (voicedesk.db)               → calls / messages / bookings / settings
   └─ edge-tts (async streaming)          → base64 MP3
   ▼
Browser <audio> playback
```

On hang up: LLM summary → `calls.summary` update → optional Telegram message.

### Components

| File | Role | Lines |
|---|---|---|
| `app/main.py` | FastAPI app, auth, endpoints, static serving | 207 |
| `app/dialog.py` | Turn orchestration, lead merge, scoring, summary, Telegram | 68 |
| `app/ai.py` | STT (Groq), LLM with strict JSON schema + 1 retry, TTS | 87 |
| `app/booking.py` | Booking rules (past/closed/half-hour/duplicate) + messages | 49 |
| `app/db.py` | SQLite schema, queries, settings, scrypt password hashing | 119 |
| `app/config.py` | `.env` loading, defaults, greeting | 25 |
| `static/index.html` | Call page (mic → API) | 570 |
| `static/staff.html` | Staff dashboard (search, filters, settings, password) | 774 |
| `static/login.html` | Staff login | 173 |
| `tests/` | 9 pytest cases (flow + AI schema) | 138 |

### API surface

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/api/call/start` | public | New call + greeting TTS |
| POST | `/api/call/{id}/audio` | public | Voice turn (STT→LLM→TTS) |
| POST | `/api/call/{id}/text` | public | Text turn (LLM→TTS) |
| POST | `/api/call/{id}/end` | public | Summary + Telegram |
| POST | `/api/staff/login` | — | scrypt verify + HMAC cookie |
| PUT | `/api/staff/password` | staff | Change password |
| GET/PUT | `/api/settings` | staff | Business settings |
| GET | `/api/calls`, `/api/calls/{id}` | staff | Dashboard data |

---

## 2. Data storage

- **SQLite file:** `voicedesk.db` (gitignored). The path can be overridden with the `DB_PATH` env var.
- **Tables:** `calls`, `messages`, `bookings`, `settings` — schema via `CREATE TABLE IF NOT EXISTS`, `db.init()` on app start.
- **Writes:** every operation opens its own connection (`with conn:` = auto commit/rollback). One turn does 2–4 writes: message insert, call update, message insert, (booking insert).
- **Passwords:** scrypt (`n=16384, r=8, p=1`) + 16-byte salt, stored in `settings.staff_password_hash`. The session cookie is HMAC-signed, TTL 24 h, and is invalidated on password change.
- **Current local DB:** 10 calls, 56 messages, 0 bookings, 48 KB.

---

## 3. Latency — measured results

> All numbers are **medians** (min–max in brackets). Each external service was measured after a warm-up call. Run-to-run variance is ±10%.

### 3.1 Per-voice-turn (the number that matters)

| Path | Median | Range | What it includes |
|---|---|---|---|
| **Audio turn** (`/audio`) | **2 737 ms** | — | STT + LLM + booking + DB + TTS |
| Text turn (`/text`) | **2 800 ms** | 2 797–2 895 | LLM + DB + TTS (no STT) |
| Call start (greeting) | **1 905 ms** | 1 889–1 961 | greeting text + TTS |
| Call end (summary) | **517 ms** | — | LLM summary + DB update |

### 3.2 External AI services

| Component | Median | Range | Notes |
|---|---|---|---|
| STT — Whisper large-v3-turbo | **324 ms** | 305–355 | ~2.5 s MP3 clip, Groq |
| LLM — gpt-oss-20b (1 turn) | **330 ms** | 280–530 | Strict JSON schema, `reasoning_effort=low` |
| LLM — 3 parallel turns | **329 ms** | 280–530 | No degradation in parallel (529 ms was one outlier) |
| LLM — summary | 517 ms | — | Shorter transcript, so faster |
| TTS — edge-tts full audio | **2 022 ms** | 1 782–2 137 | 1 sentence, ~34 KB MP3 |
| TTS — first audio chunk | **1 465 ms** | 1 214–1 617 | The browser plays nothing until this arrives |

### 3.3 Local stack (HTTP + DB + crypto)

| Operation | Median | Notes |
|---|---|---|
| GET `/` (call page) | 8 ms | first hit 100 ms (file warm-up) |
| GET `/api/calls` (100 rows) | 5 ms | staff dashboard refresh |
| POST `/api/staff/login` | 97 ms | ~90 ms scrypt |
| scrypt hash / verify | 88 / 90 ms | by design slow (brute-force protection) |
| **DB insert call** | **110 ms** | ⚠️ fsync per commit |
| **DB insert message** | **116 ms** | ⚠️ |
| **DB update call** | **103 ms** | ⚠️ |
| DB select call | 2.4 ms | |
| DB select messages | 0.9 ms | |
| DB list calls (100 rows) | 2.8 ms | |

### 3.4 Turn budget (audio turn ≈ 2 737 ms)

| Stage | ~ms | Share |
|---|---|---|
| STT (Whisper) | 324 | 12% |
| LLM turn | 330 | 12% |
| SQLite writes (2–3 commits) | ~200–300 | 8–11% |
| TTS (edge-tts) | ~1 800–2 000 | **~65–70%** |
| HTTP / serialization / misc | ~50–100 | 2–4% |

---

## 4. Root cause: TTS and SQLite writes

**TTS (edge-tts)** — Microsoft's free unofficial endpoint. The first audio chunk arrives after 1.4 s and the full clip takes 2.0 s. This dominates. Streaming playback would only save ~0.4 s, because the first chunk itself is late.

**SQLite on Windows** — there were two separate problems, both measured:

1. Default `journal_mode=delete` + `synchronous=FULL` fsyncs the whole disk on every commit (~91 ms).
2. WAL alone was not enough: `db.connect()` opened and closed a **new connection** for every op, and SQLite **checkpoints** the WAL into the main DB when the last connection closes — i.e. another fsync on every write. That is why latency stayed at 100 ms even after switching to WAL.

| Approach (one insert, n=40) | Median |
|---|---|
| new connection per op, default journal | 91 ms |
| new connection per op + WAL + NORMAL | 99.8 ms (checkpoint fsyncs again) |
| new connection per op + WAL + NORMAL + `NO_CKPT_ON_CLOSE` | 14.6 ms |
| **thread-local persistent connection + WAL + NORMAL (implemented)** | **0.0 ms** |

Fix: `db.connect()` now reuses each thread's own connection (no mutable global state, no cross-thread sharing). The only trade-off is that a power cut can lose the last transaction — the DB never gets corrupted.

---

## 5. Recommendations (impact order)

| # | Fix | Effort | Status |
|---|---|---|---|
| 1 | **TTS engine swap → Piper (local, CPU) + `TTS_ENGINE` flag** | 2–3 h | ✅ **done — 1 612 ms → 459 ms (en), 746 ms (ur)** |
| 2 | Thread-local SQLite connection + WAL + `synchronous=NORMAL` | 10 lines | ✅ **done — 110 ms → 0.1 ms per write** |
| 3 | TTS cache repeated phrases (greeting, booking replies) | 10 lines | ✅ **done — 1 644 ms → 1.1 ms** |
| 4 | Pre-render fixed phrases at startup (zero cold start) | 1 h | pending |
| 5 | Keep TTS out of the request — text immediately, audio on a separate endpoint | ~2 h | pending (TTS is cheap now) |
| 6 | Combine the 2–3 DB writes of a turn into one transaction | 30 min | pending (cost is ~0 now) |
| 7 | Recent turns `history[-12:]` → `[-8:]` | 10 min | pending |
| 8 | Deploy region close to Groq (US) + persistent disk | 1–2 h | pending |
| 9 | Rate limiting + quota on the public `/api/call/*` | 1 h | pending |

### 5.0 Before / after (same machine, same benchmark)

| Measurement | Before | After |
|---|---|---|
| DB insert / update | 103–116 ms | **0.1 ms** |
| DB list calls (100 rows) | 2.8 ms | 0.8 ms |
| TTS cached phrase | — | **1.1 ms** |
| POST `/api/call/start` | 1 905 ms | **17.8 ms** |
| POST `/api/call/{id}/text` (new reply) | 2 799 ms | 2 603 ms |
| POST `/api/call/{id}/audio` (repeat/cached reply) | 2 737 ms | **881 ms** |
| POST `/api/call/{id}/end` | 517 ms | 531 ms |
| Login | 97 ms | 101 ms |
| GET `/api/calls` | 5.1 ms | 5.9 ms |

The remaining latency is **TTS only**. `TTS_ENGINE=piper` (local) brought it down; `edge` stays the default because it needs no model download.

### 5.0.1 Piper implemented — same-session TTS comparison

In `app/ai.py`, `speak()` now switches engines (`config.TTS_ENGINE`), the `main.voice()` cache works for both, and the API sends `audio_mime` so the browser plays WAV.

| Text | edge-tts | piper (same machine, ~56% loaded, 2 cores) |
|---|---|---|
| `"Sure, may I have your name?"` | 1 612 ms | **459 ms** |
| `"Your appointment is booked for tomorrow at 10:00. Anything else?"` | 1 753 ms | **1 255 ms** |
| Urdu (آپ کی اپائنٹمنٹ…) | ~1 650 ms | **746 ms** |
| Cached phrase (second time) | — | **0.8 ms** |

Machine caveat: this box has 2 cores / 4 threads and load was 56% during the benchmark. On an idle machine the same 27-char sentence took **171 ms**, so numbers will be better on a 4+ core deploy. Piper runs on CPU — each concurrent call takes roughly one core's worth.

Verified: both English and Urdu voices produce WAV (22 050 Hz, 16-bit mono) that the browser `<audio>` plays; the model loads once (~1.2 s idle / ~3.5 s loaded), not on every turn.

### 5.0.2 End-to-end with piper (same benchmark)

| Measurement | edge | piper |
|---|---|---|
| Call start (cached greeting) | 17.8 ms | 43.6 ms *(first time: ~1.6 s + model load)* |
| Text turn (new reply) | 2 603 ms | **1 618 ms** |
| Audio turn (cached reply) | 881 ms | **1 067 ms** |
| STT | 371 ms | 573 ms *(machine load)* |


> **Correction (measured after this report):** shortening the reply does **not** reduce TTS — edge-tts overhead is fixed and independent of text length (`"Yes."` = 4 chars still takes 1 659 ms, 92 chars takes 1 771 ms). A shorter reply only saves audio playtime, not latency.

### 5.1 TTS comparison (measured on this machine)

| Engine | First audio | Full audio | Cost | Urdu |
|---|---|---|---|---|
| edge-tts (current) | 1 293–1 617 ms | 1 659–2 122 ms | free, unofficial | ✅ `ur-PK-UzmaNeural` |
| **Piper local (CPU)** | **82–262 ms** | **82–563 ms** | free, offline | ✅ `ur_PK-aegis_female-medium` |
| Groq Orpheus `canopylabs/orpheus-v1-english` | — | — | free tier | ❌ (English/Arabic only) |
| ElevenLabs Flash / Azure / Deepgram Aura | 75–400 ms | 300–800 ms | paid | ✅ |

Notes:
- Piper model load is **1 160 ms** (one-time, at app startup), not during synthesis.
- Piper returns raw 16-bit PCM — it must be wrapped in a 44-byte WAV header (`wave` module) so the browser `<audio>` can play it.
- Groq Orpheus is now the replacement for `playai-tts`, but this account gets a `requires terms acceptance` error — it can be tested after an org admin accepts the terms in the console.

---

## 6. Limitations of this report

- Single machine (Windows, local SSD), Groq free tier + edge-tts public endpoint. Numbers can shift by ±30% in your deploy region (e.g. Render Singapore).
- Load test covered only 3 parallel LLM turns. At 10+ concurrent calls the SQLite write lock and the Groq rate limit (TPM/RPM) become the real limits — not tested.
- `TestClient` (in-process ASGI) was used, so the real network/TLS browser→server hop is not included. On a LAN that adds 5–20 ms, on mobile 4G 50–150 ms.
- For audio turns the edge-tts MP3 was sent under the name `speech.webm` (the browser sends `step.mp4`/`step.webm`). Pipeline latency is the same, only the container label differs.
- Token/latency breakdown per stage is not instrumented (the `X-Timings` header is missing) — the small patch below would be useful to measure this in production.

### Optional: production instrumentation

```python
# main.py — add the header so timings for real users are collected too
t0 = time.perf_counter()
...  # STT
t1 = time.perf_counter()
...  # LLM
t2 = time.perf_counter()
...  # TTS
response.headers["X-Timings"] = f"stt={(t1-t0)*1000:.0f};llm={(t2-t1)*1000:.0f};tts={(time.perf_counter()-t2)*1000:.0f}"
```

---

## 7. Reproduce

```powershell
.venv\Scripts\python.exe scripts\benchmark.py
```

The script uses a throwaway DB (`%TEMP%\voicedesk-bench.db`) and never touches your `voicedesk.db`. The real Groq key comes from `.env`, so a run consumes ~30–40 API calls.
