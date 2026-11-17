"""Public-launch Day 2 regressions (dashboard only - no engine code involved):

  B6  security headers (CSP incl. frame-ancestors, HSTS on HTTPS, nosniff,
      X-Frame-Options), the public /static allowlist, and raw exception text
      never reaching a user (it goes to the server log with a reference).
  B8  public Terms / Privacy / Risk pages, server-enforced acknowledgement at
      registration (recorded in the audit log), the AI Analyst disclosure,
      and self-service password recovery via the linked Telegram chat.
  B9  plain-language rejection reasons, raw codes for admins only, and the
      live margin-cap status behind the dashboard banner.

Every test makes its own users, so it neither depends on nor disturbs the
shared fixtures in the other modules.
"""
import logging
import pathlib
import re
import types
import uuid
from urllib.parse import urlparse

import ccxt
import pytest
from sqlalchemy import text

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / 'dashboard' / 'templates'
JS = ROOT / 'dashboard' / 'static' / 'js'


# --------------------------------------------------------------- helpers
def new_user(env, trial_days=7, **settings):
    email = f'd2{uuid.uuid4().hex[:10]}@test.local'
    res = env.db.create_user(email, 'password-x1', 'Day Two', trial_days=trial_days)
    assert res['ok'], res
    uid = res['user_id']
    env.db.update_user_settings(uid, paper_mode=False, **settings)
    return uid


def email_of(env, uid):
    return env.db.get_user(uid)['email']


def set_user(env, uid, **cols):
    from database.models import User
    s = env.db.get_session()
    try:
        u = s.query(User).filter_by(id=uid).first()
        for k, v in cols.items():
            setattr(u, k, v)
        s.commit()
    finally:
        env.db.Session.remove()


def audit(env, uid):
    with env.db.engine.connect() as c:
        return [(r[0], r[1]) for r in c.execute(text(
            'SELECT action, detail FROM audit_log WHERE user_id = :u ORDER BY id'), {'u': uid})]


def signal(env, uid, symbol, status='REJECTED', reason=None):
    evt = env.db.log_signal_event({'user_id': uid, 'symbol': symbol, 'side': 'LONG',
                                   'strategy': 'supply_demand', 'entry_price': 1.0,
                                   'stop_loss': 0.9, 'take_profit': 1.2, 'signal_status': 'DETECTED'})
    env.db.update_signal_event(evt['id'], status, rejection_reason=reason)
    return evt['id']


class FakeExchange:
    """Stands in for a user's ExchangeHandler: `.exchange` is the ccxt client."""
    def __init__(self, info=None, error=None):
        self.info, self.error = info, error
        self.exchange = self

    def fetch_balance(self):
        if self.error:
            raise self.error
        return {'info': self.info}

    def get_actual_wallet_balance(self):
        if self.error:
            raise self.error
        return float(self.info['totalWalletBalance'])

    def get_actual_balance(self):
        return float(self.info['availableBalance'])

    public_only = False

    def get_margin_snapshot(self, **kw):
        from core.exchange_handler import ExchangeHandler
        return ExchangeHandler.get_margin_snapshot(self, **kw)


def balance(wallet, available, pos, orders):
    return {'totalWalletBalance': str(wallet), 'availableBalance': str(available),
            'totalPositionInitialMargin': str(pos), 'totalOpenOrderInitialMargin': str(orders)}


SECRET = 'SECRETDETAIL-request-ip-203.0.113.9'


# ================================================================ B6 headers
@pytest.mark.parametrize('path', ['/login', '/terms', '/api/ticker', '/api/status'])
def test_security_headers_on_every_response(env, path):
    resp = env.app.test_client().get(path)           # unauthenticated, incl. a 401
    h = resp.headers
    csp = h.get('Content-Security-Policy', '')
    assert "frame-ancestors 'none'" in csp
    assert "default-src 'self'" in csp and "object-src 'none'" in csp
    assert h.get('X-Frame-Options') == 'DENY'
    assert h.get('X-Content-Type-Options') == 'nosniff'
    assert h.get('Referrer-Policy') == 'same-origin'
    assert 'Strict-Transport-Security' not in h      # plain HTTP in tests: no HSTS


def test_security_headers_on_authenticated_pages(env, client_for):
    for path in ('/', '/billing', '/api/my_bot'):
        h = client_for(new_user(env)).get(path).headers
        assert "frame-ancestors 'none'" in h.get('Content-Security-Policy', ''), path
        assert h.get('X-Content-Type-Options') == 'nosniff', path


