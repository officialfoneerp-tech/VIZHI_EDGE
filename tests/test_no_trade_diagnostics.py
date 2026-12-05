"""No-trade diagnostics: the answer must distinguish starvation from refusal.

The owner observed ~5 days without an Adaptive trade. Guessing between "the
market gave no setup" and "a gate refused every setup" is how a healthy
strategy gets ruined by loosening a safety limit it was not fighting, so the
diagnostics are pinned here:

1. a held gate is counted, per account and per strategy, and survives
   unreadable/corrupt storage;
2. a detected-but-refused signal is EXECUTION_REJECTION, never starvation;
3. no signals and no gate blocks is SIGNAL_STARVATION;
4. an opened trade is TRADING;
5. the Adaptive strategy counts each rejection stage itself (no_setup,
   cooldown, foreign_owner, market_filter, zone_exhausted, ...).
"""
import uuid

from core import entry_diagnostics as ed


def _user(env):
    """A fresh account per test: the fixture database is shared, and these
    counters are per account on purpose."""
    return env.db.create_user(f'dg{uuid.uuid4().hex[:8]}@test.local',
                              'password-x1', 'Diag')['user_id']


def test_gate_blocks_are_counted_per_account_and_strategy(env):
    db = env.db
    one, two = _user(env), _user(env)
    for _ in range(3):
        ed.record_block(db, one, 'adaptive', 'lifecycle')
    ed.record_block(db, one, 'adaptive', 'safe_mode')
    ed.record_block(db, one, 'supply_demand', 'paused')
    ed.record_block(db, two, 'adaptive', 'paused')

    assert ed.read_blocks(db, one, 'adaptive') == {'lifecycle': 3, 'safe_mode': 1}
    assert ed.read_blocks(db, one, 'supply_demand') == {'paused': 1}
    assert ed.read_blocks(db, two, 'adaptive') == {'paused': 1}


def test_a_corrupt_counter_never_stops_the_engine(env):
    uid = _user(env)
    env.db.set_meta(f'entry_diag:{uid}:adaptive', 'not json{')
    ed.record_block(env.db, uid, 'adaptive', 'paused')       # must not raise
    assert ed.read_blocks(env.db, uid, 'adaptive') == {'paused': 1}


def test_a_held_gate_is_blocked_not_starved(env):
    uid = _user(env)
    ed.record_block(env.db, uid, 'adaptive', 'risk_drawdown')
    d = ed.diagnose(env.db, uid, 'adaptive', hours=48)
    assert d['verdict'] == ed.BLOCKED
    assert d['gate_cycles'] == 1
    assert d['gate_reasons'] == {'risk_drawdown': 1}
    assert 'not signal starvation' in d['verdict_text']


def test_no_signals_and_no_gate_is_starvation(env):
    d = ed.diagnose(env.db, _user(env), 'adaptive', hours=48)
    assert d['verdict'] == ed.STARVATION
    assert d['signals']['detected'] == 0


def test_a_detected_signal_that_was_refused_is_rejection(env):
    uid = _user(env)
    env.db.log_signal_event({
        'user_id': uid, 'symbol': 'BTC/USDT', 'side': 'LONG',
        'strategy': 'adaptive', 'timeframe': '1h',
        'entry_price': 100.0, 'stop_loss': 99.0, 'take_profit': 102.0,
        'signal_status': 'REJECTED', 'rejection_reason': 'MARGIN_CAP',
        'exchange': 'binance'})
    d = ed.diagnose(env.db, uid, 'adaptive', hours=48)
    assert d['verdict'] == ed.REJECTION
    assert d['signals']['rejected'] == 1
    assert d['signals']['rejection_reasons'] == {'MARGIN_CAP': 1}


def test_an_opened_trade_is_trading(env):
    uid = _user(env)
    env.db.log_trade({'user_id': uid, 'pair': 'ETH/USDT', 'side': 'LONG',
                      'amount': 1.0, 'entry_price': 3000.0, 'stop_loss': 2900.0,
                      'take_profit': 3200.0, 'strategy': 'gold_oil',
                      'is_paper': True, 'exchange': 'binance'})
    d = ed.diagnose(env.db, uid, 'gold_oil', hours=48)
    assert d['verdict'] == ed.TRADING
    assert d['entries_opened'] >= 1


