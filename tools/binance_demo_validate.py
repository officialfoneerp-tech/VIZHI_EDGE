#!/usr/bin/env python3
"""Verify Binance Futures Demo authentication and virtual balance.

Reads ONLY ~/.config/vizhi-edge/binance-demo.env. Refuses any non-demo URL.
Without --exercise it places no order.

    python tools/binance_demo_validate.py
    python tools/binance_demo_validate.py --exercise
"""
import argparse
import pathlib
import sys

import ccxt

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from core.binance_demo import (DEMO_BASE, apply_demo_urls,  # noqa: E402
                               assert_demo_endpoints, guard_requests)

ENV = pathlib.Path.home() / '.config' / 'vizhi-edge' / 'binance-demo.env'


def load():
    if not ENV.is_file():
        raise SystemExit(f'missing {ENV}; run python tools/binance_demo_setup.py')
    values = {}
    for line in ENV.read_text().splitlines():
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            values[k.strip()] = v.strip()
    key = values.get('BINANCE_DEMO_API_KEY')
    secret = values.get('BINANCE_DEMO_API_SECRET')
    if not key or not secret:
        raise SystemExit('demo credentials missing from the env file')
    return key, secret


def guard(exchange):
    try:
        assert_demo_endpoints(exchange)
    except Exception as e:
        raise SystemExit(f'ABORT: {e}') from None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exercise', action='store_true',
                    help='place and cancel one far-from-market demo limit order')
    args = ap.parse_args()
    key, secret = load()
    ex = ccxt.binance({'apiKey': key, 'secret': secret,
                       'enableRateLimit': True,
                       'options': {'defaultType': 'future'}})
    ex.enable_demo_trading(True)
    apply_demo_urls(ex)
    guard(ex)
    guard_requests(ex)
    bal = ex.fetch_balance({'type': 'future'})
    usdt = (bal.get('USDT') or {})
    total = float(usdt.get('total') or 0)
    free = float(usdt.get('free') or 0)
    spot = ex.fetch_balance({'type': 'spot'}).get('USDT') or {}
    print(f'PASS authentication: Binance Futures Demo ({DEMO_BASE})')
    print(f'futures USDT total={total:.2f} free={free:.2f}')
    print(f'spot USDT total={float(spot.get("total") or 0):.2f}')
    if not args.exercise:
        print('No order was placed.')
        return 0
    if total <= 0:
        print('BLOCKED: Demo futures wallet has no USDT. Add virtual funds in '
              'the Binance Demo UI (Transfer/Add Funds), then rerun --exercise.')
        return 2
    market = ex.market('BTC/USDT:USDT')
    ticker = ex.fetch_ticker('BTC/USDT:USDT')
    price = float(ticker['last'])
    step = float(market['limits']['amount']['min'] or 0.001)
    amount = max(step, 0.01)
    limit = round(price * 0.5, int(market['precision']['price'] or 2))
    order = ex.create_order('BTC/USDT:USDT', 'limit', 'buy', amount, limit)
    try:
        print(f"placed demo limit order {order['id']} at {limit} (far below market)")
        fetched = ex.fetch_order(order['id'], 'BTC/USDT:USDT')
        print(f"order status after placement: {fetched.get('status')}")
        ex.cancel_order(order['id'], 'BTC/USDT:USDT')
        print('cancelled demo order; no position opened')
    finally:
        try:
            ex.cancel_order(order['id'], 'BTC/USDT:USDT')
        except Exception:
            pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
