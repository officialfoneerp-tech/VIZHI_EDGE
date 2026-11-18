"""Connecting a Gate.io key on My Bot: an account in hedge (dual) mode with
nothing open is switched to one-way, recorded, and the owner is told; with
anything open it is refused and left exactly as it was."""
import types
import uuid

import ccxt
import pytest
from sqlalchemy import text

import gate_sim as gs


@pytest.fixture
def gate(env, monkeypatch):
    sim = gs.GateSim(dual_mode=True)
    fake = types.SimpleNamespace(**{k: getattr(ccxt, k) for k in dir(ccxt) if not k.startswith('__')})
    fake.gate = sim.client_class()
    fake.gateio = None
    monkeypatch.setattr(env.mod, 'ccxt', fake)
    return sim


def _user(env):
    uid = env.db.create_user(f'gm{uuid.uuid4().hex[:8]}@test.local', 'password-x1', 'Gate')['user_id']
    env.db.grant_subscription(uid, 'monthly', 30, 0.0, 'test')
    return uid


def _connect(client_for, uid):
    return client_for(uid).post('/api/connect_exchange', json={
        'exchange': 'gateio', 'api_key': gs.GOOD_KEY.rsplit('-', 1)[0] + f'-{uuid.uuid4().hex[:6]}',
        'api_secret': gs.GOOD_SECRET})


def _audit(env, uid):
    with env.db.engine.connect() as c:
        return [r[0] for r in c.execute(text('SELECT action FROM audit_log WHERE user_id = :u'), {'u': uid})]


def test_empty_hedge_account_is_switched_and_the_owner_is_told(env, client_for, gate):
    uid = _user(env)
    r = _connect(client_for, uid)
    data = r.get_json()
    assert r.status_code == 200 and data['success'], data
    assert 'switched to one-way mode' in data['notice']
    assert gate.account['in_dual_mode'] is False
    assert 'gateio_position_mode_switched' in _audit(env, uid)
    assert env.db.get_user_settings(uid)['api_verified']


def test_hedge_account_with_a_position_is_refused_and_untouched(env, client_for, gate):
    gate._position('BTC_USDT')['size'] = 3
    uid = _user(env)
    r = _connect(client_for, uid)
    data = r.get_json()
    assert r.status_code == 400 and data['code'] == 'gateio_hedge_mode_open'
    assert gate.account['in_dual_mode'] is True and not gate.calls('POST', '/dual_mode')
    assert not env.db.get_user_settings(uid).get('api_verified')


def test_the_page_says_so_before_the_button():
    import pathlib
    page = (pathlib.Path(__file__).resolve().parents[1] / 'dashboard/templates/mybot.html').read_text()
    assert page.index('switches it to one-way for you') < page.index('id="btnConnect"')
    assert "(data.notice ? ' ' + data.notice : '')" in page
