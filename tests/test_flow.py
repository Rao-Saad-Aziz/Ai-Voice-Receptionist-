"""Full flow test with the AI services faked: python -m pytest -q"""
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app import ai, main

DAY = (date.today() + timedelta(days=3)).isoformat()


def fake_turn(time):
    return lambda history, lead, booked: {
        "reply": "ok", "intent": "booking", "confirmed": True, "end_call": False,
        "lead": {"name": "Ali", "phone": "000", "service": "dental", "date": DAY, "time": time}}


async def fake_speak(text):
    return "AAAA"


def test_booking_flow(monkeypatch):
    monkeypatch.setattr(ai, "speak", fake_speak)
    monkeypatch.setattr(ai, "summarize", lambda history: "Dental booking.")
    monkeypatch.setattr(ai, "transcribe", lambda data, name: "book dental")
    client = TestClient(main.app)

    def start():
        return client.post("/api/call/start").json()["call_id"]

    monkeypatch.setattr(ai, "next_turn", fake_turn("10:00"))
    first = start()
    r = client.post(f"/api/call/{first}/audio", files={"file": ("a.webm", b"x", "audio/webm")}).json()
    assert r["booked"] and "booked" in r["reply"]

    # The same slot must not be booked twice
    r = client.post(f"/api/call/{start()}/text", json={"text": "same time"}).json()
    assert not r["booked"] and "not available" in r["reply"]

    monkeypatch.setattr(ai, "next_turn", fake_turn("22:00"))
    r = client.post(f"/api/call/{start()}/text", json={"text": "late"}).json()
    assert not r["booked"] and "open from" in r["reply"]

    assert client.post(f"/api/call/{first}/end").status_code == 200
    assert client.post(f"/api/call/{first}/text", json={"text": "hi"}).status_code == 404

    assert client.get("/api/calls").status_code == 401
    assert client.get("/api/calls", auth=("staff", "bad")).status_code == 401
    rows = client.get("/api/calls", auth=("staff", "pw")).json()
    done = next(c for c in rows if c["id"] == first)
    assert done["score"] == "hot" and done["summary"] == "Dental booking."


def test_panel_and_assets():
    client = TestClient(main.app)
    assert client.get("/static/style.css").status_code == 200
    assert client.get("/static/staff.html").status_code == 404
    r = client.get("/staff", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/staff/login"
    assert "Staff Panel Login" in client.get("/staff/login").text
    assert 'href="/staff"' in client.get("/").text

    # Cookie login flow
    assert client.post("/api/staff/login", json={"username": "staff", "password": "bad"}).status_code == 401
    assert client.post("/api/staff/login", json={"username": "staff", "password": "pw"}).status_code == 200
    assert "Call & Lead Dashboard" in client.get("/staff").text

    cid = client.post("/api/call/start").json()["call_id"]
    detail = client.get(f"/api/calls/{cid}").json()
    assert detail["messages"][0]["role"] == "assistant"

    # Logout clears session (even if browser cached old Basic Auth header)
    assert client.post("/api/staff/logout").status_code == 200
    assert client.get(f"/api/calls/{cid}").status_code == 401
    assert "Staff Panel Login" in client.get("/staff/login", auth=("staff", "pw")).text
    assert client.get("/staff", auth=("staff", "pw"), follow_redirects=False).status_code == 302
    assert client.get(f"/api/calls/{cid}", auth=("staff", "pw")).json()["messages"][0]["role"] == "assistant"


def test_vercel_requires_postgres_for_calls(monkeypatch):
    from app import config

    monkeypatch.setattr(config, "ON_VERCEL", True)
    client = TestClient(main.app, base_url="https://testserver")
    assert client.get("/").status_code == 200
    assert client.post("/api/call/start").status_code == 503


def test_business_settings_update(monkeypatch):
    monkeypatch.setattr(ai, "speak", fake_speak)
    client = TestClient(main.app)
    assert client.get("/api/settings").status_code == 401
    assert client.post("/api/staff/login", json={"username": "staff", "password": "pw"}).status_code == 200

    cur = client.get("/api/settings").json()
    assert cur["business_name"] == "City Care Clinic"
    assert "Asia/Karachi" in cur["timezones"]

    # Validation checks
    bad_hours = {**cur, "open_hour": 18, "close_hour": 9}
    bad_hours.pop("timezones", None)
    assert client.put("/api/settings", json=bad_hours).status_code == 422

    bad_tz = {**cur, "timezone": "Invalid/Zone"}
    bad_tz.pop("timezones", None)
    assert client.put("/api/settings", json=bad_tz).status_code == 422

    bad_lang = {**cur, "call_language": "fr"}
    bad_lang.pop("timezones", None)
    assert client.put("/api/settings", json=bad_lang).status_code == 422

    # Valid update applies immediately to greeting, prompt, language, and booking hours
    updated = client.put("/api/settings", json={
        "business_name": "Apex Dental Studio",
        "services": "whitening, implants, orthodontics",
        "open_hour": 10,
        "close_hour": 20,
        "timezone": "Asia/Dubai",
        "call_language": "ur",
    }).json()
    assert updated["business_name"] == "Apex Dental Studio"
    assert updated["open_hour"] == 10 and updated["close_hour"] == 20
    assert updated["timezone"] == "Asia/Dubai"
    assert updated["call_language"] == "ur"

    started = client.post("/api/call/start").json()
    assert started["lang"] == "ur"
    assert "Apex Dental Studio" in started["reply"]
    assert "السلام علیکم" in started["reply"]

    prompt = ai.system_prompt({}, False)
    assert "Apex Dental Studio" in prompt
    assert "whitening, implants, orthodontics" in prompt
    assert "Open 10:00 to 20:00" in prompt
    assert "Urdu (Urdu script)" in prompt

    monkeypatch.setattr(ai, "next_turn", fake_turn("09:00"))
    early = client.post(f"/api/call/{started['call_id']}/text", json={"text": "9am"}).json()
    assert not early["booked"] and "10" in early["reply"] and "20" in early["reply"]

    monkeypatch.setattr(ai, "next_turn", fake_turn("19:00"))
    evening = client.post(f"/api/call/{started['call_id']}/text", json={"text": "7pm"}).json()
    assert evening["booked"]


def test_change_staff_password():
    client = TestClient(main.app)
    assert client.post("/api/staff/login", json={"username": "staff", "password": "pw"}).status_code == 200

    assert client.put("/api/staff/password", json={
        "current_password": "wrong",
        "new_password": "newpass123",
        "confirm_password": "newpass123",
    }).status_code == 400

    assert client.put("/api/staff/password", json={
        "current_password": "pw",
        "new_password": "newpass123",
        "confirm_password": "other",
    }).status_code == 422

    assert client.put("/api/staff/password", json={
        "current_password": "pw",
        "new_password": "newpass123",
        "confirm_password": "newpass123",
    }).status_code == 200

    # Session stays valid after password change
    assert client.get("/api/settings").status_code == 200

    # Old password no longer works, new password works
    assert client.post("/api/staff/logout").status_code == 200
    assert client.post("/api/staff/login", json={"username": "staff", "password": "pw"}).status_code == 401
    assert client.post("/api/staff/login", json={"username": "staff", "password": "newpass123"}).status_code == 200
