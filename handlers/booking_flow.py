"""
Patient booking on WhatsApp — one simple flow for Out Patient, Ultrasound and Lab:

    service → patient name → age → date → time → confirm → booked

Returning patients skip name/age with one tap. Patients can see, reschedule
or cancel their booking from "My Appointments" or the buttons on the
confirmation message (those buttons carry the booking id, so they keep
working days later).
"""

import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import schedule
from button_payloads import (
    BookingPayload,
    GlobalPayload,
    LAB_TEST_MAP,
    OPD_CONCERN_MAP,
    US_NON_PREGNANT_SCAN_MAP,
    US_PREGNANT_SCAN_MAP,
)
from database import (
    cancel_appointment,
    get_appointment,
    get_recent_patient_profiles,
    get_upcoming_user_appointments,
    notify_staff,
    save_appointment,
    update_appointment_slot,
)
from handlers.common_booking import MENU_BUTTON, generate_booking_id, main_menu_list, parse_age, parse_name
from state_machine import ConversationState, Session, SubState

logger = logging.getLogger(__name__)

DATE_PREFIX = "DATE_"
TIME_PREFIX = "TIME_"

# Department per conversation state, and how its services are listed
DEPARTMENT_BY_STATE = {
    ConversationState.OPD_FLOW.value: schedule.OPD,
    ConversationState.ULTRASOUND_FLOW.value: schedule.ULTRASOUND,
    ConversationState.LAB_FLOW.value: schedule.LAB,
}

CATALOG = {
    schedule.OPD: {
        "prefix": "OPD",
        "title": "Out Patient",
        "question": "What is the visit for?",
        "sections": [("Consultation", OPD_CONCERN_MAP)],
    },
    schedule.ULTRASOUND: {
        "prefix": "USG",
        "title": "Ultrasound",
        "question": "Which scan do you need?",
        "sections": [("Pregnancy scans", US_PREGNANT_SCAN_MAP), ("Other scans", US_NON_PREGNANT_SCAN_MAP)],
    },
    schedule.LAB: {
        "prefix": "LAB",
        "title": "Lab Services",
        "question": "Which test do you need?",
        "sections": [("Tests", LAB_TEST_MAP)],
    },
}


def service_catalog() -> Dict[str, List[str]]:
    """{department: [service names]} — used by the staff panel too."""
    return {
        dept: [meta["name"] for _, mapping in cfg["sections"] for meta in mapping.values()]
        for dept, cfg in CATALOG.items()
    }


def _service_map(department: str) -> Dict[str, Dict]:
    out: Dict[str, Dict] = {}
    for _, mapping in CATALOG[department]["sections"]:
        out.update(mapping)
    return out


def _yes(text: str) -> bool:
    return (text or "").strip().lower() in {"yes", "y", "ok", "okay", "confirm", "confirmed", "done", "sure"}


# ---------------------------------------------------------------------------
# Screens (WhatsApp messages)
# ---------------------------------------------------------------------------
def service_menu(department: str, intro: str = None) -> Dict[str, Any]:
    cfg = CATALOG[department]
    return {
        "text": intro or f"*{cfg['title']}*\n\n{cfg['question']}",
        "list": {
            "button_text": "Select",
            "sections": [
                {
                    "title": title,
                    "rows": [
                        {"id": pid, "title": (meta.get("short") or meta["name"])[:24]}
                        for pid, meta in mapping.items()
                    ],
                }
                for title, mapping in cfg["sections"]
            ],
        },
    }


def _ask_name(intro: str = "") -> Dict[str, Any]:
    head = f"{intro}\n\n" if intro else ""
    return {"text": f"{head}👤 Please type the *patient's name*.\n\nExample: Anitha"}


def _ask_age(name: str) -> Dict[str, Any]:
    return {"text": f"Thank you. What is *{name}'s age*?\n\nExample: 28"}


def _date_menu(department: str, intro: str, exclude_booking_id: str = None) -> Optional[Dict[str, Any]]:
    dates = schedule.available_dates(department, exclude_booking_id=exclude_booking_id)
    if not dates:
        return None
    return {
        "text": intro,
        "list": {
            "button_text": "Choose Date",
            "sections": [
                {
                    "title": "Available dates",
                    "rows": [
                        {
                            "id": f"{DATE_PREFIX}{d['id']}",
                            "title": d["label"][:24],
                            "description": f"{d['free']} time slot{'s' if d['free'] != 1 else ''} free",
                        }
                        for d in dates
                    ],
                }
            ],
        },
    }


