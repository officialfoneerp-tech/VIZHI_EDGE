"""Backend "Must" fixes from the V2 audit (B6): per-user data must stay
per-user, and platform internals are admin-only."""
import pytest


def _signal(db, uid, symbol):
    res = db.log_signal_event({
        'user_id': uid, 'symbol': symbol, 'side': 'LONG',
        'strategy': 'supply_demand_v2', 'entry_price': 100.0,
        'stop_loss': 95.0, 'take_profit': 110.0, 'signal_status': 'ACCEPTED',
    })
    assert res is not None


@pytest.fixture(scope='module')
def signals(env):
    _signal(env.db, env.alice_id, 'AAA/USDT')
    _signal(env.db, env.bob_id, 'BBB/USDT')
    _signal(env.db, env.admin_id, 'ADM/USDT')


def _symbols(resp):
    assert resp.status_code == 200
    return {s['symbol'] for s in resp.get_json()['signals']}


def test_signals_only_return_the_callers_own(env, signals, client_for):
    assert _symbols(client_for(env.alice_id).get('/api/signals')) == {'AAA/USDT'}
    assert _symbols(client_for(env.bob_id).get('/api/signals')) == {'BBB/USDT'}


def test_non_admin_cannot_widen_signal_scope(env, signals, client_for):
    alice = client_for(env.alice_id)
    assert _symbols(alice.get('/api/signals?all=1')) == {'AAA/USDT'}
    assert _symbols(alice.get(f'/api/signals?user_id={env.bob_id}')) == {'AAA/USDT'}


def test_admin_signal_scopes(env, signals, client_for):
    admin = client_for(env.admin_id)
    assert _symbols(admin.get('/api/signals')) == {'ADM/USDT'}
    assert _symbols(admin.get(f'/api/signals?user_id={env.bob_id}')) == {'BBB/USDT'}
    assert {'AAA/USDT', 'BBB/USDT', 'ADM/USDT'} <= _symbols(admin.get('/api/signals?all=1'))


def test_signals_require_login(env):
    assert env.app.test_client().get('/api/signals').status_code == 401


@pytest.mark.parametrize('path', ['/api/error_log', '/api/safety_status', '/api/bot_health'])
def test_platform_endpoints_are_admin_only(env, client_for, path):
    assert client_for(env.alice_id).get(path).status_code == 403
    assert client_for(env.admin_id).get(path).status_code == 200


def test_monitor_page_is_admin_only(env, client_for):
    resp = client_for(env.alice_id).get('/monitor')
    assert resp.status_code == 302
    assert client_for(env.admin_id).get('/monitor').status_code == 200


def test_bot_health_paper_mode_is_the_real_setting(env, client_for):
    admin = client_for(env.admin_id)
    env.db.update_user_settings(env.admin_id, paper_mode=False)
    assert admin.get('/api/bot_health').get_json()['paper_mode'] is False
    env.db.update_user_settings(env.admin_id, paper_mode=True)
    assert admin.get('/api/bot_health').get_json()['paper_mode'] is True
