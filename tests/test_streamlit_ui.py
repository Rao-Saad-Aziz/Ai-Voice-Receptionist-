"""The Streamlit pages are executed with AppTest (no browser, no network calls)."""
import pytest

pytest.importorskip("streamlit")

from pathlib import Path

from streamlit.testing.v1 import AppTest

from app import config, db, dialog, streamlit_boot

ROOT = Path(__file__).resolve().parent.parent
CALL_PAGE = str(ROOT / "streamlit_app.py")
STAFF_PAGE = str(ROOT / "pages" / "1_Staff.py")
SETTINGS_FIELDS = ("business_name", "services", "open_hour", "close_hour",
                   "timezone", "call_language", "knowledge")


@pytest.fixture
def fake_ai(monkeypatch):
    """UI tests never call Groq or a TTS engine."""
    monkeypatch.setattr(streamlit_boot, "tts", lambda sentence, lang: None)
    monkeypatch.setattr(dialog, "handle_turn", lambda call_id, text: {
        "reply": "Sure, may I have your name?", "intent": "booking",
        "lead": {"name": None}, "booked": False, "end_call": False})
    monkeypatch.setattr(dialog, "finish_call", lambda call_id, ended_at: "Stub summary.")


@pytest.fixture
def keep_settings():
    """Put the database back the way it was (the suite shares one test DB)."""
    before = db.get_settings()
    yield
    after = db.get_settings()
    defaults = {
        "business_name": config.BUSINESS_NAME, "services": config.SERVICES,
        "open_hour": config.OPEN_HOUR, "close_hour": config.CLOSE_HOUR,
        "timezone": config.TIMEZONE_NAME, "call_language": config.CALL_LANGUAGE,
        "knowledge": "",
    }
    for field in SETTINGS_FIELDS:
        if field in before:
            db.save_settings({field: before[field]})
        elif field in after:
            db.save_settings({field: defaults[field]})


@pytest.fixture
def ui_password():
    """Give the UI tests a known staff password, then restore the previous hash."""
    previous = db.get_settings().get("staff_password_hash")
    db.save_settings({"staff_password_hash": db.hash_password("uipass")})
    yield "uipass"
    db.save_settings({"staff_password_hash": previous or ""})


def test_call_page_start_screen(fake_ai):
    at = AppTest.from_file(CALL_PAGE, default_timeout=120).run()
    assert not at.exception, [str(e.value) for e in at.exception]
    assert at.title[0].value == "📞 Cortex VoiceDesk"
    assert sorted(b.label for b in at.button) == ["End call", "New call", "Start call"]
    assert at.chat_input == []


def test_call_page_text_turn_and_hangup(fake_ai):
    at = AppTest.from_file(CALL_PAGE, default_timeout=120).run()
    next(b for b in at.button if b.label == "Start call").click().run()
    assert not at.exception, [str(e.value) for e in at.exception]

    at.chat_input[0].set_value("I need an appointment").run()
    assert not at.exception, [str(e.value) for e in at.exception]
    markdown = [m.value for m in at.markdown]
    assert "I need an appointment" in markdown
    assert "Sure, may I have your name?" in markdown

    next(b for b in at.button if b.label == "End call").click().run()
    assert not at.exception, [str(e.value) for e in at.exception]
    assert any("Call ended" in item.value for item in at.success)
    assert any("Stub summary." in m.value for m in at.markdown)
    assert any(b.label == "Start a new call" for b in at.button)


def test_staff_page_requires_login(ui_password):
    at = AppTest.from_file(STAFF_PAGE, default_timeout=120).run()
    assert not at.exception, [str(e.value) for e in at.exception]
    assert at.title[0].value == "🗂️ Staff sign in"
    assert not at.tabs

    at.text_input[1].set_value("wrong-password")
    at.button[0].click().run()
    assert any("Invalid username" in item.value for item in at.error)
    assert at.title[0].value == "🗂️ Staff sign in"


def test_staff_login_opens_the_dashboard(ui_password):
    at = AppTest.from_file(STAFF_PAGE, default_timeout=120).run()
    at.text_input[1].set_value(ui_password)
    at.button[0].click().run()
    assert not at.exception, [str(e.value) for e in at.exception]
    assert at.title[0].value == "🗂️ Staff dashboard"
    assert [tab.label for tab in at.tabs] == [
        "Calls & Leads", "Business Settings", "Password"]
    assert [(m.label, m.value) for m in at.metric][:1] == [("Calls", str(len(db.list_calls())))]


def test_staff_dashboard_saves_business_settings(ui_password, keep_settings):
    at = AppTest.from_file(STAFF_PAGE, default_timeout=120)
    at.session_state["staff_ok"] = True
    at.run()
    assert not at.exception, [str(e.value) for e in at.exception]

    at.text_input[0].set_value("UI Test Clinic")
    at.number_input[0].set_value(11)
    at.number_input[1].set_value(19)
    next(b for b in at.button if b.label == "Save settings").click().run()
    assert not at.exception, [str(e.value) for e in at.exception]

    settings = db.get_business_settings()
    assert settings["business_name"] == "UI Test Clinic"
    assert (settings["open_hour"], settings["close_hour"]) == (11, 19)


def test_staff_password_mismatch_is_rejected(ui_password):
    at = AppTest.from_file(STAFF_PAGE, default_timeout=120)
    at.session_state["staff_ok"] = True
    at.run()
    assert not at.exception, [str(e.value) for e in at.exception]

    previous = db.get_settings().get("staff_password_hash")
    at.text_input[2].set_value(ui_password)
    at.text_input[3].set_value("abcdef")
    at.text_input[4].set_value("abcdeg")
    next(b for b in at.button if b.label == "Change password").click().run()
    assert not at.exception, [str(e.value) for e in at.exception]
    assert any("do not match" in item.value for item in at.error)
    assert db.get_settings().get("staff_password_hash") == previous
