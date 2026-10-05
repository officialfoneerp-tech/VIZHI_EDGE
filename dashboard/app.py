import os
import json
import logging
import secrets
import threading
from datetime import timedelta, datetime, timezone
from functools import wraps
from flask import (Flask, render_template, jsonify, request, session,
                   redirect, url_for, g)
import requests
import ccxt

from core.config_writer import ConfigWriter
from dashboard.auth import (login_required, admin_required,
                            subscription_required, current_user,
                            login_blocked, record_login_failure, clear_login_failures,
                            reset_request_allowed, start_session, revoke_sessions,
                            rate_allowed)
from dashboard import security
from dashboard import accounts
from dashboard import mailer
from dashboard.security import public_error
from dashboard.reasons import plain_reason

logger = logging.getLogger(__name__)
app = Flask(__name__)
from flask_wtf.csrf import CSRFProtect
csrf = CSRFProtect(app)
security.install(app)        # security headers + public static allowlist

# Date of the current Terms / Privacy / Risk Disclosure text. Recorded with
# every acceptance in the audit log; change it when the documents change.
LEGAL_VERSION = '2026-10-01'

import time
APP_START_TIME = int(time.time())

# One version string for the whole UI (was "v3" in the sidebar and
# "v2.4.0" in the footer). Override per deploy with APP_VERSION.
APP_VERSION = os.environ.get('APP_VERSION', '3.4')

# Public product tagline (the product name comes from get_branding()).
BRAND_TAGLINE = 'Smarter Moves, Sharper Results'

# Single source for the sidebar, the mobile "More" sheet and page titles.
# Only pages that exist are listed — nothing links to a screen not built yet.
NAV_SECTIONS = [
    {'label': 'Trade', 'items': [
        {'key': 'dashboard', 'label': 'Dashboard', 'href': '/', 'icon': 'space_dashboard'},
    ]},
    {'label': 'Analyze', 'items': [
        {'key': 'reports', 'label': 'Reports', 'href': '/reports', 'icon': 'monitoring'},
    ]},
    {'label': 'Bot', 'items': [
        {'key': 'mybot', 'label': 'Bot & Safety', 'href': '/mybot', 'icon': 'smart_toy'},
    ]},
    {'label': 'Account', 'items': [
        {'key': 'settings', 'label': 'Settings', 'href': '/settings', 'icon': 'tune'},
        {'key': 'billing', 'label': 'Subscription', 'href': '/billing', 'icon': 'credit_card'},
    ]},
    {'label': 'Admin', 'admin': True, 'items': [
        {'key': 'monitor', 'label': 'System Monitor', 'href': '/monitor', 'icon': 'monitor_heart'},
        {'key': 'admin', 'label': 'Users & Billing', 'href': '/admin', 'icon': 'admin_panel_settings'},
        {'key': 'lab', 'label': 'Strategy Lab', 'href': '/lab', 'icon': 'science'},
    ]},
]


@app.context_processor
def inject_globals():
    # `user` is only a fallback: a template rendered with user=... keeps its
    # own value (Flask never lets a context processor override render args).
    return {'v': APP_START_TIME, 'app_version': APP_VERSION,
            'brand_tagline': BRAND_TAGLINE, 'trial_days': accounts.TRIAL_DAYS,
            'nav_sections': NAV_SECTIONS, 'user': g.get('user'),
            'support_email': SUPPORT_EMAIL, 'legal_version': LEGAL_VERSION}

db_instance = None
exchange_instance = None
risk_manager_instance = None
notifier_instance = None
dashboard_password = 'admin'

# ── V3.1: 60-second TTL config cache ──
# /api/status was parsing config.yaml from disk twice per request (every 10s
# poll). This lazy cache re-reads at most once per minute. Explicitly
# invalidated when save_settings() writes.
_config_cache = None
_config_cache_time = 0.0

def _cached_config(max_age=60):
    """Return config dict, re-reading from disk at most every `max_age` seconds."""
    global _config_cache, _config_cache_time
    now = time.time()
    if _config_cache is None or (now - _config_cache_time) > max_age:
        try:
            _config_cache = ConfigWriter().load_config()
            _config_cache_time = now
        except Exception:
            pass
    return _config_cache or {}

def _invalidate_config_cache():
    """Call after any write to config.yaml so the next read is fresh."""
    global _config_cache, _config_cache_time
    _config_cache = None
    _config_cache_time = 0.0

# ── V3.2: 15-second TTL Binance Ticker Cache ──
_ticker_cache = []
_ticker_cache_time = 0.0

# Subscription plans offered on the billing page
CURRENCY = '$'
PLANS = {
    'monthly': {'label': 'Monthly', 'days': 30, 'price': 20},
}
PLAN_LABELS = {'trial': 'Free trial', 'monthly': 'Monthly', 'yearly': 'Yearly'}
# Where users send payment proofs and support requests.
SUPPORT_EMAIL = os.environ.get('SUPPORT_EMAIL') or os.environ.get('ADMIN_EMAIL', 'sk@vizhi.me')


def _db():
    return db_instance


def _client_ip():
    """Real visitor IP. Every request arrives via Cloudflare then nginx, so
    remote_addr is always 127.0.0.1 — throttling on that would lock out the
    whole world at once."""
    for header in ('CF-Connecting-IP', 'X-Real-IP'):
        val = request.headers.get(header)
        if val:
            return val.strip()
    fwd = request.headers.get('X-Forwarded-For', '')
    if fwd:
        # The right-most IP is the one appended by the last trusted proxy
        return fwd.split(',')[-1].strip()
    return request.remote_addr or 'unknown'


def _init_secret_key():
    """Session signing key. Persisted so restarts don't log everyone out."""
    path = os.environ.get('SESSION_KEY_PATH', '.session_key')
    for candidate in ('/etc/tradingbot/session.key', path):
        try:
            if os.path.exists(candidate):
                with open(candidate, 'rb') as f:
                    key = f.read().strip()
                    if key:
                        return key
        except Exception:
            continue
    key = secrets.token_bytes(32)
    try:
        with open(path, 'wb') as f:
            f.write(key)
        if os.name == 'posix':
            os.chmod(path, 0o600)
    except Exception as e:
        logger.warning(f"Could not persist session key ({e}); sessions reset on restart.")
    return key


app.secret_key = _init_secret_key()
app.permanent_session_lifetime = timedelta(days=14)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    # Set SESSION_COOKIE_SECURE=1 in the environment once the dashboard is on HTTPS
    SESSION_COOKIE_SECURE=os.environ.get('SESSION_COOKIE_SECURE') == '1',
)


def bootstrap_admin():
    """First run: promote the existing single-user setup into a real account so
    nothing is stranded — the owner keeps their history and admin rights."""
    if not db_instance:
        return
    try:
        users = db_instance.list_users()
        if users:
            return
        email = os.environ.get('ADMIN_EMAIL', 'sk@vizhi.me')
        res = db_instance.create_user(email, dashboard_password or 'changeme123',
                                      name='Owner', role='admin', trial_days=0)
        if not res['ok']:
            logger.error(f"Admin bootstrap failed: {res['error']}")
            return
        uid = res['user_id']
        db_instance.grant_subscription(uid, 'yearly', 3650, 0.0, 'Platform owner')
        db_instance.update_user_settings(uid, bot_enabled=True, api_verified=True)
        # Existing trades belong to the owner
        from sqlalchemy import text as _t
        with db_instance.engine.connect() as conn:
            conn.execute(_t("UPDATE trades SET user_id = :uid WHERE user_id IS NULL"), {'uid': uid})
            conn.commit()
        logger.info(f"Bootstrapped admin account '{email}' and claimed existing trades.")
    except Exception as e:
        logger.error(f"bootstrap_admin failed: {e}")


def _scope_uid():
    """Which user's data the current request should see. Admins may inspect a
    specific account with ?user_id=; everyone else is pinned to their own."""
    user = g.get('user') or current_user(db_instance)
    if not user:
        return None
    if user['role'] == 'admin':
        requested = request.args.get('user_id', type=int)
        return requested if requested else user['id']
    return user['id']

@app.teardown_appcontext
def shutdown_session(exception=None):
    if db_instance and hasattr(db_instance, 'Session'): 
        db_instance.Session.remove()

# Get branding helper
def get_branding():
    try:
        with open('branding.json', 'r') as f:
            return json.load(f)
    except FileNotFoundError:
        return {"site_name": "VIZHI EDGE", "logo": "", "accent_color": "#00ff88"}

def get_current_mode():
    cw = ConfigWriter()
    cfg = cw.load_config()
    if cfg.get('dry_run', True):
        return {"label": "DRY RUN", "color": "text-warning", "desc": "Simulation (No real orders)"}
    elif cfg.get('use_testnet', False):
        return {"label": "TESTNET", "color": "text-info", "desc": "Paper trading on exchange testnet"}
    else:
        return {"label": "LIVE", "color": "text-danger", "desc": "Real money trading active!"}

