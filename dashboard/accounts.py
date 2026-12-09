"""VIZHI EDGE account, plan and exchange rules.

Email verification, the 14-day trial entitlement, the $20/month paid plan
(Binance Pay / USDT, admin-confirmed), Live-trading approval, the
one-active-exchange rule and the admin account operations.

Dashboard-side only, and NO schema change: state lives in the existing
`bot_state` key/value table (the same store the session versions and the
Terms acceptance already use) and payments are ordinary `subscriptions` rows
with a status of 'pending' / 'confirmed' / 'rejected', which every existing
query ignores because they all filter on status = 'active'.

Who may trade LIVE (real money):
    admin                         always
    confirmed, active paid plan   no approval needed
    trial (or gifted) account     only after an admin approves the request
and in every case only on the exchange the trading engine runs, with every
existing safety control still applied.

bot_state keys (<= 64 chars, values <= 255):
    accounts_v1_rollout     when this system was first started on this database
    emailok:<uid>           email verified (ISO time)
    emailtok:<uid>          sha256 of the pending verification token | expiry
    trial:e:<digest>        user id that used the trial for this mailbox
    live:<uid>              Live approval state (JSON)
    paid:<uid>              confirmed paid access until (ISO time)
    exsel:<uid>             exchange the user selected
    excred:<uid>            the ONE active exchange connection (JSON, fingerprint only)
    exkey:<fingerprint>     user id holding that API key

Secrets: nothing here stores, returns or logs an API key or secret. The
registry keeps a SHA-256 fingerprint of the key, which cannot be reversed.
"""
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime, timezone, timedelta
from urllib.parse import quote

from sqlalchemy import or_

from database.models import (User, Subscription, UserSettings, AuditLog, Trade,
                             BotState)

logger = logging.getLogger(__name__)

TRIAL_DAYS = 14
ROLLOUT_KEY = 'accounts_v1_rollout'
EMAIL_TOKEN_HOURS = 24

# The one paid plan.
PAID_PLAN = 'monthly'
PRICE_USD = 20
PLAN_DAYS = 30
PAYMENT_METHODS = {'binance': 'Binance Pay', 'usdt': 'USDT'}
USDT_NETWORKS = {'bnb': 'BNB Chain', 'plasma': 'Plasma'}

LIVE_NONE = 'NONE'
LIVE_REQUESTED = 'LIVE_REQUESTED'
LIVE_APPROVED = 'APPROVED'
LIVE_REJECTED = 'REJECTED'
LIVE_REVOKED = 'REVOKED'

# Exchanges a user may select. `ccxt` is the client id used to verify a key.
EXCHANGES = {
    'binance': {'label': 'Binance', 'ccxt': 'binance'},
    'mexc': {'label': 'MEXC', 'ccxt': 'mexc'},
    'gateio': {'label': 'Gate.io', 'ccxt': 'gateio'},
}

# Exchanges the trading engine has a REAL-order execution adapter for.
# MEXC is selectable (paper trading) but has no live execution adapter.
LIVE_EXCHANGES = ('binance', 'gateio')

# Adapters that exist but stay OFF until an operator switches them on: Live on
# these needs the exchange named in `live_enabled_exchanges` (platform config)
# or LIVE_ENABLED_EXCHANGES (environment). Gate.io is here until its adapter
# has been validated against Gate.io itself with authenticated requests.
from core.exchange_factory import (OPT_IN_EXCHANGES as LIVE_OPT_IN_EXCHANGES,      # noqa: E402
                                   enabled_opt_in_exchanges as _enabled_live_exchanges)

# Shown ONLY for the exchange the user selected; never mixed.
EXCHANGE_GUIDE = {
    'binance': [
        'In Binance, open API Management and create a new API key.',
        'Turn ON: Enable Reading and Enable Futures.',
        'Keep OFF: Enable Withdrawals.',
        'Keep your trading funds in the USDT-M Futures wallet.',
    ],
    'mexc': [
        'In MEXC, open API Management and create a new API key.',
        'Turn ON: account read access and Futures order placing.',
        'Keep OFF: any withdrawal permission.',
        'Keep your trading funds in the MEXC Futures account.',
    ],
    'gateio': [
        'In Gate.io, open API Management and create a new APIv4 key (classic account).',
        'Turn ON: Perpetual Futures (USDT) with Read and Trade permission.',
        'Keep OFF: Withdraw, and every permission you do not need.',
        'Keep your trading funds in the Gate.io USDT perpetual futures account.',
        'Position mode: one-way (single). If it is dual / hedge and nothing is open, Connect switches it for you.',
        'If you restrict the key by IP address, allow the server address of this platform.',
    ],
}

# Admin WhatsApp. Not a secret (it is shown to every user); configurable with
# ADMIN_WHATSAPP, and per exchange with ADMIN_WHATSAPP_BINANCE / _MEXC /
# _GATEIO so each exchange can be routed to its own number.
DEFAULT_ADMIN_WHATSAPP = '+974 6683 3964'


def _utcnow():
    return datetime.now(timezone.utc)


def _aware(dt):
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _iso(dt):
    dt = _aware(dt)
    return dt.isoformat() if dt else None


def _parse(value):
    try:
        return _aware(datetime.fromisoformat(value)) if value else None
    except (TypeError, ValueError):
        return None


# ── bot_state helpers ───────────────────────────────────────────────
def _get_json(db, key):
    raw = db.get_meta(key)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _put(db, key, value):
    """Write and read back: db.set_meta logs a failure instead of raising."""
    db.set_meta(key, value)
    return db.get_meta(key) == value


