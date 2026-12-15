"""FastAPI server. The browser is the phone (instead of Twilio)."""
import hashlib
import hmac
import logging
import secrets
import time
import uuid
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field, field_validator, model_validator

from . import ai, config, db, dialog

STATIC = config.ROOT / "static"
TEMPLATES = config.ROOT / "templates"
# Leave room for the multipart envelope under Vercel's 4.5 MB request limit.
MAX_AUDIO = (4 if config.ON_VERCEL else 5) * 1024 * 1024
SESSION_COOKIE = "voicedesk_session"
SESSION_TTL = 86400
# HTML pages always revalidate so CSS/JS updates show up at once (no stale page).
HTML_HEADERS = {"Cache-Control": "no-cache, must-revalidate"}
log = logging.getLogger("voicedesk")

# Supabase already holds the production schema. Vercel build workers may
# inspect the app, so keep schema initialization out of that import.
if not config.ON_VERCEL:
    db.init()
app = FastAPI(title="Cortex VoiceDesk")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
security = HTTPBasic(auto_error=False)
ALL_TIMEZONES = sorted(available_timezones())


@app.exception_handler(db.DatabaseNotConfigured)
async def database_not_configured(request: Request, exc: db.DatabaseNotConfigured):
    log.error("%s", exc)
    return JSONResponse({"detail": "The call database is not configured."}, status_code=503)


class TextTurn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=4, max_length=200)
    confirm_password: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def passwords_match(self):
        if self.new_password != self.confirm_password:
            raise ValueError("New passwords do not match")
        return self


class BusinessSettings(BaseModel):
    business_name: str = Field(min_length=1, max_length=120)
    services: str = Field(min_length=1, max_length=500)
    open_hour: int = Field(ge=0, le=23)
    close_hour: int = Field(ge=1, le=24)
    timezone: str = Field(min_length=1, max_length=100)
    call_language: Literal["en", "ur"] = "en"
    knowledge: str = Field(default="", max_length=config.KNOWLEDGE_MAX_CHARS)

    @field_validator("business_name", "services", "timezone")
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty")
        return cleaned

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Invalid IANA timezone") from exc
        return value

    @model_validator(mode="after")
    def valid_hours(self):
        if self.open_hour >= self.close_hour:
            raise ValueError("Opening hour must be earlier than closing hour")
        return self


def now():
    return datetime.now(db.get_tz()).isoformat(timespec="seconds")


def active_call(call_id: str):
    call = db.get_call(call_id)
    if not call or call["ended_at"]:
        raise HTTPException(404, "Call not found or already ended")
    return call_id


def _session_key() -> bytes:
    return hashlib.sha256(f"voicedesk:{db.staff_secret_version()}".encode()).digest()


def _verify_credentials(username: str, password: str) -> bool:
    return bool(
        secrets.compare_digest(username.encode(), b"staff")
        and db.verify_staff_password(password)
    )


def _make_session_token() -> str:
    exp = int(time.time()) + SESSION_TTL
    sig = hmac.new(_session_key(), f"staff:{exp}".encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def _set_session_cookie(request: Request, response: Response) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=_make_session_token(),
        httponly=True,
        secure=config.ON_VERCEL or request.url.scheme == "https",
        samesite="lax",
        max_age=SESSION_TTL,
        path="/",
    )


def _verify_session_token(token: str | None) -> bool:
    if not token or not db.staff_secret_version() or "." not in token:
        return False
    exp_str, sig = token.split(".", 1)
    if not exp_str.isdigit() or int(exp_str) <= int(time.time()):
        return False
    expected = hmac.new(_session_key(), f"staff:{exp_str}".encode(), hashlib.sha256).hexdigest()
    return secrets.compare_digest(sig, expected)


def is_staff_authenticated(request: Request, cred: HTTPBasicCredentials | None) -> bool:
    if _verify_session_token(request.cookies.get(SESSION_COOKIE)):
        return True
    if cred is not None and _verify_credentials(cred.username, cred.password):
        return True
    return False


def staff_only(request: Request, cred: HTTPBasicCredentials | None = Depends(security)):
    if not is_staff_authenticated(request, cred):
        raise HTTPException(401, "Wrong login")


_TTS_CACHE: dict[str, str] = {}
_TTS_CACHE_MAX = 128


