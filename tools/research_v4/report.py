"""Report builder: turns an evidence JSON into the numbers the documents quote.

    python -m tools.research_v4.report \
        --evidence docs/research_v4/evidence/binance_adaptive_long.json \
        --strategy adaptive \
        --out docs/research_v4/evidence/binance_adaptive_summary.json

Everything here is derived from stored trades; nothing is re-simulated except
the portfolio layer, which uses the shipped `tools/portfolio_sim.py`.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import analyze, portfolio  # noqa: E402


def summarise(trades, candles, strategy, venue, start_equity=1000.0):
    out = {
        'strategy': strategy, 'venue': venue,
        'all': analyze.metrics(trades),
        'funded_only': analyze.metrics(analyze.funded(trades)),
        'by_window': {}, 'concentration': analyze.concentration(trades),
        'regimes': analyze.regime_table(trades),
        'quality': analyze.quality(trades),
        'by_pair': analyze.by_pair(trades),
        'bootstrap': analyze.bootstrap_ci(trades),
    }
    for w in ('development', 'validation', 'holdout'):
        sub = analyze.in_window(analyze.funded(trades), w)
        out['by_window'][w] = analyze.metrics(sub)
    # Portfolio layer on the funded stream (real money cannot hedge a missing
    # funding series) at the conservative research budget.
    funded = analyze.funded(trades)
    port = {}
    for profile in ('research_1pct', 'research_3pct'):
        try:
            res = portfolio.evaluate(funded, candles, profile=profile,
                                     start_equity=start_equity)
            port[profile] = {k: res[k] for k in
                             ('closed', 'net_pnl' if 'net_pnl' in res else 'final_equity',
                              'return_pct', 'max_drawdown_pct', 'rejected',
                              'validation_ok')}
            port[profile]['pf'] = res['dollar_metrics']['pf']
            port[profile]['win_pct'] = res['dollar_metrics']['win_pct']
        except Exception as e:
            port[profile] = {'error': f'{type(e).__name__}: {str(e)[:160]}'}
    out['portfolio'] = port
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--evidence', required=True)
    ap.add_argument('--strategy', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--equity', type=float, default=1000.0)
    args = ap.parse_args()
    doc = json.load(open(args.evidence))
    venue = doc.get('venue')
    trades = []
    pairs = []
    for pair, res in doc['results'][args.strategy].items():
        if 'trades' in res:
            trades.extend(res['trades'])
            pairs.append(pair)
    trades.sort(key=lambda t: str(t['entry_dt']))
    candles = portfolio.candles_for(venue, pairs)
    summary = summarise(trades, candles, args.strategy, venue, args.equity)
    payload = {'generated': __import__('datetime').datetime.now(
                   __import__('datetime').timezone.utc).isoformat(),
               'source': args.evidence, 'n_trades': len(trades),
               'pairs': pairs, 'summary': summary}
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    json.dump(payload, open(args.out, 'w'), indent=2, default=str)
    print(json.dumps({k: v for k, v in summary.items()
                      if k in ('all', 'by_window', 'concentration')}, indent=2,
                     default=str)[:3000])
    print('written', args.out)


if __name__ == '__main__':
    main()
