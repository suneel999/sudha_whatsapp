# Sudha Hospital WhatsApp Bot

Conversational WhatsApp assistant for **Sudha Hospital**, plus a staff CRM dashboard at `/crm`. Built as a separate copy of the Mallika WhatsApp automation project — the original repo is unchanged.

## What patients can do

Booking is the same short path for every service:

**Service → Name → Age → Date → Time → Confirm**

1. **Out Patient**, **Ultrasound**, **Lab Services** — pick the visit / scan / test, then book. Returning patients tap their saved name instead of typing it. Name and age can be typed together ("Ravi Kumar 45").
2. **My Appointments** — see upcoming bookings, reschedule or cancel. The confirmation message also has Reschedule / Cancel buttons that work any time.
3. **Location**, **About Hospital**
4. **Admission** — surgery enquiry (staff call back), or contact reception

Timings: Mon–Sat 9 AM – 1 PM and 5 PM – 8 PM, Sunday 10 AM – 2 PM, in 1-hour slots. Out Patient takes 3 patients per hour; Ultrasound and Lab have no hourly limit. Hours that are over, full or blocked by staff are never offered.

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

## Staff panel (`/crm`)

Three tabs, built for the front desk:

- **Appointments** — a register table for one day (Today / Tomorrow / pick a date), grouped by hour. Counters at the top (Booked, To come, Done, Not came, Cancelled) double as filters; service filter for Out Patient / Ultrasound / Lab. Each row: name, age, service, phone, status, where it came from (WhatsApp / Website / Desk), a **Done** button and a ⋯ menu (Not came, Reschedule, Cancel). **+ New appointment** for walk-ins and phone calls.
  - **Block hour** / **Block whole day** (all services or one) — patients can no longer book that time. If patients are already booked, the panel lists them with Call / Reschedule buttons. Tap a block to unblock.
  - If the patient messaged in the last 24 hours, they get a WhatsApp message when staff reschedule or cancel; otherwise the panel asks staff to call.
- **Enquiries** — admission enquiries: New → Called → Closed.
- **Messages** — WhatsApp chats; reply (within WhatsApp's 24-hour window) and switch the bot off for a patient.

The search box at the top finds any appointment by name, phone or booking ID.

## Website bookings

The website (`D:\sudhahospital`, sudhahospitalkphb.com) books through this server, so all appointments are in one place:

- "Book an Appointment" shows live free times (`GET /api/public/availability`) and books with `POST /api/public/appointment`. Same hours, same 3-per-hour Out Patient limit, same staff blocks as WhatsApp. These bookings show in the panel tagged **Website**.
- The contact form sends `POST /api/public/enquiry` and lands in **Enquiries**.
- Only origins in `WEBSITE_ORIGINS` may call these from a browser; per-IP rate limit and a honeypot field stop spam.
- If this server is unreachable, the website falls back to its Supabase `leads` table, so no request is lost.

## CRM users

There is no built-in password. On first start, set `CRM_ADMIN_PASSWORD` in `.env` to create the `admin` user, then remove it from `.env` after logging in.

```bash
python manage_users.py list
python manage_users.py create reception1 --name "Front Desk"
python manage_users.py set-password admin
```

Admins can also add users and reset passwords through `/api/auth/users`. Anyone can change their own password from the account menu (top right). A login with a weak or default password is forced to change it.

Security behaviour:
- 5 failed logins (per IP or per username) lock login for 15 minutes.
- Sessions last `CRM_SESSION_HOURS` (default 12). The dashboard signs out after 30 minutes idle.
- Passwords are stored with PBKDF2-SHA256. Old SHA-256 hashes are upgraded automatically on the next login.

## Booking rules

Set in `config.py` (`CLINICS["default"]`) and `.env`:

| Setting | Meaning |
|---|---|
| `sessions`, `slot_minutes` | Morning 9–1 and evening 5–8, in 60-minute slots. |
| `slot_capacity` / `SLOT_CAPACITY` | Out Patient: 3 per hour (`SLOT_CAPACITY` overrides). Ultrasound / Lab: `0` = no limit. Full hours and fully booked days are hidden. |
| `same_day_booking`, `same_day_buffer_minutes` | Offer today's remaining hours (starting at least 15 min from now). |
| `weekday_sessions`, `closed_weekdays` | Different hours for a weekday (Sunday 10–2), or days fully closed (default: none). |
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
| `handlers/booking_flow.py` | One booking flow for Out Patient, Ultrasound and Lab; My Appointments, reschedule, cancel |
| `handlers/ipd_handler.py`, `handlers/common_booking.py` | Admission enquiries; main menu, name/age parsing |
| `schedule.py` | Hourly slots, capacity, staff blocks, available dates |
| `staff_api.py` | Front-desk API used by the staff panel (`/api/desk/*`) |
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
