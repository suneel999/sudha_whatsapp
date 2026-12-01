"""
Send WhatsApp reminders for tomorrow's confirmed appointments.

Reminders go out more than 24 hours after the patient's last message, so
WhatsApp requires an approved template. Create a "utility" template in
WhatsApp Manager, e.g. name `appointment_reminder`, body:

    Hello {{1}}, this is a reminder of your {{2}} appointment at Sudha Hospital
    on {{3}} at {{4}}. Booking ID: {{5}}. To change or cancel, reply to this
    message or call +91 81438 00624.

then set in .env:
    REMINDER_TEMPLATE=appointment_reminder
    WHATSAPP_TEMPLATE_LANG=en

Each appointment is reminded only once (appointments.reminder_sent_at).

    python deploy/send_reminders.py            # tomorrow
    python deploy/send_reminders.py --dry-run  # show who would get one

Cron (server, 6 PM daily):
    0 18 * * * cd /home/ubuntu/sudha_whatsapp && .venv/bin/python deploy/send_reminders.py >> reminders.log 2>&1
"""

import argparse
import os
import sys
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(ROOT, '.env'))

from database import get_appointments_needing_reminder, mark_reminder_sent  # noqa: E402
from whatsapp_client import send_template_message  # noqa: E402
from schedule import DEPARTMENT_SHORT, label_for  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--date', help='YYYY-MM-DD (default: tomorrow)')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()

    template = os.getenv('REMINDER_TEMPLATE', '').strip()
    if not template and not args.dry_run:
        print('REMINDER_TEMPLATE is not set in .env - nothing sent. See this file for setup.')
        return 1

    day = args.date or (datetime.now() + timedelta(days=1)).strftime('%Y-%m-%d')
    pretty_day = datetime.strptime(day, '%Y-%m-%d').strftime('%a, %d %b')
    appointments = get_appointments_needing_reminder(day)
    sent = failed = 0

    for appt in appointments:
        to = appt.get('phone') or appt.get('user_id')
        params = [
            appt.get('patient_name') or 'Patient',
            DEPARTMENT_SHORT.get(appt.get('department_name'), appt.get('department_name') or 'hospital'),
            pretty_day,
            label_for(appt.get('time')),
            appt.get('booking_id'),
        ]
        if args.dry_run:
            print(f"would remind {str(to)[:6]}*** {appt['booking_id']} {appt.get('time')}")
            continue
        if send_template_message(to, template, params):
            mark_reminder_sent(appt['booking_id'])
            sent += 1
        else:
            failed += 1

    print(f"{datetime.now().isoformat(timespec='seconds')} reminders for {day}: "
          f"{len(appointments)} due, {sent} sent, {failed} failed")
    return 0 if failed == 0 else 2


if __name__ == '__main__':
    sys.exit(main())
