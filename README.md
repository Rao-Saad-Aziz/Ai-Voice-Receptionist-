# Cortex VoiceDesk (free version)

AI voice receptionist. Twilio ki jagah browser web-call.

## Run
    python -m venv venv
    venv\Scripts\activate          # Linux/Mac: source venv/bin/activate
    pip install -r requirements.txt
    copy .env.example .env         # Linux/Mac: cp .env.example .env
    # .env mein GROQ_API_KEY aur STAFF_PASSWORD likhein
    uvicorn app.main:app --reload

- Call page:  http://localhost:8000
- Staff view: http://localhost:8000/staff  (username: staff)

Mic sirf localhost ya HTTPS par chalta hai.

## Test
    pip install pytest httpx
    python -m pytest -q

## Pipeline
Mic -> /api/call/{id}/audio -> Whisper (STT) -> LLM (intent + lead JSON)
-> booking rules -> SQLite -> edge-tts -> browser speaker
Hang up -> LLM summary -> staff dashboard / Telegram

## Limitations
- Real phone number nahi; browser call hai.
- Turn-by-turn hai (beech mein interrupt nahi kar sakte).
- Call page public hai; internet par deploy karne se pehle rate limiting lagayein.
- edge-tts unofficial free service hai; fail ho to browser TTS chalta hai.
- Demo mein asli patient data use na karein.
