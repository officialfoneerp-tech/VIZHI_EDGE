"""VIZHI EDGE account / plan / exchange rules (dashboard/accounts.py + routes).

Mandatory email verification, the 14-day trial, the $20/month paid plan
(Binance Pay, USDT on BNB Chain / Plasma), Live approval, the
one-active-exchange rule across Binance / MEXC / Gate.io, admin controls,
audit logging, secret handling and branding.

Runs against the throwaway SQLite database from conftest.py: no .env, no
repo config.yaml, no exchange, no SMTP server, no production data.
"""
import json
import pathlib
import re
import time
import uuid
from datetime import datetime, timezone, timedelta

import ccxt as real_ccxt
import pytest
from sqlalchemy import inspect, text

from dashboard import accounts, mailer
from dashboard.auth import session_version
from database.models import Base, Trade, User

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / 'dashboard' / 'templates'
PASSWORD = 'password-x1'
ADMIN_NUMBER = '97466833964'
PAYMENT_CFG = {'binance_pay_id': '422468771', 'binance_name': 'TEST PAYEE',
               'usdt_bnb_address': '0xBNBCHAINADDRESS0000000000000000000000001',
               'usdt_plasma_address': '0xPLASMAADDRESS000000000000000000000000002'}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def unique_email(domain='test.local'):
    return f'pa{uuid.uuid4().hex[:12]}@{domain}'


def unique_ip():
    n = uuid.uuid4().int
    return f'10.{n % 250}.{(n >> 8) % 250}.{(n >> 16) % 250}'


def signed_in(env, uid, db=None):
    """A client signed in as `uid` with the account's CURRENT session version."""
    db = db or env.db
    db.set_meta(f'legal_accepted:{int(uid)}', env.mod.LEGAL_VERSION)
    c = env.app.test_client()
    with c.session_transaction() as s:
        s['uid'] = uid
        s['sv'] = session_version(db, uid)
    return c


@pytest.fixture(autouse=True)
def outbox(env, monkeypatch):
    """Every email the app sends lands here instead of an SMTP server."""
    sent = []

    def fake_send(to, subject, body):
        sent.append({'to': to, 'subject': subject, 'body': body})
        return True
    monkeypatch.setattr(mailer, 'send', fake_send)
    monkeypatch.setattr(mailer, 'configured', lambda: True)
    monkeypatch.setattr(env.mod, '_payment_config', lambda: dict(PAYMENT_CFG))
    for var in ('ADMIN_WHATSAPP', 'ADMIN_WHATSAPP_BINANCE', 'ADMIN_WHATSAPP_MEXC',
                'ADMIN_WHATSAPP_GATEIO'):
        monkeypatch.delenv(var, raising=False)
    return sent


def verify_path(outbox, email):
    """The path of the newest verification link mailed to `email`."""
    body = [m for m in outbox if m['to'] == email][-1]['body']
    return re.search(r'(/verify-email\?\S+)', body).group(1)


def register(env, email=None, password=PASSWORD, ip=None):
    """Sign up through the real /register route. NOT yet verified."""
    email = email or unique_email()
    c = env.app.test_client()
    r = c.post('/register', headers={'CF-Connecting-IP': ip or unique_ip()},
               data={'email': email, 'password': password, 'name': 'Public',
                     'accept_terms': '1', 'accept_risk': '1'})
    assert r.status_code == 302, r.get_data(as_text=True)[:300]
    uid = env.db.verify_login(email, password)['id']
    return type('U', (), {'id': uid, 'client': c, 'email': email, 'location': r.headers['Location']})


def signup(env, outbox, email=None):
    """Register AND open the emailed link: an active account."""
    u = register(env, email)
    r = u.client.get(verify_path(outbox, u.email))
    assert r.status_code == 302
    return u


def actions(env, uid=None, like=None):
    with env.db.engine.connect() as c:
        if like is not None:
            rows = c.execute(text('SELECT action FROM audit_log WHERE detail LIKE :d ORDER BY id'),
                             {'d': like})
        else:
            rows = c.execute(text('SELECT action FROM audit_log WHERE user_id = :u ORDER BY id'),
                             {'u': uid})
        return [r[0] for r in rows]


class FakeClient:
    session = None
    markets = None

    def __init__(self, cfg):
        self.cfg = cfg

    def fetch_balance(self, params=None):
        # Binance reads info.totalWalletBalance; the Gate.io adapter reads the
        # futures account fields. One fake serves both.
        return {'info': {'totalWalletBalance': '50.00', 'currency': 'USDT', 'total': '50.00',
                         'available': '50.00', 'position_margin': '0', 'order_margin': '0',
                         'in_dual_mode': False},
                'total': {'USDT': 50.0}}

    def load_markets(self):
        self.markets = {'BTC/USDT:USDT': {'id': 'BTC_USDT', 'symbol': 'BTC/USDT:USDT', 'swap': True,
                                          'linear': True, 'quote': 'USDT', 'settle': 'USDT',
                                          'active': True, 'contractSize': 0.0001, 'info': {}}}
        return self.markets

    def set_leverage(self, leverage, symbol):
        return {}

    def cancel_order(self, order_id, symbol=None, params=None):
        # the Gate.io adapter's trade-scope probe: a trading key is told the
        # (non-existent) order is not found
        raise real_ccxt.OrderNotFound('order not found')


def fake_ccxt():
    used = []

    def make(name):
        class C(FakeClient):
            def __init__(self, cfg):
                used.append(name)
                super().__init__(cfg)
        return C
    ns = type('FakeCcxt', (), {n: make(n) for n in ('binance', 'mexc', 'gateio')})
    ns.used = used
    return ns


def connect(env, client, monkeypatch, exchange='binance', key=None, secret=None, **extra):
    fake = fake_ccxt()
    monkeypatch.setattr(env.mod, 'ccxt', fake)
    key = key or ('KEY' + uuid.uuid4().hex)
    secret = secret or ('SECRET' + uuid.uuid4().hex)
    body = {'api_key': key, 'api_secret': secret, **extra}
    if exchange:
        body['exchange'] = exchange
    r = client.post('/api/connect_exchange', json=body)
    r.ccxt_used = fake.used
    return r, key, secret


def open_live_trade(env, uid):
    s = env.db.get_session()
    try:
        t = Trade(user_id=uid, pair='BTC/USDT', side='LONG', amount=0.01, entry_price=100.0,
                  status='OPEN', is_paper=False)
        s.add(t)
        s.commit()
        return t.id
    finally:
        env.db.Session.remove()


def close_trade(env, trade_id):
    with env.db.engine.connect() as c:
        c.execute(text("UPDATE trades SET status = 'CLOSED', pnl = 0 WHERE id = :i"), {'i': trade_id})
        c.commit()


def admin_post(env, path, **body):
    return signed_in(env, env.admin_id).post(path, json=body)


def pay_and_confirm(env, u, method='binance', network=None):
    ref = 'TX' + uuid.uuid4().hex
    r = u.client.post('/api/payment', json={'method': method, 'network': network, 'reference': ref})
    assert r.status_code == 200, r.get_data(as_text=True)
    pid = r.get_json()['payment_id']
    assert admin_post(env, '/admin/api/payment', payment_id=pid, action='confirm').get_json()['success']
    return pid, ref


@pytest.fixture
def trial_user(env, outbox):
    return signup(env, outbox)


@pytest.fixture
def connected_trial(env, trial_user, monkeypatch):
    r, key, secret = connect(env, trial_user.client, monkeypatch)
    assert r.status_code == 200, r.get_data(as_text=True)
    trial_user.key, trial_user.secret = key, secret
    return trial_user


# ==========================================================================
# 1. MANDATORY EMAIL VERIFICATION
# ==========================================================================
def test_registration_does_not_start_a_trial_until_the_email_is_verified(env, outbox):
    u = register(env)
    assert '/verify-email' in u.location
    assert env.db.active_subscription(u.id) is None                  # not an active trial account
    assert accounts.email_verified(env.db, env.db.get_user(u.id)) is False
    # nothing of the product is usable yet
    assert u.client.get('/').status_code == 302
    assert u.client.get('/api/my_bot').status_code == 402
    assert u.client.post('/api/connect_exchange', json={'exchange': 'binance', 'api_key': 'k' * 20,
                                                        'api_secret': 's' * 20}).status_code == 402
    assert u.client.post('/api/payment', json={'method': 'binance', 'reference': 'TX12345678'}).status_code == 403
    for page in ('/billing', '/welcome'):
        r = u.client.get(page)
        assert r.status_code == 302 and '/verify-email' in r.headers['Location'], page
    page = u.client.get('/verify-email').get_data(as_text=True)
    assert 'id="verifyPending"' in page and u.email in page and '14-day trial' in page


def test_verification_email_is_sent_with_a_single_use_link(env, outbox):
    u = register(env)
    mail = [m for m in outbox if m['to'] == u.email]
    assert len(mail) == 1 and 'Confirm your VIZHI EDGE email' in mail[0]['subject']
    assert f'/verify-email?u={u.id}&t=' in mail[0]['body']
    assert PASSWORD not in mail[0]['body']
    assert 'verification_email' in actions(env, u.id)
    # only a hash of the token is stored
    token = re.search(r't=([\w\-]+)', mail[0]['body']).group(1)
    assert token not in (env.db.get_meta(f'emailtok:{u.id}') or '')


def test_opening_the_link_verifies_and_starts_the_14_day_trial(env, outbox):
    u = register(env)
    r = u.client.get(verify_path(outbox, u.email))
    assert r.status_code == 302 and '/welcome' in r.headers['Location']
    assert accounts.email_verified(env.db, env.db.get_user(u.id)) is True
    sub = env.db.active_subscription(u.id)
    assert sub and sub['plan'] == 'trial'
    left = sub['expires_at'] - datetime.now(timezone.utc)
    assert timedelta(days=13, hours=23) < left <= timedelta(days=14)
    for a in ('email_verified', 'trial_started'):
        assert a in actions(env, like=f'user={u.id}%'), a
    assert u.client.get('/').status_code == 200
    assert u.client.get('/welcome').status_code == 200


def test_the_link_also_works_from_another_browser(env, outbox):
    u = register(env)
    r = env.app.test_client().get(verify_path(outbox, u.email))
    assert r.status_code == 302 and '/login?verified=1' in r.headers['Location']
    assert env.db.active_subscription(u.id)['plan'] == 'trial'
    assert 'Email confirmed' in env.app.test_client().get('/login?verified=1').get_data(as_text=True)