def test_hsts_when_served_over_https(env, client_for, monkeypatch):
    c = env.app.test_client()
    assert c.get('/login', headers={'X-Forwarded-Proto': 'https'}).headers.get(
        'Strict-Transport-Security') == 'max-age=31536000'
    monkeypatch.setitem(env.app.config, 'SESSION_COOKIE_SECURE', True)      # production setting
    assert c.get('/login').headers.get('Strict-Transport-Security') == 'max-age=31536000'


def test_csp_report_only_switch(env, monkeypatch):
    monkeypatch.setenv('CSP_REPORT_ONLY', '1')
    h = env.app.test_client().get('/login').headers
    assert 'Content-Security-Policy' not in h
    assert "frame-ancestors 'none'" in h.get('Content-Security-Policy-Report-Only', '')


def test_csp_allows_every_external_origin_the_pages_load():
    from dashboard.security import CSP
    found = set()
    for f in list(TEMPLATES.glob('*.html')) + list(JS.glob('*.js')):
        src = f.read_text(encoding='utf-8')
        for url in re.findall(r'''(?:src|href)\s*=\s*["'](https://[^"']+)["']''', src):
            found.add(urlparse(url).netloc)
        for url in re.findall(r'''\.src\s*=\s*['"](https://[^'"]+)['"]''', src):
            found.add(urlparse(url).netloc)
    # og:url text and the one-tap Telegram link: pages the user follows, not loads
    loaded = {h for h in found if h not in ('vizhi.me', 't.me')}
    assert loaded, 'no external origins found - the scan is broken'
    for host in loaded:
        if host == 'fonts.gstatic.com':
            assert 'font-src' in CSP and host in CSP
        else:
            assert host in CSP, host


# ======================================================= B6 static allowlist
def test_static_allowlist(env, tmp_path, monkeypatch):
    (tmp_path / 'js').mkdir()
    for name in ('style-tw.css', 'script.js', 'style.css', 'js/dashboard.js', 'js/old.js'):
        (tmp_path / name).write_text('x')
    monkeypatch.setattr(env.app, 'static_folder', str(tmp_path))
    c = env.app.test_client()
    assert c.get('/static/style-tw.css').status_code == 200
    assert c.get('/static/js/dashboard.js').status_code == 200
    for legacy in ('/static/script.js', '/static/style.css', '/static/js/old.js'):
        assert c.get(legacy).status_code == 404, legacy


def test_static_allowlist_covers_every_file_the_app_references():
    from dashboard.security import static_allowed
    refs = set()
    for f in TEMPLATES.glob('*.html'):
        refs |= set(re.findall(r"filename=['\"]([^'\"]+)['\"]", f.read_text(encoding='utf-8')))
    assert refs and all(static_allowed(r) for r in refs), [r for r in refs if not static_allowed(r)]
    shipped = [p.relative_to(ROOT / 'dashboard' / 'static').as_posix()
               for p in (ROOT / 'dashboard' / 'static').rglob('*') if p.is_file()]
    assert all(static_allowed(s) for s in shipped), [s for s in shipped if not static_allowed(s)]
    for bad in ('../app.py', 'js/../../app.py', 'brand/evil.js', 'script.js'):
        assert not static_allowed(bad), bad


# ================================================ B6 raw exception text hidden
def test_balance_errors_are_plain_and_logged(env, client_for, monkeypatch, caplog):
    uid = new_user(env, api_key_enc='enc-k', api_secret_enc='enc-s')     # 'connected'
    err = ccxt.AuthenticationError(f'binance {{"code":-2015,"msg":"Invalid API-key"}} {SECRET}')
    monkeypatch.setattr(env.mod, '_user_exchange', lambda u: FakeExchange(error=err))
    c = client_for(uid)
    with caplog.at_level(logging.WARNING):
        wb = c.get('/api/wallet_balance').get_json()
        mb = c.get('/api/my_bot').get_json()
    for msg in (wb['error'], mb['balance_error']):
        assert 'rejected the API key' in msg
        assert SECRET not in msg and '-2015' not in msg and '203.0.113.9' not in msg
        ref = re.search(r'\(ref ([0-9a-f]{6})\)', msg).group(1)
        assert any(ref in r.getMessage() and SECRET in r.getMessage() for r in caplog.records)


