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
from core import strategy_access
from core.strategy_access import PRO_STRATEGIES, pro_map, strategy_allowed
from core import strategy_lifecycle as lifecycle
from core import runtime_status as runtime_status
# The ONE active exchange connection per account: the registry the engine
# reads (core.exchange_factory.user_exchange_id) and the guards that decide
# when it may change. Shared with tools/gateio_admin_connect.py.
from core import exchange_credentials as xcred
from dashboard import accounts as acct
from dashboard import mailer
from dashboard import account_routes
from dashboard.auth import (login_required, admin_required,
                            subscription_required, current_user,
                            login_blocked, record_login_failure, clear_login_failures,
                            reset_request_allowed, start_session, revoke_sessions)
from dashboard import security
from dashboard.security import public_base_url, public_error
from dashboard.reasons import plain_reason

logger = logging.getLogger(__name__)
app = Flask(__name__)
from flask_wtf.csrf import CSRFProtect
csrf = CSRFProtect(app)
security.install(app)        # security headers + public static allowlist

# Date of the current Terms / Privacy / Risk Disclosure text. Recorded with
# every acceptance in the audit log; change it when the documents change.
LEGAL_VERSION = '2026-11-18'   # Privacy: traffic passes through Cloudflare

import time
APP_START_TIME = int(time.time())

# One version string for the whole UI (was "v3" in the sidebar and
# "v2.4.0" in the footer). Override per deploy with APP_VERSION.
APP_VERSION = os.environ.get('APP_VERSION', '3.4')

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
        {'key': 'admin_accounts', 'label': 'Accounts & Payments', 'href': '/admin/accounts', 'icon': 'how_to_reg'},
        {'key': 'lab', 'label': 'Strategy Lab', 'href': '/lab', 'icon': 'science'},
    ]},
]


