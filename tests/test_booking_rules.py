"""Hourly slots, capacity, past hours, staff blocks, holidays."""

import os
import unittest
from datetime import datetime, timedelta

from _setup import reset_tables  # noqa: F401  (must be first)

import schedule
from button_payloads import MainMenuPayload, OPDPayload
from config import get_clinic_config
from database import cancel_appointment, get_connection, save_appointment
from handlers.booking_flow import DATE_PREFIX, TIME_PREFIX
from message_router import route_message

DEPT = schedule.OPD  # the only service with an hourly limit


def _next_open_day(days_ahead=2) -> str:
    d = datetime.now() + timedelta(days=days_ahead)
    while d.weekday() == 6:
        d += timedelta(days=1)
    return d.strftime("%Y-%m-%d")


def _fill(date_id: str, slot: str, n: int, dept: str = DEPT):
    for i in range(n):
        save_appointment(
            booking_id=f"T{date_id.replace('-', '')}{slot[:2]}{slot[-2:]}{i}{dept[:2]}",
            user_id=f"9100000{i:05d}", patient_name="X", department=dept, department_name=dept,
            doctor="", date=date_id, time_slot=slot, clinic_id="default",
        )


class SlotTests(unittest.TestCase):
    def setUp(self):
        reset_tables("appointments", "conversation_state", "sessions", "slot_blocks")
        os.environ.pop("HOLIDAYS", None)
        self.clinic = dict(get_clinic_config())
        self.day = _next_open_day()

    def test_hours_are_9_to_1_and_5_to_8(self):
        labels = [s["label"] for s in schedule.slot_definitions(date_str=self.day)]
        self.assertEqual(labels, ["9–10 AM", "10–11 AM", "11 AM–12 PM", "12–1 PM", "5–6 PM", "6–7 PM", "7–8 PM"])

    def test_sunday_is_10_to_2(self):
        d = datetime.now() + timedelta(days=1)
        while d.weekday() != 6:
            d += timedelta(days=1)
        sunday = d.strftime("%Y-%m-%d")
        labels = [s["label"] for s in schedule.slot_definitions(date_str=sunday)]
        self.assertEqual(labels, ["10–11 AM", "11 AM–12 PM", "12–1 PM", "1–2 PM"])
        self.assertIn(sunday, [x["id"] for x in schedule.available_dates(DEPT, limit=8)])
        self.assertEqual(schedule.label_for("01:00 PM"), "1–2 PM")

    def test_three_per_hour(self):
        first = schedule.slot_definitions()[0]["time"]
        _fill(self.day, first, 2)
        self.assertTrue(schedule.is_slot_free(self.day, first, DEPT))
        _fill(self.day, first, 3)
        self.assertFalse(schedule.is_slot_free(self.day, first, DEPT))

    def test_lab_and_ultrasound_have_no_limit(self):
        first = schedule.slot_definitions()[0]["time"]
        for dept in (schedule.LAB, schedule.ULTRASOUND):
            _fill(self.day, first, 10, dept=dept)
            self.assertTrue(schedule.is_slot_free(self.day, first, dept))

    def test_capacity_is_per_department(self):
        first = schedule.slot_definitions()[0]["time"]
        _fill(self.day, first, 3, dept=schedule.ULTRASOUND)
        self.assertTrue(schedule.is_slot_free(self.day, first, DEPT))

    def test_cancelled_bookings_free_the_slot(self):
        first = schedule.slot_definitions()[0]["time"]
        _fill(self.day, first, 3)
        with get_connection() as conn:
            bid = conn.execute("SELECT booking_id FROM appointments").fetchone()[0]
        cancel_appointment(bid, cancelled_by="test", cancel_reason="t")
        self.assertTrue(schedule.is_slot_free(self.day, first, DEPT))

    def test_past_hours_not_offered(self):
        now = datetime.strptime(f"{self.day} 11:30", "%Y-%m-%d %H:%M")
        slots = schedule.day_slots(self.day, DEPT, now=now)
        past = [s["label"] for s in slots if s["past"]]
        self.assertEqual(past, ["9–10 AM", "10–11 AM", "11 AM–12 PM"])
        self.assertFalse(any(s["available"] for s in slots if s["past"]))

    def test_block_hour(self):
        first = schedule.slot_definitions()[0]["time"]
        schedule.add_block(self.day, first, None, "Doctor in surgery")
        self.assertFalse(schedule.is_slot_free(self.day, first, DEPT))
        self.assertTrue(schedule.is_slot_free(self.day, schedule.slot_definitions()[1]["time"], DEPT))

    def test_block_hour_for_one_department(self):
        first = schedule.slot_definitions()[0]["time"]
        schedule.add_block(self.day, first, schedule.ULTRASOUND, "Machine service")
        self.assertFalse(schedule.is_slot_free(self.day, first, schedule.ULTRASOUND))
        self.assertTrue(schedule.is_slot_free(self.day, first, DEPT))

    def test_block_whole_day_and_unblock(self):
        bid = schedule.add_block(self.day, None, None, "Leave")
        self.assertNotIn(self.day, [d["id"] for d in schedule.available_dates(DEPT, limit=14)])
        schedule.remove_block(bid)
        self.assertIn(self.day, [d["id"] for d in schedule.available_dates(DEPT, limit=14)])

    def test_fully_booked_day_is_skipped(self):
        for s in schedule.slot_definitions(date_str=self.day):
            _fill(self.day, s["time"], 3)
        self.assertNotIn(self.day, [d["id"] for d in schedule.available_dates(DEPT, limit=14)])

    def test_holidays_skipped(self):
        os.environ["HOLIDAYS"] = self.day
        try:
            ids = [d["id"] for d in schedule.available_dates(limit=14)]
        finally:
            os.environ.pop("HOLIDAYS", None)
        self.assertNotIn(self.day, ids)

    def test_slot_taken_between_list_and_tap_is_refused(self):
        user = "919000000777"
        route_message(user, MainMenuPayload.OPD, is_button_click=True)
        route_message(user, OPDPayload.CONCERN_WELLNESS, is_button_click=True)
        route_message(user, "Ravi, 40")
        date_id = schedule.available_dates(DEPT)[0]["id"]
        route_message(user, f"{DATE_PREFIX}{date_id}", is_button_click=True)
        slot = schedule.free_slots(date_id, DEPT)[0]["time"]
        _fill(date_id, slot, 3)  # someone else fills it after the list was shown
        resp = route_message(user, f"{TIME_PREFIX}{schedule.slot_id(slot)}", is_button_click=True)
        self.assertIn("filled up", resp.get("text", "").lower())


if __name__ == "__main__":
    unittest.main()
