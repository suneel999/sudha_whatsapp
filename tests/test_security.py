"""Webhook signatures, CRM login hardening, 24-hour reply window."""

import hashlib
import hmac
import json
import os
import time
import unittest
from unittest.mock import patch

from _setup import reset_tables  # noqa: F401  (must be first)

import database
from auth_api import reset_rate_limits

import app as app_module

app = app_module.app
app.testing = True

ADMIN_PW = os.environ['CRM_ADMIN_PASSWORD']


def _login(client, username='admin', password=ADMIN_PW):
    return client.post('/api/auth/login', json={'username': username, 'password': password})


def _token(client, username='admin', password=ADMIN_PW):
    res = _login(client, username, password)
    assert res.status_code == 200, res.get_json()
    return res.get_json()['token']


class WebhookSignatureTests(unittest.TestCase):
    body = json.dumps({'object': 'whatsapp_business_account', 'entry': []}).encode()

    def setUp(self):
        self.client = app.test_client()

    def tearDown(self):
        os.environ.pop('META_APP_SECRET', None)

    def _sig(self, secret, body=None):
        return 'sha256=' + hmac.new(secret.encode(), body or self.body, hashlib.sha256).hexdigest()

    def test_rejects_unsigned_when_secret_set(self):
        os.environ['META_APP_SECRET'] = 's3cret'
        res = self.client.post('/webhook', data=self.body, content_type='application/json')
        self.assertEqual(res.status_code, 403)

    def test_rejects_wrong_signature(self):
        os.environ['META_APP_SECRET'] = 's3cret'
        res = self.client.post('/webhook', data=self.body, content_type='application/json',
                               headers={'X-Hub-Signature-256': self._sig('other')})
        self.assertEqual(res.status_code, 403)

    def test_accepts_valid_signature(self):
        os.environ['META_APP_SECRET'] = 'a,s3cret'  # comma-separated list supported
        res = self.client.post('/webhook', data=self.body, content_type='application/json',
                               headers={'X-Hub-Signature-256': self._sig('s3cret')})
        self.assertEqual(res.status_code, 200)

    def test_verification_handshake(self):
        ok = self.client.get('/webhook?hub.mode=subscribe&hub.verify_token=verify-me&hub.challenge=42')
        self.assertEqual((ok.status_code, ok.get_data(as_text=True)), (200, '42'))
        bad = self.client.get('/webhook?hub.mode=subscribe&hub.verify_token=nope&hub.challenge=42')
        self.assertEqual(bad.status_code, 403)

    def test_signed_message_is_processed_and_deduplicated(self):
        os.environ['META_APP_SECRET'] = 's3cret'
        payload = {'object': 'whatsapp_business_account', 'entry': [{'changes': [{'value': {
            'metadata': {'phone_number_id': '1'},
            'contacts': [{'profile': {'name': 'T'}, 'wa_id': '919111111111'}],
            'messages': [{'id': 'wamid.TEST1', 'from': '919111111111', 'type': 'text', 'text': {'body': 'hi'}}],
        }}]}]}
        body = json.dumps(payload).encode()
        with patch.object(app_module, '_send_response', return_value=True) as send, \
                patch.object(app_module, 'mark_as_read', return_value=True):
            for _ in range(2):
                res = self.client.post('/webhook', data=body, content_type='application/json',
                                       headers={'X-Hub-Signature-256': self._sig('s3cret', body)})
                self.assertEqual(res.status_code, 200)
        self.assertEqual(send.call_count, 1)


