"""Front-desk API: day view, walk-in booking, reschedule, status, blocks, search."""

import os
import unittest
from datetime import datetime, timedelta

from _setup import reset_tables  # noqa: F401  (must be first)

import schedule
from auth_api import reset_rate_limits

import app as app_module

app = app_module.app
app.testing = True


def _next_open_day(days_ahead=2) -> str:
    d = datetime.now() + timedelta(days=days_ahead)
    while d.weekday() == 6:
        d += timedelta(days=1)
    return d.strftime("%Y-%m-%d")


class StaffApiTests(unittest.TestCase):
    def setUp(self):
        reset_tables("appointments", "slot_blocks", "sessions")
        reset_rate_limits()
        self.client = app.test_client()
        res = self.client.post('/api/auth/login', json={'username': 'admin', 'password': os.environ['CRM_ADMIN_PASSWORD']})
        self.h = {'Authorization': f"Bearer {res.get_json()['token']}"}
        self.day = _next_open_day()
        self.slots = [s['time'] for s in schedule.slot_definitions()]

    def post(self, url, body):
        return self.client.post(url, json=body, headers=self.h)

    def add(self, name='Anitha', time=None, dept=schedule.OPD, **kw):
        body = {'patient_name': name, 'age': '28', 'phone': '98765 43210', 'department': dept,
                'service': 'General Check-up', 'date': self.day, 'time': time or self.slots[0], **kw}
        return self.post('/api/desk/appointments', body)

    def test_requires_login(self):
        self.assertEqual(self.client.get('/api/desk/day').status_code, 401)

    def test_config(self):
        cfg = self.client.get('/api/desk/config', headers=self.h).get_json()
        self.assertEqual(len(cfg['slots']), 8)  # weekday hours + Sunday's 1-2 PM
        self.assertEqual(cfg['capacity'][schedule.OPD], 3)
        self.assertTrue(cfg['services'][schedule.LAB])

    def test_walk_in_and_day_view(self):
        res = self.add()
        self.assertEqual(res.status_code, 201)
        a = res.get_json()['appointment']
        self.assertEqual((a['phone'], a['age'], a['source']), ('9876543210', '28', 'staff'))
        day = self.client.get(f'/api/desk/day?date={self.day}', headers=self.h).get_json()
        self.assertEqual(day['counts']['total'], 1)
        self.assertEqual(day['slots'][0]['booked'][schedule.OPD], 1)
        self.assertEqual(day['slots'][0]['appointments'][0]['patient_name'], 'Anitha')

    def test_full_hour_needs_force(self):
        for i in range(3):
            self.assertEqual(self.add(f'P{i}').status_code, 201)
        self.assertEqual(self.add('Fourth').status_code, 409)
        self.assertEqual(self.add('Fourth', force=True).status_code, 201)

    def test_validation(self):
        self.assertEqual(self.add(name='').status_code, 400)
        self.assertEqual(self.add(phone='123').status_code, 400)
        self.assertEqual(self.add(time='03:00 PM').status_code, 400)

    def test_reschedule_and_status(self):
        bid = self.add().get_json()['appointment']['booking_id']
        res = self.post(f'/api/desk/appointments/{bid}/reschedule', {'date': self.day, 'time': self.slots[-1]})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()['appointment']['time'], self.slots[-1])
        self.assertFalse(res.get_json()['notified'])  # no WhatsApp chat in last 24h
        res = self.post(f'/api/desk/appointments/{bid}/status', {'status': 'completed'})
        self.assertEqual(res.get_json()['appointment']['status'], 'completed')
        res = self.post(f'/api/desk/appointments/{bid}/status', {'status': 'cancelled'})
        self.assertEqual(res.get_json()['appointment']['status'], 'cancelled')
        # Book again brings it back
        res = self.post(f'/api/desk/appointments/{bid}/reschedule', {'date': self.day, 'time': self.slots[1]})
        self.assertEqual(res.get_json()['appointment']['status'], 'confirmed')
        self.assertEqual(self.post(f'/api/desk/appointments/{bid}/status', {'status': 'bogus'}).status_code, 400)

    def test_block_hour_lists_affected_and_unblock(self):
        self.add()
        res = self.post('/api/desk/blocks', {'date': self.day, 'time': self.slots[0], 'reason': 'Doctor in surgery'})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(len(res.get_json()['affected']), 1)
        self.assertFalse(schedule.is_slot_free(self.day, self.slots[0], schedule.OPD))
        free = self.client.get(f'/api/desk/free-slots?date={self.day}&department={schedule.OPD}', headers=self.h).get_json()
        self.assertTrue(free['slots'][0]['blocked'])
        bid = res.get_json()['id']
        self.assertEqual(self.client.delete(f'/api/desk/blocks/{bid}', headers=self.h).status_code, 200)
        self.assertTrue(schedule.is_slot_free(self.day, self.slots[0], schedule.OPD))

    def test_block_whole_day(self):
        res = self.post('/api/desk/blocks', {'date': self.day, 'department': schedule.ULTRASOUND, 'reason': 'Leave'})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(schedule.free_slots(self.day, schedule.ULTRASOUND), [])
        self.assertTrue(schedule.free_slots(self.day, schedule.OPD))
        day = self.client.get(f'/api/desk/day?date={self.day}', headers=self.h).get_json()
        self.assertEqual(len(day['day_blocks']), 1)
        self.assertEqual(self.post('/api/desk/blocks', {'date': 'nope'}).status_code, 400)

    def test_search(self):
        self.add('Lakshmi Devi')
        res = self.client.get('/api/desk/search?q=laksh', headers=self.h).get_json()
        self.assertEqual(len(res['results']), 1)
        res = self.client.get('/api/desk/search?q=43210', headers=self.h).get_json()
        self.assertEqual(len(res['results']), 1)


if __name__ == "__main__":
    unittest.main()