def _no_dates(clinic: dict) -> Dict[str, Any]:
    return {
        "text": (
            "Sorry, all appointments are full for the coming days.\n\n"
            f"Please call reception: 📞 {clinic.get('reception_phone') or clinic.get('phone', '')}"
        ),
        "buttons": [MENU_BUTTON],
    }


def _time_menu(date_str: str, department: str, exclude_booking_id: str = None,
               intro: str = None) -> Optional[Dict[str, Any]]:
    slots = schedule.free_slots(date_str, department, exclude_booking_id)
    if not slots:
        return None
    sections: Dict[str, List[Dict]] = {}
    for s in slots:
        left = s["left"]
        row = {"id": f"{TIME_PREFIX}{schedule.slot_id(s['time'])}", "title": s["label"]}
        if s["capacity"] > 0:  # only limited services show places left
            row["description"] = "Last place!" if left == 1 else f"{left} places left"
        sections.setdefault(s["session"] or "Time", []).append(row)
    rows_sections = [{"title": name, "rows": rows} for name, rows in sections.items()]
    rows_sections.append({
        "title": "Other",
        "rows": [{"id": BookingPayload.CHANGE_DATE, "title": "📅 Change date", "description": "Pick another day"}],
    })
    return {
        "text": intro or f"📅 *{schedule.date_label(date_str)}*\n\nChoose a time:",
        "list": {"button_text": "Choose Time", "sections": rows_sections},
    }


def _summary(ctx: Dict[str, Any]) -> str:
    return (
        f"👤 {ctx.get('patient_name')}, {ctx.get('age')} yrs\n"
        f"🩺 {CATALOG[ctx['department']]['title']} – {ctx.get('service')}\n"
        f"📅 {schedule.date_label(ctx.get('date'))} ({_long_date(ctx.get('date'))})\n"
        f"⏰ {schedule.label_for(ctx.get('time'))}"
    )


def _long_date(date_str: str) -> str:
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").strftime("%d %b %Y")
    except (TypeError, ValueError):
        return date_str or ""


def _confirm_screen(ctx: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "text": f"Please check and confirm:\n\n{_summary(ctx)}",
        "buttons": [
            {"id": BookingPayload.CONFIRM, "title": "✅ Confirm"},
            {"id": BookingPayload.CHANGE_TIME, "title": "🕒 Change time"},
            {"id": GlobalPayload.CANCEL, "title": "❌ Cancel"},
        ],
    }


def _booked_screen(booking_id: str, ctx: Dict[str, Any], clinic: dict, title: str = "Appointment confirmed") -> Dict[str, Any]:
    return {
        "text": (
            f"✅ *{title}*\n\n"
            f"{_summary(ctx)}\n"
            f"🆔 {booking_id}\n\n"
            f"Please come 10 minutes early and bring any previous reports.\n"
            f"📍 {clinic.get('address', '')}\n"
            f"📞 {clinic.get('reception_phone') or clinic.get('phone', '')}"
        ),
        "buttons": [
            {"id": f"{BookingPayload.RESCHEDULE_PREFIX}{booking_id}", "title": "🔁 Reschedule"},
            {"id": f"{BookingPayload.CANCEL_PREFIX}{booking_id}", "title": "❌ Cancel booking"},
            MENU_BUTTON,
        ],
    }


# ---------------------------------------------------------------------------
# New booking
# ---------------------------------------------------------------------------
def start_prompt(department: str) -> Dict[str, Any]:
    return service_menu(department)


def _after_service(session: Session, service_name: str) -> Dict[str, Any]:
    profiles = get_recent_patient_profiles(session.user_id, limit=2)
    session.set_context("profiles", profiles)
    if profiles:
        session.set_sub_state(SubState.CHOOSE_PATIENT)
        buttons = [
            {"id": f"{BookingPayload.PATIENT_PREFIX}{i}", "title": f"{p['name']}, {p['age']}"[:20]}
            for i, p in enumerate(profiles)
        ]
        buttons.append({"id": BookingPayload.PATIENT_NEW, "title": "👤 Someone else"})
        return {"text": f"✅ {service_name}\n\nWho is the appointment for?", "buttons": buttons}
    session.set_sub_state(SubState.ENTER_NAME)
    return _ask_name(f"✅ {service_name}")


