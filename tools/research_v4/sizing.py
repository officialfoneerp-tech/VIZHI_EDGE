"""Volatility-targeted sizing study (pre-registered H1).

The shipped engine risks a fixed percentage of equity per trade. Volatility
targeting instead scales the dollar risk with the inverse of recent realised
volatility, so the book's risk contribution is stable through calm and violent
periods (Harvey et al. 2018; Moreira & Muir 2017).

This is a closed-form overlay on an existing trade stream, not a new strategy:
entry, stop, target and exit are untouched; only the size of each bet changes.
Sequential because sizing depends on current equity: same slots cap and the same
drawdown brake as the shipped simulator, applied before each entry.
"""
from __future__ import annotations

import math

import pandas as pd


def realised_vol_series(close, window_bars=480):
    """Trailing realised volatility (per-bar, from close-to-close returns).

    `window_bars` = 20 days on 1h data. Only past bars enter the value, and the
    series is shifted by one bar so a decision at time T sees the volatility
    known at T.
    """
    c = pd.Series(close).astype(float)
    r = c.pct_change()
    return r.rolling(int(window_bars), min_periods=48).std().shift(1)


def _vol_at(vol_series, ts):
    try:
        idx = vol_series.index.get_indexer([pd.Timestamp(ts)], method='ffill')[0]
        if idx < 0:
            return None
        v = float(vol_series.iloc[idx])
        return v if math.isfinite(v) and v > 0 else None
    except Exception:
        return None


def simulate_targeted(trades, vol_series, start_equity=1000.0, base_risk_pct=1.0,
                      target_vol=None, max_open=5, max_total_stop_risk_pct=10.0,
                      max_drawdown_percent=10.0, min_mult=0.5, max_mult=1.5,
                      cap_slots=True):
    """Equity curve with per-trade volatility-scaled risk.

    `target_vol` defaults to the median realised vol of the series, so the
    overlay is scale-free and adds no fitted parameter. The multiplier is
    clamped to [min_mult, max_mult] so one calm period cannot create a bet the
    owner never approved.
    """
    if vol_series is None or not len(vol_series):
        raise ValueError('no volatility series')
    if target_vol is None:
        vals = [float(v) for v in vol_series.dropna() if v > 0]
        if not vals:
            raise ValueError('no usable volatility observations')
        target_vol = float(pd.Series(vals).median())
    trades = sorted(trades, key=lambda t: str(t['entry_dt']))
    equity = float(start_equity)
    peak = equity
    max_dd = 0.0
    open_pos = []
    closed = []
    mults = []
    for t in trades:
        entry_dt = pd.Timestamp(t['entry_dt'])
        # settle anything that closed before this entry
        due = [p for p in open_pos if pd.Timestamp(p['exit_dt']) <= entry_dt]
        for p in due:
            equity += p['pnl']
            peak = max(peak, equity)
            max_dd = max(max_dd, (peak - equity) / peak * 100 if peak > 0 else 0)
            closed.append(p)
            open_pos.remove(p)
        if max_drawdown_percent and (peak - equity) / peak * 100 >= max_drawdown_percent:
            continue
        if cap_slots and len(open_pos) >= max_open:
            continue
        v = _vol_at(vol_series, entry_dt)
        if v is None:
            continue
        mult = max(min_mult, min(max_mult, target_vol / v))
        risk_dollars = equity * base_risk_pct / 100.0 * mult
        open_risk = sum(p['risk_dollars'] for p in open_pos)
        if open_risk + risk_dollars > equity * max_total_stop_risk_pct / 100.0:
            continue
        pnl = float(t['r']) * risk_dollars
        open_pos.append({'pair': t['pair'], 'entry_dt': str(entry_dt),
                         'exit_dt': str(t.get('exit_available_dt', t['dt'])),
                         'r': float(t['r']), 'risk_dollars': risk_dollars,
                         'pnl': pnl, 'mult': mult})
        mults.append(mult)
    for p in sorted(open_pos, key=lambda p: p['exit_dt']):
        equity += p['pnl']
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak * 100 if peak > 0 else 0)
        closed.append(p)
    wins = [p['pnl'] for p in closed if p['pnl'] > 0]
    losses = -sum(p['pnl'] for p in closed if p['pnl'] < 0)
    return {
        'target_vol': target_vol,
        'mult_mean': round(sum(mults) / len(mults), 3) if mults else None,
        'mult_min': round(min(mults), 3) if mults else None,
        'mult_max': round(max(mults), 3) if mults else None,
        'start_equity': start_equity, 'final_equity': round(equity, 4),
        'return_pct': round((equity / start_equity - 1) * 100, 3),
        'max_drawdown_pct': round(max_dd, 3),
        'closed': len(closed),
        'net_pnl': round(equity - start_equity, 4),
        'pf': round(sum(wins) / losses, 4) if losses else None,
        'trades': closed,
    }
