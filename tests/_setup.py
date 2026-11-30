"""
Shared test setup: isolated temp database and safe env vars.

Import this module FIRST in every test file, before any project module,
so nothing ever touches the real clinic_bot.db or sends real WhatsApp messages.
"""

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_tmpdir = tempfile.mkdtemp(prefix='sudha_tests_')
TEST_DB = os.path.join(_tmpdir, 'test.db')

os.environ['DATABASE_FILE'] = TEST_DB
os.environ['TESTING'] = '1'
os.environ['CRM_ADMIN_PASSWORD'] = 'test-admin-pass-1'
os.environ['WEBHOOK_VERIFY_TOKEN'] = 'verify-me'
os.environ['WEBHOOK_SYNC'] = 'true'
# No real API calls from tests
os.environ['WHATSAPP_TOKEN'] = ''
os.environ['WHATSAPP_PHONE_NUMBER_ID'] = ''
os.environ['STAFF_ALERT_NUMBERS'] = ''
for _k in ('META_APP_SECRET', 'INSTAGRAM_APP_SECRET', 'HOLIDAYS', 'SLOT_CAPACITY'):
    os.environ.pop(_k, None)

import database  # noqa: E402

database.DATABASE_FILE = TEST_DB
database.init_database()


def reset_tables(*tables):
    with database.get_connection() as conn:
        for t in tables:
            conn.execute(f'DELETE FROM {t}')
        conn.commit()