def _to_dates(session: Session, clinic: dict, intro: str) -> Tuple[Dict[str, Any], bool, None]:
    menu = _date_menu(session.get_context("department"), intro)
    if not menu:
        return _no_dates(clinic), True, None
    session.set_sub_state(SubState.SELECT_DATE)
    return menu, False, None


def _to_times(session: Session, clinic: dict, date_str: str, intro: str = None) -> Tuple[Dict[str, Any], bool, None]:
    menu = _time_menu(date_str, session.get_context("department"), intro=intro)
    if not menu:
        return _to_dates(session, clinic, f"Sorry, *{schedule.date_label(date_str)}* is now full. Please choose another date:")
    session.set_context("date", date_str)
    session.set_sub_state(SubState.SELECT_TIME)
    return menu, False, None


def handle_booking(session: Session, message: str, clinic: dict, clinic_id: str = None,
                   is_button: bool = False) -> Tuple[Dict[str, Any], bool, Optional[Dict[str, Any]]]:
    """Returns (response, flow_complete, booking_ctx)."""
    department = DEPARTMENT_BY_STATE.get(session.current_state) or session.get_context("department")
    session.set_context("department", department)
    sub = session.sub_state
    msg = (message or "").strip()

    # --- 1. Service ---
    if sub in (None, SubState.SELECT_SERVICE.value) or sub not in {
        SubState.CHOOSE_PATIENT.value, SubState.ENTER_NAME.value, SubState.ENTER_AGE.value,
        SubState.SELECT_DATE.value, SubState.SELECT_TIME.value, SubState.CONFIRM.value,
    }:
        services = _service_map(department)
        if msg not in services:
            session.set_sub_state(SubState.SELECT_SERVICE)
            return service_menu(department, None if not msg else "Please choose from the list:"), False, None
        meta = services[msg]
        session.set_context("service", meta["name"])
        session.set_context("service_type", f"{CATALOG[department]['prefix'].lower()}_{meta['id']}")
        return _after_service(session, meta["name"]), False, None

    # --- 2. Patient ---
    if sub == SubState.CHOOSE_PATIENT.value:
        profiles = session.get_context("profiles") or []
        if msg.startswith(BookingPayload.PATIENT_PREFIX) and msg != BookingPayload.PATIENT_NEW:
            try:
                p = profiles[int(msg[len(BookingPayload.PATIENT_PREFIX):])]
            except (ValueError, IndexError):
                p = None
            if p:
                session.set_context("patient_name", p["name"])
                session.set_context("age", p["age"])
                return _to_dates(session, clinic, f"👤 {p['name']}, {p['age']} yrs\n\n📅 Choose a date:")
        if msg == BookingPayload.PATIENT_NEW or is_button:
            session.set_sub_state(SubState.ENTER_NAME)
            return _ask_name(), False, None
        session.set_sub_state(SubState.ENTER_NAME)
        sub = SubState.ENTER_NAME.value  # typed a name straight away — fall through

    if sub == SubState.ENTER_NAME.value:
        if is_button:
            return _ask_name(), False, None
        name, age, err = parse_name(msg)
        if err:
            return {"text": err}, False, None
        session.set_context("patient_name", name)
        if age:
            session.set_context("age", age)
            return _to_dates(session, clinic, f"👤 {name}, {age} yrs\n\n📅 Choose a date:")
        session.set_sub_state(SubState.ENTER_AGE)
        return _ask_age(name), False, None

    if sub == SubState.ENTER_AGE.value:
        if is_button:
            return _ask_age(session.get_context("patient_name")), False, None
        age, err = parse_age(msg)
        if err:
            return {"text": err}, False, None
        session.set_context("age", age)
        return _to_dates(session, clinic,
                         f"👤 {session.get_context('patient_name')}, {age} yrs\n\n📅 Choose a date:")

    # --- 3. Date ---
    if sub == SubState.SELECT_DATE.value:
        if msg.startswith(DATE_PREFIX):
            date_str = msg[len(DATE_PREFIX):]
            if any(d["id"] == date_str for d in schedule.available_dates(department)):
                return _to_times(session, clinic, date_str)
            return _to_dates(session, clinic, "That date is no longer available. Please choose another:")
        return _to_dates(session, clinic, "📅 Please choose a date from the list:")

    # --- 4. Time ---
    if sub == SubState.SELECT_TIME.value:
        if msg == BookingPayload.CHANGE_DATE:
            return _to_dates(session, clinic, "📅 Choose a date:")
        if msg.startswith(TIME_PREFIX):
            time_str = schedule.time_from_id(msg[len(TIME_PREFIX):])
            if schedule.is_slot_free(session.get_context("date"), time_str, department):
                session.set_context("time", time_str)
                session.set_sub_state(SubState.CONFIRM)
                return _confirm_screen(session.context), False, None
            return _to_times(session, clinic, session.get_context("date"),
                             "Sorry, that time just filled up. Please choose another time:")
        return _to_times(session, clinic, session.get_context("date"), "⏰ Please choose a time from the list:")

    # --- 5. Confirm ---
    if sub == SubState.CONFIRM.value:
        if msg == BookingPayload.CHANGE_TIME:
            return _to_times(session, clinic, session.get_context("date"))
        if msg == BookingPayload.CONFIRM or (not is_button and _yes(msg)):
            return _finalize(session, clinic, clinic_id)
        return _confirm_screen(session.context), False, None

    session.set_sub_state(SubState.SELECT_SERVICE)
    return service_menu(department), False, None


