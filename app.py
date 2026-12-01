"""

Main Flask Application

WhatsApp Cloud API Webhook Handler



Production-ready with:

- Proper error handling

- Request validation

- Logging

- Health checks


"""



import os

import json

import logging

import time

import hmac
import threading

import hashlib

import requests

from flask import Flask, request, jsonify

from flask_cors import CORS

from dotenv import load_dotenv



# Load environment variables FIRST (before other imports that use env vars)

load_dotenv()



# =============================================================================

# IMPORTS - Using new state machine based router

# =============================================================================

# Routing is state-based: (current_state + message) -> handler.

# =============================================================================

from message_router import route_message

from whatsapp_client import send_text_message, mark_as_read, send_interactive_buttons

from dashboard_api import dashboard_bp

from auth_api import auth_bp

from staff_api import staff_bp

from website_api import website_bp

from database import (
    init_database, create_crm_user, count_crm_users, crm_user_has_password,
    is_patient_automation_paused,
)
from concurrent.futures import ThreadPoolExecutor
from werkzeug.middleware.proxy_fix import ProxyFix



# Configure logging

logging.basicConfig(

    level=logging.INFO,

    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',

    handlers=[

        logging.StreamHandler(),

        logging.FileHandler('app.log', encoding='utf-8')

    ]

)

logger = logging.getLogger(__name__)






# Dedupe: skip same message id (mid) processed recently to avoid echo/retry loops (Instagram/Page)

_MAX_RECENT_MIDS = 500

_recent_mids_instagram = set()

_recent_mids_page = set()