# ──────────────────────────────────────────────
# Authentication
# ──────────────────────────────────────────────
@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user(db_instance):
        return redirect(url_for('index'))
    error = None
    if request.method == 'POST':
        email = request.form.get('email', '')
        pw = request.form.get('password', '')
        ip = _client_ip()

        locked = login_blocked(email, ip)
        if locked:
            mins = max(1, locked // 60)
            error = (f'Too many failed attempts. Try again in {mins} minute'
                     f'{"s" if mins != 1 else ""}.')
        else:
            res = db_instance.verify_login(email, pw)
            if res and res.get('suspended'):
                error = 'This account is suspended. Contact support.'
            elif res:
                clear_login_failures(email, ip)
                start_session(db_instance, res['id'])
                db_instance.log_action(res['id'], 'login', ip=ip)
                nxt = request.args.get('next') or request.form.get('next')
                safe_next = nxt if nxt and nxt.startswith('/') and not nxt.startswith('//') else url_for('index')
                return redirect(safe_next)
            else:
                record_login_failure(email, ip)
                # Failed attempts must be recorded too, or a brute-force
                # attempt leaves no trace in the audit trail.
                db_instance.log_action(None, 'login_failed', (email or '')[:120], ip)
                error = 'Email or password is incorrect.'
    # Fixed notices only: never echo arbitrary query text onto the sign-in page.
    notice = None
    if request.args.get('reset') == '1':
        notice = 'Password updated. Sign in with your new password.'
    elif request.args.get('verified') == '1':
        notice = 'Email confirmed. Sign in to start using your account.'
    return render_template('login.html', branding=get_branding(), mode_page='login',
                           error=error, notice=notice, next=request.args.get('next', ''))


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user(db_instance):
        return redirect(url_for('index'))
    if os.environ.get('SIGNUPS_CLOSED') == '1':
        return render_template('login.html', branding=get_branding(), mode_page='login',
                               error='Sign-ups are currently closed.', next='')
    error = None
    if request.method == 'POST':
        # Both boxes are required, server-side: the Terms + Privacy Policy,
        # and the Risk Disclosure. A browser that skips `required` still
        # cannot create an account without them.
        if request.form.get('accept_terms') != '1' or request.form.get('accept_risk') != '1':
            return render_template('login.html', branding=get_branding(), mode_page='register',
                                   error='To create an account, accept the Terms of Service and '
                                         'Privacy Policy, and confirm you have read the Risk Disclosure.',
                                   next='', legal_version=LEGAL_VERSION), 400
        # Sensible sign-up limit per network. Generous on purpose: an office
        # or a mobile carrier puts many real people behind one address.
        if not rate_allowed(f'signup:{_client_ip()}', SIGNUP_IP_LIMIT, 3600):
            return render_template('login.html', branding=get_branding(), mode_page='register',
                                   error='Too many accounts were created from this network in '
                                         'the last hour. Please try again later.',
                                   next='', legal_version=LEGAL_VERSION), 429
        res = db_instance.create_user(
            request.form.get('email', ''),
            request.form.get('password', ''),
            request.form.get('name', ''), trial_days=0)
        if res['ok']:
            start_session(db_instance, res['user_id'])
            db_instance.log_action(res['user_id'], 'register', ip=_client_ip())
            record_legal_acceptance(res['user_id'], 'registration')
            # The account exists but is not an active trial account yet: the
            # 14-day trial starts only when the email address is verified.
            _send_verification(db_instance.get_user(res['user_id']))
            return redirect(url_for('verify_email'))
        error = res['error']
    return render_template('login.html', branding=get_branding(), mode_page='register',
                           error=error, next='', legal_version=LEGAL_VERSION)


# ── Email verification ──────────────────────────────────────────────
# Mandatory before a new account becomes an active trial account. The link
# carries a single-use token (only its hash is stored); Telegram plays no
# part in it. Without SMTP configured the page says so and an admin can
# verify the address from the user-management area.
SIGNUP_IP_LIMIT = 10
VERIFY_RESEND_LIMIT = 5


def _send_verification(user):
    token = accounts.issue_email_token(db_instance, user['id'])
    if not token:
        return False
    link = url_for('verify_email', u=user['id'], t=token, _external=True)
    name = get_branding().get('site_name', 'VIZHI EDGE')
    sent = mailer.send(
        user['email'], f'Confirm your {name} email address',
        f"Welcome to {name} - {BRAND_TAGLINE}.\n\n"
        f"Confirm your email address to start your {accounts.TRIAL_DAYS}-day trial:\n\n{link}\n\n"
        f"This link works once and expires in {accounts.EMAIL_TOKEN_HOURS} hours. "
        f"If you did not create this account, ignore this message.")
    db_instance.log_action(user['id'], 'verification_email',
                           'sent' if sent else 'not sent', _client_ip())
    return sent


@app.route('/verify-email', methods=['GET'])
def verify_email():
    uid = request.args.get('u', type=int)
    token = request.args.get('t')
    if uid and token:
        if not accounts.check_email_token(db_instance, uid, token):
            return render_template('verify_email.html', branding=get_branding(), invalid=True,
                                   support_email=SUPPORT_EMAIL), 400
        accounts.complete_verification(db_instance, uid, ip=_client_ip())
        me = current_user(db_instance)
        if me and me['id'] == uid:
            return redirect(url_for('welcome'))
        return redirect(url_for('login', verified='1'))
    me = current_user(db_instance)
    if not me:
        return redirect(url_for('login'))
    if accounts.email_verified(db_instance, me):
        return redirect(url_for('index'))
    return render_template('verify_email.html', branding=get_branding(), user=me,
                           sent=request.args.get('sent') == '1',
                           limited=request.args.get('limited') == '1',
                           mail_ready=mailer.configured(), support_email=SUPPORT_EMAIL)


@app.route('/verify-email/resend', methods=['POST'])
@login_required(_db)
def resend_verification():
    if accounts.email_verified(db_instance, g.user):
        return redirect(url_for('index'))
    if not rate_allowed(f"verify:{g.user['id']}", VERIFY_RESEND_LIMIT, 3600):
        return redirect(url_for('verify_email', limited='1'))
    _send_verification(g.user)
    return redirect(url_for('verify_email', sent='1'))


# ──────────────────────────────────────────────
# Legal pages (public) and account recovery
# ──────────────────────────────────────────────
LEGAL_DOCS = {'terms': 'Terms of Service', 'privacy': 'Privacy Policy', 'risk': 'Risk Disclosure'}


def _legal(doc):
    return render_template('legal.html', doc=doc, docs=LEGAL_DOCS, title=LEGAL_DOCS[doc],
                           branding=get_branding(), legal_version=LEGAL_VERSION,
                           support_email=SUPPORT_EMAIL)


@app.route('/terms')
def legal_terms():
    return _legal('terms')


@app.route('/privacy')
def legal_privacy():
    return _legal('privacy')


@app.route('/risk')
def legal_risk():
    return _legal('risk')


# ── Acceptance gate for the CURRENT document versions ───────────────
# Every signed-in account (except admins, who operate the platform and publish
# these documents) must have accepted LEGAL_VERSION before using anything.
# Stored in the database (bot_state "legal_accepted:<id>" = version) and
# recorded in the audit log; a new LEGAL_VERSION re-asks everyone once.
LEGAL_GATE_EXEMPT = {'accept_terms', 'logout', 'legal_terms', 'legal_privacy', 'legal_risk', 'static',
                     'verify_email', 'resend_verification',
                     'login', 'register', 'forgot_password', 'user_reset_password', 'api_ticker'}


def _legal_key(uid):
    return f'legal_accepted:{int(uid)}'


def legal_accepted(uid):
    if db_instance.get_meta(_legal_key(uid)) == LEGAL_VERSION:
        return True
    # Accounts that registered through the acknowledgement form before this
    # gate existed already have an audit record for this version.
    from sqlalchemy import text as _t
    with db_instance.engine.connect() as c:
        row = c.execute(_t("SELECT 1 FROM audit_log WHERE user_id = :u AND action = 'accept_legal' "
                           "AND detail LIKE :v LIMIT 1"), {'u': uid, 'v': f'%v{LEGAL_VERSION}%'}).first()
    if row:
        db_instance.set_meta(_legal_key(uid), LEGAL_VERSION)
        return True
    return False


def record_legal_acceptance(uid, how):
    db_instance.set_meta(_legal_key(uid), LEGAL_VERSION)
    db_instance.log_action(uid, 'accept_legal', f'terms+privacy+risk v{LEGAL_VERSION} ({how})', _client_ip())


@app.before_request
def _legal_gate():
    if not session.get('uid') or (request.endpoint or '') in LEGAL_GATE_EXEMPT:
        return None
    user = current_user(db_instance)
    if not user or user.get('role') == 'admin' or legal_accepted(user['id']):
        return None
    if request.path.startswith(('/api/', '/admin/api/')) or request.is_json:
        return jsonify({'success': False, 'legal_required': True, 'redirect': '/accept-terms',
                        'error': 'Please review and accept the updated Terms, Privacy Policy and '
                                 'Risk Disclosure to continue.'}), 403
    nxt = request.full_path if request.method == 'GET' else '/'
    return redirect(url_for('accept_terms', next=nxt.rstrip('?')))


@app.route('/accept-terms', methods=['GET', 'POST'])
@login_required(_db)
def accept_terms():
    """One-time acceptance of the current Terms, Privacy Policy and Risk
    Disclosure for accounts created before they existed (or before a new
    version). Enforced server-side by _legal_gate; recorded in the audit log."""
    nxt = request.args.get('next') or request.form.get('next') or '/'
    if not (nxt.startswith('/') and not nxt.startswith('//')):
        nxt = '/'
    if g.user.get('role') == 'admin' or legal_accepted(g.user['id']):
        return redirect(nxt)
    error = None
    if request.method == 'POST':
        if request.form.get('accept_terms') == '1' and request.form.get('accept_risk') == '1':
            record_legal_acceptance(g.user['id'], 'existing account')
            return redirect(nxt)
        error = ('Accept the Terms of Service and Privacy Policy, and confirm you have read the '
                 'Risk Disclosure, to continue.')
    return render_template('accept_terms.html', branding=get_branding(), next=nxt, error=error), \
        (400 if error else 200)


RESET_SENT_MESSAGE = ('If that email belongs to an account with Telegram alerts linked, a reset '
                      'link has been sent to that Telegram chat. It works once and expires in '
                      '15 minutes.')


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    """Self-service recovery through the one private channel the platform
    already has to each user: their linked Telegram chat (there is no outbound
    email). The reply is the same whether or not the email exists, so this
    cannot be used to find out who has an account. Accounts without Telegram
    are recovered by support (Admin > reset password)."""
    if request.method == 'GET':
        return render_template('forgot_password.html', branding=get_branding(),
                               support_email=SUPPORT_EMAIL)
    email = (request.form.get('email') or '').strip().lower()
    ip = _client_ip()
    if email and reset_request_allowed(email, ip):
        _send_reset_via_telegram(email, ip)
    return render_template('forgot_password.html', branding=get_branding(),
                           support_email=SUPPORT_EMAIL, sent=True, message=RESET_SENT_MESSAGE)


def _send_reset_via_telegram(email, ip):
    from database.models import User
    session_ = db_instance.get_session()
    try:
        u = session_.query(User).filter_by(email=email).first()
        uid, status, chat = (u.id, u.status, u.telegram_chat_id) if u else (None, None, None)
    finally:
        db_instance.Session.remove()
    if not uid or status != 'active' or not chat:
        return
    notifier = notifier_instance
    if notifier is None:
        try:
            from core.notifier import TelegramNotifier
            notifier = TelegramNotifier()
        except Exception as e:
            logger.error(f"[user {uid}] reset link: no Telegram notifier ({e})")
            return
    token = db_instance.generate_reset_token(uid)
    if not token:
        return
    link = url_for('user_reset_password', token=token, _external=True)
    try:
        notifier.send_message(
            f"Password reset for your {get_branding().get('site_name', 'VIZHI EDGE')} account.\n\n"
            f"{link}\n\nThis link works once and expires in 15 minutes. "
            f"If you did not ask for it, ignore this message — your password is unchanged.",
            chat_id=chat)
        db_instance.log_action(uid, 'forgot_password_telegram', ip=ip)
    except Exception as e:
        logger.error(f"[user {uid}] reset link could not be sent via Telegram: {e}")


@app.route('/logout')
def logout():
    uid = session.get('uid')
    session.clear()
    if uid:
        db_instance.log_action(uid, 'logout', ip=_client_ip())
    return redirect(url_for('login'))


@app.route('/mybot')
@subscription_required(_db)
def mybot():
    try:
        cfg = ConfigWriter().load_config()
    except Exception:
        cfg = {}
    st = db_instance.get_user_settings(g.user['id']) or {}
    strategy = st.get('strategy_mode') or 'supply_demand_v2'
    return render_template('mybot.html', branding=get_branding(), mode=get_current_mode(),
                           user=g.user, subscription=g.subscription,
                           server_ip=cfg.get('server_ip'),
                           api_guide_url=cfg.get('api_guide_url'),
                           # The stake the engine really sizes paper trades from
                           # (config), not a hard-coded "$100".
                           paper_start=paper_start_equity(strategy))


@app.route('/welcome')
@login_required(_db)
def welcome():
    if not accounts.email_verified(db_instance, g.user):
        return redirect(url_for('verify_email'))
    sub = db_instance.active_subscription(g.user['id'])
    settings = db_instance.get_user_settings(g.user['id'])
    return render_template('welcome.html', branding=get_branding(), user=g.user,
                           subscription=sub, api_connected=bool(settings.get('api_key_enc')),
                           whatsapp=accounts.admin_contact(None, g.user['email']))


@app.route('/billing')
@login_required(_db)
def billing():
    if not accounts.email_verified(db_instance, g.user):
        return redirect(url_for('verify_email'))
    uid = g.user['id']
    sub = db_instance.active_subscription(uid)
    payment = _payment_config()
    return render_template('billing.html', branding=get_branding(), mode=get_current_mode(),
                           user=g.user, subscription=sub, plans=PLANS, payment=payment,
                           price=accounts.PRICE_USD, currency=CURRENCY,
                           plan_days=accounts.PLAN_DAYS,
                           plan_labels=PLAN_LABELS, history=_subscription_history(uid),
                           support_email=SUPPORT_EMAIL,
                           trial=accounts.trial_info(db_instance, uid),
                           pay=accounts.payment_options(payment),
                           paid=accounts.has_paid(db_instance, uid),
                           my_payments=accounts.list_payments(db_instance, uid, limit=5),
                           whatsapp=accounts.admin_contact(None, g.user['email']))


def _payment_config():
    try:
        return ConfigWriter().load_config().get('payment', {}) or {}
    except Exception:
        return {}


@app.route('/api/payment', methods=['POST'])
@login_required(_db)
def api_payment():
    """The user reports the $20 payment they made (Binance Pay, or USDT on
    BNB Chain / Plasma). It is recorded as PENDING and unlocks nothing until
    an admin confirms it."""
    if not accounts.email_verified(db_instance, g.user):
        return jsonify({'success': False, 'error': 'Verify your email address first.'}), 403
    d = request.json or {}
    res = accounts.submit_payment(db_instance, g.user['id'], d.get('method'), d.get('network'),
                                  d.get('reference'), _payment_config(), _client_ip())
    if not res['ok']:
        return jsonify({'success': False, 'error': res['error']}), 400
    return jsonify({'success': True, 'payment_id': res['payment_id'], 'status': 'pending'})


def _subscription_history(uid, limit=12):
    """The signed-in user's OWN subscription rows, newest first. Admin notes
    (who granted it, why) stay out: they are internal records."""
    from database.models import Subscription
    now = datetime.now(timezone.utc)
    session = db_instance.get_session()
    try:
        rows = (session.query(Subscription).filter(Subscription.user_id == uid)
                .order_by(Subscription.started_at.desc()).limit(limit).all())
        out = []
        for s in rows:
            exp = s.expires_at
            if exp is not None and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            status = s.status or 'active'
            if status == 'confirmed':
                continue        # a confirmed payment shows as the plan it started
            if status == 'active' and exp is not None and exp <= now:
                status = 'expired'
            out.append({'plan': s.plan, 'status': status, 'amount': s.amount or 0.0,
                        'started_at': s.started_at, 'expires_at': exp})
        return out
    finally:
        db_instance.Session.remove()


# ──────────────────────────────────────────────
# Trading surface (requires an active subscription)
# ──────────────────────────────────────────────
@app.route('/')
@subscription_required(_db)
def index():
    # One responsive template for every device. Picking a template from the
    # User-Agent left iPads and narrow desktop windows with a blank page.
    return render_template('index.html', branding=get_branding(),
                           user=g.user, subscription=g.subscription)

@app.route('/monitor')
@admin_required(_db)
def monitor_page():
    # Admin only: every panel on this page reads platform-wide endpoints.
    return render_template('monitor.html', branding=get_branding(), user=g.user)

@app.route('/settings')
@subscription_required(_db)
def settings():
    # A subscriber's settings are their own risk limits, alerts and password
    # (_account_panels.html). The platform-wide config.yaml - pairs, timeframe,
    # global risk, margin - is admin-only: it is never sent to anyone else,
    # not even as hidden form values.
    is_admin = g.user.get('role') == 'admin'
    return render_template('settings.html',
                           config=ConfigWriter().load_config() if is_admin else None,
                           is_admin=is_admin,
                           branding=get_branding(),
                           mode=get_current_mode(),
                           user=g.user)

@app.route('/api/status', methods=['GET'])
@subscription_required(_db)
def get_status():
    if not db_instance:
        return jsonify({'error': 'DB not connected'})
    # Expose live risk config so the dashboard never shows stale hardcoded values
    cfg_all = _cached_config()
    risk = cfg_all.get('risk', {})
    sl = risk.get('stop_loss_atr_multiplier', 1.5)
    tp = risk.get('take_profit_atr_multiplier', 3.0)
    uid = _scope_uid()
    st = db_instance.get_user_settings(uid) if uid else {}

    # In mean-reversion mode the target is placed at the mean, not at a fixed
    # ATR multiple, so the configured ratio describes the retired crossover
    # strategy rather than what is actually being traded. Measure it instead.
    mode = (cfg_all.get('strategy', {}) or {}).get('strategy_mode')
    rr = round(tp / sl, 1) if sl else None
    if mode == 'smc':
        measured = db_instance.measured_risk_reward(user_id=uid)
        rr = measured if measured else None

    # `daily_pnl` here is REAL money and nothing else. Simulated results are
    # served only by /api/my_paper and rendered only in the paper view — one
    # field must never carry both kinds, or switching mode silently changes
    # what a number on screen means.
    paper = bool(st.get('paper_mode'))

    return jsonify({
        # Global state is the admin kill-switch; a user's own switch is bot_enabled
        'status': 'running' if st.get('bot_enabled') else 'paused',
        'platform_status': db_instance.get_bot_state(),
        'paper_mode': paper,
        'dry_run': bool(cfg_all.get('dry_run', True)),
        'health_status': st.get('health_status') or 'READY',
        'safe_mode_reason': st.get('safe_mode_reason'),
        'daily_pnl': db_instance.get_daily_loss(user_id=uid),
        'last_cycle': db_instance.get_meta('last_cycle'),
        # The engine enforces the USER's limits, so show those — not the
        # platform defaults, which would tell them the wrong ceiling.
        'max_open_trades': st.get('max_open_trades') or risk.get('max_open_trades', 5),
        'daily_loss_limit_percent': (st.get('daily_loss_limit_percent')
                                     or risk.get('daily_loss_limit_percent', 10.0)),
        'use_trailing_stop': risk.get('use_trailing_stop', False),
        'trailing_stop_distance_atr': risk.get('trailing_stop_distance_atr', 1.0),
        'risk_reward': rr,
        'stop_loss_atr_multiplier': sl,
    })

@app.route('/api/wallet_balance', methods=['GET'])
@subscription_required(_db)
def get_wallet_balance():
    """The signed-in user's OWN balance.

    This must never fall back to the platform's exchange connection: doing so
    would show every subscriber the owner's account balance.
    """
    uid = _scope_uid()
    if not uid:
        return jsonify({'success': False, 'error': 'Not signed in'}), 401
    paper, _ = _viewer_paper_track(uid)
    if paper:
        # This endpoint reports REAL exchange money. A paper account has none,
        # and returning its simulated stake here would put play money in the
        # same field the real balance lives in.
        return jsonify({'success': False, 'connected': False, 'paper': True,
                        'error': 'This account is in paper mode — it has no '
                                 'exchange balance.'})
    try:
        ex = _user_exchange(uid)
        if not ex:
            return jsonify({'success': False, 'connected': False,
                            'error': 'No exchange connected'})
        return jsonify({'success': True, 'connected': True, 'balance': ex.get_actual_wallet_balance()})
    except Exception as e:
        return jsonify({'success': False, 'connected': True,
                        'error': public_error(e, context='balance lookup', uid=uid)})

@app.route('/api/price_check', methods=['GET'])
@admin_required(_db)
def price_check():
    # Admin diagnostic (Settings > Diagnostic Utilities): queries the platform's
    # own exchange connection, so it is not open to subscribers.
    pair = request.args.get('pair')
    if not pair or not exchange_instance:
        return jsonify({'success': False})
    try:
        ticker = exchange_instance.fetch_ticker(pair)
        return jsonify({'success': True, 'price': ticker.get('last')})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route("/api/save_settings", methods=["POST"])
@admin_required(_db)
def save_settings():
    data = request.json
    cw = ConfigWriter()
    current_config = cw.load_config()
    
    # 1. Clean data extraction based on allowed schema
    clean_data = {}
    
    if 'exchange' in data: clean_data['exchange'] = str(data['exchange'])
    if 'market_type' in data: clean_data['market_type'] = str(data['market_type'])
    if 'timeframe' in data: clean_data['timeframe'] = str(data['timeframe'])
    
    # Strictly handle dry_run boolean
    dry_run = data.get('dry_run')
    is_live = False
    
    # If the user explicitly asks for LIVE trading (dry_run is boolean False or string "false")
    if dry_run is False or str(dry_run).lower() == "false":
        confirm = str(data.get('confirm_live', ''))
        if confirm != "LIVE":
            return jsonify({'success': False, 'error': 'Missing explicit "LIVE" confirmation for dry_run: false.'})
        is_live = True
        
    clean_data['dry_run'] = not is_live
    clean_data['use_testnet'] = str(data.get('use_testnet')).lower() == 'true'
    
    if 'trading_pairs' in data and isinstance(data['trading_pairs'], list):
        clean_data['trading_pairs'] = [str(p) for p in data['trading_pairs']]
        
    if 'risk' in data and isinstance(data['risk'], dict):
        clean_data['risk'] = {}
        risk_schema = {
            'risk_per_trade_percent': float,
            'max_open_trades': int,
            'daily_loss_limit_percent': float,
            'max_margin_usage_percent': float,
            'stop_loss_atr_multiplier': float,
            'take_profit_atr_multiplier': float
        }
        for k, t in risk_schema.items():
            if k in data['risk']:
                try:
                    clean_data['risk'][k] = t(data['risk'][k])
                except (ValueError, TypeError):
                    pass
                    
    # Server-side validation for critical risk fields
    risk_per_trade = clean_data.get('risk', {}).get('risk_per_trade_percent', 2.0)
    if risk_per_trade > 5.0:
        return jsonify({'success': False, 'error': 'Risk per trade cannot exceed 5% for safety.'})
        
    max_margin = clean_data.get('risk', {}).get('max_margin_usage_percent', 20.0)
    if max_margin > 50.0:
        return jsonify({'success': False, 'error': 'Max margin usage cannot exceed 50%.'})

    # 3. API Key Validation (if provided)
    api_key = data.pop('api_key', None)
    api_secret = data.pop('api_secret', None)
    
    if api_key and api_secret:
        try:
            exchange_id = data.get('exchange', 'binance')
            testnet = data.get('use_testnet', True)
            market_type = data.get('market_type', 'futures')
            ccxt_market_type = 'future' if market_type == 'futures' else market_type
            
            ex_class = getattr(ccxt, exchange_id)
            test_ex = ex_class({
                'apiKey': api_key,
                'secret': api_secret,
                'enableRateLimit': True,
                'options': {'defaultType': ccxt_market_type}
            })
            if testnet:
                test_ex.set_sandbox_mode(True)
                
            test_ex.check_required_credentials()
            test_ex.fetch_balance() # actual network call to verify
            
            # Save valid credentials securely to .env using fernet
            cw.save_env_credentials(api_key, api_secret, exchange_id)
        except Exception as e:
            logger.error(f"API Validation failed: {e}")
            return jsonify({'success': False, 'error': f"API Key Validation Failed: {str(e)}"})

    # 4. Save branding separately (no restart required)
    branding = data.pop('branding', None)
    if branding:
        with open('branding.json', 'w') as f:
            json.dump(branding, f)
            
    # 5. Persist to config.yaml
    try:
        cw.save_config(clean_data)
        _invalidate_config_cache()  # V3.1: next /api/status reads fresh config
        return jsonify({'success': True, 'message': 'Settings saved. The engine applies them at its next controlled restart.'})
    except Exception as e:
        logger.error(f"Failed to save config: {e}")
        return jsonify({'success': False, 'error': f"Save failed: {str(e)}"})

# There is deliberately no "restart the engine" endpoint. A raw
# `systemctl restart tradingbot` from the web kills the engine wherever it is -
# mid-cycle, mid-order, mid-reconcile - with live positions open. The engine is
# restarted only by the deploy scripts, which pause the file watcher and
# restart while the engine sleeps between cycles.

# Shared price cache for the dashboard. Every open position on every paper
# view costs one fetch_ticker, the page polls every 15s, and each open browser
# tab polls independently — so the call count grows with users × positions ×
# tabs against a rate-limited API. Prices this fresh are indistinguishable to
# a human, and the trading engine has its own separate data path.
_price_cache = {}          # symbol -> (fetched_at, price)
_PRICE_TTL_S = 10


def cached_price(symbol):
    import time as _t
    hit = _price_cache.get(symbol)
    if hit and (_t.time() - hit[0]) < _PRICE_TTL_S:
        return hit[1]
    if not exchange_instance:
        return None
    try:
        tk = exchange_instance.fetch_ticker(symbol) or {}
        px = float(tk.get('last') or tk.get('close') or 0)
    except Exception:
        return hit[1] if hit else None       # stale beats blank
    if px > 0:
        _price_cache[symbol] = (_t.time(), px)
        return px
    return None


def paper_start_equity(strategy):
    """The notional stake a paper account of this strategy starts from.

    Read from config, not hardcoded: the ENGINE sizes positions off
    `<strategy>.paper_start_equity`, so a constant here would quietly disagree
    with the number trades are actually sized from the moment anyone edited
    the config.
    """
    try:
        cfg = ConfigWriter().load_config()
    except Exception:
        return 100.0
    block = (cfg.get(strategy) or {}) if isinstance(cfg.get(strategy), dict) else {}
    return float(block.get('paper_start_equity', 100.0))


# The strategies a user may pick, and what each one honestly is. `paper_only`
# is enforced server-side, not just hidden in the UI.
STRATEGIES = {

    'supply_demand': {
        'label': 'Supply & Demand zones',
        'blurb': 'Resting limit orders at pivot-built zones, traded with the '
                 '4h trend. Needs small size due to fill assumptions.',
        'paper_only': False,
    },
    'supply_demand_v2': {
        'label': 'Supply & Demand V2',
        'blurb': 'Advanced V2 engine with selective zone quality scoring, structural alignment, and liquidity sweep detection. Highly selective.',
        'paper_only': False,
    },
    'supply_demand_pro': {
        'label': 'Supply & Demand PRO',
        'blurb': 'Combines Zone mechanics with UT Bot trailing signals (OPFX TASDIQ) and precise ATR-based Risk/Reward projection boxes.',
        'paper_only': False,
    },
}


@app.route('/api/set_strategy', methods=['POST'])
@subscription_required(_db)
def api_set_strategy():
    """Pick which strategy this account trades.

    Same guard as the mode switch: positions opened by the strategy being left
    are only ever managed by that strategy's code path, so switching while any
    are open would abandon them.
    """
    uid = g.user['id']
    want = (request.json or {}).get('strategy')
    if want not in STRATEGIES:
        return jsonify({'success': False, 'error': 'Unknown strategy.'}), 400

    st = db_instance.get_user_settings(uid) or {}
    current = st.get('strategy_mode') or 'supply_demand_v2'
    if current == want:
        return jsonify({'success': True, 'strategy_mode': want,
                        'message': 'Already on that strategy.'})

    open_now = [t for t in db_instance.get_open_trades(uid, include_paper=True)
                if (getattr(t, 'strategy', None) or 'supply_demand_v2') == current]
    if open_now:
        pairs = ', '.join(sorted({t.pair for t in open_now})[:5])
        return jsonify({
            'success': False,
            'error': f'You have {len(open_now)} open position(s) from your '
                     f'current strategy ({pairs}). Close them first — only '
                     f'that strategy knows how to manage them, so switching '
                     f'now would leave them unattended.'}), 400

    updates = {'strategy_mode': want, 'bot_enabled': False}
    if STRATEGIES[want]['paper_only'] and not st.get('paper_mode'):
        # Enforced here, not merely greyed out in the page.
        updates['paper_mode'] = True
    if STRATEGIES[want].get('real_only') and st.get('paper_mode'):
        # No simulated path exists for it, so paper would be a bot that looks
        # alive and can never place anything. Refuse rather than pretend.
        return jsonify({
            'success': False,
            'error': f'{STRATEGIES[want]["label"]} has no paper mode — it can '
                     f'only run on real money. Switch this account to real '
                     f'first, or pick a strategy that supports paper.'}), 400

    if not db_instance.update_user_settings(uid, **updates):
        return jsonify({'success': False, 'error': 'Could not save.'}), 500
    db_instance.log_action(uid, 'set_strategy', f'switched to {want}', _client_ip())

    msg = f'Switched to {STRATEGIES[want]["label"]}. Your bot is stopped — press Start when ready.'
    if updates.get('paper_mode'):
        msg = (f'Switched to {STRATEGIES[want]["label"]}, and moved to paper '
               f'mode: this strategy is not cleared for real money yet. '
               f'Your bot is stopped — press Start when ready.')
    return jsonify({'success': True, 'strategy_mode': want,
                    'paper_forced': bool(updates.get('paper_mode')),
                    'message': msg})


@app.route('/api/set_mode', methods=['POST'])
@subscription_required(_db)
def api_set_mode():
    """Switch this account between PAPER and REAL.

    Two guards, both about not stranding a book. Going REAL without a working
    key would leave the bot unable to act at all; switching while positions are
    open would abandon them, since each mode's positions are only ever managed
    by that mode's code path.
    """
    uid = g.user['id']
    want = (request.json or {}).get('mode')
    if want not in ('paper', 'real'):
        return jsonify({'success': False, 'error': 'Choose paper or real.'}), 400

    st = db_instance.get_user_settings(uid) or {}
    now_paper = bool(st.get('paper_mode'))
    want_paper = want == 'paper'
    if now_paper == want_paper:
        return jsonify({'success': True, 'paper_mode': want_paper,
                        'message': 'Already in that mode.'})

    # Only positions belonging to the mode being LEFT can be stranded by the
    # switch. A row left behind by a strategy this account no longer runs is
    # already orphaned — blocking on it would wedge the account out of
    # switching for ever, with no way to clear it from the UI.
    leaving_paper = now_paper
    at_risk = [t for t in db_instance.get_open_trades(uid, include_paper=True)
               if bool(getattr(t, 'is_paper', False)) == leaving_paper]
    if at_risk:
        kind = 'simulated' if now_paper else 'live'
        pairs = ', '.join(sorted({t.pair for t in at_risk})[:5])
        return jsonify({
            'success': False,
            'error': f'You have {len(at_risk)} open {kind} position(s) '
                     f'({pairs}). Close them before switching mode — each mode '
                     f'only manages its own positions, so switching now would '
                     f'leave them with nothing watching their stop.'}), 400

    if want_paper:
        strat = st.get('strategy_mode') or 'supply_demand_v2'
        if STRATEGIES.get(strat, {}).get('real_only'):
            return jsonify({
                'success': False,
                'error': f'{STRATEGIES[strat]["label"]} has no paper mode — it '
                         f'would look like it was running and never place '
                         f'anything. Pick a different strategy first.'}), 400

    if not want_paper:
        strat = st.get('strategy_mode') or 'supply_demand_v2'
        if STRATEGIES.get(strat, {}).get('paper_only'):
            return jsonify({
                'success': False,
                'error': f'{STRATEGIES[strat]["label"]} is not cleared for real '
                         f'money yet. Switch strategy first, or keep this '
                         f'account on paper.'}), 400
        if not st.get('api_key_enc'):
            return jsonify({
                'success': False,
                'error': 'Connect and verify your exchange API key before '
                         'switching to real money.'}), 400
        if not st.get('api_verified'):
            return jsonify({
                'success': False,
                'error': 'Your API key has not passed verification. '
                         'Reconnect it before trading real money.'}), 400
        refused = _live_refusal(g.user, 'set_mode')
        if refused:
            return refused

    # Stop the bot across the switch. The user restarts it deliberately in the
    # new mode rather than discovering it already running with real funds.
    ok = db_instance.update_user_settings(uid, paper_mode=want_paper,
                                          bot_enabled=False)
    if not ok:
        return jsonify({'success': False, 'error': 'Could not save the mode.'}), 500
    db_instance.log_action(uid, 'set_mode', f'switched to {want}', _client_ip())
    return jsonify({'success': True, 'paper_mode': want_paper,
                    'message': f'Switched to {want} mode. Your bot is stopped '
                               f'— press Start when you are ready.'})


LIVE_APPROVAL_MESSAGE = ('Live trading on this account needs admin approval. Request Live '
                         'access, then contact the admin on WhatsApp to get it approved. '
                         'Paper trading stays available in the meantime.')


def _engine_exchange():
    """The one exchange the trading engine runs for the whole platform."""
    return str(_cached_config().get('exchange', 'binance'))


def _live_exchange_status(exchange):
    """Whether Live can run on this exchange right now (accounts.live_exchange_status)."""
    return accounts.live_exchange_status(exchange, _cached_config(), _engine_exchange())


def _connected_exchange(uid, st=None):
    """Exchange of this user's ONE active connection, or None. A key stored
    before the registry existed belongs to the engine's exchange."""
    st = st if st is not None else (db_instance.get_user_settings(uid) or {})
    if not st.get('api_key_enc'):
        return None
    cred = accounts.active_credential(db_instance, uid)
    return (cred or {}).get('exchange') or _engine_exchange()


def _exchange_payload(user, st=None):
    """The user's exchange choice and what belongs to it. Instructions and
    the contact are for the SELECTED exchange only; nothing from the other
    exchanges is included."""
    uid = user['id']
    connected = _connected_exchange(uid, st)
    selected = connected or accounts.selected_exchange(db_instance, uid)
    if st is None:
        st = db_instance.get_user_settings(uid) or {}
    out = {'options': accounts.exchange_options(), 'selected': selected, 'connected': connected,
           # which of the selectable exchanges can run Live on this platform now
           'live_exchanges': {o['id']: _live_exchange_status(o['id'])['available']
                              for o in accounts.exchange_options()},
           'label': None, 'instructions': [], 'contact': None, 'live_available': None,
           'live_unavailable_reason': None, 'platform_guide': False,
           'verified': bool(connected and st.get('api_verified'))}
    if selected:
        status = _live_exchange_status(selected)
        out['label'] = accounts.EXCHANGES[selected]['label']
        out['instructions'] = accounts.EXCHANGE_GUIDE[selected]
        out['contact'] = accounts.admin_contact(selected, user['email'])
        out['live_available'] = status['available']
        out['live_unavailable_reason'] = status['message']
        # The linked step-by-step guide is written for the platform exchange.
        out['platform_guide'] = selected == _engine_exchange()
    return out


def _live_payload(user):
    """Live-approval state for the UI: status, whether Live is allowed, and
    how to reach the admin for the exchange this user selected."""
    state = accounts.live_state(db_instance, user)
    selected = _connected_exchange(user['id']) or accounts.selected_exchange(db_instance, user['id'])
    state['exchange'] = selected
    state['whatsapp'] = accounts.admin_contact(selected, user['email']) if selected else None
    state['message'] = None if state['allowed'] else LIVE_APPROVAL_MESSAGE
    return state


def _live_refusal(user, where):
    """The server-side Live gate. None when this account may trade real
    money; otherwise the response to return. Every path that can put an
    account into Live, or start a Live bot, goes through here.

    Two independent checks: the account is entitled to Live (admin, confirmed
    paid plan, or an approved trial), and its exchange has live execution on
    this platform (Binance and Gate.io; see accounts.live_exchange_status). A
    key is only ever handed to its own exchange's adapter."""
    state = _live_payload(user)
    if not state['allowed']:
        db_instance.log_action(user['id'], 'live_blocked',
                               f"user={user['id']} at={where} status={state['status']}", _client_ip())
        return jsonify({'success': False, 'code': 'live_approval_required',
                        'live': state, 'error': LIVE_APPROVAL_MESSAGE}), 403
    exchange = state['exchange'] or _engine_exchange()
    status = _live_exchange_status(exchange)
    if not status['available']:
        db_instance.log_action(user['id'], 'live_blocked',
                               f"user={user['id']} at={where} exchange={exchange} "
                               f"not live-enabled ({status['code']})", _client_ip())
        return jsonify({'success': False, 'code': 'live_exchange_unavailable', 'live': state,
                        'reason': status['code'], 'error': status['message']}), 409
    return None


@app.route('/api/exchange_select', methods=['POST'])
@subscription_required(_db)
def api_exchange_select():
    """Choose the one exchange this account works with: Binance, MEXC or
    Gate.io. While a connection is active the choice cannot move to another
    exchange; the active one has to be removed first."""
    uid = g.user['id']
    want = str((request.json or {}).get('exchange') or '').lower()
    if want not in accounts.EXCHANGES:
        return jsonify({'success': False, 'error': 'Choose Binance, MEXC or Gate.io.'}), 400
    connected = _connected_exchange(uid)
    if connected and connected != want:
        return jsonify({'success': False, 'code': 'exchange_active',
                        'error': f"{accounts.EXCHANGES[connected]['label']} is your active exchange. "
                                 f"Remove that connection before choosing "
                                 f"{accounts.EXCHANGES[want]['label']}: only one exchange can be "
                                 f"connected at a time."}), 409
    if accounts.selected_exchange(db_instance, uid) != want:
        if not accounts.select_exchange(db_instance, uid, want):
            return jsonify({'success': False, 'error': 'Could not save your choice.'}), 500
        db_instance.log_action(uid, 'select_exchange', f'user={uid} exchange={want}', _client_ip())
    return jsonify({'success': True, 'exchange': _exchange_payload(g.user)})


@app.route('/api/live_request', methods=['GET', 'POST'])
@subscription_required(_db)
def api_live_request():
    """GET: this account's Live-approval state. POST: ask for Live access
    (status becomes LIVE_REQUESTED; an admin approves or rejects it)."""
    if request.method == 'POST':
        res = accounts.request_live(db_instance, g.user, _client_ip())
        if not res['ok']:
            return jsonify({'success': False, 'error': res['error'],
                            'live': _live_payload(g.user)}), 400
    return jsonify({'success': True, 'live': _live_payload(g.user)})


def _safe_blocker(st):
    """The one message shown wherever SAFE blocks this account."""
    return (f"Safety gate is active: {st.get('safe_mode_reason') or 'review needed'}. "
            "Resolve the issue, then send /resume to the Telegram bot — the bot "
            "cannot be started from the dashboard until then.")


def _viewer_paper_track(uid):
    """(is_paper, strategy) for the account being viewed.

    A paper account has no real trades at all, so every real-money-scoped API
    renders it an empty page — which reads to the user as "the bot is broken".
    Showing a paper user their OWN simulated book is not the pollution the
    REAL_ONLY rule guards against: that rule keeps simulated money out of
    platform figures, other people's data, and real risk decisions. None of
    those is this. Responses carry `paper: true` so the UI can label it.
    """
    if not db_instance or uid is None:
        return False, None
    st = db_instance.get_user_settings(uid) or {}
    return bool(st.get('paper_mode')), (st.get('strategy_mode') or 'supply_demand_v2')


@app.route('/api/my_paper', methods=['GET'])
@subscription_required(_db)
def api_my_paper():
    """The caller's own paper track — equity, record and open book."""
    uid = _scope_uid()
    paper, strategy = _viewer_paper_track(uid)
    if not paper:
        return jsonify({'paper': False})

    closed = db_instance.strategy_trades(uid, strategy, True, limit=200)
    start = paper_start_equity(strategy)
    # Equity comes from the SAME helper the engine sizes with, which sums every
    # closed row. Deriving it from `closed` would silently stop matching once a
    # track passed the 200-row display limit — the dashboard would report an
    # equity the bot is not trading from.
    equity = db_instance.paper_momentum_equity(uid, start, strategy=strategy)
    pnl = round(equity - start, 4)
    wins = sum(1 for t in closed if (t['pnl'] or 0) > 0)
    today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    today_pnl = sum(float(t['pnl'] or 0) for t in closed
                    if (t['exit_time'] or '')[:10] == today)
    openrows = [t for t in db_instance.get_open_trades(user_id=uid,
                                                       include_paper=True)
                if (getattr(t, 'strategy', None) or 'supply_demand_v2') == strategy
                and getattr(t, 'is_paper', False)]

    # Running PnL on the open book. Prices come from the platform's PUBLIC
    # market data — a paper account has no key of its own and needs none, since
    # this is a quote, not an account query.
    live = {}
    for t in openrows:
        try:
            px = cached_price(t.pair)
            if not px or px <= 0:
                continue
            d = 1.0 if t.side == 'LONG' else -1.0

            # The simulation exits at the stop or the target, so price beyond
            # either is money this trade will never see. Showing the raw
            # ticker would report a -20% position that is going to be booked
            # at its -5% stop the moment the candle closes. Clamp to the
            # bracket, and say the exit is already decided.
            hit_stop = bool(t.stop_loss) and (
                px >= t.stop_loss if t.side == 'SHORT' else px <= t.stop_loss)
            hit_target = bool(t.take_profit) and (
                px <= t.take_profit if t.side == 'SHORT' else px >= t.take_profit)
            # Stop first when both are somehow past: the pessimistic read is
            # the one manage_paper takes too.
            if hit_stop:
                fill, pending = t.stop_loss, 'Stop Loss'
            elif hit_target:
                fill, pending = t.take_profit, 'Take Profit'
            else:
                fill, pending = px, None

            live[t.pair] = {
                'price': px,
                'pnl': round((fill - t.entry_price) * t.amount * d, 4),
                'pnl_pct': round((fill - t.entry_price) / t.entry_price * 100 * d, 2),
                # Set when the bracket has already been passed and the exit is
                # only waiting for the candle to close.
                'pending': pending,
            }
        except Exception:
            continue
    unrealised = round(sum(v['pnl'] for v in live.values()), 4)

    # Equity curve, oldest first, so the paper view can plot its own history
    # without ever touching the real-money chart. The drawdown and streak are
    # computed on the way through — they are the numbers that decide whether a
    # strategy is survivable, and a total return hides both.
    curve, running, peak, max_dd = [], start, start, 0.0
    streak = worst_streak = 0
    win_streak = best_win_streak = 0
    for c in sorted(closed, key=lambda x: x['exit_time'] or ''):
        p = float(c['pnl'] or 0)
        running += p
        peak = max(peak, running)
        if peak > 0:
            max_dd = max(max_dd, (peak - running) / peak * 100)
        if p < 0:
            streak += 1
            win_streak = 0
            worst_streak = max(worst_streak, streak)
        else:
            win_streak += 1
            streak = 0
            best_win_streak = max(best_win_streak, win_streak)
        curve.append({'t': c['exit_time'], 'equity': round(running, 4)})

    # Where the account stands against its own high-water mark right now.
    current_dd = round((peak - running) / peak * 100, 2) if peak > 0 else 0.0

    return jsonify({
        'paper': True, 'strategy': strategy,
        'start_equity': start, 'equity': round(equity, 2),
        'pnl': round(pnl, 4), 'pnl_pct': round(pnl / start * 100, 2) if start else 0,
        'today_pnl': round(today_pnl, 4),
        'unrealised': unrealised,
        # equity + what the open book is currently worth
        'equity_live': round(equity + unrealised, 2),
        'closed': len(closed), 'wins': wins,
        'win_rate': round(wins / len(closed) * 100, 1) if closed else None,
        'max_drawdown': round(max_dd, 2),
        'current_drawdown': current_dd,
        'peak_equity': round(peak, 2),
        'worst_losing_streak': worst_streak,
        'best_winning_streak': best_win_streak,
        'open': [{'pair': t.pair, 'side': t.side, 'entry': t.entry_price,
                  'stop': t.stop_loss, 'target': t.take_profit,
                  'price': (live.get(t.pair) or {}).get('price'),
                  'pnl': (live.get(t.pair) or {}).get('pnl'),
                  'pnl_pct': (live.get(t.pair) or {}).get('pnl_pct'),
                  'pending': (live.get(t.pair) or {}).get('pending'),
                  'entry_time': t.entry_time.isoformat() if t.entry_time else None}
                 for t in openrows],
        'max_open': (db_instance.get_user_settings(uid) or {}).get('max_open_trades'),
        'curve': curve,
        'recent': closed[:30],
    })


def _start_of_today_utc():
    """Midnight UTC today, naive - DateTime columns come back naive (UTC-valued)."""
    return datetime.now(timezone.utc).replace(hour=0, minute=0, second=0,
                                              microsecond=0, tzinfo=None)


def _dashboard_trades(uid, paper, strategy):
    """The dashboard's book for ONE account: every OPEN position, whatever day
    it opened, plus every trade CLOSED today (UTC) judged by its exit time.

    The old source (get_todays_trades) selected by entry time, so a trade
    opened yesterday and closed today never appeared under "Closed today".
    Real and paper rows are never mixed: `paper` picks one kind, and a paper
    view shows only its own strategy's track.
    """
    from sqlalchemy import and_, or_
    from database.models import Trade
    if uid is None:
        return []
    session = db_instance.get_session()
    try:
        q = session.query(Trade).filter(Trade.user_id == uid)
        if paper:
            q = q.filter(Trade.is_paper == True)  # noqa: E712
        else:
            q = q.filter((Trade.is_paper == False) | (Trade.is_paper.is_(None)))  # noqa: E712
        rows = q.filter(or_(Trade.status == 'OPEN',
                            and_(Trade.status == 'CLOSED',
                                 Trade.exit_time >= _start_of_today_utc()))).all()
        if paper:
            rows = [t for t in rows if (t.strategy or 'supply_demand_v2') == strategy]
        rows.sort(key=lambda t: t.entry_time or datetime.min, reverse=True)
        return rows
    finally:
        db_instance.Session.remove()


@app.route('/api/trades', methods=['GET'])
@subscription_required(_db)
def get_trades():
    if not db_instance:
        return jsonify([])
    uid = _scope_uid()
    paper, strategy = _viewer_paper_track(uid)
    trades = _dashboard_trades(uid, paper, strategy)

    trade_list = []
    for t in trades:
        current_pnl = t.pnl
        current_price = None
        if t.status == 'OPEN' and exchange_instance:
            try:
                ticker = exchange_instance.fetch_ticker(t.pair)
                if ticker and 'last' in ticker:
                    current_price = float(ticker['last'])
                    if t.side == 'LONG':
                        current_pnl = (current_price - t.entry_price) * t.amount
                    else:
                        current_pnl = (t.entry_price - current_price) * t.amount
            except Exception as e:
                pass

        trade_list.append({
            'id': t.id, 'pair': t.pair, 'side': t.side, 'amount': t.amount,
            'entry_price': t.entry_price, 'exit_price': t.exit_price, 'pnl': current_pnl,
            'status': t.status, 'entry_time': t.entry_time.isoformat() if t.entry_time else None,
            'exit_time': t.exit_time.isoformat() if t.exit_time else None,
            'current_price': current_price,
            'stop_loss': t.stop_loss, 'take_profit': t.take_profit,
            'entry_atr': getattr(t, 'entry_atr', None),
            'exit_reason': getattr(t, 'exit_reason', None),
            'paper': bool(getattr(t, 'is_paper', False)),
        })

    return jsonify(trade_list)

@app.route('/api/resting_orders', methods=['GET'])
@subscription_required(_db)
def api_resting_orders():
    """This account's resting LIVE entry orders: trades in PENDING, i.e. limit
    orders on Binance waiting for price to come back to their zone.

    Real orders only - they exist on the exchange whatever mode the account
    is viewed in, so they are listed in paper mode too. Every per-order value
    comes from the account's own DB row. `order_margin` is Binance's own figure
    for the initial margin held by ALL of the account's open orders, read with
    the account's own key; it is null (with a reason) when it cannot be read.
    """
    from database.models import Trade
    uid = _scope_uid()
    if uid is None:
        return jsonify({'error': 'Not signed in'}), 401
    paper, _ = _viewer_paper_track(uid)

    def iso(d):
        return d.isoformat() if d else None

    session = db_instance.get_session()
    try:
        rows = (session.query(Trade)
                .filter(Trade.user_id == uid, Trade.status == 'PENDING',
                        (Trade.is_paper == False) | (Trade.is_paper.is_(None)))  # noqa: E712
                .order_by(Trade.entry_time.desc()).all())
        orders = [{
            'id': t.id, 'pair': t.pair, 'side': t.side, 'status': t.status,
            'price': t.entry_price, 'amount': t.amount,
            'notional': (round(t.entry_price * t.amount, 4)
                         if t.entry_price is not None and t.amount is not None else None),
            'stop_loss': t.stop_loss, 'take_profit': t.take_profit,
            'order_id': t.entry_order_id, 'strategy': t.strategy,
            'placed_at': iso(t.entry_time),
        } for t in rows]
    finally:
        db_instance.Session.remove()

    out = {'paper': paper, 'orders': orders, 'order_margin': None, 'order_margin_error': None}
    if orders:
        try:
            ex = _user_exchange(uid)
            if not ex:
                out['order_margin_error'] = 'No exchange connected.'
            else:
                if getattr(ex, 'exchange_id', 'binance') == 'gateio':
                    out['order_margin'] = float(ex.get_margin_snapshot()['order_margin'])
                else:
                    info = (ex.exchange.fetch_balance() or {}).get('info') or {}
                    v = info.get('totalOpenOrderInitialMargin')
                    if v in (None, ''):
                        out['order_margin_error'] = 'Binance did not report open-order margin.'
                    else:
                        out['order_margin'] = float(v)
        except Exception as e:
            logger.warning(f"[user {uid}] open-order margin read failed: {e}")
            out['order_margin_error'] = 'Could not read margin from the exchange.'
    return jsonify(out)


# The live margin budget the engine enforces before sending any entry
# (core/supply_demand.py run_live). Same keys and same fallbacks as main.py
# passes them; the dashboard only reads them to explain the engine's decision.
MARGIN_LIMIT_DEFAULTS = {'max_margin_utilization_pct': 50.0, 'max_margin_per_trade_pct': 10.0,
                         'margin_reserve_pct': 5.0}
MARGIN_REASON_CODES = ('MARGIN_PER_TRADE_CAP', 'MARGIN_CAP', 'INSUFFICIENT_AVAILABLE_MARGIN',
                       'MARGIN_SNAPSHOT_UNAVAILABLE')


def _margin_limits():
    risk = (_cached_config().get('risk') or {})
    return {k: float(risk.get(k, d)) for k, d in MARGIN_LIMIT_DEFAULTS.items()}


@app.route('/api/margin_status', methods=['GET'])
@subscription_required(_db)
def api_margin_status():
    """Why this account's bot is (or is not) opening new live entries right
    now, in the engine's own terms: account margin from Binance (the caller's
    own key) against the live margin budget. Nothing here changes anything."""
    from database.models import SignalEvent
    uid = _scope_uid()
    if uid is None:
        return jsonify({'error': 'Not signed in'}), 401
    paper, _ = _viewer_paper_track(uid)
    limits = _margin_limits()
    out = {'applies': False, 'paper': paper, 'limits': limits, 'entries_paused': False,
           'reason_code': None, 'reason_text': None, 'snapshot': None, 'error': None,
           'last_rejection': None}

    # The account's latest margin rejection in the last 24 h, in plain words.
    session_ = db_instance.get_session()
    try:
        since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=24)
        ev = (session_.query(SignalEvent)
              .filter(SignalEvent.user_id == uid, SignalEvent.timestamp >= since,
                      SignalEvent.rejection_reason.isnot(None))
              .order_by(SignalEvent.id.desc()).limit(50).all())
        for e in ev:
            if str(e.rejection_reason).startswith(MARGIN_REASON_CODES):
                out['last_rejection'] = {'symbol': e.symbol,
                                         'at': e.timestamp.isoformat() if e.timestamp else None,
                                         'text': plain_reason(e.rejection_reason)}
                break
    finally:
        db_instance.Session.remove()

    if paper:
        return jsonify(out)          # the live budget does not apply to the paper track
    ex = _user_exchange(uid)
    if not ex:
        return jsonify(out)          # nothing connected: no live entries either way
    out['applies'] = True
    ex_label = accounts.EXCHANGES.get(getattr(ex, 'exchange_id', None), {}).get('label', 'Binance')
    try:
        if getattr(ex, 'exchange_id', 'binance') == 'gateio':
            snap = dict(ex.get_margin_snapshot())      # same four figures, normalised
        else:
            info = (ex.exchange.fetch_balance() or {}).get('info') or {}
            snap = {}
            for key, field in (('wallet', 'totalWalletBalance'), ('available', 'availableBalance'),
                               ('position_margin', 'totalPositionInitialMargin'),
                               ('order_margin', 'totalOpenOrderInitialMargin')):
                v = info.get(field)
                if v in (None, ''):
                    raise ValueError(f'{field} missing from the balance reply')
                snap[key] = float(v)
    except Exception as e:
        out['error'] = public_error(e, context='margin status', uid=uid, exchange=ex_label)
        return jsonify(out)

    w = snap['wallet']
    used = snap['position_margin'] + snap['order_margin']
    cap = w * limits['max_margin_utilization_pct'] / 100.0
    reserve = w * limits['margin_reserve_pct'] / 100.0
    snap.update({'used': round(used, 4), 'cap': round(cap, 4), 'cap_left': round(cap - used, 4),
                 'reserve': round(reserve, 4), 'spendable': round(snap['available'] - reserve, 4),
                 'per_trade_max': round(w * limits['max_margin_per_trade_pct'] / 100.0, 4),
                 'used_pct': round(used / w * 100.0, 1) if w > 0 else None})
    out['snapshot'] = snap
    if w <= 0:
        out.update(entries_paused=True, reason_code='MARGIN_SNAPSHOT_UNAVAILABLE',
                   reason_text=f'{ex_label} reports no wallet balance, so the bot opens no new trades.')
    elif snap['cap_left'] <= 0:
        out.update(entries_paused=True, reason_code='MARGIN_CAP',
                   reason_text=(f"Open positions and resting orders already use "
                                f"{snap['used_pct']:.0f}% of your wallet; the bot opens new trades "
                                f"only while margin in use is below "
                                f"{limits['max_margin_utilization_pct']:.0f}%."))
    elif snap['spendable'] <= 0:
        out.update(entries_paused=True, reason_code='INSUFFICIENT_AVAILABLE_MARGIN',
                   reason_text=(f"Binance shows too little free margin after the "
                                f"{limits['margin_reserve_pct']:.0f}% safety reserve the bot keeps."))
    return jsonify(out)


