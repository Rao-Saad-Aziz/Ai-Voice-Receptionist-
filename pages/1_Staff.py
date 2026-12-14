"""Staff dashboard: sign in, calls & leads, business settings, password.

Reached from ``streamlit_app.py`` in the sidebar (Streamlit multipage).
"""
import secrets
from zoneinfo import available_timezones

import streamlit as st

st.set_page_config(page_title="Staff · Cortex VoiceDesk", page_icon="🗂️", layout="wide")

from app.streamlit_boot import bootstrap  # noqa: E402

bootstrap()

from app import config, db  # noqa: E402


def credentials_ok(username: str, password: str) -> bool:
    return bool(
        secrets.compare_digest(username.strip().encode(), b"staff")
        and db.verify_staff_password(password)
    )


def fmt_slot(slot: str | None) -> str:
    return slot or "—"


if not st.session_state.get("staff_ok"):
    st.title("🗂️ Staff sign in")
    st.caption("Username: `staff`. The password is `STAFF_PASSWORD` from the settings, "
               "or the one you changed in the dashboard.")
    with st.form("login"):
        username = st.text_input("Username", value="staff")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in", type="primary")
    if submitted:
        try:
            ok = credentials_ok(username, password)
        except Exception as exc:
            st.error(f"Login check failed: {type(exc).__name__}: {exc}")
        else:
            if ok:
                st.session_state.staff_ok = True
                st.rerun()
            st.error("Invalid username or password")
    st.stop()

with st.sidebar:
    st.subheader("Staff")
    st.caption(f"Store: {'Postgres' if db.using_postgres() else 'SQLite'}")
    if st.button("Sign out", width="stretch"):
        st.session_state.pop("staff_ok", None)
        st.rerun()

st.title("🗂️ Staff dashboard")

calls_tab, settings_tab, password_tab = st.tabs(
    ["Calls & Leads", "Business Settings", "Password"])

with calls_tab:
    calls = db.list_calls()
    live = sum(1 for c in calls if not c["ended_at"])
    booked = sum(1 for c in calls if c.get("slot"))
    hot = sum(1 for c in calls if c["score"] == "hot")
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Calls", len(calls))
    col2.metric("Bookings", booked)
    col3.metric("Hot leads", hot)
    col4.metric("Live now", live)

    if not calls:
        st.info("No calls yet. Start a call from the call page and it will show up here.")
    else:
        rows = []
        for call in calls:
            lead = call["lead"] or {}
            rows.append({
                "Started": call["started_at"],
                "Status": "ended" if call["ended_at"] else "live",
                "Intent": call["intent"],
                "Score": call["score"],
                "Name": lead.get("name") or "",
                "Phone": lead.get("phone") or "",
                "Service": lead.get("service") or "",
                "Slot": fmt_slot(call.get("slot")),
                "Summary": (call["summary"] or "")[:70],
            })
        st.dataframe(rows, hide_index=True, width="stretch")

        labels = {
            call["id"]: (f"{call['started_at']} · {call['intent']} · "
                         f"{(call['lead'] or {}).get('name') or 'no name'}")
            for call in calls
        }
        chosen = st.selectbox("Open a call", options=list(labels), format_func=labels.get)
        call = db.get_call(chosen)
        booking = db.get_booking(chosen)

        left, right = st.columns([2, 1])
        with left:
            st.subheader("Transcript")
            with st.container(height=420, border=True):
                for message in db.get_messages(chosen):
                    role = "assistant" if message["role"] == "assistant" else "user"
                    with st.chat_message(role):
                        st.write(message["content"])
        with right:
            st.subheader("Lead")
            st.json(call["lead"] or {})
            st.subheader("Booking")
            if booking:
                st.success(f"{booking['slot']}\n\n{booking['service']} · "
                           f"{booking['name']} · {booking['phone']}")
            else:
                st.caption("No booking for this call.")
            st.subheader("Summary")
            st.write(call["summary"] or "No summary (the call may still be live).")

with settings_tab:
    settings = db.get_business_settings()
    raw = db.get_settings()
    source = ("saved in the database" if raw.get("knowledge")
              else "default from `business_info.md`")
    st.caption(f"Business document source: {source} · "
               f"{len(settings['knowledge'])} characters")

    timezones = sorted(available_timezones())

    with st.form("business_settings"):
        st.subheader("Business profile")
        business_name = st.text_input("Business name", settings["business_name"])
        services = st.text_input("Services (comma separated)", settings["services"])
        col1, col2 = st.columns(2)
        open_hour = col1.number_input("Opening hour", min_value=0, max_value=23,
                                      value=int(settings["open_hour"]), step=1)
        close_hour = col2.number_input("Closing hour", min_value=1, max_value=24,
                                       value=int(settings["close_hour"]), step=1)
        timezone = st.selectbox(
            "Timezone", timezones,
            index=timezones.index(settings["timezone"]) if settings["timezone"] in timezones else 0)
        language = st.selectbox(
            "Call language", ["en", "ur"],
            index=0 if settings["call_language"] == "en" else 1,
            format_func=lambda code: {"en": "English", "ur": "Urdu"}.get(code, code))

        st.subheader("Business document")
        st.caption(
            "The AI answers only from this document and the settings above. Anything not "
            "covered here gets \u201ca staff member will confirm\u201d. Markdown is allowed. "
            "Leave it empty to fall back to `business_info.md`.")
        knowledge = st.text_area(
            "Business document", value=settings["knowledge"], height=320,
            max_chars=config.KNOWLEDGE_MAX_CHARS,
            placeholder="Key business info: address, timings, fees, doctors, policies, FAQ...",
            label_visibility="collapsed")
        saved = st.form_submit_button("Save settings", type="primary")

    if saved:
        if not business_name.strip() or not services.strip():
            st.error("Business name and services cannot be empty.")
        elif int(open_hour) >= int(close_hour):
            st.error("Opening hour must be earlier than closing hour.")
        else:
            db.save_settings({
                "business_name": business_name.strip(),
                "services": services.strip(),
                "open_hour": int(open_hour),
                "close_hour": int(close_hour),
                "timezone": timezone,
                "call_language": language,
                "knowledge": knowledge.strip(),
            })
            st.success("Settings saved. New calls use them immediately.")
            st.rerun()

with password_tab:
    st.caption("The staff username is `staff`. Changing the password signs you out everywhere.")
    with st.form("change_password"):
        current = st.text_input("Current password", type="password")
        new = st.text_input("New password", type="password")
        confirm = st.text_input("Confirm new password", type="password")
        changed = st.form_submit_button("Change password")
    if changed:
        if not db.verify_staff_password(current):
            st.error("Current password is incorrect.")
        elif len(new) < 4:
            st.error("The new password must be at least 4 characters.")
        elif new != confirm:
            st.error("The new passwords do not match.")
        else:
            db.save_settings({"staff_password_hash": db.hash_password(new)})
            st.success("Password changed. Use the new one next time you sign in.")
