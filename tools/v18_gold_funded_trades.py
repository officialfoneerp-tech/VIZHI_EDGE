#!/usr/bin/env python3
"""V18: build the trade-level Golden Oil stream with venue funding charged.

The V17 `gold_oil_trades_tp6.json` R values include 0.07 %/side fees but no
funding. `gold_qualification.py` computes funding-adjusted instrument totals by
charging known funding and the instrument's median published rate for trades
older than the venue's funding-history floor. This tool applies the same rule
to each trade and verifies the per-instrument totals against the committed
`gold_qualification.json` before writing `gold_executable_funded.json`.
"""
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path('/home/ubuntu/edge-v18')
E = ROOT / 'research/external_tech/evidence/strategy'
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, '/home/ubuntu/edge-research-v5/tools')
import gold_qualification as gq  # noqa: E402


def main():
    rows = json.loads((E / 'gold_oil_trades_tp6.json').read_text())['trades']
    qual = json.loads((E / 'gold_qualification.json').read_text())['instruments']
    out = []
    checks = {}
    for key in sorted({r['pair'] for r in rows}):
        trades = [r for r in rows if r['pair'] == key]
        series, floor_ms = gq.funding_series(key)
        median_rate = st.median([r for _t, r in series]) if series else 0.0
        spot = key.endswith('PAXG/USDT')
        kept = []
        for t in trades:
            side = t['side']
            if spot and (side == -1 or str(side).upper() == 'SHORT'):
                continue
            item = dict(t)
            entry_ms, exit_ms = gq._ts(t['entry_dt']), gq._ts(t['exit_available_dt'])
            cost = (gq.funding_cost_r(side, t['entry'], t['risk0'], entry_ms,
                                      exit_ms, series, floor_ms) if series else None)
            if cost is None:
                if spot:
                    cost = 0.0
                else:
                    sign = 1 if side == 1 or str(side).upper() == 'LONG' else -1
                    settlements = max(1, (exit_ms - entry_ms) // gq.FUNDING_MS)
                    cost = sign * t['entry'] * median_rate * settlements / t['risk0']
            item['r_unfunded'] = t['r']
            item['r'] = t['r'] - cost
            item['funding_r'] = round(cost, 5)
            item['funding_source'] = 'known' if (series and floor_ms is None) or (
                series and entry_ms >= floor_ms and not spot) else (
                'spot' if spot else 'median_fallback')
            kept.append(item)
        stt = gq.stats(kept)
        ref = qual[key]['funding_adjusted_median']
        checks[key] = {'n': stt['n'], 'exp': stt['exp'],
                       'ref_n': ref['n'], 'ref_exp': ref['exp'],
                       'matches': (stt['n'] == ref['n']
                                   and abs(stt['exp'] - ref['exp']) <= 0.0005)}
        print(key, checks[key], flush=True)
        out.extend(kept)
    payload = {'tool': 'tools/v18_gold_funded_trades.py',
               'source': str(E / 'gold_oil_trades_tp6.json'),
               'checks': checks, 'all_checks_match': all(
                   c['matches'] for c in checks.values()),
               'trades': out}
    (E / 'gold_executable_funded.json').write_text(
        json.dumps(payload, indent=1, default=str) + '\n')
    print('written', len(out), 'all_match', payload['all_checks_match'])
    return 0 if payload['all_checks_match'] else 1


if __name__ == '__main__':
    sys.exit(main())
