"""Gold & Oil strategy — offline tests.

The strategy is its own engine: 4h Donchian-20 breakout with an EMA50/200
trend filter, fixed SL 3%. TP is 6% in the shipped config (tuned 10 -> 6 on
the 2026-11-27 lab sweep); the geometry tests below still pin a 3%/10% set so
the stop/target formula itself is verified independently of that tuning.
Paper only in this release. Nothing here
touches Supply & Demand.
"""
import pathlib

import pandas as pd
import pytest
import yaml

from core.gold_oil import GoldOil, run_paper, manage_paper

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _ms(ts):
    return int(pd.Timestamp(ts).timestamp() * 1000)


def make_bars(n=320, step=0.2, end_hours_ago=4):
    """Ascending 4h bars ending on the last CLOSED bar."""
    end = pd.Timestamp.now(tz='UTC').floor('4h') - pd.Timedelta(hours=end_hours_ago)
    rows = []
    for i in range(n):
        ts = end - pd.Timedelta(hours=4 * (n - 1 - i))
        p = 100.0 + i * step
        if step >= 0:
            rows.append([_ms(ts), p, p + 0.1, p - 0.3, p + 0.05, 1.0])
        else:
            rows.append([_ms(ts), p, p + 0.3, p - 0.1, p - 0.05, 1.0])
    return rows


class FakeExchange:
    exchange_id = 'gateio'

    def __init__(self, bars, user_id=1):
        self.bars = bars
        self.user_id = user_id
        self.calls = 0
        self.tickers = 0

    def fetch_ohlcv(self, pair, timeframe='4h', since=None, limit=None):
        self.calls += 1
        return list(self.bars)

    def fetch_ticker(self, pair):
        self.tickers += 1
        return {'last': self.bars[-1][4]}

    def _calculate_dynamic_leverage(self, _):
        return 10.0


def engine(**over):
    cfg = {
        'gold_oil': {
            'enabled': True,
            'pairs': ['XAU/USDT', 'CL/USDT'],
            'timeframe': '4h',
            'breakout_bars': 20,
            'trend_ema_fast': 50,
            'trend_ema_slow': 200,
            'sl_pct': 3.0,
            'tp_pct': 10.0,
            'risk_per_trade_percent': 1.0,
            'max_open_trades': 2,
            'paper_start_equity': 100.0,
            'cooldown_bars': 1,
            'paper_only': True,
            'live_enabled': False,
            'cache_seconds': 0,
        }
    }
    cfg['gold_oil'].update(over)
    return GoldOil(cfg)


# ---- config / separation -------------------------------------------------

def test_shipped_config_is_paper_only_and_gold_oil_has_its_own_section():
    cfg = yaml.safe_load((ROOT / 'config.yaml').read_text())
    go = cfg['gold_oil']
    assert go['pairs'] == ['XAU/USDT', 'CL/USDT']
    # TP tuned 10 -> 6 on the 2026-11-27 lab sweep (see config.yaml).
    assert go['sl_pct'] == 3.0 and go['tp_pct'] == 6.0
    assert go['timeframe'] == '4h'
    assert go['paper_only'] is True and go['live_enabled'] is False
    assert go['risk_per_trade_percent'] == 1.0


def test_engine_and_dashboard_sets_keep_gold_oil_paper_only():
    import ast

    def sets(path):
        out = {}
        for node in ast.parse(path.read_text(encoding='utf-8')).body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) \
                    and node.targets[0].id in ('LIVE_OPT_IN_STRATEGIES', 'LIVE_ENABLED_STRATEGIES'):
                out[node.targets[0].id] = set(ast.literal_eval(node.value.args[0]))
        return out

    engine_sets = sets(ROOT / 'main.py')
    dashboard_sets = sets(ROOT / 'dashboard/app.py')
    assert engine_sets == dashboard_sets
    assert 'gold_oil' in engine_sets['LIVE_OPT_IN_STRATEGIES']
    assert 'gold_oil' not in engine_sets['LIVE_ENABLED_STRATEGIES']


def test_dashboard_offers_it_as_paper_only():
    import ast
    tree = ast.parse((ROOT / 'dashboard/app.py').read_text(encoding='utf-8'))
    strategies = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id == 'STRATEGIES':
            strategies = ast.literal_eval(node.value)
    assert strategies['gold_oil']['paper_only'] is True
    assert 'XAU' in strategies['gold_oil']['blurb']


# ---- signals -------------------------------------------------------------