def test_connect_exchange_error_is_plain(env, client_for, monkeypatch):
    uid = new_user(env)

    class Boom:
        def __init__(self, cfg):
            pass

        def fetch_balance(self):
            raise ccxt.ExchangeError(f'binance {{"code":-1022,"msg":"Signature for this request"}} {SECRET}')
    monkeypatch.setattr(env.mod, 'ccxt', types.SimpleNamespace(binance=Boom))
    r = client_for(uid).post('/api/connect_exchange', json={'exchange': 'binance', 'api_key': f'k{uid}' + 'k' * 20, 'api_secret': 's' * 20})
    body = r.get_json()
    assert r.status_code == 400 and body['success'] is False
    assert SECRET not in body['error'] and '-1022' not in body['error']
    assert 'returned an error' in body['error'] and '(ref ' in body['error']


@pytest.mark.parametrize('exc, phrase', [
    (ccxt.PermissionDenied('x'), 'refused this request'),
    (ccxt.AccountSuspended('x'), 'restricted'),
    (ccxt.InsufficientFunds('x'), 'insufficient funds'),
    (ccxt.RateLimitExceeded('x'), 'limiting requests'),
    (ccxt.RequestTimeout('x'), 'could not be reached'),
    (RuntimeError('GET /fapi/v2/balance timed out'), 'could not be reached'),
    (ValueError('mysql://user:pw@db/x'), 'Something went wrong'),
])
def test_public_error_mapping_never_echoes_the_exception(exc, phrase):
    from dashboard.security import public_error
    msg = public_error(exc, context='t', uid=1)
    assert phrase in msg and str(exc) not in msg


def test_admin_diagnostics_stay_admin_only(env, client_for):
    uid = new_user(env)
    for path in ('/api/error_log', '/api/safety_status', '/api/price_check?pair=BTC/USDT'):
        assert client_for(uid).get(path).status_code == 403, path


# ================================================================ B8 legal
@pytest.mark.parametrize('path, title', [('/terms', 'Terms of Service'),
                                         ('/privacy', 'Privacy Policy'),
                                         ('/risk', 'Risk Disclosure')])
def test_legal_pages_are_public(env, path, title):
    resp = env.app.test_client().get(path)
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert title in html and env.mod.LEGAL_VERSION in html


def test_nothing_is_sent_to_an_ai_service(env):
    """The Gemini analyst was removed: no module, no package, no route, and
    the Privacy Policy no longer lists Google as a recipient."""
    html = env.app.test_client().get('/privacy').get_data(as_text=True)
    assert 'Gemini' not in html and 'AI Analyst' not in html
    assert not (ROOT / 'core' / 'ai_analyst.py').exists()
    assert 'genai' not in (ROOT / 'requirements.txt').read_text(encoding='utf-8')
    rules = {r.rule for r in env.app.url_map.iter_rules()}
    assert not any('gemini' in r for r in rules)


def test_register_page_requires_both_acknowledgements(env):
    html = env.app.test_client().get('/register').get_data(as_text=True)
    assert 'name="accept_terms"' in html and 'name="accept_risk"' in html
    assert html.count('required>') >= 2
    for link in ('/terms', '/privacy', '/risk'):
        assert f'href="{link}"' in html, link


@pytest.mark.parametrize('form', [{}, {'accept_terms': '1'}, {'accept_risk': '1'},
                                  {'accept_terms': 'on', 'accept_risk': 'on'}])
def test_registration_without_acknowledgement_is_refused(env, form):
    email = f'nolegal{uuid.uuid4().hex[:8]}@test.local'
    resp = env.app.test_client().post('/register', data={'email': email, 'password': 'password-123',
                                                         'name': 'X', **form})
    assert resp.status_code == 400
    assert 'Risk Disclosure' in resp.get_data(as_text=True)
    assert env.db.verify_login(email, 'password-123') is None     # no account created


def test_registration_records_the_acknowledgement(env):
    email = f'legal{uuid.uuid4().hex[:8]}@test.local'
    resp = env.app.test_client().post('/register', data={
        'email': email, 'password': 'password-123', 'name': 'Y',
        'accept_terms': '1', 'accept_risk': '1'})
    # straight to the welcome screen; the verification email is sent alongside
    assert resp.status_code == 302 and '/welcome' in resp.headers['Location']
    uid = env.db.verify_login(email, 'password-123')['id']
    assert ('accept_legal', f'terms+privacy+risk v{env.mod.LEGAL_VERSION} (registration)') in audit(env, uid)
    assert env.db.get_meta(f'legal_accepted:{uid}') == env.mod.LEGAL_VERSION     # no re-prompt later


