"""
Front-desk API for the staff panel (/crm).

Everything the reception needs, in plain terms:
  - the day's appointments grouped by hour
  - block an hour or a whole day (doctor busy / on leave), and unblock
  - add a walk-in / phone booking
  - reschedule, mark done / not came, cancel
  - search a patient
  - admission enquiries
"""

import json
import logging
import re
import time
from datetime import datetime

from flask import Blueprint, g, jsonify, request

import schedule
from auth_api import require_auth
from config import get_clinic_config
from database import (
    cancel_appointment,
    get_appointment,
    get_connection,
    get_last_inbound_time,
    save_appointment,
    update_appointment_slot,
)
from handlers.booking_flow import CATALOG, service_catalog
from handlers.common_booking import generate_booking_id

logger = logging.getLogger(__name__)

staff_bp = Blueprint('staff', __name__)

STATUSES = {'confirmed', 'completed', 'no-show', 'cancelled'}
DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _date_arg(value: str = None) -> str:
    value = (value or '').strip() or datetime.now().strftime('%Y-%m-%d')
    if not DATE_RE.match(value):
        raise ValueError('date must be YYYY-MM-DD')
    return value


def _service_of(appt: dict) -> str:
    try:
        svc = json.loads(appt.get('notes') or '{}').get('service')
    except (ValueError, TypeError):
        svc = None
    return svc or appt.get('doctor') or ''


def _department_of(appt: dict) -> str:
    dept = appt.get('department_name') or appt.get('department') or ''
    return dept if dept in schedule.DEPARTMENTS else schedule.OPD


def _phone_display(appt: dict) -> str:
    raw = ''.join(ch for ch in str(appt.get('phone') or appt.get('user_id') or '') if ch.isdigit())
    return raw[-10:] if len(raw) >= 10 else raw


def _appt_out(appt: dict) -> dict:
    dept = _department_of(appt)
    return {
        'booking_id': appt['booking_id'],
        'patient_name': appt.get('patient_name') or '',
        'age': appt.get('age') or '',
        'phone': _phone_display(appt),
        'user_id': appt.get('user_id'),
        'department': dept,
        'department_short': schedule.DEPARTMENT_SHORT.get(dept, dept),
        'service': _service_of(appt),
        'date': appt.get('date'),
        'date_label': schedule.date_label(appt.get('date')),
        'time': appt.get('time'),
        'time_label': schedule.label_for(appt.get('time')),
        'status': appt.get('status') or 'confirmed',
        'source': appt.get('source') or 'whatsapp',
        'created_at': appt.get('created_at'),
    }


def _normalize_phone(phone: str) -> str:
    digits = ''.join(ch for ch in (phone or '') if ch.isdigit())
    if len(digits) == 10:
        digits = '91' + digits
    return digits


def _notify_patient(appt: dict, text: str) -> bool:
    """WhatsApp the patient if they messaged us in the last 24h (otherwise WhatsApp won't deliver)."""
    user_id = appt.get('user_id') or ''
    if not user_id or not user_id.isdigit():
        return False
    last = get_last_inbound_time(user_id, 'whatsapp')
    if not last or time.time() - last > 24 * 3600:
        return False
    try:
        from whatsapp_client import send_text_message
        return bool(send_text_message(user_id, text))
    except Exception as e:  # pragma: no cover - network
        logger.error("Patient notify failed: %s", e)
        return False


def _who() -> str:
    return (getattr(g, 'user', None) or {}).get('username') or 'staff'


# ---------------------------------------------------------------------------
# Setup info for the panel
# ---------------------------------------------------------------------------
@staff_bp.route('/api/desk/config', methods=['GET'])
@require_auth
def desk_config():
    clinic = get_clinic_config()
    return jsonify({
        'departments': [{'key': d, 'short': schedule.DEPARTMENT_SHORT[d]} for d in schedule.DEPARTMENTS],
        'services': service_catalog(),
        'slots': schedule.slot_definitions(clinic),
        'hours': clinic.get('hours'),
        'capacity': {d: schedule.get_slot_capacity(clinic, d) for d in schedule.DEPARTMENTS},
    }), 200


