# Sudha Hospital WhatsApp Bot

Conversational WhatsApp assistant for **Sudha Hospital**, plus a staff CRM dashboard at `/crm`. Built as a separate copy of the Mallika WhatsApp automation project — the original repo is unchanged.

## What patients can do

1. **Out Patient** — collect details, choose concern (Pregnancy / Post Delivery / Menstrual / Infertility / Menopause / Cancer Screening / Wellness), book appointment  
2. **Ultrasound** — pregnant / non-pregnant scans, book appointment  
3. **Lab Services** — select test, book appointment  
4. **Location** — hospital address & map  
5. **About Hospital** — website and hospital info  
6. **Admission** — obstetric / gynecological surgery enquiry, or contact reception  

Bookings are saved to SQLite and staff see them in the CRM (and optionally get a WhatsApp alert).

## Quick start

```bash
cd D:\sudha_hospital_whatsapp
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
# Edit .env: WhatsApp credentials, META_APP_SECRET, CRM_ADMIN_PASSWORD
python app.py
```

Health check: `GET /health` · CRM: `http://localhost:8000/crm`

## CRM users

There is no built-in password. On first start, set `CRM_ADMIN_PASSWORD` in `.env` to create the `admin` user, then remove it from `.env` after logging in.

```bash
python manage_users.py list
python manage_users.py create reception1 --name "Front Desk"
python manage_users.py set-password admin
```

Admins can also add users and reset passwords through `/api/auth/users`. Anyone can change their own password from the dashboard sidebar. A login with a weak or default password is forced to change it.

Security behaviour:
- 5 failed logins (per IP or per username) lock login for 15 minutes.
- Sessions last `CRM_SESSION_HOURS` (default 12). The dashboard signs out after 30 minutes idle.
- Passwords are stored with PBKDF2-SHA256. Old SHA-256 hashes are upgraded automatically on the next login.

## Booking rules

Set in `config.py` (`CLINICS["default"]`) and `.env`:

| Setting | Meaning |
|---|---|
| `slot_capacity` / `SLOT_CAPACITY` | Max patients per time slot, per department. Full slots and fully booked days are hidden. |
| `same_day_booking`, `same_day_buffer_minutes` | Offer today's remaining slots (at least 60 min from now). |
| `closed_weekdays` | Default: Sunday closed. |
| `holidays` / `HOLIDAYS` | Closed dates, `YYYY-MM-DD`, comma-separated in `.env`. |

The slot is re-checked when the patient taps it, so two people can't take the last place at the same time.

## WhatsApp templates (reminders and staff alerts)

WhatsApp only delivers free-text messages within 24 hours of the patient's last message. Outside that window you need **approved templates**:

- **Reminders** — `deploy/send_reminders.py` sends `REMINDER_TEMPLATE` the evening before each appointment. Setup details and template text are in that file. Run it daily with cron.
- **Staff alerts** — set `STAFF_ALERT_NUMBERS` (and preferably `STAFF_ALERT_TEMPLATE`) to ping reception on WhatsApp for the categories in `STAFF_ALERT_CATEGORIES`.
- **CRM replies** — the chat box shows when the 24-hour window is closed and blocks sending; call the patient instead.

## Operations

- **Webhook security** — set `META_APP_SECRET`. Requests without a valid `X-Hub-Signature-256` are then rejected. If it is unset, the server logs a warning at startup.
- **Backups** — `deploy/backup_db.py` makes a gzipped, integrity-checked copy into `backups/` and keeps 30. Schedule it with cron, and copy `backups/` off the server.
- **Logs** — message text is not logged, only sender (masked), type and length.

## Architecture

| Module | Role |
|--------|------|
| `app.py` | Flask webhook (WhatsApp, Instagram, Messenger), signature check, background processing |
| `message_router.py` | State + payload routing |
| `state_machine.py` | Session / sub-states |
| `button_payloads.py` | Stable button IDs |
| `handlers/*` | OPD, Ultrasound, Lab, IPD/Admission, shared booking (Pharmacy handler kept but not in menu) |
| `database.py` | SQLite (WAL mode): appointments, enquiries, prescriptions, notifications, CRM users |
| `auth_api.py` / `dashboard_api.py` | CRM login and dashboard REST API |
| `staff_alerts.py` | WhatsApp alerts to staff |
| `config.py` | Clinic details and booking rules |
| `dashboard/` | React CRM (built copy in `dashboard/dist` is committed) |

## Tests

```bash
cd tests
python -m unittest discover -s . -t . -v
```

Tests use a temporary database and never send real messages. They also run on GitHub Actions for every push (`.github/workflows/tests.yml`).

## Notes

- WhatsApp allows max **3 reply buttons**; menus with more options use **list messages**.  
- Prescription upload expects an **image** while in Pharmacy → Upload Prescription.  
- Appointment confirmation offers **Modify / Cancel / Main Menu**.  
