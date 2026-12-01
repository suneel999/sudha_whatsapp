"""
Appointment schedule: hourly slots, capacity, closed days and staff blocks.

Used by the WhatsApp bot (what patients can pick) and the staff panel
(day view, blocking, walk-in bookings, reschedules), so both always agree.

Slot times are stored on appointments as "09:00 AM" (start of the hour);
patients and staff see them as "9–10 AM".
"""

import logging
import time as _time
from datetime import date as _date, datetime, timedelta
from typing import Dict, List, Optional

from config import get_clinic_config, get_holidays, get_slot_capacity
from database import get_connection, get_slot_bookings

logger = logging.getLogger(__name__)

# Department keys used everywhere (stored in appointments.department_name)
OPD = "Out Patient Services"
ULTRASOUND = "Ultrasound Scanning"
LAB = "Lab Services"
DEPARTMENTS = [OPD, ULTRASOUND, LAB]
DEPARTMENT_SHORT = {OPD: "Out Patient", ULTRASOUND: "Ultrasound", LAB: "Lab"}


# ---------------------------------------------------------------------------
# Slot definitions
# ---------------------------------------------------------------------------
def _hhmm(text: str) -> datetime:
    return datetime.strptime(text, "%H:%M")


def _hour_label(dt: datetime) -> str:
    """9:00 -> '9', 9:30 -> '9:30'."""
    return dt.strftime("%I").lstrip("0") + ("" if dt.minute == 0 else dt.strftime(":%M"))


def slot_label(start: datetime, minutes: int) -> str:
    """'9–10 AM', '12–1 PM', '11 AM–12 PM'."""
    end = start + timedelta(minutes=minutes)
    s_ampm, e_ampm = start.strftime("%p"), end.strftime("%p")
    if s_ampm == e_ampm:
        return f"{_hour_label(start)}–{_hour_label(end)} {e_ampm}"
    return f"{_hour_label(start)} {s_ampm}–{_hour_label(end)} {e_ampm}"


def sessions_for(date_str: str, clinic: dict = None) -> List[Dict]:
    """Consultation sessions on that date (e.g. Sunday has its own shorter hours)."""
    clinic = clinic or get_clinic_config()
    try:
        weekday = datetime.strptime(date_str, "%Y-%m-%d").weekday()
    except (TypeError, ValueError):
        return clinic.get("sessions", [])
    special = clinic.get("weekday_sessions", {})
    return special.get(weekday, special.get(str(weekday), clinic.get("sessions", [])))


def slot_definitions(clinic: dict = None, date_str: str = None) -> List[Dict]:
    """
    Slots on a date: [{time, label, session}].
    Without a date: every slot that exists on any day (for labels / validation).
    """
    clinic = clinic or get_clinic_config()
    if date_str:
        return _slots_from_sessions(sessions_for(date_str, clinic), clinic)
    seen, out = set(), []
    all_sessions = [clinic.get("sessions", [])] + list(clinic.get("weekday_sessions", {}).values())
    for sess_list in all_sessions:
        for s in _slots_from_sessions(sess_list, clinic):
            if s["time"] not in seen:
                seen.add(s["time"])
                out.append(s)
    return sorted(out, key=lambda s: datetime.strptime(s["time"], "%I:%M %p"))


def _slots_from_sessions(sessions: List[Dict], clinic: dict) -> List[Dict]:
    minutes = int(clinic.get("slot_minutes", 60))
    slots = []
    for sess in sessions:
        cur, end = _hhmm(sess["start"]), _hhmm(sess["end"])
        while cur + timedelta(minutes=minutes) <= end:
            slots.append({
                "time": cur.strftime("%I:%M %p"),
                "label": slot_label(cur, minutes),
                "session": sess.get("name", ""),
            })
            cur += timedelta(minutes=minutes)
    return slots


def label_for(time_str: Optional[str], clinic: dict = None) -> str:
    """Display label for a stored time ('09:00 AM' -> '9–10 AM'). Falls back to the raw text."""
    if not time_str:
        return ""
    for s in slot_definitions(clinic):
        if s["time"] == time_str:
            return s["label"]
    return time_str


def slot_id(time_str: str) -> str:
    """'09:00 AM' -> '09_00_AM' (safe inside WhatsApp button ids)."""
    return time_str.replace(":", "_").replace(" ", "_")


def time_from_id(sid: str) -> str:
    """'09_00_AM' -> '09:00 AM'."""
    parts = sid.split("_")
    if len(parts) >= 3:
        return f"{parts[0]}:{parts[1]} {parts[2]}"
    return sid.replace("_", " ")


def date_label(date_str: str, today: _date = None) -> str:
    """'Today', 'Tomorrow' or 'Wed, 03 Dec'."""
    today = today or datetime.now().date()
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return date_str or ""
    if d == today:
        return "Today"
    if d == today + timedelta(days=1):
        return "Tomorrow"
    return d.strftime("%a, %d %b")


