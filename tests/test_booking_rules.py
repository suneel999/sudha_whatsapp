"""Slot capacity, holidays, closed days and same-day booking."""

import os
import unittest
from datetime import datetime, timedelta

from _setup import reset_tables  # noqa: F401  (must be first)

from button_payloads import LabPayload, MainMenuPayload
from config import get_clinic_config
from database import save_appointment
from handlers.common_booking import DATE_PREFIX, TIME_PREFIX, get_available_dates, get_time_slots
from message_router import route_message

DEPT = "Lab Services"


def _next_open_weekday(start: datetime) -> datetime:
    d = start
    while d.weekday() == 6:
        d += timedelta(days=1)
    return d


def _fill(date_id: str, slot: str, n: int, dept: str = DEPT):
    for i in range(n):
        save_appointment(
            booking_id=f"T{date_id.replace('-', '')}{slot[:2]}{i}{dept[:2]}",
            user_id=f"9100000{i:05d}", patient_name="X", department=dept, department_name=dept,
            doctor="", date=date_id, time_slot=slot, clinic_id="default",
        )


class BookingRuleTests(unittest.TestCase):
    def setUp(self):
        reset_tables("appointments", "conversation_state", "sessions")
        os.environ.pop("HOLIDAYS", None)
        self.clinic = dict(get_clinic_config())
        self.day = _next_open_weekday(datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")

    def test_full_slot_is_hidden(self):
        cap = 2
        self.clinic["slot_capacity"] = {"default": cap, DEPT: cap}
        first = get_time_slots(self.clinic, self.day, DEPT)[0]["display"]
        _fill(self.day, first, cap)
        shown = [s["display"] for s in get_time_slots(self.clinic, self.day, DEPT)]
        self.assertNotIn(first, shown)

    def test_capacity_is_per_department(self):
        self.clinic["slot_capacity"] = {"default": 1}
        first = get_time_slots(self.clinic, self.day, DEPT)[0]["display"]
        _fill(self.day, first, 1, dept="Ultrasound Scanning")
        shown = [s["display"] for s in get_time_slots(self.clinic, self.day, DEPT)]
        self.assertIn(first, shown)

    def test_cancelled_bookings_free_the_slot(self):
        from database import cancel_appointment
        self.clinic["slot_capacity"] = {"default": 1}
        first = get_time_slots(self.clinic, self.day, DEPT)[0]["display"]
        _fill(self.day, first, 1)
        with __import__("database").get_connection() as conn:
            bid = conn.execute("SELECT booking_id FROM appointments").fetchone()[0]
        cancel_appointment(bid, cancelled_by="test", cancel_reason="t")
        self.assertIn(first, [s["display"] for s in get_time_slots(self.clinic, self.day, DEPT)])

    def test_fully_booked_day_is_skipped(self):
        self.clinic["slot_capacity"] = {"default": 1}
        for s in get_time_slots(self.clinic, self.day, DEPT):
            _fill(self.day, s["display"], 1)
        ids = [d["id"] for d in get_available_dates(clinic=self.clinic, department=DEPT)]
        self.assertNotIn(self.day, ids)

    def test_holidays_and_sundays_skipped(self):
        os.environ["HOLIDAYS"] = self.day
        try:
            ids = [d["id"] for d in get_available_dates(limit=14, clinic=self.clinic)]
        finally:
            os.environ.pop("HOLIDAYS", None)
        self.assertNotIn(self.day, ids)
        self.assertTrue(all(datetime.strptime(i, "%Y-%m-%d").weekday() != 6 for i in ids))

    def test_today_only_offers_future_slots(self):
        today = datetime.now().strftime("%Y-%m-%d")
        earliest = datetime.now() + timedelta(minutes=self.clinic.get("same_day_buffer_minutes", 60))
        for s in get_time_slots(self.clinic, today):
            self.assertGreaterEqual(datetime.strptime(f"{today} {s['display']}", "%Y-%m-%d %I:%M %p"), earliest)

    def test_same_day_can_be_disabled(self):
        self.clinic["same_day_booking"] = False
        today = datetime.now().strftime("%Y-%m-%d")
        self.assertNotIn(today, [d["id"] for d in get_available_dates(clinic=self.clinic)])

    def test_slot_taken_between_list_and_tap_is_refused(self):
        user = "919000000777"
        route_message(user, "hi")
        route_message(user, MainMenuPayload.LAB, is_button_click=True)
        route_message(user, LabPayload.TEST_THYROID, is_button_click=True)
        route_message(user, "Ravi, 40")
        date_id = get_available_dates(department=DEPT)[0]["id"]
        route_message(user, f"{DATE_PREFIX}{date_id}", is_button_click=True)
        slot = get_time_slots(get_clinic_config(), date_id, DEPT)[0]
        # Someone else fills the slot after the list was shown
        _fill(date_id, slot["display"], 50)
        resp = route_message(user, f"{TIME_PREFIX}{slot['id']}", is_button_click=True)
        self.assertNotIn("booked successfully", resp.get("text", "").lower())
        self.assertIn("filled up", resp.get("text", "").lower())


if __name__ == "__main__":
    unittest.main()
