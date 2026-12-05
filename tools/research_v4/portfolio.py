"""Portfolio evaluation for V4 (reuses the shipped `tools/portfolio_sim.py`).

The simulator is NOT reimplemented: capital constraints, margin fitting,
same-side caps, mark-to-market drawdown, daily-loss brake and the correlation
guard all come from the engine's own research tool. This module only supplies
consistent inputs (real trade streams, candle marks, window filters) and adds
the small-account question the owner asked: at $100, $250 and $1,000 of equity,
how many valid trades does the venue minimum actually let the book take?

Profiles:
  * `research_1pct`  - 1 % risk, 5 slots, 10 % stop-risk cap, 10 % DD hold.
  * `research_3pct`  - the live default budget (3 %, 5 slots, 15 % DD cap) for
    comparison; it is NOT the acceptance profile because the owner target is a
    10 % drawdown ceiling.
"""
from __future__ import annotations

import json
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.portfolio_sim import simulate  # noqa: E402
from tools.research_v4 import dataset    # noqa: E402

PROFILES = {
    'research_1pct': dict(risk_pct=1.0, max_open=5, max_total_stop_risk_pct=10.0,
                          max_drawdown_percent=10.0, daily_loss_limit_percent=10.0,
                          leverage=10.0, max_margin_per_trade_pct=30.0,
                          min_notional=5.0),
    'research_3pct': dict(risk_pct=3.0, max_open=5, max_total_stop_risk_pct=10.0,
                          max_drawdown_percent=15.0, daily_loss_limit_percent=10.0,
                          leverage=10.0, max_margin_per_trade_pct=30.0,
                          min_notional=5.0),
}


def load_evidence(path):
    doc = json.load(open(path))
    out = {}
    for strategy, pairs in doc['results'].items():
        trades = []
        for pair, res in pairs.items():
            if 'trades' in res:
                for t in res['trades']:
                    # Some research records only carry exit_available_dt; the
                    # simulator needs a settlement timestamp either way.
                    t.setdefault('dt', t.get('exit_available_dt'))
                    # Numeric sides (+1/-1) come from the trend families; the
                    # simulator speaks LONG/SHORT.
                    if t.get('side') in (1, -1, '1', '-1'):
                        t['side'] = 'LONG' if int(t['side']) == 1 else 'SHORT'
                trades.extend(res['trades'])
        out[strategy] = sorted(trades, key=lambda t: str(t['entry_dt']))
    return out


def candles_for(venue, pairs, limit=None):
    out = {}
    for p in pairs:
        try:
            df = dataset.load_candles(venue, p)
        except FileNotFoundError:
            continue
        if limit:
            df = df.tail(limit).reset_index(drop=True)
        out[p] = df
    return out


def evaluate(trades, candles, profile='research_1pct', start_equity=1000.0,
             correlation_limit=None, block_same_pair=True, **overrides):
    kw = dict(PROFILES[profile])
    kw.update(overrides)
    return simulate(trades, start_equity=start_equity, candles=candles,
                    block_same_pair=block_same_pair,
                    correlation_limit=correlation_limit,
                    require_complete_data=True, **kw)


def small_account_matrix(trades, candles, profile='research_1pct',
                         equities=(100.0, 250.0, 1000.0, 5000.0),
                         correlation_limit=None):
    """How much of the intended book survives venue minimums and margin caps."""
    rows = {}
    for eq in equities:
        res = evaluate(trades, candles, profile=profile, start_equity=eq,
                       correlation_limit=correlation_limit)
        rows[str(eq)] = {
            'closed': res['closed'], 'intended': len(trades),
            'rejected': res['rejected'],
            'net_pnl': res['dollar_metrics']['net_pnl'],
            'return_pct': res['return_pct'],
            'max_drawdown_pct': res['max_drawdown_pct'],
            'pf': res['dollar_metrics']['pf'],
            'validation_ok': res['validation_ok'],
            'final_equity': res['final_equity'],
        }
    return rows


def slippage_sensitivity(trades, candles, profile='research_1pct'):
    """Re-price the SAME trade stream under higher spread/impact stress.

    The stress is applied by recomputing each trade's R from its stored cost
    components: r_stressed = r_gross - fees - k * slippage - funding. This is
    exactly the replay's cost decomposition, so no re-simulation is needed.
    """
    out = {}
    for k in (1.0, 1.5, 2.0, 3.0):
        stressed = []
        for t in trades:
            if 'r_gross' not in t:
                continue
            r = (float(t['r_gross']) - float(t.get('fee_r', 0))
                 - float(t.get('slippage_r', 0)) * k
                 - float(t.get('funding_r', 0)))
            stressed.append({**t, 'r': r})
        res = evaluate(stressed, candles, profile=profile)
        dm = res['dollar_metrics']
        out[f'{k:g}x'] = {'closed': res['closed'], 'pf': dm['pf'],
                          'net_pnl': dm['net_pnl'],
                          'return_pct': res['return_pct'],
                          'max_drawdown_pct': res['max_drawdown_pct']}
    return out
