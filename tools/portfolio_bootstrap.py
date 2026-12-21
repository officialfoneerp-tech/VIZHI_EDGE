"""Portfolio-level block bootstrap for V4 trade streams.

Trade-level resampling (the existing `mc_robustness` path) treats every trade as
independent. Real books do not: several pairs are open at once, their exits
cluster on the same day and crypto pairs are correlated. Resampling individual
trades therefore destroys exactly the clustering that produces the worst
drawdowns.

This tool resamples **calendar days** of realized P&L instead:

1. each closed trade contributes its R to the day it became realised
   (`exit_available_dt`), so simultaneous exits stay simultaneous;
2. days are resampled with the Politis-Romano stationary bootstrap (block
   length estimated from the daily series);
3. equity compounds at a fixed risk fraction per trade;
4. drawdown, ruin and terminal-return distributions are reported and compared
   with the trade-level bootstrap at the same risk.

Datasets are the corrected V4 evidence files (read-only). Nothing here writes
to a database, imports a strategy or places an order.

    .venv/bin/python tools/portfolio_bootstrap.py --family adaptive
    .venv/bin/python tools/portfolio_bootstrap.py --family h8 --runs 5000
    .venv/bin/python tools/portfolio_bootstrap.py --family combo --families c2_dev,h8
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from mc_robustness import (optimal_block_length, simulate,  # noqa: E402
                           stationary_bootstrap_indices)

V4 = os.environ.get('VIZHI_V4_EVIDENCE',
                    os.path.expanduser('~/edge-research-v4/docs/research_v4/evidence'))

FAMILIES = {
    'adaptive': ('binance_adaptive_nextopen.json', 'adaptive'),
    'h8': ('crypto_trend_policies_fixed_v4.json', 'h8'),
    'c2_dev': ('regime_dev_v4.json', 'c2'),
    'c2_unseen': ('regime_unseen_v4.json', 'c2'),
    'gold_oil': ('gold_oil_v4.json', 'flat'),
}


def _ts(x, fallback=None):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return fallback
    return pd.Timestamp(x)


def _norm(rows, family, tf_seconds=3600, quality=None):
    """Normalise trade rows, recording every row dropped (defect D6)."""
    if quality is None:
        quality = {'input_rows': len(rows), 'dropped': {}}
    out = []
    for t in rows:
        entry = _ts(t.get('entry_dt'))
        exit_ = _ts(t.get('exit_available_dt') or t.get('dt'))
        if (exit_ is None or exit_ <= entry) and t.get('bars'):
            exit_ = entry + pd.Timedelta(seconds=float(t['bars']) * tf_seconds)
        if entry is None or exit_ is None or exit_ <= entry:
            quality['dropped']['bad_timestamps'] = quality['dropped'].get(
                'bad_timestamps', 0) + 1
            continue
        try:
            r = float(t['r'])
        except (KeyError, TypeError, ValueError):
            quality['dropped']['missing_r'] = quality['dropped'].get(
                'missing_r', 0) + 1
            continue
        if not np.isfinite(r):
            quality['dropped']['non_finite_r'] = quality['dropped'].get(
                'non_finite_r', 0) + 1
            continue
        out.append({'family': family,
                    'strategy': t.get('strategy') or family,
                    'pair': t.get('pair'), 'venue': t.get('venue'),
                    'side': t.get('side'),
                    'entry_dt': entry, 'exit_dt': exit_, 'r': r,
                    'reason': t.get('reason'),
                    'entry': t.get('entry'), 'exit': t.get('exit'),
                    'risk0': t.get('risk0'), 'bars': t.get('bars'),
                    'cost_r': t.get('cost_r'), 'funding_r': t.get('funding_r'),
                    'funding_complete': t.get('funding_complete', True)})
    quality['valid_rows'] = len(out)
    return out


# Validity rules fixed before any statistic is computed (defect D5).
SPOT_PAIR = 'PAXG/USDT'


def clean_trades(df: pd.DataFrame, family: str) -> tuple[pd.DataFrame, dict]:
    """Apply executability and funding-completeness rules.

    Gold/Oil: a SHORT of a spot pair is not executable on the venue (no spot
    borrow), and a futures trade without complete funding has an understated
    cost. Both are removed from the primary result and counted; an imputation
    sensitivity is reported separately so the exclusion is auditable.
    Duplicates (same pair/time/side/entry/exit) are collapsed.
    """
    q = {'input_rows': int(len(df)), 'dropped': {}}
    d = df.copy()
    if family == 'gold_oil':
        spot_short = (d['pair'].astype(str).str.contains(SPOT_PAIR, regex=False)
                      & (pd.to_numeric(d['side'], errors='coerce') < 0))
        q['dropped']['spot_short_not_executable'] = int(spot_short.sum())
        d = d[~spot_short]
        incomplete = ~d['funding_complete'].astype(bool)
        q['dropped']['funding_incomplete'] = int(incomplete.sum())
        d = d[~incomplete]
    key = ['pair', 'entry_dt', 'exit_dt', 'side', 'r']
    dup = d.duplicated(subset=key, keep='first')
    q['dropped']['duplicate'] = int(dup.sum())
    d = d[~dup]
    q['valid_rows'] = int(len(d))
    q['funding_complete_share'] = float(d['funding_complete'].astype(bool).mean()) \
        if len(d) else None
    return d.reset_index(drop=True), q


def load_family(name):
    path, kind = FAMILIES[name]
    d = json.load(open(os.path.join(V4, path)))
    if kind == 'adaptive':
        s = list(d['strategies'])[0]
        rows = [t for v in d['results'][s].values() for t in (v.get('trades') or [])]
    elif kind == 'h8':
        rows = d['trades']['base']
    elif kind == 'c2':
        rows = d['results']['trend_pullback']['trades']
    else:
        rows = d['trades']
    q = {}
    out = pd.DataFrame(_norm(rows, name, quality=q))
    if out.empty:
        return out
    out, q2 = clean_trades(out, name)
    out.attrs['quality'] = {**q, **q2}
    return out


def daily_r(trades: pd.DataFrame, bucket_hours: int = 24) -> pd.Series:
    """Realised R per time bucket (default day).

    Bucketing at 4 h keeps intraday simultaneity (several exits in the same
    session) that a daily bucket averages away; 24 h is the conservative case.
    The index runs from the first bucket to the last with zeros filled, so a
    block resample can also draw quiet periods.
    """
    d = trades.copy()
    freq = f'{int(bucket_hours)}h'
    d['bucket'] = pd.to_datetime(d['exit_dt'], utc=True).dt.floor(freq)
    s = d.groupby('bucket')['r'].sum().sort_index()
    full = pd.date_range(s.index.min(), s.index.max(), freq=freq, tz='UTC')
    return s.reindex(full, fill_value=0.0)


def concurrency(trades: pd.DataFrame) -> dict:
    """How often positions are actually open at the same time."""
    d = trades.sort_values('entry_dt')
    ev = []
    for _, t in d.iterrows():
        ev.append((t['entry_dt'], 1))
        ev.append((t['exit_dt'], -1))
    ev.sort(key=lambda x: (x[0], -x[1]))
    cur = peak = 0
    overlap_trades = 0
    open_set = set()
    for ts, delta in ev:
        cur += delta
        peak = max(peak, cur)
    # fraction of trades that share time with at least one other trade
    spans = list(zip(d['entry_dt'], d['exit_dt']))
    spans.sort()
    end = None
    for a, b in spans:
        if end is not None and a < end:
            overlap_trades += 1
        end = b if end is None else max(end, b)
    return {'peak_concurrent': int(peak),
            'mean_holding_days': float(
                (d['exit_dt'] - d['entry_dt']).dt.total_seconds().mean() / 86400),
            'trades_overlapping_another': int(overlap_trades),
            'overlap_fraction': float(overlap_trades / len(d)) if len(d) else 0.0}


def compound_stats(daily: np.ndarray, risk: float, runs: int, block: float,
                   dd_limit: float, seed: int = 7) -> dict:
    """Bootstrap the compounded equity of resampled calendar buckets.

    The starting equity (1.0) is part of the path, so a loss in the first
    bucket counts toward drawdown (defect D1).
    """
    rng = np.random.default_rng(seed)
    chunk = max(1, min(runs, 2_000_000 // max(1, daily.size)))
    dd = np.empty(runs)
    term = np.empty(runs)
    done = 0
    while done < runs:
        size = min(chunk, runs - done)
        idx = stationary_bootstrap_indices(daily.size, block, size, rng)
        equity = np.cumprod(1.0 + risk * daily[idx], axis=1)
        equity = np.concatenate([np.ones((size, 1)), equity], axis=1)
        peak = np.maximum.accumulate(equity, axis=1)
        dd[done:done + size] = np.where(
            peak > 0, (peak - equity) / np.where(peak > 0, peak, 1.0),
            equity <= 0).max(axis=1)
        term[done:done + size] = equity[:, -1]
        done += size
    q = lambda a, p: float(np.quantile(a, p))  # noqa: E731
    return {'runs': runs, 'risk_frac': risk, 'block_buckets': block,
            'dd_p50': q(dd, .50), 'dd_p95': q(dd, .95),
            'prob_dd_ge_limit': float((dd >= dd_limit).mean()),
            'ruin': float((term <= 0).mean()),
            'term_p05': q(term, .05), 'term_p50': q(term, .50),
            'term_p95': q(term, .95),
            'prob_terminal_below_start': float((term < 1.0).mean())}


def book_metrics(trades: pd.DataFrame) -> dict:
    """Book statistics on the REALISED order (exit time), not entry time.

    A trade entered first but closed last is realised last; ordering the
    equity curve by entry understates drawdown (defect D2).
    """
    trades = trades.sort_values('exit_dt')
    r = trades['r'].to_numpy(float)
    wins = r[r > 0].sum()
    losses = -r[r < 0].sum()
    eq = np.cumsum(r)
    peak = np.maximum.accumulate(np.concatenate([[0.0], eq]))
    dd = float((peak[1:] - eq).max()) if r.size else 0.0
    return {'n': int(r.size), 'expectancy_r': float(r.mean()),
            'win_pct': float((r > 0).mean() * 100),
            'pf': float(wins / losses) if losses else float('inf'),
            'total_r': float(r.sum()), 'maxdd_r': dd,
            'first': str(trades['entry_dt'].min()), 'last': str(trades['entry_dt'].max()),
            'pairs': int(trades['pair'].nunique())}


def analyse(trades: pd.DataFrame, label: str, runs: int, risk_grid,
            dd_limit: float, include_trade_level: bool = True,
            bucket_hours: int = 24) -> dict:
    quality = dict(trades.attrs.get('quality', {}))
    trades = trades.sort_values('exit_dt').reset_index(drop=True)
    daily = daily_r(trades, bucket_hours)
    b = optimal_block_length(daily.to_numpy())['stationary']
    out = {'label': label, 'metrics': book_metrics(trades),
           'data_quality': quality,
           'concurrency': concurrency(trades),
           'daily_series': {'bucket_hours': bucket_hours, 'buckets': int(daily.size),
                            'mean_r': float(daily.mean()),
                            'sd_r': float(daily.std()), 'block_buckets': b},
           'risk_sweep': {}, 'trade_level_comparison': {}}
    for risk in risk_grid:
        out['risk_sweep'][f'{risk:.4f}'] = compound_stats(
            daily.to_numpy(), risk, runs, b, dd_limit)
    if include_trade_level:
        r = trades['r'].to_numpy(float)
        for risk in risk_grid:
            tl = simulate(r, runs=runs, block=optimal_block_length(r)['stationary'],
                          scheme='stationary', risk_frac=risk,
                          dd_limit=dd_limit)
            out['trade_level_comparison'][f'{risk:.4f}'] = {
                'dd_p95': tl.dd_p95, 'prob_dd_ge_limit': tl.prob_dd_ge_limit,
                'ruin': tl.prob_ruin}
    return out


def combo(frames: dict, label: str, runs: int, risk_grid, dd_limit: float,
          bucket_hours: int = 24) -> dict:
    """Shared-calendar portfolio of several books, equal risk per trade."""
    lo = max(v['entry_dt'].min() for v in frames.values())
    hi = min(v['exit_dt'].max() for v in frames.values())
    quality = {k: dict(v.attrs.get('quality', {})) for k, v in frames.items()}
    frames = {k: v[(v['entry_dt'] >= lo) & (v['exit_dt'] <= hi)].copy()
              for k, v in frames.items()}
    all_t = pd.concat(list(frames.values()), ignore_index=True)
    daily_by = {k: daily_r(v, bucket_hours) for k, v in frames.items()}
    idx = None
    for s in daily_by.values():
        idx = s.index if idx is None else idx.union(s.index)
    mat = pd.DataFrame({k: s.reindex(idx, fill_value=0.0) for k, s in daily_by.items()})
    corr = mat.corr().round(3).to_dict()
    total_daily = mat.sum(axis=1)
    b = optimal_block_length(total_daily.to_numpy())['stationary']
    out = {'label': label, 'families': list(frames),
           'data_quality': quality,
           'common_window': [str(lo), str(hi)],
           'metrics_each': {k: book_metrics(v) for k, v in frames.items()},
           'metrics_combined': book_metrics(all_t),
           'daily_correlation': corr,
           'risk_sweep': {}}
    for risk in risk_grid:
        out['risk_sweep'][f'{risk:.4f}'] = compound_stats(
            total_daily.to_numpy(), risk, runs, b, dd_limit)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--family', default='adaptive',
                    help='one of %s, or "combo"' % ', '.join(FAMILIES))
    ap.add_argument('--families', default='',
                    help='comma-separated families for --family combo')
    ap.add_argument('--runs', type=int, default=5000)
    ap.add_argument('--dd-limit', type=float, default=0.10)
    ap.add_argument('--bucket-hours', type=int, default=24,
                    help='realisation bucket; 4 keeps intraday simultaneity')
    ap.add_argument('--risk-grid', default='0.0025,0.005,0.01,0.02')
    ap.add_argument('--json', default='/tmp/ve/portfolio_bootstrap.json')
    args = ap.parse_args(argv)
    grid = [float(x) for x in args.risk_grid.split(',')]

    if args.family == 'combo':
        names = [n.strip() for n in args.families.split(',') if n.strip()]
        if len(names) < 2:
            print('combo needs --families a,b'); return 2
        frames = {n: load_family(n) for n in names}
        out = combo(frames, 'combo:' + '+'.join(names), args.runs, grid,
                    args.dd_limit, args.bucket_hours)
        for k, m in out['metrics_each'].items():
            print(f"{k:12} n={m['n']:5d} exp={m['expectancy_r']:+.4f}R "
                  f"PF={m['pf']:.3f} win={m['win_pct']:.1f}% DD_r={m['maxdd_r']:.1f}")
        print('window', out['common_window'])
        print('combined', {k: (round(v, 4) if isinstance(v, float) else v)
                           for k, v in out['metrics_combined'].items()})
        print('daily correlation', out['daily_correlation'])
        for f, v in out['risk_sweep'].items():
            print(f"  risk {float(f):.4f} DD50={v['dd_p50']:.3f} "
                  f"DD95={v['dd_p95']:.3f} P(DD>={args.dd_limit:.0%})="
                  f"{v['prob_dd_ge_limit']:.3f} ruin={v['ruin']:.4f}")
    else:
        trades = load_family(args.family)
        if trades.empty:
            print('no trades'); return 2
        out = analyse(trades, args.family, args.runs, grid, args.dd_limit,
                      bucket_hours=args.bucket_hours)
        m = out['metrics']
        print(f"{args.family:10} n={m['n']:5d} exp={m['expectancy_r']:+.4f}R "
              f"PF={m['pf']:.3f} win={m['win_pct']:.1f}% DD_r={m['maxdd_r']:.1f} "
              f"buckets={out['daily_series']['buckets']} block="
              f"{out['daily_series']['block_buckets']:.2f} "
              f"peak_open={out['concurrency']['peak_concurrent']} "
              f"overlap={out['concurrency']['overlap_fraction']:.2f}")
        for f, v in out['risk_sweep'].items():
            tl = out['trade_level_comparison'][f]
            print(f"  risk {float(f):.4f} port DD95={v['dd_p95']:.3f} "
                  f"P(DD>={args.dd_limit:.0%})={v['prob_dd_ge_limit']:.3f} "
                  f"ruin={v['ruin']:.4f} | trade-level DD95={tl['dd_p95']:.3f} "
                  f"P={tl['prob_dd_ge_limit']:.3f}")
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump({'generated': datetime.now(timezone.utc).isoformat(),
                   'source': V4, 'result': out},
                  open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
