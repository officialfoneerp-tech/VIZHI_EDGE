"""Gate.io in the account system: connection, the one-exchange rule, the Live
gate and what the dashboard shows.

The real Flask app runs against the throwaway test database; Gate.io is the
simulator in gate_sim.py behind a real ccxt.gateio client. Binance stays the
fake client the existing account tests use. No network, no real credentials.
"""
import json
import logging
import uuid

import pytest
from sqlalchemy import text

import gate_sim as gs
from dashboard import accounts
import test_public_accounts as tpa
from test_public_accounts import (outbox, trial_user, signup, connect, admin_post,       # noqa: F401
                                  pay_and_confirm, open_live_trade, close_trade, actions, PASSWORD)


def gate_key(kind=gs.GOOD_KEY):
    return f'{kind}-{uuid.uuid4().hex}'


def gate_connect(env, client, monkeypatch, sim=None, key=None, secret=None, **extra):
    """POST /api/connect_exchange for Gate.io, with the app's ccxt pointing at
    the simulator."""
    sim = sim or gs.GateSim()
    fake = tpa.fake_ccxt()
    fake.gateio = sim.client_class()
    monkeypatch.setattr(env.mod, 'ccxt', fake)
    key = key or gate_key()
    secret = secret or ('gatesecret-' + uuid.uuid4().hex)
    r = client.post('/api/connect_exchange',
                    json={'exchange': 'gateio', 'api_key': key, 'api_secret': secret, **extra})
    return r, key, secret, sim


def audit_text(env, uid):
    with env.db.engine.connect() as c:
        rows = c.execute(text('SELECT action, detail FROM audit_log WHERE user_id = :u'), {'u': uid})
        return json.dumps([list(r) for r in rows])


@pytest.fixture(autouse=True)
def gate_live_enabled(monkeypatch):
    """Gate.io Live is OFF by default. These tests exercise the enabled
    platform; the default-off behaviour has its own tests below."""
    monkeypatch.setenv('LIVE_ENABLED_EXCHANGES', 'gateio')
    monkeypatch.delenv('LIVE_DISABLED_EXCHANGES', raising=False)


@pytest.fixture
def gate_user(env, trial_user, monkeypatch):
    r, key, secret, sim = gate_connect(env, trial_user.client, monkeypatch)
    assert r.status_code == 200, r.get_data(as_text=True)
    trial_user.key, trial_user.secret, trial_user.sim = key, secret, sim
    env.mod._exchange_cache.pop(trial_user.id, None)
    return trial_user


