"""Drawdown-response policies: quantifying the permanent-latch defect.

The shipped risk guard (`risk.max_drawdown_percent`) rejects new entries once
peak-to-trough equity loss reaches the limit. A halted book cannot open another
position, so it cannot make a new equity high, so **the halt never lifts** — the
only way back is a human restart, after which the condition usually re-arms.

This module is a thin facade over the shipped `tools/portfolio_sim.py`: every
number it reports comes from the same simulator the engine's own research uses,
so a policy comparison cannot be an artefact of a second implementation. The
only behaviour added to the simulator is an optional resumable halt
(`halt_resume_days`, `halt_resume_risk_mult`, `recovery_fraction`), whose
defaults are `None` and therefore leave existing callers untouched.

Research only: nothing here is imported by the trading engine, and no production
risk control is modified.

Policies
--------
`none`             no drawdown response (natural risk of the book)
`latch`            the shipped behaviour: reject entries at the limit, forever
`ladder`           risk throttle by drawdown band, never zero (H12)
`cooldown_resume`  halt at the limit, resume after a cooldown at reduced risk,
                   restore full risk only below a recovery threshold
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.portfolio_sim import simulate  # noqa: E402

LADDER = ((4.0, 0.75), (6.0, 0.50), (8.0, 0.25), (10.0, 0.10))

BASE = dict(risk_pct=0.28, max_open=5, max_total_stop_risk_pct=10.0,
            leverage=10.0, max_margin_per_trade_pct=30.0, min_notional=5.0,
            block_same_pair=True, correlation_limit=0.8,
            require_complete_data=True)


def simulate_policy(trades, candles, policy='none', dd_limit=10.0,
                    start_equity=1000.0, bar_seconds=3600, cooldown_days=5,
                    resume_risk_mult=0.5, recovery_fraction=0.5, **overrides):
    """Run one drawdown-response policy through the shipped simulator."""
    kw = dict(BASE)
    kw.update(overrides)
    common = dict(start_equity=start_equity, candles=candles,
                  bar_seconds=bar_seconds, **kw)
    if policy == 'none':
        res = simulate(trades, max_drawdown_percent=0.0,
                       daily_loss_limit_percent=0.0, **common)
    elif policy == 'latch':
        res = simulate(trades, max_drawdown_percent=dd_limit,
                       daily_loss_limit_percent=10.0, **common)
    elif policy == 'ladder':
        res = simulate(trades, max_drawdown_percent=0.0,
                       derisk_schedule=list(LADDER), **common)
    elif policy == 'ladder_latch':
        # Safety-first: throttle through the bands, then keep the hard halt.
        # This is the only recovery-adjacent policy that does not remove the
        # existing 10 % entry stop.
        res = simulate(trades, max_drawdown_percent=dd_limit,
                       derisk_schedule=list(LADDER), **common)
    elif policy == 'cooldown_resume':
        res = simulate(trades, max_drawdown_percent=dd_limit,
                       halt_resume_days=cooldown_days,
                       halt_resume_risk_mult=resume_risk_mult,
                       recovery_fraction=recovery_fraction, **common)
    else:
        raise ValueError(f'unknown policy {policy!r}')
    res.pop('equity_curve', None)
    res.pop('trades', None)
    return res


def summarise(res):
    return {'closed': res['closed'], 'return_pct': res['return_pct'],
            'max_drawdown_pct': res['max_drawdown_pct'],
            'final_equity': res['final_equity'],
            'pf': res['dollar_metrics']['pf'],
            'rejected': {k: v for k, v in res['rejected'].items() if v},
            'halt_state': res.get('halt_state')}


def compare(trades, candles, dd_limit=10.0, start_equity=1000.0,
            bar_seconds=3600, policies=('none', 'latch', 'ladder', 'cooldown_resume'),
            **overrides):
    return {p: summarise(simulate_policy(trades, candles, policy=p, dd_limit=dd_limit,
                                         start_equity=start_equity,
                                         bar_seconds=bar_seconds, **overrides))
            for p in policies}