def test_a_link_works_once_and_a_second_use_grants_nothing_more(env, outbox):
    u = register(env)
    path = verify_path(outbox, u.email)
    u.client.get(path)
    first = env.db.active_subscription(u.id)['expires_at']
    r = env.app.test_client().get(path)
    assert r.status_code == 400 and 'id="verifyInvalid"' in r.get_data(as_text=True)
    assert env.db.active_subscription(u.id)['expires_at'] == first
    assert actions(env, u.id).count('trial_started') == 1


@pytest.mark.parametrize('bad', ['wrong-token', '', 'a' * 43])
def test_a_wrong_token_verifies_nothing(env, outbox, bad):
    u = register(env)
    r = env.app.test_client().get(f'/verify-email?u={u.id}&t={bad}')
    assert r.status_code in (302, 400)
    assert accounts.email_verified(env.db, env.db.get_user(u.id)) is False
    assert env.db.active_subscription(u.id) is None


def test_one_users_token_cannot_verify_another_user(env, outbox):
    a, b = register(env), register(env)
    token = re.search(r't=([\w\-]+)', verify_path(outbox, a.email)).group(1)
    assert env.app.test_client().get(f'/verify-email?u={b.id}&t={token}').status_code == 400
    assert accounts.email_verified(env.db, env.db.get_user(b.id)) is False
    assert env.db.active_subscription(b.id) is None


def test_an_expired_link_is_refused(env, outbox):
    u = register(env)
    digest = env.db.get_meta(f'emailtok:{u.id}').split('|')[0]
    env.db.set_meta(f'emailtok:{u.id}', f'{digest}|{int(time.time()) - 5}')
    assert u.client.get(verify_path(outbox, u.email)).status_code == 400
    assert env.db.active_subscription(u.id) is None


def test_resend_issues_a_new_link_and_retires_the_old_one(env, outbox):
    u = register(env)
    old = verify_path(outbox, u.email)
    r = u.client.post('/verify-email/resend')
    assert r.status_code == 302 and 'sent=1' in r.headers['Location']
    new = verify_path(outbox, u.email)
    assert new != old
    assert u.client.get(old).status_code == 400
    assert u.client.get(new).status_code == 302
    assert env.db.active_subscription(u.id)['plan'] == 'trial'


def test_resend_is_rate_limited(env, outbox):
    u = register(env)
    for _ in range(env.mod.VERIFY_RESEND_LIMIT):
        assert 'sent=1' in u.client.post('/verify-email/resend').headers['Location']
    before = len(outbox)
    assert 'limited=1' in u.client.post('/verify-email/resend').headers['Location']
    assert len(outbox) == before


def test_signup_is_rate_limited_per_network_without_blocking_others(env, outbox):
    ip = unique_ip()
    for _ in range(env.mod.SIGNUP_IP_LIMIT):
        register(env, ip=ip)
    c = env.app.test_client()
    email = unique_email()
    r = c.post('/register', headers={'CF-Connecting-IP': ip},
               data={'email': email, 'password': PASSWORD, 'accept_terms': '1', 'accept_risk': '1'})
    assert r.status_code == 429 and 'Too many accounts' in r.get_data(as_text=True)
    assert env.db.verify_login(email, PASSWORD) is None
    register(env)                                                    # another network is unaffected


def test_without_smtp_the_page_says_so_and_the_admin_can_verify(env, outbox, monkeypatch):
    monkeypatch.setattr(mailer, 'configured', lambda: False)
    u = register(env)
    assert 'id="verifyNoMail"' in u.client.get('/verify-email').get_data(as_text=True)
    assert 'id="mailNotReady"' in signed_in(env, env.admin_id).get('/admin').get_data(as_text=True)

    r = admin_post(env, '/admin/api/verify_email', user_id=u.id)
    assert r.get_json() == {'success': True, 'trial_started': True}
    assert env.db.active_subscription(u.id)['plan'] == 'trial'
    with env.db.engine.connect() as c:
        row = c.execute(text("SELECT user_id, detail FROM audit_log WHERE action = 'email_verified' "
                             "AND detail LIKE :d"), {'d': f'user={u.id} %'}).first()
    assert row[0] == env.admin_id and f'by admin={env.admin_id}' in row[1]


def test_mailer_sends_nothing_until_it_is_configured(monkeypatch, caplog):
    import importlib
    real = importlib.reload(mailer)                    # the real functions, not the outbox
    monkeypatch.delenv('SMTP_HOST', raising=False)
    assert real.configured() is False and real.send('a@b.c', 'S', 'secret-link') is False

    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            sent.append((host, port))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            sent.append('tls')

        def login(self, user, password):
            sent.append(('login', user))

        def send_message(self, msg):
            sent.append(msg)
    monkeypatch.setenv('SMTP_HOST', 'smtp.example.test')
    monkeypatch.setenv('SMTP_USER', 'no-reply@example.test')
    monkeypatch.setenv('SMTP_PASSWORD', 'smtp-secret-value')
    monkeypatch.setattr(real.smtplib, 'SMTP', FakeSMTP)
    with caplog.at_level('DEBUG'):
        assert real.send('a@b.c', 'Subject', 'body with secret-link') is True
    assert sent[0] == ('smtp.example.test', 587) and 'tls' in sent
    assert sent[-1]['To'] == 'a@b.c' and sent[-1]['From'] == 'no-reply@example.test'
    assert 'secret-link' not in caplog.text and 'smtp-secret-value' not in caplog.text


# ==========================================================================
# 2. TELEGRAM IS OPTIONAL
# ==========================================================================
def test_a_user_with_no_telegram_has_a_full_trial(env, trial_user, monkeypatch):
    u = trial_user
    assert env.db.get_user(u.id)['telegram_chat_id'] is None
    assert u.client.get('/api/telegram').get_json()['linked'] is False
    assert env.db.active_subscription(u.id)['plan'] == 'trial'
    assert u.client.post('/api/my_bot', json={'action': 'start'}).get_json()['success']      # paper
    assert connect(env, u.client, monkeypatch)[0].status_code == 200
    assert u.client.post('/api/live_request', json={}).get_json()['live']['status'] == 'LIVE_REQUESTED'
    u.client.post('/api/my_bot', json={'action': 'stop'})


def test_no_page_or_gate_requires_telegram(env, trial_user):
    for path in ('/', '/mybot', '/billing', '/settings', '/reports'):
        assert trial_user.client.get(path).status_code == 200, path
    src = (ROOT / 'dashboard' / 'accounts.py').read_text(encoding='utf-8')
    assert 'telegram_chat_id' not in src.split('def admin_overview')[0]


def test_sharing_a_telegram_chat_never_ends_a_trial(env, outbox):
    a, b = signup(env, outbox), signup(env, outbox)
    with env.db.engine.connect() as c:
        c.execute(text('UPDATE users SET telegram_chat_id = :c WHERE id IN (:a, :b)'),
                  {'c': '777000111', 'a': a.id, 'b': b.id})
        c.commit()
    for u in (a, b):
        assert u.client.get('/api/telegram').status_code == 200
        assert env.db.active_subscription(u.id)['plan'] == 'trial'


# ==========================================================================
# 3. TRIAL: exactly 14 days, one per verified mailbox
# ==========================================================================
def test_trial_is_exactly_14_days_and_starts_on_paper(env, trial_user):
    assert accounts.TRIAL_DAYS == 14
    info = accounts.trial_info(env.db, trial_user.id)
    assert info['used'] and info['active'] and not info['denied']
    assert (info['expires_at'] - info['started_at']).days in (13, 14)
    assert env.db.get_user_settings(trial_user.id)['paper_mode'] is True


def test_trial_length_is_not_taken_from_the_request(env, outbox):
    c = env.app.test_client()
    email = unique_email()
    c.post('/register', headers={'CF-Connecting-IP': unique_ip()},
           data={'email': email, 'password': PASSWORD, 'accept_terms': '1', 'accept_risk': '1',
                 'trial_days': '365', 'plan': 'yearly', 'verified': '1'})
    uid = env.db.verify_login(email, PASSWORD)['id']
    assert env.db.active_subscription(uid) is None                   # 'verified=1' means nothing
    c.get(verify_path(outbox, email) + '&trial_days=365')
    sub = env.db.active_subscription(uid)
    assert sub['plan'] == 'trial' and sub['days_left'] <= 14


@pytest.mark.parametrize('alias', ['{l}+second@gmail.com', '{dotted}@gmail.com', '{l}@googlemail.com'])
def test_the_same_mailbox_gets_one_trial_only(env, outbox, alias):
    local = 'vizhi' + uuid.uuid4().hex[:10]
    first = signup(env, outbox, f'{local}@gmail.com')
    assert env.db.active_subscription(first.id)['plan'] == 'trial'

    second = signup(env, outbox, alias.format(l=local, dotted=local[:3] + '.' + local[3:]))
    assert accounts.email_verified(env.db, env.db.get_user(second.id)) is True
    assert env.db.active_subscription(second.id) is None             # verified account, no second trial
    assert 'trial_denied' in actions(env, second.id)
    page = second.client.get('/billing').get_data(as_text=True)
    assert 'id="trialUsedNote"' in page and 'id="paidPlan"' in page  # they can still subscribe


def test_a_different_customer_always_gets_their_trial(env, outbox):
    """The entitlement check must never turn a normal new user away."""
    for domain in ('gmail.com', 'outlook.com', 'example.org'):
        u = signup(env, outbox, unique_email(domain))
        assert env.db.active_subscription(u.id)['plan'] == 'trial', domain


def test_an_unverified_alias_does_not_use_up_the_real_owners_trial(env, outbox):
    local = 'own' + uuid.uuid4().hex[:8]
    register(env, f'{local}+squatter@gmail.com')                     # never verified
    owner = signup(env, outbox, f'{local}@gmail.com')
    assert env.db.active_subscription(owner.id)['plan'] == 'trial'


def test_deleting_an_account_does_not_free_another_trial(env, outbox):
    local = 'gone' + uuid.uuid4().hex[:8]
    u = signup(env, outbox, f'{local}@gmail.com')
    assert admin_post(env, '/admin/api/delete_user', user_id=u.id).get_json()['success']
    r = env.app.test_client().post('/register', headers={'CF-Connecting-IP': unique_ip()},
                                   data={'email': u.email, 'password': PASSWORD,
                                         'accept_terms': '1', 'accept_risk': '1'})
    assert r.status_code == 200 and 'already exists' in r.get_data(as_text=True)
    again = signup(env, outbox, f'{local}+new@gmail.com')
    assert env.db.active_subscription(again.id) is None


