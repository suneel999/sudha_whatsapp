"""
Message Router — decides which flow handles each incoming WhatsApp message.

Rules (in order):
1. Global words/buttons: hi / menu / cancel / help.
2. Main-menu buttons work from ANY point in the chat (patients often tap an old menu).
3. Buttons that carry a booking id (reschedule / cancel) work from anywhere.
4. Otherwise the current flow handles the message and re-asks if it doesn't fit.
"""

import logging
from typing import Any, Dict, Optional

from button_payloads import (
    BookingPayload,
    GlobalPayload,
    GLOBAL_PAYLOADS,
    MainMenuPayload,
    get_main_menu_payload_from_text,
)
from config import get_clinic_config
from handlers import booking_flow
from handlers.common_booking import MENU_BUTTON, about_reply, location_reply, main_menu_list
from handlers.ipd_handler import handle_ipd_flow, start_ipd_prompt
from state_machine import (
    ConversationState,
    get_session,
    reset_to_main_menu,
    start_ipd_flow,
    start_lab_flow,
    start_opd_flow,
    start_ultrasound_flow,
    update_session,
)

logger = logging.getLogger(__name__)

GREETINGS = {"hi", "hello", "hey", "hii", "hai", "start", "menu", "main menu", "home", "namaste", "namaskaram"}
ABORT_WORDS = {"cancel", "stop", "exit", "quit", "back"}

BOOKING_STATES = set(booking_flow.DEPARTMENT_BY_STATE)
MANAGE_PREFIXES = (
    BookingPayload.RESCHEDULE_PREFIX,
    BookingPayload.CANCEL_YES_PREFIX,
    BookingPayload.CANCEL_PREFIX,
    BookingPayload.PICK_PREFIX,
)
MAIN_MENU_PAYLOADS = {
    MainMenuPayload.OPD, MainMenuPayload.ULTRASOUND, MainMenuPayload.LAB, MainMenuPayload.LOCATION,
    MainMenuPayload.ABOUT, MainMenuPayload.IPD, MainMenuPayload.MY_APPOINTMENTS, MainMenuPayload.PHARMACY,
}


def route_message(
    user_id: str,
    message: str,
    clinic_id: str = None,
    platform: str = "whatsapp",
    is_button_click: bool = False,
    media: Optional[Dict[str, Any]] = None,
) -> Optional[Any]:
    msg = (message or "").strip()
    lower = msg.lower()
    clinic = get_clinic_config(clinic_id)
    session = get_session(user_id)

    logger.info("Routing - User: %s***, State: %s/%s, Message: %d chars, IsButton: %s",
                user_id[:6], session.current_state, session.sub_state, len(msg), is_button_click)

    # 1. Global
    if msg in GLOBAL_PAYLOADS:
        return _global(user_id, msg, clinic)
    if not is_button_click and lower in GREETINGS:
        reset_to_main_menu(user_id)
        return main_menu_list()
    if not is_button_click and lower in ABORT_WORDS:
        reset_to_main_menu(user_id)
        return main_menu_list("OK, cancelled.\n\nPlease choose a service.")

    # 2. Main-menu choices (buttons anywhere; typed words only on the main menu)
    if msg in MAIN_MENU_PAYLOADS:
        return _main_menu_choice(user_id, msg, clinic)
    mapped = get_main_menu_payload_from_text(msg) if not is_button_click else None
    if mapped == MainMenuPayload.MY_APPOINTMENTS:
        return _main_menu_choice(user_id, mapped, clinic)
    if mapped and session.current_state == ConversationState.MAIN_MENU.value:
        if mapped in GLOBAL_PAYLOADS:
            return _global(user_id, mapped, clinic)
        return _main_menu_choice(user_id, mapped, clinic)

    # 3. Booking-id buttons (from confirmation / My Appointments messages)
    if msg.startswith(MANAGE_PREFIXES):
        session = reset_to_main_menu(user_id)
        session.current_state = ConversationState.POST_BOOKING.value
        return _run_manage(session, msg, clinic, True)

    # 4. Current flow
    state = session.current_state
    if state in BOOKING_STATES:
        response, complete, _ = booking_flow.handle_booking(session, msg, clinic, clinic_id, is_button_click)
        return _finish(session, response, complete)
    if state == ConversationState.POST_BOOKING.value:
        return _run_manage(session, msg, clinic, is_button_click)
    if state == ConversationState.IPD_FLOW.value:
        response, complete, _ = handle_ipd_flow(session, msg, clinic, clinic_id, is_button_click)
        return _finish(session, response, complete)

    # Main menu, unknown input
    reset_to_main_menu(user_id)
    return main_menu_list("I'm here to help! Please choose a service:")


def _finish(session, response, complete: bool):
    if complete:
        reset_to_main_menu(session.user_id)
    else:
        update_session(session)
    return response


def _run_manage(session, msg: str, clinic: dict, is_button: bool):
    response, complete = booking_flow.handle_manage(session, msg, clinic, is_button)
    return _finish(session, response, complete)


def _global(user_id: str, payload: str, clinic: dict) -> Dict[str, Any]:
    reset_to_main_menu(user_id)
    if payload == GlobalPayload.CANCEL:
        return main_menu_list("OK, cancelled.\n\nPlease choose a service.")
    if payload == GlobalPayload.HELP:
        return {
            "text": (
                f"*{clinic['name']} – Help*\n\n"
                "• Tap *Main Menu* to book Out Patient, Ultrasound or Lab\n"
                "• *My Appointments* to reschedule or cancel\n"
                "• Type *hi* anytime to start again\n\n"
                f"📞 Reception: {clinic.get('reception_phone') or clinic.get('phone', '')}\n"
                f"🕘 {clinic.get('hours', '')}"
            ),
            "buttons": [MENU_BUTTON],
        }
    return main_menu_list()


def _main_menu_choice(user_id: str, payload: str, clinic: dict):
    if payload == MainMenuPayload.OPD:
        start_opd_flow(user_id)
        return booking_flow.start_prompt(booking_flow.schedule.OPD)
    if payload == MainMenuPayload.ULTRASOUND:
        start_ultrasound_flow(user_id)
        return booking_flow.start_prompt(booking_flow.schedule.ULTRASOUND)
    if payload == MainMenuPayload.LAB:
        start_lab_flow(user_id)
        return booking_flow.start_prompt(booking_flow.schedule.LAB)
    if payload == MainMenuPayload.IPD:
        start_ipd_flow(user_id)
        return start_ipd_prompt()
    if payload == MainMenuPayload.MY_APPOINTMENTS:
        session = reset_to_main_menu(user_id)
        session.current_state = ConversationState.POST_BOOKING.value
        response, complete = booking_flow.my_appointments(session, clinic)
        return _finish(session, response, complete)
    reset_to_main_menu(user_id)
    if payload == MainMenuPayload.ABOUT:
        return about_reply(clinic)
    return location_reply(clinic)  # Location (and the retired Pharmacy option)