def _put_json(db, key, obj):
    return _put(db, key, json.dumps(obj, separators=(',', ':')))


def _claim(db, key, uid):
    """Take a unique key for `uid`. The key is the table's primary key, so two
    accounts can never both hold it. Returns the user id holding it after the
    call: `uid` on success, someone else's when it was already taken."""
    session = db.get_session()
    try:
        row = session.query(BotState).filter_by(key=key).first()
        if row is None:
            session.add(BotState(key=key, value=str(uid)))
        elif row.value in ('', str(uid)):
            row.value = str(uid)
        else:
            return int(row.value)
        session.commit()
        return uid
    except Exception:
        session.rollback()          # lost a race on the primary key
        row = session.query(BotState).filter_by(key=key).first()
        try:
            return int(row.value) if row and row.value else uid
        except ValueError:
            return uid
    finally:
        db.Session.remove()


# ── Contact + exchange metadata ─────────────────────────────────────
def _digits(value):
    return ''.join(ch for ch in (value or '') if ch.isdigit())


def admin_contact(exchange=None, email=None):
    """Where a user reaches the admin on WhatsApp. With an exchange, that
    exchange's own destination (ADMIN_WHATSAPP_<EXCHANGE>, else the general
    number) and a message naming only that exchange."""
    raw = None
    if exchange in EXCHANGES:
        raw = os.environ.get(f'ADMIN_WHATSAPP_{exchange.upper()}')
    raw = raw or os.environ.get('ADMIN_WHATSAPP') or DEFAULT_ADMIN_WHATSAPP
    digits = _digits(raw)
    label = EXCHANGES[exchange]['label'] if exchange in EXCHANGES else None
    if not digits:
        return {'exchange': exchange, 'label': label, 'number': None, 'url': None}
    msg = 'VIZHI EDGE: Live trading approval request'
    if label:
        msg += f' ({label})'
    if email:
        msg += f' for account {email}'
    return {'exchange': exchange, 'label': label, 'number': '+' + digits,
            'url': f'https://wa.me/{digits}?text={quote(msg)}'}


def exchange_options():
    return [{'id': k, 'label': v['label']} for k, v in EXCHANGES.items()]


def engine_exchange():
    """The exchange the trading engine runs (one for the whole platform)."""
    try:
        from core.config_writer import ConfigWriter
        return str(ConfigWriter().load_config().get('exchange', 'binance'))
    except Exception:
        return 'binance'


def _disabled_live_exchanges(config=None):
    """Exchanges an operator has switched OFF for Live trading: the
    `live_disabled_exchanges` list in the platform config, or the
    LIVE_DISABLED_EXCHANGES environment variable (comma separated)."""
    out = set()
    for raw in ((config or {}).get('live_disabled_exchanges') or []):
        out.add(str(raw).strip().lower())
    for raw in (os.environ.get('LIVE_DISABLED_EXCHANGES') or '').split(','):
        if raw.strip():
            out.add(raw.strip().lower())
    return out


def live_exchange_status(exchange, config=None, engine=None):
    """Whether real-money trading can run on `exchange`, and if not, why.

    {'available': bool, 'code': None | 'not_in_release' | 'not_enabled' | 'technical',
     'message': sentence for the account holder or None}

    Binance has live execution. Gate.io has an adapter but is OFF by default
    ('not_enabled') until an operator enables it; MEXC has none
    ('not_in_release'). 'technical' is a condition on this platform (switched
    off by the operator, or the engine is not running perpetual futures) -
    not something the user can fix, and not a judgement on their account."""
    engine = engine or str((config or {}).get('exchange', 'binance'))
    label = EXCHANGES[exchange]['label'] if exchange in EXCHANGES else str(exchange)
    if exchange != engine and exchange not in LIVE_EXCHANGES:
        return {'available': False, 'code': 'not_in_release',
                'message': f'Live trading on {label} is not switched on for this platform '
                           f'yet. Paper trading is available; contact the admin on '
                           f'WhatsApp about {label}.'}
    if (exchange != engine and exchange in LIVE_OPT_IN_EXCHANGES
            and exchange not in _enabled_live_exchanges(config)):
        return {'available': False, 'code': 'not_enabled',
                'message': f'Live trading on {label} is not switched on for this platform '
                           f'yet. Paper trading is available; contact the admin on '
                           f'WhatsApp about {label}.'}
    technical = None
    if exchange in _disabled_live_exchanges(config):
        technical = 'switched off by the operator'
    elif exchange == 'gateio' and str((config or {}).get('market_type', 'futures')) != 'futures':
        technical = 'the engine is not running perpetual futures'
    if technical:
        return {'available': False, 'code': 'technical', 'detail': technical,
                'message': f'Live trading on {label} is temporarily unavailable for a '
                           f'technical reason on our side. Paper trading is available; '
                           f'contact the admin on WhatsApp about {label}.'}
    return {'available': True, 'code': None, 'message': None}


# ── Schema-free rollout ─────────────────────────────────────────────
def rollout_time(db):
    return _parse(db.get_meta(ROLLOUT_KEY))


def ensure_schema(db, decrypt=None):
    """First start on a database: record what already exists so nobody is
    cut off. Existing mailboxes hold their trial entitlement, accounts already
    trading Live are grandfathered as approved, current paid plans are marked
    paid, and current API keys are registered (fingerprint only). Creates no
    tables, runs once, and never raises: the trading engine imports this app."""
    try:
        if db.get_meta(ROLLOUT_KEY):
            return True
        _backfill(db, decrypt)
        db.set_meta(ROLLOUT_KEY, _utcnow().isoformat())
        return True
    except Exception as e:
        logger.error(f"accounts: rollout backfill failed: {e}")
        return False