def test_admin_can_override_and_reverse_the_trial_decision(env, outbox):
    local = 'ovr' + uuid.uuid4().hex[:8]
    first = signup(env, outbox, f'{local}@gmail.com')
    second = signup(env, outbox, f'{local}+b@gmail.com')
    assert env.db.active_subscription(second.id) is None

    assert admin_post(env, '/admin/api/trial', user_id=second.id, action='grant').get_json()['success']
    assert env.db.active_subscription(second.id)['plan'] == 'trial'
    assert admin_post(env, '/admin/api/trial', user_id=second.id, action='cancel').get_json()['success']
    assert env.db.active_subscription(second.id) is None
    for a in ('admin_trial_grant', 'admin_trial_cancel'):
        assert a in actions(env, like=f'user={second.id} %')

    assert admin_post(env, '/admin/api/trial', user_id=first.id, action='release').get_json()['success']
    third = signup(env, outbox, f'{local}+c@gmail.com')
    assert env.db.active_subscription(third.id)['plan'] == 'trial'


# ==========================================================================
# 4. TRIAL LIVE: LIVE_REQUESTED -> WhatsApp -> admin approves -> APPROVED
# ==========================================================================
def test_trial_user_can_connect_a_real_api_key_and_stays_on_paper(env, trial_user, monkeypatch):
    r, key, secret = connect(env, trial_user.client, monkeypatch)
    assert r.status_code == 200 and r.get_json()['success'] is True
    st = env.db.get_user_settings(trial_user.id)
    assert st['api_key_enc'] and st['api_verified'] and st['paper_mode'] is True
    assert key not in r.get_data(as_text=True) and secret not in r.get_data(as_text=True)


def test_trial_live_is_blocked_before_approval(env, connected_trial):
    u = connected_trial
    r = u.client.post('/api/set_mode', json={'mode': 'real'})
    body = r.get_json()
    assert r.status_code == 403 and body['code'] == 'live_approval_required'
    assert 'WhatsApp' in body['error'] and body['live']['allowed'] is False
    assert env.db.get_user_settings(u.id)['paper_mode'] is True
    assert 'live_blocked' in actions(env, u.id)


def test_a_live_bot_cannot_start_without_approval_even_if_the_flag_is_set(env, connected_trial):
    u = connected_trial
    env.db.update_user_settings(u.id, paper_mode=False, bot_enabled=False)
    r = u.client.post('/api/my_bot', json={'action': 'start'})
    assert r.status_code == 403 and r.get_json()['code'] == 'live_approval_required'
    assert env.db.get_user_settings(u.id)['bot_enabled'] is False
    env.db.update_user_settings(u.id, paper_mode=True)


def test_the_request_body_cannot_talk_its_way_past_the_gate(env, connected_trial):
    u = connected_trial
    for body in ({'mode': 'real', 'approved': True}, {'mode': 'real', 'live_status': 'APPROVED'},
                 {'mode': 'real', 'role': 'admin'}, {'mode': 'real', 'paid': True},
                 {'mode': 'real', 'user_id': env.admin_id}):
        assert u.client.post('/api/set_mode', json=body).status_code == 403
    assert env.db.get_user_settings(u.id)['paper_mode'] is True


def test_live_request_needs_an_exchange_selection_first(env, trial_user):
    r = trial_user.client.post('/api/live_request', json={})
    assert r.status_code == 400 and 'Select your exchange first' in r.get_json()['error']
    assert accounts._access_row(env.db, trial_user.id) is None


def test_live_request_sets_live_requested_with_the_selected_exchange(env, connected_trial):
    u = connected_trial
    assert u.client.get('/api/live_request').get_json()['live']['status'] == 'NONE'
    r = u.client.post('/api/live_request', json={})
    assert r.status_code == 200 and r.get_json()['live']['status'] == 'LIVE_REQUESTED'
    assert accounts._access_row(env.db, u.id)['exchange'] == 'binance'
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 403     # asking is not approval
    u.client.post('/api/live_request', json={})
    assert actions(env, u.id).count('live_requested') == 1                              # idempotent


def test_trial_live_is_allowed_after_admin_approval(env, connected_trial):
    u = connected_trial
    u.client.post('/api/live_request', json={})
    r = admin_post(env, '/admin/api/live', user_id=u.id, action='approve', note='spoke on WhatsApp')
    assert r.status_code == 200 and r.get_json()['status'] == 'APPROVED'
    r = u.client.post('/api/set_mode', json={'mode': 'real'})
    assert r.status_code == 200 and r.get_json()['paper_mode'] is False
    assert u.client.post('/api/my_bot', json={'action': 'start'}).get_json()['success'] is True
    assert u.client.get('/api/my_bot').get_json()['live']['reason'] == 'approved'
    env.db.update_user_settings(u.id, bot_enabled=False)


def test_approval_records_actor_and_time(env, connected_trial):
    u = connected_trial
    before = datetime.now(timezone.utc) - timedelta(seconds=5)
    admin_post(env, '/admin/api/live', user_id=u.id, action='approve', note='ok')
    row = accounts._access_row(env.db, u.id)
    assert row['status'] == 'APPROVED' and row['decided_by'] == env.admin_id
    assert row['decided_at'] >= before and row['note'] == 'ok'
    with env.db.engine.connect() as c:
        log = c.execute(text("SELECT user_id, detail, created_at FROM audit_log "
                             "WHERE action = 'live_approved' AND detail LIKE :d"),
                        {'d': f'user={u.id} %'}).first()
    assert log and log[0] == env.admin_id and 'APPROVED' in log[1] and log[2] is not None


def test_rejection_is_logged_and_keeps_live_blocked(env, connected_trial):
    u = connected_trial
    assert admin_post(env, '/admin/api/live', user_id=u.id, action='reject').status_code == 400
    u.client.post('/api/live_request', json={})
    assert admin_post(env, '/admin/api/live', user_id=u.id, action='reject').get_json()['status'] == 'REJECTED'
    assert 'live_rejected' in actions(env, like=f'user={u.id} %')
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 403
    assert u.client.post('/api/live_request', json={}).get_json()['live']['status'] == 'LIVE_REQUESTED'


def test_revocation_ends_live_and_is_logged(env, connected_trial):
    u = connected_trial
    admin_post(env, '/admin/api/live', user_id=u.id, action='approve')
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 200
    u.client.post('/api/my_bot', json={'action': 'start'})
    r = admin_post(env, '/admin/api/live', user_id=u.id, action='revoke', note='misuse')
    assert r.status_code == 200 and r.get_json()['status'] == 'REVOKED'
    st = env.db.get_user_settings(u.id)
    assert st['paper_mode'] is True and st['bot_enabled'] is False
    assert 'live_revoked' in actions(env, like=f'user={u.id} %')
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 403


def test_revocation_is_refused_while_real_positions_are_open(env, connected_trial):
    u = connected_trial
    admin_post(env, '/admin/api/live', user_id=u.id, action='approve')
    u.client.post('/api/set_mode', json={'mode': 'real'})
    tid = open_live_trade(env, u.id)
    try:
        r = admin_post(env, '/admin/api/live', user_id=u.id, action='revoke')
        assert r.status_code == 409 and 'open real-money positions' in r.get_json()['error']
        assert accounts._access_row(env.db, u.id)['status'] == 'APPROVED'
    finally:
        close_trade(env, tid)


# ==========================================================================
# 5. PAID PLAN: $20 / month, Binance Pay or USDT (BNB Chain, Plasma)
# ==========================================================================
def test_there_is_one_paid_plan_at_20_dollars_a_month(env, trial_user):
    assert (accounts.PRICE_USD, accounts.PLAN_DAYS, accounts.PAID_PLAN) == (20, 30, 'monthly')
    assert list(env.mod.PLANS) == ['monthly'] and env.mod.PLANS['monthly']['price'] == 20
    opts = accounts.payment_options(PAYMENT_CFG)
    assert opts['price'] == 20 and [m['id'] for m in opts['methods']] == ['binance', 'usdt']
    assert [(n['id'], n['label']) for n in opts['methods'][1]['networks']] == \
        [('bnb', 'BNB Chain'), ('plasma', 'Plasma')]
    page = trial_user.client.get('/billing').get_data(as_text=True)
    section = page.split('id="paidPlan"', 1)[1].split('</section>', 1)[0]
    for needle in ('$20 per month', 'Binance Pay', 'USDT · BNB Chain', 'USDT · Plasma',
                   PAYMENT_CFG['usdt_bnb_address'], PAYMENT_CFG['usdt_plasma_address']):
        assert needle in section, needle
    assert '422468771' in page                                        # Binance Pay ID block


def test_a_network_without_a_configured_address_is_not_offered(env, trial_user, monkeypatch):
    monkeypatch.setattr(env.mod, '_payment_config', lambda: {'binance_pay_id': '422468771'})
    page = trial_user.client.get('/billing').get_data(as_text=True)
    assert page.count('Not available yet.') == 2                      # no address is ever invented
    r = trial_user.client.post('/api/payment', json={'method': 'usdt', 'network': 'plasma',
                                                     'reference': 'TX' + uuid.uuid4().hex})
    assert r.status_code == 400 and 'not available yet' in r.get_json()['error']


