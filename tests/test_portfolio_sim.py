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