@app.context_processor
def inject_globals():
    # `user` is only a fallback: a template rendered with user=... keeps its
    # own value (Flask never lets a context processor override render args).
    return {'v': APP_START_TIME, 'app_version': APP_VERSION,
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

# Strategies whose sizing uses the ACCOUNT's risk_per_trade_percent (mirrors
# main.PER_USER_RISK_STRATEGIES - main imports this module, so it is not
# imported back). Every other strategy sizes from its own config section.
PER_USER_RISK_STRATEGIES = frozenset({'supply_demand', 'supply_demand_v2'})
STRATEGY_RISK_DEFAULTS = {'adaptive': 1.0}       # AdaptiveStrategy's own default


def _effective_risk(strategy, st):
    """(risk % actually used per trade, open slots actually allowed, source).

    The panel used to show the account's risk setting whatever the strategy,
    so an Adaptive account read "2.0 %" while every trade risked Adaptive's
    own 1 %. Slots follow the 10 %-all-stops rule (slots_within_total_risk)."""
    from core.supply_demand import slots_within_total_risk, user_risk_percent
    cfg = _cached_config()
    risk_cfg = cfg.get('risk', {}) or {}
    section = cfg.get(strategy or '', {}) or {}
    own = section.get('risk_percent', STRATEGY_RISK_DEFAULTS.get(strategy, risk_cfg.get('risk_per_trade_percent', 2.0)))
    risk, source = float(own), 'strategy'
    if strategy in PER_USER_RISK_STRATEGIES:
        acct = user_risk_percent(st.get('risk_per_trade_percent'))
        if acct is not None:
            risk, source = float(acct), 'account'
    max_open = int(st.get('max_open_trades') or risk_cfg.get('max_open_trades', 5))
    slots = slots_within_total_risk(max_open, risk, float(risk_cfg.get('max_total_stop_risk_pct', 10.0)))
    return risk, slots, source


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
    """Real visitor IP - see security.client_ip()."""
    return security.client_ip()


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


@app.context_processor
def _trial_days_context():
    # The trial length the account code really grants - pages quote it, never a
    # number of their own (they said 7 days while accounts gave 14).
    return {'trial_days': acct.TRIAL_DAYS}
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
        db_instance.set_meta('owner_user_id', str(uid))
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
@app.route('/health')
def health():
    """Public liveness/readiness probe: process + database only.

    No account data, no exchange credentials and no fabricated trading state.
    A failed DB check returns 503 so a load balancer cannot send traffic to a
    process that cannot read its own state.
    """
    from sqlalchemy import text
    try:
        session = _db().get_session()
        try:
            session.execute(text('SELECT 1'))
        finally:
            try:
                _db().Session.remove()
            except Exception:
                pass
        return jsonify({'status': 'ok', 'app_version': APP_VERSION,
                        'time': datetime.now(timezone.utc).isoformat(
                            timespec='seconds')}), 200
    except Exception as e:
        logger.error(f'health check failed: {type(e).__name__}: {str(e)[:120]}')
        return jsonify({'status': 'error', 'app_version': APP_VERSION}), 503


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user(db_instance):
        return redirect(url_for('index'))
    error = None
    if request.method == 'POST':
        email = request.form.get('email', '')
        pw = request.form.get('password', '')
        ip = _client_ip()

        locked = login_blocked(email, ip, db=_db())
        if locked:
            mins = max(1, locked // 60)
            error = (f'Too many failed attempts. Try again in {mins} minute'
                     f'{"s" if mins != 1 else ""}.')
        else:
            res = db_instance.verify_login(email, pw)
            if res and res.get('suspended'):
                error = 'This account is suspended. Contact support.'
            elif res:
                clear_login_failures(email, ip, db=_db())
                start_session(db_instance, res['id'])
                db_instance.log_action(res['id'], 'login', ip=ip)
                nxt = request.args.get('next') or request.form.get('next')
                safe_next = security.safe_next(nxt, url_for('index'))
                return redirect(safe_next)
            else:
                record_login_failure(email, ip, db=_db())
                # Failed attempts must be recorded too, or a brute-force
                # attempt leaves no trace in the audit trail.
                db_instance.log_action(None, 'login_failed', (email or '')[:120], ip)
                error = 'Email or password is incorrect.'
    # Fixed notices only: never echo arbitrary query text onto the sign-in page.
    notice = 'Password updated. Sign in with your new password.' if request.args.get('reset') == '1' else None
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
        res = db_instance.create_user(
            request.form.get('email', ''),
            request.form.get('password', ''),
            request.form.get('name', ''))
        if res['ok']:
            start_session(db_instance, res['user_id'])
            db_instance.log_action(res['user_id'], 'register', ip=_client_ip())
            record_legal_acceptance(res['user_id'], 'registration')
            # Account System v1: issue the single-use email verification token
            # and send it. Trial entitlement starts only when the link is
            # opened; if SMTP is not configured the verification gates stay
            # open (see _verification_gate_open) and the admin can verify
            # manually. Registration itself can never fail on mail problems.
            try:
                token = acct.issue_email_token(db_instance, res['user_id'])
                if token:
                    base = public_base_url()
                    link = f'{base}/verify-email/{res["user_id"]}/{token}'
                    mailer.send(res['user_id'] and db_instance.get_user(res['user_id'])['email'],
                                'Confirm your email — VIZHI EDGE',
                                'Open this link to confirm your email address. It works '
                                'once and expires in 24 hours.\n\n'
                                f'{link}\n\n'
                                'If you did not create this account, ignore this email.')
            except Exception as _mail_err:
                logger.warning(f'verification email issue failed (registration continues): '
                               f'{type(_mail_err).__name__}')
            # Straight to the welcome screen so the user sees their login
            # details and the next step, rather than an empty dashboard.
            return redirect(url_for('welcome'))
        error = res['error']
    return render_template('login.html', branding=get_branding(), mode_page='register',
                           error=error, next='', legal_version=LEGAL_VERSION)


# ──────────────────────────────────────────────
# Legal pages (public) and account recovery
# ──────────────────────────────────────────────
LEGAL_DOCS = {'terms': 'Terms of Service', 'privacy': 'Privacy Policy', 'risk': 'Risk Disclosure'}
LEGAL_HOSTING_DEFAULT = {'provider': 'Tencent Cloud', 'location': 'Singapore', 'behind_cloudflare': False}


def _legal(doc):
    # Where the service runs is a fact about THIS server: config.yaml `hosting`,
    # with the location written at install from the server's own metadata.
    host = dict(LEGAL_HOSTING_DEFAULT)
    host.update({k: v for k, v in ((_cached_config().get('hosting') or {}).items()) if v not in (None, '')})
    return render_template('legal.html', doc=doc, docs=LEGAL_DOCS, title=LEGAL_DOCS[doc],
                           hosting=host,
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
    nxt = security.safe_next(request.args.get('next') or request.form.get('next') or '/')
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
    if email and reset_request_allowed(email, ip, db=_db()):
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
    link = public_base_url() + url_for('user_reset_password', token=token)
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


# ── TradingView Lightweight Charts (UI V2) ─────────────────────────
# OHLC for the chart, always from the account's OWN venue (the same rule
# Patch B enforces for prices: never another exchange's candles). Cached
# briefly per (user, pair, timeframe) so zooming does not re-fetch.
_OHLC_CACHE = {}
_OHLC_TTL_S = 20.0
_OHLC_TFS = ('5m', '15m', '30m', '1h', '4h')


@app.route('/api/ohlc/<path:pair>')
@login_required(_db)
def api_ohlc(pair):
    tf = request.args.get('tf', '15m')
    if tf not in _OHLC_TFS:
        return jsonify({'error': 'unsupported timeframe'}), 400
    uid = g.user['id']
    key = (uid, pair, tf)
    now = time.time()
    hit = _OHLC_CACHE.get(key)
    if hit and now - hit[0] < _OHLC_TTL_S:
        return jsonify({'pair': pair, 'tf': tf, 'exchange': hit[2], 'candles': hit[1]})
    try:
        exchange_id, client = _quote_source(uid)
        raw = client.fetch_ohlcv(pair, tf, limit=300) or []
    except Exception as e:
        return jsonify({'error': 'ohlc_unavailable',
                        'detail': public_error(e, context='ohlc', uid=uid)}), 503
    candles = [{'t': int(k[0]), 'o': k[1], 'h': k[2], 'l': k[3], 'c': k[4]}
               for k in raw if k and len(k) >= 5 and k[4] is not None]
    if len(_OHLC_CACHE) > 500:
        _OHLC_CACHE.clear()
    _OHLC_CACHE[key] = (now, candles, exchange_id)
    return jsonify({'pair': pair, 'tf': tf, 'exchange': exchange_id, 'candles': candles})


@app.route('/mybot')
@subscription_required(_db)
def mybot():
    try:
        cfg = ConfigWriter().load_config()
    except Exception:
        cfg = {}
    st = db_instance.get_user_settings(g.user['id']) or {}
    strategy = _strategy_of(st)
    # TradingView Lightweight Charts (UI V2): the account's own open and
    # resting pairs, so the chart draws the trade the user actually holds.
    # Flagged so the Chart.js pages stay a one-line revert.
    try:
        chart_engine = (cfg.get('chart_engine') or 'tv')
    except Exception:
        chart_engine = 'tv'
    chart_pairs = sorted({t.pair for t in
                          db_instance.get_open_trades(g.user['id'], include_paper=True)})
    return render_template('mybot.html', branding=get_branding(), mode=get_current_mode(),
                           user=g.user, subscription=g.subscription,
                           server_ip=cfg.get('server_ip'),
                           api_guide_url=cfg.get('api_guide_url'),
                           # The stake the engine really sizes paper trades from
                           # (config), not a hard-coded "$100".
                           paper_start=paper_start_equity(strategy),
                           # what the engine really scanned last cycle, not a fixed number
                           pair_count=(db_instance.get_meta('pair_count') or '').strip(),
                           chart_engine=chart_engine, chart_pairs=chart_pairs)


@app.route('/welcome')
@login_required(_db)
def welcome():
    sub = db_instance.active_subscription(g.user['id'])
    settings = db_instance.get_user_settings(g.user['id'])
    return render_template('welcome.html', branding=get_branding(), user=g.user,
                           subscription=sub, api_connected=bool(settings.get('api_key_enc')))


@app.route('/billing')
@login_required(_db)
def billing():
    uid = g.user['id']
    sub = db_instance.active_subscription(uid)
    try:
        payment = ConfigWriter().load_config().get('payment', {}) or {}
    except Exception:
        payment = {}
    # Price: what config.yaml says the owner charges, else the plan table.
    price = payment.get('amount_usd') or PLANS['monthly']['price']
    # Account System v1: verification / trial / paid / Live state and the
    # payment destinations the owner configured. All display data; the
    # actions live in account_routes.
    user_row = db_instance.get_user(uid) or {}
    trial = acct.trial_info(db_instance, uid)
    try:
        pay_opts = acct.payment_options(payment)
    except Exception:
        pay_opts = {'price': price, 'days': PLANS['monthly']['days'],
                    'methods': []}
    return render_template('billing.html', branding=get_branding(), mode=get_current_mode(),
                           user=g.user, subscription=sub, plans=PLANS, payment=payment,
                           price=price, currency=CURRENCY, plan_days=PLANS['monthly']['days'],
                           plan_labels=PLAN_LABELS, history=_subscription_history(uid),
                           support_email=SUPPORT_EMAIL,
                           acct_verified=acct.email_verified(db_instance, user_row or {'id': uid, 'role': g.user.get('role'), 'created_at': g.user.get('created_at')}),
                           trial=trial, has_paid=acct.has_paid(db_instance, uid),
                           pay_opts=pay_opts,
                           live=acct.live_state(db_instance, user_row or {'id': uid, 'role': g.user.get('role')}),
                           selected_exchange=acct.selected_exchange(db_instance, uid),
                           exchanges=acct.EXCHANGES,
                           mailer_ready=mailer.configured())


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
    risk = cfg_all.get('risk', {}) or {}
    uid = _scope_uid()
    st = db_instance.get_user_settings(uid) if uid else {}

    # Every current strategy sets its own stop and target per trade, so the
    # ratio is measured from this account's real trades. The old figure was
    # risk.take_profit / stop_loss ATR multipliers from a retired strategy
    # (always "1 : 2.0"), which nothing trades any more.
    rr = db_instance.measured_risk_reward(user_id=uid)

    # `daily_pnl` here is REAL money and nothing else. Simulated results are
    # served only by /api/my_paper and rendered only in the paper view — one
    # field must never carry both kinds, or switching mode silently changes
    # what a number on screen means.
    paper = bool(st.get('paper_mode'))

    return jsonify({
        # Global state is the admin kill-switch; a user's own switch is bot_enabled
        'status': 'running' if st.get('bot_enabled') else 'paused',
        'runtime': _describe_runtime(db_instance, uid, st),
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
        'risk_reward': rr,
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
    
    # dry_run and use_testnet change only when the request names them. The
    # Settings page sends neither, and saving it used to write dry_run: true
    # (and use_testnet: false) every time: on 2026-10-17 a routine save put
    # the platform into dry run, which the engine took at its next restart.
    # Going live still needs the explicit "LIVE" confirmation.
    if 'dry_run' in data:
        dry_run = data.get('dry_run')
        is_live = False
        # If the user explicitly asks for LIVE trading (dry_run is boolean False or string "false")
        if dry_run is False or str(dry_run).lower() == "false":
            confirm = str(data.get('confirm_live', ''))
            if confirm != "LIVE":
                return jsonify({'success': False, 'error': 'Missing explicit "LIVE" confirmation for dry_run: false.'})
            is_live = True
        clean_data['dry_run'] = not is_live
    if 'use_testnet' in data:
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
_price_cache = {}          # (exchange_id, symbol) -> (fetched_at, price)
_PRICE_TTL_S = 10


class QuoteUnavailable(Exception):
    """The exchange an account must be quoted on cannot be asked for a price."""


def _platform_exchange_id():
    try:
        return str(_cached_config().get('exchange', 'binance'))
    except Exception:
        return 'binance'


def _account_venue(uid):
    """The exchange of this account's ONE active connection: the registry row
    the engine reads (`excred:<uid>`, see core.exchange_factory), or the
    platform exchange when the account has none.

    Unlike `user_exchange_id`, this does NOT fall back to the platform when the
    registry cannot be read. The engine may need an answer to keep running; a
    price on a screen does not, and a guess here shows one exchange's price
    against another exchange's position. Raises instead.
    """
    raw = db_instance.get_meta(f'excred:{int(uid)}')
    if not raw:
        return _platform_exchange_id()
    venue = (json.loads(raw) or {}).get('x')
    return str(venue) if venue else _platform_exchange_id()


def _quote_source(uid=None):
    """(exchange id, client) a price for this account must come from.

    No `uid`, or an account on the platform exchange: the platform's own
    client, exactly as before - the account's authenticated client is never
    built for a quote. An account connected elsewhere: ITS exchange, through
    its own client. Raises QuoteUnavailable when that exchange cannot be asked;
    the platform's price is never handed back in its place, because the same
    ticker can differ by double digits between exchanges.
    """
    platform = _platform_exchange_id()
    if uid is None:
        return platform, exchange_instance
    try:
        venue = _account_venue(uid)
    except Exception as e:
        raise QuoteUnavailable(f'the exchange registry could not be read ({type(e).__name__})')
    if venue == platform:
        return platform, exchange_instance
    try:
        own = _user_exchange(uid)
    except Exception as e:
        raise QuoteUnavailable(f'the {venue} client could not be built ({type(e).__name__})')
    if own is None:
        raise QuoteUnavailable(f'no {venue} client for this account')
    if getattr(own, 'exchange_id', venue) != venue:
        raise QuoteUnavailable(f'the account client is not a {venue} client')
    return venue, own


def position_mark_scope(trade_exchange, account_venue):
    """Can this account's quote be used for a trade opened on that exchange?

    B03: the paper payload priced every open position with the account's
    CURRENT venue quote. A historical Gate.io position inside an account now
    routed through Binance was therefore valued at a Binance price. Returns
    'own' only when both sides identify the same venue; 'unknown' when either
    side is unknown (no verified provenance) and 'other_venue' when they
    provably differ.
    """
    if not trade_exchange or not account_venue:
        return 'unknown'
    try:
        from core.paper_funding import venue_for_exchange
        a = venue_for_exchange(trade_exchange)
        b = venue_for_exchange(account_venue)
    except Exception:                             # noqa: BLE001 - reported
        a, b = str(trade_exchange).lower(), str(account_venue).lower()
    return 'own' if a == b else 'other_venue'


def cached_price(symbol, uid=None):
    """A quote for `symbol`, at most _PRICE_TTL_S old.

    With `uid` it is a quote on the exchange that account trades on (see
    _quote_source), or None when that exchange cannot be asked. The cache is
    keyed by (exchange, symbol), so two accounts on different exchanges can
    never be served each other's price.
    """
    import time as _t
    try:
        ex_id, quote = _quote_source(uid)
    except QuoteUnavailable as e:
        logger.debug(f"[user {uid}] no quote for {symbol}: {e}")
        return None                          # no price beats another exchange's
    key = (ex_id, symbol)
    hit = _price_cache.get(key)
    if hit and (_t.time() - hit[0]) < _PRICE_TTL_S:
        return hit[1]
    if not quote:
        return None
    try:
        tk = quote.fetch_ticker(symbol) or {}
        px = float(tk.get('last') or tk.get('close') or 0)
    except Exception:
        return hit[1] if hit else None       # stale beats blank - this exchange's own
    if px > 0:
        _price_cache[key] = (_t.time(), px)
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
        'blurb': 'Limit entries at pivot-built zones, traded with the 4h trend. '
                 'An entry that does not fill at once is cancelled, never left resting.',
        'paper_only': False,
    },
    # Gold & Oil: a strategy of its own (core/gold_oil.py). Crypto pairs are
    # never handed to it and gold/oil are never handed to Supply & Demand.
    # Paper only until the owner switches it on; /api/set_strategy moves the
    # account to paper when this is chosen.
    'gold_oil': {
        'label': 'Gold & Oil breakout',
        'short': 'Gold & Oil',
        # V14 (audit M4): the old text promised oil on every venue. Binance
        # lists no CL market at all, so the oil leg can never trade there and
        # the description said otherwise. The strategy itself is unchanged;
        # only the words and the per-venue availability report are honest now.
        'blurb': 'Trades 4h breakouts on gold (XAU/USDT) and WTI oil (CL/USDT) '
                 'with the 50/200 EMA trend. Fixed 3% stop, 10% target. '
                 'Only instruments your account\'s own exchange lists are '
                 'traded; one it does not list is reported as unavailable and '
                 'skipped, never routed to another venue. Paper only for now.',
        'paper_only': True,
        # pairs the strategy is configured with; availability is resolved per
        # venue and reported, never assumed
        'instruments': ['XAU/USDT', 'CL/USDT'],
    },
    # Pro plan only (core.strategy_access) and, until it is switched on, paper
    # only. `paper_only` stays False here on purpose: that flag makes
    # /api/set_strategy move an account to paper by itself, and this strategy
    # must never change anyone's mode - it refuses instead (_strategy_block).
    'adaptive': {
        'label': 'Adaptive · Pro plan',
        'short': 'Adaptive',
        'blurb': 'Trades a breakout and its retest, and only while Bitcoin is in a strong '
                 'trend and in that trend\'s direction. Can go weeks without a trade.',
        'paper_only': False,
    },
}

# Strategies whose REAL-MONEY entries are off until an operator switches them
# on. The engine holds the same two sets (main.py) and is what actually
# enforces them; these are here so the dashboard refuses what the engine would
# only ignore. The web process cannot import the engine, so a test pins the two
# equal. Adaptive was switched on by the owner on 2026-10-17. Supply & Demand
# V1 and V2 real money were switched off on 2026-11-21 (main.py says why);
# the owner switched V1 back on for a live test on 2026-11-23.
LIVE_OPT_IN_STRATEGIES = frozenset({'adaptive', 'supply_demand', 'gold_oil'})
LIVE_ENABLED_STRATEGIES = frozenset({'adaptive', 'supply_demand'})

# 2026-11-26: Supply & Demand V2 was retired; V1 is the one S&D strategy. A
# saved name that is no longer offered is read as the one that replaced it, so
# an account that still has it saved keeps trading without a migration.
STRATEGY_ALIASES = {'supply_demand_v2': 'supply_demand'}


def _strategy_of(settings):
    """The strategy this account runs. A retired name is read as its successor."""
    name = (settings or {}).get('strategy_mode') or 'supply_demand'
    return STRATEGY_ALIASES.get(name, name)


def _is_pro(user):
    """Whether this account is Pro right now - the engine's own rule
    (core.strategy_access): an admin, or a live subscription whose payment was
    confirmed and still covers now. Anything unreadable is not Pro."""
    uid = user['id']
    try:
        sub_active = bool(db_instance.active_subscription(uid))
    except Exception:
        sub_active = False
    row = {'id': uid, 'role': user.get('role'), 'sub_active': sub_active}
    return pro_map(db_instance, [row]).get(uid, False) is True


def _strategy_live_off(key):
    return key in LIVE_OPT_IN_STRATEGIES and key not in LIVE_ENABLED_STRATEGIES


def _strategy_block(user, key, real_mode, pro=None):
    """Why this account may not OPEN positions with strategy `key` in this
    mode: None, or {'code', 'status', 'message'}. The one rule behind every
    refusal below and behind what the pages show.

    It is about new entries only. Whatever the account already holds under
    the strategy is still managed by the engine, and nothing here says
    otherwise."""
    name = STRATEGIES.get(key, {}).get('short') or STRATEGIES.get(key, {}).get('label') or key
    if key in PRO_STRATEGIES:
        if pro is None:
            pro = _is_pro(user)
        if not strategy_allowed(key, pro):
            if not strategy_access.PAID_PRO_ENABLED:
                # Nothing an account can buy opens it yet: say so, rather
                # than point at an upgrade that does not exist.
                return {'code': 'pro_required', 'status': 403,
                        'message': f'{name} is in a limited release and is not available on '
                                   f'this account yet. Every other strategy stays available.'}
            return {'code': 'pro_required', 'status': 403,
                    'message': f'{name} is part of the Pro plan. Upgrade on the Billing page '
                               f'to use it - every other strategy stays available on your '
                               f'current plan.'}
    if real_mode and _strategy_live_off(key):
        return {'code': 'strategy_paper_only', 'status': 409,
                'message': f'{name} runs on paper only for now: real-money trading for it '
                           f'has not been switched on. Use it in paper mode, or choose '
                           f'another strategy for real money. Your mode has not been changed.'}
    return None


def _strategy_refusal(user, key, real_mode, where):
    """The server-side gate: None, or the response to return. Every path that
    can select a gated strategy, put it in real mode or start it goes through
    here, and every refusal is written to the audit log."""
    block = _strategy_block(user, key, real_mode)
    if not block:
        return None
    db_instance.log_action(user['id'], 'strategy_blocked',
                           f"user={user['id']} strategy={key} at={where} code={block['code']}",
                           _client_ip())
    return jsonify({'success': False, 'code': block['code'], 'strategy': key,
                    'error': block['message']}), block['status']


def _strategy_cards(pro):
    """The strategy list as the My Bot page shows it for this account."""
    cards = []
    try:
        registry, _ = lifecycle.load(db_instance)
    except Exception:
        registry = {}
    labels = {
        'APPROVED_FOR_LIVE': ('Approved for live', 've-pill-profit'),
        'PAPER_TEST': ('Paper only — testing', 've-pill-paper'),
        'VALIDATION': ('Validation only', 've-pill-neutral'),
        'REVIEW_REQUIRED': ('Review required', 've-pill-warn'),
        'REJECTED': ('Rejected — not live-ready', 've-pill-loss'),
        'SUSPENDED': ('Suspended', 've-pill-warn'),
        'LEGACY': ('Legacy — not live-ready', 've-pill-loss'),
        'RESEARCH': ('Research only', 've-pill-warn'),
    }
    for key, info in STRATEGIES.items():
        row = (registry.get(key) or {})
        state = str(row.get('state') or 'PAPER_TEST')
        qlabel, qtone = labels.get(state, (state.replace('_', ' ').title(), 've-pill-neutral'))
        card = dict(info, key=key, pro_only=key in PRO_STRATEGIES,
                    locked=not strategy_allowed(key, pro),
                    qualification=state, qualification_label=qlabel,
                    qualification_tone=qtone,
                    qualification_reason=row.get('reason'))
        if card['locked'] and not strategy_access.PAID_PRO_ENABLED:
            # No plan opens it yet, so an account that cannot use it is not
            # shown a locked card with an upgrade link that leads nowhere.
            # Its list is exactly the one it had before this strategy existed.
            continue
        if _strategy_live_off(key) or state != lifecycle.APPROVED_FOR_LIVE:
            card['paper_only'] = True            # real money is refused, not forced to paper
        if card['locked']:
            card['lock_reason'] = 'Pro plan only.'
            card['upgrade_url'] = url_for('billing')
        cards.append(card)
    return cards


def _strategy_state(user, uid, strategy, paper, pro):
    """What the status payload says about the account's CURRENT strategy:
    whether new entries are blocked and why, and what is still being managed
    under it - an open position or a resting entry is looked after by the
    engine whether or not the account may open another."""
    block = _strategy_block(user, strategy, real_mode=not paper, pro=pro)
    rows = [t for t in db_instance.get_open_trades(uid, include_paper=True)
            if (getattr(t, 'strategy', None) or 'supply_demand') == strategy
            and bool(getattr(t, 'is_paper', False)) == bool(paper)]
    resting = [] if paper else [
        t for t in db_instance.get_pending_trades(user_id=uid, strategy=strategy)
        if not getattr(t, 'is_paper', False)]
    managed = {'open': len(rows), 'resting': len(resting)}
    blocker = None
    if block:
        blocker = block['message']
        if managed['open'] or managed['resting']:
            held = ' and '.join(
                f"{n} {word}" for n, word in ((managed['open'], 'open position(s)'),
                                              (managed['resting'], 'resting order(s)')) if n)
            blocker += f' No new entries will be opened. Your {held} are still being managed.'
    return {'strategy': strategy, 'pro': pro, 'pro_only': strategy in PRO_STRATEGIES,
            'live_enabled': not _strategy_live_off(strategy),
            'entries_blocked': bool(block), 'code': block['code'] if block else None,
            'reason': block['message'] if block else None,
            'managed': managed, 'still_managed': bool(block) and bool(managed['open'] or managed['resting']),
            'blocker': blocker}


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
    # The body is JSON, so `strategy` can be ANY JSON value. A dict or list is
    # unhashable and used to raise TypeError inside the alias lookup - an
    # unhandled 500. Anything that is not a strategy name is just unknown.
    if not isinstance(want, str):
        return jsonify({'success': False, 'error': 'Unknown strategy.'}), 400
    want = STRATEGY_ALIASES.get(want, want)
    if want not in STRATEGIES:
        return jsonify({'success': False, 'error': 'Unknown strategy.'}), 400

    # Plan first, whatever else is true of the account: a Pro-only strategy is
    # refused here and not merely locked in the page.
    refused = _strategy_refusal(g.user, want, real_mode=False, where='set_strategy')
    if refused:
        return refused

    st = db_instance.get_user_settings(uid) or {}
    current = _strategy_of(st)
    if current == want:
        # An empty saved value means the default, but leaving it empty makes
        # the runtime card say "no saved strategy". Persist the default once.
        if not st.get('strategy_mode'):
            db_instance.update_user_settings(uid, strategy_mode=want)
        return jsonify({'success': True, 'strategy_mode': want,
                        'message': 'Already on that strategy.'})

    open_now = [t for t in db_instance.get_open_trades(uid, include_paper=True)
                if (getattr(t, 'strategy', None) or 'supply_demand') == current]
    if open_now:
        pairs = ', '.join(sorted({t.pair for t in open_now})[:5])
        return jsonify({
            'success': False,
            'error': f'You have {len(open_now)} open position(s) from your '
                     f'current strategy ({pairs}). Close them first — only '
                     f'that strategy knows how to manage them, so switching '
                     f'now would leave them unattended.'}), 400

    # A strategy whose real-money trading is off is refused on a real-money
    # account - never switched to paper for the user. Moving to paper is the
    # mode switch's job, and only that path checks for a resting live entry
    # the move would strand.
    refused = _strategy_refusal(g.user, want, real_mode=not st.get('paper_mode'),
                                where='set_strategy')
    if refused:
        return refused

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

    if not leaving_paper:
        # A resting live entry is stranded by this switch just as an open
        # position is: paper mode never looks at a live row, so a later fill
        # would have no stop placed for it.
        resting = [t for t in db_instance.get_pending_trades(user_id=uid)
                   if not getattr(t, 'is_paper', False)]
        if resting:
            pairs = ', '.join(sorted({t.pair for t in resting})[:5])
            return jsonify({
                'success': False,
                'error': f'You have {len(resting)} resting live entry order(s) '
                         f'({pairs}) still on the exchange. Switch mode once they '
                         f'have filled, expired or been cancelled — paper mode '
                         f'would leave them with nothing to place their stop.'}), 400

    if want_paper:
        strat = _strategy_of(st)
        if STRATEGIES.get(strat, {}).get('real_only'):
            return jsonify({
                'success': False,
                'error': f'{STRATEGIES[strat]["label"]} has no paper mode — it '
                         f'would look like it was running and never place '
                         f'anything. Pick a different strategy first.'}), 400

    if not want_paper:
        strat = _strategy_of(st)
        refused = _strategy_refusal(g.user, strat, real_mode=True, where='set_mode')
        if refused:
            return refused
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
        cred = xcred.active_connection(db_instance, uid)
        if cred:
            try:
                live_cfg = ConfigWriter().load_config()
            except Exception:
                live_cfg = {}
            if not _exchange_live_enabled(cred['exchange'], live_cfg):
                # Switching would look like real trading and place nothing:
                # the engine will not run a live runtime on this exchange.
                return jsonify({
                    'success': False, 'code': 'exchange_live_disabled',
                    'error': f"{xcred.label(cred['exchange'])} real-money trading is not "
                             f"switched on for this platform yet. Your key stays connected "
                             f"and this account stays on paper."}), 409

    # Account System v1 — the Live gate. Real money needs one of: admin,
    # a confirmed active paid plan, or an admin-approved Live request (the
    # account-system rollout grandfathered accounts that were already Live).
    # accounts.live_state is the single source; its reason explains the 403.
    if not want_paper:
        live = acct.live_state(db_instance, g.user)
        if not live.get('allowed'):
            why = {'NONE': 'Live trading needs approval for this account. Request it on '
                           'the Billing page — an admin confirms it.',
                   'LIVE_REQUESTED': 'Your Live request is waiting for an admin decision.',
                   'LIVE_REJECTED': 'Live access was not approved. Ask support for the reason.',
                   'LIVE_REVOKED': 'Live access was revoked by an admin.'}.get(
                       live.get('status'), 'Live trading is not available on this account.')
            return jsonify({'success': False, 'code': 'live_approval_required',
                            'error': why}), 403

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


def _exchange_live_enabled(exchange_id, cfg=None):
    """Whether real orders may be sent to this exchange on this platform.

    Gate.io execution stays opt-in until an operator names it in
    `live_enabled_exchanges` (or LIVE_ENABLED_EXCHANGES). The engine already
    refuses the runtime; this is only so the dashboard tells the truth.
    """
    try:
        from core.exchange_factory import live_execution_enabled
        return bool(live_execution_enabled(exchange_id, cfg if cfg is not None else {}))
    except Exception:
        return False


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
    return bool(st.get('paper_mode')), (_strategy_of(st))


@app.route('/api/my_paper', methods=['GET'])
@subscription_required(_db)
def api_my_paper():
    """The caller's own paper track — equity, record and open book."""
    uid = _scope_uid()
    paper, strategy = _viewer_paper_track(uid)
    if not paper:
        return jsonify({'paper': False})

    closed = db_instance.strategy_trades(uid, strategy, True, limit=None)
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
                if (getattr(t, 'strategy', None) or 'supply_demand') == strategy
                and getattr(t, 'is_paper', False)]

    # Running PnL on the open book. Prices come from the platform's PUBLIC
    # market data — a paper account has no key of its own and needs none, since
    # this is a quote, not an account query. An account that IS connected to
    # another exchange is quoted there instead; with no quote from it, the
    # position simply has no running figure.
    live = {}
    # B03: positions we could not price, and why. They are excluded from the
    # sum AND reported, so `unrealised` is null rather than silently partial.
    unpriced = []
    try:
        account_venue = _account_venue(uid)
    except Exception:                             # noqa: BLE001 - reported
        account_venue = None
    for t in openrows:
        try:
            scope = position_mark_scope(getattr(t, 'exchange', None),
                                        account_venue)
            if scope != 'own':
                unpriced.append({
                    'pair': t.pair, 'trade_id': t.id,
                    'reason': ('position venue is unknown'
                               if scope == 'unknown'
                               else 'position is on another venue')})
                continue
            px = cached_price(t.pair, uid=uid)
            if not px or px <= 0:
                unpriced.append({'pair': t.pair, 'trade_id': t.id,
                                 'reason': 'no quote'})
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

            # A11: two different questions, two different numbers.
            #   pnl        - what the position is worth at the current mark
            #   pnl_bracket- what the simulation will book when the candle
            #                closes (clamped to the bracket)
            # V13 published only the clamped one under the name `unrealised`,
            # so a position deep past its target read as if it had already
            # exited there.
            mark_pnl = round((px - t.entry_price) * t.amount * d, 4)
            brk_pnl = round((fill - t.entry_price) * t.amount * d, 4)
            live[t.id] = {
                'pair': t.pair,
                'price': px,
                'pnl': mark_pnl,
                'pnl_pct': round((px - t.entry_price) / t.entry_price * 100 * d, 2),
                'pnl_bracket': brk_pnl,
                'valuation': 'bracket_pending' if pending else 'mark',
                # Set when the bracket has already been passed and the exit is
                # only waiting for the candle to close.
                'pending': pending,
            }
        except Exception as e:                    # noqa: BLE001 - reported
            unpriced.append({'pair': t.pair, 'trade_id': t.id,
                             'reason': f'price error ({type(e).__name__})'})
            continue
    # B03/B11: an open position without a usable mark makes the total unknown,
    # never a sum over the subset that happened to be priceable.
    complete = not unpriced and len(live) == len(openrows)
    unrealised = (round(sum(v['pnl'] for v in live.values()), 4)
                  if complete else None)
    unrealised_bracket = (round(sum(v['pnl_bracket'] for v in live.values()), 4)
                          if complete else None)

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

    # Money components, named (V14, audit M3). `equity` is realised money
    # including funding; `equity_mtm` adds the open book. Fees live inside the
    # realised P&L of each closed trade and are reported beside it.
    try:
        funding_total = round(float(db_instance.paper_funding_total(uid, strategy)
                                    or 0.0), 4)
    except Exception:
        funding_total = None
    fees_total = round(sum(float(t['fees'] or 0) for t in closed
                           if t.get('fees') is not None), 4)
    try:
        coverage_rows = db_instance.funding_coverage_rows(uid, strategy)
    except Exception:
        coverage_rows = []
    funding_gaps = [c for c in coverage_rows
                    if c.get('status') not in ('complete', 'not_applicable',
                                               'no_settlement')]
    # B04: say whether the evidence is present, missing or stale - an empty
    # table is not "nothing to check" for a book that holds perpetuals. Spot
    # instruments are exempt only when the venue says they are spot; an
    # unclassifiable pair stays an obligation (fail closed).
    funding_evidence_state = 'not_applicable'
    try:
        from core.funding_summary import (_coverage_state,
                                          funding_obligation_scopes)
        try:
            from core.instrument_metadata import lookup as _im_lookup
        except Exception:                         # noqa: BLE001 - reported
            _im_lookup = None
        obligations = funding_obligation_scopes(openrows, _im_lookup)
        state = _coverage_state(db_instance, uid, strategy, obligations)
        funding_evidence_state = state['state']
    except Exception:                             # noqa: BLE001 - reported
        funding_evidence_state = 'unreadable'

    return jsonify({
        'paper': True, 'strategy': strategy,
        'start_equity': start,
        # `equity` is kept for older clients; the explicit names below are
        # the contract from V14 onward.
        'equity': round(equity, 2),
        'equity_realised': round(equity, 4),
        # A11: `equity_mtm` is the raw mark; `equity_bracket` is what the
        # simulation books. They differ only while a bracket is pending.
        'equity_mtm': (round(equity + unrealised, 4)
                       if complete else None),
        'equity_bracket': (round(equity + unrealised_bracket, 4)
                           if complete else None),
        'fees': fees_total,
        'funding': funding_total,
        'funding_coverage': coverage_rows,
        'funding_coverage_gaps': funding_gaps,
        'funding_evidence_state': funding_evidence_state,
        'pnl': round(pnl, 4), 'pnl_pct': round(pnl / start * 100, 2) if start else 0,
        'today_pnl': round(today_pnl, 4),
        'unrealised': unrealised,
        'unrealised_bracket': unrealised_bracket,
        'unpriced': unpriced,
        'valuation': ('unavailable' if not complete else
                      'bracket_pending'
                      if any(v.get('pending') for v in live.values())
                      else 'mark_to_market'),
        # equity + what the open book is worth at the current mark
        'equity_live': (round(equity + unrealised, 2)
                        if complete else None),
        'closed': len(closed), 'wins': wins,
        'win_rate': round(wins / len(closed) * 100, 1) if closed else None,
        'max_drawdown': round(max_dd, 2),
        'current_drawdown': current_dd,
        'peak_equity': round(peak, 2),
        'worst_losing_streak': worst_streak,
        'best_winning_streak': best_win_streak,
        'open': [{'pair': t.pair, 'side': t.side, 'entry': t.entry_price,
                  'stop': t.stop_loss, 'target': t.take_profit,
                  'exchange': getattr(t, 'exchange', None),
                  'price': (live.get(t.id) or {}).get('price'),
                  'pnl': (live.get(t.id) or {}).get('pnl'),
                  'pnl_pct': (live.get(t.id) or {}).get('pnl_pct'),
                  'pnl_bracket': (live.get(t.id) or {}).get('pnl_bracket'),
                  'valuation': (live.get(t.id) or {}).get(
                      'valuation', 'unavailable'),
                  'pending': (live.get(t.id) or {}).get('pending'),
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
            rows = [t for t in rows if (t.strategy or 'supply_demand') == strategy]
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
                # Quoted on the account's OWN exchange. If that exchange cannot
                # be asked this raises, and the row keeps no live price and its
                # stored PnL - never another exchange's price.
                ticker = _quote_source(uid)[1].fetch_ticker(t.pair)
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
            'original_stop_loss': getattr(t, 'original_stop_loss', None),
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
                # The handler's own snapshot: the same figures the engine
                # budgets with, read the right way for Binance AND Gate.io
                # (the raw Binance field names never exist on a Gate reply).
                out['order_margin'] = float(ex.get_margin_snapshot(require_positive=False)['order_margin'])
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
    try:
        # The engine's own reading (run_live budgets on exactly this), so the
        # panel and the engine can never disagree - and it works for Gate.io.
        snap = {k: float(v) for k, v in ex.get_margin_snapshot(require_positive=False).items()
                if k in ('wallet', 'available', 'position_margin', 'order_margin')}
    except Exception as e:
        out['error'] = public_error(e, context='margin status', uid=uid)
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
                   reason_text='Your exchange reports no futures wallet balance, so the bot opens no new trades. Deposit USDT into the USDT-M futures wallet.')
    elif snap['cap_left'] <= 0:
        out.update(entries_paused=True, reason_code='MARGIN_CAP',
                   reason_text=(f"Open positions and resting orders already use "
                                f"{snap['used_pct']:.0f}% of your wallet; the bot opens new trades "
                                f"only while margin in use is below "
                                f"{limits['max_margin_utilization_pct']:.0f}%."))
    elif snap['spendable'] <= 0:
        out.update(entries_paused=True, reason_code='INSUFFICIENT_AVAILABLE_MARGIN',
                   reason_text=(f"Your exchange shows too little free margin after the "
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
        mode = _strategy_of(st)
        paper = bool(st.get('paper_mode'))

        openrows = [t for t in db_instance.get_open_trades(
            user_id=uid, include_paper=True)
            if (getattr(t, 'strategy', None) or 'supply_demand') == mode]
        closed = db_instance.strategy_trades(uid, mode, paper, limit=200)

        pnl = sum(float(t['pnl'] or 0) for t in closed)
        wins = sum(1 for t in closed if (t['pnl'] or 0) > 0)
        # V14 (audit M3): the lab hardcoded a 100 start stake and reported
        # realised-only equity, so it disagreed with the engine's own sizing
        # base and silently hid funding. Both now come from the same helpers
        # the engine uses.
        start = paper_start_equity(mode)
        fees = sum(float(t['fees'] or 0) for t in closed
                   if t.get('fees') is not None)
        try:
            funding = db_instance.paper_funding_total(uid, mode) or 0.0
            equity = db_instance.paper_momentum_equity(uid, start,
                                                       strategy=mode) \
                if paper else None
        except Exception:
            funding, equity = 0.0, (round(start + pnl, 2) if paper else None)
        tracks.append({
            'user_id': uid, 'email': u['email'], 'strategy': mode,
            'paper': paper, 'bot_enabled': bool(u['bot_enabled']),
            'has_key': bool(u['api_connected']),
            'closed': len(closed), 'wins': wins,
            'win_rate': round(wins / len(closed) * 100, 1) if closed else None,
            'pnl': round(pnl, 4),
            'fees': round(fees, 6),
            'funding': round(funding, 6),
            'equity': round(equity, 2) if paper else None,
            'equity_realised': round(equity, 4) if paper else None,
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
    return render_template('admin.html', branding=get_branding(), mode=get_current_mode(),
                           user=g.user, stats=db_instance.platform_stats(),
                           users=db_instance.list_users(), plans=PLANS,
                           coupons=db_instance.list_coupons(),
                           redemptions=db_instance.coupon_redemptions(limit=15),
                           platform_status=db_instance.get_bot_state())


@app.route('/admin/terminal')
@admin_required(_db)
def admin_terminal():
    open_trades = db_instance.get_open_trades() or []
    return render_template('admin_terminal.html', stats=db_instance.platform_stats(),
                           open_trades=open_trades,
                           platform_status=db_instance.get_bot_state(),
                           branding=get_branding(), user=g.user)


def _manage_refusal(uid):
    """None when the signed-in admin may act on account `uid`, else the 403
    response. accounts.may_manage is the rule: nobody acts on their own
    account or the platform owner's here, and only the owner manages another
    admin. Without it any admin could suspend the owner, revoke the owner's
    plan, or take a password-reset link for the owner's account."""
    try:
        target = db_instance.get_user(int(uid))
    except (TypeError, ValueError):
        target = None
    if not target:
        return jsonify({'success': False, 'error': 'No such user.'}), 404
    why = acct.may_manage(db_instance, g.user, target)
    if why:
        db_instance.log_action(g.user['id'], 'admin_action_refused',
                               f'user={target["id"]} {request.path}', _client_ip())
        return jsonify({'success': False, 'error': why}), 403
    return None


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
    refused = _manage_refusal(uid)
    if refused:
        return refused
    ok = db_instance.grant_subscription(uid, plan, days, amount,
                                        notes=f'Granted by {g.user["email"]}')
    db_instance.log_action(g.user['id'], 'grant_subscription',
                           f'user={uid} plan={plan} days={days}', _client_ip())
    return jsonify({'success': ok})


@app.route('/admin/api/revoke', methods=['POST'])
@admin_required(_db)
def admin_revoke():
    uid = (request.json or {}).get('user_id')
    if not uid:
        return jsonify({'success': False, 'error': 'Missing user.'}), 400
    refused = _manage_refusal(uid)
    if refused:
        return refused
    ok = db_instance.revoke_subscriptions(uid)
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
    refused = _manage_refusal(uid)
    if refused:
        return refused
    ok = db_instance.set_user_status(uid, status)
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
    refused = _manage_refusal(uid)
    if refused:
        return refused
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
    refused = _manage_refusal(uid)
    if refused:
        return refused

    token = db_instance.generate_reset_token(uid)
    if not token:
        return jsonify({'success': False, 'error': 'Could not generate reset token.'}), 500
    
    reset_link = public_base_url() + url_for('user_reset_password', token=token)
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


@app.route('/admin/api/users', methods=['GET'])
@admin_required(_db)
def admin_users():
    def iso(d):
        return d.isoformat() if d else None
    return jsonify({
        'stats': db_instance.platform_stats(),
        'users': [{**u, 'created_at': iso(u['created_at']),
                   'last_login': iso(u['last_login']),
                   'expires_at': iso(u['expires_at'])}
                  for u in db_instance.list_users()],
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

    # The adapter follows THIS user's exchange, so a Gate.io account reads its
    # balance from Gate.io. The cache key includes it: changing exchange must
    # never hand back the previous venue's client.
    from core.exchange_factory import build_exchange_handler, user_exchange_id
    exchange_id = user_exchange_id(db_instance, user_id)
    fingerprint = hash((enc_key, enc_secret, exchange_id))
    with _exchange_cache_lock:
        cached = _exchange_cache.get(user_id)
        if cached and cached[0] == fingerprint:
            return cached[1]

    cw = ConfigWriter()
    handler = build_exchange_handler(cw.load_config(), exchange_id,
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
    strategy = _strategy_of(st)
    pro = _is_pro(g.user)
    access = _strategy_state(g.user, uid, strategy, paper, pro)
    out = {
        'connected': connected,
        'verified': bool(st.get('api_verified')),
        'bot_enabled': bool(st.get('bot_enabled')),
        'paper_mode': paper,
        'health_status': st.get('health_status') or 'READY',
        'safe_mode_reason': st.get('safe_mode_reason'),
        'strategy_mode': strategy,
        'strategies': _strategy_cards(pro),
        'pro': pro,
        # Whether the CURRENT strategy may open positions for this account in
        # this mode, why not, and what is still managed under it regardless.
        'strategy_access': access,
        'risk_per_trade_percent': st.get('risk_per_trade_percent'),
        'max_open_trades': st.get('max_open_trades'),
        'daily_loss_limit_percent': st.get('daily_loss_limit_percent'),
        'balance': None, 'balance_error': None,
        'open_positions': len(db_instance.get_open_trades(user_id=uid)),
    }
    # What the engine actually uses for this strategy (the setting above is
    # what the account typed; a strategy may size from its own figure).
    try:
        eff_risk, eff_slots, eff_src = _effective_risk(strategy, st)
        out.update(effective_risk_percent=eff_risk, effective_max_open=eff_slots,
                   risk_source=eff_src)
    except Exception as e:
        logger.warning(f"[user {uid}] effective risk not computed: {e}")
    # Which exchange this account trades on: what it has connected, what it
    # picked, and what it may pick. One connection at a time, always.
    cred = xcred.active_connection(db_instance, uid)
    out['exchange'] = (cred or {}).get('exchange')
    out['exchange_label'] = xcred.label(out['exchange']) if out['exchange'] else None
    out['selected_exchange'] = xcred.selected_exchange(db_instance, uid) or out['exchange']
    out['exchanges'] = [{'id': x, 'label': xcred.label(x)} for x in xcred.SELECTABLE]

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
        if access['blocker']:
            blockers.append(access['blocker'])
        out['blockers'] = blockers
        out['can_trade'] = not blockers
        out['min_balance'] = 0
        # Same enabled-vs-alive distinction as the live branch below (V07).
        hb_raw = db_instance.get_meta('last_heartbeat')
        alive = False
        if hb_raw:
            try:
                hb = datetime.fromisoformat(str(hb_raw))
                if hb.tzinfo is None:
                    hb = hb.replace(tzinfo=timezone.utc)
                age = (datetime.now(timezone.utc) - hb).total_seconds()
                alive = (-runtime_status.HEARTBEAT_FUTURE_TOLERANCE_S <= age
                         <= runtime_status.HEARTBEAT_MAX_AGE_S)
            except (ValueError, TypeError):
                alive = False
        out['engine_alive'] = alive
        return jsonify(out)

    if connected:
        try:
            ex = _user_exchange(uid)
            out['balance'] = round(ex.get_actual_wallet_balance(), 2)
            out['available'] = round(ex.get_actual_balance(), 2)
        except Exception as e:
            out['balance_error'] = public_error(e, context='my_bot balance', uid=uid)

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
        blockers.append('Connect your exchange API key (Binance or Gate.io).')
    elif out['balance_error']:
        blockers.append('Your API key is not responding — reconnect it.')
    elif (out['balance'] or 0) <= 0:
        blockers.append('Your futures wallet is empty. Deposit USDT into your '
                        'USDT-M Futures wallet to start trading.')
    elif (out['available'] or 0) < min_balance:
        blockers.append(
            f'Balance is below the minimum order size. You need at least '
            f'${min_balance} available (the exchange minimum order is ${min_trade:g}).')
    if connected and not out['bot_enabled'] and (st.get('health_status') or 'READY') != 'SAFE':
        # Not while SAFE: Start is refused then, so "press Start" would be wrong.
        blockers.append('Your bot is stopped — press Start.')
    if db_instance.get_bot_state() == 'paused':
        blockers.append('Trading is paused platform-wide by the administrator.')
    if (st.get('health_status') or 'READY') == 'SAFE':
        blockers.append(_safe_blocker(st))
    if out['exchange'] and not _exchange_live_enabled(out['exchange'], cfg):
        # The engine refuses a real-money runtime on an exchange this platform
        # has not switched on, so the page must not imply trading is imminent.
        blockers.append(f"{xcred.label(out['exchange'])} real-money trading is not switched "
                        f"on for this platform yet, so no orders will be placed. Your key "
                        f"is stored and verified.")
    if dry_run:
        blockers.append('Dry-run is ON. The engine will simulate orders until dry_run is disabled.')
    if access['blocker']:
        blockers.append(access['blocker'])

    out['blockers'] = blockers
    out['can_trade'] = not blockers
    out['min_balance'] = min_balance
    # Enabled is a CONFIG flag; alive is a RUNTIME fact (a fresh engine
    # heartbeat). The page must not say "running" for a bot whose engine has
    # stopped reporting - that is how "Bot is running" sat next to "no
    # heartbeat" in the same panel (independent audit V07).
    hb_raw = db_instance.get_meta('last_heartbeat')
    alive = False
    if hb_raw:
        try:
            from datetime import datetime as _dt
            hb = _dt.fromisoformat(str(hb_raw))
            if hb.tzinfo is None:
                hb = hb.replace(tzinfo=timezone.utc)
            age = (datetime.now(timezone.utc) - hb).total_seconds()
            alive = -runtime_status.HEARTBEAT_FUTURE_TOLERANCE_S <= age <= runtime_status.HEARTBEAT_MAX_AGE_S
        except (ValueError, TypeError):
            alive = False
    out['engine_alive'] = alive
    return jsonify(out)


# ──────────────────────────────────────────────
# Credential-change safety guard
# ──────────────────────────────────────────────
def _open_real_money_trades(uid):
    """How many real-money positions or resting entries this account still has.

    Paper rows are not counted: a simulated book has no exchange to lose.
    """
    from sqlalchemy import or_
    from database.models import Trade
    session = db_instance.get_session()
    try:
        return session.query(Trade).filter(
            Trade.user_id == uid,
            Trade.status.in_(('OPEN', 'PENDING')),
            or_(Trade.is_paper == False, Trade.is_paper.is_(None))).count()   # noqa: E712
    finally:
        db_instance.Session.remove()


def _credential_change_blocked(uid, action):
    """The response to return when an exchange credential must NOT be touched,
    or None when the change may go ahead.

    Removing or replacing the key while a real position or resting order is
    live leaves it to its exchange-side stop alone: nothing reconciles it,
    nothing replaces a bracket that fires or is cancelled, and the engine
    drops the runtime that was managing it. So the credential stays put until
    the book is flat.

    `force` is an admin-only, audited override - the page never sends it, so
    an ordinary click cannot bypass this. A count that cannot be read blocks
    too: when we do not know whether money is at risk, the safe answer is to
    change nothing.
    """
    try:
        open_rows = _open_real_money_trades(uid)
    except Exception as e:
        logger.error(f"[user {uid}] {action}: open-position check failed: {type(e).__name__}")
        db_instance.log_action(uid, f'{action}_refused',
                               f'user={uid} open-position check failed', _client_ip())
        return jsonify({'success': False, 'code': 'position_check_failed',
                        'error': 'Your open positions could not be checked just now, so the '
                                 'exchange connection was left untouched. Try again in a moment.'}), 503
    if not open_rows:
        return None
    forced = bool((request.get_json(silent=True) or {}).get('force'))
    if forced and (g.user or {}).get('role') == 'admin':
        logger.warning(f"[user {uid}] {action}: ADMIN OVERRIDE with {open_rows} "
                       f"open real-money row(s)")
        db_instance.log_action(uid, f'{action}_override',
                               f'user={uid} admin override, {open_rows} open real-money row(s)',
                               _client_ip())
        return None
    db_instance.log_action(uid, f'{action}_refused',
                           f'user={uid} {open_rows} open real-money row(s)', _client_ip())
    return jsonify({
        'success': False, 'code': 'open_positions', 'open_positions': open_rows,
        'error': f'You have {open_rows} open real-money position(s) or resting order(s). '
                 f'Close them first - the bot manages them with this API key, and removing it '
                 f'would leave them with nothing but their exchange-side stop.'}), 409


@app.route('/api/connect_exchange', methods=['POST'])
@subscription_required(_db)
def connect_exchange():
    """Validates the key against the exchange before storing it, and performs initial pair discovery."""
    data = request.json or {}
    api_key = (data.get('api_key') or '').strip()
    api_secret = (data.get('api_secret') or '').strip()
    if not api_key or not api_secret:
        return jsonify({'success': False, 'error': 'Enter both the API key and the secret.'}), 400

    # Replacing a stored key carries the same risk as removing it: the running
    # bot manages open positions with the key it already has. Checked before
    # the exchange is contacted, so a refusal is immediate and nothing is sent.
    if (db_instance.get_user_settings(g.user['id']) or {}).get('api_key_enc'):
        blocked = _credential_change_blocked(g.user['id'], 'replace_exchange_credential')
        if blocked:
            return blocked

    cw = ConfigWriter()
    cfg = cw.load_config()
    uid = g.user['id']
    # This request's exchange, else the one chosen on the selector, else the
    # platform's own - which is what a page that sends no exchange means, so
    # the existing Binance flow resolves exactly as it always has.
    exchange_id = str(data.get('exchange') or xcred.selected_exchange(db_instance, uid)
                      or cfg.get('exchange', 'binance')).lower()
    exchange_label = xcred.label(exchange_id)
    fingerprint = xcred.key_fingerprint(exchange_id, api_key)

    # ONE active connection per account, and never a key another account
    # holds. The open-position guard above already covers the real-money case,
    # so replacing a key stays allowed here - it always has been.
    blocked = xcred.registry_blocker(db_instance, uid, exchange_id, fingerprint, replace=True)
    if blocked:
        code, message = blocked
        db_instance.log_action(uid, 'connect_exchange_refused',
                               f'user={uid} exchange={exchange_id} {code}', _client_ip())
        return jsonify({'success': False, 'code': code, 'error': message}), \
            400 if code == 'exchange_not_supported' else 409

    if exchange_id == 'gateio':
        # Gate.io is verified through its own adapter, against Gate's real
        # authenticated endpoints: futures account access, one-way position
        # mode, market access and trading scope - without placing anything.
        # The one change it may make, as the page says next to the button: an
        # account in hedge mode with nothing open is switched to one-way.
        from core.gateio_handler import GateioHandler, GateVerificationError, gate_client_class
        probe = None
        try:
            probe = GateioHandler(dict(cfg, dry_run=False), api_key=api_key,
                                  api_secret=api_secret, user_id=uid,
                                  client_class=gate_client_class(ccxt))
            checked = probe.verify_connection(switch_hedge=True)
            wallet = float(checked['wallet'])
            if checked.get('switched_mode'):
                db_instance.log_action(uid, 'gateio_position_mode_switched',
                                       f'user={uid} dual -> single (nothing open, on connect)',
                                       _client_ip())
        except GateVerificationError as ge:
            db_instance.log_action(uid, 'connect_exchange_refused',
                                   f'user={uid} exchange=gateio check={ge.code}', _client_ip())
            return jsonify({'success': False, 'code': f'gateio_{ge.code}',
                            'error': ge.message}), 400
        except Exception as e:
            return jsonify({'success': False,
                            'error': public_error(e, context='API key verification', uid=uid,
                                                  exchange=exchange_label)}), 400
        finally:
            if probe is not None:
                probe.close()
        resp = _store_exchange_connection(uid, cw, exchange_id, exchange_label,
                                          api_key, api_secret, fingerprint, wallet)
        if checked.get('switched_mode') and getattr(resp, 'status_code', None) == 200:
            body = resp.get_json() or {}
            body['notice'] = ('Your Gate.io futures account was in hedge (dual) mode with nothing '
                              'open, so it was switched to one-way mode - the mode the bot trades in.')
            resp = jsonify(body)
        return resp
    try:
        ex_class = getattr(ccxt, exchange_id)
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

        # Trading permission, read - never by writing to the account. The
        # old probe called set_leverage(10) on a live pair, which silently
        # changed the user's leverage on a symbol they might trade by hand.
        # Binance reports a key's scopes at /sapi/v1/account/apiRestrictions.
        try:
            try:
                scopes = test.sapi_get_account_apirestrictions() if exchange_id == 'binance' else None
            finally:
                if hasattr(test, 'session') and test.session:
                    test.session.close()
        except Exception as le:
            lmsg = str(le)
            if '-2015' in lmsg or '-2014' in lmsg or 'permission' in lmsg.lower():
                raise PermissionError(
                    f'{exchange_label} would not let this key read its own permissions. '
                    f'Check the key is active and that this server\'s IP is on its allow list.')
            scopes = None
            logger.warning(f"[user {g.user['id']}] key scopes could not be read "
                           f"({type(le).__name__}) - futures permission not confirmed here")
        if isinstance(scopes, dict) and str(scopes.get('enableFutures')).lower() not in ('true', '1'):
            raise PermissionError(
                'This key can read your account but cannot trade futures. '
                f'In {exchange_label} open the key and turn ON "Enable Futures".')
        # The site promises the bot cannot withdraw. That is only true of a key
        # without withdrawal permission, so a key that has it is refused.
        if isinstance(scopes, dict) and str(scopes.get('enableWithdrawals')).lower() in ('true', '1'):
            raise PermissionError(
                'This key can WITHDRAW funds. The bot never needs that. '
                f'In {exchange_label} edit the key, turn OFF "Enable Withdrawals", then connect it again.')

    except PermissionError as pe:
        logger.warning(f"[user {g.user['id']}] key rejected: trade scope missing")
        return jsonify({'success': False, 'error': str(pe)}), 400
    except Exception as e:
        return jsonify({'success': False,
                        'error': public_error(e, context='API key verification', uid=g.user['id'],
                                              exchange=exchange_label)}), 400

    return _store_exchange_connection(uid, cw, exchange_id, exchange_label,
                                      api_key, api_secret, fingerprint, wallet)


def _store_exchange_connection(uid, cw, exchange_id, exchange_label, api_key, api_secret,
                               fingerprint, wallet):
    """Record a VERIFIED key as this account's ONE active connection.

    The key and secret are stored encrypted; only an irreversible fingerprint
    is registered or written to the audit log. The registry row is what the
    engine reads to pick this user's adapter, and it is written in the same
    step as the credential - never one without the other.

    The bot is deliberately NOT stopped here: connecting or replacing a key
    has never stopped it, and this is not the change that should start.
    """
    code, previous = xcred.store(db_instance, uid, exchange_id, fingerprint,
                                 cw.encrypt_secret(api_key), cw.encrypt_secret(api_secret))
    if code:
        logger.error(f"[user {uid}] credential not stored: {code}")
        return jsonify({'success': False, 'code': code, 'error': previous}), 500
    if previous:
        db_instance.log_action(uid, 'replace_exchange_credential',
                               f'user={uid} exchange={exchange_id} old={previous[:12]} '
                               f'new={fingerprint[:12]}', _client_ip())
    db_instance.log_action(uid, 'connect_exchange',
                           f'user={uid} exchange={exchange_id} key={fingerprint[:12]}',
                           _client_ip())
    # We don't block on full PairManager ranking here, just tell the UI we're good.
    return jsonify({'success': True, 'balance': round(wallet, 2), 'exchange': exchange_label})


@app.route('/api/exchange_select', methods=['POST'])
@subscription_required(_db)
def exchange_select():
    """Remember which exchange this account will connect.

    A choice only: nothing is verified, nothing is stored, no exchange is
    contacted. An account that already has a connection cannot switch
    underneath it - that key has to be removed first, which is guarded by the
    open-position check.
    """
    uid = g.user['id']
    want = str((request.json or {}).get('exchange') or '').lower()
    if want not in xcred.SELECTABLE:
        return jsonify({'success': False, 'code': 'exchange_required',
                        'error': 'Choose Binance or Gate.io.'}), 400
    current = xcred.active_connection(db_instance, uid)
    if current and current['exchange'] != want:
        return jsonify({'success': False, 'code': 'exchange_active',
                        'error': f"{xcred.label(current['exchange'])} is your active exchange. "
                                 f"Remove that connection before choosing "
                                 f"{xcred.label(want)}: only one exchange can be connected "
                                 f"at a time."}), 409
    if not xcred.select_exchange(db_instance, uid, want):
        return jsonify({'success': False, 'error': 'Could not save your choice.'}), 500
    db_instance.log_action(uid, 'exchange_select', f'user={uid} exchange={want}', _client_ip())
    return jsonify({'success': True, 'exchange': want, 'label': xcred.label(want)})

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
    # Never remove the key a live position is being managed with.
    blocked = _credential_change_blocked(uid, 'disconnect_exchange')
    if blocked:
        return blocked
    # Stop trading first — never leave a bot running without credentials. The
    # registry row goes with the key: the account has no exchange again, so
    # the next connection is free to be a different one.
    previous = xcred.clear(db_instance, uid)
    if previous is False:
        return jsonify({'success': False,
                        'error': 'Could not remove the API key. Nothing was changed — '
                                 'try again.'}), 500
    db_instance.log_action(uid, 'disconnect_exchange',
                           f"user={uid} exchange={(previous or {}).get('exchange') or '-'}",
                           _client_ip())
    return jsonify({'success': True})


@app.route('/api/my_bot', methods=['POST'])
@login_required(_db)
def my_bot_control():
    uid = g.user['id']
    data = request.json or {}
    action = data.get('action')
    # A lapsed plan must never remove the owner's ability to STOP. Every other
    # action still requires an active subscription (or admin support).
    if (action != 'stop' and g.user.get('role') != 'admin'
            and not db_instance.active_subscription(uid)):
        return jsonify({'error': 'subscription_required'}), 402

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
            # A strategy this account may not open positions with - not on
            # its plan, or not in this mode - is not started: the engine
            # would hold every entry and the page would show a running bot
            # that can never trade. Stopping is always allowed.
            refused = _strategy_refusal(g.user, _strategy_of(st),
                                        real_mode=not paper, where='bot_start')
            if refused:
                return refused
            if not paper and not st.get('api_key_enc'):
                return jsonify({'success': False,
                                'error': 'Connect your Binance API key first.'}), 400
            if not paper:
                # The same Live gate /api/set_mode applies. Without it a
                # revoked approval or a lapsed paid plan could simply press
                # Stop then Start and keep trading real money.
                live = acct.live_state(db_instance, g.user)
                if not live.get('allowed'):
                    db_instance.log_action(uid, 'bot_start_refused_live',
                                           str(live.get('status'))[:40], _client_ip())
                    return jsonify({'success': False, 'code': 'live_approval_required',
                                    'error': 'Live trading is not available on this account '
                                             'any more. Switch to paper, or request Live on the '
                                             'Billing page.'}), 403
        changes = {'bot_enabled': action == 'start'}
        if action == 'start' and not st.get('strategy_mode'):
            # The strategy the page shows as selected is the one started:
            # recorded, so the engine runs a choice rather than a default.
            changes['strategy_mode'] = 'supply_demand'
        db_instance.update_user_settings(uid, **changes)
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

    Prices come from the PLATFORM client, which is public market data, unless
    the account is connected to another exchange: a price is NOT identical
    across exchanges, so that account is settled at its own exchange's price.
    A balance is never read here.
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
                    # The account's OWN exchange. If it cannot be asked this
                    # raises: the trade is counted as failed and left open,
                    # not settled at another exchange's price.
                    t = _quote_source(uid)[1].fetch_ticker(trade.pair) or {}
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
@login_required(_db)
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
        cancelled = 0
        # Resting entry orders first. Left on the exchange, one could fill
        # minutes after this reply said everything was closed and the bot was
        # stopped - a new real-money position on an account its owner had
        # just emptied. A row is marked CANCELLED only once the exchange
        # confirms the order is gone with nothing filled; anything else stays
        # PENDING for the engine, which still protects a fill.
        for pending in db_instance.get_pending_trades(user_id=uid):
            if getattr(pending, 'is_paper', False):
                continue
            try:
                oid = getattr(pending, 'entry_order_id', None)
                if not oid:
                    failed += 1          # placement state unknown: the engine's recovery owns it
                    continue
                ex.cancel_entry_order(pending.pair, oid)
                status = ex.fetch_entry_order(pending.pair, oid)[0]
                if status == 'gone':
                    db_instance.cancel_pending(pending.id, 'Manual Emergency Close')
                    cancelled += 1
                else:
                    failed += 1
                    logger.warning(f"[user {uid}] emergency close: resting order of #{pending.id} "
                                   f"{pending.pair} is '{status}', not confirmed cancelled - left PENDING")
            except Exception as e:
                failed += 1
                logger.error(f"[user {uid}] emergency cancel failed on #{pending.id}: {e}")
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
        db_instance.log_action(uid, 'my_close_all',
                               f'closed={closed} cancelled={cancelled} failed={failed}', _client_ip())
        return jsonify({'success': True, 'closed_count': closed, 'failed_count': failed,
                        'cancelled_orders': cancelled})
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
    reg, lc_err = lifecycle.load(db)
    lc_name = (st or {}).get('strategy_mode')
    return jsonify({
        'status': _describe_runtime(db, uid, st)['state'],
        'lifecycle': {'strategy': lc_name,
                      'state': lifecycle.state_of(reg, lc_name) if lc_name else None,
                      'error': lc_err},
        'dry_run': db.get_meta('dry_run') or 'True',
        'last_heartbeat': db.get_meta('last_heartbeat'),
        'last_market_update': db.get_meta('last_market_update'),
        'last_cycle': db.get_meta('last_cycle'),
        'pair_count': db.get_meta('pair_count') or '0',
        'paper_mode': bool((st or {}).get('paper_mode')),
        'adaptive': _adaptive_monitor(uid, st or {}),
    })


def _adaptive_monitor(uid, st):
    """The Adaptive tile on the monitor: the platform switch (Pro plan only,
    real money on or off), and - when the viewed account runs Adaptive -
    whether its entries are blocked and what is still managed."""
    out = {'pro_only': 'adaptive' in PRO_STRATEGIES,
           'live_enabled': not _strategy_live_off('adaptive'),
           'selected': False, 'entries_blocked': False, 'code': None, 'blocker': None,
           'managed': {'open': 0, 'resting': 0}}
    if not uid or (st.get('strategy_mode') or '') != 'adaptive':
        return out
    viewed = db_instance.get_user(uid) or {'id': uid}
    state = _strategy_state(viewed, uid, 'adaptive', bool(st.get('paper_mode')), _is_pro(viewed))
    out.update(selected=True, entries_blocked=state['entries_blocked'], code=state['code'],
               blocker=state['blocker'], managed=state['managed'])
    return out

@app.route('/api/strategy_lifecycle')
@admin_required(_db)
def api_strategy_lifecycle():
    """Current lifecycle registry plus the transitions the UI may offer."""
    registry, err = lifecycle.load(_db())
    return jsonify({'ok': err is None, 'error': err, 'registry': registry,
                    'states': sorted(lifecycle.STATES)})


@app.route('/api/strategy_lifecycle', methods=['POST'])
@admin_required(_db)
def api_strategy_lifecycle_transition():
    """Admin-only lifecycle transition. Promotion needs confirm == name."""
    data = request.get_json(silent=True) or {}
    user = current_user(_db()) or {}
    from dashboard.accounts import super_admin_id
    owner_id = super_admin_id(_db())
    ok, registry, msg = lifecycle.transition(
        _db(), str(data.get('strategy') or ''),
        data.get('state'), user, data.get('reason'),
        evidence=data.get('evidence'), confirm=data.get('confirm'),
        owner_id=owner_id)
    return jsonify({'ok': ok, 'message': msg, 'registry': registry,
                    'states': sorted(lifecycle.STATES)}), (200 if ok else 400)


@app.route('/api/runtime_status')
@login_required(_db)
def api_runtime_status():
    """One honest account status: running, waiting, blocked or stale."""
    db = _db()
    uid = _scope_uid()
    st = db.get_user_settings(uid) if uid else {}
    return jsonify(_describe_runtime(db, uid, st))


def _describe_runtime(db, uid, st):
    reg, lc_err = lifecycle.load(db)
    hb = None
    try:
        raw = db.get_meta('last_heartbeat')
        hb = datetime.fromisoformat(raw) if raw else None
        if hb and hb.tzinfo is None:
            hb = hb.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        hb = None
    open_rows = db.get_open_trades(user_id=uid, include_paper=True) if uid else []
    pending = db.get_pending_trades(user_id=uid) if uid else []
    connected = True
    if not (st or {}).get('paper_mode'):
        connected = bool((st or {}).get('api_key_enc'))
    mf = None
    try:
        raw_mf = db.get_meta(f'adaptive_market:{uid}') if uid else None
        mf = json.loads(raw_mf) if raw_mf else None
    except (TypeError, ValueError):
        mf = None
    entry_risk = {}
    try:
        raw_risk = db.get_meta(f'entry_risk:{uid}') if uid else None
        entry_risk = json.loads(raw_risk) if raw_risk else {}
    except (TypeError, ValueError):
        entry_risk = {}
    try:
        entry_risk['kill_switch'] = db.get_bot_state() == 'paused'
    except Exception:
        entry_risk['kill_switch'] = True
    if not entry_risk and not (st or {}).get('paper_mode'):
        entry_risk['error'] = 'engine has not published risk-entry state'
    if not (st or {}).get('strategy_mode'):
        st = dict(st or {})
        st['strategy_mode'] = 'supply_demand'
    out = runtime_status.describe(st or {}, reg, heartbeat=hb,
                                  open_count=len(open_rows or []),
                                  pending_count=len(pending or []),
                                  connected=connected, market_filter=mf,
                                  risk=entry_risk)
    out['lifecycle_error'] = lc_err
    try:
        raw_scan = db.get_meta(f'last_scan:{uid}') if uid else None
        out['last_scan'] = json.loads(raw_scan) if raw_scan else None
    except (TypeError, ValueError):
        out['last_scan'] = None
    out['market_filter'] = mf
    out['entry_risk'] = entry_risk
    out['strategy'] = (st or {}).get('strategy_mode')
    out['paper_mode'] = bool((st or {}).get('paper_mode'))
    out['heartbeat'] = hb.isoformat() if hb else None
    # Customer-specific status published by the engine (V7/V8): freshness,
    # evaluated vs downloaded markets, strategy and rejection reasons.
    cust = None
    try:
        raw_cust = db.get_meta(f'user_status:{uid}') if uid else None
        cust = json.loads(raw_cust) if raw_cust else None
    except (TypeError, ValueError):
        cust = None
    if cust:
        try:
            from core import user_status as _us
            cust['status_age_s'] = _us.age_seconds(cust)
        except Exception:
            cust['status_age_s'] = None
        out['customer'] = cust
        out['evaluated_markets'] = cust.get('evaluated_markets')
        out['downloaded_markets'] = cust.get('downloaded_markets')
        out['available_markets'] = cust.get('available_markets')
        out['rejections'] = cust.get('rejections') or {}
    return out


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
                'fees': t.fees, 'net_pnl': t.pnl,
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
    # Account System v1: one-time grandfathering/backfill on first start, and
    # the account + billing + admin decision routes. Never breaks startup.
    try:
        acct.ensure_schema(db)
    except Exception as _e:
        logger.warning(f'accounts.ensure_schema failed (continuing): {_e}')
    account_routes.register(app, _db)
    return app


def start_dashboard(port=5000, db=None, password='admin', exchange=None,
                    risk_manager=None, notifier=None, host=None):
    wire(db, password, exchange, risk_manager, notifier)
    # Bind to localhost by default: nginx is the only intended way in, and the
    # dev server should never be exposed to the internet directly.
    host = host or os.environ.get('DASHBOARD_HOST', '127.0.0.1')
    app.run(host=host, port=port, debug=False, use_reloader=False)


