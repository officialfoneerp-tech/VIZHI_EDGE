#!/usr/bin/env python3
"""V18 portfolio-level evaluation: overlap, MTM equity, correlation, drawdown.

All books are simulated together by the capital-constrained portfolio
simulator (`edge-research-v4/tools/portfolio_sim.py`): shared equity, max open
positions, same-side cap, one position per pair, margin limits, mark-to-market
equity on 4h closes, stop-risk cap. Each trade's R already contains its own
fees, spread, impact and settled funding.

Common window: 365 days (entries since 2025-12-15). Risk 0.5 %/trade for every
book — identical starting equity 1000 and comparable risk assumptions.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, '/home/ubuntu/edge-research-v4')
sys.path.insert(0, '/home/ubuntu/edge-research-v4/tools')
E = ROOT / 'research/external_tech/evidence'
S = E / 'strategy'
V = E / 'v19'
WINDOW_START = pd.Timestamp('2025-12-15', tz='UTC')
GOLD_FILES = {
    'gate:XAU/USDT:USDT': '/tmp/XAU_gate_4h.csv',
    'gate:CL/USDT:USDT': '/tmp/CL_gate_4h.csv',
    'binance:XAU/USDT:USDT': '/tmp/XAU_bin_4h.csv',
    'binance:CL/USDT:USDT': '/tmp/CL_bin_4h.csv',
    'binance:PAXG/USDT': '/tmp/PAXG_bin_4h.csv',
}


def in_window(trades):
    out = []
    for t in trades:
        ts = pd.Timestamp(t['entry_dt'])
        if ts.tzinfo is None:
            ts = ts.tz_localize('UTC')
        if ts >= WINDOW_START:
            item = dict(t)
            side = item.get('side')
            item['side'] = ('LONG' if side in (1, '1') else
                            'SHORT' if side in (-1, '-1') else str(side).upper())
            item['entry_dt'] = str(ts)
            if 'exit_available_dt' not in item and 'dt' in item:
                item['exit_available_dt'] = item['dt']
            out.append(item)
    return out


def build_candles(streams):
    candles = {}
    pairs = sorted({t['pair'] for tr in streams.values() for t in tr})
    for p in pairs:
        if p in GOLD_FILES:
            path = GOLD_FILES[p]
            if not Path(path).exists():
                continue
            c = pd.read_csv(path)
            candles[p] = pd.DataFrame({'ts': c['ts'].astype('int64'),
                                       'close': c['c'].astype(float)})
            continue
        path = Path(f"/tmp/ve-qual/binance/{p.replace('/', '_').replace(':', '-')}_1h_8760.csv")
        if not path.exists():
            continue
        c = pd.read_csv(path)
        c['dt'] = pd.to_datetime(c['ts'], unit='ms', utc=True)
        r = c.set_index('dt').resample('4h').agg({'ts': 'first', 'close': 'last'}).dropna()
        candles[p] = pd.DataFrame({'ts': r['ts'].astype('int64'),
                                   'close': r['close'].astype(float)})
    return candles


def run_case(ps, streams, names, candles):
    rows = []
    for n in names:
        for t in streams[n]:
            rows.append({**t, 'strategy': n})
    rows.sort(key=lambda t: (pd.Timestamp(t['entry_dt']), t['pair']))
    res = ps.simulate(
        rows, start_equity=1000.0, risk_pct=0.5, max_open=5,
        leverage=10.0, max_total_stop_risk_pct=10.0,
        max_margin_per_trade_pct=30.0, min_notional=5.0,
        block_same_pair=True, candles=candles, max_drawdown_percent=0.0,
        daily_loss_limit_percent=0.0, bar_seconds=14400,
        require_complete_data=False)
    curve = pd.DataFrame(res.get('equity_curve') or [])
    months = {}
    if len(curve):
        curve['dt'] = pd.to_datetime(curve['dt'], utc=True, format='mixed')
        m = curve.set_index('dt')['equity'].resample('ME').last().dropna()
        if len(m):
            ret = m.pct_change().dropna()
            ret.iloc[0] = m.iloc[0] / 1000.0 - 1 if len(m) else None
            months = {str(k.date()): round(float(v * 100), 2)
                      for k, v in ret.items() if pd.notna(v)}
    trades = res.get('trades') or []
    return {
        'books': names, 'trades': len(trades),
        'final_equity': round(float(res.get('final_equity', 0)), 2),
        'return_pct': round(float(res.get('return_pct', 0)), 2),
        'max_dd_pct': round(float(res.get('max_drawdown_pct', 0)), 2),
        'mtm': bool(res.get('mtm')),
        'rejected': res.get('rejected'),
        'months': months,
        'positive_months': sum(1 for v in months.values() if v > 0),
        'losing_months': sum(1 for v in months.values() if v < 0),
        'worst_month_pct': min(months.values()) if months else None,
        'best_month_pct': max(months.values()) if months else None,
        'validation_ok': res.get('validation_ok'),
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    import portfolio_sim as ps
    cv = json.loads((S / 'c2_variants.json').read_text())['variants']
    short = json.loads((S / 'c2_short_only.json').read_text())['variants']
    adp = json.loads((S / 'adaptive_variants_365.json').read_text())['variants']['baseline']['trades']
    vol = json.loads((V / 'vol_funding_gate_first.json').read_text())['trades']
    gold_file = S / 'gold_executable_funded.json'
    if gold_file.exists():
        gold_exec = json.loads(gold_file.read_text())['trades']
    else:
        raise SystemExit('run tools/v18_gold_funded_trades.py first: '
                         'Golden Oil must carry settled funding')
    streams = {
        'adaptive': in_window(adp),
        'c2_base': in_window(cv['baseline']['trades']),
        'c2_ft': in_window(cv['funding_tailwind']['trades']),
        'c2_short': in_window(short['funding_short_only']['trades']),
        'vol_funding': in_window(vol),
        'gold': in_window(gold_exec),
    }
    candles = build_candles(streams)
    out = {'tool': 'tools/v19_portfolio.py',
           'generated_utc': datetime.now(timezone.utc).isoformat(),
           'window_start': str(WINDOW_START), 'risk_pct': 0.5,
           'max_open': 5, 'same_side': 'default(3)',
           'stream_sizes': {k: len(v) for k, v in streams.items()},
           'candles': sorted(candles), 'cases': {}, 'correlation': {}}
    cases = (
        ('adaptive_only', ['adaptive']),
        ('c2_base_only', ['c2_base']),
        ('c2_ft_only', ['c2_ft']),
        ('c2_short_only', ['c2_short']),
        ('vol_funding_only', ['vol_funding']),
        ('gold_only', ['gold']),
        ('adaptive+c2_ft', ['adaptive', 'c2_ft']),
        ('adaptive+c2_short', ['adaptive', 'c2_short']),
        ('adaptive+c2_short+vol_funding', ['adaptive', 'c2_short', 'vol_funding']),
        ('adaptive+c2_ft+vol_funding', ['adaptive', 'c2_ft', 'vol_funding']),
        ('c2_short+vol_funding', ['c2_short', 'vol_funding']),
        ('adaptive+c2_ft+gold', ['adaptive', 'c2_ft', 'gold']),
        ('all_existing_paper_books', ['adaptive', 'c2_base', 'c2_ft', 'c2_short', 'gold']),
        ('all_paper_books_plus_vol_funding', ['adaptive', 'c2_base', 'c2_ft', 'c2_short', 'vol_funding', 'gold']),
    )
    for name, books in cases:
        out['cases'][name] = run_case(ps, streams, books, candles)
        c = out['cases'][name]
        print(f"{name:30} trades={c['trades']:4d} ret={c['return_pct']:+7.2f}% "
              f"DD={c['max_dd_pct']:5.2f}% months+={c['positive_months']}:"
              f"{c['positive_months'] + c['losing_months']} "
              f"worst={c['worst_month_pct']}", flush=True)
    # daily R correlation by exit day (realised stream, window only)
    frames = {}
    for k, tr in streams.items():
        if not tr:
            continue
        def _day(v):
            ts = pd.Timestamp(v)
            if ts.tzinfo is None:
                ts = ts.tz_localize('UTC')
            else:
                ts = ts.tz_convert('UTC')
            return ts.normalize()
        s = pd.Series({_day(t.get('exit_available_dt', t['dt'])): float(t['r'])
                       for t in tr})
        frames[k] = s.groupby(level=0).sum()
    df = pd.concat(frames, axis=1).fillna(0.0)
    active = df[(df != 0).any(axis=1)]
    out['correlation'] = {'active_days': int(len(active)),
                          'by_exit_day': active.corr().round(3).to_dict()}
    # overlap days per pair of books
    overlap = {}
    keys = list(frames)
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            a, b = frames[keys[i]], frames[keys[j]]
            overlap[f'{keys[i]}|{keys[j]}'] = int(
                len(set(a.index) & set(b.index)))
    out['correlation']['both_active_days'] = overlap
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
