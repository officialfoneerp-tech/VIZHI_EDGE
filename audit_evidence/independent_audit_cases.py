"""Defensive regression oracles against the pinned application.

These assert corrected behavior and deliberately fail wherever the defect is
present. All exchange responses are synthetic. All databases are disposable.
"""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import os
from secrets import token_urlsafe
from threading import Barrier
from types import SimpleNamespace

import pandas as pd
import pytest
from sqlalchemy import event
from sqlalchemy.engine import URL, make_url

from core import supply_demand as sd
from core.order_constraints import apply_order_rules, market_rules_from_ccxt
from core.user_runtime import UserRuntime
from database.db_handler import DBHandler
from database.models import DailyStats, Trade
from test_engine_loop_safety import engine
from test_paper_upgrades import PaperSD, market_df, resting_sig
from test_replay_integrity import CFG, StubStrategy, make
from tools import gold_oil_lab, load_test, strategy_matrix, strategy_replay
from tools.portfolio_sim import simulate

PAIR = 'TEST/USDT'


@pytest.fixture
def db(tmp_path):
    handle = DBHandler(f'sqlite:///{tmp_path / "audit.db"}')
    assert handle.create_user('sample@example.test', token_urlsafe(24))['ok']
    yield handle
    handle.engine.dispose()


def trade(db, paper=False, amount=2):
    row = db.log_trade({'user_id': 1, 'pair': PAIR, 'side': 'LONG',
                        'entry_price': 100, 'amount': amount, 'stop_loss': 95,
                        'take_profit': 120, 'is_paper': paper,
                        'strategy': 'supply_demand'})
    return row['id']


def test_F01_retried_close_has_one_ledger_posting(db):
    tid = trade(db)
    for _ in range(2):
        db.close_trade(tid, 95, -10, 'Test settlement')
    assert db.get_daily_loss(user_id=1) == -10
    assert db.get_daily_loss() == -10


def disposable_mariadb():
    url = os.environ.get('AUDIT_DEFECT_DB_URL')
    if not url:
        pytest.skip('requires the separate disposable audit MariaDB schema')
    target = make_url(url)
    assert (target.drivername, target.host, target.port, target.database) == (
        'mysql+pymysql', '127.0.0.1', 43367, 'vizhi_defect_test')
    return DBHandler(url)