@app.route("/api/control", methods=["POST"])
@admin_required(_db)
def control_bot():
    """Platform kill switch (admin only): 'paused' stops new trading for every
    account, 'running' resumes it. Driven from Admin > Platform trading."""
    if not db_instance:
        return jsonify({'success': False})
    action = (request.get_json(silent=True) or {}).get('action')
    if action in ['running', 'paused']:
        db_instance.set_bot_state(action)
        db_instance.log_action(g.user['id'], 'platform_' + action, ip=_client_ip())
        return jsonify({'success': True, 'state': db_instance.get_bot_state()})
    return jsonify({'success': False, 'error': 'Unknown action.'}), 400

@app.route('/api/close_all', methods=['POST'])
@subscription_required(_db)
def close_all_positions():
    """Emergency close for the signed-in user's own positions.

    Deliberately scoped to one account: the previous version iterated every
    user's open trades and tried to close them through the platform's own
    exchange connection, then paused the whole platform. On a multi-user
    install that is both wrong and dangerous.
    """
    return my_close_all()

@app.route('/reports')
@subscription_required(_db)
def reports():
    return render_template('reports.html', branding=get_branding(),
                           mode=get_current_mode(), user=g.user)

@app.route('/api/daily_report', methods=['GET'])
@subscription_required(_db)
def api_daily_report():
    if not db_instance:
        return jsonify([])
    return jsonify(db_instance.get_daily_reports(user_id=_scope_uid()))