def test_uptrend_breakout_is_a_long_with_exact_3_and_10_percent():
    e = engine()
    ex = FakeExchange(make_bars())
    df = e.candles(ex, 'XAU/USDT')
    sig = e.check_entry(1, 'XAU/USDT', df)
    assert sig and sig['side'] == 'LONG'
    entry = sig['entry_price']
    assert sig['stop_loss'] == pytest.approx(entry * 0.97)
    assert sig['take_profit'] == pytest.approx(entry * 1.10)
    assert sig['reward'] / sig['risk'] == pytest.approx(10 / 3, rel=1e-6)


def test_downtrend_breakout_is_a_short():
    e = engine()
    ex = FakeExchange(make_bars(step=-0.2))
    sig = e.check_entry(2, 'XAU/USDT', e.candles(ex, 'XAU/USDT'))
    assert sig and sig['side'] == 'SHORT'
    entry = sig['entry_price']
    assert sig['stop_loss'] == pytest.approx(entry * 1.03)
    assert sig['take_profit'] == pytest.approx(entry * 0.90)


def test_no_signal_without_enough_history():
    e = engine()
    ex = FakeExchange(make_bars(n=120))
    assert e.check_entry(3, 'XAU/USDT', e.candles(ex, 'XAU/USDT')) is None


def _set_last_close(bars, close):
    bars[-1] = [bars[-1][0], bars[-1][1], max(bars[-1][2], close), min(bars[-1][3], close),
                close, bars[-1][5]]
    return bars


def test_a_bar_without_a_breakout_says_why_once(caplog):
    e = engine()
    bars = make_bars()
    _set_last_close(bars, bars[-1][1] - 1.0)          # inside the 20-bar range
    df = e.candles(FakeExchange(bars), 'XAU/USDT')
    with caplog.at_level('INFO', logger='core.gold_oil'):
        assert e.check_entry(7, 'XAU/USDT', df) is None
        assert e.check_entry(7, 'XAU/USDT', df) is None   # same bar: no second line
    lines = [r.getMessage() for r in caplog.records if 'no trade' in r.getMessage()]
    assert len(lines) == 1
    assert 'no breakout, trend UP: needs close >' in lines[0]
    assert e.last_status[(7, 'XAU/USDT')][1].startswith('no breakout, trend UP')


def test_a_breakout_against_the_trend_is_named(caplog):
    e = engine()
    bars = make_bars(step=-0.2)
    _set_last_close(bars, bars[-1][1] + 6.0)          # above the 20-bar high, trend down
    df = e.candles(FakeExchange(bars), 'CL/USDT')
    with caplog.at_level('INFO', logger='core.gold_oil'):
        assert e.check_entry(8, 'CL/USDT', df) is None
    assert any('breakout UP but trend DOWN' in r.getMessage() for r in caplog.records)


def test_a_signal_records_its_status():
    e = engine()
    df = e.candles(FakeExchange(make_bars()), 'XAU/USDT')
    assert e.check_entry(9, 'XAU/USDT', df)
    assert e.last_status[(9, 'XAU/USDT')][1] == 'LONG breakout'


def test_the_same_closed_bar_is_judged_once():
    e = engine()
    ex = FakeExchange(make_bars())
    df = e.candles(ex, 'XAU/USDT')
    assert e.check_entry(4, 'XAU/USDT', df) is not None
    assert e.check_entry(4, 'XAU/USDT', df) is None


def test_the_forming_bar_is_dropped():
    bars = make_bars()
    forming = [bars[-1][0] + 4 * 3600 * 1000] + list(bars[-1][1:])
    e = engine()
    ex = FakeExchange(bars + [forming])
    df = e.candles(ex, 'XAU/USDT')
    assert df['timestamp'].iloc[-1] == pd.Timestamp(bars[-1][0], unit='ms', tz='UTC')


def test_cooldown_blocks_the_next_bar_for_that_account_only():
    e = engine()
    ex = FakeExchange(make_bars())
    df = e.candles(ex, 'XAU/USDT')
    e.start_cooldown(5, 'XAU/USDT', df)
    assert e.check_entry(5, 'XAU/USDT', df.assign()) is None
    assert e.check_entry(6, 'XAU/USDT', df) is not None     # other account unaffected


# ---- paper book ----------------------------------------------------------

def _user(env, name):
    import uuid
    return env.db.create_user(f'{name}{uuid.uuid4().hex[:8]}@test.local',
                              'password-x1', 'G')['user_id']


