"""Capital-constrained portfolio simulator: slots, side cap, margin, exits."""
from tools.portfolio_sim import simulate


def t(pair, side, entry_dt, exit_dt, r=1.0, risk0=1.0, entry=100.0):
    return {'pair': pair, 'strategy': 'test', 'side': side,
            'entry_dt': entry_dt, 'dt': exit_dt, 'r': r, 'risk0': risk0,
            'entry': entry}


def test_slots_bound_concurrent_positions():
    # risk 2%, total stop risk 10% -> 5 slots; six simultaneous entries.
    trades = [t(f'P{i}/USDT', 'LONG', '2026-01-01T00:00:00Z',
                '2026-01-02T00:00:00Z') for i in range(6)]
    out = simulate(trades, start_equity=100.0, risk_pct=2.0, max_open=5,
                   max_total_stop_risk_pct=10.0, same_side=5, block_same_pair=False)
    assert out['slots'] == 5
    assert out['closed'] == 5
    assert out['rejected']['slot'] == 1


def test_same_side_cap_can_reject_even_with_free_slots():
    trades = [t(f'P{i}/USDT', 'LONG', '2026-01-01T00:00:00Z',
                '2026-01-02T00:00:00Z') for i in range(5)]
    out = simulate(trades, start_equity=100.0, risk_pct=2.0, max_open=5,
                   max_total_stop_risk_pct=10.0, block_same_pair=False)
    assert out['side_cap'] == 3
    assert out['closed'] == 3
    assert out['rejected']['same_side'] == 2


def test_closed_trade_frees_a_slot_and_equity_compounds():
    trades = [
        t('A/USDT', 'LONG', '2026-01-01T00:00:00Z', '2026-01-02T00:00:00Z', r=1.0),
        t('B/USDT', 'LONG', '2026-01-01T00:00:00Z', '2026-01-02T00:00:00Z', r=1.0),
        t('C/USDT', 'LONG', '2026-01-01T00:00:00Z', '2026-01-02T00:00:00Z', r=1.0),
        t('D/USDT', 'LONG', '2026-01-06T00:00:00Z', '2026-01-07T00:00:00Z', r=1.0),
    ]
    out = simulate(trades, start_equity=100.0, risk_pct=2.0, max_open=3,
                   max_total_stop_risk_pct=10.0, same_side=3, block_same_pair=False)
    # 3 slots, all three exits are before D's entry -> D is taken.
    assert out['closed'] == 4
    assert out['final_equity'] > 100.0


def test_second_trade_on_open_pair_is_rejected():
    trades = [
        t('A/USDT', 'LONG', '2026-01-01T00:00:00Z', '2026-01-03T00:00:00Z'),
        t('A/USDT', 'SHORT', '2026-01-02T00:00:00Z', '2026-01-04T00:00:00Z'),
    ]
    out = simulate(trades, start_equity=100.0, block_same_pair=True)
    assert out['closed'] == 1
    assert out['rejected']['same_pair'] == 1


def test_min_notional_or_margin_rejects_impossible_size():
    # A huge stop distance makes the risk-sized notional breach the margin cap.
    trades = [t('A/USDT', 'LONG', '2026-01-01T00:00:00Z',
                '2026-01-02T00:00:00Z', r=0.0, risk0=1_000.0, entry=100.0)]
    out = simulate(trades, start_equity=10.0, risk_pct=2.0,
                   max_margin_per_trade_pct=1.0, min_notional=5.0)
    assert out['closed'] == 0
    assert out['rejected']['margin'] == 1


# ---------------------------------------------------------------- drawdown
def _candles(closes, start='2026-01-01T00:00:00Z'):
    import pandas as pd
    times = pd.date_range(start, periods=len(closes), freq='1h', tz='UTC')
    return pd.DataFrame({'timestamp': times, 'close': closes})


