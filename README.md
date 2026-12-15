# Cortex VoiceDesk (free version)

AI voice receptionist with browser calls, appointment booking, and a staff dashboard.

## Deploy to Vercel with Supabase

1. In Vercel, import this GitHub repository. Use the **FastAPI** framework preset,
   the repository root, and the default install and build commands. Vercel
   loads `app.main:app` and installs the runtime dependencies from `pyproject.toml`.
2. Under **Settings → Environment Variables**, add these to **Production**.

   | Variable | Value |
   | --- | --- |
   | `DATABASE_URL` | Supabase Postgres **Transaction pooler** URI (port 6543) from **Connect** in Supabase. Use the database password and `sslmode=require`. The Session pooler URI also works. |
   | `GROQ_API_KEY` | Groq API key for transcription and conversation. |
   | `STAFF_PASSWORD` | Strong staff password when the database has no saved staff password hash. Username is `staff`. |

   The database URL is a server-side credential. Preview deployments need their
   own environment variables if they should support calls. Use a separate test
   database for previews that will create calls or bookings.
3. Deploy and open `/` for the receptionist and `/staff` for the dashboard.
   Verify a test call and check that it appears in the dashboard.

The Vercel app uses your existing Supabase tables. For a new, empty database,
configure its URL locally and run `python -c "from app import db; db.init()"`
once. This creates missing tables while preserving existing rows.

Vercel uses online voice synthesis (the default `TTS_ENGINE=edge`) and accepts
recordings up to 4 MiB. The browser microphone needs HTTPS or localhost.

## Project layout

| Path | Contents |
| --- | --- |
| `app/` | FastAPI routes, AI, bookings, and database logic |
| `templates/`, `static/` | Browser pages and public styles |
| `streamlit_app.py`, `pages/` | Optional Streamlit interface |
| `scripts/`, `tests/` | Local tools and automated tests |
| `docs/` | Historical project and benchmark notes |

## Run
    python -m venv venv
    venv\Scripts\activate          # Linux/Mac: source venv/bin/activate
    pip install -r requirements.txt
    copy .env.example .env         # Linux/Mac: cp .env.example .env
    # set GROQ_API_KEY and STAFF_PASSWORD in .env
    python scripts\download_voices.py   # optional: local TTS voices (~60 MB each)
    uvicorn app.main:app --reload

- Call page:  http://localhost:8000
- Staff view: http://localhost:8000/staff  (username: staff)

The microphone only works on localhost or HTTPS.

## Streamlit UI (free hosting)

`streamlit_app.py` is a second, fully self-contained front end: one page for the call, `pages/1_Staff.py` for staff. It reuses the same `app/` logic, so both front ends share the database.

    streamlit run streamlit_app.py

- Call page: Streamlit runs it as `streamlit_app.py`
- Staff page: the "Staff" entry in the sidebar (`pages/1_Staff.py`)

**Deploy on Streamlit Community Cloud (free)**

1. Push the repo to GitHub.
2. https://share.streamlit.io → *New app* → pick the repo and branch `main`.
3. Main file path: `streamlit_app.py`. Python version: 3.13 is a safe choice.
4. *Advanced settings → Secrets* and paste (TOML, same keys as `.streamlit/secrets.toml.example`):

       GROQ_API_KEY = "gsk_..."
       STAFF_PASSWORD = "change-me"
       DATABASE_URL = "postgresql://postgres.<ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require"
       BUSINESS_NAME = "City Care Clinic"
       TTS_ENGINE = "edge"

5. Deploy. The app is public over HTTPS, so the browser can use the microphone.

Notes for the Streamlit version:

- **Storage:** the Cloud disk is ephemeral, so SQLite data is lost on every reboot. Point `DATABASE_URL` at Supabase to keep calls, bookings and settings.
- **Microphone:** `st.audio_input` records one answer at a time (record → stop → send), so the call is turn based and each turn is a little slower than the browser page. Text input works too.
- **TTS:** `edge` is the default and needs nothing. If you set `piper`, the models in `voices/` are gitignored and missing on the Cloud; the app then falls back to `edge` automatically (a warning is logged).
- **Sleep:** a Community Cloud app sleeps after 12 hours without visitors; the next visit wakes it (the first load is slower). Supabase free projects pause after 7 days of inactivity — resume them from the dashboard.
- Secrets are read from `st.secrets` (see `app/streamlit_boot.py`), and `.env` is still used for local runs.

