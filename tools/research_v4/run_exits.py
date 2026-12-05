"""Evaluate pre-registered exit and entry-filter hypotheses on a frozen
Adaptive signal stream.

Pre-registration: `docs/research_v4/PREREGISTRATION_V4.md` §4 (H3, H4, H6, H7).
Only these are judged. Numbers for other trail lengths are printed as
diagnostics and are never promoted.

    python -m tools.research_v4.run_exits \
        --signals /tmp/ve-v4/signals_adaptive_binance.json \
        --venue binance --window development --json /tmp/v4_exits_dev.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import analyze, dataset                # noqa: E402
from tools.research_v4.signals import simulate_exit_policy    # noqa: E402
from tools.research_v4.windows import WINDOWS                 # noqa: E402


def _funding(pair, venue, first, last):
    try:
        rows, _ = dataset.fetch_funding(venue, pair, int(first), int(last) + 3600000)
        return rows
    except Exception:
        return []


def trailing_funding_mean(funding, ts_ms, n=3):
    hist = [r for t, r in funding if t < ts_ms]
    if not hist:
        return None
    return sum(hist[-n:]) / len(hist[-n:])


def apply_filters(signals, funding_by_pair, max_ext_atr=None, funding_paid_max=None):
    out = []
    for s in signals:
        if max_ext_atr is not None and s.get('ext20_atr') is not None \
                and s['ext20_atr'] > max_ext_atr:
            continue
        if funding_paid_max is not None:
            f = funding_by_pair.get(s['pair'], [])
            ts = int(pd.Timestamp(s['entry_dt']).timestamp() * 1000)
            m = trailing_funding_mean(f, ts)
            if m is not None:
                paid = m if s['side'] == 'LONG' else -m
                if paid > funding_paid_max:
                    continue
        out.append(s)
    return out


def evaluate(signals, raw_by_pair, funding_by_pair, cfg, policy, trail_atr=2.0,
             time_bars=0, cooldown_bars=3):
    trades = []
    for pair, sigs in signals.items():
        df = raw_by_pair[pair]
        trades.extend(simulate_exit_policy(
            sigs, df, cfg, policy=policy, trail_atr=trail_atr,
            time_bars=time_bars, cooldown_bars=cooldown_bars,
            funding=funding_by_pair.get(pair, [])))
    return tabsort(trades)


def tabsort(trades):
    return sorted(trades, key=lambda t: str(t['entry_dt']))


def main():
    import yaml
    ap = argparse.ArgumentParser()
    ap.add_argument('--signals', required=True)
    ap.add_argument('--venue', default='binance')
    ap.add_argument('--window', default='development',
                    choices=('development', 'validation', 'holdout', 'all'))
    ap.add_argument('--json', default=None)
    ap.add_argument('--policies', default='base,trail,hybrid')
    args = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    doc = json.load(open(args.signals))
    signals, raw, funding = {}, {}, {}
    for pair, res in doc['pairs'].items():
        signals[pair] = res['signals']
        raw[pair] = dataset.load_candles(args.venue, pair)
        funding[pair] = _funding(pair, args.venue, raw[pair].ts.iloc[0],
                                raw[pair].ts.iloc[-1])

    def win(trades):
        if args.window == 'all':
            return trades
        a, b = WINDOWS[args.window]
        return [t for t in trades if pd.Timestamp(a) <= pd.Timestamp(t['entry_dt'])
                < pd.Timestamp(b)]

    report = {'window': args.window, 'venue': args.venue, 'variants': {}}
    for policy in [p.strip() for p in args.policies.split(',') if p.strip()]:
        variants = [('base' if policy == 'base' else f'{policy}_atr2.0', policy, 2.0)]
        if policy == 'trail':
            variants += [('trail_atr1.5', 'trail', 1.5), ('trail_atr3.0', 'trail', 3.0)]
        for label, pol, atr in variants:
            tr = win(evaluate(signals, raw, funding, cfg, pol, trail_atr=atr))
            m = analyze.metrics(tr)
            report['variants'][label] = {
                'metrics': m,
                'concentration': analyze.concentration(tr) if tr else None,
                'quality': analyze.quality(tr) if tr else None,
                'bootstrap': analyze.bootstrap_ci(tr) if tr else None,
            }
            print(f'{label:16} n={m["n"] if m else 0:4d} '
                  f'exp={m["expectancy_r"] if m else 0:+.3f} '
                  f'PF={m["pf"] if m else 0} tot={m["total_r"] if m else 0:+.1f} '
                  f'DD={m["maxdd_r"] if m else 0:+.1f}')

    # Pre-registered entry filters (H6 extension, H7 funding).
    for label, kw in (('H6_ext_le_1.0atr', {'max_ext_atr': 1.0}),
                      ('H7_funding_paid_le_3bp', {'funding_paid_max': 0.0003})):
        filt = {p: apply_filters(s, funding, **kw) for p, s in signals.items()}
        tr = win(evaluate(filt, raw, funding, cfg, 'base'))
        m = analyze.metrics(tr)
        report['variants'][label] = {'metrics': m,
                                     'concentration': analyze.concentration(tr) if tr else None,
                                     'quality': analyze.quality(tr) if tr else None,
                                     'bootstrap': analyze.bootstrap_ci(tr) if tr else None,
                                     'signals_kept': sum(len(v) for v in filt.values()),
                                     'signals_total': sum(len(v) for v in signals.values())}
        print(f'{label:24} n={m["n"] if m else 0:4d} '
              f'exp={m["expectancy_r"] if m else 0:+.3f} '
              f'PF={m["pf"] if m else 0} tot={m["total_r"] if m else 0:+.1f}')
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(report, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)


if __name__ == '__main__':
    main()