def _backfill(db, decrypt):
    now = _utcnow()
    session = db.get_session()
    try:
        rows = (session.query(User, UserSettings)
                .outerjoin(UserSettings, User.id == UserSettings.user_id)
                .order_by(User.id.asc()).all())
        plain = [(u.id, u.email, u.role, (st.paper_mode if st else None),
                  (st.api_key_enc if st else None)) for u, st in rows]
        paid = {}
        for s in session.query(Subscription).filter_by(status='active'):
            exp = _aware(s.expires_at)
            if s.plan != 'trial' and (s.amount or 0) > 0 and exp and exp > now:
                paid[s.user_id] = max(exp, paid.get(s.user_id, exp))
    finally:
        db.Session.remove()

    exchange = engine_exchange()
    for uid, email, role, paper_mode, key_enc in plain:
        _claim(db, _trial_key(email), uid)
        if uid in paid:
            mark_paid(db, uid, paid[uid])
        if role != 'admin' and paper_mode is not None and not paper_mode:
            if db.get_meta(f'live:{uid}') is None:
                _set_live(db, uid, LIVE_APPROVED, None,
                          'Grandfathered: already Live at account-system rollout')
                db.log_action(None, 'live_grandfathered', f'user={uid}')
        if key_enc:
            if not selected_exchange(db, uid):
                db.set_meta(f'exsel:{uid}', exchange)
            key = None
            if decrypt:
                try:
                    key = decrypt(key_enc)
                except Exception:
                    key = None
            if key and not active_credential(db, uid):
                record_connect(db, uid, exchange, key_fingerprint(exchange, key))


# ── Email verification ──────────────────────────────────────────────
def _has_subscription_rows(db, uid):
    session = db.get_session()
    try:
        return session.query(Subscription).filter_by(user_id=uid).first() is not None
    finally:
        db.Session.remove()


def _has_real_plan(db, uid):
    """True when the account holds an ACTIVE non-trial plan with money paid.

    A submitted payment is a Subscription row with status `pending` (and a
    later `confirmed` payment row); neither is plan entitlement. Counting any
    non-trial row marked an unverified signup as verified merely for
    submitting a payment, even if it was later rejected.
    """
    session = db.get_session()
    try:
        return session.query(Subscription).filter(
            Subscription.user_id == uid,
            Subscription.plan != 'trial',
            Subscription.status == 'active',
            Subscription.amount > 0).first() is not None
    finally:
        db.Session.remove()


def email_verified(db, user):
    """True when this account's email is verified. Admins, accounts that
    existed before this system, and accounts an admin already activated with
    a plan count as verified; every new sign-up must click the emailed link."""
    if user.get('role') == 'admin' or db.get_meta(f"emailok:{user['id']}"):
        return True
    rollout = rollout_time(db)
    created = _aware(user.get('created_at'))
    if rollout and created and created < rollout:
        return True
    # A real plan row means an admin activated this account. The 7-day trial
    # create_user grants at signup does NOT count: every fresh signup has
    # one, and counting it would make the email gate vacuous.
    return _has_real_plan(db, user['id'])


def issue_email_token(db, uid):
    """A fresh single-use verification token (older ones stop working). Only
    its hash is stored."""
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    expiry = int(time.time()) + EMAIL_TOKEN_HOURS * 3600
    return token if _put(db, f'emailtok:{uid}', f'{digest}|{expiry}') else None


def check_email_token(db, uid, token):
    raw = db.get_meta(f'emailtok:{int(uid)}') or ''
    if '|' not in raw or not token:
        return False
    digest, expiry = raw.split('|', 1)
    given = hashlib.sha256(str(token).encode()).hexdigest()
    return hmac.compare_digest(digest, given) and int(expiry) > time.time()


def complete_verification(db, uid, actor_id=None, ip=None):
    """Mark the email verified and, the first time, start the trial this
    customer is entitled to. Used by the emailed link and by the admin's
    manual verification. {'verified': bool, 'trial': bool}."""
    user = db.get_user(uid)
    if not user:
        return {'verified': False, 'trial': False}
    first = not db.get_meta(f'emailok:{uid}')
    if first:
        _put(db, f'emailok:{uid}', _utcnow().isoformat())
        db.set_meta(f'emailtok:{uid}', '')
        by = f' by admin={actor_id}' if actor_id else ''
        db.log_action(actor_id or uid, 'email_verified', f'user={uid}{by}', ip)
    granted = False
    # The trial is part of the FIRST verification only. Run on every call, a
    # second manual verify re-claimed the same mailbox's trial (the claim is
    # held by this very account, so it passed), cancelled the running plan -
    # a paid one included - and granted 14 fresh days, as often as clicked.
    if first:
        if not _has_subscription_rows(db, uid):
            granted = start_trial(db, uid, user['email'], ip)['granted']
        else:
            granted = _upgrade_auto_trial(db, uid, user['email'], ip)
    return {'verified': True, 'trial': granted}


def _upgrade_auto_trial(db, uid, email, ip=None):
    """First verification on an account that already carries the signup
    auto-trial (create_user grants a short one): swap it for the full
    entitlement, once per mailbox. The per-mailbox claim decides, so a
    mailbox that already used its trial never upgrades."""
    holder = _claim(db, _trial_key(email), uid)
    if holder != uid:
        db.log_action(uid, 'trial_denied',
                      f'user={uid} trial already used by user={holder}', ip)
        return False
    _cancel_trials(db, uid)
    ok = db.grant_subscription(uid, 'trial', TRIAL_DAYS, 0.0,
                               notes=f'{TRIAL_DAYS}-day trial')
    if ok:
        db.log_action(uid, 'trial_upgraded', f'user={uid} days={TRIAL_DAYS}', ip)
    return bool(ok)


