"""Runtime status must distinguish heartbeat, management, waiting and blocks."""
from datetime import datetime, timedelta, timezone

from core import runtime_status as R
from core import strategy_lifecycle as L


def _reg(**states):
    reg = L.defaults()
    for k, v in states.items():
        reg[k]['state'] = v
    return reg


def test_live_rejected_strategy_is_blocked_not_running():
    o = R.describe({'bot_enabled': True, 'paper_mode': False,
                    'strategy_mode': 'supply_demand', 'health_status': 'READY'},
                   _reg(supply_demand=L.REJECTED))
    assert o['state'] == R.BLOCKED_LIFECYCLE and not o['entries_allowed']


def test_approved_live_waits_for_signal():
    o = R.describe({'bot_enabled': True, 'paper_mode': False,
                    'strategy_mode': 'adaptive', 'health_status': 'READY'},
                   _reg(adaptive=L.APPROVED_FOR_LIVE))
    assert o['state'] == R.WAITING_SIGNAL and o['entries_allowed']


def test_market_filter_is_explained():
    o = R.describe({'bot_enabled': True, 'paper_mode': False,
                    'strategy_mode': 'adaptive', 'health_status': 'READY'},
                   _reg(adaptive=L.APPROVED_FOR_LIVE),
                   market_filter={'leader': 'BTC/USDT', 'adx': 32.9, 'min_adx': 35})
    assert o['state'] == R.WAITING_MARKET_FILTER and '32.9' in o['blockers'][0]


def test_safe_and_stopped_and_stale_are_distinct():
    safe = R.describe({'bot_enabled': True, 'paper_mode': False,
                       'strategy_mode': 'adaptive', 'health_status': 'SAFE',
                       'safe_mode_reason': 'ORPHAN'}, _reg())
    assert safe['state'] == R.BLOCKED_SAFE
    stopped = R.describe({'bot_enabled': False, 'paper_mode': True,
                          'strategy_mode': 'adaptive', 'health_status': 'READY'}, _reg())
    assert stopped['state'] == R.STOPPED
    stale = R.describe({'bot_enabled': True, 'paper_mode': True,
                        'strategy_mode': 'adaptive', 'health_status': 'READY'}, _reg(),
                       heartbeat=datetime.now(timezone.utc) - timedelta(minutes=5))
    assert stale['state'] == R.STALE


def test_paper_is_never_called_live():
    o = R.describe({'bot_enabled': True, 'paper_mode': True,
                    'strategy_mode': 'adaptive', 'health_status': 'READY'}, _reg())
    assert o['state'] == R.PAPER_RUNNING


def _settings_snapshot(db, uid):
    st = db.get_user_settings(uid) or {}
    return {k: st.get(k) for k in ('paper_mode', 'bot_enabled', 'strategy_mode',
                                   'api_key_enc')}


def _settings_restore(db, uid, snap):
    db.update_user_settings(uid, **snap)


def test_runtime_status_endpoint_returns_explicit_blocker(client_for, env):
    snap = _settings_snapshot(env.db, env.alice_id)
    try:
        env.db.update_user_settings(env.alice_id, paper_mode=False,
                                    strategy_mode='supply_demand', bot_enabled=True)
        r = client_for(env.alice_id).get('/api/runtime_status')
        assert r.status_code == 200
        d = r.get_json()
        assert d['state'] in (R.BLOCKED_LIFECYCLE, R.NO_CONNECTION)
        assert d['entries_allowed'] is False
        assert d['strategy'] == 'supply_demand'
    finally:
        _settings_restore(env.db, env.alice_id, snap)


def test_runtime_status_endpoint_reports_published_market_filter(client_for, env):
    import json
    before, _ = L.load(env.db)
    snap = _settings_snapshot(env.db, env.alice_id)
    try:
        reg = {k: dict(v) for k, v in before.items()}
        reg['adaptive']['state'] = L.APPROVED_FOR_LIVE
        assert L.save(env.db, reg)
        env.db.update_user_settings(env.alice_id, paper_mode=False, api_key_enc='enc',
                                    strategy_mode='adaptive', bot_enabled=True)
        env.db.set_meta(f'adaptive_market:{env.alice_id}',
                        json.dumps({'leader': 'BTC/USDT', 'adx': 31.2, 'min_adx': 35}))
        d = client_for(env.alice_id).get('/api/runtime_status').get_json()
        assert d['state'] == R.WAITING_MARKET_FILTER
        assert d['entries_allowed'] is False and '31.2' in d['blockers'][0]
    finally:
        _settings_restore(env.db, env.alice_id, snap)
        L.save(env.db, before)


def test_paper_market_filter_is_reported_too():
    o = R.describe({'bot_enabled': True, 'paper_mode': True,
                    'strategy_mode': 'adaptive', 'health_status': 'READY'},
                   _reg(), market_filter={'leader': 'BTC/USDT', 'adx': 20, 'min_adx': 35})
    assert o['state'] == R.WAITING_MARKET_FILTER and not o['entries_allowed']
