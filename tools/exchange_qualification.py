"""Public-exchange qualification: isolation, precision and native data.

Read-only, no keys, no orders. It proves the platform can obtain independent
exchange-native market metadata/candles for Binance and Gate.io and that the
two feeds are not silently substituted for one another. Authenticated execution
is a separate, BLOCKED step that needs authorized testnet keys.

    .venv/bin/python tools/exchange_qualification.py --venues binance,gate
"""
import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone

import ccxt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from core.market_intelligence import analyze_market  # noqa: E402
from core.order_constraints import affordable_risk_pct, min_order_check  # noqa: E402
from strategy_replay import DEFAULT_PAIRS  # noqa: E402


def _ex(name):
    if name == 'binance':
        return ccxt.binance({'enableRateLimit': True, 'timeout': 30000,
                             'options': {'defaultType': 'future'}})
    return ccxt.gate({'enableRateLimit': True, 'timeout': 30000,
                      'options': {'defaultType': 'swap'}})


def qualify(name, pairs, bars):
    ex = _ex(name)
    ex.load_markets()
    out = {'venue': name, 'exchange_id': ex.id, 'pairs': {}, 'errors': []}
    for pair in pairs:
        m = ex.markets.get(pair)
        if not m:
            out['errors'].append(f'{pair}: market absent')
            continue
        try:
            ohlcv = ex.fetch_ohlcv(pair, '1h', limit=bars)
            if not ohlcv:
                raise ValueError('empty candles')
            import pandas as pd
            df = pd.DataFrame(ohlcv, columns=['ts', 'open', 'high', 'low', 'close', 'v'])
            intel = analyze_market(pair, df[['open', 'high', 'low', 'close']].copy())
            lim = m.get('limits') or {}
            cs = float(m.get('contractSize') or 1.0)
            price = float(df['close'].iloc[-1])
            ok, why = min_order_check(price, float((lim.get('amount') or {}).get('min') or 0.0001),
                                      lim, contract_size=cs)
            out['pairs'][pair] = {
                'active': bool(m.get('active', True)),
                'contract_size': cs,
                'precision': {'amount': str((m.get('precision') or {}).get('amount')),
                              'price': str((m.get('precision') or {}).get('price'))},
                'limits': lim,
                'bars': len(df),
                'first': str(pd.to_datetime(int(df['ts'].iloc[0]), unit='ms', utc=True)),
                'last': str(pd.to_datetime(int(df['ts'].iloc[-1]), unit='ms', utc=True)),
                'last_price': price,
                'candles_sha256': hashlib.sha256(
                    df[['ts', 'open', 'high', 'low', 'close']].to_csv(index=False).encode()
                ).hexdigest(),
                'regime': intel.regime, 'trend_strength': round(intel.trend_strength, 4),
                'volatility_pct': round(intel.volatility_pct, 8),
                'liquidity_regime': intel.liquidity_regime,
                'min_size_ok': ok, 'min_size_reasons': why,
                'affordable_risk_pct_100': round(affordable_risk_pct(100, price, lim, 2.0,
                                                                     10, 30, cs), 4),
            }
        except Exception as e:
            out['errors'].append(f'{pair}: {type(e).__name__}: {str(e)[:160]}')
        time.sleep(ex.rateLimit / 1000.0)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--venues', default='binance,gate')
    ap.add_argument('--pairs', type=int, default=3)
    ap.add_argument('--bars', type=int, default=300)
    ap.add_argument('--json', default='/tmp/ve/exchange_qualification.json')
    args = ap.parse_args()
    pairs = DEFAULT_PAIRS[:args.pairs]
    result = {'generated': datetime.now(timezone.utc).isoformat(),
              'method': 'public metadata + candles only; no keys, no orders',
              'pairs': pairs, 'venues': {}}
    for venue in args.venues.split(','):
        result['venues'][venue] = qualify(venue, pairs, args.bars)
    # Cross-venue check: same symbol must not produce byte-identical candles
    # unless the venue is genuinely the same feed. Different hashes are the
    # expected outcome and prove no silent substitution.
    v = result['venues']
    names = list(v)
    if len(names) >= 2:
        a, b = names[0], names[1]
        result['cross_venue'] = {}
        for p in pairs:
            ca = (v[a]['pairs'].get(p) or {}).get('candles_sha256')
            cb = (v[b]['pairs'].get(p) or {}).get('candles_sha256')
            result['cross_venue'][p] = {'independent_hashes': bool(ca and cb and ca != cb)}
    for name, d in v.items():
        print(f"{name}: pairs={len(d['pairs'])} errors={len(d['errors'])}")
        for p, x in d['pairs'].items():
            print(f"  {p:18} price={x['last_price']:.8g} cs={x['contract_size']:g} "
                  f"regime={x['regime']} min_ok={x['min_size_ok']}")
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(result, open(args.json, 'w'), indent=2, default=str)
    print('written', args.json)
    ok = all(not d['errors'] for d in v.values())
    return 0 if ok else 2


if __name__ == '__main__':
    sys.exit(main())
