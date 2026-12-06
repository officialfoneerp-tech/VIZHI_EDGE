"""Gold / oil V4 validation: the shipped Donchian rule with ALL-IN costs.

The shipped rule (fixed before any run, unchanged here):
    long  : close > previous-20-bar high AND EMA50 > EMA200
    short : close < previous-20-bar low  AND EMA50 < EMA200
    entry : next bar open
    stop  : 3 %   target: 10 %   (stop wins when a bar prints both)
    fees  : 0.05 % taker entry/stop, 0.02 % maker target, plus spread/impact

What V4 adds over `tools/gold_oil_lab.py`:
  * the venue's actual settled funding for every perp trade;
  * spread + square-root impact by order size (a small book pays the spread);
  * a frozen three-level cost stress (1x, 2x, 3x) so cost-robustness is
    measured, not asserted;
  * the 5-year PAXG series refetched with correct pagination (the committed
    gold/oil artifact only had 2025-03 onward - see the ledger), which is the
    only way this rule can be tested across more than one market regime.

The signal/exit engine itself is REUSED from `gold_oil_lab.simulate` (fee=0)
so the rule's behaviour cannot drift between the old and the new report.

Run:
    python -m tools.research_v4.gold_oil --fetch
    python -m tools.research_v4.gold_oil --json docs/research_v4/evidence/gold_oil_v4.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

import ccxt
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from gold_oil_lab import indicators, simulate          # noqa: E402
from tools.research_v4.dataset import (audit_funding, fetch_funding, _sha,  # noqa: E402
                                       OUT)
from tools.research_v4.replay import execution_costs   # noqa: E402
from tools.strategy_replay import funding_cost_r       # noqa: E402

TF_HOURS = 4
SL_PCT = 0.03
TP_PCT = 0.10
JOBS = [
    # venue, symbol, tag, spot(no funding), history start (listing-aware:
    # Gate refuses a `since` older than its 10k-point window, so each job
    # names the earliest date its endpoint actually serves).
    ('binance', 'PAXG/USDT', 'PAXG_bin_4h', True, '2021-01-01T00:00:00Z'),
    ('binance', 'XAU/USDT:USDT', 'XAU_bin_4h', False, '2025-12-11T00:00:00Z'),
    ('binance', 'CL/USDT:USDT', 'CL_bin_4h', False, '2026-03-31T00:00:00Z'),
    ('gate', 'XAU/USDT:USDT', 'XAU_gate_4h', False, '2026-01-14T00:00:00Z'),
    ('gate', 'CL/USDT:USDT', 'CL_gate_4h', False, '2026-04-30T00:00:00Z'),
]


def _ex(venue):
    if venue == 'gate':
        return ccxt.gate({'enableRateLimit': True, 'timeout': 30000,
                          'options': {'defaultType': 'swap'}})
    return ccxt.binanceusdm({'enableRateLimit': True, 'timeout': 30000})


def _spot_ex():
    return ccxt.binance({'enableRateLimit': True, 'timeout': 30000})


def fetch_4h(venue, symbol, tag, spot=False, start='2021-01-01T00:00:00Z'):
    ex = _spot_ex() if spot else _ex(venue)
    ex.load_markets()
    since = ex.parse8601(start)
    now = ex.milliseconds()
    rows = {}
    pages = 0
    while since < now and pages < 200:
        batch = ex.fetch_ohlcv(symbol, '4h', since=since, limit=1000)
        if not batch:
            break
        for b in batch:
            rows[int(b[0])] = b
        since = int(batch[-1][0]) + TF_HOURS * 3600_000
        pages += 1
        time.sleep(ex.rateLimit / 1000.0)
    if not rows:
        raise RuntimeError(f'{venue} {symbol}: no 4h bars')
    df = pd.DataFrame(sorted(rows.values()),
                      columns=['ts', 'o', 'h', 'l', 'c', 'v'])
    df['dt'] = pd.to_datetime(df['ts'], unit='ms', utc=True)
    path = os.path.join(OUT, tag + '_v4.csv')
    df.to_csv(path, index=False)
    ts = df['ts'].astype('int64').tolist()
    meta = {'venue': venue, 'pair': symbol, 'timeframe': '4h', 'spot': spot,
            'bars': len(df), 'first': ts[0], 'last': ts[-1],
            'first_iso': str(df.dt.iloc[0]), 'last_iso': str(df.dt.iloc[-1]),
            'gaps': sum(1 for a, b in zip(ts, ts[1:]) if b - a > 1.5 * TF_HOURS * 3600_000),
            'duplicates': len(ts) - len(set(ts)),
            'path': path, 'sha256': _sha(path)}
    return df, meta


def _years(df):
    return (pd.Timestamp(df.dt.iloc[-1]) - pd.Timestamp(df.dt.iloc[0])).days / 365.25


def _cached_meta(venue, symbol, tag, spot, path):
    df = pd.read_csv(path)
    df['dt'] = pd.to_datetime(df['ts'], unit='ms', utc=True)
    ts = df['ts'].astype('int64').tolist()
    return df, {
        'venue': venue, 'pair': symbol, 'timeframe': '4h', 'spot': spot,
        'bars': len(df), 'first': ts[0], 'last': ts[-1],
        'first_iso': str(pd.Timestamp(ts[0], unit='ms', tz='UTC')),
        'last_iso': str(pd.Timestamp(ts[-1], unit='ms', tz='UTC')),
        'gaps': sum(1 for a, b in zip(ts, ts[1:]) if b - a > 1.5 * TF_HOURS * 3600_000),
        'duplicates': len(ts) - len(set(ts)),
        'path': path, 'sha256': _sha(path)}


def run(spot_proxy=True, stress_levels=(1.0, 2.0, 3.0), equity=1000.0,
        risk_pct=1.0, json_path=None, cached=False):
    manifest = {'generated': datetime.now(timezone.utc).isoformat(),
                'rule': {'donchian': 20, 'sl_pct': SL_PCT, 'tp_pct': TP_PCT},
                'spot_short_policy': 'excluded: a spot token cannot be sold short',
                'instruments': [], 'stress_levels': list(stress_levels)}
    all_trades = []
    for venue, symbol, tag, spot, start in JOBS:
        path = os.path.join(OUT, tag + '_v4.csv')
        try:
            if cached and os.path.exists(path):
                df, meta = _cached_meta(venue, symbol, tag, spot, path)
            else:
                df, meta = fetch_4h(venue, symbol, tag, spot=spot, start=start)
        except Exception as e:
            print(f'{venue} {symbol}: FETCH FAILED {type(e).__name__}: {str(e)[:120]}')
            continue
        funding, finfo, audit = [], {}, None
        if not spot:
            try:
                funding, finfo = fetch_funding(venue, symbol, int(df.ts.iloc[0]),
                                               int(df.ts.iloc[-1]) + 4 * 3600_000)
                audit = audit_funding(symbol, funding, int(df.ts.iloc[0]),
                                      int(df.ts.iloc[-1]), venue)
            except Exception as e:
                print(f'{venue} {symbol} funding FAILED {str(e)[:100]}')
        base = simulate(indicators(df), sl_pct=SL_PCT, tp_pct=TP_PCT, fee=0.0,
                        pair_tag=f'{venue}:{symbol}')
        rows = []
        excluded_short = 0
        for _, t in base.iterrows():
            side = int(t['side'])
            if spot and side == -1:
                # PAXG is a spot token: there is no borrow/short leg in the
                # simulation's execution model. Counting those trades was a
                # non-executable result. Keep the long leg only.
                excluded_short += 1
                continue
            entry, risk0 = float(t['entry']), float(t['risk0'])
            stop_lvl = entry * (1 - SL_PCT * side)
            tgt_lvl = entry * (1 + TP_PCT * side)
            exit_px = float(t['exit'])
            if side == 1:
                is_stop = exit_px <= stop_lvl * (1 + 1e-9)
            else:
                is_stop = exit_px >= stop_lvl * (1 - 1e-9)
            reason = 'Stop Loss' if is_stop else 'Take Profit'
            hour_vol = None
            # quote volume of the entry bar (volume * close), hourly
            match = df.index[df['dt'] == pd.Timestamp(t['entry_dt'])]
            if len(match):
                j = int(match[0])
                hour_vol = float(df.v.iloc[j]) * float(df.c.iloc[j]) / TF_HOURS
            costs = execution_costs(
                f'{venue}:{symbol}', entry, exit_px, risk0 / entry,
                hour_vol, equity, risk_pct,
                entry_is_maker=False, exit_is_maker=(reason == 'Take Profit'),
                stress=1.0, venue=venue)
            fr = funding_cost_r('LONG' if side == 1 else 'SHORT', entry, risk0,
                                int(pd.Timestamp(t['entry_dt']).timestamp() * 1000),
                                int(pd.Timestamp(t['exit_available_dt']).timestamp() * 1000),
                                funding) if funding else 0.0
            r_gross = (float(t['r']))  # fee=0 -> pure price R
            r_net = r_gross - costs['cost_r'] - fr
            # rescaled stress cost (only the slippage/spread part scales)
            slip_only = costs['slippage_r']
            rows.append({
                'venue': venue, 'pair': f'{venue}:{symbol}', 'side': side,
                'entry': entry, 'exit': exit_px, 'risk0': risk0,
                'r': r_net, 'r_gross': r_gross, 'cost_r': costs['cost_r'],
                'slippage_r': slip_only, 'fee_r': costs['fee_r'],
                'funding_r': fr, 'reason': reason,
                'entry_dt': str(t['entry_dt']),
                'exit_available_dt': str(t['exit_available_dt']),
                'bars': int(t['bars']),
                'funding_complete': bool(audit and audit['complete']) if not spot else True,
                'stress_r': {str(k): r_gross - (costs['fee_r'] + slip_only * k) - fr
                             for k in stress_levels},
            })
        all_trades.extend(rows)
        m = _metrics(rows)
        print(f'{venue:8} {symbol:16} {meta["bars"]:5d} bars {meta["first_iso"][:10]}..'
              f'{meta["last_iso"][:10]} n={m["n"]:3d} exp={m["expectancy_r"]:+.3f}R '
              f'PF={m["pf"]} tot={m["total_r"]:+.1f}R '
              f'funding={m["avg_funding_r"]:+.4f} slip={m["avg_slippage_r"]:+.4f} '
              f'funded={audit["complete"] if audit else "n/a"}')
        manifest['instruments'].append({
            **meta, 'funding': audit or finfo,
            'spot_long_only': bool(spot),
            'excluded_short_signals': excluded_short,
            'metrics': m, '_rows': rows})
    # combined book, and stressed book
    manifest['combined'] = _metrics(all_trades)
    manifest['combined_stress'] = {
        str(k): _metrics([{'r': t['stress_r'][str(k)], 'entry_dt': t['entry_dt']}
                          for t in all_trades]) for k in stress_levels}
    manifest['trades'] = all_trades
    if json_path:
        os.makedirs(os.path.dirname(json_path), exist_ok=True)
        json.dump(manifest, open(json_path, 'w'), indent=2, default=str)
        print('written', json_path)
    return manifest


def _metrics(rows):
    if not rows:
        return {'n': 0}
    r = pd.Series([float(t['r']) for t in rows])
    neg = abs(float(r[r < 0].sum()))
    pos = float(r[r > 0].sum())
    eq = r.cumsum()
    return {'n': int(len(r)),
            'win_pct': round(float((r > 0).mean() * 100), 2),
            'expectancy_r': round(float(r.mean()), 4),
            'total_r': round(float(r.sum()), 2),
            'pf': round(pos / neg, 3) if neg else None,
            'maxdd_r': round(float((eq - eq.cummax()).min()), 2),
            'avg_funding_r': round(float(pd.Series(
                [t.get('funding_r', 0) for t in rows]).mean()), 4),
            'avg_slippage_r': round(float(pd.Series(
                [t.get('slippage_r', 0) for t in rows]).mean()), 4)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=None)
    ap.add_argument('--stress', action='store_true', help='report 1x/2x/3x')
    ap.add_argument('--no-proxy', action='store_true')
    ap.add_argument('--cached', action='store_true',
                    help='reuse /tmp/ve-v4/*_v4.csv instead of refetching')
    args = ap.parse_args()
    run(json_path=args.json, cached=args.cached)


if __name__ == '__main__':
    main()
