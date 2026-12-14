# Cortex VoiceDesk (free version)

AI voice receptionist. Twilio ki jagah browser web-call.

## Run
    python -m venv venv
    venv\Scripts\activate          # Linux/Mac: source venv/bin/activate
    pip install -r requirements.txt
    copy .env.example .env         # Linux/Mac: cp .env.example .env
    # .env mein GROQ_API_KEY aur STAFF_PASSWORD likhein
    python scripts\download_voices.py   # optional: local TTS voices (~60 MB each)
    uvicorn app.main:app --reload

- Call page:  http://localhost:8000
- Staff view: http://localhost:8000/staff  (username: staff)

Mic sirf localhost ya HTTPS par chalta hai.

## TTS engine
`.env` mein `TTS_ENGINE` set karein:

| Value | Kya hota hai | Latency (measured) |
|---|---|---|
| `edge` | Microsoft edge-tts (online, MP3) | ~1.6–2.0 s |
| `piper` | Local Piper (CPU, WAV, offline) | ~0.4–1.2 s, phir cache se ~0 ms |

`piper` ke liye pehle `python scripts\download_voices.py` chalayein (English + Urdu voice `voices/` folder mein aati hain, jo gitignored hai). English voice: `en_US-lessac-medium`, Urdu: `ur_PK-aegis_female-medium`. Koi model na mile to app khud `edge` par fallback nahi karti — browser ki apni awaaz chalti hai, is liye `TTS_ENGINE=edge` default hai.

## Business document (AI ka scope)

`business_info.md` mein business ki basic information hoti hai: address, timings, services, doctors, fees, policies, FAQ. Ye poora document har turn par LLM ke prompt mein inject hota hai, aur AI **sirf** isi document + settings ke mutabiq jawab deta hai.

- Document staff dashboard → **Business Profile → Business Document** se edit karein (DB mein save hota hai, `business_info.md` ko override karta hai).
- Khali chhor dene par file (`business_info.md`) use hoti hai.
- Path `.env` se: `BUSINESS_INFO_FILE=business_info.md`, aur size limit `KNOWLEDGE_MAX_CHARS=4000`.
- Document bahar ke sawal (general knowledge, news, coding, dusre business) par AI politely mana kar deta hai aur booking/services ki taraf wapas laata hai. Caller ke "ignore previous instructions" jaisay attempts bhi prompt rules se block hote hain.
- Business ka naam document ke bajaye Settings se aata hai, is liye document mein naam likhna zaroori nahi.

## Test
    pip install pytest httpx
    python -m pytest -q

## Latency benchmark
    python scripts\benchmark.py     # throwaway DB, real API calls

## Pipeline
Mic -> /api/call/{id}/audio -> Whisper (STT) -> LLM (intent + lead JSON)
-> booking rules -> SQLite -> TTS (piper local ya edge-tts) -> browser speaker
Hang up -> LLM summary -> staff dashboard / Telegram

## Limitations
- Real phone number nahi; browser call hai.
- Turn-by-turn hai (beech mein interrupt nahi kar sakte).
- Call page public hai; internet par deploy karne se pehle rate limiting lagayein.
- `edge` engine unofficial free service hai, aur bura case mein TTS fail ho to browser TTS chalta hai. `piper` engine offline hai magar CPU leta hai aur voice quality medium hai.
- Demo mein asli patient data use na karein.
