"""Conversation logic: ek turn andar, receptionist ka jawab bahar."""
import json
import logging
import urllib.request

from . import ai, booking, config, db

FIELDS = ("name", "phone", "service", "date", "time")
log = logging.getLogger("voicedesk")


def qualify(intent, lead):
    """Lead scoring: hot / warm / cold."""
    if intent == "booking" and lead.get("phone") and lead.get("service"):
        return "hot"
    if lead.get("phone") or lead.get("service"):
        return "warm"
    return "cold"


def handle_turn(call_id, text):
    call = db.get_call(call_id)
    db.add_message(call_id, "user", text)
    booked = db.get_booking(call_id) is not None

    result = ai.next_turn(db.get_messages(call_id), call["lead"], booked)

    lead = dict(call["lead"])
    for key in FIELDS:
        value = (result.get("lead") or {}).get(key)
        if value:
            lead[key] = str(value).strip()
    intent = result.get("intent") or call["intent"]
    if call["intent"] == "booking":
        intent = "booking"
    reply = str(result.get("reply") or "Sorry, could you repeat that?")
    end_call = result.get("end_call") is True

    if result.get("confirmed") is True and not booked and all(lead.get(k) for k in FIELDS):
        ok, code = booking.book(call_id, lead)
        booked = ok
        reply = booking.spoken_result(code, lead)
        end_call = False

    db.update_call(call_id, intent=intent, lead=lead, score=qualify(intent, lead))
    db.add_message(call_id, "assistant", reply)
    return {"reply": reply, "intent": intent, "lead": lead, "booked": booked, "end_call": end_call}


def send_telegram(message):
    if not (config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID):
        return
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage",
        data=json.dumps({"chat_id": config.TELEGRAM_CHAT_ID, "text": message}).encode(),
        headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(request, timeout=10)
    except OSError:
        # URL mein token hota hai, is liye exception print nahi karte.
        log.warning("Telegram summary could not be sent")


def finish_call(call_id, ended_at):
    call = db.get_call(call_id)
    if call["ended_at"]:
        return call["summary"]
    history = db.get_messages(call_id)
    if any(m["role"] == "user" for m in history):
        try:
            summary = ai.summarize(history)
        except Exception:
            log.exception("Summary failed")
            summary = "Summary unavailable. Please read the lead details."
    else:
        summary = "Caller did not say anything."
    db.update_call(call_id, ended_at=ended_at, summary=summary)
    row = db.get_booking(call_id)
    send_telegram(f"New call ({call['score']})\nIntent: {call['intent']}\n"
                  f"Lead: {json.dumps(call['lead'], ensure_ascii=False)}\n"
                  f"Booking: {row['slot'] if row else 'none'}\n{summary}")
    return summary