def test_run_paper_opens_one_paper_trade_sized_to_one_percent(env):
    uid = _user(env, 'go')
    e = engine()
    ex = FakeExchange(make_bars(), user_id=uid)
    res = run_paper(e, uid, env.db, ex, equity=1000.0, max_open=2)
    assert res['opened'] == ['XAU/USDT', 'CL/USDT'], 'one position per pair'
    rows = [t for t in env.db.get_open_trades(uid, include_paper=True)
            if t.strategy == 'gold_oil']
    assert len(rows) == 2
    assert {t.pair for t in rows} == {'XAU/USDT', 'CL/USDT'}
    for t in rows:
        assert t.is_paper and t.strategy == 'gold_oil'
        risk = abs(float(t.entry_price) - float(t.stop_loss)) * float(t.amount)
        assert risk == pytest.approx(10.0, rel=1e-6)      # 1% of $1000


def test_run_paper_never_exceeds_max_open(env):
    uid = _user(env, 'go')
    e = engine()
    ex = FakeExchange(make_bars(), user_id=uid)
    run_paper(e, uid, env.db, ex, equity=1000.0, max_open=1)
    rows = [t for t in env.db.get_open_trades(uid, include_paper=True)
            if t.strategy == 'gold_oil']
    assert len(rows) == 1
    assert rows[0].pair == 'XAU/USDT'


def _closed_row(env, uid):
    return [t for t in env.db.get_open_trades(uid, include_paper=True)
            if t.strategy == 'gold_oil']


def _age_entry(env, trade_id, when):
    from sqlalchemy import text
    with env.db.engine.connect() as c:
        c.execute(text("UPDATE trades SET entry_time=:t WHERE id=:i"),
                  {'t': when.replace(tzinfo=None), 'i': trade_id})
        c.commit()


def test_manage_closes_at_the_ten_percent_target(env):
    uid = _user(env, 'go')
    e = engine()
    now = pd.Timestamp.now(tz='UTC').floor('4h') - pd.Timedelta(hours=4)
    bars = [
        [_ms(now - pd.Timedelta(hours=4)), 100, 100.5, 99.5, 100, 1],
        [_ms(now), 100, 111.0, 99.5, 110, 1],
    ]
    ex = FakeExchange(bars, user_id=uid)
    trade = env.db.log_trade({'user_id': uid, 'pair': 'XAU/USDT', 'side': 'LONG',
                              'amount': 1.0, 'entry_price': 100.0,
                              'stop_loss': 97.0, 'take_profit': 110.0,
                              'strategy': 'gold_oil', 'is_paper': True})
    _age_entry(env, trade['id'], now.to_pydatetime())
    closed = manage_paper(e, uid, env.db, ex)
    assert closed and closed[0][1] == 'Take Profit'
    row = env.db.get_trade(trade['id']) if hasattr(env.db, 'get_trade') else None
    assert row is None or row.exit_price == pytest.approx(110.0)


def test_both_levels_in_one_bar_books_the_stop_first(env):
    uid = _user(env, 'go')
    e = engine()
    now = pd.Timestamp.now(tz='UTC').floor('4h') - pd.Timedelta(hours=4)
    bars = [
        [_ms(now - pd.Timedelta(hours=4)), 100, 100.5, 99.5, 100, 1],
        [_ms(now), 100, 111.0, 96.0, 100, 1],
    ]
    ex = FakeExchange(bars, user_id=uid)
    trade = env.db.log_trade({'user_id': uid, 'pair': 'XAU/USDT', 'side': 'LONG',
                              'amount': 1.0, 'entry_price': 100.0,
                              'stop_loss': 97.0, 'take_profit': 110.0,
                              'strategy': 'gold_oil', 'is_paper': True})
    _age_entry(env, trade['id'], now.to_pydatetime())
    closed = manage_paper(e, uid, env.db, ex)
    assert closed and closed[0][1] == 'Stop Loss'
    assert closed[0][2] == pytest.approx(-3.0 - (100 + 97) * 1.0 * 0.0005, rel=1e-6)


# ---- the engine's own handlers (2026-11-26 engine error) -----------------