@pytest.mark.parametrize('method,network', [('binance', None), ('usdt', 'bnb'), ('usdt', 'plasma')])
def test_payment_flow_pending_then_confirmed_then_paid_live(env, connected_trial, method, network):
    u = connected_trial
    ref = 'TX' + uuid.uuid4().hex
    r = u.client.post('/api/payment', json={'method': method, 'network': network, 'reference': ref})
    assert r.status_code == 200 and r.get_json()['status'] == 'pending'
    pid = r.get_json()['payment_id']

    # UNCONFIRMED: still a trial, not paid, Live still blocked
    assert env.db.active_subscription(u.id)['plan'] == 'trial'
    assert accounts.has_paid(env.db, u.id) is False
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 403
    assert 'id="paymentPending"' in u.client.get('/billing').get_data(as_text=True)
    pending = accounts.list_payments(env.db, u.id, statuses=('pending',))
    assert [(p['method'], p['network'], p['reference'], p['amount']) for p in pending] == \
        [(method, network, ref, 20.0)]

    # CONFIRMED by an admin: $20 plan for 30 days, Live without approval
    assert admin_post(env, '/admin/api/payment', payment_id=pid, action='confirm').get_json()['success']
    sub = env.db.active_subscription(u.id)
    assert sub['plan'] == 'monthly' and sub['amount'] == 20.0
    assert accounts.has_paid(env.db, u.id) is True
    assert u.client.get('/api/live_request').get_json()['live']['reason'] == 'paid'
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 200
    assert u.client.post('/api/my_bot', json={'action': 'start'}).get_json()['success'] is True
    assert accounts._access_row(env.db, u.id) is None                 # no manual approval involved
    assert 'id="paidBadge"' in u.client.get('/billing').get_data(as_text=True)
    with env.db.engine.connect() as c:
        log = c.execute(text("SELECT user_id, detail FROM audit_log WHERE action = 'payment_confirmed' "
                             "AND detail LIKE :d"), {'d': f'user={u.id} %'}).first()
    assert log[0] == env.admin_id and f'method={method}' in log[1] and f"network={network or '-'}" in log[1]
    assert 'payment_submitted' in actions(env, u.id)
    env.db.update_user_settings(u.id, bot_enabled=False)


def test_a_rejected_payment_grants_nothing(env, connected_trial):
    u = connected_trial
    pid = u.client.post('/api/payment', json={'method': 'usdt', 'network': 'bnb',
                                              'reference': 'TX' + uuid.uuid4().hex}).get_json()['payment_id']
    assert admin_post(env, '/admin/api/payment', payment_id=pid, action='reject').get_json()['success']
    assert env.db.active_subscription(u.id)['plan'] == 'trial' and not accounts.has_paid(env.db, u.id)
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 403
    assert 'payment_rejected' in actions(env, like=f'user={u.id} %')
    # decided once: it cannot be confirmed afterwards
    assert admin_post(env, '/admin/api/payment', payment_id=pid, action='confirm').status_code == 400


@pytest.mark.parametrize('body', [
    {'method': 'paypal', 'reference': 'TX12345678'},
    {'method': 'usdt', 'reference': 'TX12345678'},
    {'method': 'usdt', 'network': 'tron', 'reference': 'TX12345678'},
    {'method': 'binance', 'reference': ''},
    {'method': 'binance', 'reference': 'x'},
    {'method': 'binance', 'reference': 'has spaces in it'},
    {'method': 'binance', 'reference': '<script>alert(1)</script>'},
])
def test_invalid_payment_reports_are_refused(env, trial_user, body):
    r = trial_user.client.post('/api/payment', json=body)
    assert r.status_code == 400
    assert accounts.list_payments(env.db, trial_user.id) == []


def test_one_pending_payment_and_no_reused_transaction_ids(env, outbox):
    a, b = signup(env, outbox), signup(env, outbox)
    ref = 'TX' + uuid.uuid4().hex
    assert a.client.post('/api/payment', json={'method': 'binance', 'reference': ref}).status_code == 200
    r = a.client.post('/api/payment', json={'method': 'binance', 'reference': 'TX' + uuid.uuid4().hex})
    assert r.status_code == 400 and 'already have a payment waiting' in r.get_json()['error']
    r = b.client.post('/api/payment', json={'method': 'binance', 'reference': ref})
    assert r.status_code == 400 and 'already been submitted' in r.get_json()['error']


def test_paid_access_ends_when_the_paid_period_does(env, connected_trial):
    u = connected_trial
    pay_and_confirm(env, u)
    assert accounts.has_paid(env.db, u.id)
    accounts.mark_paid(env.db, u.id, datetime.now(timezone.utc) - timedelta(minutes=1))
    assert accounts.has_paid(env.db, u.id) is False
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 403


def test_revoking_the_plan_ends_paid_live(env, connected_trial):
    u = connected_trial
    pay_and_confirm(env, u)
    assert admin_post(env, '/admin/api/revoke', user_id=u.id).get_json()['success']
    assert accounts.has_paid(env.db, u.id) is False


def test_a_gift_or_free_code_is_not_payment(env, connected_trial):
    u = connected_trial
    assert admin_post(env, '/admin/api/gift', user_id=u.id, days=30).get_json()['success']
    assert env.db.active_subscription(u.id)['plan'] == 'monthly'
    assert accounts.has_paid(env.db, u.id) is False
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 403


def test_a_coupon_on_top_of_a_paid_plan_keeps_paid_live(env, connected_trial):
    u = connected_trial
    pay_and_confirm(env, u)
    assert env.db.grant_subscription(u.id, 'monthly', 7, 0.0, notes='Coupon BONUS')
    assert accounts.has_paid(env.db, u.id) is True


def test_admin_marking_a_user_paid_counts_as_confirmed(env, connected_trial):
    u = connected_trial
    assert admin_post(env, '/admin/api/grant', user_id=u.id, plan='monthly').get_json()['success']
    assert env.db.active_subscription(u.id)['amount'] == 20.0 and accounts.has_paid(env.db, u.id)


def test_paid_users_still_need_a_verified_key_and_obey_the_safety_gate(env, trial_user, monkeypatch):
    u = trial_user
    pay_and_confirm(env, u)
    r = u.client.post('/api/set_mode', json={'mode': 'real'})
    assert r.status_code == 400 and 'API key' in r.get_json()['error']
    assert connect(env, u.client, monkeypatch)[0].status_code == 200
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 200
    env.db.set_user_health_status(u.id, 'SAFE', 'orphan position')
    try:
        r = u.client.post('/api/my_bot', json={'action': 'start'})
        assert r.status_code == 409 and r.get_json()['safe_mode'] is True
    finally:
        env.db.set_user_health_status(u.id, 'READY', None)


def test_paid_access_cannot_be_revoked_as_if_it_were_an_approval(env, connected_trial):
    pay_and_confirm(env, connected_trial)
    r = admin_post(env, '/admin/api/live', user_id=connected_trial.id, action='revoke')
    assert r.status_code == 409 and 'paid access' in r.get_json()['error']


def test_a_pending_payment_row_is_invisible_to_the_trading_engine(env, outbox):
    """Payments are subscriptions rows with a non-active status, so the
    engine's roster query (status = 'active') never counts one as a plan."""
    u = signup(env, outbox)
    accounts._cancel_trials(env.db, u.id)
    u.client.post('/api/payment', json={'method': 'binance', 'reference': 'TX' + uuid.uuid4().hex})
    assert env.db.active_subscription(u.id) is None
    roster = next(r for r in env.db.list_trading_roster() if r['id'] == u.id)
    assert roster['sub_active'] is False


# ==========================================================================
# 6. EXCHANGES: explicit selection, exchange-specific routing
# ==========================================================================
EXCHANGE_IDS = ['binance', 'mexc', 'gateio']
LABELS = {'binance': 'Binance', 'mexc': 'MEXC', 'gateio': 'Gate.io'}


def test_the_three_supported_exchanges(env, trial_user):
    assert list(accounts.EXCHANGES) == EXCHANGE_IDS
    ex = trial_user.client.get('/api/my_bot').get_json()['exchange']
    assert ex['options'] == [{'id': i, 'label': LABELS[i]} for i in EXCHANGE_IDS]
    # nothing is pre-selected and nothing exchange-specific is shown yet
    assert ex['selected'] is None and ex['instructions'] == [] and ex['contact'] is None


@pytest.mark.parametrize('exchange', EXCHANGE_IDS)
def test_selecting_an_exchange_shows_only_that_exchanges_instructions(env, trial_user, exchange):
    r = trial_user.client.post('/api/exchange_select', json={'exchange': exchange})
    assert r.status_code == 200
    ex = trial_user.client.get('/api/my_bot').get_json()['exchange']
    assert ex['selected'] == exchange and ex['label'] == LABELS[exchange]
    assert ex['instructions'] == accounts.EXCHANGE_GUIDE[exchange]
    text_ = json.dumps({'i': ex['instructions'], 'c': ex['contact']})
    assert LABELS[exchange] in text_
    for other in EXCHANGE_IDS:
        if other != exchange:
            assert LABELS[other] not in text_, f'{other} leaked into the {exchange} flow'
    assert 'select_exchange' in actions(env, trial_user.id)


def test_an_unknown_exchange_cannot_be_selected(env, trial_user):
    for bad in ('kraken', '', None, 'BINANCE; DROP'):
        assert trial_user.client.post('/api/exchange_select', json={'exchange': bad}).status_code == 400
    assert accounts.selected_exchange(env.db, trial_user.id) is None


@pytest.mark.parametrize('exchange', EXCHANGE_IDS)
def test_contact_routes_to_the_selected_exchanges_destination(env, trial_user, monkeypatch, exchange):
    numbers = {'binance': '+974 1111 1111', 'mexc': '+974 2222 2222', 'gateio': '+974 3333 3333'}
    for ex_id, number in numbers.items():
        monkeypatch.setenv(f'ADMIN_WHATSAPP_{ex_id.upper()}', number)
    trial_user.client.post('/api/exchange_select', json={'exchange': exchange})
    body = trial_user.client.get('/api/my_bot').get_json()
    want = numbers[exchange].replace(' ', '').lstrip('+')
    for contact in (body['exchange']['contact'], body['live']['whatsapp']):
        assert contact['exchange'] == exchange and contact['label'] == LABELS[exchange]
        assert contact['number'] == '+' + want
        assert contact['url'].startswith(f'https://wa.me/{want}?text=')
        assert LABELS[exchange].replace('.', '%2E') in contact['url'] or LABELS[exchange] in contact['url']
        for other, number in numbers.items():
            if other != exchange:
                assert number.replace(' ', '').lstrip('+') not in contact['url']


def test_the_default_contact_is_the_admin_whatsapp_number_and_is_configurable(env, trial_user, monkeypatch):
    trial_user.client.post('/api/exchange_select', json={'exchange': 'mexc'})
    wa = trial_user.client.get('/api/my_bot').get_json()['live']['whatsapp']
    assert wa['number'] == '+' + ADMIN_NUMBER and wa['url'].startswith(f'https://wa.me/{ADMIN_NUMBER}?text=')
    monkeypatch.setenv('ADMIN_WHATSAPP', '+1 (555) 010-0000')
    wa = trial_user.client.get('/api/my_bot').get_json()['live']['whatsapp']
    assert wa['number'] == '+15550100000'