@app.route('/api/full_report', methods=['GET'])
@subscription_required(_db)
def api_full_report():
    if not db_instance:
        return jsonify({})
    return jsonify(db_instance.get_full_report(user_id=_scope_uid()))

@app.route('/api/pair_breakdown', methods=['GET'])
@subscription_required(_db)
def api_pair_breakdown():
    if not db_instance:
        return jsonify([])
    return jsonify(db_instance.get_pair_breakdown(user_id=_scope_uid()))


# ──────────────────────────────────────────────
# Strategy lab — paper tracks and stored backtests
# ──────────────────────────────────────────────
LAB_RESULTS_PATH = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), 'scratch', 'lab_results.json')


@app.route('/lab')
@admin_required(_db)
def lab_page():
    return render_template('lab.html', branding=get_branding(),
                           mode=get_current_mode(), user=g.user)


@app.route('/api/lab', methods=['GET'])
@admin_required(_db)
def api_lab():
    """Every strategy track, paper and real, plus the stored backtest run.

    Admin only, deliberately: paper equity is a notional stake, and putting it
    anywhere a subscriber could read it next to real balances would be
    actively misleading about money that does not exist.
    """
    if not db_instance:
        return jsonify({'tracks': [], 'backtest': None})

    tracks = []
    for u in db_instance.list_trading_roster():
        uid = u['id']
        st = db_instance.get_user_settings(uid) or {}
        mode = st.get('strategy_mode') or 'supply_demand_v2'
        paper = bool(st.get('paper_mode'))

        openrows = [t for t in db_instance.get_open_trades(
            user_id=uid, include_paper=True)
            if (getattr(t, 'strategy', None) or 'supply_demand_v2') == mode]
        closed = db_instance.strategy_trades(uid, mode, paper, limit=200)

        pnl = sum(float(t['pnl'] or 0) for t in closed)
        wins = sum(1 for t in closed if (t['pnl'] or 0) > 0)
        start = 100.0
        tracks.append({
            'user_id': uid, 'email': u['email'], 'strategy': mode,
            'paper': paper, 'bot_enabled': bool(u['bot_enabled']),
            'has_key': bool(u['api_connected']),
            'closed': len(closed), 'wins': wins,
            'win_rate': round(wins / len(closed) * 100, 1) if closed else None,
            'pnl': round(pnl, 4),
            'equity': round(start + pnl, 2) if paper else None,
            'start_equity': start if paper else None,
            'open': [{'pair': t.pair, 'side': t.side,
                      'entry': t.entry_price, 'stop': t.stop_loss,
                      'target': t.take_profit,
                      'notional': round(float(t.amount) * float(t.entry_price), 2)}
                     for t in openrows],
            'recent': closed[:15],
        })

    backtest = None
    try:
        with open(LAB_RESULTS_PATH) as f:
            backtest = json.load(f)
    except FileNotFoundError:
        pass
    except Exception as e:
        logger.error(f"could not read lab results: {e}")

    return jsonify({'tracks': tracks, 'backtest': backtest})