def _finalize(session: Session, clinic: dict, clinic_id: str = None):
    ctx = session.context
    department = ctx["department"]
    if not schedule.is_slot_free(ctx.get("date"), ctx.get("time"), department):
        return _to_times(session, clinic, ctx.get("date"), "Sorry, that time just filled up. Please choose another time:")

    booking_id = generate_booking_id(CATALOG[department]["prefix"])
    saved = save_appointment(
        booking_id=booking_id,
        user_id=session.user_id,
        patient_name=ctx.get("patient_name", "Patient"),
        department=department,
        department_name=department,
        doctor=ctx.get("service", ""),
        date=ctx.get("date"),
        time_slot=ctx.get("time"),
        clinic_id=clinic_id or "default",
        service_type=ctx.get("service_type", "appointment"),
        phone=session.user_id,
        notes=json.dumps({"service": ctx.get("service")}, ensure_ascii=True),
        age=ctx.get("age"),
    )
    if not saved:
        return {"text": "❌ Sorry, booking failed. Please try again or call reception.", "buttons": [MENU_BUTTON]}, True, None

    notify_staff(
        title="New appointment",
        message=(
            f"{ctx.get('patient_name')} ({ctx.get('age')}) | {CATALOG[department]['title']} – {ctx.get('service')} | "
            f"{schedule.date_label(ctx.get('date'))} {schedule.label_for(ctx.get('time'))} | {booking_id}"
        ),
        category="appointment",
        reference_id=booking_id,
        user_id=session.user_id,
        payload={"booking_id": booking_id, "date": ctx.get("date"), "time": ctx.get("time")},
    )
    booking_ctx = {"booking_id": booking_id}
    return _booked_screen(booking_id, ctx, clinic), True, booking_ctx


# ---------------------------------------------------------------------------
# My appointments: view / reschedule / cancel
# ---------------------------------------------------------------------------
def _ctx_from_appointment(appt: Dict[str, Any]) -> Dict[str, Any]:
    department = appt.get("department_name") or appt.get("department") or schedule.OPD
    if department not in CATALOG:
        department = schedule.OPD
    service = appt.get("doctor") or ""
    try:
        service = json.loads(appt.get("notes") or "{}").get("service") or service
    except (ValueError, TypeError):
        pass
    return {
        "booking_id": appt["booking_id"],
        "patient_name": appt.get("patient_name"),
        "age": appt.get("age") or "-",
        "department": department,
        "service": service or CATALOG[department]["title"],
        "date": appt.get("date"),
        "time": appt.get("time"),
    }


def _own_upcoming(user_id: str, booking_id: str) -> Optional[Dict[str, Any]]:
    appt = get_appointment(booking_id)
    today = datetime.now().strftime("%Y-%m-%d")
    if not appt or appt.get("user_id") != user_id:
        return None
    if appt.get("status") != "confirmed" or (appt.get("date") or "") < today:
        return None
    return appt