def _dedupe_mid(platform: str, mid: str) -> bool:

    """Return True if already seen (skip). Else add and return False (process)."""

    if not mid:

        return False

    s = _recent_mids_page if platform == 'page' else _recent_mids_instagram

    if mid in s:

        return True

    s.add(mid)

    if len(s) > _MAX_RECENT_MIDS:

        # Drop oldest half (set has no order; we just shrink)

        for _ in range(_MAX_RECENT_MIDS // 2):

            s.pop()

    return False



# Initialize Flask app

def _is_automation_paused_for_sender(external_id: str, platform: str) -> bool:

    """Return True if automation is paused for this sender on given platform."""

    try:

        return bool(is_patient_automation_paused(external_id, platform))

    except Exception as e:

        logger.error("Automation pause check failed for %s (%s): %s", external_id, platform, e)

        return False


# ---------------------------------------------------------------------------
# Webhook security + background processing
# ---------------------------------------------------------------------------
_WEBHOOK_EXECUTOR = ThreadPoolExecutor(
    max_workers=int(os.getenv('WEBHOOK_WORKERS', '4')), thread_name_prefix='webhook'
)


def _meta_app_secrets() -> list:
    """App secrets Meta signs webhooks with (comma-separated allowed: WhatsApp/FB app, Instagram app)."""
    raw = ','.join(filter(None, [os.getenv('META_APP_SECRET', ''), os.getenv('INSTAGRAM_APP_SECRET', '')]))
    return [x.strip() for x in raw.split(',') if x.strip()]


def _verify_meta_signature(raw_body: bytes, header: str) -> bool:
    """Check Meta's X-Hub-Signature-256 header. Skipped only when no secret is configured."""
    secrets_list = _meta_app_secrets()
    if not secrets_list:
        return True  # warned at startup
    if not header or not header.startswith('sha256='):
        return False
    received = header[len('sha256='):].strip()
    for secret in secrets_list:
        expected = hmac.new(secret.encode('utf-8'), raw_body, hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected, received):
            return True
    return False


if not _meta_app_secrets():
    logger.warning(
        "SECURITY: META_APP_SECRET is not set - webhook signatures are NOT checked. "
        "Set it in .env (Meta App Dashboard > App settings > Basic > App secret)."
    )


app = Flask(__name__)

# Behind nginx: trust one proxy hop for the real client IP (used by login rate limiting)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

_CORS_ORIGINS = [o.strip() for o in os.getenv(
    'CORS_ORIGINS', 'https://chat.sudhahospitalkphb.com,http://localhost:5173'
).split(',') if o.strip()]
# The public website (booking / contact forms) may call /api/public/* only.
_WEBSITE_ORIGINS = [o.strip() for o in os.getenv(
    'WEBSITE_ORIGINS', 'https://sudhahospitalkphb.com,https://www.sudhahospitalkphb.com,http://localhost:3000'
).split(',') if o.strip()]
CORS(app, resources={
    r"/api/public/*": {"origins": _WEBSITE_ORIGINS},
    r"/api/*": {"origins": _CORS_ORIGINS, "supports_credentials": True},
})



def _bootstrap_crm_admin():
    """Create the first admin from CRM_ADMIN_PASSWORD (never from a hard-coded password)."""
    admin_password = os.getenv('CRM_ADMIN_PASSWORD', '').strip()
    if admin_password:
        if create_crm_user('admin', admin_password, 'Administrator', 'admin'):
            logger.info("CRM: created 'admin' user from CRM_ADMIN_PASSWORD")
    elif count_crm_users() == 0:
        logger.error("CRM: no users exist. Set CRM_ADMIN_PASSWORD in .env or run: python manage_users.py create admin --role admin")
    if crm_user_has_password('admin', 'sudha123'):
        logger.warning("SECURITY: CRM user 'admin' still uses the old default password. Change it now "
                       "(dashboard > Change password, or: python manage_users.py set-password admin)")


# Initialize database

init_database()

_bootstrap_crm_admin()



# Register Dashboard & Auth APIs

app.register_blueprint(dashboard_bp)

app.register_blueprint(auth_bp)

app.register_blueprint(staff_bp)

app.register_blueprint(website_bp)





@app.route('/health', methods=['GET'])

def health_check():

    """Health check endpoint for monitoring."""

    return jsonify({

        'status': 'healthy',

        'service': 'whatsapp-clinic-bot'

    }), 200


# Serve built CRM dashboard (dashboard/dist) at /crm
_DASHBOARD_DIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dashboard', 'dist')


@app.route('/crm', defaults={'path': ''})
@app.route('/crm/', defaults={'path': ''})
@app.route('/crm/<path:path>')
def serve_crm_dashboard(path: str):
    from flask import send_from_directory

    if not os.path.isdir(_DASHBOARD_DIST):
        return jsonify({
            'error': 'Dashboard not built',
            'hint': 'cd dashboard && npm install && npm run build'
        }), 404

    target = path or 'index.html'
    full = os.path.join(_DASHBOARD_DIST, target)
    if path and os.path.isfile(full):
        return send_from_directory(_DASHBOARD_DIST, path)
    return send_from_directory(_DASHBOARD_DIST, 'index.html')





@app.route('/webhook', methods=['GET', 'POST'])
def webhook():
    """
    Single webhook endpoint for Meta (WhatsApp + Instagram + Messenger).
    GET = verification. POST = events: signature is checked, then the event is
    processed in a background thread so Meta gets its 200 OK immediately.
    """
    # ---------- GET: Verification ----------
    if request.method == 'GET':
        mode = request.args.get('hub.mode')
        token = request.args.get('hub.verify_token')
        challenge = request.args.get('hub.challenge')
        verify_token = os.getenv('WEBHOOK_VERIFY_TOKEN')

        if not verify_token:
            logger.error("[WEBHOOK] WEBHOOK_VERIFY_TOKEN not configured")
            return 'Server configuration error', 500

        if mode == 'subscribe' and token and hmac.compare_digest(token, verify_token):
            logger.info("[WEBHOOK] Verified")
            return challenge, 200
        logger.warning("[WEBHOOK] Verification failed (mode=%s)", mode)
        return 'Forbidden', 403

    # ---------- POST: Events ----------
    raw_body = request.get_data() or b''

    if not _verify_meta_signature(raw_body, request.headers.get('X-Hub-Signature-256', '')):
        logger.warning("[WEBHOOK] Rejected POST with missing/invalid X-Hub-Signature-256 from %s", request.remote_addr)
        return 'Invalid signature', 403

    try:
        data = json.loads(raw_body) if raw_body.strip() else None
    except Exception as parse_err:
        logger.warning("[WEBHOOK] JSON parse failed: %s", parse_err)
        return jsonify({'status': 'ok'}), 200

    if not isinstance(data, dict):
        return jsonify({'status': 'ok'}), 200

    obj = str(data.get('object', '') or '').strip().lower()
    logger.info("[WEBHOOK] POST object=%s entries=%d (%d bytes)", obj or '-', len(data.get('entry', []) or []), len(raw_body))

    if os.getenv('WEBHOOK_SYNC', 'false').lower() == 'true' or app.testing:
        _dispatch_webhook(obj, data)
    else:
        _WEBHOOK_EXECUTOR.submit(_dispatch_webhook, obj, data)

    return jsonify({'status': 'ok'}), 200


def _dispatch_webhook(obj: str, data: dict):
    """Route a parsed webhook payload to the right channel handler. Never raises."""
    try:
        if obj == 'whatsapp_business_account':
            _handle_whatsapp(data)
        elif obj == 'instagram':
            handle_instagram_login(data)
        elif obj == 'page':
            handle_facebook(data)
        else:
            logger.info("[WEBHOOK] No handler for object '%s'", obj)
    except Exception as e:
        logger.error("Webhook processing error: %s", str(e), exc_info=True)





# Guard against duplicate webhook deliveries (Meta retries / double Flask workers)
_PROCESSED_MESSAGE_IDS = {}
_PROCESSED_TTL_SECONDS = 600
_PROCESSED_LOCK = threading.Lock()


def _is_duplicate_webhook_message(message_id: str) -> bool:
    """True if this WhatsApp wamid was already handled (or is being handled now).

    Otherwise claims the id atomically, so two background threads never
    process the same retry of a message.
    """
    if not message_id:
        return False
    now = time.time()
    with _PROCESSED_LOCK:
        expired = [mid for mid, ts in _PROCESSED_MESSAGE_IDS.items() if now - ts > _PROCESSED_TTL_SECONDS]
        for mid in expired:
            _PROCESSED_MESSAGE_IDS.pop(mid, None)
        if message_id in _PROCESSED_MESSAGE_IDS:
            return True
        _PROCESSED_MESSAGE_IDS[message_id] = now  # claim
    try:
        from database import was_webhook_message_processed
        if was_webhook_message_processed(message_id):
            return True
    except Exception as e:
        logger.debug("DB message dedupe check failed: %s", e)
    return False


def _mark_webhook_message_done(message_id: str):
    if not message_id:
        return
    _PROCESSED_MESSAGE_IDS[message_id] = time.time()
    try:
        from database import mark_webhook_message_processed
        mark_webhook_message_processed(message_id)
    except Exception as e:
        logger.debug("DB message dedupe mark failed: %s", e)


def _handle_whatsapp(data: dict):

    """WhatsApp: entry[].changes[].value.messages[] - existing flow."""

    for entry in data.get('entry', []):

        for change in entry.get('changes', []):

            value = change.get('value', {}) or {}

            if 'statuses' in value:

                continue

            messages = value.get('messages', [])

            metadata = value.get('metadata', {})

            for message in messages:

                try:
                    mid = message.get('id')
                    if _is_duplicate_webhook_message(mid):
                        logger.info("Skipping duplicate WhatsApp message id=%s", (mid or '')[:40])
                        continue

                    _process_message(message, metadata)
                    _mark_webhook_message_done(mid)

                except Exception as e:

                    logger.error("Error processing WhatsApp message: %s", str(e), exc_info=True)





def handle_instagram_login(data: dict):

    """Instagram Login API: object=instagram, entry[].messaging[], sender.id = IG Scoped ID, message.text. Same flow as WhatsApp."""

    entries = data.get('entry', [])

    logger.info("INSTAGRAM HANDLER: entry_count=%s", len(entries))

    for i, entry in enumerate(entries):

        messaging = entry.get('messaging', [])

        logger.info("  entry[%s] id=%s messaging_count=%s", i, entry.get('id', '?'), len(messaging))

        if not messaging:

            logger.warning("  INSTAGRAM: no messaging events in this entry. In Meta Dashboard: App > Instagram > Webhook > Subscribe to 'messages'?")

        entry_id = str(entry.get('id', '') or '')

        for ev in messaging:

            try:

                # Only process message events; skip read receipts, delivery, reaction, etc.

                if 'message' not in ev:

                    logger.info("INSTAGRAM: skipping non-message event (read/delivery/reaction)")

                    continue

                message = ev.get('message', {}) or {}

                sender = ev.get('sender', {}) or {}

                sender_id = str(sender.get('id', ''))

                # Skip echo: our own sent message (is_echo true, or sender = our account = entry id)

                is_echo = message.get('is_echo')

                if is_echo in (True, 'true', '1') or (isinstance(is_echo, str) and is_echo.lower() == 'true'):

                    logger.info("INSTAGRAM: skipping echo (is_echo=true)")

                    continue

                if entry_id and sender_id == entry_id:

                    logger.info("INSTAGRAM: skipping echo (sender is us, entry id=%s)", entry_id[:8] + '****' if len(entry_id) > 8 else entry_id)

                    continue

                text = message.get('text', '')

                if isinstance(text, dict):

                    text = text.get('text', '') or ''

                text = (text or '').strip()

                quick_reply = message.get('quick_reply') or {}

                payload = quick_reply.get('payload') if isinstance(quick_reply, dict) else None

                is_button_click = bool(payload)

                if is_button_click:

                    message_for_route = str(payload).strip()

                else:

                    message_for_route = text

                if not sender_id:

                    continue

                mid = message.get('mid') or ''

                if _dedupe_mid('instagram', mid):

                    logger.info("INSTAGRAM: skipping duplicate mid=%s", (str(mid)[:20] + '..') if len(str(mid)) > 20 else mid)

                    continue

                masked = sender_id[:8] + '****' if len(sender_id) > 8 else '****'

                logger.info("Message from %s (%d chars)", masked, len(message_for_route or ''))

                from crm_handler import process_crm_message

                process_crm_message(sender_id, 'instagram', message_for_route or '[non-text]', direction='inbound')

                if _is_automation_paused_for_sender(sender_id, 'instagram'):

                    logger.info("INSTAGRAM: automation paused for sender %s****, skipping bot reply", sender_id[:8])

                    continue

                session_user_id = f"instagram_{sender_id}"

                response = route_message(user_id=session_user_id, message=message_for_route, clinic_id=None, platform='instagram', is_button_click=is_button_click)

                if response:

                    success = _send_instagram_response(sender_id, response)

                    if success:

                        from crm_handler import log_interaction, get_patient

                        patient = get_patient(sender_id, 'instagram')

                        if patient:

                            log_interaction(patient['id'], 'outbound', 'instagram', _format_message_for_crm(response), user_id=sender_id)

            except Exception as e:

                logger.error("Instagram message error: %s", str(e), exc_info=True)





def handle_facebook(data: dict):

    """Facebook Messenger (object=page): entry[].messaging[], sender.id, message.text. Same flow and logs as Instagram."""

    entries = data.get('entry', [])

    page_token_ok = bool(os.getenv('FACEBOOK_PAGE_ACCESS_TOKEN', '').strip())

    logger.info("MESSENGER HANDLER: object=page, entry_count=%s, FACEBOOK_PAGE_ACCESS_TOKEN=%s", len(entries), "set" if page_token_ok else "MISSING")

    for i, entry in enumerate(entries):

        messaging = entry.get('messaging', [])

        entry_id = str(entry.get('id', '') or '')

        logger.info("  entry[%s] id=%s messaging_count=%s", i, entry_id or '?', len(messaging))

        if not messaging:

            logger.warning("  MESSENGER: no messaging events in this entry. In Meta Dashboard: Messenger > Webhooks > Subscribe Page to 'messages'?")

        for ev in messaging:

            try:

                if 'message' not in ev:

                    ev_keys = list(ev.keys())

                    logger.info(

                        "MESSENGER: non-message event (affiliation/optin/read/delivery). ev keys=%s. "

                        "Messages test in Meta often does NOT send a webhook POST; send a real user message to your Page to see message logs.",

                        ev_keys

                    )

                    continue

                message = ev.get('message', {}) or {}

                sender = ev.get('sender', {}) or {}

                sender_id = str(sender.get('id', ''))

                is_echo = message.get('is_echo')

                if is_echo in (True, 'true', '1') or (isinstance(is_echo, str) and is_echo.lower() == 'true'):

                    logger.info("MESSENGER: skipping echo (is_echo=true)")

                    continue

                if entry_id and sender_id == entry_id:

                    logger.info("MESSENGER: skipping echo (sender is us, entry id=%s)", entry_id[:8] + '****' if len(entry_id) > 8 else entry_id)

                    continue

                is_instagram = (ev.get('messaging_product') or '').lower() == 'instagram'

                text = message.get('text', '')

                if isinstance(text, dict):

                    text = text.get('text', '') or ''

                text = (text or '').strip()

                quick_reply = message.get('quick_reply') or {}

                payload = quick_reply.get('payload') if isinstance(quick_reply, dict) else None

                is_button_click = bool(payload)

                message_for_route = str(payload).strip() if is_button_click else text



                if not sender_id:

                    logger.warning("MESSENGER: message missing sender.id")

                    continue

                mid = message.get('mid') or ''

                if _dedupe_mid('page', mid):

                    logger.info("MESSENGER: skipping duplicate mid=%s", (str(mid)[:20] + '..') if len(str(mid)) > 20 else mid)

                    continue

                masked = sender_id[:8] + '****' if len(sender_id) > 8 else '****'

                platform = 'instagram' if is_instagram else 'facebook'

                logger.info("Message from %s (%s, %d chars)", masked, platform, len(message_for_route or ''))



                from crm_handler import process_crm_message

                process_crm_message(sender_id, platform, message_for_route or '[non-text]', direction='inbound')

                if _is_automation_paused_for_sender(sender_id, platform):

                    logger.info("MESSENGER: automation paused for sender %s**** (%s), skipping bot reply", sender_id[:8], platform)

                    continue



                session_user_id = "%s_%s" % (platform, sender_id)

                response = route_message(user_id=session_user_id, message=message_for_route, clinic_id=None, platform=platform, is_button_click=is_button_click)

                success = False

                if response:

                    success = _send_platform_response(platform, sender_id, response)

                if success:

                    from crm_handler import log_interaction, get_patient

                    patient = get_patient(sender_id, platform)

                    if patient:

                        log_interaction(patient['id'], 'outbound', platform, _format_message_for_crm(response), user_id=sender_id)

            except Exception as e:

                logger.error("MESSENGER message error: %s", str(e), exc_info=True)





def _format_message_for_crm(response) -> str:

    """Format bot response for CRM display: readable text + option labels (no raw JSON). Newlines rendered properly."""

    if response is None:

        return ""

    if isinstance(response, str):

        raw = response[:1000]

        # If stored string looks like a dict, extract text only (legacy)

        if raw.strip().startswith('{') and "'text'" in raw:

            try:

                import ast

                d = ast.literal_eval(raw[:2000])

                if isinstance(d, dict) and d.get('text'):

                    raw = d.get('text', '')

            except Exception:

                pass

        return _normalize_newlines(raw)

    text = (response.get('text') or '').strip()

    text = _normalize_newlines(text)  # literal \n -> real newline

    parts = [text] if text else []

    buttons = response.get('buttons', [])

    list_data = response.get('list', {})

    if buttons:

        labels = [b.get('title') or b.get('id') or '' for b in buttons[:10] if b.get('title') or b.get('id')]

        if labels:

            parts.append("Options: " + ", ".join(labels))

    elif list_data:

        for sec in (list_data.get('sections') or [])[:2]:

            for row in (sec.get('rows') or [])[:8]:

                parts.append("ΓÇó " + (row.get('title') or row.get('id') or ''))

    return "\n".join(parts).strip() or "Message sent"[:1000]





def _normalize_newlines(s: str) -> str:

    """Replace literal backslash-n with real newlines for CRM display."""

    if not s or not isinstance(s, str):

        return s or ""

    return s.replace("\\n", "\n")





def _flatten_response(response) -> str:

    """Turn router response (str or dict with text/buttons/list) into plain text. Same as WhatsApp helper."""

    if response is None:

        return ""

    if isinstance(response, str):

        return response

    msg_text = response.get('text', '')

    buttons = response.get('buttons', [])

    list_data = response.get('list')

    if list_data:

        for sec in (list_data.get('sections') or []):

            for row in (sec.get('rows') or [])[:10]:

                msg_text += "\nΓÇó " + (row.get('title') or row.get('id', ''))

    elif buttons:

        for i, btn in enumerate(buttons[:10], 1):

            msg_text += "\n%s. %s" % (i, btn.get('title') or btn.get('id', ''))

    return msg_text or "Please choose an option from the menu."





def _response_to_quick_replies(response) -> list:

    """Build Instagram/Facebook quick_replies from response 'buttons' or 'list' (sections/rows). Max 13, title 20 chars."""

    if not isinstance(response, dict):

        return []

    qr_list = []

    buttons = response.get('buttons', [])

    list_data = response.get('list', {})

    if buttons:

        for btn in buttons[:13]:

            title = (btn.get('title') or btn.get('id') or '')[:20]

            payload = str(btn.get('id') or title)

            if title and payload:

                qr_list.append({'content_type': 'text', 'title': title, 'payload': payload})

    elif list_data:

        for sec in (list_data.get('sections') or [])[:3]:

            for row in (sec.get('rows') or [])[:13]:

                if len(qr_list) >= 13:

                    break

                title = (row.get('title') or row.get('id') or '')[:20]

                payload = str(row.get('id') or title)

                if title and payload:

                    qr_list.append({'content_type': 'text', 'title': title, 'payload': payload})

            if len(qr_list) >= 13:

                break

    return qr_list[:13]





def _send_instagram_response(recipient_id: str, response) -> bool:

    """Send router response to Instagram: text + quick_replies from buttons OR list (dates, times, etc.)."""

    if response is None:

        return False

    text = response.get('text', '') if isinstance(response, dict) else str(response)

    qr_list = _response_to_quick_replies(response)

    if qr_list:

        return send_message_instagram_quick_replies(recipient_id, text or "Choose an option:", qr_list)

    return send_message_instagram(recipient_id, _flatten_response(response))





def _send_platform_response(platform: str, recipient_id: str, response) -> bool:

    """Send router response to Facebook or Instagram (Page): text + quick_replies from buttons OR list."""

    if response is None:

        return False

    text = response.get('text', '') if isinstance(response, dict) else str(response)

    qr_list = _response_to_quick_replies(response)

    if qr_list:

        if platform == 'instagram':

            return send_message_instagram_quick_replies(recipient_id, text or "Choose an option:", qr_list)

        return send_message_facebook_quick_replies(recipient_id, text or "Choose an option:", qr_list)

    return send_message(platform, recipient_id, _flatten_response(response))





def send_message(platform: str, recipient_id: str, text: str) -> bool:

    """Reusable send helper: routes to Instagram (graph.instagram.com, USER token) or Facebook (graph.facebook.com, PAGE token)."""

    if platform == 'instagram':

        return send_message_instagram(recipient_id, text)

    if platform == 'facebook':

        return send_message_facebook(recipient_id, text)

    logger.error("Unknown platform: %s", platform)

    return False





def send_message_instagram(recipient_id: str, text: str) -> bool:

    """POST graph.instagram.com/v24.0/me/messages, Bearer INSTAGRAM_USER_ACCESS_TOKEN (user token only, no Page token)."""

    token = os.getenv('INSTAGRAM_USER_ACCESS_TOKEN', '').strip()

    if not token:

        logger.error("Instagram credentials not configured (INSTAGRAM_USER_ACCESS_TOKEN)")

        return False

    url = "https://graph.instagram.com/v24.0/me/messages"

    headers = {"Authorization": "Bearer %s" % token, "Content-Type": "application/json"}

    payload = {"recipient": {"id": str(recipient_id)}, "message": {"text": text}}

    try:

        r = requests.post(url, headers=headers, json=payload, timeout=30)

        if r.status_code == 200:

            logger.info("Text message sent to %s***", str(recipient_id)[:8])

            return True

        logger.error("Instagram API error: %s - %s", r.status_code, r.text)

        return False

    except requests.RequestException as e:

        logger.error("Instagram request failed: %s", str(e))

        return False





def send_message_instagram_quick_replies(recipient_id: str, text: str, quick_replies: list) -> bool:

    """Send Instagram message with quick reply buttons (tap like WhatsApp)."""

    token = os.getenv('INSTAGRAM_USER_ACCESS_TOKEN', '').strip()

    if not token:

        logger.error("Instagram credentials not configured (INSTAGRAM_USER_ACCESS_TOKEN)")

        return False

    url = "https://graph.instagram.com/v24.0/me/messages"

    headers = {"Authorization": "Bearer %s" % token, "Content-Type": "application/json"}

    payload = {

        "recipient": {"id": str(recipient_id)},

        "message": {"text": text, "quick_replies": quick_replies}

    }

    try:

        r = requests.post(url, headers=headers, json=payload, timeout=30)

        if r.status_code == 200:

            logger.info("Quick reply buttons sent to %s***", str(recipient_id)[:8])

            return True

        logger.error("Instagram API error: %s - %s", r.status_code, r.text)

        return False

    except requests.RequestException as e:

        logger.error("Instagram request failed: %s", str(e))

        return False





def send_message_facebook(recipient_id: str, text: str) -> bool:

    """POST graph.facebook.com/v24.0/me/messages, Bearer FACEBOOK_PAGE_ACCESS_TOKEN. Per Meta: recipient.id, message.text, messaging_type=RESPONSE."""

    token = os.getenv('FACEBOOK_PAGE_ACCESS_TOKEN', '').strip()

    if not token:

        logger.error("MESSENGER: FACEBOOK_PAGE_ACCESS_TOKEN not set")

        return False

    url = "https://graph.facebook.com/v24.0/me/messages"

    headers = {"Authorization": "Bearer %s" % token, "Content-Type": "application/json"}

    payload = {

        "messaging_type": "RESPONSE",

        "recipient": {"id": str(recipient_id)},

        "message": {"text": text}

    }

    try:

        r = requests.post(url, headers=headers, json=payload, timeout=30)

        if r.status_code == 200:

            logger.info("MESSENGER: text message sent to %s***", str(recipient_id)[:8])

            return True

        logger.error("MESSENGER API error: %s - %s", r.status_code, r.text)

        return False

    except requests.RequestException as e:

        logger.error("MESSENGER request failed: %s", str(e))

        return False





def send_message_facebook_quick_replies(recipient_id: str, text: str, quick_replies: list) -> bool:

    """Send Messenger message with quick reply buttons (same API as text + quick_replies)."""

    token = os.getenv('FACEBOOK_PAGE_ACCESS_TOKEN', '').strip()

    if not token:

        logger.error("MESSENGER: FACEBOOK_PAGE_ACCESS_TOKEN not set")

        return False

    url = "https://graph.facebook.com/v24.0/me/messages"

    headers = {"Authorization": "Bearer %s" % token, "Content-Type": "application/json"}

    payload = {

        "messaging_type": "RESPONSE",

        "recipient": {"id": str(recipient_id)},

        "message": {"text": text, "quick_replies": quick_replies}

    }

    try:

        r = requests.post(url, headers=headers, json=payload, timeout=30)

        if r.status_code == 200:

            logger.info("MESSENGER: quick reply buttons sent to %s***", str(recipient_id)[:8])

            return True

        logger.error("MESSENGER API error: %s - %s", r.status_code, r.text)

        return False

    except requests.RequestException as e:

        logger.error("MESSENGER request failed: %s", str(e))

        return False





def _process_message(message: dict, metadata: dict):

    """

    Process a single incoming WhatsApp message.

    

    ==========================================================================

    ENTERPRISE-GRADE MESSAGE PROCESSING

    ==========================================================================

    

    This function:

    1. Extracts message content (text OR button payload)

    2. Skips bot replies when staff paused automation

    3. Routes based on payload_id for buttons, text for messages

    4. Sends response (buttons or text)

    

    CRITICAL: Button clicks are routed by payload_id, NOT display text.

    ==========================================================================

    """

    try:

        message_id = message.get('id')

        from_number = message.get('from')

        message_type = message.get('type')

        phone_number_id = metadata.get('phone_number_id')

        

        if not from_number:

            logger.warning("Message missing 'from' field")

            return

        

        # Extract message content including button payload IDs

        content = _extract_message_content(message, message_type)

        text = content['text']

        payload_id = content.get('payload_id')

        is_button = content.get('is_button', False)



        

        media = content.get('media')

        if not text and not media:

            logger.info(f"Unsupported or empty message type: {message_type}")

            return

        

        # Log received message (mask phone for privacy)

        masked_number = from_number[:4] + '****' + from_number[-2:] if len(from_number) > 6 else '****'

        

        if is_button:

            logger.info(f"Button click from {masked_number}: payload={payload_id}")

        else:

            logger.info("Message from %s (%d chars, media=%s)", masked_number, len(text or ""), bool(media))

        if _is_automation_paused_for_sender(from_number, 'whatsapp'):

            from crm_handler import process_crm_message

            crm_text = f"[BUTTON: {payload_id}]" if is_button else text

            process_crm_message(from_number, 'whatsapp', crm_text)

            if message_id:

                mark_as_read(message_id, phone_number_id)

            logger.info("WHATSAPP: automation paused for %s, inbound logged and no bot reply sent", masked_number)

            return

        


        

        # 1. CRM Interaction Logging

        from crm_handler import process_crm_message

        crm_text = f"[BUTTON: {payload_id}]" if is_button else text

        process_crm_message(from_number, 'whatsapp', crm_text)

        

        # 2. Mark message as read

        if message_id:

            mark_as_read(message_id, phone_number_id)

        

        # 3. Route message and get response

        # CRITICAL: Pass payload_id for buttons, text for regular messages

        response = route_message(

            user_id=from_number,

            message=payload_id if is_button else (text or '__MEDIA__'),

            clinic_id=phone_number_id,

            platform='whatsapp',

            is_button_click=is_button,

            media=media

        )

        

        # 4. Handle response and log outbound

        # Response can be:

        # - None: nothing to send

        # - str: Text message

        # - dict with 'text' + 'buttons': Interactive button message

        # - dict with 'text' + 'list': Interactive list message

        if response:

            success = _send_response(from_number, response, phone_number_id)

                

            if success:

                # Log outbound interaction to CRM

                from crm_handler import log_interaction, get_patient

                patient = get_patient(from_number, 'whatsapp')

                if patient:

                    log_interaction(patient['id'], 'outbound', 'whatsapp', _format_message_for_crm(response), user_id=from_number)

            else:

                logger.error(f"Failed to send response to {masked_number}")


                

    except Exception as e:

        logger.error(f"Error processing message: {str(e)}", exc_info=True)





def _send_response(to: str, response: any, phone_number_id: str) -> bool:

    """

    Send response based on its type.

    

    Handles:

    - str: Text message

    - dict with 'buttons': Interactive button message

    - dict with 'list': Interactive list message

    """

    from whatsapp_client import (

        send_text_message, send_interactive_buttons, send_interactive_list

    )

    

    if isinstance(response, dict):

        msg_text = response.get('text', '')

        pin = response.get('location')
        if pin:
            from whatsapp_client import send_location_message
            send_location_message(to, pin['latitude'], pin['longitude'], pin.get('name'),
                                  pin.get('address'), phone_number_id)

        buttons = response.get('buttons', [])

        list_data = response.get('list')

        header = response.get('header')

        footer = response.get('footer')

        

        if list_data:

            # Send interactive list (WhatsApp: max 10 rows per section)

            ok = send_interactive_list(

                to=to,

                body=msg_text,

                button_text=list_data.get('button_text', 'Select'),

                sections=list_data.get('sections', []),

                phone_number_id=phone_number_id,

                header=header,

                footer=footer

            )

            if not ok and msg_text:

                # Fallback: send as text so user gets a reply

                logger.warning("Interactive list send failed, sending as text fallback")

                return send_text_message(to, msg_text, phone_number_id)

            return ok

        elif buttons:

            # Send interactive buttons (WhatsApp: max 3 buttons)

            ok = send_interactive_buttons(

                to=to,

                body=msg_text,

                buttons=buttons,

                phone_number_id=phone_number_id,

                header=header,

                footer=footer

            )

            if not ok and msg_text:

                logger.warning("Interactive buttons send failed, sending as text fallback")

                return send_text_message(to, msg_text, phone_number_id)

            return ok

        else:

            # Just text

            return send_text_message(to, msg_text, phone_number_id)

    else:

        # Simple string response

        return send_text_message(to, str(response), phone_number_id)





def _extract_message_content(message: dict, message_type: str) -> dict:

    """

    Extract message content including button payload IDs.

    

    ==========================================================================

    CRITICAL: PAYLOAD-BASED ROUTING

    ==========================================================================

    

    For interactive messages (button clicks), we extract:

    - payload_id: The button's ID (e.g., MENU_APPOINTMENT, DIAG_ECG)

    - display_text: The button's display text (for logging)

    

    The payload_id is used for routing, NOT the display text.

    This ensures deterministic behavior regardless of button text changes.

    

    ==========================================================================

    

    Returns:

        dict with keys:

        - text: The message text (for text messages) or payload_id (for buttons)

        - payload_id: The button payload ID (None for text messages)

        - is_button: True if this is a button click

    """

    result = {

        'text': '',

        'payload_id': None,

        'is_button': False

    }

    

    if message_type == 'text':

        result['text'] = message.get('text', {}).get('body', '').strip()

        return result

    elif message_type == 'image':

        image = message.get('image', {}) or {}

        media_id = image.get('id', '')

        result['text'] = '__MEDIA__'

        result['media'] = {

            'type': 'image',

            'media_id': media_id,

            'mime_type': image.get('mime_type'),

            'caption': image.get('caption', ''),

        }

        logger.info(f"Image received: media_id={media_id}")

        return result

    elif message_type == 'document':

        document = message.get('document', {}) or {}

        media_id = document.get('id', '')

        result['text'] = '__MEDIA__'

        result['media'] = {

            'type': 'document',

            'media_id': media_id,

            'mime_type': document.get('mime_type'),

            'filename': document.get('filename', ''),

        }

        logger.info(f"Document received: media_id={media_id}")

        return result

    

    elif message_type == 'interactive':

        interactive = message.get('interactive', {})

        interactive_type = interactive.get('type')

        

        if interactive_type == 'button_reply':

            # CRITICAL: Extract the payload ID, not just the title

            button_reply = interactive.get('button_reply', {})

            payload_id = button_reply.get('id', '')  # This is the routing key

            display_text = button_reply.get('title', '')

            

            result['text'] = payload_id  # Use payload_id for routing

            result['payload_id'] = payload_id

            result['is_button'] = True

            

            logger.info(f"Button click: payload={payload_id}, display={display_text}")

            return result

        

        elif interactive_type == 'list_reply':

            # Same for list selections - extract the row ID

            list_reply = interactive.get('list_reply', {})

            payload_id = list_reply.get('id', '')

            display_text = list_reply.get('title', '')

            

            result['text'] = payload_id

            result['payload_id'] = payload_id

            result['is_button'] = True

            

            logger.info(f"List selection: payload={payload_id}, display={display_text}")

            return result

        


    

    return result





def _extract_message_text(message: dict, message_type: str) -> str:

    """

    Legacy wrapper for backwards compatibility.

    

    DEPRECATED: Use _extract_message_content() for new code.

    """

    content = _extract_message_content(message, message_type)

    return content['text']





@app.errorhandler(404)

def not_found(e):

    return jsonify({'error': 'Not found'}), 404





@app.errorhandler(500)

def server_error(e):

    logger.error(f"Server error: {str(e)}")

    return jsonify({'error': 'Internal server error'}), 500





if __name__ == '__main__':

    port = int(os.getenv('PORT', 8000))

    debug = os.getenv('DEBUG', 'false').lower() == 'true'

    ig_token = os.getenv('INSTAGRAM_USER_ACCESS_TOKEN')

    fb_token = os.getenv('FACEBOOK_PAGE_ACCESS_TOKEN')



    logger.info(f"Starting WhatsApp Clinic Bot on port {port}")

    logger.info(f"Debug mode: {debug}")

    logger.info(f"Instagram Login API: {'configured' if ig_token else 'not configured (INSTAGRAM_USER_ACCESS_TOKEN)'}")

    logger.info(f"Facebook Messenger: {'configured' if fb_token else 'not configured (FACEBOOK_PAGE_ACCESS_TOKEN)'}")

    

    # use_reloader=False avoids double webhook handling (parent+child both process /webhook)
    app.run(

        host='0.0.0.0',

        port=port,

        debug=debug,

        use_reloader=False,

    )