# ──────────────────────────────────────────────
# Admin panel
# ──────────────────────────────────────────────
@app.route('/admin')
@admin_required(_db)
def admin():
    ai_key = db_instance.get_meta('gemini_api_key')
    return render_template('admin.html', branding=get_branding(), mode=get_current_mode(),
                           user=g.user, stats=db_instance.platform_stats(),
                           users=_admin_user_rows(), plans=PLANS,
                           plan_labels=PLAN_LABELS, exchanges=accounts.EXCHANGES,
                           price=accounts.PRICE_USD, mail_ready=mailer.configured(),
                           payment_methods=accounts.PAYMENT_METHODS,
                           usdt_networks=accounts.USDT_NETWORKS,
                           super_admin_id=accounts.super_admin_id(db_instance),
                           coupons=db_instance.list_coupons(),
                           redemptions=db_instance.coupon_redemptions(limit=15),
                           ai_key_set=bool(ai_key),
                           platform_status=db_instance.get_bot_state())


def _admin_user_rows():
    """db.list_users() plus the account-system fields (trial dates, Live
    approval, exchange connection, Telegram). Carries no secrets."""
    extra = accounts.admin_overview(db_instance)
    return [{**u, **extra.get(u['id'], {})} for u in db_instance.list_users()]


def _admin_target(data):
    """(target_user, None) for an admin action on another account, or
    (None, error_response). Applies the admin / super-admin rules."""
    try:
        uid = int((data or {}).get('user_id'))
    except (TypeError, ValueError):
        return None, (jsonify({'success': False, 'error': 'Missing user.'}), 400)
    target = db_instance.get_user(uid)
    if not target:
        return None, (jsonify({'success': False, 'error': 'No such user.'}), 404)
    why = accounts.may_manage(db_instance, g.user, target)
    if why:
        return None, (jsonify({'success': False, 'error': why}), 403)
    return target, None


@app.route('/admin/api/live', methods=['POST'])
@admin_required(_db)
def admin_live():
    """Approve, reject or revoke Live access. Actor and time are stored
    with the decision and in the audit log."""
    data = request.json or {}
    target, err = _admin_target(data)
    if err:
        return err
    uid, action = target['id'], data.get('action')
    if action == 'revoke':
        if accounts.has_paid(db_instance, uid):
            return jsonify({'success': False,
                            'error': 'This account has paid access, so Live does not depend on '
                                     'approval. Suspend the account to stop it trading.'}), 409
        st = db_instance.get_user_settings(uid) or {}
        if not st.get('paper_mode') and accounts.open_live_trades(db_instance, uid):
            return jsonify({'success': False,
                            'error': 'This account has open real-money positions. Have them '
                                     'closed first, or suspend the account (its positions keep '
                                     'their exchange stops).'}), 409
    res = accounts.decide_live(db_instance, uid, action, g.user['id'],
                               (data.get('note') or '').strip() or None, _client_ip())
    if not res['ok']:
        return jsonify({'success': False, 'error': res['error']}), 400
    if action == 'revoke':
        # Revoking must end Live, not just relabel it: back to paper, stopped.
        db_instance.update_user_settings(uid, paper_mode=True, bot_enabled=False)
    return jsonify({'success': True, 'status': res['status']})


@app.route('/admin/api/trial', methods=['POST'])
@admin_required(_db)
def admin_trial():
    """Trial override: grant a fresh trial, cancel one, or release this
    account's identities so they may claim a trial again."""
    data = request.json or {}
    target, err = _admin_target(data)
    if err:
        return err
    action = data.get('action')
    if action not in ('grant', 'cancel', 'release'):
        return jsonify({'success': False, 'error': 'Unknown action.'}), 400
    ok = accounts.admin_trial(db_instance, target['id'], action, g.user['id'], _client_ip())
    return jsonify({'success': bool(ok)})


@app.route('/admin/api/exchange', methods=['GET', 'POST'])
@admin_required(_db)
def admin_exchange():
    """Review (GET ?user_id=) or remove (POST) a user's exchange connection.
    Only fingerprints are ever shown."""
    if request.method == 'GET':
        uid = request.args.get('user_id', type=int)
        if not uid or not db_instance.get_user(uid):
            return jsonify({'success': False, 'error': 'No such user.'}), 404
        st = db_instance.get_user_settings(uid) or {}
        cred = accounts.active_credential(db_instance, uid) or {}
        return jsonify({'success': True, 'connected': bool(st.get('api_key_enc')),
                        'verified': bool(st.get('api_verified')),
                        'selected': accounts.selected_exchange(db_instance, uid),
                        'exchange': _connected_exchange(uid, st),
                        'fingerprint': (cred.get('fingerprint') or '')[:12] or None,
                        'history': [e for e in accounts.audit_for(db_instance, uid, limit=200)
                                    if e['action'] in EXCHANGE_AUDIT_ACTIONS]})
    data = request.json or {}
    target, err = _admin_target(data)
    if err:
        return err
    uid = target['id']
    if data.get('action') != 'disconnect':
        return jsonify({'success': False, 'error': 'Unknown action.'}), 400
    if accounts.open_live_trades(db_instance, uid) and not data.get('force'):
        return jsonify({'success': False, 'code': 'open_positions',
                        'error': 'This account has open real-money positions. Removing the key '
                                 'leaves them managed only by their exchange stops.'}), 409
    db_instance.update_user_settings(uid, bot_enabled=False, api_key_enc=None,
                                     api_secret_enc=None, api_verified=False)
    previous = accounts.record_disconnect(db_instance, uid) or {}
    db_instance.log_action(g.user['id'], 'admin_exchange_disconnect',
                           f"user={uid} exchange={previous.get('exchange') or '-'} "
                           f"force={bool(data.get('force'))}", _client_ip())
    return jsonify({'success': True})


EXCHANGE_AUDIT_ACTIONS = {'select_exchange', 'connect_exchange', 'connect_exchange_refused',
                          'replace_exchange_credential', 'replace_exchange_credential_refused',
                          'disconnect_exchange', 'disconnect_exchange_refused',
                          'admin_exchange_disconnect'}


@app.route('/admin/api/payment', methods=['POST'])
@admin_required(_db)
def admin_payment():
    """Confirm or reject a payment a user reported. Confirming starts the
    $20 plan and is what makes the account PAID; nothing else does."""
    data = request.json or {}
    try:
        pid = int(data.get('payment_id'))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'error': 'Missing payment.'}), 400
    res = accounts.decide_payment(db_instance, pid, data.get('action'), g.user['id'], _client_ip())
    if not res['ok']:
        return jsonify({'success': False, 'error': res['error']}), 400
    return jsonify({'success': True})


@app.route('/admin/api/verify_email', methods=['POST'])
@admin_required(_db)
def admin_verify_email():
    """Verify a user's email by hand (for example when the message did not
    arrive). Starts the trial exactly as the emailed link would."""
    target, err = _admin_target(request.json or {})
    if err:
        return err
    res = accounts.complete_verification(db_instance, target['id'], actor_id=g.user['id'],
                                         ip=_client_ip())
    return jsonify({'success': res['verified'], 'trial_started': res['trial']})


@app.route('/admin/api/delete_user', methods=['POST'])
@admin_required(_db)
def admin_delete_user():
    """Soft delete (see accounts.delete_user). Restore puts the account back
    without its exchange key or subscription."""
    target, err = _admin_target(request.json or {})
    if err:
        return err
    uid = target['id']
    if accounts.open_live_trades(db_instance, uid):
        return jsonify({'success': False,
                        'error': 'This account has open real-money positions. Have them closed '
                                 'before deleting it.'}), 409
    if not accounts.delete_user(db_instance, uid, g.user['id'], _client_ip()):
        return jsonify({'success': False, 'error': 'Could not delete the account.'}), 500
    revoke_sessions(db_instance, uid)
    return jsonify({'success': True})


@app.route('/admin/api/audit', methods=['GET'])
@admin_required(_db)
def admin_audit():
    uid = request.args.get('user_id', type=int)
    if not uid or not db_instance.get_user(uid):
        return jsonify({'success': False, 'error': 'No such user.'}), 404
    return jsonify({'success': True, 'entries': accounts.audit_for(db_instance, uid)})


@app.route('/admin/terminal')
@admin_required(_db)
def admin_terminal():
    open_trades = db_instance.get_open_trades() or []
    return render_template('admin_terminal.html', stats=db_instance.platform_stats(),
                           open_trades=open_trades,
                           platform_status=db_instance.get_bot_state())


@app.route('/admin/api/grant', methods=['POST'])
@admin_required(_db)
def admin_grant():
    data = request.json or {}
    uid = data.get('user_id')
    plan = data.get('plan', 'monthly')
    days = int(data.get('days') or PLANS.get(plan, {}).get('days', 30))
    amount = float(data.get('amount') or PLANS.get(plan, {}).get('price', 0))
    if not uid:
        return jsonify({'success': False, 'error': 'Missing user.'}), 400
    note = f'Granted by {g.user["email"]}'
    if plan != 'trial' and amount > 0:
        # The admin is recording a payment they confirmed themselves.
        ok = accounts.grant_paid(db_instance, uid, note, days, amount)
    else:
        ok = db_instance.grant_subscription(uid, plan, days, amount, notes=note)
    db_instance.log_action(g.user['id'], 'grant_subscription',
                           f'user={uid} plan={plan} days={days} amount={amount:g}', _client_ip())
    return jsonify({'success': ok})


@app.route('/admin/api/revoke', methods=['POST'])
@admin_required(_db)
def admin_revoke():
    uid = (request.json or {}).get('user_id')
    if not uid:
        return jsonify({'success': False, 'error': 'Missing user.'}), 400
    ok = db_instance.revoke_subscriptions(uid)
    accounts.clear_paid(db_instance, uid)
    db_instance.log_action(g.user['id'], 'revoke_subscription', f'user={uid}', _client_ip())
    return jsonify({'success': ok})