def _manage_screen(appt: Dict[str, Any], clinic: dict) -> Dict[str, Any]:
    ctx = _ctx_from_appointment(appt)
    return {
        "text": f"📋 *Your appointment*\n\n{_summary(ctx)}\n🆔 {appt['booking_id']}",
        "buttons": [
            {"id": f"{BookingPayload.RESCHEDULE_PREFIX}{appt['booking_id']}", "title": "🔁 Reschedule"},
            {"id": f"{BookingPayload.CANCEL_PREFIX}{appt['booking_id']}", "title": "❌ Cancel booking"},
            MENU_BUTTON,
        ],
    }


def my_appointments(session: Session, clinic: dict) -> Tuple[Dict[str, Any], bool]:
    """Entry point for 'My Appointments'. Session must already be in POST_BOOKING."""
    today = datetime.now().strftime("%Y-%m-%d")
    upcoming = get_upcoming_user_appointments(session.user_id, today)
    if not upcoming:
        return main_menu_list("You have no upcoming appointments.\n\nWould you like to book one?"), True
    if len(upcoming) == 1:
        session.set_context("booking_id", upcoming[0]["booking_id"])
        session.set_sub_state(SubState.MANAGE)
        return _manage_screen(upcoming[0], clinic), False
    session.set_sub_state(SubState.PICK_BOOKING)
    return {
        "text": "📋 *Your upcoming appointments*\n\nChoose one to view, reschedule or cancel:",
        "list": {
            "button_text": "Appointments",
            "sections": [{
                "title": "Upcoming",
                "rows": [
                    {
                        "id": f"{BookingPayload.PICK_PREFIX}{a['booking_id']}",
                        "title": f"{schedule.date_label(a['date'])} {schedule.label_for(a['time'])}"[:24],
                        "description": f"{a.get('patient_name', '')} – {_ctx_from_appointment(a)['service']}"[:72],
                    }
                    for a in upcoming[:10]
                ],
            }],
        },
    }, False