class HandlerLikeExchange(FakeExchange):
    """Answers the way ExchangeHandler.fetch_ohlcv does: a DataFrame of
    closed bars, timestamps as naive UTC datetimes, forming bar dropped."""

    def fetch_ohlcv(self, pair, timeframe='4h', limit=250):
        self.calls += 1
        df = pd.DataFrame(self.bars, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
        return df


def test_a_handler_dataframe_reads_the_same_as_raw_rows():
    """User 2's cycle failed with 'truth value of a DataFrame is ambiguous':
    the live handlers answer with a DataFrame, not a list."""
    bars = make_bars()
    a = engine().candles(FakeExchange(bars), 'XAU/USDT')
    b = engine().candles(HandlerLikeExchange(bars), 'XAU/USDT')
    pd.testing.assert_frame_equal(a, b)
    assert str(b['timestamp'].dt.tz) == 'UTC'


def test_an_empty_or_missing_handler_answer_gives_no_candles():
    class Empty(FakeExchange):
        def fetch_ohlcv(self, pair, timeframe='4h', limit=250):
            return pd.DataFrame(columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])

    class Nothing(FakeExchange):
        def fetch_ohlcv(self, pair, timeframe='4h', limit=250):
            return None

    assert engine().candles(Empty([]), 'XAU/USDT') is None
    assert engine().candles(Nothing([]), 'XAU/USDT') is None


def test_run_paper_and_manage_work_on_handler_dataframes(env):
    uid = _user(env, 'go')
    e = engine()
    ex = HandlerLikeExchange(make_bars(), user_id=uid)
    res = run_paper(e, uid, env.db, ex, equity=1000.0, max_open=2)
    assert res['opened'] == ['XAU/USDT', 'CL/USDT']
    manage_paper(e, uid, env.db, ex)                      # must not raise


def test_lab_gap_through_stop_fills_at_open_not_the_stop():
    import sys
    sys.path.insert(0, str(ROOT / 'tools'))
    from gold_oil_lab import simulate

    n = 214
    df = pd.DataFrame({
        'o': [100.0] * n, 'h': [100.2] * n, 'l': [99.8] * n,
        'c': [100.0] * n, 'ema50': [2.0] * n, 'ema200': [1.0] * n,
        'dc20h': [110.0] * n, 'dc20l': [90.0] * n,
        'dt': pd.date_range('2026-01-01', periods=n, freq='4h', tz='UTC')})
    # signal only at the start bar; entry next open 100, gap through 97 stop.
    df.loc[210, 'c'] = 111.0
    df.loc[210, 'dc20h'] = 110.0
    df.loc[211, ['o', 'h', 'l', 'c']] = [100.0, 100.2, 99.8, 100.0]
    df.loc[212, ['o', 'h', 'l', 'c']] = [90.0, 91.0, 89.0, 90.5]
    tr = simulate(df, sl_pct=0.03, tp_pct=0.06)
    assert len(tr) == 1
    assert tr.iloc[0]['r'] < 0
    # exit price is the gap open, not the 97 stop: loss is slightly > -1R.
    assert tr.iloc[0]['r'] < -1.0


# ---- venue symbol validation (V6) ----------------------------------------

class NoSymbolExchange(FakeExchange):
    exchange_id = 'binance'

    def supports_symbol(self, symbol):
        return str(symbol).upper() != 'CL/USDT'


def test_candles_skip_a_market_the_venue_does_not_list(monkeypatch):
    e = engine()
    calls = []
    orig = NoSymbolExchange.fetch_ohlcv

    def counting(self, pair, *a, **k):
        calls.append(pair)
        return orig(self, pair, *a, **k)

    monkeypatch.setattr(NoSymbolExchange, 'fetch_ohlcv', counting)
    ex = NoSymbolExchange(make_bars())
    assert e.candles(ex, 'CL/USDT') is None
    assert e.candles(ex, 'CL/USDT') is None       # cached: no second fetch
    assert calls == []                             # never requested at all
    assert e.candles(ex, 'XAU/USDT') is not None


def test_badsymbol_response_is_learned_and_not_retried(caplog):
    e = engine()

    class Raising(FakeExchange):
        exchange_id = 'binance'

        def fetch_ohlcv(self, pair, *a, **k):
            raise RuntimeError('binance does not have market symbol CL/USDT')

    ex = Raising(make_bars())
    with caplog.at_level('INFO'):
        assert e.candles(ex, 'CL/USDT') is None
        assert e.candles(ex, 'CL/USDT') is None
    assert len([r for r in caplog.records if 'does not list this market' in
                r.getMessage()]) == 1
    assert e._market.blocked(ex, 'CL/USDT') is True
    assert not any(r.levelname == 'WARNING' and 'CL/USDT' in r.getMessage()
                   for r in caplog.records)
