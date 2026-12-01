"""Website booking / contact forms -> same appointments and enquiries as WhatsApp."""

import unittest
from datetime import datetime, timedelta

from _setup import reset_tables  # noqa: F401  (must be first)

import schedule
from database import get_appointment, get_connection
from website_api import reset_website_rate_limits

import app as app_module

app = app_module.app
app.testing = True


def _weekday(days_ahead=2) -> str:
    d = datetime.now() + timedelta(days=days_ahead)
    while d.weekday() == 6:
        d += timedelta(days=1)
    return d.strftime("%Y-%m-%d")


class WebsiteApiTests(unittest.TestCase):
    def setUp(self):
        reset_tables("appointments", "enquiries", "slot_blocks")
        reset_website_rate_limits()
        self.client = app.test_client()
        self.day = _weekday()

    def book(self, **kw):
        body = {'name': 'Anitha', 'age': '28', 'phone': '9876543210', 'service': 'PCOS Care',
                'date': self.day, 'time': '09:00 AM', **kw}
        return self.client.post('/api/public/appointment', json=body)

    def test_availability(self):
        res = self.client.get(f'/api/public/availability?date={self.day}').get_json()
        self.assertTrue(res['dates'])
        self.assertEqual(res['slots'][0], {'time': '09:00 AM', 'label': '9–10 AM', 'session': 'Morning'})

    def test_booking_lands_in_crm(self):
        res = self.book()
        self.assertEqual(res.status_code, 201)
        bid = res.get_json()['booking_id']
        appt = get_appointment(bid)
        self.assertEqual((appt['source'], appt['age'], appt['department_name']), ('website', '28', schedule.OPD))
        self.assertEqual(appt['user_id'], '919876543210')
        self.assertEqual(appt['doctor'], 'PCOS Care')

    def test_same_limit_as_whatsapp(self):
        for i in range(3):
            self.assertEqual(self.book(phone=f'98765432{i}0').status_code, 201)
        self.assertEqual(self.book().status_code, 409)
        free = self.client.get(f'/api/public/availability?date={self.day}').get_json()['slots']
        self.assertNotIn('09:00 AM', [s['time'] for s in free])

    def test_blocked_hour_refused(self):
        schedule.add_block(self.day, '09:00 AM', None, 'Doctor in surgery')
        self.assertEqual(self.book().status_code, 409)

    def test_validation_and_honeypot(self):
        self.assertEqual(self.book(phone='12345').status_code, 400)
        self.assertEqual(self.book(name='').status_code, 400)
        self.assertEqual(self.book(age='abc').status_code, 400)
        self.assertEqual(self.book(website='http://spam').status_code, 200)
        with get_connection() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM appointments').fetchone()[0], 0)

    def test_rate_limit(self):
        codes = [self.book(phone='12345').status_code for _ in range(10)]
        self.assertIn(429, codes)

    def test_contact_form_goes_to_enquiries(self):
        res = self.client.post('/api/public/enquiry', json={'name': 'Ravi', 'phone': '9876543210',
                                                            'message': 'Is IUI available?'})
        self.assertEqual(res.status_code, 201)
        with get_connection() as conn:
            row = conn.execute('SELECT * FROM enquiries').fetchone()
        self.assertEqual((row['source'], row['enquiry_type']), ('website', 'Website contact form'))

    def test_cors_only_for_website(self):
        origin = {'Origin': 'https://sudhahospitalkphb.com'}
        ok = self.client.get('/api/public/availability', headers=origin)
        self.assertEqual(ok.headers.get('Access-Control-Allow-Origin'), 'https://sudhahospitalkphb.com')
        staff = self.client.get('/api/desk/day', headers=origin)
        self.assertIsNone(staff.headers.get('Access-Control-Allow-Origin'))


if __name__ == "__main__":
    unittest.main()