def test_login_page_has_no_fake_security_ui(env):
    html = env.app.test_client().get('/login').get_data(as_text=True)
    for fake in ('Passkey', 'Biometrics', '0.8ms', 'Engine Online', 'SYS v2', 'TLS 1.3'):
        assert fake not in html, fake
    assert 'href="/forgot-password"' in html
    for link in ('/terms', '/privacy', '/risk'):
        assert f'href="{link}"' in html, link


# ======================================================= B8 account recovery
class FakeNotifier:
    def __init__(self):
        self.sent = []

    def send_message(self, msg, chat_id=None, **kw):
        self.sent.append((chat_id, msg))


def _forgot(env, email, ip):
    return env.app.test_client().post('/forgot-password', data={'email': email},
                                      headers={'X-Real-IP': ip})


def test_forgot_password_sends_a_working_link_to_the_linked_telegram(env, monkeypatch):
    uid = new_user(env)
    set_user(env, uid, telegram_chat_id='7001')
    fake = FakeNotifier()
    monkeypatch.setattr(env.mod, 'notifier_instance', fake)
    resp = _forgot(env, email_of(env, uid), '198.51.100.1')
    assert resp.status_code == 200 and env.mod.RESET_SENT_MESSAGE in resp.get_data(as_text=True)
    assert len(fake.sent) == 1 and fake.sent[0][0] == '7001'
    token = re.search(r'/reset-password\?token=([\w-]+)', fake.sent[0][1]).group(1)

    c = env.app.test_client()
    assert c.get(f'/reset-password?token={token}').status_code == 200
    r = c.post(f'/reset-password?token={token}', data={'password': 'brand-new-pass-1'})
    assert r.status_code == 302
    assert env.db.verify_login(email_of(env, uid), 'brand-new-pass-1')['id'] == uid
    assert c.get(f'/reset-password?token={token}').status_code == 400        # single use
    assert any(a == 'forgot_password_telegram' for a, _ in audit(env, uid))


def test_forgot_password_does_not_reveal_who_has_an_account(env, monkeypatch):
    fake = FakeNotifier()
    monkeypatch.setattr(env.mod, 'notifier_instance', fake)
    no_tg = new_user(env)
    suspended = new_user(env)
    set_user(env, suspended, telegram_chat_id='7002', status='suspended')
    pages = [_forgot(env, e, f'198.51.100.{i + 10}') for i, e in enumerate(
        ['nobody-' + uuid.uuid4().hex[:6] + '@test.local', email_of(env, no_tg), email_of(env, suspended)])]
    bodies = {p.get_data(as_text=True).replace(p.headers.get('X-Request-Id', ''), '') for p in pages}
    assert all(p.status_code == 200 for p in pages)
    assert len(bodies) == 1                           # identical reply in every case
    assert fake.sent == []                            # nothing sent: no account / no Telegram / suspended


def test_forgot_password_is_throttled_and_never_blocks_login(env, monkeypatch, client_for):
    uid = new_user(env)
    set_user(env, uid, telegram_chat_id='7003')
    fake = FakeNotifier()
    monkeypatch.setattr(env.mod, 'notifier_instance', fake)
    email = email_of(env, uid)
    for i in range(6):
        assert _forgot(env, email, f'198.51.100.{50 + i}').status_code == 200
    assert len(fake.sent) == 3                        # per-email budget
    from dashboard.auth import login_blocked
    assert login_blocked(email, '198.51.100.50') == 0
    r = env.app.test_client().post('/login', data={'email': email, 'password': 'password-x1'})
    assert r.status_code == 302


def test_reset_link_cannot_be_used_for_another_account(env, monkeypatch):
    a, b = new_user(env), new_user(env)
    set_user(env, a, telegram_chat_id='7004')
    fake = FakeNotifier()
    monkeypatch.setattr(env.mod, 'notifier_instance', fake)
    _forgot(env, email_of(env, a), '198.51.100.90')
    token = re.search(r'token=([\w-]+)', fake.sent[0][1]).group(1)
    env.app.test_client().post(f'/reset-password?token={token}', data={'password': 'only-for-a-123'})
    assert env.db.verify_login(email_of(env, b), 'only-for-a-123') is None
    assert env.db.verify_login(email_of(env, b), 'password-x1')['id'] == b