def test_max_drawdown_uses_the_peak_at_each_observation_not_the_final_peak():
    trades = [
        t('A/USDT', 'LONG', '2026-01-01T00:00:00Z', '2026-01-01T01:00:00Z', r=10.0, risk0=1.0),
        t('B/USDT', 'LONG', '2026-01-01T01:00:00Z', '2026-01-01T02:00:00Z', r=-5.0, risk0=1.0),
        t('C/USDT', 'LONG', '2026-01-01T02:00:00Z', '2026-01-01T03:00:00Z', r=20.0, risk0=1.0),
    ]
    out = simulate(trades, start_equity=100.0, risk_pct=2.0, max_open=1,
                   max_total_stop_risk_pct=10.0, same_side=1,
                   block_same_pair=False, max_drawdown_percent=0.0,
                   daily_loss_limit_percent=0.0)
    assert out['max_drawdown_pct'] == max(r['drawdown_pct'] for r in out['equity_curve'])
    # The final peak is higher than the peak the loss was measured against.
    assert out['peak_equity'] > 100.0 and out['max_drawdown_pct'] > 0.0


def test_mark_to_market_equity_includes_unrealized_pnl():
    trades = [t('A/USDT', 'LONG', '2026-01-01T00:00:00Z',
                '2026-01-01T04:00:00Z', r=0.0, risk0=10.0)]
    out = simulate(trades, start_equity=100.0, risk_pct=2.0, max_open=1,
                   max_total_stop_risk_pct=10.0, same_side=1,
                   block_same_pair=False, candles={'A/USDT': _candles([100, 90, 80, 100, 100])},
                   max_drawdown_percent=0.0, daily_loss_limit_percent=0.0)
    assert out['mtm'] is True
    assert any(row['unrealized'] < 0 for row in out['equity_curve'])
    assert out['max_drawdown_pct'] >= 4.0
    assert out['unrealized_pnl'] == 0.0


def test_simultaneous_exits_are_settled_before_the_next_entry():
    trades = [
        t('A/USDT', 'LONG', '2026-01-01T00:00:00Z', '2026-01-01T01:00:00Z', r=1.0),
        t('B/USDT', 'LONG', '2026-01-01T00:00:00Z', '2026-01-01T01:00:00Z', r=-1.0),
        t('C/USDT', 'LONG', '2026-01-01T01:00:00Z', '2026-01-01T02:00:00Z', r=1.0),
    ]
    out = simulate(trades, start_equity=100.0, risk_pct=2.0, max_open=2,
                   max_total_stop_risk_pct=10.0, same_side=2,
                   block_same_pair=False, max_drawdown_percent=0.0,
                   daily_loss_limit_percent=0.0)
    assert out['closed'] == 3
    assert {p['pair'] for p in out['trades']} == {'A/USDT', 'B/USDT', 'C/USDT'}
    # Both exits are applied in one observation, after the peak and before C.
    curve = out['equity_curve']
    assert any(row['open'] == 0 and row['equity'] > 0 for row in curve)


def test_marks_use_the_last_closed_candle_not_the_still_forming_bar():
    """The candle stamped at the entry time is not closed until one bar later."""
    trades = [t('A/USDT', 'LONG', '2026-01-01T00:00:00Z',
                '2026-01-01T02:00:00Z', r=0.0, risk0=10.0, entry=100.0)]
    out = simulate(trades, start_equity=100.0, risk_pct=2.0, max_open=1,
                   max_total_stop_risk_pct=10.0, same_side=1,
                   block_same_pair=False, candles={'A/USDT': _candles([200, 50])},
                   max_drawdown_percent=0.0, daily_loss_limit_percent=0.0)
    first_mark = next(r for r in out['equity_curve'] if r['open'] == 1)
    # 10:00 candle closes at 11:00 at 200 -> +20 floating, not the 50 print.
    assert first_mark['unrealized'] > 0
    assert all(r['unrealized'] >= 0 for r in out['equity_curve'])