# ── Trial entitlement ───────────────────────────────────────────────
def canonical_email(email):
    """The mailbox an address delivers to: case, +tags and (for Gmail) dots
    do not make a new customer."""
    email = (email or '').strip().lower()
    if '@' not in email:
        return email
    local, domain = email.rsplit('@', 1)
    local = local.split('+', 1)[0]
    if domain in ('gmail.com', 'googlemail.com'):
        local = local.replace('.', '')
        domain = 'gmail.com'
    return f'{local}@{domain}'


def _trial_key(email):
    digest = hashlib.sha256(f'vizhi-trial:{canonical_email(email)}'.encode()).hexdigest()
    return f'trial:e:{digest[:48]}'


def start_trial(db, uid, email, ip=None):
    """Grant the 14-day trial if this verified mailbox has not had one.
    {'granted': bool, 'holder': id|None}."""
    holder = _claim(db, _trial_key(email), uid)
    if holder != uid:
        db.log_action(uid, 'trial_denied',
                      f'user={uid} trial already used by user={holder}', ip)
        return {'granted': False, 'holder': holder}
    ok = db.grant_subscription(uid, 'trial', TRIAL_DAYS, 0.0, notes=f'{TRIAL_DAYS}-day trial')
    if ok:
        db.log_action(uid, 'trial_started', f'user={uid} days={TRIAL_DAYS}', ip)
    return {'granted': bool(ok), 'holder': None}


def _cancel_trials(db, uid):
    session = db.get_session()
    try:
        n = 0
        for s in session.query(Subscription).filter_by(user_id=uid, plan='trial', status='active'):
            s.status = 'cancelled'
            n += 1
        session.commit()
        return n
    except Exception as e:
        session.rollback(); logger.error(f"_cancel_trials failed: {e}")
        return 0
    finally:
        db.Session.remove()


def trial_info(db, uid):
    """{'used', 'started_at', 'expires_at', 'active', 'denied'} for one user."""
    now = _utcnow()
    session = db.get_session()
    try:
        rows = (session.query(Subscription).filter_by(user_id=uid, plan='trial')
                .order_by(Subscription.started_at.asc()).all())
        started = _aware(rows[0].started_at) if rows else None
        expires = max((_aware(r.expires_at) for r in rows if r.expires_at), default=None)
        active = any(r.status == 'active' and _aware(r.expires_at) and _aware(r.expires_at) > now
                     for r in rows)
        denied = session.query(AuditLog).filter_by(user_id=uid, action='trial_denied').first() is not None
        return {'used': bool(rows), 'started_at': started, 'expires_at': expires,
                'active': active, 'denied': denied and not rows}
    finally:
        db.Session.remove()


def admin_trial(db, uid, action, actor_id, ip=None):
    """Admin override, audit logged. 'grant' issues a fresh 14-day trial
    whatever the entitlement says; 'cancel' ends an active trial; 'release'
    frees this account's mailbox so it can claim a trial again."""
    if action == 'grant':
        ok = db.grant_subscription(uid, 'trial', TRIAL_DAYS, 0.0,
                                   notes=f'{TRIAL_DAYS}-day trial (admin override)')
        db.log_action(actor_id, 'admin_trial_grant', f'user={uid} days={TRIAL_DAYS}', ip)
        return bool(ok)
    if action == 'cancel':
        n = _cancel_trials(db, uid)
        db.log_action(actor_id, 'admin_trial_cancel', f'user={uid} rows={n}', ip)
        return True
    if action == 'release':
        user = db.get_user(uid)
        key = _trial_key(user['email'])
        if db.get_meta(key) == str(uid):
            db.set_meta(key, '')
        db.log_action(actor_id, 'admin_trial_release', f'user={uid}', ip)
        return True
    return False


# ── Paid plan: $20 / month, admin-confirmed payment ─────────────────
def payment_options(payment_cfg):
    """What the billing page offers. Destinations come from the `payment`
    block of the platform config (or PAYMENT_USDT_<NETWORK>_ADDRESS); a method
    with no destination configured is listed as unavailable, never guessed."""
    cfg = payment_cfg or {}
    networks = []
    for nid, label in USDT_NETWORKS.items():
        address = (cfg.get(f'usdt_{nid}_address')
                   or os.environ.get(f'PAYMENT_USDT_{nid.upper()}_ADDRESS') or '').strip()
        networks.append({'id': nid, 'label': label, 'address': address or None,
                         'available': bool(address)})
    pay_id = str(cfg.get('binance_pay_id') or '').strip()
    return {
        'price': PRICE_USD, 'days': PLAN_DAYS, 'plan': PAID_PLAN,
        'methods': [
            {'id': 'binance', 'label': PAYMENT_METHODS['binance'], 'pay_id': pay_id or None,
             'name': cfg.get('binance_name') or None, 'available': bool(pay_id)},
            {'id': 'usdt', 'label': PAYMENT_METHODS['usdt'], 'networks': networks,
             'available': any(n['available'] for n in networks)},
        ],
    }


_REF_OK = re.compile(r'^[A-Za-z0-9_\-:.]{6,120}$')


def _payment_dict(s):
    fields = dict(p.split('=', 1) for p in (s.notes or '').split() if '=' in p)
    return {'id': s.id, 'user_id': s.user_id, 'status': s.status, 'amount': s.amount or 0.0,
            'method': fields.get('method'), 'network': fields.get('network'),
            'reference': fields.get('ref'), 'submitted_at': _aware(s.created_at)}