# ---------------------------------------------------------------------------
# Day view
# ---------------------------------------------------------------------------
@staff_bp.route('/api/desk/day', methods=['GET'])
@require_auth
def desk_day():
    try:
        date_str = _date_arg(request.args.get('date'))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400

    clinic = get_clinic_config()
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM appointments WHERE date = ? ORDER BY time, created_at", (date_str,)
        ).fetchall()
    appts = [_appt_out(dict(r)) for r in rows]
    blocks = schedule.get_blocks(date_str)

    slots = []
    slot_times = set()
    for s in schedule.slot_definitions(clinic, date_str):
        slot_times.add(s['time'])
        in_slot = [a for a in appts if a['time'] == s['time']]
        active = [a for a in in_slot if a['status'] != 'cancelled']
        hour_blocks = [b for b in blocks if b.get('time') == s['time']]
        start = datetime.strptime(f"{date_str} {s['time']}", '%Y-%m-%d %I:%M %p')
        slots.append({
            **s,
            'past': start < datetime.now(),
            'booked': {d: sum(1 for a in active if a['department'] == d) for d in schedule.DEPARTMENTS},
            'blocks': hour_blocks,
            'appointments': in_slot,
        })
    # bookings at times that are no longer in the schedule (old data / changed hours)
    other = [a for a in appts if a['time'] not in slot_times]

    active_all = [a for a in appts if a['status'] != 'cancelled']
    return jsonify({
        'date': date_str,
        'label': schedule.date_label(date_str),
        'long_label': datetime.strptime(date_str, '%Y-%m-%d').strftime('%A, %d %B %Y'),
        'closed': schedule.is_closed_day(date_str, clinic),
        'day_blocks': [b for b in blocks if not b.get('time')],
        'slots': slots,
        'other_appointments': other,
        'capacity': {d: schedule.get_slot_capacity(clinic, d) for d in schedule.DEPARTMENTS},
        'counts': {
            'total': len(active_all),
            'waiting': sum(1 for a in active_all if a['status'] == 'confirmed'),
            'done': sum(1 for a in active_all if a['status'] == 'completed'),
            'no_show': sum(1 for a in active_all if a['status'] == 'no-show'),
            'cancelled': sum(1 for a in appts if a['status'] == 'cancelled'),
        },
    }), 200


@staff_bp.route('/api/desk/free-slots', methods=['GET'])
@require_auth
def desk_free_slots():
    try:
        date_str = _date_arg(request.args.get('date'))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    department = request.args.get('department') or schedule.OPD
    exclude = request.args.get('exclude') or None
    slots = schedule.day_slots(date_str, department, exclude)
    return jsonify({
        'date': date_str,
        'closed': schedule.is_closed_day(date_str),
        'slots': [
            {k: s[k] for k in ('time', 'label', 'session', 'left', 'capacity', 'past', 'blocked', 'available')}
            for s in slots
        ],
    }), 200


# ---------------------------------------------------------------------------
# Appointments
# ---------------------------------------------------------------------------
@staff_bp.route('/api/desk/appointments', methods=['POST'])
@require_auth
def desk_create_appointment():
    data = request.get_json(silent=True) or {}
    name = (data.get('patient_name') or '').strip()
    age = str(data.get('age') or '').strip()
    phone = _normalize_phone(data.get('phone'))
    department = data.get('department') or schedule.OPD
    service = (data.get('service') or '').strip()
    date_str = (data.get('date') or '').strip()
    time_str = (data.get('time') or '').strip()
    force = bool(data.get('force'))

    if len(name) < 2:
        return jsonify({'error': 'Enter the patient name'}), 400
    if len(phone) < 12:
        return jsonify({'error': 'Enter a 10-digit mobile number'}), 400
    if department not in schedule.DEPARTMENTS:
        return jsonify({'error': 'Choose a service'}), 400
    if not DATE_RE.match(date_str) or time_str not in {s['time'] for s in schedule.slot_definitions(date_str=date_str)}:
        return jsonify({'error': 'Choose a date and time'}), 400
    if not force and not schedule.is_slot_free(date_str, time_str, department):
        return jsonify({'error': 'slot_full', 'message': 'This hour is full or blocked. Add anyway?'}), 409

    booking_id = generate_booking_id(CATALOG[department]['prefix'])
    ok = save_appointment(
        booking_id=booking_id, user_id=phone, patient_name=name, department=department,
        department_name=department, doctor=service, date=date_str, time_slot=time_str,
        service_type=f"{CATALOG[department]['prefix'].lower()}_staff", phone=phone, source='staff',
        notes=json.dumps({'service': service, 'added_by': _who()}, ensure_ascii=True), age=age or None,
    )
    if not ok:
        return jsonify({'error': 'Could not save'}), 500
    logger.info("Staff %s added booking %s", _who(), booking_id)
    return jsonify({'success': True, 'appointment': _appt_out(get_appointment(booking_id))}), 201


@staff_bp.route('/api/desk/appointments/<booking_id>/reschedule', methods=['POST'])
@require_auth
def desk_reschedule(booking_id):
    appt = get_appointment(booking_id)
    if not appt:
        return jsonify({'error': 'Appointment not found'}), 404
    data = request.get_json(silent=True) or {}
    date_str = (data.get('date') or '').strip()
    time_str = (data.get('time') or '').strip()
    if not DATE_RE.match(date_str) or time_str not in {s['time'] for s in schedule.slot_definitions(date_str=date_str)}:
        return jsonify({'error': 'Choose a date and time'}), 400
    dept = _department_of(appt)
    if not data.get('force') and not schedule.is_slot_free(date_str, time_str, dept, booking_id):
        return jsonify({'error': 'slot_full', 'message': 'This hour is full or blocked. Move anyway?'}), 409

    update_appointment_slot(booking_id, date_str, time_str)
    if appt.get('status') != 'confirmed':  # "Book again" for a cancelled / not-came appointment
        with get_connection() as conn:
            conn.execute("UPDATE appointments SET status = 'confirmed', updated_at = ? WHERE booking_id = ?",
                         (time.time(), booking_id))
            conn.commit()
    notified = _notify_patient(appt, (
        f"🔁 Your appointment at Sudha Hospital has been moved.\n\n"
        f"👤 {appt.get('patient_name')}\n"
        f"📅 {schedule.date_label(date_str)} ({datetime.strptime(date_str, '%Y-%m-%d').strftime('%d %b %Y')})\n"
        f"⏰ {schedule.label_for(time_str)}\n"
        f"🆔 {booking_id}\n\n"
        f"Reply *my appointments* to change or cancel."
    ))
    logger.info("Staff %s rescheduled %s", _who(), booking_id)
    return jsonify({'success': True, 'notified': notified, 'appointment': _appt_out(get_appointment(booking_id))}), 200


