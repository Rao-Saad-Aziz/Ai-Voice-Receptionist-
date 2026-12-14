"""Streamlit call page: the browser is the phone (mic -> Groq -> Piper/edge-tts).

Run locally with:  streamlit run streamlit_app.py
On Streamlit Community Cloud set the main file to ``streamlit_app.py``.
"""
import hashlib
import uuid

import streamlit as st

st.set_page_config(page_title="Cortex VoiceDesk", page_icon="📞", layout="centered")

from app.streamlit_boot import bootstrap, now_iso, tts  # noqa: E402

bootstrap()

from app import ai, config, db, dialog  # noqa: E402

DEFAULTS = {
    "call_id": None,
    "messages": [],
    "audio": None,
    "autoplay": False,
    "summary": None,
    "ended": False,
    "last_audio": None,
    "last_result": None,
    "error": None,
}
for _key, _value in DEFAULTS.items():
    if _key not in st.session_state:
        st.session_state[_key] = list(_value) if isinstance(_value, list) else _value


def start_call() -> None:
    settings = db.get_business_settings()
    lang = settings["call_language"]
    greeting = config.greeting_for(settings["business_name"], lang)
    call_id = uuid.uuid4().hex
    try:
        db.create_call(call_id, now_iso())
        db.add_message(call_id, "assistant", greeting)
    except Exception as exc:
        st.session_state.error = f"Could not start the call: {type(exc).__name__}: {exc}"
        return

    st.session_state.call_id = call_id
    st.session_state.messages = [{"role": "assistant", "content": greeting}]
    st.session_state.audio = tts(greeting, lang)
    st.session_state.autoplay = True
    st.session_state.summary = None
    st.session_state.ended = False
    st.session_state.last_result = None
    st.session_state.last_audio = None
    st.session_state.error = None


def reset_call() -> None:
    for key in DEFAULTS:
        st.session_state.pop(key, None)


def end_call() -> None:
    call_id = st.session_state.call_id
    if not call_id or st.session_state.ended:
        return
    with st.spinner("Writing the call summary...", show_time=True):
        try:
            st.session_state.summary = dialog.finish_call(call_id, now_iso())
        except Exception as exc:
            st.session_state.summary = f"Summary failed: {type(exc).__name__}: {exc}"
    st.session_state.ended = True


def respond(heard: str) -> None:
    """One turn: text (from speech or typing) -> receptionist reply + audio."""
    call_id = st.session_state.call_id
    lang = db.get_business_settings()["call_language"]
    st.session_state.messages.append({"role": "user", "content": heard})
    with st.spinner("The receptionist is thinking...", show_time=True):
        try:
            result = dialog.handle_turn(call_id, heard)
        except Exception as exc:
            st.session_state.error = f"AI service error: {type(exc).__name__}: {exc}"
            return
        st.session_state.last_result = result
        st.session_state.messages.append({"role": "assistant", "content": result["reply"]})
        st.session_state.audio = tts(result["reply"], lang)
        st.session_state.autoplay = True
    if result.get("end_call"):
        end_call()


def handle_audio(clip) -> bool:
    """Transcribe a fresh recording. Returns True when the UI state changed."""
    data = clip.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    if digest == st.session_state.last_audio:
        return False
    st.session_state.last_audio = digest
    with st.spinner("Transcribing...", show_time=True):
        try:
            heard = ai.transcribe(data, "turn.wav")
        except Exception as exc:
            st.session_state.error = (
                f"Speech-to-text error: {type(exc).__name__}: {exc}. "
                "Check the Groq key and its quota.")
            return True
    if not heard:
        st.session_state.error = "Nothing was heard. Please try again."
        return True
    respond(heard)
    return True


settings = db.get_business_settings()
call_id = st.session_state.call_id

with st.sidebar:
    st.subheader("Call")
    if call_id:
        status = "ended" if st.session_state.ended else "in progress"
        st.caption(f"ID `{call_id[:8]}` — {status}")
    else:
        st.caption("No call yet")
    if st.button("End call", width="stretch",
                 disabled=not call_id or st.session_state.ended):
        end_call()
        st.rerun()
    if st.button("New call", width="stretch", disabled=not st.session_state.ended):
        reset_call()
        st.rerun()

    result = st.session_state.last_result
    if result:
        st.divider()
        st.metric("Intent", result["intent"])
        st.metric("Booked", "yes" if result.get("booked") else "no")
        if result.get("lead"):
            st.caption("Lead")
            st.json(result["lead"])

    st.divider()
    st.caption(
        f"Business: **{settings['business_name']}**\n\n"
        f"Hours: {settings['open_hour']:02d}:00–{settings['close_hour']:02d}:00 "
        f"({settings['timezone']})\n\n"
        f"TTS: {config.TTS_ENGINE}")

st.title("📞 Cortex VoiceDesk")

if not call_id:
    st.write(
        "Talk to the AI receptionist. It answers only from the business document and the "
        "settings saved in the staff dashboard, and it can book an appointment.")
    st.caption(
        f"{settings['business_name']} · {settings['call_language'].upper()} · "
        f"{settings['open_hour']:02d}:00–{settings['close_hour']:02d}:00 · "
        f"{settings['timezone']}")
    if not config.GROQ_API_KEY:
        st.error("`GROQ_API_KEY` is not set. Add it to `.env` (or to the Streamlit secrets).")
    if st.session_state.error:
        st.error(st.session_state.error)
    if st.button("Start call", type="primary", width="stretch"):
        start_call()
        st.rerun()
    st.stop()

if st.session_state.ended:
    st.success("Call ended. The summary is saved and the call is in the staff dashboard.")
    if st.session_state.summary:
        with st.expander("Call summary", expanded=True):
            st.write(st.session_state.summary)

with st.container(height=420, border=True):
    if not st.session_state.messages:
        st.caption("The conversation will appear here.")
    for message in st.session_state.messages:
        role = "assistant" if message["role"] == "assistant" else "user"
        with st.chat_message(role, avatar="🤖" if role == "assistant" else "🧑"):
            st.write(message["content"])

if st.session_state.audio:
    audio_bytes, audio_mime = st.session_state.audio
    st.audio(audio_bytes, format=audio_mime,
             autoplay=bool(st.session_state.pop("autoplay", False)))
    st.caption("Latest reply. Use the player to hear it again.")

if st.session_state.error:
    st.error(st.session_state.error)
    st.session_state.error = None

if st.session_state.ended:
    if st.button("Start a new call", type="primary", width="stretch"):
        reset_call()
        st.rerun()
else:
    clip = st.audio_input(
        "🎤 Speak your answer, then press stop",
        key="mic",
        help="Allow microphone access when the browser asks. Chrome and Edge work best.")
    if clip is not None and handle_audio(clip):
        st.rerun()
    typed = st.chat_input("Or type your reply here")
    if typed:
        respond(typed)
        st.rerun()
