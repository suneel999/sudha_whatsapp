"""
Shared bits for all patient flows: main menu, location/about replies,
booking ids and easy name/age parsing.
"""

import random
import re
import string
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from button_payloads import GlobalPayload, MainMenuPayload

MENU_BUTTON = {"id": GlobalPayload.MAIN_MENU, "title": "🏠 Main Menu"}


def generate_booking_id(prefix: str = "SH") -> str:
    stamp = datetime.now().strftime("%m%d")
    rand = "".join(random.choices(string.digits, k=4))
    return f"{prefix}{stamp}{rand}"


def main_menu_list(intro: str = None) -> Dict[str, Any]:
    body = intro or "👋 Welcome to *Sudha Hospital*.\n\nPlease choose a service."
    return {
        "text": body,
        "list": {
            "button_text": "Choose Service",
            "sections": [
                {
                    "title": "Book",
                    "rows": [
                        {"id": MainMenuPayload.OPD, "title": "Out Patient", "description": "Doctor consultation"},
                        {"id": MainMenuPayload.ULTRASOUND, "title": "Ultrasound", "description": "Scan booking"},
                        {"id": MainMenuPayload.LAB, "title": "Lab Services", "description": "Lab test booking"},
                        {"id": MainMenuPayload.MY_APPOINTMENTS, "title": "My Appointments", "description": "View, reschedule or cancel"},
                    ],
                },
                {
                    "title": "Information",
                    "rows": [
                        {"id": MainMenuPayload.IPD, "title": "Admission", "description": "Surgery & reception"},
                        {"id": MainMenuPayload.LOCATION, "title": "Location", "description": "Hospital address & map"},
                        {"id": MainMenuPayload.ABOUT, "title": "About Hospital", "description": "Timings & website"},
                    ],
                },
            ],
        },
    }


def location_reply(clinic: dict) -> Dict[str, Any]:
    address = clinic.get("address") or "KPHB Phase 9, Hyderabad"
    maps = clinic.get("maps_url") or "https://www.google.com/maps/search/?api=1&query=Sudha+Hospital+KPHB+Hyderabad"
    phone = clinic.get("reception_phone") or clinic.get("phone") or "+91 81438 00624"
    text = (
        f"📍 *{clinic.get('name', 'Sudha Hospital')}*\n"
        f"{address}\n\n"
        f"🗺 *Directions (Google Maps):*\n{maps}\n\n"
        f"🕘 {clinic.get('hours', '')}\n"
        f"📞 {phone}"
    )
    reply = {"text": text, "buttons": [MENU_BUTTON]}
    try:
        lat, lng = float(clinic.get("latitude")), float(clinic.get("longitude"))
        reply["location"] = {"latitude": lat, "longitude": lng,
                             "name": clinic.get("name", "Sudha Hospital"), "address": address}
    except (TypeError, ValueError):
        pass
    return reply


def about_reply(clinic: dict) -> Dict[str, Any]:
    website = clinic.get("website") or "https://sudhahospitalkphb.com/"
    return {
        "text": (
            f"🏥 *About {clinic.get('name', 'Sudha Hospital')}*\n\n"
            f"{clinic.get('type', 'Women & Multi-specialty Hospital')}\n\n"
            f"🕘 {clinic.get('hours', '')}\n"
            f"📞 {clinic.get('phone', '')}\n\n"
            f"Visit us:\n{website}"
        ),
        "buttons": [MENU_BUTTON],
    }


# ---------------------------------------------------------------------------
# Name / age — forgiving: "Anitha", "anitha 28", "My name is Anitha, 28 yrs"
# ---------------------------------------------------------------------------
_NAME_PREFIX = re.compile(r"^\s*(my name is|name is|patient name|name|i am|i'm|this is)\s*[:\-]?\s*", re.I)
_AGE_IN_TEXT = re.compile(r"(?<!\d)(\d{1,3})\s*(?:yrs?|years?|y)?(?!\d)", re.I)
_NAME_CHARS = re.compile(r"[^A-Za-zऀ-ॿఀ-౿ .']")


def _clean_age(n: int) -> Optional[str]:
    return str(n) if 1 <= n <= 110 else None


def parse_name(text: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Return (name, age_or_None, error). An age typed with the name is picked up too."""
    t = _NAME_PREFIX.sub("", (text or "").strip())
    age = None
    m = _AGE_IN_TEXT.search(t)
    if m:
        age = _clean_age(int(m.group(1)))
        t = t[: m.start()] + " " + t[m.end():]
    t = re.sub(r"\bage\b", " ", t, flags=re.I)
    name = " ".join(_NAME_CHARS.sub(" ", t).split()).strip(" .'")
    if len(name) < 2:
        return None, None, "Please type the *patient's name*.\nExample: Anitha"
    if len(name) > 60:
        name = name[:60].strip()
    if name.islower() or name.isupper():
        name = name.title()
    return name, age, None


def parse_age(text: str) -> Tuple[Optional[str], Optional[str]]:
    """Return (age, error). Accepts '28', '28 yrs', '6 months'."""
    t = (text or "").strip().lower()
    m = re.search(r"\d{1,3}", t)
    if not m:
        return None, "Please type the age as a number.\nExample: 28"
    n = int(m.group(0))
    if "month" in t and 1 <= n <= 24:
        return f"{n} months", None
    age = _clean_age(n)
    if not age:
        return None, "Please type a valid age (1–110)."
    return age, None


def validate_name(name: str) -> Optional[str]:
    """Back-compat for the admission flow: error text or None."""
    _, _, err = parse_name(name)
    return err