# ============================================================ CONNECTION
def test_valid_gate_credentials_connect_and_are_stored_encrypted(env, trial_user, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    r, key, secret, sim = gate_connect(env, trial_user.client, monkeypatch)
    body = r.get_json()
    assert r.status_code == 200 and body == {'success': True, 'balance': 1000.0, 'exchange': 'Gate.io'}
    assert sim.calls('GET', '/futures/usdt/accounts')            # the real authenticated endpoint
    assert not sim.calls('POST')                                 # nothing placed or changed
    st = env.db.get_user_settings(trial_user.id)
    assert st['api_verified'] and st['api_key_enc'] and st['api_secret_enc']
    assert key not in st['api_key_enc'] and secret not in st['api_secret_enc']
    cred = accounts.active_credential(env.db, trial_user.id)
    assert cred['exchange'] == 'gateio' and cred['fingerprint'] == accounts.key_fingerprint('gateio', key)
    # the secret (and the key) appear nowhere a user, an admin or a log reader can see them
    for haystack in (r.get_data(as_text=True), audit_text(env, trial_user.id), caplog.text,
                     trial_user.client.get('/api/my_bot').get_data(as_text=True),
                     trial_user.client.get('/mybot').get_data(as_text=True)):
        assert secret not in haystack and key not in haystack


@pytest.mark.parametrize('kind, sim_kw, code', [
    ('gatekey-BAD', {}, 'gateio_auth'),
    (gs.NO_FUTURES_KEY, {}, 'gateio_futures_permission'),
    (gs.READONLY_KEY, {}, 'gateio_read_only'),
    (gs.GOOD_KEY, {'dual_mode': True}, 'gateio_hedge_mode'),
])
def test_a_key_that_fails_verification_is_not_stored(env, trial_user, monkeypatch, caplog,
                                                     kind, sim_kw, code):
    caplog.set_level(logging.DEBUG)
    r, key, secret, _ = gate_connect(env, trial_user.client, monkeypatch, sim=gs.GateSim(**sim_kw),
                                     key=gate_key(kind))
    body = r.get_json()
    assert r.status_code == 400 and body['code'] == code and 'Gate.io' in body['error']
    assert not env.db.get_user_settings(trial_user.id)['api_key_enc']
    assert accounts.active_credential(env.db, trial_user.id) is None
    # safe message only: no exchange error text, no credentials
    for raw in ('INVALID_KEY', 'FORBIDDEN', 'READ_ONLY', '"label"', secret, key):
        assert raw not in r.get_data(as_text=True)
    assert secret not in caplog.text and secret not in audit_text(env, trial_user.id)
    assert 'connect_exchange_refused' in actions(env, trial_user.id)


def test_futures_account_not_opened_is_explained(env, trial_user, monkeypatch):
    sim = gs.GateSim()
    sim.futures_enabled = False
    r, *_ = gate_connect(env, trial_user.client, monkeypatch, sim=sim)
    assert r.status_code == 400 and r.get_json()['code'] == 'gateio_futures_not_enabled'


def test_gate_outage_during_connect_is_not_reported_as_a_bad_key(env, trial_user, monkeypatch):
    import ccxt
    sim = gs.GateSim()
    sim.inject('GET', '/futures/usdt/accounts', ccxt.RequestTimeout)
    r, *_ = gate_connect(env, trial_user.client, monkeypatch, sim=sim)
    assert r.status_code == 400 and r.get_json()['code'] == 'gateio_network'
    assert not env.db.get_user_settings(trial_user.id)['api_key_enc']


# ========================================================= MULTI-EXCHANGE
def test_binance_active_blocks_gate(env, trial_user, monkeypatch):
    u = trial_user
    assert connect(env, u.client, monkeypatch, exchange='binance')[0].status_code == 200
    stored = env.db.get_user_settings(u.id)['api_key_enc']
    r, _, _, sim = gate_connect(env, u.client, monkeypatch)
    assert r.status_code == 409 and r.get_json()['code'] == 'exchange_active'
    assert 'Binance' in r.get_json()['error'] and sim.requests == []      # Gate was never contacted
    r, *_ = gate_connect(env, u.client, monkeypatch, replace=True, current_password=PASSWORD)
    assert r.status_code == 409
    assert u.client.post('/api/exchange_select', json={'exchange': 'gateio'}).status_code == 409
    assert env.db.get_user_settings(u.id)['api_key_enc'] == stored
    assert accounts.active_credential(env.db, u.id)['exchange'] == 'binance'


def test_gate_active_blocks_binance(env, gate_user, monkeypatch):
    u = gate_user
    stored = env.db.get_user_settings(u.id)['api_key_enc']
    r, _, _ = connect(env, u.client, monkeypatch, exchange='binance')
    assert r.status_code == 409 and r.get_json()['code'] == 'exchange_active'
    assert 'Gate.io' in r.get_json()['error'] and r.ccxt_used == []
    assert u.client.post('/api/exchange_select', json={'exchange': 'binance'}).status_code == 409
    assert env.db.get_user_settings(u.id)['api_key_enc'] == stored
    assert accounts.active_credential(env.db, u.id)['exchange'] == 'gateio'


def test_removing_the_current_exchange_allows_the_other(env, gate_user, monkeypatch):
    u = gate_user
    assert u.client.post('/api/disconnect_exchange').get_json()['success']
    assert accounts.active_credential(env.db, u.id) is None
    assert connect(env, u.client, monkeypatch, exchange='binance')[0].status_code == 200
    assert accounts.active_credential(env.db, u.id)['exchange'] == 'binance'
    assert u.client.post('/api/disconnect_exchange').get_json()['success']
    assert gate_connect(env, u.client, monkeypatch)[0].status_code == 200
    assert accounts.active_credential(env.db, u.id)['exchange'] == 'gateio'
    log = actions(env, u.id)
    assert log.count('connect_exchange') == 3 and log.count('disconnect_exchange') == 2


def test_only_one_connection_exists(env, gate_user):
    with env.db.engine.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM bot_state WHERE key = :k"),
                         {'k': f'excred:{gate_user.id}'}).scalar() == 1
        assert c.execute(text('SELECT COUNT(*) FROM user_settings WHERE user_id = :u'),
                         {'u': gate_user.id}).scalar() == 1


