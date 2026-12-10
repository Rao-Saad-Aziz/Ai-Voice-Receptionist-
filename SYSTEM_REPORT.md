# Cortex VoiceDesk — System Report

**Date:** 10 December 2026
**Build:** `main` @ `2ecb4b3` (search fixed)
**Measured on:** Windows, Python 3.14.7, local SQLite, real Groq + edge-tts calls
**Benchmark script:** `scripts/benchmark.py` (re-runnable)

---

## Short jawab (headline)

| Sawal | Jawab |
|---|---|
| Ek voice turn ki latency | **~2.7–2.9 s** (median 2.80 s) |
| Call connect hone par pehla jawab | **~1.9 s** |
| Staff dashboard / DB reads | **5–8 ms** |
| Sab se bara bottleneck | **edge-tts (TTS) ~1.9–2.0 s = ~70%** |
| Sab se sasta fix | SQLite WAL + `synchronous=NORMAL` → per write 91 ms se ~0 ms (**~300 ms/turn bachta hai**) |

Turn-by-turn conversation ke liye 2.8 s **chalne wali** latency hai, magar natural phone-call feel (0.8–1.2 s) se ~2x slow. Neeche poora breakdown aur fix list hai.

---

## 1. System overview

Browser-based AI receptionist. Koi telephony provider nahi — browser hi "phone" hai (mic → HTTP → AI → speaker).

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

Hang up par: LLM summary → `calls.summary` update → optional Telegram message.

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

- **SQLite file:** `voicedesk.db` (gitignored). Path `DB_PATH` env se override ho sakta hai.
- **Tables:** `calls`, `messages`, `bookings`, `settings` — schema `CREATE TABLE IF NOT EXISTS`, app start par `db.init()`.
- **Writes:** har operation apna connection kholta hai (`with conn:` = auto commit/rollback). Ek turn mein 2–4 writes: message insert, call update, message insert, (booking insert).
- **Passwords:** scrypt (`n=16384, r=8, p=1`) + 16-byte salt, `settings.staff_password_hash` mein. Session cookie HMAC se signed, TTL 24 h, password change par invalidate.
- **Current local DB:** 10 calls, 56 messages, 0 bookings, 48 KB.

---

## 3. Latency — measured results

> Sab numbers **median** hain (min–max brackets mein). Har external service pehle warm-up call ke baad measure hui. Run-to-run variance ±10%.

### 3.1 Per-voice-turn (the number that matters)

| Path | Median | Range | Kya shamil hai |
|---|---|---|---|
| **Audio turn** (`/audio`) | **2 737 ms** | — | STT + LLM + booking + DB + TTS |
| Text turn (`/text`) | **2 800 ms** | 2 797–2 895 | LLM + DB + TTS (STT nahi) |
| Call start (greeting) | **1 905 ms** | 1 889–1 961 | greeting text + TTS |
| Call end (summary) | **517 ms** | — | LLM summary + DB update |

### 3.2 External AI services

| Component | Median | Range | Notes |
|---|---|---|---|
| STT — Whisper large-v3-turbo | **324 ms** | 305–355 | ~2.5 s MP3 clip, Groq |
| LLM — gpt-oss-20b (1 turn) | **330 ms** | 280–530 | Strict JSON schema, `reasoning_effort=low` |
| LLM — 3 parallel turns | **329 ms** | 280–530 | Parallel par degrade nahi hua (529 ms ek outlier) |
| LLM — summary | 517 ms | — | Transcript chhota hota hai, is liye faster |
| TTS — edge-tts full audio | **2 022 ms** | 1 782–2 137 | 1 sentence, ~34 KB MP3 |
| TTS — first audio chunk | **1 465 ms** | 1 214–1 617 | Yahan tak browser kuch nahi bajata |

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

## 4. Root cause: TTS aur SQLite writes

**TTS (edge-tts)** — Microsoft ka free unofficial endpoint. Pehla audio chunk 1.4 s baad aata hai, poora clip 2.0 s. Ye dominate karta hai. Streaming playback se sirf ~0.4 s bachega, kyunki first chunk hi late hai.