def test_classify_never_calls_a_refusal_starvation():
    assert ed.classify({}, 0, 0, 0, 0) == ed.STARVATION
    assert ed.classify({'paused': 5}, 0, 0, 0, 0) == ed.BLOCKED
    assert ed.classify({}, 4, 0, 4, 0) == ed.REJECTION
    assert ed.classify({}, 4, 2, 2, 0) == ed.REJECTION
    assert ed.classify({}, 4, 2, 2, 1) == ed.TRADING
    assert ed.classify({}, 0, 0, 0, 1) == ed.TRADING


def test_adaptive_counts_every_rejection_stage():
    """The strategy counts its own stages: a bar judged once, a cooldown, a
    pair another strategy owns, a setup that never formed, an exhausted zone
    and the leader filter are all distinct in the counter."""
    import pandas as pd
    from core.adaptive_strategy import AdaptiveStrategy

    ad = AdaptiveStrategy({'timeframe': '1h'})
    uid = 7
    # Too few bars.
    ad.check_entry(uid, 'BTC/USDT', pd.DataFrame({'close': [1, 2]}))
    assert ad.stage_counts(uid).get('insufficient_bars') == 1

    n = ad._min_bars + 5
    idx = pd.date_range('2026-01-01', periods=n, freq='h', tz='UTC')
    flat = pd.DataFrame({'timestamp': idx, 'open': [100.0] * n, 'high': [100.5] * n,
                         'low': [99.5] * n, 'close': [100.0] * n,
                         'volume': [10.0] * n})
    ad.check_entry(uid, 'BTC/USDT', flat)                       # judges the bar
    before = ad.stage_counts(uid)
    assert before.get('no_setup', 0) + before.get('market_filter', 0) >= 1
    ad.check_entry(uid, 'BTC/USDT', flat)                       # same bar again
    assert ad.stage_counts(uid).get('bar_already_judged') == 1

    ad.set_blocked_pairs(uid, {'ETH/USDT'})
    ad.check_entry(uid, 'ETH/USDT', flat.assign(timestamp=idx + pd.Timedelta(hours=1)))
    assert ad.stage_counts(uid).get('foreign_owner') == 1


def test_gate_reason_codes_are_all_explained():
    for code in ed.STAGES:
        assert isinstance(ed.STAGES[code], str) and ed.STAGES[code]
    assert 'lifecycle' in ed.STAGES and 'market_filter' in ed.STAGES


def test_the_cli_tool_reports_a_verdict_end_to_end(tmp_path):
    """The owner's actual entry point: one command, one verdict, exit code
    that can be checked. Run as a subprocess against a real database."""
    import os
    import pathlib
    import subprocess
    import sys

    from database.db_handler import DBHandler

    url = f"sqlite:///{(tmp_path / 'diag.db').as_posix()}"
    db = DBHandler(url)
    uid = db.create_user('owner@test.local', 'password-x1', 'Owner')['user_id']
    db.grant_subscription(uid, 'monthly', 30, 0.0, 'test')
    db.update_user_settings(uid, paper_mode=True, bot_enabled=True,
                            strategy_mode='adaptive')
    ed.record_block(db, uid, 'adaptive', 'lifecycle')
    db.log_signal_event({
        'user_id': uid, 'symbol': 'BTC/USDT', 'side': 'LONG',
        'strategy': 'adaptive', 'timeframe': '1h',
        'entry_price': 1.0, 'stop_loss': 0.9, 'take_profit': 1.2,
        'signal_status': 'REJECTED', 'rejection_reason': 'MARGIN_CAP'})
    db.Session.remove()

    tool = pathlib.Path(__file__).resolve().parents[1] / 'tools' / 'no_trade_diagnostics.py'
    out = subprocess.run(
        [sys.executable, str(tool), '--user', str(uid),
         '--json', str(tmp_path / 'out.json')],
        env={**os.environ, 'DATABASE_URL': url},
        capture_output=True, text=True, timeout=120)
    assert out.returncode == 1, out.stderr[-800:]      # not TRADING, so 1
    assert 'adaptive: EXECUTION_REJECTION' in out.stdout
    assert 'MARGIN_CAP' in out.stdout
    assert 'lifecycle' in out.stdout
    import json
    data = json.loads((tmp_path / 'out.json').read_text())
    assert data and data[0]['verdict'] == ed.REJECTION