def test_F02_distinct_concurrent_closes_preserve_both_ledger_postings():
    db = disposable_mariadb()
    session = db.get_session()
    session.query(Trade).delete()
    session.query(DailyStats).delete()
    session.commit()
    db.Session.remove()
    if not db.get_user(1):
        assert db.create_user('sample@example.test', token_urlsafe(24))['ok']
    ids = [trade(db), trade(db)]
    session = db.get_session()
    session.add(DailyStats(date=pd.Timestamp.now(tz='UTC').strftime('%Y-%m-%d'),
                           total_trades=0, winning_trades=0, losing_trades=0,
                           daily_pnl=0))
    session.commit()
    db.Session.remove()
    gate = Barrier(2)

    @event.listens_for(db.engine, 'after_cursor_execute')
    def rendezvous(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith('SELECT') and 'FROM daily_stats' in statement:
            gate.wait(timeout=8)

    try:
        with ThreadPoolExecutor(2) as pool:
            rows = list(pool.map(lambda tid: db.close_trade(tid, 95, -10), ids))
    finally:
        event.remove(db.engine, 'after_cursor_execute', rendezvous)
    assert all(rows)
    assert db.get_daily_loss(1) == -20
    assert db.get_daily_loss() == -20


class FlatVenue:
    dry_run = False

    def __init__(self, fills):
        self.fills = fills
        self.exchange = SimpleNamespace(fetch_my_trades=self.history)

    def history(self, *args, **kwargs):
        if isinstance(self.fills, Exception):
            raise self.fills
        return self.fills

    def fetch_positions_cached(self, **kwargs):
        return []

    def cancel_order(self, *args):
        return True


def settle(db, venue):
    return sd.run_live(PaperSD(resting_sig()), 1, db, {}, venue, 1000,
                       can_enter=False)


def test_F03_split_close_uses_fill_quantities_and_actual_fees(db):
    trade(db)
    fills = [
        {'id': 'x1', 'side': 'sell', 'price': 95, 'amount': 1,
         'fee': {'cost': 0.1, 'currency': 'USDT'}},
        {'id': 'x2', 'side': 'sell', 'price': 105, 'amount': 1,
         'fee': {'cost': 0.1, 'currency': 'USDT'}},
    ]
    settle(db, FlatVenue(fills))
    row = db.strategy_trades(1, 'supply_demand', False)[0]
    expected_exit = (95 * 1 + 105 * 1) / 2
    assert (row['exit_price'], row['pnl']) == pytest.approx((expected_exit, -0.2))


def test_F04_unavailable_fill_history_does_not_finalize_pnl(db):
    tid = trade(db)
    outcome = settle(db, FlatVenue(TimeoutError('simulated history outage')))
    assert any('closing fill' in err for err in outcome['errors'])
    assert db.get_daily_loss(1) == 0, (tid, outcome)


def test_F05_partial_reduction_preserves_lifecycle_pnl(db):
    tid = trade(db)
    db.update_open_amount(tid, 1)
    settle(db, FlatVenue([
        {'id': 'partial', 'side': 'sell', 'price': 110, 'amount': 1},
        {'id': 'last', 'side': 'sell', 'price': 95, 'amount': 1},
    ]))
    expected_gross = (110 - 100) + (95 - 100)
    expected_fees = (2 * 100 + 110 + 95) * sd.TAKER_FEE
    assert db.get_daily_loss(1) == pytest.approx(expected_gross - expected_fees)


def test_F06_live_drawdown_includes_open_mark_loss():
    rt = object.__new__(UserRuntime)
    rt.user_id = 1
    rt.paper = False
    rt.config = {'risk': {'max_drawdown_percent': 15}}
    rt.wallet_balance = 100
    db = SimpleNamespace(realized_pnl_curve=lambda *a, **k: [])
    assert rt.peak_drawdown_limit_reached(db, current_equity=80)


@pytest.mark.parametrize('step', [1.0, 2.0, 5.0])
def test_F07_tick_size_contract_sizing(step):
    from ccxt import TICK_SIZE
    from decimal import ROUND_FLOOR
    adapter = SimpleNamespace(precisionMode=TICK_SIZE,
                              market=lambda _: {'precision': {'amount': step},
                                                'limits': {'amount': {'min': step}},
                                                'contractSize': 0.01})
    rules = market_rules_from_ccxt(adapter, PAIR)
    ceiling = Decimal(str(step))
    mismatches = []
    for k in range(1, 60):
        requested = ceiling * (Decimal(k) / 8 + 1)
        expected = (requested / ceiling).to_integral_value(rounding=ROUND_FLOOR) * ceiling
        actual, ok, _ = apply_order_rules(float(requested), 100, rules)
        if not ok or Decimal(str(actual)) != expected:
            mismatches.append((requested, expected, actual))
    assert not mismatches, mismatches[:4]


def replay_fixture():
    df = make(300, stop_after=299)
    df[['open', 'close']] = 100.0
    df['low'], df['high'] = 99.5, 100.5
    df.loc[251, ['open', 'low', 'high', 'close']] = [80.0, 79.0, 101.0, 100.0]
    htf = df.rename(columns={'timestamp': 'dt'})
    return df, htf


def test_R01_matrix_labels_entry_at_observable_signal_close():
    df, htf = replay_fixture()
    t = strategy_matrix.replay_pair(StubStrategy(), 'supply_demand',
                                    df, htf, None, CFG, fee=0)[0]
    known_at = df.at[250, 'timestamp'] + pd.Timedelta(hours=1)
    assert pd.Timestamp(t['entry_dt']) >= known_at


@pytest.mark.parametrize('runner', ['matrix', 'single'])
def test_R02_replay_stop_gaps_use_open(runner):
    df, htf = replay_fixture()
    if runner == 'matrix':
        rows = strategy_matrix.replay_pair(StubStrategy(), 'supply_demand',
                                           df, htf, None, CFG, fee=0)
    else:
        rows, _ = strategy_replay.simulate_pair(StubStrategy(), df, htf, CFG, fee=0)
    assert rows[0]['exit'] == 80


def test_R03_leader_context_never_extends_past_decision():
    df, htf = replay_fixture()
    leader = df.copy()
    leader['ts'] += 48 * 3600 * 1000
    class ClockProbe(StubStrategy):
        observations = []

        def prepare_market(self, uid, market):
            self.leader_time = market['BTC/USDT']['df']['timestamp'].iloc[-1]

        def check_entry(self, uid, pair, window, **kw):
            self.observations.append((window['timestamp'].iloc[-1], self.leader_time))

    probe = ClockProbe()
    strategy_matrix.replay_pair(probe, 'adaptive', df, htf, leader, CFG, fee=0)
    assert probe.observations
    assert all(l <= t for t, l in probe.observations), probe.observations[:1]


def test_R04_research_funding_counts_unique_settlements():
    a = 3600_000
    rates = [(a, 0.001), (a, 0.001)]
    assert strategy_replay.funding_cost_r('LONG', 100, 5, 0, 2 * a, rates) == pytest.approx(.02)


def test_R05_gold_oil_gap_through_target_executes_at_open(monkeypatch):
    monkeypatch.setattr(gold_oil_lab, 'START_BAR', 0)
    frame = pd.DataFrame({'dt': pd.date_range('2026-01-01', periods=3, freq='4h', tz='UTC'),
                          'ema50': [101] * 3, 'ema200': [100] * 3,
                          'c': [105, 100, 101], 'o': [100, 100, 115],
                          'h': [106, 102, 116], 'l': [99, 99, 96],
                          'dc20h': [104, 200, 200], 'dc20l': [90] * 3})
    out = gold_oil_lab.simulate(frame, sl_pct=.03, tp_pct=.10, fee=0)
    assert out.iloc[0]['exit'] == 115


def test_R06_daily_loss_counts_first_settlement_of_utc_day():
    start = pd.Timestamp('2026-01-01T23:00:00Z')
    midnight = start + pd.Timedelta(hours=1)
    later = midnight + pd.Timedelta(hours=1)
    rows = [
        {'pair': 'A', 'side': 'LONG', 'entry': 100, 'risk0': 5, 'r': -1,
         'entry_dt': start, 'dt': midnight},
        {'pair': 'B', 'side': 'LONG', 'entry': 100, 'risk0': 5, 'r': 1,
         'entry_dt': midnight, 'dt': later},
    ]
    out = simulate(rows, start_equity=100, risk_pct=10,
                   daily_loss_limit_percent=5)
    assert out['rejected']['daily_loss'] == 1, out['dollar_metrics']


def test_V01_write_probe_counts_failed_close_as_error():
    db = SimpleNamespace(log_trade=lambda _: {'id': 1},
                         close_trade=lambda *a, **k: None)
    with pytest.raises(Exception):
        load_test.write_probe(db, 1)


def test_F08_same_paper_be_trigger_bar_cannot_retroactively_stop(db):
    tid = trade(db, paper=True)
    bars = market_df([98.0], [106.0], [104.0])
    with db.engine.begin() as conn:
        conn.execute(Trade.__table__.update().where(Trade.id == tid)
                     .values(entry_time=bars.at[0, 'timestamp'].to_pydatetime()))
    engine = PaperSD(resting_sig())
    market = {PAIR: {'df': bars}}
    # The stop becomes effective only after the trigger bar closes.
    assert sd.manage_paper(engine, 1, db, market, breakeven_at_r=1) == []
    assert db.get_open_trades(user_id=1, include_paper=True)[0].stop_loss == 100
    assert sd.manage_paper(engine, 1, db, market, breakeven_at_r=1) == []


def test_F09_failed_close_remains_unsettled(db, monkeypatch):
    tid = trade(db)
    db.update_stop_loss(tid, 95, 'recorded-stop')
    venue = FlatVenue([{'id': 'fill', 'side': 'sell', 'price': 95, 'amount': 2}])
    cancelled = []
    venue.cancel_order = lambda oid, pair: cancelled.append(oid)
    monkeypatch.setattr(db, 'close_trade', lambda *a, **k: None)
    result = settle(db, venue)
    assert db.get_open_trades(user_id=1)[0].id == tid
    assert result['reconciled'] == [], (result, cancelled)


def test_F10_engine_resumes_with_owned_break_even_order(db):
    tid = trade(db)
    assert db.set_be_stop_order_id(tid, 'replacement-stop')
    rt = object.__new__(UserRuntime)
    rt.user_id = 1
    rt.exchange = SimpleNamespace(normalize_symbol=lambda x: x,
                                  fetch_positions_cached=lambda **_: [])
    rt._fetch_open_regular_orders = lambda: []
    rt._fetch_open_algo_orders = lambda: [{'algoId': 'replacement-stop', 'symbol': PAIR}]
    assert rt._account_orphans(db) == ([], [])


def test_R07_funding_coverage_checks_unique_events():
    from tools.momentum_lab import audit_funding
    interval = 8 * 3600_000
    rows = [(i * interval, .001) for i in range(8)]
    rows.append(rows[3])
    coverage = audit_funding(PAIR, rows, 0, 7 * interval)
    assert not coverage['complete'], coverage


def test_R08_walkforward_forwards_requested_warmup(monkeypatch):
    from tools import adaptive_walkforward
    observations = []
    monkeypatch.setattr(adaptive_walkforward, 'replay_pair',
                        lambda *a, **kw: observations.append(kw.get('warm', 250)) or [])
    df, htf = replay_fixture()
    adaptive_walkforward._fold_trades(object(), CFG, PAIR, df, htf, None,
                                       [], 0, 120, 260, warm=100)
    assert observations == [100]


def test_V02_restore_rejects_unverified_post_import_counts(tmp_path, monkeypatch):
    import gzip
    from tools import restore_db
    dump = tmp_path / 'sample.sql.gz'
    with gzip.open(dump, 'wb') as f:
        f.write(b'CREATE TABLE `trades` (id INT);\n-- Dump completed\n')
    responses = iter([
        SimpleNamespace(returncode=0, stdout='1\n'),
        SimpleNamespace(returncode=0, stdout=b''),
        SimpleNamespace(returncode=1, stdout=''),
    ])
    with pytest.raises(RuntimeError):
        url = URL.create('mysql', username='fixture', host='127.0.0.1',
                         database='vizhi_restore_test')
        restore_db.restore(dump, url.render_as_string(), yes=True, run=lambda *a, **k: next(responses))


def test_F11_bracket_id_write_failure_cannot_report_success(db):
    from test_live_safety import FakeExchange
    tid = trade(db)
    venue = FakeExchange(positions=[{'symbol': PAIR, 'contracts': 2}])
    venue.exchange.fetch_my_trades = lambda *a, **k: []

    @event.listens_for(db.engine, 'before_cursor_execute')
    def reject_id(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith('UPDATE trades SET') and 'stop_order_id' in statement:
            raise RuntimeError('simulated stop ID persistence failure')

    try:
        result = settle(db, venue)
    finally:
        event.remove(db.engine, 'before_cursor_execute', reject_id)
    row, = db.get_open_trades(user_id=1)
    assert row.id == tid
    assert row.stop_order_id is not None or not result['bracketed'], result


def test_F12_other_strategy_owns_account_pair(db):
    from test_live_entry_safety import FakeExchange, market, signal, strategy
    pair = 'AAA/USDT'
    row = db.log_trade({'user_id': 1, 'pair': pair, 'side': 'LONG', 'amount': 10,
                        'entry_price': 1.0, 'stop_loss': .95, 'take_profit': 1.1,
                        'strategy': 'supply_demand_v2', 'is_paper': False})
    assert row
    ex = FakeExchange()
    ex.fetch_positions_cached = lambda **kw: [{'symbol': pair, 'contracts': 10}]
    result = sd.run_live(strategy({pair: signal(1.0, 0.975)}), 1, db,
                         market([pair]), ex, 100, strategy_name='supply_demand',
                         min_notional=5, max_open=3)
    assert not result['placed'], result


def test_F13_live_ledger_includes_signed_funding_cashflow(db):
    tid = trade(db)
    venue = FlatVenue([{'id': 'exit', 'side': 'sell', 'price': 100, 'amount': 2,
                        'fee': {'cost': .1, 'currency': 'USDT'}}])
    venue.exchange.fetch_funding_history = lambda *a, **k: [
        {'id': 'settle-1', 'symbol': PAIR, 'amount': -3.0, 'currency': 'USDT'}]
    settle(db, venue)
    row, = db.strategy_trades(1, 'supply_demand', False)
    assert row['id'] == tid
    assert row['pnl'] == pytest.approx(-3.20)


def test_F14_equity_query_failure_cannot_restore_starting_stake(db):
    tid = trade(db, paper=True)
    db.close_trade(tid, 95, -10)
    assert db.paper_momentum_equity(1, 100, 'supply_demand') == 90

    @event.listens_for(db.engine, 'before_cursor_execute')
    def unavailable(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith('SELECT') and 'FROM trades' in statement:
            raise RuntimeError('simulated failed query')

    try:
        with pytest.raises(RuntimeError):
            db.paper_momentum_equity(1, 100, 'supply_demand')
    finally:
        event.remove(db.engine, 'before_cursor_execute', unavailable)


def test_F15_early_fill_recovery_protects_even_if_promotion_fails(db, monkeypatch):
    from test_live_safety import FakeExchange
    pending = db.create_pending({'user_id': 1, 'pair': PAIR, 'side': 'LONG',
                                 'entry_price': 100, 'amount': 2, 'stop_loss': 95,
                                 'take_profit': 120, 'strategy': 'supply_demand'})
    db.set_entry_order_id(pending['id'], 'test-entry')
    venue = FakeExchange(positions=[{'symbol': PAIR, 'contracts': 2}],
                         entry_status=('closed', 2, 100))
    monkeypatch.setattr(db, 'promote_pending', lambda *a, **k: None)
    result = settle(db, venue)
    assert result['safe_mode_trigger'] or any(
        c[0] in ('sl', 'close_position') for c in venue.calls), result


def test_R09_gold_oil_paper_uses_gap_execution(db, monkeypatch):
    from core.gold_oil import GoldOil, manage_paper
    fixture = db.log_trade({'user_id': 1, 'pair': PAIR, 'side': 'LONG',
                            'entry_price': 100, 'amount': 1, 'stop_loss': 97,
                            'take_profit': 110, 'is_paper': True, 'strategy': 'gold_oil'})
    bars = market_df([79.0], [86.0], [80.0])
    bars['timestamp'] = bars['timestamp'].dt.tz_localize('UTC')
    with db.engine.begin() as conn:
        conn.execute(Trade.__table__.update().where(Trade.id == fixture['id'])
                     .values(entry_time=bars.at[0, 'timestamp'].to_pydatetime()))
    model = GoldOil({})
    monkeypatch.setattr(model, 'candles', lambda *a: bars)
    manage_paper(model, 1, db, object())
    row, = db.strategy_trades(1, 'gold_oil', True)
    assert row['exit_price'] == 80


def test_R10_gold_oil_candles_do_not_reuse_expired_context():
    from core.gold_oil import GoldOil
    now = pd.Timestamp.now(tz='UTC').floor('4h')
    market = SimpleNamespace(exchange_id='local-test',
                             fetch_ohlcv=lambda *a, **k: [
                                 [int((now - pd.Timedelta(hours=4)).timestamp() * 1000),
                                  100, 102, 98, 101, 100]])
    model = GoldOil({})
    assert len(model.candles(market, PAIR)) == 1
    key = model._cache_key(market, PAIR)
    model._cache[key] = (0, model._cache[key][1])
    market.fetch_ohlcv = lambda *a, **k: None
    assert model.candles(market, PAIR) is None


def test_V03_risk_status_publishes_for_primary_strategy(engine, monkeypatch, caplog):
    from test_engine_loop_safety import NoUsers, StubExchange
    st = {'paper_mode': True, 'strategy_mode': 'supply_demand', 'bot_enabled': True}
    rt = SimpleNamespace(user_id=1, settings=st, can_enter=False,
                         startup_preflight_complete=True, health_status='READY',
                         risk_percent=2, paper=True, exchange=StubExchange(),
                         config={'risk': {}}, reconcile_startup=lambda *a, **k: None,
                         reconcile_cycle=lambda *a, **k: True,
                         refresh_balances=lambda: None,
                         peak_drawdown_limit_reached=lambda *a, **k: False)
    monkeypatch.setattr(NoUsers, 'sync', lambda *a: [rt])
    monkeypatch.setattr(DBHandler, 'get_user_settings', lambda *a: st)
    db, _ = engine(False)
    assert db.heartbeats > 0
    assert not any('cycle failed' in r.message for r in caplog.records)
    assert db.get_meta('entry_risk:1') is not None


def test_V04_approved_fingerprint_covers_shared_risk_implementation():
    from core.strategy_lifecycle import SOURCE_FILES
    assert 'core/order_constraints.py' in SOURCE_FILES['supply_demand']


def test_V05_mariadb_persists_legitimate_lifecycle_transition():
    from core import strategy_lifecycle as lc
    from database.models import BotState
    from sqlalchemy import delete
    db = disposable_mariadb()
    with db.engine.begin() as conn:
        conn.execute(delete(BotState).where(BotState.key == lc.KEY))
    ok, _, reason = lc.transition(db, 'adaptive', lc.SUSPENDED,
                                  {'id': 1, 'role': 'admin'}, 'Synthetic suspension drill')
    assert ok, reason
    registry, error = lc.load(db)
    assert error is None and lc.state_of(registry, 'adaptive') == lc.SUSPENDED


def test_F16_payment_confirmation_can_retry_after_grant_failure(db, monkeypatch):
    from dashboard import accounts
    from database.models import Subscription
    when = pd.Timestamp.now(tz='UTC').to_pydatetime()
    session = db.get_session()
    row = Subscription(user_id=1, plan='monthly', status='pending',
                       started_at=when, expires_at=when, notes='payment method=binance ref=fixture1')
    session.add(row)
    session.commit()
    pid = row.id
    db.Session.remove()
    monkeypatch.setattr(accounts, 'grant_paid', lambda *a, **k: False)
    assert not accounts.decide_payment(db, pid, 'confirm', 1)['ok']
    monkeypatch.setattr(accounts, 'grant_paid', lambda *a, **k: True)
    assert accounts.decide_payment(db, pid, 'confirm', 1)['ok']


def test_R11_holdout_uses_both_ends_of_the_window(tmp_path, monkeypatch):
    import json
    from tools import holdout_eval
    a = pd.Timestamp('2026-01-01T00:00Z')
    rows = [{'entry_dt': str(a + pd.Timedelta(hours=h)),
             'r': r, 'bars': 1} for h, r in [(-1, 100), (1, 2), (12, -1)]]
    fixture = {'generated': str(a + pd.Timedelta(hours=20)), 'bars': 20,
               'strategies': {'audit': {'trades': rows}}}
    src, dst = tmp_path / 'in.json', tmp_path / 'out.json'
    src.write_text(json.dumps(fixture))
    monkeypatch.setattr('sys.argv', ['holdout_eval', '--input', str(src),
                                    '--holdout-hours', '10', '--json', str(dst)])
    assert holdout_eval.main() == 0
    result = json.loads(dst.read_text())['strategies']['audit']['holdout']
    assert result['n'] == 1 and result['tot'] == 2, result


def test_F17_paper_uses_base_units_against_native_contract_minimum(db):
    sig = resting_sig(entry=100, stop=95, tp=120)
    engine = PaperSD(sig)
    engine.entry_fill_or_cancel = True
    # $100 at 2% risk gives 0.4 base at a $5 stop distance. At 0.1 base
    # each that is exactly four contracts, and exceeds the two-contract floor.
    venue_rules = {'min_amount': 2, 'amount_step': 1, 'min_cost': 0,
                   'contract_size': .1, 'active': True}
    outcome = sd.run_paper(engine, 1, db,
                           {PAIR: {'df': market_df([99], [101], [100])}},
                           100, margin_leverage=10, strategy_name='supply_demand',
                           market_rules={PAIR: venue_rules})
    assert len(outcome['opened']) == 1, outcome
    row, = db.get_open_trades(user_id=1, include_paper=True)
    assert row.amount == pytest.approx(.4)


def test_V06_mariadb_keeps_full_risk_status_snapshot():
    import json
    db = disposable_mariadb()
    risk = {'daily_loss_limit_percent': 10, 'max_drawdown_percent': 15,
            'max_open_trades': 3, 'risk_per_trade_percent': 2,
            'daily_loss_limit_reached': False, 'losing_streak_reached': False,
            'peak_drawdown_limit_reached': False, 'published_at': '2026-12-04T21:30:00+00:00'}
    db.set_meta('entry_risk:198', json.dumps(risk))
    assert db.get_meta('entry_risk:198') == json.dumps(risk)


def test_F18_paper_restart_replays_candles_after_historical_fill(db):
    row = db.create_pending({'user_id': 1, 'pair': PAIR, 'side': 'LONG',
                             'entry_price': 100, 'amount': 2, 'stop_loss': 95,
                             'take_profit': 120, 'strategy': 'supply_demand',
                             'is_paper': True})
    bars = market_df([99.0, 90.0], [101.0, 101.0], [100.0, 94.0])
    with db.engine.begin() as conn:
        conn.execute(Trade.__table__.update().where(Trade.id == row['id'])
                     .values(entry_time=bars.at[0, 'timestamp'].to_pydatetime()))
    engine = PaperSD(resting_sig())
    engine.entry_ttl_bars = 3
    sd.manage_paper(engine, 1, db, {PAIR: {'df': bars}})
    with db.engine.connect() as conn:
        actual = conn.execute(Trade.__table__.select().where(Trade.id == row['id'])).one()
    assert (actual.status, actual.exit_price) == ('CLOSED', 95), actual


def test_F19_strategy_track_uses_original_stop_for_r(db):
    tid = trade(db, paper=True)
    db.update_stop_loss(tid, 100)
    db.close_trade(tid, 105, 10)
    row, = db.strategy_trades(1, 'supply_demand', True)
    assert row['r_multiple'] == pytest.approx(1.0)


def test_F20_roster_outage_preserves_management_and_holds_entries():
    from core.user_runtime import RuntimeRegistry

    def roster_unavailable():
        raise TimeoutError('disposable roster read fault')

    runtime = SimpleNamespace(can_enter=True, pro=True)
    registry = object.__new__(RuntimeRegistry)
    registry._runtimes = {1: runtime}
    db = SimpleNamespace(list_trading_roster=roster_unavailable)
    assert registry.sync(db) == [runtime]
    assert runtime.can_enter is False