## TTS engine
Set `TTS_ENGINE` in `.env`:

| Value | What it is | Latency (measured) |
|---|---|---|
| `edge` | Microsoft edge-tts (online, MP3) | ~1.6–2.0 s |
| `piper` | Local Piper (CPU, WAV, offline) | ~0.4–1.2 s, then ~0 ms from cache |

For `piper`, run `python scripts\download_voices.py` first (it puts the English and Urdu voices in `voices/`, which is gitignored). English voice: `en_US-lessac-medium`, Urdu: `ur_PK-aegis_female-medium`. If a model is missing the app does not fall back to `edge` on its own — the browser uses its own speech synthesis instead, which is why `TTS_ENGINE=edge` is the default.

## Business document (the AI's scope)

`business_info.md` holds the basic business information: address, timings, services, doctors, fees, policies, FAQ. The whole document is injected into the LLM prompt on every turn, and the AI answers **only** from this document plus the settings.

- Edit the document in the staff dashboard under **Business Profile → Business Document** (it is saved in the DB and overrides `business_info.md`).
- Leave it empty to fall back to the file (`business_info.md`).
- Configured via `.env`: `BUSINESS_INFO_FILE=business_info.md`, with a size limit of `KNOWLEDGE_MAX_CHARS=4000`.
- Off-topic questions (general knowledge, news, coding, other businesses) are politely refused and steered back to bookings and services. Prompt-injection attempts such as "ignore previous instructions" are blocked by the prompt rules.
- The business name comes from Settings, not from the document, so there is no need to repeat it in the document.

## Database (SQLite or Supabase Postgres)

By default everything is stored in `voicedesk.db` (SQLite, zero setup). To use a hosted Postgres — Supabase's free tier is enough:

1. Create a Supabase project and copy the connection string from
   **Project Settings → Database → Connection string → Session pooler** (IPv4).
2. Put it in `.env`:
       DATABASE_URL=postgresql://postgres.<ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require
   (`SUPABASE_DB_URL` works as an alias for `DATABASE_URL`.)
3. Install the driver: `pip install "psycopg[binary]"` (already in `requirements.txt`).
4. Restart the app; the tables are created automatically on the first run.

Notes:
- With `DATABASE_URL` empty the app keeps using SQLite, so local dev and the test suite need no database server.
- Use the **Session pooler** (port 5432) or **Transaction pooler** (port 6543) string if your network has no IPv6 — the direct `db.<ref>.supabase.co` host is IPv6-only.
- Supabase free projects are paused after 7 days of inactivity; resume from the dashboard and the app reconnects.
- Existing local data: `python scripts\migrate_sqlite_to_postgres.py` is a dry run; add `--apply` to wipe the Postgres tables and copy every row (settings and the staff password hash included).
- Both backends share the same schema. SQL is written with `?` placeholders and translated to `%s` for Postgres, and each thread reuses one connection (SQLite avoids the WAL fsync on close, Postgres avoids a TLS handshake per request).

## Test
    pip install pytest httpx
    python -m pytest -q

## Latency benchmark
    python scripts\benchmark.py     # throwaway DB, real API calls

## Pipeline
Mic -> /api/call/{id}/audio -> Whisper (STT) -> LLM (intent + lead JSON)
-> booking rules -> SQLite -> TTS (piper local or edge-tts) -> browser speaker
Hang up -> LLM summary -> staff dashboard / Telegram

## Limitations
- No real phone number; it is a browser call.
- Turn-by-turn only (no interrupting mid-turn).
- The call page is public; add rate limiting before deploying it to the internet.
- The `edge` engine is an unofficial free service, and if TTS fails the browser voice takes over. The `piper` engine is offline but costs CPU and its voice quality is only medium.
- Do not use real patient data in a demo.