def test_bot_page_has_the_exchange_selector_and_whatsapp_gate(env, trial_user):
    html = trial_user.client.get('/mybot').get_data(as_text=True)
    for needle in ('id="exchangePick"', 'id="exchangeButtons"', 'id="exchangeGuide"', 'id="liveGate"',
                   'Live trading needs admin approval', 'contact the admin on WhatsApp',
                   'id="btnLiveRequest"', 'id="liveWhatsapp"'):
        assert needle in html, needle
    # the page ships no exchange-specific steps of its own: they arrive for the selected one only
    static = html.split('<script>')[0]
    for line in sum(accounts.EXCHANGE_GUIDE.values(), []):
        assert line not in static


@pytest.mark.parametrize('exchange', EXCHANGE_IDS)
def test_a_key_can_be_connected_for_each_exchange(env, trial_user, monkeypatch, exchange):
    r, key, _ = connect(env, trial_user.client, monkeypatch, exchange=exchange)
    assert r.status_code == 200 and r.get_json()['exchange'] == LABELS[exchange]
    assert r.ccxt_used == [exchange]                                  # verified against THAT exchange
    cred = accounts.active_credential(env.db, trial_user.id)
    assert cred['exchange'] == exchange
    assert cred['fingerprint'] == accounts.key_fingerprint(exchange, key)
    assert accounts.selected_exchange(env.db, trial_user.id) == exchange


def test_connecting_needs_an_explicit_exchange(env, trial_user, monkeypatch):
    r, _, _ = connect(env, trial_user.client, monkeypatch, exchange=None)
    assert r.status_code == 400 and r.get_json()['code'] == 'exchange_required'
    assert r.ccxt_used == [] and not env.db.get_user_settings(trial_user.id)['api_key_enc']
    r, _, _ = connect(env, trial_user.client, monkeypatch, exchange='kraken')
    assert r.status_code == 400


# ==========================================================================
# 7. EXACTLY ONE active exchange connection across ALL exchanges
# ==========================================================================
@pytest.mark.parametrize('first,second', [('binance', 'mexc'), ('binance', 'gateio'), ('mexc', 'gateio'),
                                          ('mexc', 'binance'), ('gateio', 'binance'), ('gateio', 'mexc')])
def test_a_second_exchange_cannot_be_connected_beside_the_active_one(env, trial_user, monkeypatch,
                                                                    first, second):
    u = trial_user
    assert connect(env, u.client, monkeypatch, exchange=first)[0].status_code == 200
    stored = env.db.get_user_settings(u.id)['api_key_enc']

    r, _, _ = connect(env, u.client, monkeypatch, exchange=second)
    assert r.status_code == 409 and r.get_json()['code'] == 'exchange_active'
    assert LABELS[first] in r.get_json()['error'] and r.ccxt_used == []
    # not even through the replace flow with the right password
    r, _, _ = connect(env, u.client, monkeypatch, exchange=second, replace=True, current_password=PASSWORD)
    assert r.status_code == 409 and r.get_json()['code'] == 'exchange_active'
    # nor by re-pointing the selection
    r = u.client.post('/api/exchange_select', json={'exchange': second})
    assert r.status_code == 409 and r.get_json()['code'] == 'exchange_active'

    assert env.db.get_user_settings(u.id)['api_key_enc'] == stored
    assert accounts.active_credential(env.db, u.id)['exchange'] == first
    assert accounts.selected_exchange(env.db, u.id) == first
    assert 'connect_exchange_refused' in actions(env, u.id)


@pytest.mark.parametrize('first,second', [('binance', 'mexc'), ('mexc', 'gateio'), ('gateio', 'binance')])
def test_another_exchange_can_be_connected_after_removing_the_current_one(env, trial_user, monkeypatch,
                                                                         first, second):
    u = trial_user
    assert connect(env, u.client, monkeypatch, exchange=first)[0].status_code == 200
    assert u.client.post('/api/disconnect_exchange').get_json()['success']
    assert accounts.active_credential(env.db, u.id) is None

    r, key, _ = connect(env, u.client, monkeypatch, exchange=second)
    assert r.status_code == 200 and r.ccxt_used == [second]
    cred = accounts.active_credential(env.db, u.id)
    assert cred['exchange'] == second and cred['fingerprint'] == accounts.key_fingerprint(second, key)
    assert u.client.get('/api/my_bot').get_json()['exchange']['connected'] == second
    log = actions(env, u.id)
    assert log.count('connect_exchange') == 2 and log.count('disconnect_exchange') == 1


def test_there_is_a_single_connection_slot_per_user(env, trial_user, monkeypatch):
    """One user_settings key slot and one registry row per user: a second
    active connection has nowhere to live."""
    u = trial_user
    connect(env, u.client, monkeypatch, exchange='mexc')
    with env.db.engine.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM bot_state WHERE key = :k"),
                         {'k': f'excred:{u.id}'}).scalar() == 1
        assert c.execute(text('SELECT COUNT(*) FROM user_settings WHERE user_id = :u'),
                         {'u': u.id}).scalar() == 1


def test_a_second_key_for_the_same_exchange_needs_the_replace_flow(env, connected_trial, monkeypatch):
    u = connected_trial
    before = env.db.get_user_settings(u.id)['api_key_enc']
    r, _, _ = connect(env, u.client, monkeypatch)
    assert r.status_code == 409 and r.get_json()['code'] == 'credential_exists'
    for pw in ('wrong-password', None):
        extra = {'replace': True, **({'current_password': pw} if pw else {})}
        assert connect(env, u.client, monkeypatch, **extra)[0].status_code == 403
    assert env.db.get_user_settings(u.id)['api_key_enc'] == before
    assert 'replace_exchange_credential_refused' in actions(env, u.id)


def test_controlled_replacement_is_audited_and_keeps_one_connection(env, connected_trial, monkeypatch):
    u = connected_trial
    env.db.update_user_settings(u.id, bot_enabled=True)
    old_fp = accounts.key_fingerprint('binance', u.key)
    r, new_key, new_secret = connect(env, u.client, monkeypatch, replace=True, current_password=PASSWORD)
    assert r.status_code == 200, r.get_data(as_text=True)
    new_fp = accounts.key_fingerprint('binance', new_key)
    assert accounts.active_credential(env.db, u.id)['fingerprint'] == new_fp
    assert accounts.credential_holder(env.db, old_fp) is None          # the old key is released
    st = env.db.get_user_settings(u.id)
    assert st['bot_enabled'] is False
    from core.config_writer import ConfigWriter
    assert ConfigWriter().decrypt_secret(st['api_key_enc']) == new_key
    with env.db.engine.connect() as c:
        detail = c.execute(text("SELECT detail FROM audit_log WHERE user_id = :u AND "
                                "action = 'replace_exchange_credential'"), {'u': u.id}).scalar()
    assert old_fp[:12] in detail and new_fp[:12] in detail
    for value in (u.key, u.secret, new_key, new_secret):
        assert value not in detail


def test_disconnect_is_blocked_with_an_open_real_money_position(env, connected_trial):
    u = connected_trial
    env.db.update_user_settings(u.id, bot_enabled=True)
    stored = env.db.get_user_settings(u.id)['api_key_enc']
    tid = open_live_trade(env, u.id)
    try:
        r = u.client.post('/api/disconnect_exchange')
        assert r.status_code == 409 and r.get_json()['code'] == 'open_positions'
        st = env.db.get_user_settings(u.id)
        assert st['api_key_enc'] == stored and st['bot_enabled'] is True      # nothing changed
        assert accounts.active_credential(env.db, u.id)['exchange'] == 'binance'
        assert 'disconnect_exchange_refused' in actions(env, u.id)
    finally:
        close_trade(env, tid)
    env.db.update_user_settings(u.id, bot_enabled=False)
    assert u.client.post('/api/disconnect_exchange').status_code == 200       # fine once it is closed


def test_replace_is_blocked_with_an_open_real_money_position(env, connected_trial, monkeypatch):
    u = connected_trial
    stored = env.db.get_user_settings(u.id)['api_key_enc']
    tid = open_live_trade(env, u.id)
    try:
        r, _, _ = connect(env, u.client, monkeypatch, replace=True, current_password=PASSWORD)
        assert r.status_code == 409 and 'open real-money positions' in r.get_json()['error']
        assert r.ccxt_used == [] and env.db.get_user_settings(u.id)['api_key_enc'] == stored
    finally:
        close_trade(env, tid)


def test_a_paper_position_does_not_block_exchange_changes(env, connected_trial):
    u = connected_trial
    s = env.db.get_session()
    try:
        t = Trade(user_id=u.id, pair='ETH/USDT', side='LONG', amount=1, entry_price=10.0,
                  status='OPEN', is_paper=True)
        s.add(t); s.commit(); tid = t.id
    finally:
        env.db.Session.remove()
    try:
        assert u.client.post('/api/disconnect_exchange').status_code == 200
    finally:
        close_trade(env, tid)


def test_admin_override_of_the_exchange_connection_is_explicit_and_audited(env, connected_trial):
    u = connected_trial
    tid = open_live_trade(env, u.id)
    try:
        r = admin_post(env, '/admin/api/exchange', user_id=u.id, action='disconnect')
        assert r.status_code == 409 and r.get_json()['code'] == 'open_positions'
        assert env.db.get_user_settings(u.id)['api_key_enc']                  # safe default: refused
        r = admin_post(env, '/admin/api/exchange', user_id=u.id, action='disconnect', force=True)
        assert r.get_json()['success']
    finally:
        close_trade(env, tid)
    st = env.db.get_user_settings(u.id)
    assert not st['api_key_enc'] and not st['api_secret_enc'] and not st['bot_enabled']
    assert accounts.active_credential(env.db, u.id) is None
    with env.db.engine.connect() as c:
        row = c.execute(text("SELECT user_id, detail FROM audit_log WHERE action = "
                             "'admin_exchange_disconnect' AND detail LIKE :d"), {'d': f'user={u.id} %'}).first()
    assert row[0] == env.admin_id and 'exchange=binance' in row[1] and 'force=True' in row[1]


def test_admin_can_review_an_exchange_connection_without_seeing_the_key(env, connected_trial):
    u = connected_trial
    review = signed_in(env, env.admin_id).get(f'/admin/api/exchange?user_id={u.id}').get_json()
    assert review['connected'] and review['exchange'] == 'binance' and review['selected'] == 'binance'
    assert review['fingerprint'] == accounts.key_fingerprint('binance', u.key)[:12]
    assert [e['action'] for e in review['history']] == ['connect_exchange']