def test_gate_credential_cannot_be_removed_or_replaced_with_an_open_real_position(env, gate_user,
                                                                                 monkeypatch):
    u = gate_user
    stored = env.db.get_user_settings(u.id)['api_key_enc']
    trade_id = open_live_trade(env, u.id)
    r = u.client.post('/api/disconnect_exchange')
    assert r.status_code == 409 and r.get_json()['code'] == 'open_positions'
    r, *_ = gate_connect(env, u.client, monkeypatch, replace=True, current_password=PASSWORD)
    assert r.status_code == 409 and 'open real-money positions' in r.get_json()['error']
    assert env.db.get_user_settings(u.id)['api_key_enc'] == stored
    assert 'disconnect_exchange_refused' in actions(env, u.id)
    close_trade(env, trade_id)
    r, key, *_ = gate_connect(env, u.client, monkeypatch, replace=True, current_password=PASSWORD)
    assert r.status_code == 200                                    # same exchange, controlled replace
    assert accounts.active_credential(env.db, u.id)['fingerprint'] == accounts.key_fingerprint('gateio', key)
    assert 'replace_exchange_credential' in actions(env, u.id)


def test_one_gate_key_cannot_be_active_on_two_accounts(env, gate_user, outbox, monkeypatch):
    other = signup(env, outbox)
    r, *_ = gate_connect(env, other.client, monkeypatch, key=gate_user.key)
    assert r.status_code == 409 and r.get_json()['code'] == 'credential_in_use'
    assert not env.db.get_user_settings(other.id)['api_key_enc']


# ============================================================ LIVE GATE
def test_trial_user_needs_approval_for_gate_live(env, gate_user, monkeypatch):
    u = gate_user
    monkeypatch.setenv('ADMIN_WHATSAPP_GATEIO', '+974 3333 3333')
    r = u.client.post('/api/set_mode', json={'mode': 'real'})
    assert r.status_code == 403 and r.get_json()['code'] == 'live_approval_required'
    assert env.db.get_user_settings(u.id)['paper_mode'] is True

    r = u.client.post('/api/live_request')
    live = r.get_json()['live']
    assert live['status'] == 'LIVE_REQUESTED' and live['exchange'] == 'gateio'
    assert live['whatsapp']['label'] == 'Gate.io'                 # the Gate.io WhatsApp route
    assert live['whatsapp']['url'].startswith('https://wa.me/97433333333?text=')
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 403   # still waiting

    assert admin_post(env, '/admin/api/live', user_id=u.id, action='approve').get_json()['success']
    r = u.client.post('/api/set_mode', json={'mode': 'real'})
    assert r.status_code == 200 and env.db.get_user_settings(u.id)['paper_mode'] is False
    r = u.client.post('/api/my_bot', json={'action': 'start'})
    assert r.status_code == 200 and r.get_json()['bot_enabled'] is True
    u.client.post('/api/my_bot', json={'action': 'stop'})
    env.db.update_user_settings(u.id, paper_mode=True)


def test_paid_confirmed_user_goes_live_on_gate_without_approval(env, gate_user):
    u = gate_user
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 403
    pay_and_confirm(env, u)
    r = u.client.post('/api/set_mode', json={'mode': 'real'})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert u.client.get('/api/live_request').get_json()['live']['reason'] == 'paid'
    assert u.client.post('/api/my_bot', json={'action': 'start'}).get_json()['success']
    u.client.post('/api/my_bot', json={'action': 'stop'})
    env.db.update_user_settings(u.id, paper_mode=True)


def test_safe_mode_still_blocks_a_paid_gate_user(env, gate_user):
    u = gate_user
    pay_and_confirm(env, u)
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 200
    env.db.set_user_health_status(u.id, 'SAFE', 'UNPROTECTED_POSITION_FLATTENED')
    r = u.client.post('/api/my_bot', json={'action': 'start'})
    assert r.status_code == 409 and r.get_json()['safe_mode'] is True
    env.db.set_user_health_status(u.id, 'READY', None)
    env.db.update_user_settings(u.id, paper_mode=True)


def test_admin_can_revoke_gate_live_and_it_is_audited(env, gate_user):
    u = gate_user
    admin_post(env, '/admin/api/live', user_id=u.id, action='approve')
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 200
    env.db.update_user_settings(u.id, paper_mode=True)
    assert admin_post(env, '/admin/api/live', user_id=u.id, action='revoke').get_json()['success']
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 403
    log = actions(env, like=f'user={u.id} %')
    assert 'live_approved' in log and 'live_revoked' in log


def test_one_users_gate_connection_is_invisible_to_another(env, gate_user, outbox):
    other = signup(env, outbox)
    ex = other.client.get('/api/my_bot').get_json()['exchange']
    assert ex['connected'] is None and ex['selected'] is None
    assert accounts.active_credential(env.db, other.id) is None
    # an ordinary user cannot approve Live for anyone
    assert other.client.post('/admin/api/live', json={'user_id': gate_user.id, 'action': 'approve'}
                             ).status_code in (302, 401, 403)