def payment_user_id(db, payment_id):
    """Owner of a payment row, or None. Used before an admin decision so the
    same owner/other-admin protection that guards live/trial also guards
    money decisions."""
    session = db.get_session()
    try:
        row = session.query(Subscription).filter_by(id=int(payment_id)).first()
        if row is None or not (row.notes or '').startswith('payment '):
            return None
        return int(row.user_id)
    except Exception:                             # noqa: BLE001 - reported
        return None
    finally:
        db.Session.remove()


def list_payments(db, uid=None, statuses=('pending', 'confirmed', 'rejected'), limit=50):
    session = db.get_session()
    try:
        q = session.query(Subscription).filter(Subscription.status.in_(statuses),
                                               Subscription.notes.like('payment %'))
        if uid is not None:
            q = q.filter(Subscription.user_id == uid)
        return [_payment_dict(s) for s in q.order_by(Subscription.id.desc()).limit(limit)]
    finally:
        db.Session.remove()


def submit_payment(db, uid, method, network, reference, payment_cfg, ip=None):
    """The user reports a payment they made. Recorded as PENDING: it grants
    nothing until an admin confirms it. {'ok', 'error', 'payment_id'}."""
    opts = {m['id']: m for m in payment_options(payment_cfg)['methods']}
    if method not in opts:
        return {'ok': False, 'error': 'Choose Binance Pay or USDT.'}
    if method == 'usdt':
        nets = {n['id']: n for n in opts['usdt']['networks']}
        if network not in nets:
            return {'ok': False, 'error': 'Choose the USDT network: BNB Chain or Plasma.'}
        if not nets[network]['available']:
            return {'ok': False, 'error': f"USDT on {nets[network]['label']} is not available yet."}
    else:
        network = None
        if not opts['binance']['available']:
            return {'ok': False, 'error': 'Binance Pay is not available yet.'}
    reference = (reference or '').strip()
    if not _REF_OK.match(reference):
        return {'ok': False, 'error': 'Enter the transaction ID exactly as your wallet or '
                                      'Binance shows it.'}
    note = f'payment method={method}' + (f' network={network}' if network else '') + f' ref={reference}'
    session = db.get_session()
    try:
        if session.query(Subscription).filter(
                Subscription.user_id == uid, Subscription.status == 'pending',
                Subscription.notes.like('payment %')).first():
            return {'ok': False, 'error': 'You already have a payment waiting for confirmation.'}
        if session.query(Subscription).filter(
                Subscription.status.in_(('pending', 'confirmed')),
                Subscription.notes.like(f'payment % ref={reference}')).first():
            return {'ok': False, 'error': 'That transaction ID has already been submitted.'}
        now = _utcnow()
        row = Subscription(user_id=uid, plan=PAID_PLAN, status='pending', started_at=now,
                           expires_at=now, amount=float(PRICE_USD), currency='USD', notes=note)
        session.add(row)
        session.commit()
        pid = row.id
    except Exception as e:
        session.rollback(); logger.error(f"submit_payment failed: {e}")
        return {'ok': False, 'error': 'Could not record the payment. Try again.'}
    finally:
        db.Session.remove()
    db.log_action(uid, 'payment_submitted',
                  f'user={uid} payment={pid} method={method} network={network or "-"}', ip)
    from dashboard import admin_notify
    who = (db.get_user(uid) or {}).get('email') or '-'
    body = (f'Payment #{pid} from user {uid} ({who})\n'
            f'Method: {method}\nNetwork: {network or "-"}\nReference: {reference}')
    admin_notify.notify_admin(db, 'New payment request', body)
    return {'ok': True, 'error': None, 'payment_id': pid}


