"""
WhatsApp alerts to front-desk staff for urgent requests.

The dashboard only shows new requests while someone has it open. For the
categories in STAFF_ALERT_CATEGORIES, this also pings the numbers in
STAFF_ALERT_NUMBERS on WhatsApp.

WhatsApp only delivers free-form text to a number that messaged the bot in the
last 24 hours. For reliable alerts, create a utility template in WhatsApp
Manager with two body placeholders ({{1}} = title, {{2}} = details) and set
STAFF_ALERT_TEMPLATE to its name. Without a template, plain text is tried.

.env:
    STAFF_ALERT_NUMBERS=918143800624,916309800624
    STAFF_ALERT_CATEGORIES=ipd_enquiry,ipd_reception,appointment_cancel
    STAFF_ALERT_TEMPLATE=staff_new_request      (optional, recommended)
"""

import logging
import os
import threading

logger = logging.getLogger(__name__)

DEFAULT_CATEGORIES = 'ipd_enquiry,ipd_reception,appointment_cancel,pharmacy_prescription'


def _csv_env(name: str, default: str = '') -> list:
    return [x.strip() for x in os.getenv(name, default).split(',') if x.strip()]


def alerts_enabled_for(category: str) -> bool:
    return bool(_csv_env('STAFF_ALERT_NUMBERS')) and category in _csv_env('STAFF_ALERT_CATEGORIES', DEFAULT_CATEGORIES)


def _send(title: str, message: str):
    from whatsapp_client import send_template_message, send_text_message

    template = os.getenv('STAFF_ALERT_TEMPLATE', '').strip()
    for number in _csv_env('STAFF_ALERT_NUMBERS'):
        try:
            if template:
                ok = send_template_message(number, template, [title, message[:900]])
            else:
                ok = send_text_message(number, f"🔔 *{title}*\n{message}\n\nOpen the CRM to follow up.")
            if not ok:
                logger.warning("Staff alert to %s*** failed (no template? number outside 24h window?)", number[:6])
        except Exception as e:
            logger.error("Staff alert error: %s", e)


def send_staff_alert(category: str, title: str, message: str) -> None:
    """Fire-and-forget WhatsApp alert to staff (never blocks or raises)."""
    if not alerts_enabled_for(category):
        return
    threading.Thread(target=_send, args=(title, message), daemon=True, name='staff-alert').start()
