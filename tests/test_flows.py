"""End-to-end patient conversation flows (no WhatsApp needed)."""

import unittest

from _setup import reset_tables  # noqa: F401  (must be first)

import schedule
from button_payloads import (
    BookingPayload, GlobalPayload, IPDPayload, LabPayload, MainMenuPayload, OPDPayload, UltrasoundPayload,
)
from database import get_appointment, get_connection
from handlers.booking_flow import DATE_PREFIX, TIME_PREFIX
from message_router import route_message


def text_of(resp):
    return resp.get("text", "") if isinstance(resp, dict) else str(resp or "")


def button_ids(resp):
    return [b["id"] for b in (resp or {}).get("buttons", [])]


def list_titles(resp):
    return [r["title"] for s in (resp or {}).get("list", {}).get("sections", []) for r in s["rows"]]


class PatientFlowTests(unittest.TestCase):
    user = "919999000111"

    def setUp(self):
        reset_tables("appointments", "enquiries", "conversation_state", "sessions", "slot_blocks")

    def pick_date_time(self, dept):
        date_id = schedule.available_dates(dept)[0]["id"]
        slot = schedule.free_slots(date_id, dept)[0]
        route_message(self.user, f"{DATE_PREFIX}{date_id}", is_button_click=True)
        resp = route_message(self.user, f"{TIME_PREFIX}{schedule.slot_id(slot['time'])}", is_button_click=True)
        return date_id, slot, resp

    def confirm(self):
        resp = route_message(self.user, BookingPayload.CONFIRM, is_button_click=True)
        self.assertIn("appointment confirmed", text_of(resp).lower())
        rid = next(i for i in button_ids(resp) if i.startswith(BookingPayload.RESCHEDULE_PREFIX))
        return rid.split(":", 1)[1]

    def test_main_menu(self):
        resp = route_message(self.user, "hi")
        self.assertIn("Sudha Hospital", text_of(resp))
        titles = list_titles(resp)
        for t in ("Location", "About Hospital", "My Appointments"):
            self.assertIn(t, titles)
        self.assertNotIn("Pharmacy", titles)

    def test_location_and_about(self):
        resp = route_message(self.user, MainMenuPayload.ABOUT, is_button_click=True)
        self.assertIn("sudhahospitalkphb.com", text_of(resp).lower())
        loc = text_of(route_message(self.user, MainMenuPayload.LOCATION, is_button_click=True))
        self.assertIn("KPHB Phase 9", loc)
        self.assertIn("google.com/maps", loc)
        self.assertNotIn("sudhahospitalkphb.com", loc)

    def test_opd_service_name_age_date_time_confirm(self):
        route_message(self.user, "hi")
        route_message(self.user, MainMenuPayload.OPD, is_button_click=True)
        resp = route_message(self.user, OPDPayload.CONCERN_PREGNANCY, is_button_click=True)
        # No trimester / husband / weeks questions — straight to name
        low = text_of(resp).lower()
        self.assertIn("name", low)
        self.assertNotIn("trimester", low)
        self.assertNotIn("husband", low)
        resp = route_message(self.user, "my name is anitha")
        self.assertIn("age", text_of(resp).lower())
        resp = route_message(self.user, "28 years")
        self.assertIn("date", text_of(resp).lower())
        _, slot, resp = self.pick_date_time(schedule.OPD)
        self.assertIn(BookingPayload.CONFIRM, button_ids(resp))
        bid = self.confirm()
        appt = get_appointment(bid)
        self.assertEqual(appt["patient_name"], "Anitha")
        self.assertEqual(appt["age"], "28")
        self.assertEqual(appt["time"], slot["time"])

    def test_name_and_age_in_one_message(self):
        route_message(self.user, MainMenuPayload.LAB, is_button_click=True)
        route_message(self.user, LabPayload.TEST_THYROID, is_button_click=True)
        resp = route_message(self.user, "Ravi Kumar 45")
        self.assertIn("Ravi Kumar, 45", text_of(resp))
        self.pick_date_time(schedule.LAB)
        self.assertEqual(get_appointment(self.confirm())["age"], "45")

    def test_returning_patient_one_tap(self):
        route_message(self.user, MainMenuPayload.LAB, is_button_click=True)
        route_message(self.user, LabPayload.TEST_THYROID, is_button_click=True)
        route_message(self.user, "Sita, 32")
        self.pick_date_time(schedule.LAB)
        self.confirm()
        route_message(self.user, MainMenuPayload.ULTRASOUND, is_button_click=True)
        resp = route_message(self.user, UltrasoundPayload.SCAN_PELVIS, is_button_click=True)
        self.assertIn("BOOK_PATIENT_0", button_ids(resp))
        resp = route_message(self.user, "BOOK_PATIENT_0", is_button_click=True)
        self.assertIn("date", text_of(resp).lower())

    def test_reschedule_and_cancel_from_buttons(self):
        route_message(self.user, MainMenuPayload.OPD, is_button_click=True)
        route_message(self.user, OPDPayload.CONCERN_WELLNESS, is_button_click=True)
        route_message(self.user, "Meena 35")
        self.pick_date_time(schedule.OPD)
        bid = self.confirm()
        old = get_appointment(bid)

        route_message(self.user, "hi")  # old buttons work from anywhere
        route_message(self.user, f"{BookingPayload.RESCHEDULE_PREFIX}{bid}", is_button_click=True)
        dates = schedule.available_dates(schedule.OPD, exclude_booking_id=bid)
        new_date = dates[1]["id"] if len(dates) > 1 else dates[0]["id"]
        route_message(self.user, f"{DATE_PREFIX}{new_date}", is_button_click=True)
        slot = schedule.free_slots(new_date, schedule.OPD, bid)[-1]
        route_message(self.user, f"{TIME_PREFIX}{schedule.slot_id(slot['time'])}", is_button_click=True)
        route_message(self.user, BookingPayload.CONFIRM, is_button_click=True)
        moved = get_appointment(bid)
        self.assertEqual((moved["date"], moved["time"]), (new_date, slot["time"]))
        self.assertNotEqual((old["date"], old["time"]), (moved["date"], moved["time"]))

        route_message(self.user, f"{BookingPayload.CANCEL_PREFIX}{bid}", is_button_click=True)
        resp = route_message(self.user, f"{BookingPayload.CANCEL_YES_PREFIX}{bid}", is_button_click=True)
        self.assertIn("cancelled", text_of(resp).lower())
        self.assertEqual(get_appointment(bid)["status"], "cancelled")

    def test_my_appointments(self):
        resp = route_message(self.user, "my appointments")
        self.assertTrue(text_of(resp))
        route_message(self.user, MainMenuPayload.LAB, is_button_click=True)
        route_message(self.user, LabPayload.TEST_CBC, is_button_click=True)
        route_message(self.user, "Ravi 40")
        self.pick_date_time(schedule.LAB)
        bid = self.confirm()
        resp = route_message(self.user, MainMenuPayload.MY_APPOINTMENTS, is_button_click=True)
        ids = button_ids(resp) + [r["id"] for s in resp.get("list", {}).get("sections", []) for r in s["rows"]]
        self.assertTrue(any(bid in i for i in ids))

    def test_admission_enquiry(self):
        route_message(self.user, GlobalPayload.MAIN_MENU, is_button_click=True)
        route_message(self.user, MainMenuPayload.IPD, is_button_click=True)
        route_message(self.user, IPDPayload.ADMISSION, is_button_click=True)
        route_message(self.user, IPDPayload.SURG_GROUP_GYNE, is_button_click=True)
        route_message(self.user, IPDPayload.SURG_LAP_HYST, is_button_click=True)
        resp = route_message(self.user, "Lakshmi")
        self.assertIn("81438", text_of(resp))
        with get_connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM enquiries").fetchone()[0], 1)

    def test_contact_reception(self):
        route_message(self.user, MainMenuPayload.IPD, is_button_click=True)
        resp = route_message(self.user, IPDPayload.RECEPTION, is_button_click=True)
        self.assertIn("tel:+918143800624", text_of(resp))


if __name__ == "__main__":
    unittest.main()