**SQLite on Windows** — do alag masle the, dono measured:

1. Default `journal_mode=delete` + `synchronous=FULL` har commit par poora disk fsync karta hai (~91 ms).
2. Sirf WAL lagana kaafi nahi tha: `db.connect()` har op ke liye **naya connection** kholta tha aur band karta tha, aur SQLite last connection close hone par WAL ko main DB mein **checkpoint** karta hai — yani har write par wapas fsync. Isi liye WAL ke baad bhi latency 100 ms rahi.

| Approach (ek insert, n=40) | Median |
|---|---|
| naya connection per op, default journal | 91 ms |
| naya connection per op + WAL + NORMAL | 99.8 ms (checkpoint wapas fsync) |
| naya connection per op + WAL + NORMAL + `NO_CKPT_ON_CLOSE` | 14.6 ms |
| **thread-local persistent connection + WAL + NORMAL (implemented)** | **0.0 ms** |

Fix: `db.connect()` ab har thread ka apna connection reuse karta hai (mutable global state nahi, aur koi cross-thread sharing nahi). Trade-off sirf ye hai ke power-cut par aakhri transaction ja sakti hai — DB corrupt nahi hoti.

---

## 5. Recommendations (impact order)

| # | Fix | Effort | Status |
|---|---|---|---|
| 1 | **TTS engine swap → Piper (local, CPU) + `TTS_ENGINE` flag** | 2–3 h | ✅ **done — 1 612 ms → 459 ms (en), 746 ms (ur)** |
| 2 | Thread-local SQLite connection + WAL + `synchronous=NORMAL` | 10 lines | ✅ **done — 110 ms → 0.1 ms per write** |
| 3 | TTS cache repeated phrases (greeting, booking replies) | 10 lines | ✅ **done — 1 644 ms → 1.1 ms** |
| 4 | Fixed phrases startup par pre-render (cold start zero) | 1 h | pending |
| 5 | TTS ko request ke andar na karein — text turant, audio alag endpoint | ~2 h | pending (ab TTS sasta hai) |
| 6 | Turn ke 2–3 DB writes ko ek transaction mein | 30 min | pending (ab cost ~0) |
| 7 | Recent turns `history[-12:]` → `[-8:]` | 10 min | pending |
| 8 | Deploy region Groq ke qareeb (US) + persistent disk | 1–2 h | pending |
| 9 | Rate limiting + quota public `/api/call/*` par | 1 h | pending |

### 5.0 Before / after (same machine, same benchmark)

| Measurement | Before | After |
|---|---|---|
| DB insert / update | 103–116 ms | **0.1 ms** |
| DB list calls (100 rows) | 2.8 ms | 0.8 ms |
| TTS cached phrase | — | **1.1 ms** |
| POST `/api/call/start` | 1 905 ms | **17.8 ms** |
| POST `/api/call/{id}/text` (naya reply) | 2 799 ms | 2 603 ms |
| POST `/api/call/{id}/audio` (repeat/cached reply) | 2 737 ms | **881 ms** |
| POST `/api/call/{id}/end` | 517 ms | 531 ms |
| Login | 97 ms | 101 ms |
| GET `/api/calls` | 5.1 ms | 5.9 ms |

Baqi bacha hua latency **sirf TTS** hai. `TTS_ENGINE=piper` (local) ne ise niche la diya hai; `edge` default hai kyunki uske liye koi model download nahi chahiye.

### 5.0.1 Piper implemented — same-session TTS comparison

`app/ai.py` mein `speak()` ab engine switch karta hai (`config.TTS_ENGINE`), `main.voice()` ka cache dono par kaam karta hai, aur API `audio_mime` bhejti hai taake browser WAV bajaye.

| Text | edge-tts | piper (same machine, ~56% loaded, 2 cores) |
|---|---|---|
| `"Sure, may I have your name?"` | 1 612 ms | **459 ms** |
| `"Your appointment is booked for tomorrow at 10:00. Anything else?"` | 1 753 ms | **1 255 ms** |
| Urdu (آپ کی اپائنٹمنٹ…) | ~1 650 ms | **746 ms** |
| Cached phrase (second time) | — | **0.8 ms** |