# =========================================================== B9 reasons
@pytest.mark.parametrize('raw, expected', [
    ('MARGIN_PER_TRADE_CAP (needs $2.58)', 'would need $2.58 of margin'),
    ('MARGIN_CAP (needs $3.10)', 'total margin limit is reached'),
    ('INSUFFICIENT_AVAILABLE_MARGIN (needs $1.00)', 'not enough free margin'),
    ('MARGIN_SNAPSHOT_UNAVAILABLE', 'could not read your margin'),
    ('MAX_OPEN (5)', 'open trades (5)'),
    ('MIN_NOTIONAL (5.0)', 'minimum order size'),
    ('EXCHANGE_REJECTED: binance {"code":-2019,"msg":"Margin is insufficient."}', 'Binance rejected the order'),
    ('SOMETHING_NEW_42', "Skipped by the bot's safety and risk rules."),
])
def test_reason_codes_become_plain_language(raw, expected):
    from dashboard.reasons import plain_reason
    out = plain_reason(raw)
    assert expected in out
    assert not re.search(r'\b[A-Z]{2,}_[A-Z_]+\b', out), out     # no raw code in the sentence
    assert '-2019' not in out


def test_every_engine_rejection_code_has_a_sentence():
    from dashboard.reasons import REASONS
    codes = set()
    for f in (ROOT / 'core').glob('supply_demand*.py'):
        src = f.read_text(encoding='utf-8')
        codes |= set(re.findall(r"rejection_reason=f?['\"]([A-Z][A-Z_]+)", src))
        codes |= set(re.findall(r"margin_reason = '([A-Z][A-Z_]+)'", src))
    assert codes, 'scan found no codes'
    assert not codes - set(REASONS), sorted(codes - set(REASONS))


def test_signals_are_plain_for_subscribers_and_raw_for_admins(env, client_for):
    me, other = new_user(env), new_user(env)
    signal(env, me, 'D2MARG/USDT', reason='MARGIN_PER_TRADE_CAP (needs $2.58)')
    signal(env, me, 'D2EXCH/USDT', reason=f'EXCHANGE_REJECTED: binance -2019 {SECRET}')
    signal(env, other, 'D2OTHER/USDT', reason='MARGIN_CAP (needs $1.00)')

    rows = {s['symbol']: s for s in client_for(me).get('/api/signals').get_json()['signals']}
    assert 'D2OTHER/USDT' not in rows                         # cross-user isolation
    for s in rows.values():
        assert 'rejection_reason' not in s and not any(k.startswith('shadow_') for k in s)
    assert 'would need $2.58 of margin' in rows['D2MARG/USDT']['rejection_text']
    assert SECRET not in str(rows) and '-2019' not in str(rows)

    admin_rows = {s['symbol']: s for s in client_for(env.admin_id).get(
        f'/api/signals?user_id={me}').get_json()['signals']}
    assert admin_rows['D2MARG/USDT']['rejection_reason'] == 'MARGIN_PER_TRADE_CAP (needs $2.58)'
    assert 'rejection_text' in admin_rows['D2MARG/USDT']


def test_dashboard_js_shows_plain_reasons_only():
    src = (JS / 'dashboard.js').read_text(encoding='utf-8')
    assert 'esc(s.rejection_reason) + \'</span>\'' not in src
    assert src.count('esc(s.rejection_reason)') == 1          # only as the admin tooltip
    assert "VE.api.get('/api/margin_status')" in src and 'New entries paused' in src


# ======================================================== B9 margin status
def _status(client_for, uid):
    r = client_for(uid).get('/api/margin_status')
    assert r.status_code == 200
    return r.get_json()


def test_margin_status_requires_login(env):
    assert env.app.test_client().get('/api/margin_status').status_code in (302, 401)