@app.route('/admin/api/status', methods=['POST'])
@admin_required(_db)
def admin_set_status():
    data = request.json or {}
    status = data.get('status')
    try:
        uid = int(data.get('user_id'))
    except (TypeError, ValueError):
        uid = None
    if not uid or status not in ('active', 'suspended'):
        return jsonify({'success': False, 'error': 'Invalid request.'}), 400
    if uid == g.user['id']:
        return jsonify({'success': False, 'error': 'You cannot suspend your own account.'}), 400
    target = db_instance.get_user(uid)
    if not target:
        return jsonify({'success': False, 'error': 'No such user.'}), 404
    why = accounts.may_manage(db_instance, g.user, target)
    if why:
        return jsonify({'success': False, 'error': why}), 403
    ok = db_instance.set_user_status(uid, status)
    if ok and status != 'active':
        revoke_sessions(db_instance, uid)
    db_instance.log_action(g.user['id'], 'set_user_status', f'user={uid} -> {status}',
                           _client_ip())
    return jsonify({'success': ok})


@app.route('/api/redeem', methods=['POST'])
@login_required(_db)
def redeem_coupon():
    code = (request.json or {}).get('code', '')
    res = db_instance.redeem_coupon(g.user['id'], code)
    if res['ok']:
        db_instance.log_action(g.user['id'], 'redeem_coupon',
                               f"{res['code']} (+{res['days']}d)", _client_ip())
        return jsonify({'success': True, 'days': res['days'], 'code': res['code']})
    return jsonify({'success': False, 'error': res['error']}), 400


@app.route('/admin/api/coupons', methods=['GET'])
@admin_required(_db)
def admin_list_coupons():
    def iso(d):
        return d.isoformat() if d else None
    return jsonify({
        'coupons': [{**c, 'expires_at': iso(c['expires_at'])}
                    for c in db_instance.list_coupons()],
        'redemptions': [{**r, 'redeemed_at': iso(r['redeemed_at'])}
                        for r in db_instance.coupon_redemptions()],
    })


@app.route('/admin/api/coupon', methods=['POST'])
@admin_required(_db)
def admin_create_coupon():
    d = request.json or {}
    expires_at = None
    days_valid = d.get('valid_days')
    if days_valid:
        try:
            expires_at = datetime.now(timezone.utc) + timedelta(days=int(days_valid))
        except (TypeError, ValueError):
            return jsonify({'success': False, 'error': 'Validity must be a whole number of days.'}), 400
    res = db_instance.create_coupon(
        code=d.get('code'), kind=d.get('kind', 'free_days'), value=d.get('value'),
        plan=d.get('plan', 'monthly'), max_uses=d.get('max_uses', 1),
        per_user_limit=d.get('per_user_limit', 1), expires_at=expires_at,
        notes=d.get('notes'), created_by=g.user['id'])
    if res['ok']:
        db_instance.log_action(g.user['id'], 'create_coupon', res['code'], _client_ip())
        return jsonify({'success': True, 'code': res['code']})
    return jsonify({'success': False, 'error': res['error']}), 400


@app.route('/admin/api/coupon/toggle', methods=['POST'])
@admin_required(_db)
def admin_toggle_coupon():
    d = request.json or {}
    ok = db_instance.set_coupon_active(d.get('id'), bool(d.get('active')))
    return jsonify({'success': ok})


@app.route('/admin/api/coupon/delete', methods=['POST'])
@admin_required(_db)
def admin_delete_coupon():
    ok = db_instance.delete_coupon((request.json or {}).get('id'))
    db_instance.log_action(g.user['id'], 'delete_coupon',
                           str((request.json or {}).get('id')), _client_ip())
    return jsonify({'success': ok})


@app.route('/admin/api/gift', methods=['POST'])
@admin_required(_db)
def admin_gift():
    """Gift a package: free subscription days, no payment recorded."""
    d = request.json or {}
    uid = d.get('user_id')
    try:
        days = int(d.get('days'))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'error': 'Enter a whole number of days.'}), 400
    if not uid or days < 1 or days > 3650:
        return jsonify({'success': False, 'error': 'Days must be between 1 and 3650.'}), 400
    note = (d.get('note') or '').strip() or 'Gift'
    ok = db_instance.grant_subscription(uid, d.get('plan', 'monthly'), days, 0.0,
                                        notes=f'{note} (by {g.user["email"]})')
    db_instance.log_action(g.user['id'], 'gift_subscription',
                           f'user={uid} days={days}', _client_ip())
    return jsonify({'success': ok})


@app.route('/admin/api/reset_password', methods=['POST'])
@admin_required(_db)
def admin_reset_password():
    """Issues a temporary password for a locked-out user.

    There is no outbound email configured, so a self-service reset link is not
    possible yet. This gives support a real way to help someone back in
    instead of editing the database by hand.
    """
    uid = (request.json or {}).get('user_id')
    if not uid:
        return jsonify({'success': False, 'error': 'Missing user.'}), 400
    target = db_instance.get_user(uid)
    if not target:
        return jsonify({'success': False, 'error': 'No such user.'}), 404
    if target['id'] != g.user['id']:
        why = accounts.may_manage(db_instance, g.user, target)
        if why:
            return jsonify({'success': False, 'error': why}), 403
    if target['status'] == 'deleted':
        return jsonify({'success': False, 'error': 'This account is deleted. Restore it first.'}), 400

    token = db_instance.generate_reset_token(uid)
    if not token:
        return jsonify({'success': False, 'error': 'Could not generate reset token.'}), 500
    
    reset_link = url_for('user_reset_password', token=token, _external=True)
    db_instance.log_action(g.user['id'], 'admin_reset_password',
                           f"user={uid} ({target['email']})", _client_ip())
                           
    msg = f"Your password reset link: {reset_link}\n\nThis link will expire in 15 minutes and can only be used once."
    sent_via_telegram = False
    
    if target.get('telegram_chat_id') and notifier_instance:
        try:
            notifier_instance.send_message(msg, chat_id=target['telegram_chat_id'])
            sent_via_telegram = True
        except Exception as e:
            logger.error(f"Failed to send reset link via telegram: {e}")

    return jsonify({'success': True, 'email': target['email'], 'link': reset_link, 'sent_via_telegram': sent_via_telegram})


@app.route('/reset-password', methods=['GET', 'POST'])
def user_reset_password():
    token = request.args.get('token')
    uid = db_instance.validate_reset_token(token) if token else None
    if not uid:
        return render_template('reset_password.html', branding=get_branding(), invalid=True), 400

    if request.method == 'GET':
        return render_template('reset_password.html', token=token, branding=get_branding(), mode_page='login')
        
    new_password = request.form.get('password')
    if not new_password or len(new_password) < 8:
        return render_template('reset_password.html', token=token, branding=get_branding(), mode_page='login', error="Password must be at least 8 characters.")
        
    if db_instance.consume_reset_token(token, new_password):
        # Sign the account out everywhere: whoever had the old password (or an
        # open session on someone else's device) loses access now.
        revoke_sessions(db_instance, uid)
        db_instance.log_action(uid, 'user_reset_password', "Used temporary reset link; all sessions signed out", _client_ip())
        return redirect(url_for('login', reset='1'))

    return render_template('reset_password.html', token=token, branding=get_branding(),
                           error='The password could not be changed. Request a new link and try again.'), 500


@app.route('/api/telegram', methods=['GET', 'POST'])
@login_required(_db)
def telegram_link():
    uid = g.user['id']
    bot = _telegram_bot_username()
    if request.method == 'GET':
        target = db_instance.telegram_target(uid)
        return jsonify({
            'linked': bool(target),
            'username': (target or {}).get('username'),
            'bot': bot,
            'configured': bool(bot),
        })

    action = (request.get_json(silent=True) or {}).get('action')
    if action == 'unlink':
        db_instance.unlink_telegram(uid)
        db_instance.log_action(uid, 'telegram_unlink', ip=_client_ip())
        return jsonify({'success': True, 'linked': False})

    if not bot:
        return jsonify({'success': False,
                        'error': 'Telegram alerts are not available on this server right now.'}), 503
    code = db_instance.issue_telegram_code(uid)
    if not code:
        return jsonify({'success': False, 'error': 'Could not create a code.'}), 500
    return jsonify({'success': True, 'code': code, 'bot': bot})


_tg_bot = {'username': None, 'checked_at': 0.0}


def _telegram_bot_username():
    """The platform bot's real @username, without the @: TELEGRAM_BOT_USERNAME
    if set, else Telegram's own getMe for the configured TELEGRAM_BOT_TOKEN
    (cached; retried at most every 5 minutes). None when Telegram is not
    configured - the UI then says so instead of naming a bot that may not be
    ours."""
    env = (os.environ.get('TELEGRAM_BOT_USERNAME') or '').strip().lstrip('@')
    if env:
        return env
    if _tg_bot['username']:
        return _tg_bot['username']
    token = os.environ.get('TELEGRAM_BOT_TOKEN')
    now = time.time()
    if not token or now - _tg_bot['checked_at'] < 300:
        return None
    _tg_bot['checked_at'] = now
    try:
        r = requests.get(f'https://api.telegram.org/bot{token}/getMe', timeout=5).json()
        if r.get('ok'):
            _tg_bot['username'] = (r.get('result') or {}).get('username')
    except Exception as e:
        # the request URL contains the bot token: log the type only, never the text
        logger.warning(f"Telegram getMe failed: {type(e).__name__}")
    return _tg_bot['username']


@app.route('/api/change_password', methods=['POST'])
@login_required(_db)
def change_password():
    d = request.json or {}
    current = d.get('current_password') or ''
    new = d.get('new_password') or ''
    if len(new) < 8:
        return jsonify({'success': False, 'error': 'New password must be at least 8 characters.'}), 400
    if not db_instance.verify_login(g.user['email'], current):
        return jsonify({'success': False, 'error': 'Your current password is not correct.'}), 400
    if not db_instance.set_password(g.user['id'], new):
        return jsonify({'success': False, 'error': 'Could not update the password.'}), 500
    # Every other device is signed out; this browser stays signed in.
    session['sv'] = revoke_sessions(db_instance, g.user['id'])
    db_instance.log_action(g.user['id'], 'change_password', 'other sessions signed out', _client_ip())
    return jsonify({'success': True})


@app.route('/admin/api/gemini_key', methods=['POST'])
@admin_required(_db)
def admin_gemini_key():
    data = request.json or {}
    key = data.get('key', '').strip()
    if not key:
        return jsonify({'success': False, 'error': 'API key is required.'}), 400
    cw = ConfigWriter()
    enc_key = cw.encrypt_secret(key)
    db_instance.set_meta('gemini_api_key', enc_key)
    db_instance.log_action(g.user['id'], 'set_gemini_key', ip=_client_ip())
    return jsonify({'success': True})


@app.route('/admin/api/gemini_report', methods=['POST'])
@admin_required(_db)
def admin_gemini_report():
    from core import ai_analyst
    try:
        report = ai_analyst.generate_insights(db_instance)
        if not report:
            return jsonify({'success': False, 'error': 'Report generation yielded empty result.'}), 500
        return jsonify({'success': True, 'report': report})
    except Exception as e:
        err_str = str(e).lower()
        if '429' in err_str or 'exhausted' in err_str or 'quota' in err_str:
            safe_msg = 'Gemini quota exceeded or rate limited.'
        elif '401' in err_str or 'api_key_invalid' in err_str:
            safe_msg = 'Gemini API authentication failed. Invalid API key.'
        elif 'missing' in err_str:
            safe_msg = 'Gemini API key is not configured.'
        elif '404' in err_str or 'unavailable' in err_str or 'model' in err_str:
            safe_msg = 'Gemini model unavailable or not found.'
        elif 'timeout' in err_str:
            safe_msg = 'Gemini request timed out.'
        else:
            safe_msg = f'Gemini request failed: {str(e)}'
        
        logger.error(f"Admin AI Report failed: {e}")
        return jsonify({'success': False, 'error': safe_msg}), 500


@app.route('/admin/api/users', methods=['GET'])
@admin_required(_db)
def admin_users():
    def iso(d):
        return d.isoformat() if d else None
    return jsonify({
        'stats': db_instance.platform_stats(),
        'users': [{**u, **{k: iso(u.get(k)) for k in (
                       'created_at', 'last_login', 'expires_at', 'trial_started', 'trial_expires',
                       'live_requested_at', 'live_decided_at', 'exchange_connected_at')}}
                  for u in _admin_user_rows()],
    })


# ──────────────────────────────────────────────
# Per-user exchange connection & bot control
# ──────────────────────────────────────────────
_exchange_cache = {}          # user_id -> (key_fingerprint, ExchangeHandler)
_exchange_cache_lock = threading.Lock()


def _user_exchange(user_id):
    """ExchangeHandler for a user's stored credentials, or None.

    Cached per user: building one loads the full ccxt market list, and the
    dashboard polls this every 20 seconds. The cache is keyed on the stored
    credential so rotating or disconnecting a key takes effect immediately.
    """
    st = db_instance.get_user_settings(user_id)
    enc_key, enc_secret = st.get('api_key_enc'), st.get('api_secret_enc')
    if not enc_key or not enc_secret:
        with _exchange_cache_lock:
            old = _exchange_cache.pop(user_id, None)
            if old and hasattr(old[1], 'close'):
                old[1].close()
        return None

    fingerprint = hash((enc_key, enc_secret))
    with _exchange_cache_lock:
        cached = _exchange_cache.get(user_id)
        if cached and cached[0] == fingerprint:
            return cached[1]

    cw = ConfigWriter()
    if _connected_exchange(user_id, st) == 'gateio':
        # A Gate.io key only ever goes to the Gate.io adapter.
        from core.gateio_handler import GateioHandler, gate_client_class
        handler = GateioHandler(cw.load_config(),
                                api_key=cw.decrypt_secret(enc_key),
                                api_secret=cw.decrypt_secret(enc_secret),
                                user_id=user_id, client_class=gate_client_class(ccxt))
    else:
        from core.exchange_handler import ExchangeHandler
        handler = ExchangeHandler(cw.load_config(),
                                  api_key=cw.decrypt_secret(enc_key),
                                  api_secret=cw.decrypt_secret(enc_secret),
                                  user_id=user_id,
                                  allow_env_fallback=False)
    with _exchange_cache_lock:
        old = _exchange_cache.get(user_id)
        if old and hasattr(old[1], 'close'):
            old[1].close()
        _exchange_cache[user_id] = (fingerprint, handler)
    return handler


