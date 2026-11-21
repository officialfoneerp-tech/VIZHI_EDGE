"""Regression tests for the production-canonical sync of 2026-09-30:
core/alerts.py, dashboard/app.py, dashboard/templates/mybot.html,
dashboard/static/style-tw.css and wsgi.py were brought into the repo from the
live VPS. Each test pins a behaviour the older repo copies got wrong.
"""
import ast
import pathlib
import re
import shutil
import subprocess
import uuid

import pytest
from sqlalchemy import text

ROOT = pathlib.Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def new_user(env, **settings):
    """A fresh subscribed user, so no test leans on another's state."""
    res = env.db.create_user(f'u{uuid.uuid4().hex[:10]}@test.local', 'password-x1', 'Tester')
    assert res['ok'], res
    uid = res['user_id']
    if settings:
        env.db.update_user_settings(uid, **settings)
    return uid


def last_actions(env, uid):
    with env.db.engine.connect() as c:
        return [r[0] for r in c.execute(text(
            'SELECT action FROM audit_log WHERE user_id = :u ORDER BY id DESC'), {'u': uid})]


class FakeCcxtClient:
    """What connect_exchange talks to while verifying a key."""
    session = None

    def __init__(self, cfg):
        self.cfg = cfg

    def fetch_balance(self):
        return {'info': {'totalWalletBalance': '123.45'}, 'total': {'USDT': 123.45}}

    def load_markets(self):
        return {'BTC/USDT:USDT': {'swap': True, 'linear': True, 'quote': 'USDT', 'active': True}}

    def set_leverage(self, leverage, symbol):
        raise AssertionError('verifying a key must never change the account (set_leverage)')

    def sapi_get_account_apirestrictions(self):
        return {'enableReading': True, 'enableFutures': True, 'enableWithdrawals': False,
                'ipRestrict': True}


class FakeCcxt:
    binance = FakeCcxtClient


class FakeBalanceHandler:
    """Mimics ExchangeHandler in DRY-RUN: the non-'actual' getters return
    the 10000.0 placeholder, the 'actual' ones read the exchange."""

    def __init__(self, actual_wallet=123.45, actual_free=100.0, fail=False):
        self.actual_wallet, self.actual_free, self.fail = actual_wallet, actual_free, fail

    def get_wallet_balance(self):
        return 10000.0

    def get_balance(self):
        return 10000.0

    def get_actual_wallet_balance(self):
        if self.fail:
            raise RuntimeError('binance GET /fapi/v2/balance timed out')
        return self.actual_wallet

    def get_actual_balance(self):
        if self.fail:
            raise RuntimeError('binance GET /fapi/v2/balance timed out')
        return self.actual_free


# --------------------------------------------------------------------------
# connect / disconnect exchange (the repo copy crashed on an undefined
# _invalidate_exchange_cache AFTER writing the keys)
# --------------------------------------------------------------------------
def test_connect_exchange_saves_verified_keys_and_logs(env, client_for, monkeypatch):
    monkeypatch.setattr(env.mod, 'ccxt', FakeCcxt)
    uid = new_user(env)
    r = client_for(uid).post('/api/connect_exchange', json={'exchange': 'binance', 'api_key': f'k{uid}' + 'k' * 20, 'api_secret': 's' * 20})
    assert r.status_code == 200, r.get_data(as_text=True)
    body = r.get_json()
    assert body['success'] is True and body['balance'] == 123.45
    st = env.db.get_user_settings(uid)
    assert st['api_key_enc'] and st['api_secret_enc'] and st['api_verified']
    assert 'connect_exchange' in last_actions(env, uid)


@pytest.mark.parametrize('scopes,needle', [
    ({'enableFutures': True, 'enableWithdrawals': True}, 'WITHDRAW'),
    ({'enableFutures': False, 'enableWithdrawals': False}, 'Enable Futures'),
])
def test_connect_refuses_a_key_that_can_withdraw_or_cannot_trade(env, client_for, monkeypatch, scopes, needle):
    class Client(FakeCcxtClient):
        def sapi_get_account_apirestrictions(self):
            return dict(scopes)

    class Ccxt:
        binance = Client
    monkeypatch.setattr(env.mod, 'ccxt', Ccxt)
    uid = new_user(env)
    r = client_for(uid).post('/api/connect_exchange', json={'exchange': 'binance', 'api_key': f'w{uid}' + 'k' * 20,
                                                            'api_secret': 's' * 20})
    assert r.status_code == 400 and needle in r.get_json()['error']
    assert not (env.db.get_user_settings(uid) or {}).get('api_key_enc')


