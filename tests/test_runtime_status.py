"""Runtime status must distinguish heartbeat, management, waiting and blocks."""
from datetime import datetime, timedelta, timezone

from core import runtime_status as R
from core import strategy_lifecycle as L


def _hb(seconds=0):
    return datetime.now(timezone.utc) - timedelta(seconds=seconds)


def _reg(**states):
    reg = L.defaults()
    for k, v in states.items():
        reg[k]['state'] = v
        if v == L.APPROVED_FOR_LIVE:
            reg[k]['code_sha256'] = L.code_fingerprint(k)
            reg[k]['config_sha256'] = L.config_fingerprint()
    return reg


def _settings(**kw):
    base = {'bot_enabled': True, 'paper_mode': False,
            'strategy_mode': 'supply_demand', 'health_status': 'READY'}
    base.update(kw)
    return base


def test_live_rejected_strategy_is_blocked_not_running():
    o = R.describe(_settings(), _reg(supply_demand=L.REJECTED), heartbeat=_hb())
    assert o['state'] == R.BLOCKED_LIFECYCLE and not o['entries_allowed']


def test_approved_live_waits_for_signal():
    o = R.describe(_settings(strategy_mode='adaptive'),
                   _reg(adaptive=L.APPROVED_FOR_LIVE), heartbeat=_hb())
    assert o['state'] == R.WAITING_SIGNAL and o['entries_allowed']


def test_market_filter_is_explained():
    o = R.describe(_settings(strategy_mode='adaptive'),
                   _reg(adaptive=L.APPROVED_FOR_LIVE), heartbeat=_hb(),
                   market_filter={'leader': 'BTC/USDT', 'adx': 32.9, 'min_adx': 35})
    assert o['state'] == R.WAITING_MARKET_FILTER and '32.9' in o['blockers'][0]


def test_safe_and_stopped_and_stale_are_distinct():
    safe = R.describe(_settings(health_status='SAFE', safe_mode_reason='ORPHAN'),
                      _reg(), heartbeat=_hb())
    assert safe['state'] == R.BLOCKED_SAFE
    stopped = R.describe(_settings(paper_mode=True, bot_enabled=False),
                         _reg(), heartbeat=_hb())
    assert stopped['state'] == R.STOPPED
    stale = R.describe(_settings(paper_mode=True), _reg(), heartbeat=_hb(300))
    assert stale['state'] == R.STALE and not stale['entries_allowed']


def test_paper_is_never_called_live():
    o = R.describe(_settings(paper_mode=True, strategy_mode='adaptive'),
                   _reg(), heartbeat=_hb())
    assert o['state'] == R.PAPER_RUNNING


def test_missing_heartbeat_can_never_be_healthy():
    for paper in (True, False):
        o = R.describe(_settings(paper_mode=paper, strategy_mode='adaptive'),
                       _reg(adaptive=L.APPROVED_FOR_LIVE), heartbeat=None)
        assert o['state'] == R.HEARTBEAT_MISSING and not o['entries_allowed']
        assert 'heartbeat' in o['blockers'][0]


def test_invalid_and_future_heartbeat_are_blocked():
    bad = R.describe(_settings(), _reg(), heartbeat='not-a-time')
    assert bad['state'] == R.HEARTBEAT_INVALID and not bad['entries_allowed']
    future = R.describe(_settings(), _reg(),
                        heartbeat=datetime.now(timezone.utc) + timedelta(minutes=10))
    assert future['state'] == R.HEARTBEAT_INVALID and not future['entries_allowed']


def test_risk_restrictions_block_entries_and_are_reported():
    o = R.describe(_settings(), _reg(supply_demand=L.APPROVED_FOR_LIVE),
                   heartbeat=_hb(),
                   risk={'daily_loss_limit_reached': False,
                         'losing_streak_reached': False,
                         'peak_drawdown_limit_reached': True,
                         'daily_loss_limit_percent': 10.0,
                         'max_drawdown_percent': 15.0,
                         'drawdown_pct': 16.4,
                         'max_open_trades': 3,
                         'risk_per_trade_percent': 2.0,
                         'published_at': _hb().isoformat()})
    assert o['state'] == R.BLOCKED_RISK and not o['entries_allowed']
    assert 'drawdown' in o['blockers'][0] and '16.40%' in o['blockers'][0]
    assert o['restrictions']['max_drawdown_percent'] == 15.0
    assert o['restrictions']['max_open_trades'] == 3