Machine caveat: ye box 2 cores / 4 threads ka hai aur benchmark ke waqt load 56% tha. Khaali machine par wahi 27-char jumla **171 ms** mein bana tha, is liye 4+ core deploy par numbers behtar honge. Piper CPU par chalta hai — har concurrent call ek core jaisa hissa leti hai.

Verified: English + Urdu dono voices WAV (22 050 Hz, 16-bit mono) dete hain, browser `<audio>` bajata hai; model load ek dafa (~1.2 s idle / ~3.5 s loaded) hota hai, har turn par nahi.

### 5.0.2 End-to-end with piper (same benchmark)

| Measurement | edge | piper |
|---|---|---|
| Call start (cached greeting) | 17.8 ms | 43.6 ms *(pehli dafa: ~1.6 s + model load)* |
| Text turn (naya reply) | 2 603 ms | **1 618 ms** |
| Audio turn (cached reply) | 881 ms | **1 067 ms** |
| STT | 371 ms | 573 ms *(machine load)* |


> **Correction (measured after this report):** reply chhota karne se TTS **kam nahi** hota — edge-tts ka overhead text ki lambai se azaad, fixed hai (`"Yes."` = 4 chars bhi 1 659 ms leta hai, 92 chars 1 771 ms). Length kam karne ka faida sirf audio playtime mein hai, latency mein nahi.

### 5.1 TTS comparison (measured on this machine)

| Engine | Pehla audio | Poora audio | Cost | Urdu |
|---|---|---|---|---|
| edge-tts (current) | 1 293–1 617 ms | 1 659–2 122 ms | free, unofficial | ✅ `ur-PK-UzmaNeural` |
| **Piper local (CPU)** | **82–262 ms** | **82–563 ms** | free, offline | ✅ `ur_PK-aegis_female-medium` |
| Groq Orpheus `canopylabs/orpheus-v1-english` | — | — | free tier | ❌ (English/Arabic only) |
| ElevenLabs Flash / Azure / Deepgram Aura | 75–400 ms | 300–800 ms | paid | ✅ |

Notes:
- Piper ka model load **1 160 ms** (one-time, app startup par), synthesis ke waqt nahi.
- Piper raw 16-bit PCM deta hai — 44-byte WAV header wrap karna parta hai (`wave` module) taake browser `<audio>` bajaye.
- Groq Orpheus ab `playai-tts` ka replacement hai, magar is account par `requires terms acceptance` error aata hai — console se org admin terms accept kare tab test ho sakta hai.

---

## 6. Limitations of this report

- Single machine (Windows, local SSD), Groq free tier + edge-tts public endpoint. Aapke deploy region (e.g. Render Singapore) se numbers ±30% badal sakte hain.
- Load test sirf 3 parallel LLM turns tak. 10+ concurrent calls par SQLite write lock aur Groq rate limit (TPM/RPM) asli limit honge — test nahi kiye.
- `TestClient` (in-process ASGI) use hua, is liye real network/TLS browser→server hop shamil nahi. LAN par ye 5–20 ms add karega, mobile 4G par 50–150 ms.
- Audio turn ke liye edge-tts ka MP3 `speech.webm` naam se bheja gaya (browser `step.mp4`/`step.webm` bhejta hai). Pipeline latency same hai, sirf container label different.
- Token/latency breakdown per stage instrumented nahi hai (`X-Timings` header missing) — neeche diya gaya chhota patch ise production mein measure karne ke liye useful hoga.

### Optional: production instrumentation

```python
# main.py — add header so real users ke timings bhi collect hon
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

Script throwaway DB (`%TEMP%\voicedesk-bench.db`) use karti hai, aapka `voicedesk.db` touch nahi hota. Real Groq key `.env` se aati hai, is liye ~30–40 API calls consume hoti hain per run.