@app.route('/api/my_bot', methods=['GET'])
@subscription_required(_db)
def my_bot_status():
    uid = g.user['id']
    st = db_instance.get_user_settings(uid)
    connected = bool(st.get('api_key_enc'))
    paper = bool(st.get('paper_mode'))
    strategy = st.get('strategy_mode') or 'supply_demand_v2'
    out = {
        'connected': connected,
        'verified': bool(st.get('api_verified')),
        'bot_enabled': bool(st.get('bot_enabled')),
        'paper_mode': paper,
        'health_status': st.get('health_status') or 'READY',
        'safe_mode_reason': st.get('safe_mode_reason'),
        'strategy_mode': strategy,
        'strategies': [dict(v, key=k) for k, v in STRATEGIES.items()],
        'risk_per_trade_percent': st.get('risk_per_trade_percent'),
        'max_open_trades': st.get('max_open_trades'),
        'daily_loss_limit_percent': st.get('daily_loss_limit_percent'),
        'balance': None, 'balance_error': None,
        'open_positions': len(db_instance.get_open_trades(user_id=uid)),
        'live': _live_payload(g.user),
        'exchange': _exchange_payload(g.user, st),
    }

    if paper:
        # A paper account has no exchange balance to read, and asking for one
        # would surface a credential error for a mode that needs no
        # credentials. Its equity is the simulated stake plus realised
        # simulated PnL — the same number the engine sizes from.
        start = paper_start_equity(strategy)
        out['balance'] = round(
            db_instance.paper_momentum_equity(uid, start, strategy=strategy), 2)
        out['available'] = out['balance']
        out['start_equity'] = start
        out['open_positions'] = len([
            t for t in db_instance.get_open_trades(uid, include_paper=True)
            if getattr(t, 'is_paper', False)])
        blockers = []
        if (st.get('health_status') or 'READY') == 'SAFE':
            # Start is refused while SAFE (see my_bot_control), so the page
            # must say why rather than offer a button that cannot work.
            blockers.append(_safe_blocker(st))
        elif not out['bot_enabled']:
            blockers.append('Your bot is stopped — press Start.')
        if db_instance.get_bot_state() == 'paused':
            blockers.append('Trading is paused platform-wide by the administrator.')
        out['blockers'] = blockers
        out['can_trade'] = not blockers
        out['min_balance'] = 0
        return jsonify(out)

    ex_label = out['exchange'].get('label') or 'Binance'
    on_gate = out['exchange'].get('connected') == 'gateio'
    if connected:
        try:
            ex = _user_exchange(uid)
            out['balance'] = round(ex.get_actual_wallet_balance(), 2)
            out['available'] = round(ex.get_actual_balance(), 2)
        except Exception as e:
            out['balance_error'] = public_error(e, context='my_bot balance', uid=uid,
                                                exchange=ex_label if on_gate else 'Binance')

    # Say plainly what is stopping this bot from trading. Without this the
    # panel can show a green "running" state while nothing can possibly happen.
    cfg = {}
    try:
        cfg = ConfigWriter().load_config()
    except Exception:
        pass
    dry_run = bool(cfg.get('dry_run', True))
    out['dry_run'] = dry_run
    risk_cfg = cfg.get('risk', {}) or {}
    min_trade = float(risk_cfg.get('min_trade_value', 5))

    if strategy == 'momentum':
        # Momentum is UNLEVERAGED by design — notional equals equity, as it was
        # backtested — and it splits that equity across `basket_size` legs. So
        # the floor is the exchange minimum times the number of legs, and the
        # leverage formula below does not apply at all: it would quote $2.50
        # for an account that cannot open anything under about $10, which is
        # the UI promising something the engine then refuses.
        mom_cfg = cfg.get('momentum', {}) or {}
        basket = int(mom_cfg.get('basket_size', 2)) or 1
        min_balance = min_trade * basket
        if str(mom_cfg.get('weighting', 'equal')) == 'inverse_volatility':
            # The legs are NOT equal under this weighting: the most volatile
            # name takes the smallest share, and the engine refuses the whole
            # basket if any single leg falls under the exchange minimum. A
            # 1:3 split is ordinary, so the honest floor is roughly double
            # the equal-weight one. Quoting the equal-weight number here
            # would put an account in exactly the state this check exists to
            # prevent: funded on paper, refused every rebalance in practice.
            min_balance *= 2
        min_balance = round(min_balance, 2)
    else:
        lev_cfg = risk_cfg.get('leverage', {}) or {}
        # Quote the balance needed on the WORST case. Leverage is assigned per
        # pair by volatility, so using the default here would tell a user they
        # are funded while trades on high-volatility pairs are still being
        # skipped silently.
        leverage = float(min(v for v in (
            lev_cfg.get('default', 10), lev_cfg.get('high_volatility', 5),
            lev_cfg.get('medium_volatility', 10), lev_cfg.get('low_volatility', 20),
        ) if isinstance(v, (int, float)) and v > 0))
        margin_pct = float(risk_cfg.get('max_margin_usage_percent', 20)) / 100.0
        min_balance = (round(min_trade / (leverage * margin_pct), 2)
                       if leverage and margin_pct else min_trade)

    blockers = []
    if not connected:
        blockers.append('Connect your exchange API key.')
    elif out['balance_error']:
        blockers.append('Your API key is not responding — reconnect it.')
    elif (out['balance'] or 0) <= 0:
        blockers.append('Your futures wallet is empty. Deposit USDT into your '
                        + ('Gate.io USDT perpetual futures account' if on_gate
                           else 'USDT-M Futures wallet') + ' to start trading.')
    elif (out['available'] or 0) < min_balance:
        if strategy == 'momentum':
            basket = int((cfg.get('momentum', {}) or {}).get('basket_size', 2)) or 1
            blockers.append(
                f'Balance too small for this strategy. Momentum splits your '
                f'balance across {basket} positions with no leverage, sizes '
                f'the calmer coin larger, and Binance will not accept an order '
                f'under ${min_trade:g} — so you need at least ${min_balance}. '
                f'Expensive coins have a larger minimum step again, so treat '
                f'that as the floor, not the target.')
        else:
            blockers.append(
                f'Balance is below the minimum order size. You need at least '
                f'${min_balance} available ({ex_label if on_gate else "Binance"} minimum order '
                f'is ${min_trade:g}).')
    if connected and not out['bot_enabled'] and (st.get('health_status') or 'READY') != 'SAFE':
        # Not while SAFE: Start is refused then, so "press Start" would be wrong.
        blockers.append('Your bot is stopped — press Start.')
    if db_instance.get_bot_state() == 'paused':
        blockers.append('Trading is paused platform-wide by the administrator.')
    if (st.get('health_status') or 'READY') == 'SAFE':
        blockers.append(_safe_blocker(st))
    if dry_run:
        blockers.append('Dry-run is ON. The engine will simulate orders until dry_run is disabled.')
    if connected and out['exchange'].get('live_available') is False:
        # Entitlement is not the problem here: say that Live on this exchange
        # cannot run, rather than leave a Start button that will be refused.
        blockers.append(out['exchange'].get('live_unavailable_reason')
                        or f'Live trading on {ex_label} is not available.')

    out['blockers'] = blockers
    out['can_trade'] = not blockers
    out['min_balance'] = min_balance
    return jsonify(out)


@app.route('/api/connect_exchange', methods=['POST'])
@subscription_required(_db)
def connect_exchange():
    """Validates the key against the exchange before storing it, and performs initial pair discovery."""
    data = request.json or {}
    api_key = (data.get('api_key') or '').strip()
    api_secret = (data.get('api_secret') or '').strip()
    if not api_key or not api_secret:
        return jsonify({'success': False, 'error': 'Enter both the API key and the secret.'}), 400

    cw = ConfigWriter()
    cfg = cw.load_config()
    uid = g.user['id']

    # The exchange is chosen explicitly: in this request, or earlier on the
    # exchange selector. It is never guessed.
    exchange_id = str(data.get('exchange') or accounts.selected_exchange(db_instance, uid) or '').lower()
    if exchange_id not in accounts.EXCHANGES:
        return jsonify({'success': False, 'code': 'exchange_required',
                        'error': 'Select your exchange first: Binance, MEXC or Gate.io.'}), 400
    exchange_label = accounts.EXCHANGES[exchange_id]['label']

    # ONE active connection per user, whatever the exchange. A stored key is
    # never silently overwritten and a second exchange is never added beside
    # it: another exchange needs the active one removed first, and a new key
    # for the same exchange is its own flow - explicit, password-confirmed,
    # refused while real positions are open, and recorded in the audit log.
    current = _connected_exchange(uid)
    replacing = current is not None
    if replacing:
        if current != exchange_id:
            db_instance.log_action(uid, 'connect_exchange_refused',
                                   f'user={uid} {current} active, tried {exchange_id}', _client_ip())
            return jsonify({'success': False, 'code': 'exchange_active',
                            'error': f"{accounts.EXCHANGES[current]['label']} is your active "
                                     f"exchange. Remove that connection before connecting "
                                     f"{exchange_label}: only one exchange can be connected at "
                                     f"a time."}), 409
        if not data.get('replace'):
            return jsonify({'success': False, 'code': 'credential_exists',
                            'error': 'An API key is already connected. Use "Replace key" to '
                                     'change it.'}), 409
        if not db_instance.verify_login(g.user['email'], data.get('current_password') or ''):
            db_instance.log_action(uid, 'replace_exchange_credential_refused',
                                   'wrong password', _client_ip())
            return jsonify({'success': False,
                            'error': 'Your account password is not correct.'}), 403
        if accounts.open_live_trades(db_instance, uid):
            return jsonify({'success': False,
                            'error': 'Close your open real-money positions before replacing '
                                     'the API key: the bot manages them with the current key.'}), 409
    fingerprint = accounts.key_fingerprint(exchange_id, api_key)
    if accounts.credential_holder(db_instance, fingerprint, exclude_uid=uid):
        db_instance.log_action(uid, 'connect_exchange_refused',
                               f'user={uid} key already active on another account', _client_ip())
        return jsonify({'success': False, 'code': 'credential_in_use',
                        'error': 'This API key is already connected to another account. '
                                 'Create a separate key, or contact support.'}), 409

    if exchange_id == 'gateio':
        # Gate.io is verified through its own adapter, against Gate's real
        # authenticated endpoints: futures account access, one-way mode,
        # market access and trading scope - without placing or changing
        # anything on the account.
        from core.gateio_handler import GateioHandler, GateVerificationError, gate_client_class
        probe = None
        try:
            probe = GateioHandler(dict(cfg, dry_run=False), api_key=api_key, api_secret=api_secret,
                                  user_id=uid, client_class=gate_client_class(ccxt))
            wallet = float(probe.verify_connection()['wallet'])
        except GateVerificationError as ge:
            db_instance.log_action(uid, 'connect_exchange_refused',
                                   f'user={uid} exchange=gateio check={ge.code}', _client_ip())
            return jsonify({'success': False, 'code': f'gateio_{ge.code}', 'error': ge.message}), 400
        except Exception as e:
            return jsonify({'success': False,
                            'error': public_error(e, context='API key verification', uid=uid,
                                                  exchange=exchange_label)}), 400
        finally:
            if probe is not None:
                probe.close()
        return _store_connection(uid, cw, exchange_id, exchange_label, api_key, api_secret,
                                 fingerprint, replacing, wallet)

    try:
        ex_class = getattr(ccxt, accounts.EXCHANGES[exchange_id]['ccxt'])
        market_type = cfg.get('market_type', 'futures')
        
        ccxt_market_type = 'future' if (market_type == 'futures' and exchange_id == 'binance') else ('swap' if market_type == 'futures' else market_type)
        
        test = ex_class({
            'apiKey': api_key, 'secret': api_secret, 'enableRateLimit': True,
            'options': {'defaultType': ccxt_market_type},
        })
        if cfg.get('use_testnet', False):
            test.set_sandbox_mode(True)
            
        bal = test.fetch_balance()
        if exchange_id == 'binance':
            wallet = float(bal.get('info', {}).get('totalWalletBalance') or 0)
        else:
            wallet = float(bal.get('total', {}).get('USDT') or 0)

        # Discover pairs to probe permissions on a REAL pair
        markets = test.load_markets()
        probe_pair = 'BTC/USDT'
        for sym, m in markets.items():
            if m.get('swap') and m.get('linear') and m.get('quote') == 'USDT' and m.get('active'):
                probe_pair = sym
                break

        try:
            # Probe trading scope
            test.set_leverage(10, probe_pair)
        except Exception as le:
            lmsg = str(le)
            if '-2015' in lmsg or 'permissions' in lmsg.lower() or 'auth' in lmsg.lower():
                raise PermissionError(
                    'This key can read your account but cannot place trades. '
                    f'In {exchange_label} open the key and turn ON Futures trading.')
        finally:
            if hasattr(test, 'session') and test.session:
                test.session.close()
                
    except PermissionError as pe:
        logger.warning(f"[user {g.user['id']}] key rejected: trade scope missing")
        return jsonify({'success': False, 'error': str(pe)}), 400
    except Exception as e:
        return jsonify({'success': False,
                        'error': public_error(e, context='API key verification', uid=g.user['id'],
                                              exchange=exchange_label)}), 400

    return _store_connection(uid, cw, exchange_id, exchange_label, api_key, api_secret,
                             fingerprint, replacing, wallet)


def _store_connection(uid, cw, exchange_id, exchange_label, api_key, api_secret,
                      fingerprint, replacing, wallet):
    """Record a VERIFIED key as the user's one active connection. The key and
    secret are stored encrypted; only the fingerprint is registered or logged."""
    try:
        previous = accounts.record_connect(db_instance, uid, exchange_id, fingerprint)
    except Exception as e:
        logger.error(f"[user {uid}] credential registry write failed: {type(e).__name__}")
        return jsonify({'success': False,
                        'error': 'Could not save the connection. Nothing was changed - try again.'}), 500
    updates = {'api_key_enc': cw.encrypt_secret(api_key),
               'api_secret_enc': cw.encrypt_secret(api_secret), 'api_verified': True}
    if replacing:
        updates['bot_enabled'] = False      # restarted deliberately on the new key
    db_instance.update_user_settings(uid, **updates)
    accounts.select_exchange(db_instance, uid, exchange_id)
    if replacing:
        old = (previous or {}).get('fingerprint') or 'legacy'
        db_instance.log_action(uid, 'replace_exchange_credential',
                               f'user={uid} exchange={exchange_id} old={old[:12]} '
                               f'new={fingerprint[:12]}', _client_ip())
    db_instance.log_action(uid, 'connect_exchange',
                           f'user={uid} exchange={exchange_id} key={fingerprint[:12]}', _client_ip())
    
    # We don't block on full PairManager ranking here, just tell the UI we're good.
    return jsonify({'success': True, 'balance': round(wallet, 2), 'exchange': exchange_label})

@app.route('/api/available_pairs', methods=['GET'])
@subscription_required(_db)
def available_pairs():
    """How many markets the engine scanned and how many it trades.

    Read from the snapshot the engine publishes each cycle
    (core.market_snapshot) — the same PairManager the engine trades from, not
    a second copy. `top_pairs` is the 10 largest by 24h volume; the full
    eligible list is not stored (bot_state rows are 255 chars).
    """
    from core.market_snapshot import read_pair_snapshot
    exchange_id = str(_cached_config().get('exchange', 'binance'))
    try:
        snap = read_pair_snapshot(db_instance)
    except Exception as e:
        logger.error(f"Failed to read pair snapshot: {e}")
        return jsonify({'error': 'Pair data unavailable.'}), 503
    if not snap:
        return jsonify({'error': 'The engine has not published its pair list yet. '
                                 'It does so at the end of every scan cycle.'}), 503
    return jsonify({
        'exchange': exchange_id.capitalize(),
        'total_markets': snap['scanned'],
        'eligible': snap['eligible'],
        'mode': snap['mode'],
        'top_pairs': snap['top'],
        'updated_at': snap['updated_at'],
    })


@app.route('/api/disconnect_exchange', methods=['POST'])
@subscription_required(_db)
def disconnect_exchange():
    uid = g.user['id']
    # A real-money position is managed with this key. Removing it would leave
    # the position with nothing but its exchange-side stop, so it is refused
    # until the position is closed.
    if accounts.open_live_trades(db_instance, uid):
        db_instance.log_action(uid, 'disconnect_exchange_refused',
                               f'user={uid} open real-money positions', _client_ip())
        return jsonify({'success': False, 'code': 'open_positions',
                        'error': 'Close your open real-money positions before removing the '
                                 'exchange connection: the bot manages them with this key.'}), 409
    # Stop trading first — never leave a bot running without credentials
    db_instance.update_user_settings(uid, bot_enabled=False, api_key_enc=None,
                                     api_secret_enc=None, api_verified=False)
    previous = accounts.record_disconnect(db_instance, uid) or {}
    db_instance.log_action(uid, 'disconnect_exchange',
                           f"user={uid} exchange={previous.get('exchange') or '-'}", _client_ip())
    return jsonify({'success': True})


