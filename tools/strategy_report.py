#!/usr/bin/env python3
"""Turn qualification replays into the tables the final report cites.

Inputs are the raw trade streams from `tools/strategy_qualification.py`
(30/90/365-day windows) and `tools/gold_oil_lab.py --dump-trades`. Nothing is
re-simulated here; this tool only aggregates, splits and bootstraps, so a
number in the report can be traced to one trade list.

Pre-registered decision rules (fixed before these numbers were read):

* A window is **reliable** only when every pair has full bars and funding.
* **QUALIFIED** needs n >= 100 pooled trades, n >= 25 out of sample, positive
  out-of-sample expectancy, and bootstrap P(E <= 0) <= 0.05.
* **CANDIDATE** has a positive out-of-sample expectancy but fails a sample-size
  gate; it may only be paper-forward tested, never sized up.
* **REJECTED** has n >= 30 with out-of-sample expectancy <= 0, or
  P(E <= 0) >= 0.95.
* **INSUFFICIENT** has too few trades for any claim in either direction.

Run:
    .venv/bin/python tools/strategy_report.py \
        --qual-30 .../win30.json --qual-90 .../win90.json \
        --qual-365 .../win365.json --gold-trades /tmp/gold.json \
        --out research/external_tech/evidence/strategy/summary.json
"""
import argparse
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from mc_robustness import optimal_block_length, simulate  # noqa: E402
from strategy_replay import metrics                          # noqa: E402

STRATEGIES = ('supply_demand_v1', 'supply_demand_v2',
              'supply_demand_unified', 'adaptive_pro')
LABELS = {'supply_demand_v1': 'Supply & Demand V1',
          'supply_demand_v2': 'Supply & Demand V2',
          'supply_demand_unified': 'Supply & Demand Unified',
          'adaptive_pro': 'Adaptive Pro',
          'gold_oil': 'Golden Oil (XAU/CL, 4 h)'}


def _dt(value):
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _mc(r_values, runs=2000, risk=0.01, dd_limit=0.15):
    r = np.asarray([float(x) for x in r_values], dtype=float)
    if r.size < 10:
        return {'n': int(r.size), 'skipped': 'fewer than 10 trades'}
    block = optimal_block_length(r)
    res = simulate(r, runs=runs, block=block['stationary'],
                   scheme='stationary', risk_frac=risk, dd_limit=dd_limit)
    return {'n': int(r.size), 'optimal_block': block,
            'risk_frac': risk, 'dd_limit': dd_limit, **res.as_dict()}


def _pool(trades):
    if not trades:
        return None
    m = metrics(trades)
    m['funding_mean_r'] = float(np.mean(
        [t['funding_r'] for t in trades if t.get('funding_r') is not None]
    )) if any(t.get('funding_r') is not None for t in trades) else None
    m['long_share'] = float(np.mean([str(t.get('side')).upper().startswith('L')
                                     or t.get('side') == 1
                                     for t in trades])) * 100
    return m


def _regimes(trades):
    out = {}
    for t in trades:
        key = t.get('regime') or 'unknown'
        out.setdefault(key, []).append(float(t['r']))
    return {k: {'n': len(v), 'exp': float(np.mean(v)),
                'tot': float(np.sum(v)),
                'win': float(np.mean([x > 0 for x in v]) * 100)}
            for k, v in sorted(out.items())}


def _oos(trades, cutoff):
    if not cutoff:
        return None
    in_, out = [], []
    for t in trades:
        when = _dt(t.get('entry_dt') or t.get('dt'))
        if when is None:
            continue
        (in_ if when < cutoff else out).append(t)
    return {'cutoff_utc': cutoff.isoformat(),
            'in_sample': _pool(in_), 'out_of_sample': _pool(out)}


def _verdict(window_m, oos, mc):
    if not window_m or window_m['n'] < 30:
        return 'INSUFFICIENT'
    oos_m = (oos or {}).get('out_of_sample') or {}
    if oos_m.get('n', 0) >= 25 and oos_m.get('exp', 0) > 0:
        if (window_m['n'] >= 100 and
                (mc.get('prob_exp_le_0') or 1.0) <= 0.05):
            return 'QUALIFIED'
        return 'CANDIDATE'
    if (window_m['n'] >= 30 and oos_m.get('exp', 0) <= 0) or \
            (mc.get('prob_exp_le_0') or 0) >= 0.95:
        return 'REJECTED'
    return 'INSUFFICIENT'