class CrmAuthTests(unittest.TestCase):
    def setUp(self):
        reset_rate_limits()
        self.client = app.test_client()

    def test_no_default_admin_password(self):
        self.assertFalse(database.crm_user_has_password('admin', 'sudha123'))
        self.assertEqual(_login(self.client, 'admin', 'sudha123').status_code, 401)

    def test_api_requires_login(self):
        self.assertEqual(self.client.get('/api/stats').status_code, 401)
        tok = _token(self.client)
        self.assertEqual(self.client.get('/api/stats', headers={'Authorization': f'Bearer {tok}'}).status_code, 200)

    def test_passwords_use_pbkdf2(self):
        with database.get_connection() as conn:
            h = conn.execute("SELECT password_hash FROM crm_users WHERE username='admin'").fetchone()[0]
        self.assertTrue(h.startswith('pbkdf2$'))

    def test_legacy_sha256_hash_still_logs_in_and_is_upgraded(self):
        salt = 'abc123'
        legacy = hashlib.sha256(('oldpass-123' + salt).encode()).hexdigest()
        with database.get_connection() as conn:
            conn.execute("DELETE FROM crm_users WHERE username='legacy'")
            conn.execute("INSERT INTO crm_users (username, password_hash, salt, role) VALUES ('legacy', ?, ?, 'staff')",
                         (legacy, salt))
            conn.commit()
        self.assertEqual(_login(self.client, 'legacy', 'oldpass-123').status_code, 200)
        with database.get_connection() as conn:
            h = conn.execute("SELECT password_hash FROM crm_users WHERE username='legacy'").fetchone()[0]
        self.assertTrue(h.startswith('pbkdf2$'))

    def test_lockout_after_repeated_failures(self):
        for _ in range(5):
            self.assertEqual(_login(self.client, 'admin', 'wrong-password').status_code, 401)
        self.assertEqual(_login(self.client, 'admin', ADMIN_PW).status_code, 429)

    def test_change_password_logs_out_everywhere(self):
        database.create_crm_user('nurse', 'first-pass-1', 'Nurse', 'staff')
        tok = _token(self.client, 'nurse', 'first-pass-1')
        h = {'Authorization': f'Bearer {tok}'}
        weak = self.client.post('/api/auth/change-password', headers=h,
                                json={'current_password': 'first-pass-1', 'new_password': 'short'})
        self.assertEqual(weak.status_code, 400)
        ok = self.client.post('/api/auth/change-password', headers=h,
                              json={'current_password': 'first-pass-1', 'new_password': 'second-pass-2'})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.client.get('/api/auth/me', headers=h).status_code, 401)
        self.assertEqual(_login(self.client, 'nurse', 'second-pass-2').status_code, 200)

    def test_only_admin_can_manage_users(self):
        database.create_crm_user('desk', 'desk-pass-123', 'Desk', 'staff')
        staff = {'Authorization': f'Bearer {_token(self.client, "desk", "desk-pass-123")}'}
        admin = {'Authorization': f'Bearer {_token(self.client)}'}
        self.assertEqual(self.client.get('/api/auth/users', headers=staff).status_code, 403)
        self.assertEqual(self.client.get('/api/auth/users', headers=admin).status_code, 200)
        res = self.client.post('/api/auth/users', headers=admin,
                               json={'username': 'newdesk', 'password': 'newdesk-pass-1', 'role': 'staff'})
        self.assertEqual(res.status_code, 201)

    def test_login_flags_weak_password(self):
        database.create_crm_user('weak', 'sudha123', 'W', 'staff')
        res = _login(self.client, 'weak', 'sudha123')
        self.assertTrue(res.get_json()['password_change_required'])


class ReplyWindowTests(unittest.TestCase):
    def setUp(self):
        reset_rate_limits()
        reset_tables('interactions', 'patients')
        self.client = app.test_client()
        self.h = {'Authorization': f'Bearer {_token(self.client)}'}
        from crm_handler import process_crm_message
        self.pid = process_crm_message('919222222222', 'whatsapp', 'hello')

    def _age_last_message(self, hours):
        with database.get_connection() as conn:
            conn.execute('UPDATE interactions SET timestamp = ?', (time.time() - hours * 3600,))
            conn.commit()

    def test_reply_allowed_inside_24h(self):
        with patch('whatsapp_client.send_text_message', return_value=True) as send:
            res = self.client.post('/api/send-message', headers=self.h, json={'patient_id': self.pid, 'message': 'Hi'})
        self.assertEqual(res.status_code, 200)
        send.assert_called_once()

    def test_reply_blocked_after_24h(self):
        self._age_last_message(25)
        with patch('whatsapp_client.send_text_message', return_value=True) as send:
            res = self.client.post('/api/send-message', headers=self.h, json={'patient_id': self.pid, 'message': 'Hi'})
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.get_json()['error'], 'reply_window_closed')
        send.assert_not_called()

    def test_patient_detail_reports_window(self):
        res = self.client.get(f'/api/patients/{self.pid}', headers=self.h)
        self.assertTrue(res.get_json()['reply_window']['open'])


if __name__ == '__main__':
    unittest.main()