@app.route('/api/my_bot', methods=['POST'])
@subscription_required(_db)
def my_bot_control():
    uid = g.user['id']
    data = request.json or {}
    action = data.get('action')

    if action in ('start', 'stop'):
        if action == 'start':
            st = db_instance.get_user_settings(uid)
            # SAFE means the engine found something wrong with this account
            # (orphan position/order, exchange state it could not read). Only
            # the explicit /resume clears it — the engine then re-runs its
            # startup checks. Starting from the dashboard would let an account
            # the engine does not trust be switched on from outside that path,
            # so it is refused here and not merely hidden in the page.
            # Stopping is always allowed.
            if (st.get('health_status') or 'READY') == 'SAFE':
                db_instance.log_action(uid, 'bot_start_refused_safe',
                                       (st.get('safe_mode_reason') or '')[:120], _client_ip())
                return jsonify({
                    'success': False, 'safe_mode': True,
                    'error': 'Safety gate is active: '
                             f"{st.get('safe_mode_reason') or 'review needed'}. "
                             'Resolve the issue, then send /resume to the Telegram '
                             'bot — it re-runs the startup checks on the next cycle.'}), 409
            # A paper account places no orders, so it needs no credentials.
            # Demanding one here contradicted the page, which correctly listed
            # no blockers and told the user to press Start — Start then
            # refused. Same trap as a green "running" state the bot cannot
            # act on: whatever the UI says is possible, the action must allow.
            paper = bool(st.get('paper_mode'))
            if not paper and not st.get('api_key_enc'):
                return jsonify({'success': False,
                                'error': 'Connect your exchange API key first.'}), 400
            if not paper:
                refused = _live_refusal(g.user, 'bot_start')
                if refused:
                    return refused
        db_instance.update_user_settings(uid, bot_enabled=(action == 'start'))
        db_instance.log_action(uid, f'bot_{action}', ip=_client_ip())
        return jsonify({'success': True, 'bot_enabled': action == 'start'})

    if action == 'save_risk':
        try:
            risk = float(data.get('risk_per_trade_percent'))
            maxo = int(data.get('max_open_trades'))
            dll = float(data.get('daily_loss_limit_percent'))
        except (TypeError, ValueError):
            return jsonify({'success': False, 'error': 'Enter valid numbers.'}), 400
        if not (0.1 <= risk <= 5):
            return jsonify({'success': False, 'error': 'Risk per trade must be between 0.1% and 5%.'}), 400
        if not (1 <= maxo <= 10):
            return jsonify({'success': False, 'error': 'Max open trades must be between 1 and 10.'}), 400
        if not (1 <= dll <= 50):
            return jsonify({'success': False, 'error': 'Daily loss limit must be between 1% and 50%.'}), 400
        db_instance.update_user_settings(uid, risk_per_trade_percent=risk,
                                         max_open_trades=maxo,
                                         daily_loss_limit_percent=dll)
        return jsonify({'success': True})

    return jsonify({'success': False, 'error': 'Unknown action.'}), 400


def _close_all_paper(uid):
    """Close a simulated book.

    A paper account has no exchange and no credentials, so the real path
    could not serve it — and until this existed a paper account that held a
    position could never change strategy or mode again: the switch refuses
    while positions from the strategy being left are open, and nothing in the
    interface could close them. That is the same trap as a page offering a
    Start button the action then rejects.

    Prices come from the PLATFORM client, which is public market data. A
    price is identical for everyone; a balance is not, and none is read here.
    """
    closed = failed = 0
    try:
        for trade in db_instance.get_open_trades(user_id=uid, include_paper=True):
            if not getattr(trade, 'is_paper', False):
                # A real row on a paper account should not exist, and a
                # database write is not how a real position gets closed.
                failed += 1
                logger.warning(f"[user {uid}] refusing to close REAL trade "
                               f"#{trade.id} through the paper path")
                continue
            try:
                price = trade.entry_price
                if exchange_instance:
                    t = exchange_instance.fetch_ticker(trade.pair) or {}
                    price = float(t.get('last') or t.get('close') or price)
                direction = 1.0 if (trade.side or 'LONG').upper() == 'LONG' else -1.0
                gross = (price - trade.entry_price) * trade.amount * direction
                fees = (trade.entry_price + price) * trade.amount * 0.0005
                if db_instance.close_trade(trade.id, price, gross - fees,
                                           'Closed by the account holder',
                                           fees=fees):
                    closed += 1
                else:
                    failed += 1
            except Exception as e:
                failed += 1
                logger.error(f"[user {uid}] paper close failed on #{trade.id}: {e}")
        db_instance.update_user_settings(uid, bot_enabled=False)
        db_instance.log_action(uid, 'my_close_all',
                               f'paper closed={closed} failed={failed}', _client_ip())
        return jsonify({'success': True, 'closed_count': closed,
                        'failed_count': failed, 'paper': True})
    except Exception as e:
        return jsonify({'success': False,
                        'error': public_error(e, context='paper close-all', uid=uid)}), 500


@app.route('/api/my_close_all', methods=['POST'])
@subscription_required(_db)
def my_close_all():
    """Emergency: close this user's open positions and stop their bot."""
    uid = g.user['id']
    st = db_instance.get_user_settings(uid) or {}
    if st.get('paper_mode'):
        return _close_all_paper(uid)
    try:
        ex = _user_exchange(uid)
        if not ex:
            return jsonify({'success': False, 'error': 'No exchange connected.'}), 400
        closed = 0
        failed = 0
        for trade in db_instance.get_open_trades(user_id=uid):
            try:
                ticker = ex.fetch_ticker(trade.pair)
                price = float(ticker['last']) if ticker and 'last' in ticker else trade.entry_price

                # Close via the exchange handler directly. The old code called
                # risk_manager_instance._close_position() which was always None
                # because wire() never receives a risk_manager from wsgi.py.
                # This mirrors the paper-close path: exchange flatten + DB close.
                side = (trade.side or 'LONG').upper()
                result = ex.close_position(trade.pair, side, trade.amount)
                if result:
                    # Cancel any resting stop/TP orders for this position
                    if getattr(trade, 'stop_order_id', None):
                        ex.cancel_order(trade.stop_order_id, trade.pair)
                    if getattr(trade, 'tp_order_id', None):
                        ex.cancel_order(trade.tp_order_id, trade.pair)

                    direction = 1.0 if side == 'LONG' else -1.0
                    gross = (price - trade.entry_price) * trade.amount * direction
                    fees = (trade.entry_price + price) * trade.amount * 0.0005
                    db_instance.close_trade(trade.id, price, gross - fees,
                                            'Manual Emergency Close', fees=fees)
                    closed += 1
                else:
                    failed += 1
            except Exception as e:
                failed += 1
                logger.error(f"[user {uid}] emergency close failed on #{trade.id}: {e}")
        db_instance.update_user_settings(uid, bot_enabled=False)
        db_instance.log_action(uid, 'my_close_all', f'closed={closed} failed={failed}',
                               _client_ip())
        return jsonify({'success': True, 'closed_count': closed, 'failed_count': failed})
    except Exception as e:
        return jsonify({'success': False,
                        'error': public_error(e, context='emergency close-all', uid=uid)}), 500


@app.route('/api/ticker', methods=['GET'])
def api_ticker():
    """Top 10 pairs by 24h volume, from the engine's own PairManager.

    The engine publishes its pair universe each cycle (core.market_snapshot);
    this reads it back, so the dashboard never makes its own market-data calls
    and always shows the universe the engine is actually trading. It used to
    `from main import pair_manager` — a local inside trading_loop(), in
    another process — which always failed.

    Response stays the Binance-style list; the snapshot time is in the
    X-Snapshot-Time header. An empty list means nothing is published yet.
    """
    from core.market_snapshot import read_pair_snapshot
    try:
        snap = read_pair_snapshot(db_instance) if db_instance else None
    except Exception as e:
        logger.error(f"Failed to read pair snapshot: {e}")
        return jsonify({'error': 'Market data unavailable.'}), 503
    if not snap:
        resp = jsonify([])
        resp.headers['X-Snapshot-Time'] = ''
        return resp
    resp = jsonify([{
        'symbol': p['symbol'].replace('/', ''),
        'lastPrice': str(p['price']),
        'priceChangePercent': str(p['change_pct']),
    } for p in snap['top']])
    resp.headers['X-Snapshot-Time'] = snap['updated_at'] or ''
    return resp


@app.route('/api/me', methods=['GET'])
@login_required(_db)
def api_me():
    sub = db_instance.active_subscription(g.user['id'])
    return jsonify({
        'id': g.user['id'], 'email': g.user['email'], 'name': g.user['name'],
        'role': g.user['role'],
        'subscription': ({'plan': sub['plan'], 'days_left': sub['days_left'],
                          'expires_at': sub['expires_at'].isoformat()} if sub else None),
        'live': accounts.live_state(db_instance, g.user),
    })


# ── V3.4 Signal Pipeline & Observability ──

@app.route('/api/bot_health')
@admin_required(_db)
def api_bot_health():
    """Engine heartbeat, last cycle, pair count and dry-run flag.

    Admin only: these are platform internals, not account data.
    `paper_mode` is the viewed account's real setting (the admin's own, or
    ?user_id=) — it used to be hard-coded True whatever the account ran.
    """
    db = _db()
    uid = _scope_uid()
    st = db.get_user_settings(uid) if uid else {}
    return jsonify({
        'status': 'RUNNING' if db.get_meta('last_heartbeat') else 'UNKNOWN',
        'dry_run': db.get_meta('dry_run') or 'True',
        'last_heartbeat': db.get_meta('last_heartbeat'),
        'last_market_update': db.get_meta('last_market_update'),
        'last_cycle': db.get_meta('last_cycle'),
        'pair_count': db.get_meta('pair_count') or '0',
        'paper_mode': bool((st or {}).get('paper_mode')),
    })

@app.route('/api/signals')
@login_required(_db)
def api_signals():
    """Recent signal events for the signed-in account.

    Scoped to the caller: every row carries a user_id, and an unscoped list
    showed each subscriber everyone else's signals. Admins get their own by
    default, another account with ?user_id=, or the platform with ?all=1.
    """
    db = _db()
    user = g.user
    if user['role'] == 'admin' and request.args.get('all') == '1':
        scope = None
    else:
        scope = _scope_uid()
    try:
        signals = db.get_recent_signals(limit=50, user_id=scope)
        is_admin = user['role'] == 'admin'
        for s in signals:
            # Plain language for everyone. The raw code (and for
            # EXCHANGE_REJECTED the exchange's own message) and the internal
            # shadow-research fields are for admins and the logs only.
            s['rejection_text'] = plain_reason(s.get('rejection_reason'))
            if not is_admin:
                s.pop('rejection_reason', None)
                for k in [k for k in s if k.startswith('shadow_')]:
                    s.pop(k)
        return jsonify({'signals': signals})
    except Exception as e:
        logger.error(f"/api/signals failed: {e}")
        return jsonify({'signals': [], 'error': 'Could not load signals.'})

@app.route('/api/paper_positions')
@login_required(_db)
def api_paper_positions():
    """All open paper trades with current data."""
    db = _db()
    uid = g.user['id']
    trades = db.get_open_trades(user_id=uid, include_paper=True)
    positions = []
    for t in trades:
        if not getattr(t, 'is_paper', False):
            continue
        entry = t.entry_price or 0
        sl = t.stop_loss or 0
        tp = t.take_profit or 0
        positions.append({
            'id': t.id, 'pair': t.pair, 'side': t.side,
            'entry_price': entry, 'amount': t.amount,
            'stop_loss': sl, 'take_profit': tp,
            'entry_time': t.entry_time.isoformat() if t.entry_time else None,
            'strategy': getattr(t, 'strategy', ''),
            'status': t.status,
        })
    return jsonify({'positions': positions})

@app.route('/api/closed_paper')
@login_required(_db)
def api_closed_paper():
    """Recent closed paper trades."""
    db = _db()
    uid = g.user['id']
    session = db.get_session()
    try:
        from database.models import Trade
        rows = session.query(Trade).filter(
            Trade.user_id == uid,
            Trade.is_paper == True,
            Trade.status == 'CLOSED'
        ).order_by(Trade.exit_time.desc()).limit(30).all()
        trades = []
        for t in rows:
            duration = None
            if t.entry_time and t.exit_time:
                duration = str(t.exit_time - t.entry_time)
            trades.append({
                'id': t.id, 'pair': t.pair, 'side': t.side,
                'entry_price': t.entry_price, 'exit_price': t.exit_price,
                'exit_reason': t.exit_reason, 'pnl': t.pnl,
                'fees': t.fees, 'net_pnl': (t.pnl or 0) - (t.fees or 0) if t.pnl is not None else None,
                'entry_time': t.entry_time.isoformat() if t.entry_time else None,
                'exit_time': t.exit_time.isoformat() if t.exit_time else None,
                'duration': duration, 'strategy': t.strategy,
            })
        return jsonify({'trades': trades})
    except Exception as e:
        logger.error(f"/api/closed_paper failed: {e}")
        return jsonify({'trades': [], 'error': 'Could not load closed trades.'})
    finally:
        session.close()

@app.route('/api/error_log')
@admin_required(_db)
def api_error_log():
    """Recent runtime errors from bot.log. Admin only: the engine log names
    other accounts, pairs and internals."""
    errors = []
    try:
        import os
        log_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'logs', 'bot.log')
        if os.path.exists(log_path):
            with open(log_path, 'r') as f:
                lines = f.readlines()
            for line in lines[-500:]:
                if '[ERROR]' in line or '[WARNING]' in line:
                    parts = line.strip().split(' ', 3)
                    errors.append({
                        'timestamp': parts[0] + ' ' + parts[1] if len(parts) > 1 else '',
                        'level': 'ERROR' if '[ERROR]' in line else 'WARNING',
                        'message': parts[3] if len(parts) > 3 else line.strip(),
                    })
            errors = errors[-30:]  # Last 30 errors
            errors.reverse()
    except Exception as e:
        errors = [{'timestamp': '', 'level': 'ERROR', 'message': f'Could not read log: {e}'}]
    db = _db()
    return jsonify({
        'errors': errors,
        'last_successful_cycle': db.get_meta('last_cycle'),
    })

@app.route('/api/safety_status')
@admin_required(_db)
def api_safety_status():
    """Platform-wide real order count and dry_run status. Admin only: the
    count spans every account."""
    db = _db()
    session = db.get_session()
    try:
        from database.models import Trade
        from sqlalchemy import func
        real_count = session.query(func.count(Trade.id)).filter(
            Trade.is_paper == False
        ).scalar() or 0
        return jsonify({
            'real_order_count': real_count,
            'dry_run': db.get_meta('dry_run') or 'True',
        })
    except Exception as e:
        return jsonify({'real_order_count': -1, 'dry_run': 'UNKNOWN', 'error': str(e)})
    finally:
        session.close()

def wire(db=None, password='admin', exchange=None, risk_manager=None, notifier=None):
    """Attaches the shared services to the Flask app. Used by both the
    in-process dashboard and the standalone WSGI entrypoint."""
    global db_instance, dashboard_password, exchange_instance, risk_manager_instance, notifier_instance
    db_instance = db
    dashboard_password = password
    exchange_instance = exchange
    risk_manager_instance = risk_manager
    notifier_instance = notifier
    bootstrap_admin()
    if db_instance:
        # Additive tables + one-time rollout backfill. Never raises: the
        # trading engine imports this module.
        try:
            accounts.ensure_schema(db_instance, decrypt=ConfigWriter().decrypt_secret)
        except Exception as e:
            logger.error(f"account system setup failed: {e}")
    return app


def start_dashboard(port=5000, db=None, password='admin', exchange=None,
                    risk_manager=None, notifier=None, host=None):
    wire(db, password, exchange, risk_manager, notifier)
    # Bind to localhost by default: nginx is the only intended way in, and the
    # dev server should never be exposed to the internet directly.
    host = host or os.environ.get('DASHBOARD_HOST', '127.0.0.1')
    app.run(host=host, port=port, debug=False, use_reloader=False)