def test_one_api_key_cannot_be_active_on_two_accounts(env, connected_trial, outbox, monkeypatch):
    other = signup(env, outbox)
    r, _, _ = connect(env, other.client, monkeypatch, key=connected_trial.key)
    assert r.status_code == 409 and r.get_json()['code'] == 'credential_in_use'
    assert not env.db.get_user_settings(other.id)['api_key_enc']
    # once the first account removes it, it is free again
    connected_trial.client.post('/api/disconnect_exchange')
    assert connect(env, other.client, monkeypatch, key=connected_trial.key)[0].status_code == 200


@pytest.mark.parametrize('exchange', ['mexc', 'gateio'])
def test_live_is_refused_on_an_exchange_the_engine_does_not_run(env, trial_user, monkeypatch, exchange):
    """The engine trades one exchange (config `exchange`). A key for another
    exchange must never be handed to it, whatever the account's entitlement.
    (Gate.io has an adapter but is OFF until an operator enables it - see
    tests/test_gateio_accounts.py.)"""
    u = trial_user
    assert connect(env, u.client, monkeypatch, exchange=exchange)[0].status_code == 200
    admin_post(env, '/admin/api/live', user_id=u.id, action='approve')
    pay_and_confirm(env, u)
    r = u.client.post('/api/set_mode', json={'mode': 'real'})
    assert r.status_code == 409 and r.get_json()['code'] == 'live_exchange_unavailable'
    assert LABELS[exchange] in r.get_json()['error']
    assert env.db.get_user_settings(u.id)['paper_mode'] is True
    env.db.update_user_settings(u.id, paper_mode=False)
    assert u.client.post('/api/my_bot', json={'action': 'start'}).status_code == 409
    env.db.update_user_settings(u.id, paper_mode=True)
    assert u.client.get('/api/my_bot').get_json()['exchange']['live_available'] is False
    assert u.client.post('/api/my_bot', json={'action': 'start'}).get_json()['success']   # paper works
    u.client.post('/api/my_bot', json={'action': 'stop'})


# ==========================================================================
# 8. ADMIN-ONLY controls and user isolation
# ==========================================================================
ADMIN_POSTS = [
    ('/admin/api/live', {'action': 'approve'}),
    ('/admin/api/trial', {'action': 'grant'}),
    ('/admin/api/exchange', {'action': 'disconnect', 'force': True}),
    ('/admin/api/delete_user', {}),
    ('/admin/api/verify_email', {}),
    ('/admin/api/status', {'status': 'suspended'}),
    ('/admin/api/reset_password', {}),
    ('/admin/api/grant', {'plan': 'monthly'}),
    ('/admin/api/revoke', {}),
    ('/admin/api/gift', {'days': 30}),
]
ADMIN_GETS = ['/admin/api/audit?user_id={uid}', '/admin/api/exchange?user_id={uid}', '/admin/api/users']


@pytest.mark.parametrize('path,body', ADMIN_POSTS)
def test_admin_operations_refuse_ordinary_users(env, trial_user, outbox, path, body):
    victim = signup(env, outbox)
    before = env.db.active_subscription(victim.id)
    r = trial_user.client.post(path, json={'user_id': victim.id, **body})
    assert r.status_code == 403 and r.get_json()['error'] == 'forbidden'
    assert env.db.get_user(victim.id)['status'] == 'active'
    assert accounts._access_row(env.db, victim.id) is None
    assert env.db.active_subscription(victim.id) == before


@pytest.mark.parametrize('path,body', ADMIN_POSTS)
def test_admin_operations_refuse_anonymous_callers(env, path, body):
    assert env.app.test_client().post(path, json={'user_id': env.alice_id, **body}).status_code == 401


@pytest.mark.parametrize('path', ADMIN_GETS)
def test_admin_reads_refuse_ordinary_users(env, trial_user, path):
    assert trial_user.client.get(path.format(uid=env.alice_id)).status_code == 403
    assert env.app.test_client().get(path.format(uid=env.alice_id)).status_code == 401


def test_a_user_cannot_confirm_their_own_payment(env, trial_user):
    pid = trial_user.client.post('/api/payment', json={'method': 'binance',
                                                       'reference': 'TX' + uuid.uuid4().hex}).get_json()['payment_id']
    r = trial_user.client.post('/admin/api/payment', json={'payment_id': pid, 'action': 'confirm'})
    assert r.status_code == 403 and not accounts.has_paid(env.db, trial_user.id)
    assert env.app.test_client().post('/admin/api/payment',
                                      json={'payment_id': pid, 'action': 'confirm'}).status_code == 401


def test_a_user_cannot_approve_or_verify_themselves(env, outbox, connected_trial):
    u = connected_trial
    assert u.client.post('/admin/api/live', json={'user_id': u.id, 'action': 'approve'}).status_code == 403
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 403
    fresh = register(env)
    assert fresh.client.post('/admin/api/verify_email', json={'user_id': fresh.id}).status_code == 403
    assert accounts.email_verified(env.db, env.db.get_user(fresh.id)) is False


def test_user_actions_only_ever_affect_the_caller(env, outbox, connected_trial, monkeypatch):
    other = signup(env, outbox)
    c = connected_trial.client
    c.post(f'/api/live_request?user_id={other.id}', json={'user_id': other.id})
    c.post(f'/api/exchange_select?user_id={other.id}', json={'exchange': 'binance', 'user_id': other.id})
    c.post('/api/payment', json={'method': 'binance', 'reference': 'TX' + uuid.uuid4().hex,
                                 'user_id': other.id})
    assert accounts._access_row(env.db, other.id) is None
    assert accounts.selected_exchange(env.db, other.id) is None
    assert accounts.list_payments(env.db, other.id) == []
    assert accounts._access_row(env.db, connected_trial.id)['status'] == 'LIVE_REQUESTED'
    # and reads are scoped the same way
    body = other.client.get(f'/api/my_bot?user_id={connected_trial.id}').get_json()
    assert body['connected'] is False and body['exchange']['selected'] is None
    assert body['live']['status'] == 'NONE'


def test_one_users_approval_or_payment_does_not_carry_to_another(env, outbox, connected_trial, monkeypatch):
    other = signup(env, outbox)
    assert connect(env, other.client, monkeypatch)[0].status_code == 200
    admin_post(env, '/admin/api/live', user_id=connected_trial.id, action='approve')
    pay_and_confirm(env, connected_trial)
    assert other.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 403
    assert accounts.has_paid(env.db, other.id) is False
    page = other.client.get('/billing').get_data(as_text=True)
    assert 'id="paidBadge"' not in page and 'id="paymentPending"' not in page


def test_second_admin_cannot_manage_another_admin_or_the_owner(env, outbox):
    res = env.db.create_user(unique_email(), PASSWORD, 'Second Admin', role='admin', trial_days=0)
    second = signed_in(env, res['user_id'])
    third = env.db.create_user(unique_email(), PASSWORD, 'Third Admin', role='admin', trial_days=0)['user_id']
    for path, body in (('/admin/api/status', {'status': 'suspended'}), ('/admin/api/delete_user', {}),
                       ('/admin/api/reset_password', {})):
        assert second.post(path, json={'user_id': env.admin_id, **body}).status_code == 403, path
        assert second.post(path, json={'user_id': third, **body}).status_code == 403, path
    assert env.db.get_user(env.admin_id)['status'] == env.db.get_user(third)['status'] == 'active'
    u = signup(env, outbox)
    assert second.post('/admin/api/status', json={'user_id': u.id, 'status': 'suspended'}).get_json()['success']
    assert admin_post(env, '/admin/api/status', user_id=third, status='suspended').get_json()['success']


def test_owner_and_admin_can_never_suspend_or_delete_themselves(env):
    assert admin_post(env, '/admin/api/delete_user', user_id=env.admin_id).status_code == 403
    assert admin_post(env, '/admin/api/status', user_id=env.admin_id, status='suspended').status_code == 400
    res = env.db.create_user(unique_email(), PASSWORD, 'Other Admin', role='admin', trial_days=0)
    me = signed_in(env, res['user_id'])
    assert me.post('/admin/api/delete_user', json={'user_id': res['user_id']}).status_code == 403
    assert me.post('/admin/api/status', json={'user_id': res['user_id'], 'status': 'suspended'}).status_code == 400
    assert env.db.get_user(env.admin_id)['status'] == env.db.get_user(res['user_id'])['status'] == 'active'
    html = signed_in(env, env.admin_id).get('/admin').get_data(as_text=True)
    own = html.split(f'data-uid="{env.admin_id}"', 1)[1].split('data-uid="', 1)[0].split('</section>', 1)[0]
    assert 'delUser(' not in own and "'suspended'" not in own


# ==========================================================================
# 9. ADMIN: one central user-management area
# ==========================================================================
def test_admin_user_list_carries_every_management_field(env, connected_trial):
    u = connected_trial
    u.client.post('/api/live_request', json={})
    u.client.post('/api/payment', json={'method': 'usdt', 'network': 'plasma', 'reference': 'TX' + uuid.uuid4().hex})
    rows = signed_in(env, env.admin_id).get('/admin/api/users').get_json()['users']
    row = next(r for r in rows if r['id'] == u.id)
    assert row['email'] == u.email and row['status'] == 'active'
    assert row['plan'] == 'trial' and row['trial_active'] is True and row['trial_expires']
    assert row['email_verified'] is True
    assert row['payment_status'] == 'pending' and row['pending_payment']['network'] == 'plasma'
    assert row['paper_mode'] is True
    assert row['live_status'] == 'LIVE_REQUESTED' and row['live_allowed'] is False
    assert row['selected_exchange'] == 'binance' and row['exchange'] == 'binance'
    assert row['exchange_connected'] is True and row['exchange_verified'] is True
    assert row['exchange_fingerprint'] == accounts.key_fingerprint('binance', u.key)[:12]
    assert row['telegram_linked'] is False


