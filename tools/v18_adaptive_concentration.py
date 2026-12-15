#!/usr/bin/env python3
"""V18: Adaptive Pro concentration analysis and portfolio-constraint study.

June 2026 supplied ~76 % of the 365-day R total in the unconstrained per-pair
replay. This tool answers two questions with committed data only:

1. What exactly is the concentration — which trades, pairs, sides, exits?
2. How much of it survives the *portfolio* rules the live book actually runs
   (max open positions, same-side cap, one position per pair, MTM drawdown),
   and do stronger concentration controls reduce the dependence without losing
   out-of-sample expectancy?

The portfolio simulator is `edge-research-v4/tools/portfolio_sim.py`; trades
are the committed V17 Adaptive 365-day stream (0.07 %/side + funding).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path('/home/ubuntu/edge-v18')
sys.path.insert(0, '/home/ubuntu/edge-research-v4')
sys.path.insert(0, '/home/ubuntu/edge-research-v4/tools')
E = ROOT / 'research/external_tech/evidence/strategy'


def _load_trades():
    d = json.loads((E / 'adaptive_variants_365.json').read_text())
    rows = [dict(t) for t in d['variants']['baseline']['trades']]
    for t in rows:
        t['entry_ms'] = int(pd.Timestamp(t['entry_dt']).timestamp() * 1000)
        t['exit_ms'] = int(pd.Timestamp(t['dt']).timestamp() * 1000)
        t['strategy'] = 'adaptive'
    rows.sort(key=lambda t: (t['entry_ms'], t['pair']))
    return rows


def concentration(rows):
    df = pd.DataFrame(rows)
    df['exit'] = pd.to_datetime(df['dt'], utc=True)
    df['month'] = df['exit'].dt.strftime('%Y-%m')
    g = df.groupby('month')['r'].agg(['count', 'sum', 'mean'])
    tot = df['r'].sum()
    june = g.loc['2026-06', 'sum'] if '2026-06' in g.index else 0.0
    months = len(g)
    hhi = float(((g['sum'] / tot) ** 2).sum()) if tot else None
    j = df[df['month'] == '2026-06'].sort_values('r')
    return {
        'n_trades': len(df), 'total_r': round(float(tot), 2),
        'trades_per_month': round(len(df) / months, 1),
        'positive_months': int((g['sum'] > 0).sum()), 'months': months,
        'june_r': round(float(june), 2),
        'june_share': round(float(june / tot), 3) if tot else None,
        'top_month_share': round(float(g['sum'].max() / tot), 3) if tot else None,
        'monthly_hhi': round(hhi, 3) if hhi is not None else None,
        'june_trades': int(len(j)),
        'june_win_pct': round(float((j['r'] > 0).mean() * 100), 1) if len(j) else None,
        'june_top_trade_r': round(float(j['r'].max()), 2) if len(j) else None,
        'june_top3_share': round(float(j['r'].nlargest(3).sum() / j['r'].sum()), 3)
        if len(j) and j['r'].sum() else None,
        'june_sides': j['side'].value_counts().to_dict() if len(j) else {},
        'june_reasons': j['reason'].value_counts().to_dict() if len(j) else {},
        'monthly_r': {m: {'n': int(row['count']), 'r': round(float(row['sum']), 2)}
                      for m, row in g.iterrows()},
    }


def portfolio_cases(rows, candles):
    import portfolio_sim as ps
    cases = {
        'unconstrained_0.5': dict(risk_pct=0.5, max_open=5, same_side=5,
                                  max_total_stop_risk_pct=100.0),
        'live_like_0.5_3slots_side2': dict(
            risk_pct=0.5, max_open=3, same_side=2,
            max_total_stop_risk_pct=10.0),
        'live_like_0.5_3slots_side1': dict(
            risk_pct=0.5, max_open=3, same_side=1,
            max_total_stop_risk_pct=10.0),
        'live_like_0.5_5slots_side2': dict(
            risk_pct=0.5, max_open=5, same_side=2,
            max_total_stop_risk_pct=10.0),
        'live_like_2.0_3slots_side2': dict(
            risk_pct=2.0, max_open=3, same_side=2,
            max_total_stop_risk_pct=10.0),
    }
    out = {}
    for name, kw in cases.items():
        res = ps.simulate(
            rows, start_equity=1000.0, leverage=10.0,
            max_margin_per_trade_pct=30.0, min_notional=5.0,
            block_same_pair=True, candles=candles,
            max_drawdown_percent=0.0, daily_loss_limit_percent=0.0,
            require_complete_data=False, **kw)
        curve = res.get('equity_curve') or []
        df = pd.DataFrame(curve)
        june = None
        if len(df) and 'dt' in df:
            d = df.copy()
            d['dt'] = pd.to_datetime(d['dt'], utc=True, format='mixed')
            d['m'] = d['dt'].dt.strftime('%Y-%m')
            if '2026-06' in set(d['m']):
                first = d[d['m'] == '2026-06']['equity'].iloc[0] / 1000.0
                last = d[d['m'] == '2026-06']['equity'].iloc[-1] / 1000.0
                june = round((last / first - 1) * 100, 3)
        trades = res.get('trades') or res.get('closed') or []
        out[name] = {
            'params': kw,
            'trades': len(trades),
            'final_equity': round(float(res.get('final_equity',
                                                res.get('equity', 0))), 2),
            'return_pct': round(float(res.get('return_pct',
                                              (res.get('final_equity', 1000) /
                                               1000 - 1) * 100)), 2),
            'max_dd_pct': round(float(res.get('max_drawdown_pct',
                                              res.get('max_dd_pct', 0))), 2),
            'june_return_pct': june,
            'mtm': bool(res.get('mtm', res.get('mtm_marks', False))),
            'validation_ok': res.get('validation_ok'),
        }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    rows = _load_trades()
    candles = {}
    for t in rows:
        p = t['pair']
        if p in candles:
            continue
        path = Path(f"/tmp/ve-qual/binance/{p.replace('/', '_').replace(':', '-')}_1h_8760.csv")
        if path.exists():
            c = pd.read_csv(path)
            c['dt'] = pd.to_datetime(c['ts'], unit='ms', utc=True)
            candles[p] = c
    out = {'tool': 'tools/v18_adaptive_concentration.py',
           'source': str(E / 'adaptive_variants_365.json'),
           'concentration': concentration(rows),
           'portfolio': portfolio_cases(rows, candles),
           'candles_loaded': sorted(candles)}
    Path(args.json).write_text(json.dumps(out, indent=2) + '\n')
    c = out['concentration']
    print('June share', c['june_share'], 'top3 share', c['june_top3_share'],
          'HHI', c['monthly_hhi'])
    for k, v in out['portfolio'].items():
        print(f"{k:32} n={v['trades']:3d} ret={v['return_pct']:+7.2f}% "
              f"DD={v['max_dd_pct']:5.2f}% June={v['june_return_pct']}")
    print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