def test_a_key_is_needed_before_gate_live(env, trial_user):
    u = trial_user
    u.client.post('/api/exchange_select', json={'exchange': 'gateio'})
    admin_post(env, '/admin/api/live', user_id=u.id, action='approve')
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 400
    assert env.db.get_user_settings(u.id)['paper_mode'] is True


# ==================================================================== UI
def test_exchange_payload_marks_gate_live_and_mexc_paper_only(env, trial_user):
    u = trial_user
    ex = u.client.get('/api/my_bot').get_json()['exchange']
    assert ex['live_exchanges'] == {'binance': True, 'mexc': False, 'gateio': True}

    u.client.post('/api/exchange_select', json={'exchange': 'gateio'})
    ex = u.client.get('/api/my_bot').get_json()['exchange']
    assert ex['selected'] == 'gateio' and ex['label'] == 'Gate.io'
    assert ex['live_available'] is True and ex['live_unavailable_reason'] is None
    assert ex['connected'] is None and ex['verified'] is False
    assert ex['instructions'] == accounts.EXCHANGE_GUIDE['gateio']
    assert any('one-way' in line for line in ex['instructions'])
    assert any('Perpetual Futures (USDT)' in line for line in ex['instructions'])
    assert ex['contact']['label'] == 'Gate.io' and ex['platform_guide'] is False

    u.client.post('/api/exchange_select', json={'exchange': 'mexc'})
    ex = u.client.get('/api/my_bot').get_json()['exchange']
    assert ex['live_available'] is False and 'MEXC' in ex['live_unavailable_reason']


def test_connected_gate_user_sees_connection_and_verification_status(env, gate_user):
    ex = gate_user.client.get('/api/my_bot').get_json()['exchange']
    assert ex['connected'] == 'gateio' and ex['selected'] == 'gateio' and ex['verified'] is True
    assert ex['live_available'] is True
    env.db.update_user_settings(gate_user.id, api_verified=False)
    assert gate_user.client.get('/api/my_bot').get_json()['exchange']['verified'] is False
    env.db.update_user_settings(gate_user.id, api_verified=True)


def test_mexc_stays_unavailable_for_live(env, trial_user, monkeypatch):
    u = trial_user
    assert connect(env, u.client, monkeypatch, exchange='mexc')[0].status_code == 200
    admin_post(env, '/admin/api/live', user_id=u.id, action='approve')
    r = u.client.post('/api/set_mode', json={'mode': 'real'})
    assert r.status_code == 409 and r.get_json()['code'] == 'live_exchange_unavailable'
    assert r.get_json()['reason'] == 'not_in_release' and 'MEXC' in r.get_json()['error']
    assert accounts.live_exchange_status('mexc', {'exchange': 'binance'})['available'] is False
    assert 'mexc' not in accounts.LIVE_EXCHANGES and accounts.LIVE_EXCHANGES == ('binance', 'gateio')


def test_technical_condition_gives_a_clear_message_and_blocks_gate_live(env, gate_user, monkeypatch):
    u = gate_user
    admin_post(env, '/admin/api/live', user_id=u.id, action='approve')
    monkeypatch.setenv('LIVE_DISABLED_EXCHANGES', 'gateio')
    ex = u.client.get('/api/my_bot').get_json()['exchange']
    assert ex['live_available'] is False and ex['live_exchanges']['gateio'] is False
    assert 'temporarily unavailable for a technical reason' in ex['live_unavailable_reason']
    assert 'Gate.io' in ex['live_unavailable_reason']
    r = u.client.post('/api/set_mode', json={'mode': 'real'})
    assert r.status_code == 409 and r.get_json()['reason'] == 'technical'
    assert env.db.get_user_settings(u.id)['paper_mode'] is True
    env.db.update_user_settings(u.id, paper_mode=False)
    assert u.client.post('/api/my_bot', json={'action': 'start'}).status_code == 409
    env.db.update_user_settings(u.id, paper_mode=True)
    assert 'live_blocked' in actions(env, u.id)
    # Binance is untouched by the Gate.io switch
    assert accounts.live_exchange_status('binance', {'exchange': 'binance'})['available'] is True
    monkeypatch.delenv('LIVE_DISABLED_EXCHANGES')
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 200
    env.db.update_user_settings(u.id, paper_mode=True)


