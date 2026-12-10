"""Teen AI services: STT (Groq Whisper), LLM (Groq), TTS (edge-tts)."""
import base64
import json
from datetime import datetime
from functools import lru_cache

import edge_tts
from groq import BadRequestError, Groq

from . import config, db


@lru_cache
def client():
    return Groq(api_key=config.GROQ_API_KEY, timeout=30)


def transcribe(audio: bytes, filename: str) -> str:
    lang = db.get_business_settings()["call_language"]
    result = client().audio.transcriptions.create(
        file=(filename, audio), model=config.STT_MODEL, language=lang)
    return result.text.strip()


def system_prompt(lead, booked):
    settings = db.get_business_settings()
    now = datetime.now(db.get_tz(settings["timezone"]))
    language = "Urdu (Urdu script)" if settings["call_language"] == "ur" else "English"
    return f"""You are the phone receptionist of {settings["business_name"]}.
Services: {settings["services"]}. Open {settings["open_hour"]}:00 to {settings["close_hour"]}:00.
Now: {now:%A %Y-%m-%d %H:%M}.
Reply in {language}, 1-2 short spoken sentences, one question at a time, no markdown.
Goal: find the intent, then collect name, phone, service, date, time for a booking.
Before booking, repeat all details and ask the caller to confirm.
Set "confirmed" to true only when the caller says yes to those repeated details.
Never say a booking is done yourself; the system announces it.
The last bookable slot is {settings["close_hour"] - 1}:30; never offer a later time.
Never invent prices or medical advice; say a staff member will call back.
Already collected: {json.dumps(lead, ensure_ascii=False)}. Booking done: {booked}.

Always answer with ONLY a JSON object, even when asking a question:
{{"reply": "text to speak",
 "intent": "booking|enquiry|complaint|other",
 "lead": {{"name": null, "phone": null, "service": null, "date": "YYYY-MM-DD or null", "time": "HH:MM 24h or null"}},
 "confirmed": false,
 "end_call": false}}"""


def _object(properties):
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


_OPTIONAL = {"type": ["string", "null"]}

TURN_SCHEMA = _object({
    "reply": {"type": "string"},
    "intent": {"type": "string", "enum": ["booking", "enquiry", "complaint", "other"]},
    "lead": _object({k: _OPTIONAL for k in ("name", "phone", "service", "date", "time")}),
    "confirmed": {"type": "boolean"},
    "end_call": {"type": "boolean"},
})
SUMMARY_SCHEMA = _object({"summary": {"type": "string"}})


def _json_completion(messages, name, schema):
    """Strict schema: model ko isi shape ka JSON dena parta hai. Fail ho to ek retry."""
    for attempt in (1, 2):
        try:
            response = client().chat.completions.create(
                model=config.LLM_MODEL, messages=messages, temperature=0.2,
                reasoning_effort="low",
                response_format={"type": "json_schema", "json_schema": {
                    "name": name, "strict": True, "schema": schema}})
            return json.loads(response.choices[0].message.content)
        except BadRequestError as error:
            if "json_validate_failed" not in str(error) or attempt == 2:
                raise


def next_turn(history, lead, booked):
    messages = [{"role": "system", "content": system_prompt(lead, booked)}, *history[-12:]]
    try:
        return _json_completion(messages, "turn", TURN_SCHEMA)
    except BadRequestError as error:
        # Model ne JSON ke bajaye seedha jumla de diya ho to wahi bol do, call na tootay.
        body = error.body if isinstance(error.body, dict) else {}
        text = (body.get("error") or {}).get("failed_generation", "").strip()
        if not text or text.startswith("{"):
            lang = db.get_business_settings()["call_language"]
            text = ("معذرت، دوبارہ بتائیں۔" if lang == "ur"
                    else "Sorry, could you say that again?")
        return {"reply": text, "confirmed": False, "end_call": False}


def summarize(history):
    transcript = "\n".join(f"{m['role']}: {m['content']}" for m in history)
    return _json_completion([
        {"role": "system", "content": "Summarise this call for staff in 2-3 English sentences, "
         "including any follow-up needed. Respond in JSON."},
        {"role": "user", "content": transcript},
    ], "summary", SUMMARY_SCHEMA)["summary"]


async def speak(text: str) -> str:
    """Text -> base64 MP3."""
    audio = bytearray()
    voice_name = config.tts_voice_for(db.get_business_settings()["call_language"])
    async for chunk in edge_tts.Communicate(text, voice_name).stream():
        if chunk["type"] == "audio":
            audio.extend(chunk["data"])
    return base64.b64encode(bytes(audio)).decode()