@staff_bp.route('/api/desk/appointments/<booking_id>/status', methods=['POST'])
@require_auth
def desk_status(booking_id):
    appt = get_appointment(booking_id)
    if not appt:
        return jsonify({'error': 'Appointment not found'}), 404
    status = ((request.get_json(silent=True) or {}).get('status') or '').strip().lower()
    if status not in STATUSES:
        return jsonify({'error': 'Invalid status'}), 400

    notified = False
    if status == 'cancelled':
        cancel_appointment(booking_id, cancelled_by=_who(), cancel_reason='Cancelled by hospital')
        notified = _notify_patient(appt, (
            f"❌ Your appointment on {schedule.date_label(appt.get('date'))} "
            f"{schedule.label_for(appt.get('time'))} at Sudha Hospital has been cancelled.\n\n"
            f"Reply *hi* to book a new time, or call reception."
        ))
    else:
        with get_connection() as conn:
            conn.execute('UPDATE appointments SET status = ?, updated_at = ? WHERE booking_id = ?',
                         (status, time.time(), booking_id))
            conn.commit()
    return jsonify({'success': True, 'notified': notified, 'appointment': _appt_out(get_appointment(booking_id))}), 200


@staff_bp.route('/api/desk/search', methods=['GET'])
@require_auth
def desk_search():
    q = (request.args.get('q') or '').strip()
    if len(q) < 2:
        return jsonify({'results': []}), 200
    like = f'%{q}%'
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT * FROM appointments
               WHERE patient_name LIKE ? OR phone LIKE ? OR user_id LIKE ? OR booking_id LIKE ?
               ORDER BY date DESC, time DESC LIMIT 30""",
            (like, like, like, like),
        ).fetchall()
    return jsonify({'results': [_appt_out(dict(r)) for r in rows]}), 200


# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------
@staff_bp.route('/api/desk/blocks', methods=['POST'])
@require_auth
def desk_add_block():
    data = request.get_json(silent=True) or {}
    date_str = (data.get('date') or '').strip()
    time_str = (data.get('time') or '').strip() or None
    department = (data.get('department') or '').strip() or None
    try:
        block_id = schedule.add_block(date_str, time_str, department, data.get('reason'), _who())
    except ValueError as e:
        return jsonify({'error': str(e)}), 400

    # Bookings already in the blocked time — staff should move or call these patients
    with get_connection() as conn:
        sql = "SELECT * FROM appointments WHERE date = ? AND status = 'confirmed'"
        params = [date_str]
        if time_str:
            sql += " AND time = ?"
            params.append(time_str)
        if department:
            sql += " AND (department_name = ? OR department = ?)"
            params += [department, department]
        affected = [_appt_out(dict(r)) for r in conn.execute(sql, params).fetchall()]
    logger.info("Staff %s blocked %s %s %s", _who(), date_str, time_str or 'whole day', department or 'all')
    return jsonify({'success': True, 'id': block_id, 'affected': affected}), 201


@staff_bp.route('/api/desk/blocks/<int:block_id>', methods=['DELETE'])
@require_auth
def desk_remove_block(block_id):
    if not schedule.remove_block(block_id):
        return jsonify({'error': 'Block not found'}), 404
    return jsonify({'success': True}), 200


# ---------------------------------------------------------------------------
# Counts for the tab badges
# ---------------------------------------------------------------------------
@staff_bp.route('/api/desk/summary', methods=['GET'])
@require_auth
def desk_summary():
    today = datetime.now().strftime('%Y-%m-%d')
    with get_connection() as conn:
        today_n = conn.execute(
            "SELECT COUNT(*) FROM appointments WHERE date = ? AND status = 'confirmed'", (today,)
        ).fetchone()[0]
        new_enq = conn.execute(
            "SELECT COUNT(*) FROM enquiries WHERE COALESCE(status, 'open') IN ('open', 'new')"
        ).fetchone()[0]
        latest = conn.execute("SELECT MAX(created_at) FROM appointments").fetchone()[0]
    return jsonify({'today_waiting': today_n, 'new_enquiries': new_enq, 'latest_booking_at': latest}), 200
