"""Create the dedicated Gate.io canary test user in a LOCAL database.

Drives the real routes - /register, /verify-email, /api/exchange_select,
/api/connect_exchange - so what is set up is what the product actually does,
not rows written by hand.

    python tools/gateio_canary_user.py                 # create / report
    python tools/gateio_canary_user.py --connect       # also connect Gate.io
                                                       # (needs the env keys)

SAFETY
  * LOCAL ONLY. It refuses to run unless the database is the SQLite file under
    scratch/gateio-canary/, so it can never reach the production MySQL.
  * The account password is generated here and written to
    scratch/gateio-canary/ACCOUNT.txt (gitignored). It is never printed, logged
    or returned.
  * Gate.io credentials are read ONLY from the environment
    (GATEIO_API_KEY / GATEIO_API_SECRET) and are never printed or logged. They
    are stored encrypted by the app's own ConfigWriter, exactly as a real
    sign-up would store them.
  * Gate.io LIVE stays blocked: the account is a Trial, so Live needs an admin
    approval that this script never grants.
  * No order is ever placed. --connect performs read-only verification only.
"""
import argparse
import os
import pathlib
import re
import secrets
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

HOME = ROOT / 'scratch' / 'gateio-canary'
DB_PATH = HOME / 'canary.db'
DB_URL = f"sqlite:///{DB_PATH.as_posix()}"
ACCOUNT_FILE = HOME / 'ACCOUNT.txt'

EMAIL = 'gateio-canary@vizhiedge.local'
NAME = 'Gate.io Canary (test)'
ADMIN_EMAIL = 'canary-admin@vizhiedge.local'
ADMIN_PASSWORD_ENV = 'CANARY_ADMIN_PASSWORD'

CONFIG = """\
dry_run: true
use_testnet: false
exchange: binance
market_type: futures
timeframe: 1h
trading_pairs:
  - BTC/USDT
strategy:
  strategy_mode: supply_demand
supply_demand:
  risk_percent: 2.0
  paper_start_equity: 250
# Gate.io LIVE is opt-in. This is the LOCAL canary environment only - production
# has no such line, so production stays off. MEXC is never listed.
live_enabled_exchanges:
  - gateio
risk:
  risk_per_trade_percent: 2.0
  max_open_trades: 3
  daily_loss_limit_percent: 10.0
  max_margin_usage_percent: 20.0
  max_margin_utilization_pct: 50.0
  max_margin_per_trade_pct: 10.0
  margin_reserve_pct: 5.0
  min_trade_value: 5.0
  margin_mode: isolated
  leverage:
    default: 10
system:
  dashboard_password: canary-dashboard-pw
"""


def setup_home():
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / 'config.yaml').write_text(CONFIG, encoding='utf-8')
    os.environ['SESSION_KEY_PATH'] = str(HOME / '.session_key')
    os.environ['ADMIN_EMAIL'] = ADMIN_EMAIL
    os.environ.setdefault(ADMIN_PASSWORD_ENV, secrets.token_urlsafe(18))
    os.environ.pop('DATABASE_URL', None)
    os.chdir(HOME)


def guard_local(db_url):
    if not db_url.startswith('sqlite:///') or 'gateio-canary' not in db_url:
        raise SystemExit(f'ABORT: refusing to run against {db_url[:24]}... - local canary DB only')


def app_and_db():
    from database.db_handler import DBHandler
    from dashboard import app as appmod
    guard_local(DB_URL)
    db = DBHandler(DB_URL)
    appmod.wire(db=db, password=os.environ[ADMIN_PASSWORD_ENV], exchange=None)
    appmod.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    return appmod, db


def write_account_file(password):
    """The one place the password exists in readable form. Never printed."""
    ACCOUNT_FILE.write_text(
        'VIZHI EDGE - Gate.io canary test account (LOCAL database only)\n'
        f'database : {DB_PATH}\n'
        f'email    : {EMAIL}\n'
        f'name     : {NAME}\n'
        f'password : {password}\n'
        '\nThis file is gitignored. Delete it once you have stored the password\n'
        'in your password manager. The password appears nowhere else - not in\n'
        'the logs, not in the database (only a hash), not in any transcript.\n',
        encoding='utf-8')
    try:
        os.chmod(ACCOUNT_FILE, 0o600)
    except Exception:
        pass