def test_admin_page_is_one_place_with_every_control(env, connected_trial, outbox):
    u = connected_trial
    u.client.post('/api/live_request', json={})
    pid = u.client.post('/api/payment', json={'method': 'usdt', 'network': 'bnb',
                                              'reference': 'TXADMINPAGE01'}).get_json()['payment_id']
    unverified = register(env)
    assert trial_user_cannot_open_admin(env, u)
    html = signed_in(env, env.admin_id).get('/admin').get_data(as_text=True)
    assert 'USER MANAGEMENT' in html and 'id="livePending"' in html
    card = html.split(f'data-uid="{u.id}"', 1)[1].split('data-uid="', 1)[0]
    for needle in (u.email, 'Email:', 'Verified', 'Payment:', 'Pending', 'Trial:', 'Mode:', 'Paper',
                   'Live access:', 'Requested', 'Selected:', 'Exchange:', 'Binance', 'Telegram:', 'Bot:',
                   "'approve'", "'reject'", 'exDisconnect(', 'delUser(', 'auditFor(', 'trialAct(',
                   'Suspend', 'Reset PW', 'Mark paid +1 mo'):
        assert needle in card, needle
    other = html.split(f'data-uid="{unverified.id}"', 1)[1].split('data-uid="', 1)[0]
    assert 'Not verified' in other and 'verifyEmail(' in other
    payments = html.split('id="pendingPayments"', 1)[1].split('</section>', 1)[0]
    assert f'data-payment="{pid}"' in payments and 'TXADMINPAGE01' in payments
    assert 'USDT · BNB Chain' in payments and u.email in payments and "'confirm'" in payments


def trial_user_cannot_open_admin(env, u):
    return u.client.get('/admin').status_code == 302


def test_suspend_stops_the_bot_and_signs_the_user_out_then_restore(env, trial_user):
    u = trial_user
    env.db.update_user_settings(u.id, bot_enabled=True)
    assert admin_post(env, '/admin/api/status', user_id=u.id, status='suspended').get_json()['success']
    assert env.db.get_user_settings(u.id)['bot_enabled'] is False
    assert u.client.get('/api/me').status_code == 401
    assert env.db.verify_login(u.email, PASSWORD) == {'suspended': True}
    assert 'set_user_status' in actions(env, like=f'user={u.id} %')
    assert admin_post(env, '/admin/api/status', user_id=u.id, status='active').get_json()['success']
    assert signed_in(env, u.id).get('/api/me').status_code == 200
    assert env.db.active_subscription(u.id)['plan'] == 'trial'


def test_delete_is_a_soft_delete_that_keeps_trades_and_audit(env, connected_trial):
    u = connected_trial
    pay_and_confirm(env, u)
    tid = open_live_trade(env, u.id)
    r = admin_post(env, '/admin/api/delete_user', user_id=u.id)
    assert r.status_code == 409 and env.db.get_user(u.id)['status'] == 'active'
    close_trade(env, tid)

    users_before = len(env.db.list_users())
    assert admin_post(env, '/admin/api/delete_user', user_id=u.id).get_json()['success']
    assert env.db.get_user(u.id)['status'] == 'deleted' and len(env.db.list_users()) == users_before
    st = env.db.get_user_settings(u.id)
    assert not st['api_key_enc'] and not st['api_secret_enc'] and not st['bot_enabled']
    assert env.db.active_subscription(u.id) is None and not accounts.has_paid(env.db, u.id)
    assert accounts.active_credential(env.db, u.id) is None
    assert u.client.get('/api/me').status_code == 401
    assert env.db.verify_login(u.email, PASSWORD) == {'suspended': True}
    with env.db.engine.connect() as c:
        assert c.execute(text('SELECT COUNT(*) FROM trades WHERE id = :i'), {'i': tid}).scalar() == 1
        assert c.execute(text('SELECT COUNT(*) FROM audit_log WHERE user_id = :u'), {'u': u.id}).scalar() > 3
    assert 'admin_delete_user' in actions(env, like=f'user={u.id} %')
    roster = next(r for r in env.db.list_trading_roster() if r['id'] == u.id)
    assert roster['status'] != 'active' and not roster['bot_enabled'] and not roster['sub_active']


def test_a_deleted_account_can_be_restored(env, trial_user):
    u = trial_user
    admin_post(env, '/admin/api/delete_user', user_id=u.id)
    assert admin_post(env, '/admin/api/reset_password', user_id=u.id).status_code == 400
    assert admin_post(env, '/admin/api/status', user_id=u.id, status='active').get_json()['success']
    assert env.db.verify_login(u.email, PASSWORD)['id'] == u.id
    assert env.db.active_subscription(u.id) is None


def test_admin_password_reset_still_works_and_is_logged(env, trial_user):
    body = admin_post(env, '/admin/api/reset_password', user_id=trial_user.id).get_json()
    assert body['success'] and '/reset-password?token=' in body['link']
    assert 'admin_reset_password' in actions(env, like=f'user={trial_user.id} %')


def test_audit_history_is_complete_for_one_account_and_only_that_account(env, outbox, connected_trial):
    u = connected_trial
    other = signup(env, outbox)
    other.client.post('/api/exchange_select', json={'exchange': 'mexc'})
    other.client.post('/api/live_request', json={})
    u.client.post('/api/live_request', json={})
    admin_post(env, '/admin/api/live', user_id=u.id, action='approve', note='verified on WhatsApp')
    pay_and_confirm(env, u, 'usdt', 'bnb')

    entries = signed_in(env, env.admin_id).get(f'/admin/api/audit?user_id={u.id}').get_json()['entries']
    by_action = {e['action']: e for e in entries}
    for action in ('register', 'verification_email', 'email_verified', 'trial_started', 'connect_exchange',
                   'live_requested', 'live_approved', 'payment_submitted', 'payment_confirmed'):
        assert action in by_action, action
    approved = by_action['live_approved']
    assert approved['actor'] == 'admin@test.local' and approved['actor_id'] == env.admin_id
    assert approved['at'] and 'verified on WhatsApp' in approved['detail']
    assert by_action['payment_confirmed']['actor_id'] == env.admin_id
    assert all(f'user={other.id}' not in (e['detail'] or '') and e['actor_id'] != other.id for e in entries)


def test_audit_match_is_exact_on_the_user_id(env):
    env.db.log_action(env.admin_id, 'probe_action', f'user={env.alice_id}9 something')
    assert 'probe_action' not in [e['action'] for e in accounts.audit_for(env.db, env.alice_id, limit=500)]


def test_inline_scripts_on_the_changed_pages_are_valid_javascript(env, outbox, connected_trial, tmp_path):
    """A stray line break inside a string silently disables every button on a
    page; the route tests cannot see that, so the scripts are parsed here."""
    import shutil
    import subprocess
    node = shutil.which('node')
    if not node:
        pytest.skip('node is not installed')
    connected_trial.client.post('/api/payment', json={'method': 'binance', 'reference': 'TX' + uuid.uuid4().hex})
    pages = {'admin': signed_in(env, env.admin_id).get('/admin'),
             'mybot': connected_trial.client.get('/mybot'),
             'billing': signup(env, outbox).client.get('/billing')}
    for name, resp in pages.items():
        html = resp.get_data(as_text=True)
        scripts = re.findall(r'<script(?![^>]*src=)[^>]*>(.*?)</script>', html, flags=re.S)
        assert scripts, name
        for i, body in enumerate(scripts):
            f = tmp_path / f'{name}_{i}.js'
            f.write_text(body, encoding='utf-8')
            out = subprocess.run([node, '--check', str(f)], capture_output=True, text=True)
            assert out.returncode == 0, f'{name} script {i}: {out.stderr[:400]}'


# ==========================================================================
# 10. SECRETS never leave
# ==========================================================================
def test_api_secrets_never_appear_in_any_response_log_or_record(env, connected_trial, monkeypatch, caplog):
    u = connected_trial
    st = env.db.get_user_settings(u.id)
    forbidden = [u.key, u.secret, st['api_key_enc'], st['api_secret_enc']]
    monkeypatch.setattr(env.mod, '_user_exchange', lambda uid: None)
    admin = signed_in(env, env.admin_id)

    with caplog.at_level('DEBUG'):
        u.client.post('/api/live_request', json={})
        refused, _, _ = connect(env, u.client, monkeypatch, key=u.key, secret=u.secret)
        bodies = [
            refused.get_data(as_text=True),
            u.client.get('/api/my_bot').get_data(as_text=True),
            u.client.get('/api/me').get_data(as_text=True),
            u.client.get('/api/live_request').get_data(as_text=True),
            u.client.get('/mybot').get_data(as_text=True),
            u.client.get('/settings').get_data(as_text=True),
            u.client.get('/billing').get_data(as_text=True),
            admin.get('/admin').get_data(as_text=True),
            admin.get('/admin/api/users').get_data(as_text=True),
            admin.get(f'/admin/api/exchange?user_id={u.id}').get_data(as_text=True),
            admin.get(f'/admin/api/audit?user_id={u.id}').get_data(as_text=True),
        ]
        admin.post('/admin/api/exchange', json={'user_id': u.id, 'action': 'disconnect'})
    for value in forbidden:
        for body in bodies:
            assert value not in body
        assert value not in caplog.text
    with env.db.engine.connect() as c:
        audit = ' '.join(str(r[0]) for r in c.execute(text('SELECT detail FROM audit_log')))
        state = ' '.join(f'{r[0]}={r[1]}' for r in c.execute(text('SELECT key, value FROM bot_state')))
    for value in (u.key, u.secret):
        assert value not in audit and value not in state
    row = next(r for r in json.loads(bodies[8])['users'] if r['id'] == u.id)
    assert not [k for k in row if 'enc' in k or 'secret' in k or 'password' in k or k == 'api_key']


def test_fingerprint_is_not_reversible_to_the_key():
    fp = accounts.key_fingerprint('binance', 'ABCDEF1234567890')
    assert len(fp) == 64 and 'ABCDEF' not in fp and '1234567890' not in fp
    assert fp != accounts.key_fingerprint('binance', 'ABCDEF1234567891')
    assert fp != accounts.key_fingerprint('mexc', 'ABCDEF1234567890')


def test_the_whatsapp_number_is_configuration_not_a_credential():
    """It is shown to every user by design; no secret is derived from it and
    nothing else in the contact payload is sensitive."""
    c = accounts.admin_contact('binance', 'user@example.test')
    assert set(c) == {'exchange', 'label', 'number', 'url'}