def test_disconnect_exchange_clears_keys_stops_bot_and_logs(env, client_for):
    uid = new_user(env, api_key_enc='enc-k', api_secret_enc='enc-s', api_verified=True, bot_enabled=True)
    r = client_for(uid).post('/api/disconnect_exchange')
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()['success'] is True
    st = env.db.get_user_settings(uid)
    assert not st['api_key_enc'] and not st['api_secret_enc']
    assert not st['api_verified'] and not st['bot_enabled']
    assert 'disconnect_exchange' in last_actions(env, uid)


def test_exchange_cache_follows_the_stored_credential(env, monkeypatch):
    """No explicit invalidation is needed: the cache is keyed on the stored
    credential, so a rotated key builds a new client and a removed key drops
    (and closes) the cached one."""
    import core.exchange_handler as eh
    built = []

    class FakeHandler:
        def __init__(self, cfg, api_key=None, api_secret=None, user_id=None, allow_env_fallback=True):
            self.api_key, self.closed = api_key, False
            built.append(self)

        def close(self):
            self.closed = True

    monkeypatch.setattr(eh, 'ExchangeHandler', FakeHandler)
    from core.config_writer import ConfigWriter
    cw = ConfigWriter()
    uid = new_user(env, api_key_enc=cw.encrypt_secret('key-one'), api_secret_enc=cw.encrypt_secret('sec-one'))

    h1 = env.mod._user_exchange(uid)
    assert h1.api_key == 'key-one'
    assert env.mod._user_exchange(uid) is h1 and len(built) == 1          # cached

    env.db.update_user_settings(uid, api_key_enc=cw.encrypt_secret('key-two'),
                                api_secret_enc=cw.encrypt_secret('sec-two'))
    h2 = env.mod._user_exchange(uid)
    assert h2 is not h1 and h2.api_key == 'key-two' and h1.closed          # rotated

    env.db.update_user_settings(uid, api_key_enc=None, api_secret_enc=None)
    assert env.mod._user_exchange(uid) is None and h2.closed               # disconnected
    assert uid not in env.mod._exchange_cache


def test_app_never_references_the_removed_cache_helper():
    names = {n.id for n in ast.walk(ast.parse((ROOT / 'dashboard/app.py').read_text(encoding='utf-8')))
             if isinstance(n, ast.Name)}
    assert '_invalidate_exchange_cache' not in names


# --------------------------------------------------------------------------
# balances: real exchange figures, never the dry-run 10000 placeholder,
# never a silent 0 on error
# --------------------------------------------------------------------------
def test_wallet_balance_is_the_real_exchange_balance(env, client_for, monkeypatch):
    uid = new_user(env, paper_mode=False, api_key_enc='enc-k', api_secret_enc='enc-s')
    monkeypatch.setattr(env.mod, '_user_exchange', lambda u: FakeBalanceHandler())
    body = client_for(uid).get('/api/wallet_balance').get_json()
    assert body['success'] is True
    assert body['balance'] == 123.45 and body['balance'] != 10000.0


def test_my_bot_balance_and_available_are_real(env, client_for, monkeypatch):
    uid = new_user(env, paper_mode=False, api_key_enc='enc-k', api_secret_enc='enc-s')
    monkeypatch.setattr(env.mod, '_user_exchange', lambda u: FakeBalanceHandler())
    body = client_for(uid).get('/api/my_bot').get_json()
    assert body['balance'] == 123.45 and body['available'] == 100.0
    assert body['balance_error'] is None


