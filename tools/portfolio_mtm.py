"""Mark-to-market portfolio simulation for V4 books (Phase 2).

The bootstrap in `portfolio_bootstrap.py` resamples realised R. It cannot see
what happens *between* entry and exit: unrealised excursions, several positions
open at once, capital that is already committed, or a gap through a stop. This
engine replays the actual trade lifecycles against 1 h (crypto) / 4 h
(gold, oil, PAXG) candles:

* positions are opened at the recorded entry and closed at the recorded exit
  (the dataset's own fill, so realised P&L reconciles to its `r`);
* every open position is marked to the bar close each step, so the equity
  curve includes unrealised P&L;
* a new position is only admitted if its initial margin fits inside the
  remaining capacity, so concurrent trades compete for capital;
* fees and slippage are charged half at entry and half at exit, funding is
  accrued on the exchange's 00/08/16 UTC settlement grid (the cost split is an
  approximation of `cost_r`, documented in the report);
* a position whose cumulative loss exhausts the account liquidates the book;
  gaps beyond the stop show up as an exit worse than -1 R.

Data: the V4 cache (`/tmp/ve-v4`) recorded in
`docs/research_v4/evidence/dataset_manifest_v4.json` (binance 1 h and the 4 h
gold/oil files). Read-only; nothing here imports a strategy or places an order.

    .venv/bin/python tools/portfolio_mtm.py --family h8 --risk 0.001,0.0025
    .venv/bin/python tools/portfolio_mtm.py --family gold_oil --risk-mode budget
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from mc_robustness import (max_drawdown, optimal_block_length, simulate,  # noqa: E402
                           stationary_bootstrap_indices)
from portfolio_bootstrap import (FAMILIES, clean_trades, compound_stats,  # noqa: E402
                                 daily_r, load_family, _norm)

CACHE = os.environ.get('VIZHI_V4_CACHE', '/tmp/ve-v4')
BINANCE_DIR = os.path.join(CACHE, 'binance')
GOLD_FILES = {
    'binance:XAU/USDT:USDT': 'XAU_bin_4h_v4.csv',
    'gate:XAU/USDT:USDT': 'XAU_gate_4h_v4.csv',
    'binance:CL/USDT:USDT': 'CL_bin_4h_v4.csv',
    'gate:CL/USDT:USDT': 'CL_gate_4h_v4.csv',
    'binance:PAXG/USDT': 'PAXG_bin_4h_v4.csv',
}


def candle_path(pair: str) -> str | None:
    if pair in GOLD_FILES:
        p = os.path.join(CACHE, GOLD_FILES[pair])
        return p if os.path.exists(p) else None
    if ':' not in pair:
        return None
    base = pair.replace('/', '_').replace(':', '-')
    p = os.path.join(BINANCE_DIR, f'{base}_1h.csv.gz')
    return p if os.path.exists(p) else None


def load_candles(path: str) -> pd.DataFrame:
    if path.endswith('.gz'):
        df = pd.read_csv(path)
    else:
        df = pd.read_csv(path)
    cols = {c: c.lower() for c in df.columns}
    df = df.rename(columns=cols)
    if 'ts' not in df:
        df = df.rename(columns={df.columns[0]: 'ts'})
    out = pd.DataFrame({'ts': pd.to_datetime(df['ts'], unit='ms', utc=True),
                        'close': pd.to_numeric(df['close' if 'close' in df
                                               else 'c'], errors='coerce')})
    out = out.dropna().drop_duplicates('ts').sort_values('ts')
    return out.set_index('ts')['close']


def _sessions(entry: pd.Timestamp, exit_: pd.Timestamp) -> int:
    """Number of 00/08/16 UTC funding settlements strictly inside (entry, exit]."""
    start = entry.floor('8h') + pd.Timedelta(hours=8)
    if start > exit_:
        return 0
    return int((exit_.floor('8h') - start).total_seconds() // 28800) + 1


def simulate_book(trades: pd.DataFrame, risk_grid, risk_mode='per_trade',
                  risk_budget=0.02, leverage=3.0, util=0.95,
                  max_positions=0) -> dict:
    """Replay the book once per risk level; return per-level results."""
    t = trades.sort_values('entry_dt').reset_index(drop=True)
    prices = {}
    missing = []
    for pair in t['pair'].unique():
        p = candle_path(pair)
        if p is None:
            missing.append(pair)
            continue
        prices[pair] = load_candles(p)
    if missing:
        raise SystemExit(f'no candle cache for {missing}; set VIZHI_V4_CACHE')
    t = t[t['pair'].isin(prices)].reset_index(drop=True)
    t['entry_dt'] = pd.to_datetime(t['entry_dt'], utc=True)
    t['exit_dt'] = pd.to_datetime(t['exit_dt'], utc=True)
    t['risk0'] = pd.to_numeric(t['risk0'], errors='coerce')
    t['entry'] = pd.to_numeric(t['entry'], errors='coerce')
    t['side'] = t['side'].map(
        lambda v: 1 if str(v).strip().upper() in ('1', 'LONG', 'BUY')
        else (-1 if str(v).strip().upper() in ('-1', 'SHORT', 'SELL')
              else np.nan))
    t['cost_r'] = pd.to_numeric(t['cost_r'], errors='coerce').fillna(0.0)
    t['funding_r'] = pd.to_numeric(t['funding_r'], errors='coerce').fillna(0.0)
    t = t[(t['risk0'] > 0) & (t['entry'] > 0) & t['side'].isin([1, -1])]
    t = t.dropna(subset=['side'])
    t['side'] = t['side'].astype(int)

    grid = pd.DatetimeIndex(sorted(set().union(
        *[p.loc[t['entry_dt'].min():t['exit_dt'].max()].index for p in
          prices.values()])))

    out = {'n_trades': int(len(t)), 'pairs': int(t['pair'].nunique()),
           'bars': int(grid.size), 'risk_mode': risk_mode,
           'leverage': leverage, 'max_positions': max_positions,
           'levels': {}}
    entries = {i: r for i, r in zip(
        t.index, t[['pair', 'side', 'entry', 'risk0', 'entry_dt', 'exit_dt',
                    'cost_r', 'funding_r', 'r']].to_dict('records'))}
    for risk in risk_grid:
        state = _run_one(entries, prices, grid, float(risk), risk_mode,
                         risk_budget, leverage, util, max_positions)
        out['levels'][f'{risk:.4f}'] = state
    return out


def _run_one(entries, prices, grid, risk, mode, budget, leverage, util,
             max_positions):
    """Event loop over the union bar grid, vectorised price lookups.

    Semantics (unchanged from the first version, which was 20x slower because
    it looked prices up through a pandas Series on every bar):
      * exits at the first bar with ts >= exit_dt, at the recorded R;
      * mark-to-market at each bar close for every open position;
      * new entries at the first bar with ts >= entry_dt, after exits and
        before the equity snapshot, if margin and (budget mode) open risk allow.
    """
    pairs = list(prices)
    mat = {p: prices[p].reindex(grid, method='ffill').to_numpy(float)
           for p in pairs}
    idx = {}
    for p in pairs:
        idx[p] = np.searchsorted(grid.values, prices[p].index.values)
    # align each trade to a pair column and bar indices
    pos_meta = []
    events_in, events_out = {}, {}
    for rid, e in entries.items():
        p = e['pair']
        if p not in mat:
            continue
        # grid is tz-aware; numpy compares UTC datetimes directly
        a = int(np.searchsorted(grid.values,
                                np.datetime64(e['entry_dt'].to_datetime64())))
        b = int(np.searchsorted(grid.values, np.datetime64(e['exit_dt'].to_datetime64()), side='left'))
        if a >= grid.size or b <= a:
            continue
        b = min(b, grid.size - 1)
        settle = []
        t = e['entry_dt'].floor('8h') + pd.Timedelta(hours=8)
        while t <= e['exit_dt'] and t <= grid[-1]:
            k = int(np.searchsorted(grid.values, np.datetime64(t.to_datetime64()), side='left'))
            if k < grid.size and grid[k] >= t:
                settle.append(k)
            t += pd.Timedelta(hours=8)
        pos_meta.append((rid, p, a, b, settle, e))
        events_in.setdefault(a, []).append(len(pos_meta) - 1)
        events_out.setdefault(b, []).append(len(pos_meta) - 1)
    by_rid = {rid: i for i, (rid, p, a, b, st, e) in enumerate(pos_meta)}
    cash = 1.0
    equity = 1.0
    open_pos = []
    eq_curve = np.empty(grid.size)
    realized_curve = np.empty(grid.size)
    skipped = {'capacity': 0, 'max_positions': 0, 'bad_price': 0}
    admitted = 0
    liquidated = False
    worst_unrealized = 0.0
    gap_losses = 0
    next_entry = 0
    in_order = sorted(events_in)
    for i in range(grid.size):
        # 1. exits at this bar
        for j in events_out.get(i, ()):
            k = by_rid[j]
            pos = next((q for q in open_pos if q['k'] == k), None)
            if pos is None:
                continue
            open_pos.remove(pos)
            cash += pos['risk_amount'] * (pos['r_gross'] - pos['cost_r'])
            if pos['r_gross'] < -1.005:
                gap_losses += 1
        # 2. mark to market
        unreal = 0.0
        for pos in open_pos:
            px = mat[pos['pair']][i]
            if not np.isfinite(px):
                continue
            gross = (pos['risk_amount'] * pos['side']
                     * (px - pos['entry']) / pos['risk0'])
            fee = pos['fee_r'] * pos['risk_amount'] * 0.5
            fund = 0.0
            st = pos['settle']
            while pos['n_set'] < len(st) and st[pos['n_set']] <= i:
                pos['n_set'] += 1
            if pos['total_set']:
                fund = (pos['funding_r'] * pos['risk_amount']
                        * (pos['n_set'] / pos['total_set']))
            unreal += gross - fee - fund
        equity = cash + unreal
        worst_unrealized = min(worst_unrealized, unreal)
        if equity <= 0:
            liquidated = True
            equity = 0.0
            open_pos = []
            eq_curve[i:] = 0.0
            realized_curve[i:] = cash
            break
        # 3. entries at this bar
        for j in events_in.get(i, ()):
            rid, pair, a, b, st, e = pos_meta[j]
            px = mat[pair][i]
            if not np.isfinite(px):
                skipped['bad_price'] += 1
                continue
            if max_positions and len(open_pos) >= max_positions:
                skipped['max_positions'] += 1
                continue
            if mode == 'budget':
                used = sum(q['risk_amount'] for q in open_pos)
                room = max(0.0, budget * equity - used)
                risk_amount = min(risk * equity, room)
                if risk_amount <= 1e-12:
                    skipped['capacity'] += 1
                    continue
            else:
                risk_amount = risk * equity
            notional = risk_amount / e['risk0'] * e['entry']
            used_margin = sum(q['notional'] / leverage for q in open_pos)
            if used_margin + notional / leverage > util * equity:
                skipped['capacity'] += 1
                continue
            fee_r = float(e['cost_r'] or 0.0) - float(e['funding_r'] or 0.0)
            open_pos.append({
                'k': j, 'pair': pair, 'side': e['side'], 'entry': e['entry'],
                'risk0': e['risk0'], 'r': e['r'],
                'r_gross': float(e['r']) + float(e['cost_r'] or 0.0),
                'cost_r': float(e['cost_r'] or 0.0),
                'funding_r': float(e['funding_r'] or 0.0),
                'fee_r': fee_r, 'risk_amount': risk_amount,
                'notional': notional, 'settle': st, 'n_set': 0,
                'total_set': len(st)})
            admitted += 1
        eq_curve[i] = equity
        realized_curve[i] = cash
    eq = eq_curve[:i + 1] if liquidated else eq_curve
    dd = float(max_drawdown(eq[None, :])[0]) if eq.size else 0.0
    dd_realised = float(max_drawdown(realized_curve[:eq.size][None, :])[0]) \
        if eq.size else 0.0
    peak = np.maximum.accumulate(np.concatenate([[1.0], eq]))
    dd_series = peak[1:] - eq
    return {'risk_frac': risk, 'final_equity': float(eq[-1] if eq.size else 1.0),
            'realized_cash': float(cash),
            'max_dd_mtm': dd, 'max_dd_realized': dd_realised,
            'max_r_drawdown': float(dd_series.max()) if dd_series.size else 0.0,
            'worst_unrealized_fraction': float(worst_unrealized),
            'admitted': int(admitted), 'skipped': skipped,
            'gap_losses': int(gap_losses), 'liquidated': bool(liquidated),
            'peak_open_positions': int(_peak_open(entries, prices)),
            'avg_equity_curve_len': int(eq.size),
            'reconciliation_vs_single_path': float(
                (eq[-1] if eq.size else 1.0) - _replay_realised(entries, risk))}


def _peak_open(entries, prices):
    ev = []
    for e in entries.values():
        ev.append((e['entry_dt'], 1))
        ev.append((e['exit_dt'], -1))
    ev.sort(key=lambda x: (x[0], -x[1]))
    cur = peak = 0
    for _, d in ev:
        cur += d
        peak = max(peak, cur)
    return peak


def _replay_realised(entries, risk):
    """Compounded realised path with the same fixed-fraction sizing."""
    eq = 1.0
    rows = sorted(entries.values(), key=lambda e: e['exit_dt'])
    for e in rows:
        eq *= 1.0 + risk * float(e['r'])
    return eq


def bootstrap_dd_samples(daily, risk, runs=3000, block=None, seed=7):
    daily = np.asarray(daily, float)
    rng = np.random.default_rng(seed)
    block = block or optimal_block_length(daily)['stationary']
    chunk = max(1, min(runs, 2_000_000 // max(1, daily.size)))
    out = np.empty(runs)
    done = 0
    while done < runs:
        size = min(chunk, runs - done)
        idx = stationary_bootstrap_indices(daily.size, block, size, rng)
        eq = np.cumprod(1.0 + risk * daily[idx], axis=1)
        eq = np.concatenate([np.ones((size, 1)), eq], axis=1)
        peak = np.maximum.accumulate(eq, axis=1)
        # relative to the running peak, like `mc_robustness.max_drawdown`
        out[done:done + size] = np.where(
            peak > 0, (peak - eq) / np.where(peak > 0, peak, 1.0),
            eq <= 0).max(axis=1)
        done += size
    return out


def _bootstrap_compare(trades, risk_grid, runs, dd_limit):
    daily = daily_r(trades.sort_values('exit_dt'), 4)
    b = optimal_block_length(daily.to_numpy())['stationary']
    trade_r = trades.sort_values('exit_dt')['r'].to_numpy(float)
    out = {}
    for risk in risk_grid:
        boot = compound_stats(daily.to_numpy(), float(risk), runs, b, dd_limit)
        tl = simulate(trade_r, runs=runs, block=optimal_block_length(trade_r)[
            'stationary'], scheme='stationary', risk_frac=float(risk),
            dd_limit=dd_limit)
        out[f'{risk:.4f}'] = {'bootstrap': boot,
                              'trade_level': {'dd_p95': tl.dd_p95,
                                              'prob_dd_ge_limit':
                                                  tl.prob_dd_ge_limit}}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--family', default='h8', choices=list(FAMILIES))
    ap.add_argument('--risk', default='0.001,0.0025')
    ap.add_argument('--risk-mode', default='per_trade',
                    choices=['per_trade', 'budget'])
    ap.add_argument('--risk-budget', type=float, default=0.02)
    ap.add_argument('--leverage', type=float, default=3.0)
    ap.add_argument('--max-positions', type=int, default=0)
    ap.add_argument('--runs', type=int, default=3000)
    ap.add_argument('--dd-limit', type=float, default=0.10)
    ap.add_argument('--start', default=None, help='ISO start (exit date)')
    ap.add_argument('--end', default=None, help='ISO end (exit date)')
    ap.add_argument('--no-bootstrap', action='store_true',
                    help='skip the resampling comparison (window studies)')
    ap.add_argument('--json', default='/tmp/ve/portfolio_mtm.json')
    args = ap.parse_args(argv)
    grid = [float(x) for x in args.risk.split(',')]
    trades = load_family(args.family)
    if args.start or args.end:
        lo = pd.Timestamp(args.start, tz='UTC') if args.start else None
        hi = pd.Timestamp(args.end, tz='UTC') if args.end else None
        m = pd.Series(True, index=trades.index)
        if lo is not None:
            m &= trades['exit_dt'] >= lo
        if hi is not None:
            m &= trades['exit_dt'] < hi
        trades = trades[m]
    out = {'family': args.family, 'data_quality': trades.attrs.get('quality', {}),
           'mtm': simulate_book(trades, grid, args.risk_mode,
                                args.risk_budget, args.leverage,
                                max_positions=args.max_positions),
           'resampled': ({} if args.no_bootstrap else
                         _bootstrap_compare(trades, grid, args.runs,
                                            args.dd_limit))}
    # coverage: where does the one historical MTM path sit in the bootstrap
    # drawdown distribution? A value near 0.99 would mean the bootstrap is
    # optimistic for this book.
    daily = daily_r(trades.sort_values('exit_dt'), 4).to_numpy()
    for k, v in out['mtm']['levels'].items():
        if args.no_bootstrap:
            continue
        samples = bootstrap_dd_samples(daily, float(k), runs=args.runs) \
            if daily.size else np.array([0.0])
        v['historical_dd_percentile_in_bootstrap'] = float(
            (samples <= v['max_dd_mtm']).mean())
        v['bootstrap_dd_p50'] = float(np.quantile(samples, 0.5))
        v['bootstrap_dd_p95'] = float(np.quantile(samples, 0.95))
        v['dd_mtm_over_dd_realized'] = float(
            v['max_dd_mtm'] / v['max_dd_realized'])
    out['coverage'] = {'runs': args.runs,
                       'definition': 'P(bootstrap DD <= historical MTM DD)'}
    m = out['mtm']
    print(f"{args.family}: n={m['n_trades']} pairs={m['pairs']} "
          f"bars={m['bars']} mode={m['risk_mode']} leverage={m['leverage']}")
    for k, v in m['levels'].items():
        print(f"  risk {float(k):.4f} final={v['final_equity']:.4f} "
              f"DD_mtm={v['max_dd_mtm']:.3f} DD_realised={v['max_dd_realized']:.3f} "
              f"worst_unreal={v['worst_unrealized_fraction']:+.3f} "
              f"admitted={v['admitted']} skipped={sum(v['skipped'].values())} "
              f"gap={v['gap_losses']} liq={v['liquidated']}")
        if args.no_bootstrap:
            ratio = (v['max_dd_mtm'] / v['max_dd_realized']
                     if v['max_dd_realized'] else float('inf'))
            v['dd_mtm_over_dd_realized'] = float(ratio)
            print(f"    MTM/realised={ratio:.2f}")
            continue
        r = out['resampled'][k]
        print(f"    bootstrap DD95={r['bootstrap']['dd_p95']:.3f} "
              f"P(DD>={args.dd_limit:.0%})={r['bootstrap']['prob_dd_ge_limit']:.3f}"
              f" | trade-level DD95={r['trade_level']['dd_p95']:.3f} "
              f"| hist DD pct={v['historical_dd_percentile_in_bootstrap']:.2f} "
              f"MTM/realised={v['dd_mtm_over_dd_realized']:.2f}")
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump({'generated': datetime.now(timezone.utc).isoformat(),
                   'source': CACHE, 'result': out}, open(args.json, 'w'),
                  indent=2, default=float)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