def decide_payment(db, payment_id, action, actor_id, ip=None):
    """Admin confirms or rejects a pending payment. Confirming is the only
    way a submitted payment becomes paid access. {'ok', 'error', 'user_id'}."""
    if action not in ('confirm', 'reject'):
        return {'ok': False, 'error': 'Unknown action.'}
    session = db.get_session()
    try:
        row = session.query(Subscription).filter_by(id=payment_id).with_for_update().first()
        if not row or not (row.notes or '').startswith('payment '):
            return {'ok': False, 'error': 'No pending payment with that ID.'}
        recovery = action == 'confirm' and row.status == 'confirmed'             and 'confirmed-once' not in (row.notes or '')
        if action == 'confirm' and row.status == 'confirmed' and not recovery:
            return {'ok': False, 'error': 'That payment is already confirmed.'}
        if not recovery and row.status != 'pending':
            return {'ok': False, 'error': 'No pending payment with that ID.'}
        info = _payment_dict(row)
        if row.status == 'pending':
            decided = session.query(Subscription).filter_by(
                id=payment_id, status='pending',
            ).update({Subscription.status: 'confirmed' if action == 'confirm' else 'rejected',
                      Subscription.notes: (row.notes or '') + (' [confirmed-once]'
                                                              if action == 'confirm' else '')},
                     synchronize_session=False)
            if not decided:
                session.rollback()
                return {'ok': False, 'error': 'Payment changed concurrently. Retry the operation.'}
        if recovery:
            # The payment was committed before its entitlement write finished
            # (process death, database failure). Re-running the grant is
            # idempotent on payment_id; if the entitlement already exists this
            # is a pure retry and must not extend the period again.
            from database.models import PaymentEntitlement
            exists = session.query(PaymentEntitlement).filter_by(
                payment_id=payment_id).first()
            if exists is not None:
                session.commit()
                db.log_action(actor_id, 'payment_confirmed', f'user={info["user_id"]} payment={payment_id}', ip)
                return {'ok': True, 'error': None, 'user_id': info['user_id']}
        session.commit()
    except Exception as e:
        session.rollback(); logger.error(f"decide_payment failed: {e}")
        return {'ok': False, 'error': 'Could not save the decision.'}
    finally:
        db.Session.remove()
    uid = info['user_id']
    detail = (f"user={uid} payment={payment_id} method={info['method']} "
              f"network={info['network'] or '-'}")
    if action == 'reject':
        db.log_action(actor_id, 'payment_rejected', detail, ip)
        from dashboard import admin_notify
        admin_notify.notify_admin(db, f'Payment #{payment_id} rejected', detail)
        return {'ok': True, 'error': None, 'user_id': uid}
    if not grant_paid(db, uid, f'Payment #{payment_id} confirmed', payment_id=payment_id):
        # Provisioning failed AFTER the confirmation committed. Leave the row
        # pending again so a legitimate retry - once the grant service
        # recovers - can complete it; refusing the retry left a customer who
        # paid with no entitlement and no way to fix it but manual repair.
        try:
            session = db.get_session()
            try:
                r = session.query(Subscription).filter_by(id=payment_id).first()
                if r is not None and r.status == 'confirmed':
                    r.status = 'pending'
                    session.commit()
            finally:
                db.Session.remove()
        except Exception as e:
            logger.error(f'decide_payment: could not restore pending state '
                         f'for payment {payment_id}: {e}')
        return {'ok': False, 'error': 'Payment not confirmed - the plan grant failed. '
                                      'The payment is pending again and the confirmation '
                                      'can be retried.', 'user_id': uid}
    db.log_action(actor_id, 'payment_confirmed', detail, ip)
    from dashboard import admin_notify
    admin_notify.notify_admin(
        db, f'Payment #{payment_id} confirmed',
        f'{detail}\nPaid access granted to user {uid}.')
    return {'ok': True, 'error': None, 'user_id': uid}


def grant_paid(db, uid, note, days=PLAN_DAYS, amount=PRICE_USD, payment_id=None):
    """Start or extend the paid plan and record it as CONFIRMED paid access."""
    payment = {'payment_id': payment_id} if payment_id is not None else {}
    if not db.grant_subscription(uid, PAID_PLAN, days, float(amount), notes=note, **payment):
        return False
    sub = db.active_subscription(uid)
    return bool(sub) and mark_paid(db, uid, sub['expires_at'])


def mark_paid(db, uid, until):
    return _put(db, f'paid:{uid}', _aware(until).isoformat())


def clear_paid(db, uid):
    db.set_meta(f'paid:{uid}', '')


def paid_until(db, uid):
    return _parse(db.get_meta(f'paid:{uid}'))


def has_paid(db, uid):
    """Confirmed AND active: an admin-confirmed payment covers now, and the
    subscription is live. A trial, a gift, a free-days code or a payment that
    is still pending is not paid access."""
    until = paid_until(db, uid)
    return bool(until and until > _utcnow() and db.active_subscription(uid))


# ── Live approval ───────────────────────────────────────────────────
def _access_row(db, uid):
    d = _get_json(db, f'live:{uid}')
    if not d:
        return None
    return {'status': d.get('s') or LIVE_NONE, 'requested_at': _parse(d.get('ra')),
            'decided_at': _parse(d.get('da')), 'decided_by': d.get('by'),
            'note': d.get('n'), 'exchange': d.get('x')}


def _set_live(db, uid, status, actor_id, note=None, requested=False, exchange=None):
    d = _get_json(db, f'live:{uid}') or {}
    d['s'] = status
    if requested:
        d['ra'] = _utcnow().isoformat()
        d['x'] = exchange
    else:
        d['da'], d['by'] = _utcnow().isoformat(), actor_id
        d['n'] = (str(note)[:100] if note else None)
    return _put_json(db, f'live:{uid}', d)


def live_state(db, user):
    """Whether this account may trade LIVE, and why. The single source for
    every server-side Live gate and for what the UI shows."""
    row = _access_row(db, user['id']) or {}
    status = row.get('status') or LIVE_NONE
    if user.get('role') == 'admin':
        reason = 'admin'
    elif has_paid(db, user['id']):
        reason = 'paid'
    elif status == LIVE_APPROVED:
        reason = 'approved'
    else:
        reason = None
    return {'allowed': reason is not None, 'reason': reason, 'status': status,
            'requested_at': _iso(row.get('requested_at')),
            'decided_at': _iso(row.get('decided_at'))}


def request_live(db, user, ip=None):
    """A user asks for Live on the exchange they selected.
    {'ok', 'status', 'error'}."""
    uid = user['id']
    state = live_state(db, user)
    if state['allowed']:
        return {'ok': False, 'status': state['status'],
                'error': 'Live trading is already available on this account.'}
    exchange = selected_exchange(db, uid)
    if not exchange:
        return {'ok': False, 'status': state['status'],
                'error': 'Select your exchange first: Binance, MEXC or Gate.io.'}
    if state['status'] == LIVE_REQUESTED:
        return {'ok': True, 'status': LIVE_REQUESTED, 'error': None}
    if not _set_live(db, uid, LIVE_REQUESTED, None, requested=True, exchange=exchange):
        return {'ok': False, 'status': state['status'], 'error': 'Could not save the request.'}
    db.log_action(uid, 'live_requested', f'user={uid} exchange={exchange}', ip)
    from dashboard import admin_notify
    admin_notify.notify_admin(
        db, 'Live access request',
        f"User {uid} ({user.get('email') or '-'}) requested LIVE on {exchange}.",
        telegram_body=f"LIVE request\nUser: {uid}\nEmail: {user.get('email') or '-'}\nExchange: {exchange}",
    )
    return {'ok': True, 'status': LIVE_REQUESTED, 'error': None}


