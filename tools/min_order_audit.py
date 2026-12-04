"""Audit whether small-account risk sizing can meet exchange minimums.

Public market metadata only: no API key, no order. For each venue and pair we
compare the risk-sized notional with the venue's minimum notional/amount at
several account sizes and risk budgets.

    .venv/bin/python tools/min_order_audit.py --venues binance,gate
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

import ccxt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from core.order_constraints import (affordable_risk_pct, min_order_check,
                                    required_margin, risk_notional)  # noqa: E402
from strategy_replay import DEFAULT_PAIRS  # noqa: E402


def _exchange(name):
    if name == 'binance':
        return ccxt.binance({'enableRateLimit': True, 'timeout': 30000,
                             'options': {'defaultType': 'future'}})
    return ccxt.gate({'enableRateLimit': True, 'timeout': 30000,
                      'options': {'defaultType': 'swap'}})


def _limits(market):
    lim = market.get('limits') or {}
    return {'amount': lim.get('amount') or {},
            'cost': lim.get('cost') or {},
            'price': lim.get('price') or {}}


def audit(venues, pairs, equities, risks, stops, leverage, margin_cap):
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'method': 'public market limits; no keys, no orders',
           'accounts': equities, 'risk_percents': risks,
           'stop_percents': stops, 'leverage': leverage,
           'margin_cap_pct': margin_cap, 'venues': {}}
    for venue in venues:
        ex = _exchange(venue)
        ex.load_markets()
        rows = []
        for pair in pairs:
            m = ex.markets.get(pair)
            if not m or not m.get('active', True):
                rows.append({'pair': pair, 'error': 'market not found/active'})
                continue
            try:
                price = float(ex.fetch_ticker(pair)['last'])
            except Exception as e:
                rows.append({'pair': pair, 'error': f'ticker: {type(e).__name__}'})
                continue
            lim = _limits(m)
            contract_size = float(m.get('contractSize') or 1.0)
            amt_min = float((lim['amount'] or {}).get('min') or 0.0)
            cost_min = float((lim['cost'] or {}).get('min') or 0.0)
            cheapest = max(cost_min, amt_min * price * contract_size)
            row = {'pair': pair, 'price': price, 'contract_size': contract_size,
                   'limits': lim, 'min_notional_effective': cheapest,
                   'affordable_risk_pct': {}}
            for eq in equities:
                row['affordable_risk_pct'][str(eq)] = round(
                    affordable_risk_pct(eq, price, lim, 2.0, leverage,
                                        margin_cap, contract_size), 4)
            checks = []
            for eq in equities:
                for rp in risks:
                    for sp in stops:
                        notional = risk_notional(eq, rp, sp)
                        margin = required_margin(notional, leverage)
                        amount = notional / (price * contract_size)
                        ok, why = min_order_check(price, amount, lim,
                                                  contract_size)
                        margin_fits = margin <= eq * margin_cap / 100.0
                        checks.append({'equity': eq, 'risk_pct': rp,
                                       'stop_pct': sp, 'notional': round(notional, 6),
                                       'amount': amount, 'margin': round(margin, 6),
                                       'ok': bool(ok and margin_fits),
                                       'reasons': why + ([] if margin_fits else [
                                           f'margin {margin:.4g} > cap '
                                           f'{eq * margin_cap / 100:.4g}'])})
            row['checks'] = checks
            row['pass_count'] = sum(1 for c in checks if c['ok'])
            row['fail_count'] = len(checks) - row['pass_count']
            rows.append(row)
        out['venues'][venue] = {'pairs': rows,
                                'complete': all('error' not in r for r in rows)}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--venues', default='binance,gate')
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--equities', default='10,25,100')
    ap.add_argument('--risks', default='0.5,1,2,3')
    ap.add_argument('--stops', default='1,2,3,5')
    ap.add_argument('--leverage', type=float, default=10.0)
    ap.add_argument('--margin-cap', type=float, default=30.0)
    ap.add_argument('--json', default='/tmp/ve/min_order_audit.json')
    args = ap.parse_args()
    r = audit(args.venues.split(','), DEFAULT_PAIRS[:args.pairs],
              [float(x) for x in args.equities.split(',')],
              [float(x) for x in args.risks.split(',')],
              [float(x) for x in args.stops.split(',')],
              args.leverage, args.margin_cap)
    for venue, v in r['venues'].items():
        print(f'\n=== {venue} (complete={v["complete"]}) ===')
        for row in v['pairs']:
            if 'error' in row:
                print(f"{row['pair']:20} ERROR {row['error']}")
                continue
            print(f"{row['pair']:20} price={row['price']:.8g} "
                  f"min_notional={row['min_notional_effective']:.4g} "
                  f"pass={row['pass_count']}/{row['pass_count']+row['fail_count']}")
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(r, open(args.json, 'w'), indent=2, default=str)
    print('written', args.json)
    return 0 if all(v['complete'] for v in r['venues'].values()) else 2


if __name__ == '__main__':
    sys.exit(main())