def test_incomplete_candles_are_not_fully_validated():
    trades = [
        t('A/USDT', 'LONG', '2026-01-01T00:00:00Z', '2026-01-01T03:00:00Z'),
        t('B/USDT', 'LONG', '2026-01-01T00:00:00Z', '2026-01-01T03:00:00Z'),
    ]
    out = simulate(trades, candles={'A/USDT': _candles([100, 100, 100, 100])},
                   max_drawdown_percent=0.0, daily_loss_limit_percent=0.0,
                   block_same_pair=False, same_side=2)
    assert out['validation_ok'] is False
    assert out['data_integrity']['B/USDT']['complete'] is False
    assert any('B/USDT' in e for e in out['data_errors'])


def test_exit_capital_is_not_released_until_the_exit_candle_closes():
    a = t('A/USDT', 'LONG', '2026-01-01T00:00:00Z', '2026-01-01T01:00:00Z')
    a['exit_available_dt'] = '2026-01-01T02:00:00Z'
    b = t('B/USDT', 'LONG', '2026-01-01T01:00:00Z', '2026-01-01T03:00:00Z')
    out = simulate([a, b], start_equity=100.0, risk_pct=2.0, max_open=1,
                   max_total_stop_risk_pct=10.0, same_side=1,
                   block_same_pair=False, max_drawdown_percent=0.0,
                   daily_loss_limit_percent=0.0)
    # The first trade hit its exit intrabar at 01:00 but the bar closes at
    # 02:00, so B cannot occupy the same capital at 01:00.
    assert out['closed'] == 1
    assert out['rejected']['slot'] == 1


def test_derisk_multiplier_picks_the_deepest_threshold():
    from tools.portfolio_sim import derisk_multiplier

    sched = [(8.0, 0.5), (12.0, 0.25)]
    assert derisk_multiplier(sched, 0.0) == 1.0
    assert derisk_multiplier(sched, 7.99) == 1.0
    assert derisk_multiplier(sched, 8.0) == 0.5
    assert derisk_multiplier(sched, 11.9) == 0.5
    assert derisk_multiplier(sched, 12.0) == 0.25
    assert derisk_multiplier(sched, 40.0) == 0.25
    # Order of the list must not matter.
    assert derisk_multiplier([(12.0, 0.25), (8.0, 0.5)], 13.0) == 0.25
    assert derisk_multiplier(None, 50.0) == 1.0
    assert derisk_multiplier([], 50.0) == 1.0


def test_derisk_schedule_never_increases_risk():
    from tools.portfolio_sim import derisk_multiplier
    for dd in (0, 5, 10, 20, 50):
        assert derisk_multiplier([(5.0, 0.5)], dd) <= 1.0


def _losing_book():
    """A book that loses steadily, so a drawdown exists to de-risk against."""
    import pandas as pd
    out = []
    for i in range(12):
        d0 = pd.Timestamp('2026-01-01') + pd.Timedelta(hours=24 * i)
        out.append(t('BTC/USDT', 'LONG', d0, d0 + pd.Timedelta(hours=12),
                     r=-1.0, risk0=1.0))
    return out


def test_no_schedule_is_bit_identical_to_the_old_behaviour():
    from tools.portfolio_sim import simulate

    trades = _losing_book()
    a = simulate(trades, risk_pct=2.0, max_open=5)
    b = simulate(trades, risk_pct=2.0, max_open=5, derisk_schedule=None)
    for k in ('return_pct', 'max_drawdown_pct', 'closed'):
        assert a[k] == b[k]


def test_derisk_schedule_reduces_drawdown_not_trade_count():
    from tools.portfolio_sim import simulate

    trades = _losing_book()
    base = simulate(trades, risk_pct=2.0, max_open=5, max_drawdown_percent=0.0)
    soft = simulate(trades, risk_pct=2.0, max_open=5, max_drawdown_percent=0.0,
                    derisk_schedule=[(2.0, 0.5), (5.0, 0.25)])
    assert soft['max_drawdown_pct'] <= base['max_drawdown_pct']
    assert soft['closed'] == base['closed']