def _settings_snapshot(db, uid):
    st = db.get_user_settings(uid) or {}
    return {k: st.get(k) for k in ('paper_mode', 'bot_enabled', 'strategy_mode',
                                   'api_key_enc')}


def _settings_restore(db, uid, snap):
    db.update_user_settings(uid, **snap)


def _fresh_heartbeat(db):
    db.set_meta('last_heartbeat', datetime.now(timezone.utc).isoformat())


def test_runtime_status_endpoint_returns_explicit_blocker(client_for, env):
    snap = _settings_snapshot(env.db, env.alice_id)
    try:
        _fresh_heartbeat(env.db)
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
        reg['adaptive']['code_sha256'] = L.code_fingerprint('adaptive')
        reg['adaptive']['config_sha256'] = L.config_fingerprint()
        assert L.save(env.db, reg)
        _fresh_heartbeat(env.db)
        env.db.update_user_settings(env.alice_id, paper_mode=False, api_key_enc='enc',
                                    strategy_mode='adaptive', bot_enabled=True)
        env.db.set_meta(f'adaptive_market:{env.alice_id}',
                        json.dumps({'leader': 'BTC/USDT', 'adx': 31.2, 'min_adx': 35}))
        env.db.set_meta(f'entry_risk:{env.alice_id}', json.dumps(
            {'daily_loss_limit_reached': False, 'losing_streak_reached': False,
             'peak_drawdown_limit_reached': False, 'max_drawdown_percent': 15.0,
             'max_open_trades': 3, 'risk_per_trade_percent': 2.0,
             'published_at': datetime.now(timezone.utc).isoformat()}))
        d = client_for(env.alice_id).get('/api/runtime_status').get_json()
        assert d['state'] == R.WAITING_MARKET_FILTER
        assert d['entries_allowed'] is False and '31.2' in d['blockers'][0]
    finally:
        _settings_restore(env.db, env.alice_id, snap)
        L.save(env.db, before)


def test_paper_market_filter_is_reported_too():
    o = R.describe(_settings(paper_mode=True, strategy_mode='adaptive'),
                   _reg(), heartbeat=_hb(),
                   market_filter={'leader': 'BTC/USDT', 'adx': 20, 'min_adx': 35})
    assert o['state'] == R.WAITING_MARKET_FILTER and not o['entries_allowed']


def test_stale_heartbeat_blocks_even_with_open_positions():
    o = R.describe(_settings(strategy_mode='adaptive'),
                   _reg(adaptive=L.APPROVED_FOR_LIVE), heartbeat=_hb(600),
                   open_count=2)
    assert o['state'] == R.STALE and not o['entries_allowed']


def test_unpublished_risk_state_is_not_healthy():
    o = R.describe(_settings(), _reg(supply_demand=L.APPROVED_FOR_LIVE),
                   heartbeat=_hb(), risk={'error': 'engine has not published'})
    assert o['state'] == R.BLOCKED_RISK and not o['entries_allowed']
    assert o['restrictions']['daily_loss_limit_reached'] is False


def test_stale_and_missing_risk_timestamps_fail_closed():
    base = {'daily_loss_limit_reached': False,
            'peak_drawdown_limit_reached': False}
    missing = R.describe(_settings(), _reg(supply_demand=L.APPROVED_FOR_LIVE),
                         heartbeat=_hb(), risk=dict(base))
    assert missing['state'] == R.BLOCKED_RISK and 'timestamp' in missing['blockers'][0]
    old = dict(base, published_at=_hb(900).isoformat())
    stale = R.describe(_settings(), _reg(supply_demand=L.APPROVED_FOR_LIVE),
                       heartbeat=_hb(), risk=old)
    assert stale['state'] == R.BLOCKED_RISK and 'stale' in stale['blockers'][0]
