"""
Authentication API for CRM Dashboard.
Handles login (with brute-force protection), logout, session validation,
password changes and staff-user management.
"""

import logging
import threading
import time
from functools import wraps

from flask import Blueprint, g, jsonify, request

from database import (
    clear_crm_session,
    create_crm_session,
    create_crm_user,
    get_connection,
    get_crm_session,
    set_crm_password,
    verify_crm_login,
)

logger = logging.getLogger(__name__)

auth_bp = Blueprint('auth', __name__)

# Known-weak passwords that must be changed after login
DEFAULT_PASSWORDS = {'sudha123', 'admin', 'password', '12345678'}
MIN_PASSWORD_LENGTH = 8

# ---------------------------------------------------------------------------
# Login rate limiting (in-memory; the app runs as a single gunicorn worker)
# ---------------------------------------------------------------------------
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_WINDOW_SECONDS = 15 * 60

_failed_attempts = {}  # key -> list of failure timestamps
_failed_lock = threading.Lock()


def _attempt_keys(username: str) -> list:
    ip = request.remote_addr or 'unknown'
    return [f"ip:{ip}", f"user:{(username or '').strip().lower()}"]


def _recent(key: str, now: float) -> list:
    stamps = [t for t in _failed_attempts.get(key, []) if now - t < LOCKOUT_WINDOW_SECONDS]
    if stamps:
        _failed_attempts[key] = stamps
    else:
        _failed_attempts.pop(key, None)
    return stamps


def _is_locked_out(username: str) -> int:
    """Return seconds until unlock (0 if not locked)."""
    now = time.time()
    with _failed_lock:
        for key in _attempt_keys(username):
            stamps = _recent(key, now)
            if len(stamps) >= MAX_FAILED_ATTEMPTS:
                return int(LOCKOUT_WINDOW_SECONDS - (now - stamps[0])) + 1
    return 0


def _record_failure(username: str):
    now = time.time()
    with _failed_lock:
        for key in _attempt_keys(username):
            _failed_attempts.setdefault(key, []).append(now)


def _clear_failures(username: str):
    with _failed_lock:
        for key in _attempt_keys(username):
            _failed_attempts.pop(key, None)


def reset_rate_limits():
    """Used by tests."""
    with _failed_lock:
        _failed_attempts.clear()


# ---------------------------------------------------------------------------
# Auth decorators
# ---------------------------------------------------------------------------
def _session_from_request():
    auth_header = request.headers.get('Authorization', '')
    if not auth_header.startswith('Bearer '):
        return None
    token = auth_header.split(' ', 1)[1].strip()
    return get_crm_session(token) if token else None


def require_auth(f):
    """Protect a route: requires a valid CRM session token."""
    @wraps(f)
    def decorated(*args, **kwargs):
        session = _session_from_request()
        if not session:
            return jsonify({'error': 'Unauthorized', 'message': 'Session expired or invalid'}), 401
        g.user = session
        return f(*args, **kwargs)
    return decorated


def require_admin(f):
    """Protect a route: requires a CRM session with role=admin."""
    @wraps(f)
    @require_auth
    def decorated(*args, **kwargs):
        if g.user.get('role') != 'admin':
            return jsonify({'error': 'Forbidden', 'message': 'Admin access required'}), 403
        return f(*args, **kwargs)
    return decorated