def test_balance_failure_is_reported_not_shown_as_a_number(env, client_for, monkeypatch):
    uid = new_user(env, paper_mode=False, api_key_enc='enc-k', api_secret_enc='enc-s')
    monkeypatch.setattr(env.mod, '_user_exchange', lambda u: FakeBalanceHandler(fail=True))
    c = client_for(uid)
    mb = c.get('/api/my_bot').get_json()
    # Reported as an error, never as a number - and in plain words: the raw
    # exception (request path etc.) stays in the server log (Day 2, B6).
    assert mb['balance'] is None and 'could not be reached' in (mb['balance_error'] or '')
    assert '/fapi/' not in mb['balance_error']
    wb = c.get('/api/wallet_balance').get_json()
    assert wb['success'] is False and 'balance' not in wb


def test_exchange_handler_actual_getters_ignore_dry_run():
    """Why the dashboard must call the *_actual_* getters: in dry-run the
    others return a made-up 10000.0."""
    from core.exchange_handler import ExchangeHandler
    ex = ExchangeHandler.__new__(ExchangeHandler)
    ex.dry_run, ex.exchange_id = True, 'binance'
    ex.exchange = type('X', (), {'fetch_balance': lambda self: {
        'info': {'totalWalletBalance': '123.45', 'availableBalance': '100'},
        'free': {'USDT': 100.0}, 'total': {'USDT': 123.45}}})()
    assert ex.get_wallet_balance() == 10000.0 and ex.get_balance() == 10000.0
    assert ex.get_actual_wallet_balance() == 123.45 and ex.get_actual_balance() == 100.0


# --------------------------------------------------------------------------
# first-admin bootstrap password (wsgi.py)
# --------------------------------------------------------------------------
def _wsgi_password_expr():
    tree = ast.parse((ROOT / 'wsgi.py').read_text(encoding='utf-8'))
    for call in ast.walk(tree):
        if isinstance(call, ast.Call) and getattr(call.func, 'id', None) == 'wire':
            for kw in call.keywords:
                if kw.arg == 'password':
                    return kw.value
    raise AssertionError('wire(password=...) not found in wsgi.py')


def _eval_password(environ, system):
    expr = compile(ast.Expression(_wsgi_password_expr()), 'wsgi.py', 'eval')
    fake_os = type('FakeOs', (), {'environ': environ})
    return eval(expr, {'os': fake_os, 'config': {'system': system}})


def test_wsgi_bootstrap_password_comes_from_env_first():
    assert _eval_password({'DASHBOARD_PASSWORD': 'from-env'}, {'dashboard_password': 'from-cfg'}) == 'from-env'
    assert _eval_password({}, {'dashboard_password': 'from-cfg'}) == 'from-cfg'