def test_gate_live_is_off_by_default(env, gate_user, monkeypatch):
    """Until an operator enables it, Gate.io can be selected, connected and
    paper traded, but never switched to real money - whatever the entitlement."""
    u = gate_user
    monkeypatch.delenv('LIVE_ENABLED_EXCHANGES')
    admin_post(env, '/admin/api/live', user_id=u.id, action='approve')
    pay_and_confirm(env, u)
    ex = u.client.get('/api/my_bot').get_json()['exchange']
    assert ex['connected'] == 'gateio' and ex['verified'] is True
    assert ex['live_available'] is False
    assert ex['live_exchanges'] == {'binance': True, 'mexc': False, 'gateio': False}
    assert 'not switched on' in ex['live_unavailable_reason'] and 'Gate.io' in ex['live_unavailable_reason']
    r = u.client.post('/api/set_mode', json={'mode': 'real'})
    assert r.status_code == 409 and r.get_json()['code'] == 'live_exchange_unavailable'
    assert r.get_json()['reason'] == 'not_enabled'
    assert env.db.get_user_settings(u.id)['paper_mode'] is True
    env.db.update_user_settings(u.id, paper_mode=False)
    assert u.client.post('/api/my_bot', json={'action': 'start'}).status_code == 409
    env.db.update_user_settings(u.id, paper_mode=True)
    assert u.client.post('/api/my_bot', json={'action': 'start'}).get_json()['success']    # paper works
    u.client.post('/api/my_bot', json={'action': 'stop'})


def test_gate_live_is_enabled_only_by_the_operator_switch(monkeypatch):
    monkeypatch.delenv('LIVE_ENABLED_EXCHANGES')
    cfg = {'exchange': 'binance', 'market_type': 'futures'}
    assert accounts.live_exchange_status('gateio', cfg)['code'] == 'not_enabled'
    assert accounts.live_exchange_status('gateio', dict(cfg, live_enabled_exchanges=['gateio']))['available']
    assert accounts.live_exchange_status('binance', cfg)['available'] is True       # never opt-in
    assert accounts.live_exchange_status('mexc', dict(cfg, live_enabled_exchanges=['mexc']))['available'] is False
    monkeypatch.setenv('LIVE_ENABLED_EXCHANGES', 'gateio')
    assert accounts.live_exchange_status('gateio', cfg)['available'] is True


def test_config_switch_and_non_futures_engine_are_technical_conditions():
    assert accounts.live_exchange_status(
        'gateio', {'exchange': 'binance', 'live_disabled_exchanges': ['gateio']})['code'] == 'technical'
    assert accounts.live_exchange_status(
        'gateio', {'exchange': 'binance', 'market_type': 'spot'})['code'] == 'technical'
    ok = accounts.live_exchange_status('gateio', {'exchange': 'binance', 'market_type': 'futures'})
    assert ok == {'available': True, 'code': None, 'message': None}


def test_bot_page_carries_the_gate_live_ui(env, trial_user):
    html = trial_user.client.get('/mybot').get_data(as_text=True)
    for needle in ('live_exchanges', 'live_unavailable_reason', '(paper only)', 'ex.verified',
                   'ex.platform_guide'):
        assert needle in html, needle


# ============================================== LIVE READS USE THE ADAPTER
def test_live_gate_user_balance_and_margin_come_through_the_adapter(env, gate_user, monkeypatch):
    u = gate_user
    admin_post(env, '/admin/api/live', user_id=u.id, action='approve')
    assert u.client.post('/api/set_mode', json={'mode': 'real'}).status_code == 200
    fake = tpa.fake_ccxt()
    fake.gateio = u.sim.client_class()
    monkeypatch.setattr(env.mod, 'ccxt', fake)
    env.mod._exchange_cache.pop(u.id, None)
    try:
        body = u.client.get('/api/my_bot').get_json()
        assert body['balance'] == 1000.0 and body['available'] == 900.0 and body['balance_error'] is None
        from core.gateio_handler import GateioHandler
        assert isinstance(env.mod._exchange_cache[u.id][1], GateioHandler)
        m = u.client.get('/api/margin_status').get_json()
        assert m['applies'] is True
        snap = m['snapshot']
        assert (snap['wallet'], snap['available'], snap['used']) == (1000.0, 900.0, 100.0)
        assert (snap['cap'], snap['per_trade_max'], snap['reserve']) == (500.0, 100.0, 50.0)
        # only Gate.io's futures endpoints were used with this key
        assert all(r['path'].startswith(('/futures/usdt/', '/spot/', '/margin/', '/delivery/', '/options/',
                                         '/futures/btc/', '/account/detail')) for r in u.sim.requests)
        for page in (json.dumps(body), json.dumps(m)):
            assert u.secret not in page and u.key not in page
    finally:
        env.mod._exchange_cache.pop(u.id, None)
        env.db.update_user_settings(u.id, paper_mode=True)