def decide_live(db, uid, action, actor_id, note=None, ip=None):
    """Admin decision on Live access. {'ok', 'status', 'error'}; the actor,
    time and note are stored with the state and in the audit log."""
    current = (_access_row(db, uid) or {}).get('status') or LIVE_NONE
    if action == 'approve':
        new = LIVE_APPROVED
        if current == LIVE_APPROVED:
            return {'ok': True, 'status': current, 'error': None}
    elif action == 'reject':
        new = LIVE_REJECTED
        if current != LIVE_REQUESTED:
            return {'ok': False, 'status': current, 'error': 'There is no pending Live request to reject.'}
    elif action == 'revoke':
        new = LIVE_REVOKED
        if current != LIVE_APPROVED:
            return {'ok': False, 'status': current, 'error': 'Live access is not approved for this account.'}
    else:
        return {'ok': False, 'status': current, 'error': 'Unknown action.'}
    if not _set_live(db, uid, new, actor_id, note):
        return {'ok': False, 'status': current, 'error': 'Could not save the decision.'}
    verb = {'approve': 'approved', 'reject': 'rejected', 'revoke': 'revoked'}[action]
    detail = f'user={uid} {current} -> {new}'
    if note:
        detail += f' note={str(note)[:200]}'
    db.log_action(actor_id, f'live_{verb}', detail, ip)
    return {'ok': True, 'status': new, 'error': None}


def open_live_trades(db, uid):
    """Real-money positions and resting entries this account still has."""
    session = db.get_session()
    try:
        return session.query(Trade).filter(
            Trade.user_id == uid, Trade.status.in_(('OPEN', 'PENDING')),
            or_(Trade.is_paper == False, Trade.is_paper.is_(None))).count()   # noqa: E712
    finally:
        db.Session.remove()


# ── Exchange: selection + the ONE active connection ─────────────────
def key_fingerprint(exchange, api_key):
    """Irreversible fingerprint of an API key, for the registry and the audit
    log. Never the key or any part of it."""
    return hashlib.sha256(f'vizhi-exchange-key:{exchange}:{api_key}'.encode()).hexdigest()


def _key_slot(fingerprint):
    return f'exkey:{fingerprint[:56]}'


def selected_exchange(db, uid):
    value = db.get_meta(f'exsel:{uid}')
    return value if value in EXCHANGES else None


def select_exchange(db, uid, exchange):
    return exchange in EXCHANGES and _put(db, f'exsel:{uid}', exchange)


def active_credential(db, uid):
    """The user's one active exchange connection, or None. There is a single
    slot per user, whatever the exchange."""
    d = _get_json(db, f'excred:{uid}')
    if not d or not d.get('fp'):
        return None
    return {'exchange': d.get('x'), 'fingerprint': d['fp'], 'connected_at': _parse(d.get('at'))}


def credential_holder(db, fingerprint, exclude_uid=None):
    """User id that currently has this API key connected, if another does."""
    raw = db.get_meta(_key_slot(fingerprint))
    if not raw:
        return None
    try:
        holder = int(raw)
    except ValueError:
        return None
    return None if holder == exclude_uid else holder


def record_connect(db, uid, exchange, fingerprint):
    """Make this the user's one active connection. Returns the connection it
    replaced (or None). Raises when the key belongs to another account or the
    registry cannot be written, so the caller stores nothing."""
    if _claim(db, _key_slot(fingerprint), uid) != uid:
        raise ValueError('key in use')
    previous = active_credential(db, uid)
    if previous and previous['fingerprint'] != fingerprint:
        db.set_meta(_key_slot(previous['fingerprint']), '')
    if not _put_json(db, f'excred:{uid}', {'x': exchange, 'fp': fingerprint,
                                           'at': _utcnow().isoformat()}):
        raise RuntimeError('registry write failed')
    return previous


def record_disconnect(db, uid):
    previous = active_credential(db, uid)
    if previous:
        db.set_meta(_key_slot(previous['fingerprint']), '')
    db.set_meta(f'excred:{uid}', '')
    return previous


# ── Admin: roles, overview, audit, delete ───────────────────────────
def super_admin_id(db):
    """The platform owner: the admin whose email is ADMIN_EMAIL, else the
    first admin account created."""
    session = db.get_session()
    try:
        env = (os.environ.get('ADMIN_EMAIL') or '').strip().lower()
        if env:
            u = session.query(User).filter_by(email=env, role='admin').first()
            if u:
                return u.id
        u = session.query(User).filter_by(role='admin').order_by(User.id.asc()).first()
        return u.id if u else None
    finally:
        db.Session.remove()


def may_manage(db, actor, target):
    """None when `actor` (an admin) may act on `target`, else the reason not.
    Nobody can suspend or delete themselves or the owner, and only the owner
    manages another admin."""
    owner = super_admin_id(db)
    if target['id'] == actor['id']:
        return 'You cannot do this to your own account.'
    if target['id'] == owner:
        return 'The platform owner account cannot be changed here.'
    if target.get('role') == 'admin' and actor['id'] != owner:
        return 'Only the platform owner can manage another admin account.'
    return None