def test_wsgi_has_no_hardcoded_admin_default():
    # the old repo copy fell back to 'admin' when config had no password -
    # production's config.yaml has none, so a fresh DB would get admin/admin
    assert _eval_password({}, {}) is None
    consts = {n.value for n in ast.walk(ast.parse((ROOT / 'wsgi.py').read_text(encoding='utf-8')))
              if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert 'admin' not in consts


def test_bootstrap_creates_first_admin_with_the_configured_password(env, tmp_path, monkeypatch):
    from database.db_handler import DBHandler
    fresh = DBHandler(f"sqlite:///{(tmp_path / 'boot.db').as_posix()}")
    monkeypatch.setattr(env.mod, 'db_instance', fresh)
    monkeypatch.setattr(env.mod, 'dashboard_password', 'Env-Supplied-Pass-9')
    monkeypatch.setenv('ADMIN_EMAIL', 'owner@boot.local')
    env.mod.bootstrap_admin()
    assert fresh.verify_login('owner@boot.local', 'Env-Supplied-Pass-9')
    assert not fresh.verify_login('owner@boot.local', 'admin')
    fresh.engine.dispose()


def test_bootstrap_does_nothing_once_users_exist(env, tmp_path, monkeypatch):
    from database.db_handler import DBHandler
    fresh = DBHandler(f"sqlite:///{(tmp_path / 'boot2.db').as_posix()}")
    assert fresh.create_user('first@boot.local', 'first-pass-1', 'First', role='admin')['ok']
    monkeypatch.setattr(env.mod, 'db_instance', fresh)
    monkeypatch.setattr(env.mod, 'dashboard_password', 'admin')
    monkeypatch.setenv('ADMIN_EMAIL', 'owner@boot.local')
    env.mod.bootstrap_admin()
    assert len(fresh.list_users()) == 1
    assert not fresh.verify_login('owner@boot.local', 'admin')
    fresh.engine.dispose()


# --------------------------------------------------------------------------
# paper-mode API panel (mybot.html): going live needs a verified key, so a
# paper user must be able to reach the key form
# --------------------------------------------------------------------------
def test_api_panel_is_shown_to_paper_users(env, client_for):
    uid = new_user(env, paper_mode=True)
    html = client_for(uid).get('/mybot').get_data(as_text=True)
    assert 'id="panelApi"' in html and 'id="paperApiNote"' in html
    assert "document.getElementById('panelApi').style.display = '';" in html
    assert "getElementById('panelApi').style.display = paper ? 'none'" not in html


def test_going_live_requires_a_key_first(env, client_for, sd_live_switched_on):
    uid = new_user(env, paper_mode=True, strategy_mode='supply_demand')
    r = client_for(uid).post('/api/set_mode', json={'mode': 'real'})
    assert r.status_code == 400
    assert 'API key' in r.get_json()['error']


def test_a_paper_user_can_connect_a_key_and_stays_on_paper(env, client_for, monkeypatch):
    monkeypatch.setattr(env.mod, 'ccxt', FakeCcxt)
    uid = new_user(env, paper_mode=True)
    r = client_for(uid).post('/api/connect_exchange', json={'exchange': 'binance', 'api_key': f'k{uid}' + 'k' * 20, 'api_secret': 's' * 20})
    assert r.get_json()['success'] is True
    st = env.db.get_user_settings(uid)
    assert st['api_verified'] and st['paper_mode']            # saving a key never switches to live
CSS = ROOT / 'dashboard/static/style-tw.css'


def _selectors(css_text):
    css_text = re.sub(r'/\*.*?\*/', '', css_text, flags=re.S)
    return {s.strip() for block in re.findall(r'([^{}]+)\{', css_text)
            for s in block.split(',') if s.strip().startswith('.')}


def test_stylesheet_covers_a_fresh_build_of_the_templates(tmp_path):
    node = shutil.which('node')
    cli = ROOT / 'node_modules/tailwindcss/lib/cli.js'
    if not node or not cli.exists():
        pytest.skip('node / tailwindcss not installed')
    out = tmp_path / 'fresh.css'
    subprocess.run([node, str(cli), '-c', 'tailwind.config.js', '-i', 'src/tailwind.css',
                    '-o', str(out), '--minify'], cwd=ROOT, check=True, capture_output=True, timeout=120)
    missing = _selectors(out.read_text(encoding='utf-8')) - _selectors(CSS.read_text(encoding='utf-8'))
    assert not missing, f'style-tw.css is stale; a fresh build adds: {sorted(missing)[:10]}'


# --------------------------------------------------------------------------
# alerts with show_account (the old repo copy raised NameError: `context`)
# --------------------------------------------------------------------------
def test_momentum_rebalance_with_account_renders():
    from core import alerts
    msg = alerts.momentum_rebalance(7, ['BTC/USDT'], [], [], show_account=True)
    assert 'user 7' in msg
    assert 'alice' in alerts.momentum_rebalance(7, ['BTC/USDT'], [], [], show_account=True, username='alice')


def test_sd_cycle_with_account_renders():
    from core import alerts
    assert 'user 7' in alerts.sd_cycle(7, placed=['BTC/USDT'], show_account=True)
    assert 'alice' in alerts.sd_cycle(7, placed=['BTC/USDT'], show_account=True, username='alice')


def test_trade_subtitle_with_account_renders():
    from core import alerts
    assert 'user 7' in alerts.subtitle({'user_id': 7}, 'LIVE', show_account=True)
    assert 'bob' in alerts.subtitle({'user_id': 7}, 'LIVE', show_account=True, context={'username': 'bob'})
