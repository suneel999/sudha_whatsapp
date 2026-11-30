"""End-to-end patient conversation flows (no WhatsApp needed)."""

import unittest

from _setup import reset_tables  # noqa: F401  (must be first)

from button_payloads import GlobalPayload, IPDPayload, LabPayload, MainMenuPayload, OPDPayload, UltrasoundPayload
from database import get_connection
from handlers.common_booking import DATE_PREFIX, TIME_PREFIX, get_available_dates, get_time_slots
from message_router import route_message


def text_of(resp):
    return resp.get("text", "") if isinstance(resp, dict) else str(resp or "")


class PatientFlowTests(unittest.TestCase):
    user = "919999000111"

    def setUp(self):
        reset_tables("appointments", "enquiries", "conversation_state", "sessions")
        self.date_id = get_available_dates()[0]["id"]
        self.time_id = get_time_slots(None, self.date_id)[0]["id"]

    def book(self):
        route_message(self.user, f"{DATE_PREFIX}{self.date_id}", is_button_click=True)
        return route_message(self.user, f"{TIME_PREFIX}{self.time_id}", is_button_click=True)

    def test_main_menu(self):
        resp = route_message(self.user, "hi")
        self.assertIn("Sudha Hospital", text_of(resp))
        titles = [r["title"] for r in resp["list"]["sections"][0]["rows"]]
        self.assertIn("Location", titles)
        self.assertIn("About Hospital", titles)
        self.assertNotIn("Pharmacy", titles)

    def test_location_and_about(self):
        route_message(self.user, "hi")
        resp = route_message(self.user, MainMenuPayload.ABOUT, is_button_click=True)
        self.assertIn("sudhahospitalkphb.com", text_of(resp).lower())
        resp = route_message(self.user, MainMenuPayload.LOCATION, is_button_click=True)
        self.assertTrue(text_of(resp))

    def test_opd_pregnancy_books(self):
        route_message(self.user, "hi")
        route_message(self.user, MainMenuPayload.OPD, is_button_click=True)
        resp = route_message(self.user, OPDPayload.CONCERN_PREGNANCY, is_button_click=True)
        self.assertIn("trimester", text_of(resp).lower())
        self.assertNotIn("are you currently pregnant", text_of(resp).lower())
        route_message(self.user, OPDPayload.TRIMESTER_2, is_button_click=True)
        route_message(self.user, "Anitha, 28")
        self.assertIn("booked successfully", text_of(self.book()).lower())

    def test_opd_wellness_books(self):
        route_message(self.user, "hi")
        route_message(self.user, MainMenuPayload.OPD, is_button_click=True)
        resp = route_message(self.user, OPDPayload.CONCERN_WELLNESS, is_button_click=True)
        self.assertIn("name", text_of(resp).lower())
        route_message(self.user, "Meena, 35")
        self.assertIn("booked successfully", text_of(self.book()).lower())

    def test_ultrasound_books(self):
        route_message(self.user, "hi")
        route_message(self.user, MainMenuPayload.ULTRASOUND, is_button_click=True)
        route_message(self.user, UltrasoundPayload.NON_PREGNANT, is_button_click=True)
        route_message(self.user, UltrasoundPayload.SCAN_PELVIS, is_button_click=True)
        route_message(self.user, "Sita, 32")
        self.assertIn("booked successfully", text_of(self.book()).lower())

    def test_lab_books(self):
        route_message(self.user, "hi")
        route_message(self.user, MainMenuPayload.LAB, is_button_click=True)
        route_message(self.user, LabPayload.TEST_THYROID, is_button_click=True)
        route_message(self.user, "Ravi, 40")
        self.assertIn("booked successfully", text_of(self.book()).lower())
        with get_connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM appointments").fetchone()[0], 1)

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
        route_message(self.user, GlobalPayload.MAIN_MENU, is_button_click=True)
        route_message(self.user, MainMenuPayload.IPD, is_button_click=True)
        resp = route_message(self.user, IPDPayload.RECEPTION, is_button_click=True)
        self.assertIn("tel:+918143800624", text_of(resp))


if __name__ == "__main__":
    unittest.main()