def test_margin_status_paused_by_the_total_cap(env, client_for, monkeypatch):
    uid = new_user(env)
    monkeypatch.setattr(env.mod, '_user_exchange',
                        lambda u: FakeExchange(info=balance(18.30, 0.78, 14.15, 3.31)))
    d = _status(client_for, uid)
    assert d['applies'] and d['entries_paused'] and d['reason_code'] == 'MARGIN_CAP'
    assert d['limits'] == {'max_margin_utilization_pct': 50.0, 'max_margin_per_trade_pct': 10.0,
                           'margin_reserve_pct': 5.0}
    assert d['snapshot']['used'] == pytest.approx(17.46) and d['snapshot']['used_pct'] == pytest.approx(95.4)
    assert '95%' in d['reason_text'] and '50%' in d['reason_text']


def test_margin_status_paused_by_free_margin(env, client_for, monkeypatch):
    uid = new_user(env)
    monkeypatch.setattr(env.mod, '_user_exchange',
                        lambda u: FakeExchange(info=balance(100, 4.0, 20, 5)))      # 25% used, 4 < 5 reserve
    d = _status(client_for, uid)
    assert d['entries_paused'] and d['reason_code'] == 'INSUFFICIENT_AVAILABLE_MARGIN'


def test_margin_status_not_paused_when_within_budget(env, client_for, monkeypatch):
    uid = new_user(env)
    monkeypatch.setattr(env.mod, '_user_exchange',
                        lambda u: FakeExchange(info=balance(100, 80, 10, 5)))
    d = _status(client_for, uid)
    assert d['applies'] and not d['entries_paused'] and d['reason_code'] is None


def test_margin_status_follows_configured_limits(env, client_for, monkeypatch):
    uid = new_user(env)
    monkeypatch.setattr(env.mod, '_user_exchange',
                        lambda u: FakeExchange(info=balance(100, 80, 10, 5)))      # 15% used
    monkeypatch.setattr(env.mod, '_cached_config',
                        lambda max_age=60: {'risk': {'max_margin_utilization_pct': 10.0}})
    d = _status(client_for, uid)
    assert d['limits']['max_margin_utilization_pct'] == 10.0 and d['entries_paused']


def test_margin_status_does_not_apply_to_paper_or_unconnected(env, client_for, monkeypatch):
    paper = new_user(env)
    env.db.update_user_settings(paper, paper_mode=True)
    calls = []
    monkeypatch.setattr(env.mod, '_user_exchange', lambda u: calls.append(u))
    assert _status(client_for, paper)['applies'] is False
    assert calls == []                                        # no exchange call in paper mode
    unconnected = new_user(env)
    d = _status(client_for, unconnected)
    assert d['applies'] is False and d['entries_paused'] is False


def test_margin_status_failure_is_plain(env, client_for, monkeypatch):
    uid = new_user(env)
    monkeypatch.setattr(env.mod, '_user_exchange',
                        lambda u: FakeExchange(error=ccxt.NetworkError(SECRET)))
    d = _status(client_for, uid)
    assert d['entries_paused'] is False and 'could not be reached' in d['error']
    assert SECRET not in d['error']


def test_margin_status_is_scoped_to_the_caller(env, client_for, monkeypatch):
    me, other = new_user(env), new_user(env)
    signal(env, other, 'D2SCOPE/USDT', reason='MARGIN_CAP (needs $9.00)')
    seen = []
    monkeypatch.setattr(env.mod, '_user_exchange',
                        lambda u: seen.append(u) or FakeExchange(info=balance(100, 80, 10, 5)))
    d = client_for(me).get(f'/api/margin_status?user_id={other}').get_json()
    assert d['last_rejection'] is None and seen == [me]       # own key, own signals only
    d = client_for(other).get('/api/margin_status').get_json()
    assert d['last_rejection']['symbol'] == 'D2SCOPE/USDT'
    assert 'total margin limit' in d['last_rejection']['text']
    seen.clear()
    client_for(env.admin_id).get(f'/api/margin_status?user_id={other}')
    assert seen == [other]                                    # admin may inspect an account


def test_dashboard_has_the_margin_banner_slot(env, client_for):
    html = client_for(new_user(env)).get('/').get_data(as_text=True)
    assert 'id="marginBanner"' in html


def test_margin_status_for_an_empty_wallet_is_explained_not_an_error(env, client_for, monkeypatch):
    uid = new_user(env)
    monkeypatch.setattr(env.mod, '_user_exchange', lambda u: FakeExchange(info=balance(0, 0, 0, 0)))
    d = _status(client_for, uid)
    assert not d.get('error')
    assert d['entries_paused'] is True and d['snapshot']['wallet'] == 0.0
    assert 'no futures wallet balance' in d['reason_text']