async def voice(text):
    """TTS with an in-memory cache for repeated sentences. On failure the browser speaks instead."""
    cached = _TTS_CACHE.get(text.strip())
    if cached:
        return cached
    try:
        audio = await ai.speak(text)
    except Exception:
        log.exception("TTS failed")
        return None
    if audio:
        if len(_TTS_CACHE) >= _TTS_CACHE_MAX:
            _TTS_CACHE.pop(next(iter(_TTS_CACHE)))
        _TTS_CACHE[text.strip()] = audio
    return audio


async def respond(call_id, heard):
    try:
        result = await run_in_threadpool(dialog.handle_turn, call_id, heard)
    except Exception:
        log.exception("LLM turn failed")
        raise HTTPException(502, "AI service error. Check the server terminal.")
    return {**result, "heard": heard, "audio": await voice(result["reply"]),
            "audio_mime": ai.audio_mime()}


@app.get("/")
def home():
    return FileResponse(TEMPLATES / "index.html", headers=HTML_HEADERS)


@app.post("/api/call/start")
async def start_call():
    call_id = uuid.uuid4().hex
    settings = db.get_business_settings()
    lang = settings["call_language"]
    greeting = config.greeting_for(settings["business_name"], lang)
    db.create_call(call_id, now())
    db.add_message(call_id, "assistant", greeting)
    return {"call_id": call_id, "reply": greeting,
            "audio": await voice(greeting), "lang": lang,
            "audio_mime": ai.audio_mime()}


@app.post("/api/call/{call_id}/audio")
async def audio_turn(call_id: str = Depends(active_call), file: UploadFile = File(...)):
    data = await file.read(MAX_AUDIO + 1)
    if len(data) > MAX_AUDIO:
        raise HTTPException(413, "Audio too large")
    name = "turn.mp4" if "mp4" in (file.content_type or "") else "turn.webm"
    try:
        heard = await run_in_threadpool(ai.transcribe, data, name)
    except Exception:
        log.exception("STT failed")
        raise HTTPException(502, "Speech-to-text error. Check the API key / limit.")
    if not heard:
        raise HTTPException(422, "Nothing was heard")
    return await respond(call_id, heard)


@app.post("/api/call/{call_id}/text")
async def text_turn(body: TextTurn, call_id: str = Depends(active_call)):
    return await respond(call_id, body.text)


@app.post("/api/call/{call_id}/end")
def end_call(call_id: str):
    if not db.get_call(call_id):
        raise HTTPException(404, "Call not found")
    dialog.finish_call(call_id, now())
    return {"ok": True}


@app.get("/staff/login")
def staff_login_page(request: Request):
    if _verify_session_token(request.cookies.get(SESSION_COOKIE)):
        return RedirectResponse("/staff", status_code=302)
    return FileResponse(TEMPLATES / "login.html", headers=HTML_HEADERS)


@app.post("/api/staff/login")
def staff_login(body: LoginRequest, request: Request, response: Response):
    if not _verify_credentials(body.username.strip(), body.password):
        raise HTTPException(401, "Invalid username or password")
    _set_session_cookie(request, response)
    return {"ok": True}


@app.post("/api/staff/logout")
def staff_logout(response: Response):
    response.delete_cookie(key=SESSION_COOKIE, path="/")
    return {"ok": True}


@app.get("/staff")
def staff_page(request: Request):
    if not _verify_session_token(request.cookies.get(SESSION_COOKIE)):
        return RedirectResponse("/staff/login", status_code=302)
    return FileResponse(TEMPLATES / "staff.html", headers=HTML_HEADERS)


@app.get("/api/settings", dependencies=[Depends(staff_only)])
def get_business_settings():
    return {**db.get_business_settings(), "timezones": ALL_TIMEZONES}


@app.put("/api/settings", dependencies=[Depends(staff_only)])
def update_business_settings(body: BusinessSettings):
    db.save_settings(body.model_dump())
    return db.get_business_settings()


@app.put("/api/staff/password", dependencies=[Depends(staff_only)])
def change_staff_password(body: ChangePasswordRequest, request: Request, response: Response):
    if not _verify_credentials("staff", body.current_password):
        raise HTTPException(400, "Current password is incorrect")
    db.save_settings({"staff_password_hash": db.hash_password(body.new_password)})
    _set_session_cookie(request, response)
    return {"ok": True}


@app.get("/api/calls", dependencies=[Depends(staff_only)])
def calls():
    return db.list_calls()


@app.get("/api/calls/{call_id}", dependencies=[Depends(staff_only)])
def call_detail(call_id: str):
    call = db.get_call(call_id)
    if not call:
        raise HTTPException(404, "Call not found")
    return {**call, "messages": db.get_messages(call_id), "booking": db.get_booking(call_id)}