def _password_problem(password: str) -> str:
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return f'Password must be at least {MIN_PASSWORD_LENGTH} characters'
    if password.lower() in DEFAULT_PASSWORDS:
        return 'That password is too common. Choose a different one.'
    return ''


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@auth_bp.route('/api/auth/login', methods=['POST'])
def login():
    """Authenticate user and create session."""
    try:
        data = request.get_json(silent=True) or {}
        username = (data.get('username') or '').strip()
        password = data.get('password') or ''

        if not username or not password:
            return jsonify({'error': 'Username and password required'}), 400

        wait = _is_locked_out(username)
        if wait:
            logger.warning("CRM login locked out for user=%s ip=%s", username, request.remote_addr)
            return jsonify({
                'error': f'Too many failed attempts. Try again in {max(1, wait // 60)} minute(s).'
            }), 429

        user = verify_crm_login(username, password)
        if not user:
            _record_failure(username)
            logger.warning("CRM login failed for user=%s ip=%s", username, request.remote_addr)
            return jsonify({'error': 'Invalid username or password'}), 401

        _clear_failures(username)
        token = create_crm_session(user['id'])
        if not token:
            return jsonify({'error': 'Failed to create session'}), 500

        return jsonify({
            'success': True,
            'token': token,
            'user': user,
            'password_change_required': bool(_password_problem(password)),
        }), 200
    except Exception as e:
        logger.error(f"Login error: {e}")
        return jsonify({'error': 'Authentication failed'}), 500


@auth_bp.route('/api/auth/logout', methods=['POST'])
def logout():
    """Clear session token."""
    auth_header = request.headers.get('Authorization', '')
    if auth_header.startswith('Bearer '):
        clear_crm_session(auth_header.split(' ', 1)[1].strip())
    return jsonify({'success': True}), 200


@auth_bp.route('/api/auth/me', methods=['GET'])
@require_auth
def get_me():
    """Check if session is valid and return user info."""
    return jsonify({
        'id': g.user['user_id'],
        'username': g.user['username'],
        'full_name': g.user['full_name'],
        'role': g.user['role'],
        'expires_at': g.user.get('expires_at'),
    }), 200


@auth_bp.route('/api/auth/change-password', methods=['POST'])
@require_auth
def change_password():
    """Change the logged-in user's password. All their sessions are ended."""
    data = request.get_json(silent=True) or {}
    current = data.get('current_password') or ''
    new = data.get('new_password') or ''

    if not verify_crm_login(g.user['username'], current):
        return jsonify({'error': 'Current password is incorrect'}), 400
    problem = _password_problem(new)
    if problem:
        return jsonify({'error': problem}), 400
    if new == current:
        return jsonify({'error': 'New password must be different'}), 400
    if not set_crm_password(g.user['username'], new):
        return jsonify({'error': 'Could not change password'}), 500

    logger.info("CRM password changed for user=%s", g.user['username'])
    return jsonify({'success': True, 'message': 'Password changed. Please log in again.'}), 200


@auth_bp.route('/api/auth/users', methods=['GET'])
@require_admin
def list_users():
    with get_connection() as conn:
        rows = conn.execute(
            'SELECT id, username, full_name, role, created_at, last_login FROM crm_users ORDER BY username'
        ).fetchall()
    return jsonify({'users': [dict(r) for r in rows]}), 200


@auth_bp.route('/api/auth/users', methods=['POST'])
@require_admin
def add_user():
    data = request.get_json(silent=True) or {}
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    role = data.get('role') or 'staff'

    if not username or len(username) > 50:
        return jsonify({'error': 'Username required (max 50 characters)'}), 400
    if role not in ('staff', 'admin'):
        return jsonify({'error': 'Role must be staff or admin'}), 400
    problem = _password_problem(password)
    if problem:
        return jsonify({'error': problem}), 400
    if not create_crm_user(username, password, (data.get('full_name') or '').strip() or None, role):
        return jsonify({'error': 'Username already exists'}), 409

    logger.info("CRM user created: %s (%s) by %s", username, role, g.user['username'])
    return jsonify({'success': True}), 201


@auth_bp.route('/api/auth/users/<username>/password', methods=['PUT'])
@require_admin
def admin_reset_password(username):
    data = request.get_json(silent=True) or {}
    password = data.get('password') or ''
    problem = _password_problem(password)
    if problem:
        return jsonify({'error': problem}), 400
    if not set_crm_password(username, password):
        return jsonify({'error': 'User not found'}), 404
    logger.info("CRM password reset for %s by %s", username, g.user['username'])
    return jsonify({'success': True}), 200