# ---------------------------------------------------------------------------
# Staff blocks
# ---------------------------------------------------------------------------
def get_blocks(date_str: str) -> List[Dict]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM slot_blocks WHERE date = ? ORDER BY time IS NOT NULL, time", (date_str,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_blocks_between(start: str, end: str) -> List[Dict]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM slot_blocks WHERE date >= ? AND date <= ? ORDER BY date, time", (start, end)
        ).fetchall()
        return [dict(r) for r in rows]


def add_block(date_str: str, time_str: Optional[str] = None, department: Optional[str] = None,
              reason: str = None, created_by: str = None) -> int:
    """Block a whole day (time_str=None) or one hour, for one department or all (department=None)."""
    datetime.strptime(date_str, "%Y-%m-%d")  # validate
    if time_str and time_str not in {s["time"] for s in slot_definitions(date_str=date_str)}:
        raise ValueError("Unknown slot time")
    if department and department not in DEPARTMENTS:
        raise ValueError("Unknown department")
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO slot_blocks (date, time, department, reason, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (date_str, time_str, department, (reason or "").strip()[:200] or None, created_by, _time.time()),
        )
        conn.commit()
        return cur.lastrowid


def remove_block(block_id: int) -> bool:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM slot_blocks WHERE id = ?", (block_id,))
        conn.commit()
        return cur.rowcount > 0


def _applies(block: Dict, department: Optional[str]) -> bool:
    return not block.get("department") or not department or block["department"] == department


def day_block(date_str: str, department: str = None, blocks: List[Dict] = None) -> Optional[Dict]:
    """The whole-day block for this date/department, if any."""
    for b in blocks if blocks is not None else get_blocks(date_str):
        if not b.get("time") and _applies(b, department):
            return b
    return None


# ---------------------------------------------------------------------------
# Availability
# ---------------------------------------------------------------------------
def is_closed_day(date_str: str, clinic: dict = None) -> bool:
    clinic = clinic or get_clinic_config()
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d")
    except (TypeError, ValueError):
        return True
    return d.weekday() in set(clinic.get("closed_weekdays", [])) or date_str in get_holidays(clinic)


def day_slots(date_str: str, department: str = None, exclude_booking_id: str = None,
              clinic: dict = None, now: datetime = None) -> List[Dict]:
    """
    Every slot of the day with its state:
    {time, label, session, capacity, booked, left, past, blocked, block_id, block_reason, available}
    """
    clinic = clinic or get_clinic_config()
    now = now or datetime.now()
    buffer_min = int(clinic.get("same_day_buffer_minutes", 15))
    capacity = get_slot_capacity(clinic, department)
    booked = get_slot_bookings(date_str, department, exclude_booking_id)
    blocks = get_blocks(date_str)
    whole_day = day_block(date_str, department, blocks)
    closed = is_closed_day(date_str, clinic)

    result = []
    for s in slot_definitions(clinic, date_str):
        start = datetime.strptime(f"{date_str} {s['time']}", "%Y-%m-%d %I:%M %p")
        hour_block = next((b for b in blocks if b.get("time") == s["time"] and _applies(b, department)), None)
        block = hour_block or whole_day
        n = booked.get(s["time"], 0)
        past = start < now + timedelta(minutes=buffer_min)
        left = 999 if capacity <= 0 else max(0, capacity - n)  # capacity 0 = no limit
        result.append({
            **s,
            "capacity": capacity,
            "booked": n,
            "left": left,
            "past": past,
            "blocked": bool(block),
            "block_id": block["id"] if block else None,
            "block_reason": block.get("reason") if block else None,
            "block_whole_day": bool(block and not block.get("time")),
            "available": (not past) and (not block) and (not closed) and left > 0,
        })
    return result


def free_slots(date_str: str, department: str = None, exclude_booking_id: str = None,
               clinic: dict = None) -> List[Dict]:
    return [s for s in day_slots(date_str, department, exclude_booking_id, clinic) if s["available"]]


def is_slot_free(date_str: str, time_str: str, department: str = None,
                 exclude_booking_id: str = None, clinic: dict = None) -> bool:
    return any(s["time"] == time_str for s in free_slots(date_str, department, exclude_booking_id, clinic))


def available_dates(department: str = None, limit: int = None, exclude_booking_id: str = None,
                    clinic: dict = None) -> List[Dict]:
    """Next bookable days: [{id, label, free}] skipping closed, blocked and full days."""
    clinic = clinic or get_clinic_config()
    limit = limit or int(clinic.get("booking_days_ahead", 7))
    day = datetime.now().date()
    if not clinic.get("same_day_booking", True):
        day += timedelta(days=1)
    today = datetime.now().date()
    out = []
    for _ in range(60):
        if len(out) >= limit:
            break
        ds = day.strftime("%Y-%m-%d")
        if not is_closed_day(ds, clinic):
            n_free = len(free_slots(ds, department, exclude_booking_id, clinic))
            if n_free:
                out.append({"id": ds, "label": date_label(ds, today), "free": n_free})
        day += timedelta(days=1)
    return out
