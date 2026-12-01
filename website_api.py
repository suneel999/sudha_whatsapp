"""
Public API for the hospital website (sudhahospitalkphb.com).

The website's "Book an Appointment" and "Contact" forms send here, so
website bookings land in the same staff panel as WhatsApp bookings and
follow the same rules (hours, 3 per hour for Out Patient, staff blocks).

No login - these are called from visitors' browsers. Protected by:
  - CORS: only WEBSITE_ORIGINS may call from a browser
  - per-IP rate limit
  - honeypot field ("website") that bots fill in
  - strict validation; never returns patient data
"""

import json
import logging
import re
import threading
import time
from collections import defaultdict, deque
from datetime import datetime

from flask import Blueprint, jsonify, request

import schedule
from database import notify_staff, save_appointment, save_enquiry
from handlers.common_booking import generate_booking_id

logger = logging.getLogger(__name__)

website_bp = Blueprint('website', __name__)

DEPARTMENT = schedule.OPD          # website visits are doctor consultations
PHONE_RE = re.compile(r'^[6-9]\d{9}$')
DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')

# --- simple per-IP rate limit (in memory; one gunicorn worker) ---
_LIMIT, _WINDOW = 8, 15 * 60
_hits = defaultdict(deque)
_lock = threading.Lock()


def _rate_limited() -> bool:
    ip = request.remote_addr or 'unknown'
    now = time.time()
    with _lock:
        q = _hits[ip]
        while q and now - q[0] > _WINDOW:
            q.popleft()
        if len(q) >= _LIMIT:
            return True
        q.append(now)
    return False


def reset_website_rate_limits():
    with _lock:
        _hits.clear()


def _clean(text, limit):
    return re.sub(r'\s+', ' ', str(text or '')).strip()[:limit]


def _phone(raw) -> str:
    digits = ''.join(ch for ch in str(raw or '') if ch.isdigit())
    if len(digits) == 12 and digits.startswith('91'):
        digits = digits[2:]
    return digits


# ---------------------------------------------------------------------------
# Availability
# ---------------------------------------------------------------------------
@website_bp.route('/api/public/availability', methods=['GET'])
def availability():
    """Next bookable days, and the free hours of one day (?date=)."""
    dates = schedule.available_dates(DEPARTMENT)
    date_str = (request.args.get('date') or '').strip()
    if not date_str and dates:
        date_str = dates[0]['id']
    slots = []
    if DATE_RE.match(date_str or ''):
        slots = [
            {'time': s['time'], 'label': s['label'], 'session': s['session']}
            for s in schedule.free_slots(date_str, DEPARTMENT)
        ]
    return jsonify({
        'dates': [{'date': d['id'], 'label': d['label']} for d in dates],
        'date': date_str,
        'slots': slots,
    }), 200


# ---------------------------------------------------------------------------
# Book
# ---------------------------------------------------------------------------
@website_bp.route('/api/public/appointment', methods=['POST'])
def book():
    data = request.get_json(silent=True) or {}
    if data.get('website'):  # honeypot
        return jsonify({'success': True}), 200
    if _rate_limited():
        return jsonify({'error': 'Too many requests. Please call the hospital.'}), 429

    name = _clean(data.get('name'), 60)
    age = _clean(data.get('age'), 3)
    phone = _phone(data.get('phone'))
    service = _clean(data.get('service'), 60) or 'General Consultation'
    note = _clean(data.get('message'), 300)
    date_str = _clean(data.get('date'), 10)
    time_str = _clean(data.get('time'), 8)

    if len(name) < 2:
        return jsonify({'error': 'Please enter the patient name.'}), 400
    if age and (not age.isdigit() or not 0 < int(age) < 120):
        return jsonify({'error': 'Please enter a valid age.'}), 400
    if not PHONE_RE.match(phone):
        return jsonify({'error': 'Please enter a valid 10-digit mobile number.'}), 400
    if not DATE_RE.match(date_str) or not time_str:
        return jsonify({'error': 'Please choose a date and time.'}), 400
    if not schedule.is_slot_free(date_str, time_str, DEPARTMENT):
        return jsonify({'error': 'slot_full',
                        'message': 'Sorry, that time was just taken. Please choose another time.'}), 409

    booking_id = generate_booking_id('WEB')
    notes = {'service': service, 'channel': 'website'}
    if note:
        notes['message'] = note
    ok = save_appointment(
        booking_id=booking_id, user_id='91' + phone, patient_name=name.title() if name.islower() else name,
        department=DEPARTMENT, department_name=DEPARTMENT, doctor=service, date=date_str,
        time_slot=time_str, service_type='opd_website', phone='91' + phone, source='website',
        notes=json.dumps(notes, ensure_ascii=True), age=age or None,
    )
    if not ok:
        return jsonify({'error': 'Could not save. Please call the hospital.'}), 500

    label = f"{schedule.date_label(date_str)} {schedule.label_for(time_str)}"
    notify_staff(
        title='New website appointment',
        message=f"{name}{f' ({age})' if age else ''} | Out Patient – {service} | {label} | {booking_id}",
        category='appointment', reference_id=booking_id, user_id='91' + phone,
    )
    logger.info("Website booking %s for %s", booking_id, label)
    return jsonify({
        'success': True,
        'booking_id': booking_id,
        'date_label': datetime.strptime(date_str, '%Y-%m-%d').strftime('%a, %d %b %Y'),
        'time_label': schedule.label_for(time_str),
    }), 201


# ---------------------------------------------------------------------------
# Contact form -> Enquiries tab
# ---------------------------------------------------------------------------
@website_bp.route('/api/public/enquiry', methods=['POST'])
def enquiry():
    data = request.get_json(silent=True) or {}
    if data.get('website'):
        return jsonify({'success': True}), 200
    if _rate_limited():
        return jsonify({'error': 'Too many requests. Please call the hospital.'}), 429

    name = _clean(data.get('name'), 60)
    phone = _phone(data.get('phone'))
    email = _clean(data.get('email'), 100)
    message = _clean(data.get('message'), 1000)
    if len(name) < 2 or not PHONE_RE.match(phone):
        return jsonify({'error': 'Please enter your name and a valid 10-digit mobile number.'}), 400

    enquiry_id = generate_booking_id('WEQ')
    notes = message + (f" | Email: {email}" if email else '')
    save_enquiry(enquiry_id=enquiry_id, user_id='91' + phone, patient_name=name, phone='91' + phone,
                 enquiry_type='Website contact form', department='Website', notes=notes or None,
                 source='website')
    notify_staff(title='New website enquiry', message=f"{name} | {phone} | {message[:120]}",
                 category='enquiry', reference_id=enquiry_id, user_id='91' + phone)
    return jsonify({'success': True}), 201