def _window_days(data):
    return data.get('window_days')


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--qual-30', required=True)
    ap.add_argument('--qual-90', required=True)
    ap.add_argument('--qual-365', required=True)
    ap.add_argument('--gold-trades', default=None)
    ap.add_argument('--gold-json', default=None)
    ap.add_argument('--out', required=True)
    ap.add_argument('--runs', type=int, default=2000)
    args = ap.parse_args(argv)

    data = {'generated_utc': datetime.now(timezone.utc).isoformat(),
            'tool': 'tools/strategy_report.py',
            'rules': {
                'reliable_window': 'every pair full bars and funding complete',
                'qualified': 'n>=100, OOS n>=25, OOS exp>0, P(E<=0)<=0.05',
                'candidate': 'OOS exp>0 but a sample-size gate fails',
                'rejected': 'n>=30 and OOS exp<=0, or P(E<=0)>=0.95',
                'insufficient': 'too few trades for either claim'},
            'windows': {}, 'strategies': {}, 'gold_oil': {}}

    windows = {'30d': Path(args.qual_30), '90d': Path(args.qual_90),
               '365d': Path(args.qual_365)}
    loaded = {k: json.loads(v.read_text()) for k, v in windows.items()}
    for name, doc in loaded.items():
        data['windows'][name] = {
            'venue': doc.get('venue'),
            'window_days': doc.get('window_days'),
            'bars_requested': doc.get('bars_requested'),
            'fee_per_side': doc.get('fee_per_side'),
            'validation_ok': doc.get('validation_ok'),
            'funding_errors': doc.get('funding_errors'),
            'pairs_loaded': len([p for p, v in (doc.get('data') or {}).items()
                                 if 'bars' in v]),
            'pairs_missing_bars': sorted(
                p for p, v in (doc.get('data') or {}).items()
                if v.get('missing_bars')),
            'span': {p: {'start': v.get('start_utc'), 'end': v.get('end_utc'),
                         'bars': v.get('bars'),
                         'funding_events': v.get('funding_events')}
                     for p, v in (doc.get('data') or {}).items()},
            'config_sha256': doc.get('config_sha256'),
        }

    end_365 = max(_dt(v['end']) for v in data['windows']['365d']['span'].values()
                  if v.get('end')) if data['windows']['365d']['span'] else None
    cutoff = (end_365 - timedelta(days=90)) if end_365 else None

    for name in STRATEGIES:
        entry = {'label': LABELS[name], 'windows': {}}
        trades_365 = []
        for wname, doc in loaded.items():
            trades = ((doc.get('strategies') or {}).get(name) or {}).get(
                'trades') or []
            m = _pool(trades)
            days = doc.get('window_days') or 0
            pairs = len({t.get('pair') for t in trades}) or 1
            entry['windows'][wname] = {
                'metrics': m,
                'trades_per_pair_day': (round(len(trades) / (pairs * days), 3)
                                        if days else None),
                'regimes': _regimes(trades),
                'funding_covered': bool(
                    ((doc.get('strategies') or {}).get(name) or {}).get(
                        'funding_covered')),
            }
            if wname == '365d':
                trades_365 = trades
        entry['oos'] = _oos(trades_365, cutoff)
        entry['monte_carlo'] = _mc([t['r'] for t in trades_365],
                                   runs=args.runs)
        entry['verdict'] = _verdict(
            (entry['windows'].get('365d') or {}).get('metrics'),
            entry['oos'], entry['monte_carlo'])
        data['strategies'][name] = entry

    if args.gold_trades:
        raw = json.loads(Path(args.gold_trades).read_text())
        rows = raw if isinstance(raw, list) else (
            raw.get('trades') or raw.get('_trades') or [])
        gold = {}
        for row in rows:
            gold.setdefault(row.get('pair'), []).append(row)
        for symbol, trades in sorted(gold.items()):
            item = {'n': len(trades)}
            for wname, days in (('30d', 30), ('90d', 90), ('365d', 365)):
                edge = (end_365 - timedelta(days=days)) if end_365 else None
                subset = [t for t in trades
                          if edge and (_dt(t.get('entry_dt')) or datetime.min
                                       .replace(tzinfo=timezone.utc)) >= edge]
                item[wname] = _pool(subset)
            item['monte_carlo'] = _mc([t['r'] for t in trades],
                                      runs=args.runs)
            item['by_year'] = {}
            for t in trades:
                when = _dt(t.get('entry_dt'))
                if when:
                    item['by_year'].setdefault(str(when.year), []).append(
                        float(t['r']))
            item['by_year'] = {y: {'n': len(v), 'tot': round(sum(v), 2)}
                               for y, v in sorted(item['by_year'].items())}
            item['verdict'] = _verdict(item.get('365d'), None,
                                       item['monte_carlo'])
            data['gold_oil'][symbol] = item
        if args.gold_json:
            lab = json.loads(Path(args.gold_json).read_text())
            data['gold_oil_lab'] = {
                'sl_pct': lab.get('sl_pct'), 'tp_pct': lab.get('tp_pct'),
                'fee_per_side': lab.get('fee_per_side'),
                'validation': lab.get('validation'),
                'validation_ok': lab.get('validation_ok'),
                'instruments': lab.get('instruments')}

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2, default=str) + '\n')
    print('written', out)

    for name in STRATEGIES:
        e = data['strategies'][name]
        m = (e['windows'].get('365d') or {}).get('metrics') or {}
        oos = (e.get('oos') or {}).get('out_of_sample') or {}
        mc = e.get('monte_carlo') or {}
        print(f"{name:22} 365d n={m.get('n', 0):4d} "
              f"win={m.get('win', 0):5.1f}% exp={m.get('exp', 0):+.3f}R "
              f"pf={m.get('pf', 0):5.2f} | OOS n={oos.get('n', 0):3d} "
              f"exp={oos.get('exp', 0) if oos else 0:+.3f} | "
              f"P(E<=0)={mc.get('prob_exp_le_0')} -> {e['verdict']}")
    for symbol, item in data['gold_oil'].items():
        m = item.get('365d') or {}
        print(f"{symbol:28} n={m.get('n', 0):3d} "
              f"exp={m.get('exp', 0) if m else 0:+.3f}R "
              f"-> {item['verdict']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