def report(label, value):
    print(f'  {label:34} {value}')


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--connect', action='store_true',
                    help='also connect Gate.io using GATEIO_API_KEY / GATEIO_API_SECRET')
    args = ap.parse_args(argv)

    setup_home()
    appmod, db = app_and_db()
    from dashboard import accounts

    print(f'local canary database: {DB_PATH}')
    print(f'account file         : {ACCOUNT_FILE}\n')

    existing = db.verify_login(EMAIL, 'x')      # just to see whether the row exists
    user = None
    with db.engine.connect() as c:
        from sqlalchemy import text
        row = c.execute(text('SELECT id FROM users WHERE email=:e'), {'e': EMAIL}).first()
    created = row is None

    client = appmod.app.test_client()
    if created:
        print('1. creating the account through the real /register route')
        password = secrets.token_urlsafe(24)
        r = client.post('/register', data={'email': EMAIL, 'password': password, 'name': NAME,
                                           'accept_terms': '1', 'accept_risk': '1'},
                        headers={'CF-Connecting-IP': '203.0.113.9'})
        assert r.status_code == 302, r.get_data(as_text=True)[:400]
        write_account_file(password)
        del password
        report('registered, redirected to', r.headers['Location'])
    else:
        print('1. the account already exists - reusing it (no second account)')

    with db.engine.connect() as c:
        from sqlalchemy import text
        uid = c.execute(text('SELECT id FROM users WHERE email=:e'), {'e': EMAIL}).scalar()
    user = db.get_user(uid)
    report('user id', uid)
    report('login email', user['email'])
    report('display name', user.get('name'))
    report('role', user.get('role'))

    # 2. email verification -------------------------------------------------
    print('\n2. email verification (mandatory before the trial starts)')
    verified = accounts.email_verified(db, user)
    if not verified:
        report('state before', 'NOT verified - the product blocks the account')
        gated = client.get('/api/my_bot')
        report('/api/my_bot while unverified', f'{gated.status_code} (gated)')
        token = accounts.issue_email_token(db, uid)
        r = client.get(f'/verify-email?u={uid}&t={token}')
        assert r.status_code == 302, r.status_code
        del token
        report('verification link opened', f'{r.status_code} -> {r.headers["Location"]}')
    report('email verified now', accounts.email_verified(db, user))

    # 3. trial --------------------------------------------------------------
    print('\n3. trial entitlement')
    info = accounts.trial_info(db, uid)
    sub = db.active_subscription(uid)
    report('trial active', info['active'])
    report('trial started', info['started_at'])
    report('trial expires', info['expires_at'])
    if info['started_at'] and info['expires_at']:
        report('trial length (days)', round((info['expires_at'] - info['started_at']).total_seconds() / 86400))
    report('plan', (sub or {}).get('plan'))
    report('paid access', accounts.has_paid(db, uid))

    # 4. exchange selection -------------------------------------------------
    print('\n4. exchange selection')
    c = appmod.app.test_client()
    with c.session_transaction() as s:
        s['uid'] = uid
    db.set_meta(f'legal_accepted:{uid}', appmod.LEGAL_VERSION)
    sel = c.post('/api/exchange_select', json={'exchange': 'gateio'})
    report('/api/exchange_select gateio', sel.status_code)
    report('selected exchange', accounts.selected_exchange(db, uid))

    # 5. Gate.io connection -------------------------------------------------
    print('\n5. Gate.io API connection')
    cred = accounts.active_credential(db, uid)
    if args.connect and not cred:
        key, sec = os.environ.get('GATEIO_API_KEY'), os.environ.get('GATEIO_API_SECRET')
        if not key or not sec:
            report('status', 'SKIPPED - set GATEIO_API_KEY / GATEIO_API_SECRET first')
        else:
            res = c.post('/api/connect_exchange',
                         json={'exchange': 'gateio', 'api_key': key, 'api_secret': sec})
            del key, sec
            body = res.get_json() or {}
            report('/api/connect_exchange', f"{res.status_code} {body.get('code') or ''}")
            if res.status_code != 200:
                report('refused because', body.get('error'))
            else:
                report('verified wallet (USDT)', body.get('balance'))
            cred = accounts.active_credential(db, uid)
    elif cred:
        report('status', 'already connected')
    else:
        report('status', 'not connected yet - run again with --connect and the env keys')

    st = db.get_user_settings(uid) or {}
    report('credential stored', bool(st.get('api_key_enc')) and bool(st.get('api_secret_enc')))
    report('stored encrypted (not plaintext)',
           bool(st.get('api_key_enc')) and not re.fullmatch(r'[0-9a-f]{32}', st.get('api_key_enc') or ''))
    report('api_verified', bool(st.get('api_verified')))
    report('active connection exchange', (cred or {}).get('exchange'))
    report('key fingerprint (not the key)', ((cred or {}).get('fingerprint') or '')[:12] or None)

    # 6. one active exchange connection -------------------------------------
    print('\n6. one active exchange connection')
    if cred:
        blocked = c.post('/api/connect_exchange',
                         json={'exchange': 'binance', 'api_key': 'X' * 20, 'api_secret': 'Y' * 20})
        report('connecting Binance beside it', f"{blocked.status_code} {(blocked.get_json() or {}).get('code')}")
        sel2 = c.post('/api/exchange_select', json={'exchange': 'binance'})
        report('re-selecting Binance', f"{sel2.status_code} {(sel2.get_json() or {}).get('code')}")
        report('still only one connection', accounts.active_credential(db, uid)['exchange'])
    else:
        report('status', 'nothing connected yet - rule not exercised')

    # 7. Live gate ----------------------------------------------------------
    print('\n7. Gate.io LIVE gate (must stay blocked for a Trial user)')
    live = accounts.live_state(db, user)
    report('live allowed', live['allowed'])
    report('live status', live['status'])
    mode = c.post('/api/set_mode', json={'mode': 'real'})
    body = mode.get_json() or {}
    report('/api/set_mode real', f"{mode.status_code} {body.get('code')}")
    report('refusal reason', body.get('reason') or body.get('error', '')[:70])
    report('paper_mode after the attempt', bool((db.get_user_settings(uid) or {}).get('paper_mode')))
    report('LIVE_ENABLED_EXCHANGES', os.environ.get('LIVE_ENABLED_EXCHANGES') or '(unset - Gate.io live off)')

    print('\n8. admin visibility')
    overview = accounts.admin_overview(db).get(uid, {})
    for f in ('email_verified', 'trial_active', 'paid', 'live_status', 'live_allowed',
              'selected_exchange', 'exchange', 'exchange_connected', 'exchange_verified',
              'exchange_fingerprint', 'telegram_linked'):
        report(f'admin sees {f}', overview.get(f))
    return 0


if __name__ == '__main__':
    sys.exit(main())