def handle_manage(session: Session, message: str, clinic: dict, is_button: bool = False) -> Tuple[Dict[str, Any], bool]:
    """Returns (response, flow_complete). State: POST_BOOKING."""
    msg = (message or "").strip()
    sub = session.sub_state

    # Buttons that carry a booking id work from anywhere
    for prefix, action in (
        (BookingPayload.PICK_PREFIX, "view"),
        (BookingPayload.RESCHEDULE_PREFIX, "reschedule"),
        (BookingPayload.CANCEL_YES_PREFIX, "cancel_yes"),
        (BookingPayload.CANCEL_PREFIX, "cancel"),
    ):
        if msg.startswith(prefix):
            booking_id = msg[len(prefix):]
            appt = _own_upcoming(session.user_id, booking_id)
            if not appt:
                session.set_sub_state(SubState.MANAGE)
                return {"text": "This appointment is no longer active (it may be cancelled or already done).",
                        "buttons": [MENU_BUTTON]}, True
            session.set_context("booking_id", booking_id)
            session.set_context("department", _ctx_from_appointment(appt)["department"])
            if action == "view":
                session.set_sub_state(SubState.MANAGE)
                return _manage_screen(appt, clinic), False
            if action == "reschedule":
                return _reschedule_dates(session, clinic, appt)
            if action == "cancel":
                session.set_sub_state(SubState.CONFIRM_CANCEL)
                ctx = _ctx_from_appointment(appt)
                return {
                    "text": f"Cancel this appointment?\n\n{_summary(ctx)}",
                    "buttons": [
                        {"id": f"{BookingPayload.CANCEL_YES_PREFIX}{booking_id}", "title": "Yes, cancel"},
                        {"id": BookingPayload.KEEP, "title": "No, keep it"},
                    ],
                }, False
            if action == "cancel_yes":
                cancel_appointment(booking_id, cancelled_by="patient", cancel_reason="Cancelled on WhatsApp")
                notify_staff(
                    title="Appointment cancelled by patient",
                    message=(f"{appt.get('patient_name')} | {schedule.date_label(appt.get('date'))} "
                             f"{schedule.label_for(appt.get('time'))} | {booking_id}"),
                    category="appointment_cancel", reference_id=booking_id, user_id=session.user_id,
                )
                return main_menu_list(f"✅ Appointment {booking_id} is cancelled.\n\nNeed anything else?"), True

    booking_id = session.get_context("booking_id")
    appt = _own_upcoming(session.user_id, booking_id) if booking_id else None

    if msg == BookingPayload.KEEP:
        return {"text": "👍 Your appointment is kept as it is.", "buttons": [MENU_BUTTON]}, True

    # Legacy buttons from older confirmation messages
    if msg == BookingPayload.MODIFY and appt:
        return _reschedule_dates(session, clinic, appt)
    if msg in (BookingPayload.CANCEL, BookingPayload.CONFIRM_CANCEL_YES) and appt:
        return handle_manage(session, f"{BookingPayload.CANCEL_PREFIX}{booking_id}", clinic, True)

    if not appt:
        return my_appointments(session, clinic)

    department = _ctx_from_appointment(appt)["department"]

    if sub == SubState.SELECT_DATE.value:
        if msg.startswith(DATE_PREFIX):
            date_str = msg[len(DATE_PREFIX):]
            menu = _time_menu(date_str, department, booking_id)
            if menu:
                session.set_context("date", date_str)
                session.set_sub_state(SubState.SELECT_TIME)
                return menu, False
        return _reschedule_dates(session, clinic, appt)

    if sub == SubState.SELECT_TIME.value:
        if msg == BookingPayload.CHANGE_DATE:
            return _reschedule_dates(session, clinic, appt)
        if msg.startswith(TIME_PREFIX):
            time_str = schedule.time_from_id(msg[len(TIME_PREFIX):])
            if schedule.is_slot_free(session.get_context("date"), time_str, department, booking_id):
                session.set_context("time", time_str)
                session.set_sub_state(SubState.CONFIRM)
                ctx = {**_ctx_from_appointment(appt), "date": session.get_context("date"), "time": time_str}
                return {
                    "text": f"Move your appointment to:\n\n{_summary(ctx)}",
                    "buttons": [
                        {"id": BookingPayload.CONFIRM, "title": "✅ Confirm"},
                        {"id": BookingPayload.CHANGE_TIME, "title": "🕒 Change time"},
                        {"id": BookingPayload.KEEP, "title": "Keep old time"},
                    ],
                }, False
        menu = _time_menu(session.get_context("date"), department, booking_id,
                          "Please choose a time from the list:")
        return (menu, False) if menu else _reschedule_dates(session, clinic, appt)

    if sub == SubState.CONFIRM.value:
        if msg == BookingPayload.CHANGE_TIME:
            menu = _time_menu(session.get_context("date"), department, booking_id)
            if menu:
                session.set_sub_state(SubState.SELECT_TIME)
                return menu, False
            return _reschedule_dates(session, clinic, appt)
        if msg == BookingPayload.CONFIRM or (not is_button and _yes(msg)):
            new_date, new_time = session.get_context("date"), session.get_context("time")
            if not schedule.is_slot_free(new_date, new_time, department, booking_id):
                menu = _time_menu(new_date, department, booking_id, "Sorry, that time just filled up. Choose another:")
                session.set_sub_state(SubState.SELECT_TIME)
                return (menu, False) if menu else _reschedule_dates(session, clinic, appt)
            update_appointment_slot(booking_id, new_date, new_time)
            notify_staff(
                title="Appointment rescheduled by patient",
                message=(f"{appt.get('patient_name')} | {schedule.date_label(appt.get('date'))} "
                         f"{schedule.label_for(appt.get('time'))} → {schedule.date_label(new_date)} "
                         f"{schedule.label_for(new_time)} | {booking_id}"),
                category="appointment_modify", reference_id=booking_id, user_id=session.user_id,
            )
            ctx = {**_ctx_from_appointment(appt), "date": new_date, "time": new_time}
            return _booked_screen(booking_id, ctx, clinic, "Appointment rescheduled"), True

    session.set_sub_state(SubState.MANAGE)
    return _manage_screen(appt, clinic), False


def _reschedule_dates(session: Session, clinic: dict, appt: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
    department = _ctx_from_appointment(appt)["department"]
    menu = _date_menu(department, "🔁 *Reschedule*\n\n📅 Choose a new date:", exclude_booking_id=appt["booking_id"])
    if not menu:
        return _no_dates(clinic), True
    session.set_sub_state(SubState.SELECT_DATE)
    return menu, False