def admin_overview(db):
    """{user_id: {...}} — the account fields the admin user list adds to
    db.list_users(). No secrets: a key appears only as a short fingerprint."""
    now = _utcnow()
    rollout = rollout_time(db)
    session = db.get_session()
    try:
        users = {u.id: u for u in session.query(User).all()}
        settings = {s.user_id: s for s in session.query(UserSettings).all()}
        trials, active, real_plans, pending = {}, set(), set(), {}
        for s in session.query(Subscription).all():
            if s.plan != 'trial':
                real_plans.add(s.user_id)
            exp = _aware(s.expires_at)
            if s.status == 'active' and exp and exp > now:
                active.add(s.user_id)
            if s.status == 'pending' and (s.notes or '').startswith('payment '):
                pending[s.user_id] = _payment_dict(s)
            if s.plan == 'trial':
                t = trials.setdefault(s.user_id, {'started': None, 'expires': None})
                st = _aware(s.started_at)
                if st and (t['started'] is None or st < t['started']):
                    t['started'] = st
                if exp and (t['expires'] is None or exp > t['expires']):
                    t['expires'] = exp
        plain = {uid: (u.role, u.telegram_chat_id, u.telegram_username, _aware(u.created_at))
                 for uid, u in users.items()}
        st_plain = {uid: (bool(s.api_key_enc), bool(s.api_verified)) for uid, s in settings.items()}
    finally:
        db.Session.remove()

    keys = [f'{p}:{uid}' for uid in plain for p in ('live', 'paid', 'exsel', 'excred', 'emailok')]
    meta = db.get_meta_many(keys) if keys else {}

    def js(key):
        try:
            return json.loads(meta.get(key) or 'null') or {}
        except ValueError:
            return {}

    out = {}
    for uid, (role, chat, tg_user, created) in plain.items():
        live = js(f'live:{uid}')
        cred = js(f'excred:{uid}')
        status = live.get('s') or LIVE_NONE
        until = _parse(meta.get(f'paid:{uid}'))
        is_paid = bool(until and until > now and uid in active)
        reason = ('admin' if role == 'admin' else 'paid' if is_paid
                  else 'approved' if status == LIVE_APPROVED else None)
        connected, verified = st_plain.get(uid, (False, False))
        pay = pending.get(uid)
        t = trials.get(uid, {})
        sel = meta.get(f'exsel:{uid}')
        out[uid] = {
            'email_verified': bool(role == 'admin' or meta.get(f'emailok:{uid}')
                                   or (rollout and created and created < rollout)
                                   or uid in real_plans),
            'telegram_linked': bool(chat), 'telegram_username': tg_user,
            'trial_started': t.get('started'), 'trial_expires': t.get('expires'),
            'trial_active': bool(t.get('expires') and t['expires'] > now and uid in active
                                 and not is_paid),
            'paid': is_paid, 'paid_until': until if is_paid else None,
            'payment_status': ('paid' if is_paid else 'pending' if pay else 'none'),
            'pending_payment': pay,
            'live_status': status, 'live_allowed': reason is not None, 'live_reason': reason,
            'live_requested_at': _parse(live.get('ra')), 'live_decided_at': _parse(live.get('da')),
            'selected_exchange': sel if sel in EXCHANGES else None,
            'exchange_connected': connected, 'exchange_verified': verified,
            'exchange': cred.get('x') if connected else None,
            'exchange_fingerprint': (cred.get('fp') or '')[:12] or None if connected else None,
            'exchange_connected_at': _parse(cred.get('at')) if connected else None,
        }
    return out


def audit_for(db, uid, limit=100):
    """Audit history for one account: what it did, and what admins did to it
    (admin actions are recorded as 'user=<id> ...')."""
    tag = f'user={int(uid)}'
    session = db.get_session()
    try:
        rows = (session.query(AuditLog)
                .filter(or_(AuditLog.user_id == uid, AuditLog.detail == tag,
                            AuditLog.detail.like(tag + ' %')))
                .order_by(AuditLog.id.desc()).limit(limit).all())
        emails = {u.id: u.email for u in session.query(User).filter(
            User.id.in_({r.user_id for r in rows if r.user_id})).all()} if rows else {}
        return [{'at': _iso(r.created_at), 'action': r.action, 'detail': r.detail,
                 'actor_id': r.user_id, 'actor': emails.get(r.user_id), 'ip': r.ip}
                for r in rows]
    finally:
        db.Session.remove()


def delete_user(db, uid, actor_id, ip=None):
    """Soft delete, following the existing retention model: the account can
    no longer sign in or trade, its stored exchange key is wiped, its plan
    ends and Telegram is unlinked. Trades and audit history are kept, the
    email stays reserved and an admin can restore the account."""
    session = db.get_session()
    try:
        u = session.query(User).filter_by(id=uid).first()
        if not u:
            return False
        email = u.email
        u.status = 'deleted'
        u.telegram_chat_id = u.telegram_username = u.telegram_code = None
        u.reset_token = u.reset_token_expires = None
        st = session.query(UserSettings).filter_by(user_id=uid).first()
        if st:
            st.bot_enabled = False
            st.api_key_enc = st.api_secret_enc = None
            st.api_verified = False
        for s in session.query(Subscription).filter_by(user_id=uid, status='active'):
            s.status = 'cancelled'
        session.commit()
    except Exception as e:
        session.rollback(); logger.error(f"delete_user failed: {e}")
        return False
    finally:
        db.Session.remove()
    record_disconnect(db, uid)
    clear_paid(db, uid)
    db.log_action(actor_id, 'admin_delete_user', f'user={uid} ({email})', ip)
    return True