# ==========================================================================
# 11. BRAND
# ==========================================================================
def test_public_pages_carry_the_brand_and_tagline(env):
    for path in ('/login', '/register'):
        html = env.app.test_client().get(path).get_data(as_text=True)
        assert 'VIZHI EDGE' in html and 'Smarter Moves, Sharper Results' in html, path
        assert 'signaldeck' not in html.lower(), path
    assert '14-day free trial' in env.app.test_client().get('/register').get_data(as_text=True)


def test_signed_in_and_verification_pages_carry_the_brand(env, outbox, trial_user):
    for path in ('/', '/mybot', '/billing', '/settings'):
        html = trial_user.client.get(path).get_data(as_text=True)
        assert 'VIZHI EDGE' in html and 'Smarter Moves, Sharper Results' in html, path
        assert 'signaldeck' not in html.lower(), path
    fresh = register(env)
    page = fresh.client.get('/verify-email').get_data(as_text=True)
    assert 'VIZHI EDGE' in page and 'signaldeck' not in page.lower()
    mail = [m for m in outbox if m['to'] == fresh.email][-1]
    assert 'VIZHI EDGE' in mail['subject'] and 'Smarter Moves, Sharper Results' in mail['body']


def test_no_old_brand_or_stale_trial_length_in_user_facing_files():
    files = list(TEMPLATES.glob('*.html')) + list((ROOT / 'dashboard/static/js').glob('*.js')) \
        + [ROOT / 'dashboard/static/manifest.json']
    for f in files:
        t = f.read_text(encoding='utf-8')
        assert 'signaldeck' not in t.lower() and 'Signal Deck' not in t, f.name
        assert '7-day' not in t, f.name
    assert 'Smarter Moves, Sharper Results' in (ROOT / 'dashboard/static/manifest.json').read_text(encoding='utf-8')


def test_internal_identifiers_were_not_renamed():
    assert 'proc_name = "signaldeck-web"' in (ROOT / 'gunicorn.conf.py').read_text(encoding='utf-8')
    assert '"name": "signaldeck-ui"' in (ROOT / 'package.json').read_text(encoding='utf-8')


# ==========================================================================
# 12. NO schema change, and existing users keep working
# ==========================================================================
def test_the_account_system_adds_no_table_and_no_column(env):
    insp = inspect(env.db.engine)
    assert set(insp.get_table_names()) == set(Base.metadata.tables)
    assert set(Base.metadata.tables) == {
        'users', 'subscriptions', 'user_settings', 'trades', 'bot_state', 'coupons',
        'coupon_redemptions', 'audit_log', 'daily_stats', 'shadow_signals', 'signal_events'}
    src = (ROOT / 'dashboard' / 'accounts.py').read_text(encoding='utf-8')
    for banned in ('__tablename__', 'create_all', 'ALTER TABLE', 'CREATE TABLE', 'Column('):
        assert banned not in src, banned
    # and the models file itself is untouched by this work
    assert [c.name for c in Base.metadata.tables['bot_state'].columns] == ['key', 'value']


def test_every_key_fits_the_existing_bot_state_columns(env, connected_trial):
    connected_trial.client.post('/api/live_request', json={})
    admin_post(env, '/admin/api/live', user_id=connected_trial.id, action='approve', note='n' * 400)
    with env.db.engine.connect() as c:
        rows = c.execute(text('SELECT key, value FROM bot_state')).fetchall()
    assert max(len(k) for k, _ in rows) <= 64 and max(len(v) for _, v in rows) <= 255
    assert len(accounts._key_slot('f' * 64)) <= 64 and len(accounts._trial_key('a@b.c')) <= 64


@pytest.fixture
def legacy(env, tmp_path, monkeypatch):
    """A database as it looked BEFORE this release: users made the old way,
    one already trading Live on Binance, one paying."""
    from database.db_handler import DBHandler
    from core.config_writer import ConfigWriter
    db = DBHandler(f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}")
    cw = ConfigWriter()
    ns = type('Legacy', (), {})()
    ns.db = db
    ns.owner = db.create_user('owner@legacy.local', PASSWORD, 'Owner', role='admin', trial_days=0)['user_id']
    ns.live = db.create_user('legacy.live@gmail.com', PASSWORD, 'Live')['user_id']
    ns.paper = db.create_user('legacy-paper@legacy.local', PASSWORD, 'Paper')['user_id']
    ns.payer = db.create_user('legacy-paid@legacy.local', PASSWORD, 'Payer', trial_days=0)['user_id']
    ns.lapsed = db.create_user('legacy-lapsed@legacy.local', PASSWORD, 'Lapsed', trial_days=0)['user_id']
    db.grant_subscription(ns.payer, 'monthly', 30, 20.0)
    db.update_user_settings(ns.live, paper_mode=False, api_verified=True, bot_enabled=True,
                            api_key_enc=cw.encrypt_secret('LEGACYKEY-LIVE'),
                            api_secret_enc=cw.encrypt_secret('LEGACYSECRET-LIVE'))
    monkeypatch.setattr(env.mod, 'db_instance', db)
    monkeypatch.setenv('ADMIN_EMAIL', 'owner@legacy.local')
    ns.client = lambda uid: signed_in(env, uid, db)
    ns.rollout = lambda: accounts.ensure_schema(db, decrypt=cw.decrypt_secret)
    yield ns
    db.engine.dispose()


def test_rollout_keeps_every_existing_user_and_adds_no_table(legacy):
    tables = set(inspect(legacy.db.engine).get_table_names())
    before = {u['id']: (u['email'], u['status'], u['plan'], u['paper_mode'], u['bot_enabled'],
                        u['api_connected']) for u in legacy.db.list_users()}
    assert legacy.rollout() is True
    after = {u['id']: (u['email'], u['status'], u['plan'], u['paper_mode'], u['bot_enabled'],
                       u['api_connected']) for u in legacy.db.list_users()}
    assert after == before and len(after) == 5
    assert set(inspect(legacy.db.engine).get_table_names()) == tables


def test_existing_users_are_not_asked_to_verify_their_email(legacy):
    legacy.rollout()
    time.sleep(0.01)
    for uid in (legacy.live, legacy.paper, legacy.payer, legacy.lapsed, legacy.owner):
        assert accounts.email_verified(legacy.db, legacy.db.get_user(uid)) is True, uid
    r = legacy.client(legacy.lapsed).get('/billing')          # no plan at all, still not gated
    assert r.status_code == 200 and 'No active subscription' in r.get_data(as_text=True)


def test_existing_live_user_is_grandfathered_on_the_engine_exchange(legacy):
    legacy.rollout()
    row = accounts._access_row(legacy.db, legacy.live)
    assert row['status'] == 'APPROVED' and 'Grandfathered' in row['note']
    cred = accounts.active_credential(legacy.db, legacy.live)
    assert cred['exchange'] == 'binance'
    assert cred['fingerprint'] == accounts.key_fingerprint('binance', 'LEGACYKEY-LIVE')
    assert accounts.selected_exchange(legacy.db, legacy.live) == 'binance'
    c = legacy.client(legacy.live)
    assert c.post('/api/my_bot', json={'action': 'stop'}).get_json()['success']
    assert c.post('/api/my_bot', json={'action': 'start'}).get_json()['success']       # still Live
    assert legacy.db.get_user_settings(legacy.live)['paper_mode'] is False
    with legacy.db.engine.connect() as conn:
        dump = ' '.join(f'{r[0]}={r[1]}' for r in conn.execute(text('SELECT key, value FROM bot_state')))
        assert conn.execute(text("SELECT COUNT(*) FROM audit_log WHERE action = 'live_grandfathered' "
                                 "AND detail = :d"), {'d': f'user={legacy.live}'}).scalar() == 1
    assert 'LEGACYKEY' not in dump and 'LEGACYSECRET' not in dump


def test_existing_paper_trial_user_keeps_paper_and_needs_approval_for_live(legacy):
    legacy.rollout()
    c = legacy.client(legacy.paper)
    assert c.get('/').status_code == 200
    assert c.post('/api/my_bot', json={'action': 'start'}).get_json()['success']
    assert accounts._access_row(legacy.db, legacy.paper) is None
    assert c.get('/api/my_bot').get_json()['live']['allowed'] is False


def test_existing_paid_user_and_owner_are_live_capable(legacy):
    legacy.rollout()
    assert accounts.live_state(legacy.db, legacy.db.get_user(legacy.payer))['reason'] == 'paid'
    assert accounts.live_state(legacy.db, legacy.db.get_user(legacy.owner))['reason'] == 'admin'
    assert legacy.client(legacy.owner).get('/admin').status_code == 200


def test_existing_customers_cannot_take_a_second_trial_after_rollout(env, legacy, outbox):
    legacy.rollout()
    time.sleep(0.01)
    c = env.app.test_client()
    c.post('/register', headers={'CF-Connecting-IP': unique_ip()},
           data={'email': 'legacylive+two@gmail.com', 'password': PASSWORD,
                 'accept_terms': '1', 'accept_risk': '1'})
    uid = legacy.db.verify_login('legacylive+two@gmail.com', PASSWORD)['id']
    assert accounts.email_verified(legacy.db, legacy.db.get_user(uid)) is False   # new sign-ups DO verify
    c.get(verify_path(outbox, 'legacylive+two@gmail.com'))
    assert legacy.db.active_subscription(uid) is None


def test_rollout_runs_once_and_is_idempotent(legacy):
    legacy.rollout()

    def snapshot():
        with legacy.db.engine.connect() as c:
            return [c.execute(text(f'SELECT COUNT(*) FROM {t}')).scalar()
                    for t in ('users', 'subscriptions', 'user_settings', 'bot_state', 'audit_log')]
    first = snapshot()
    legacy.db.update_user_settings(legacy.paper, paper_mode=False)
    assert legacy.rollout() is True and legacy.rollout() is True
    assert snapshot() == first
    assert accounts._access_row(legacy.db, legacy.paper) is None     # never grandfathered later


def test_rollout_failure_never_raises_into_the_engine(legacy, monkeypatch):
    monkeypatch.setattr(accounts, '_backfill', lambda db, decrypt: 1 / 0)
    assert accounts.ensure_schema(legacy.db) is False


def test_no_user_row_is_ever_hard_deleted(env):
    src = (ROOT / 'dashboard' / 'accounts.py').read_text(encoding='utf-8')
    assert '.delete(' not in src and 'DELETE FROM' not in src.upper()
    s = env.db.get_session()
    try:
        assert s.query(User).filter_by(id=env.alice_id).count() == 1
    finally:
        env.db.Session.remove()
