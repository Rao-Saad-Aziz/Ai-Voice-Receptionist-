"""Booking rules live in Python. The LLM only extracts data; the code decides."""
from datetime import datetime

from . import config, db


def book(call_id, lead):
    """Return (success, code)."""
    settings = db.get_business_settings()
    tz = db.get_tz(settings["timezone"])
    try:
        slot = datetime.strptime(f"{lead['date']} {lead['time']}", "%Y-%m-%d %H:%M")
    except (KeyError, ValueError):
        return False, "invalid"
    if slot.replace(tzinfo=tz) <= datetime.now(tz):
        return False, "past"
    if not (settings["open_hour"] <= slot.hour < settings["close_hour"]):
        return False, "closed"
    if slot.minute not in (0, 30):
        return False, "half_hour"
    try:
        with db.connect() as c:
            c.execute("INSERT INTO bookings (call_id, name, phone, service, slot) VALUES (?,?,?,?,?)",
                      (call_id, lead["name"], lead["phone"], lead["service"],
                       slot.strftime("%Y-%m-%d %H:%M")))
    except Exception as exc:
        if db.is_integrity_error(exc):
            return False, "taken"
        raise
    return True, "booked"


MESSAGES = {
    "en": {
        "booked": "Your appointment is booked for {date} at {time}. Anything else?",
        "invalid": "I could not understand the date or time. Please say it again.",
        "past": "That time has already passed. Which other time suits you?",
        "closed": "We are open from {open}:00 to {close}:00. Please pick a time in these hours.",
        "half_hour": "Appointments start on the hour or half hour. Which time would you like?",
        "taken": "Sorry, that slot is not available. Please pick another time.",
    },
    "ur": {
        "booked": "آپ کی اپائنٹمنٹ {date} کو {time} بجے بک ہو گئی ہے۔ کچھ اور؟",
        "invalid": "تاریخ یا وقت سمجھ نہیں آیا، دوبارہ بتائیں۔",
        "past": "یہ وقت گزر چکا ہے، کوئی اور وقت بتائیں۔",
        "closed": "ہم {open} بجے سے {close} بجے تک کھلے ہیں، اسی دوران کا وقت بتائیں۔",
        "half_hour": "اپائنٹمنٹ پورے یا آدھے گھنٹے پر ہوتی ہے، کون سا وقت چاہیے؟",
        "taken": "معذرت، یہ وقت دستیاب نہیں۔ کوئی اور وقت بتائیں۔",
    },
}


def spoken_result(code, lead):
    settings = db.get_business_settings()
    table = MESSAGES.get(settings["call_language"], MESSAGES["en"])
    return table[code].format(date=lead.get("date"), time=lead.get("time"),
                              open=settings["open_hour"], close=settings["close_hour"])
