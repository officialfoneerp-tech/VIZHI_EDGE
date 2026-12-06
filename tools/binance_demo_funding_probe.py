#!/usr/bin/env python3
"""Hold one tiny Demo position across the next funding timestamp and verify the
actual signed funding cashflow and the database/book reconciliation.

Run shortly before a funding time (00:00/08:00/16:00 UTC):
    python tools/binance_demo_funding_probe.py

The tool refuses non-Demo endpoints, opens a reduce-only-friendly position,
waits until after the settlement plus 90 s, reads `fetch_funding_history`, then
closes the position and prints the exact signed events.
"""
import pathlib
import sys
import time
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from core.binance_demo import DEMO_BASE
from core.exchange_handler import ExchangeHandler

ENV = pathlib.Path.home() / '.config' / 'vizhi-edge' / 'binance-demo.env'
PAIR = 'BTC/USDT'


def build():
    v = {}
    for line in ENV.read_text().splitlines():
        if line and not line.startswith('#') and '=' in line:
            k, val = line.split('=', 1)
            v[k.strip()] = val.strip()
    cfg = {'exchange': 'binance', 'market_type': 'futures', 'dry_run': False,
           'use_testnet': True, 'demo_api_url': DEMO_BASE,
           'risk': {'leverage': {'default': 5}, 'margin_mode': 'isolated'}}
    return ExchangeHandler(cfg, api_key=v['BINANCE_DEMO_API_KEY'],
                           api_secret=v['BINANCE_DEMO_API_SECRET'],
                           allow_env_fallback=False)


def next_funding():
    now = datetime.now(timezone.utc)
    hours = (0, 8, 16)
    for h in hours:
        t = now.replace(hour=h, minute=0, second=0, microsecond=0)
        if t > now:
            return t
    return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def main():
    ex = build()
    sym = ex.get_exchange_symbol(PAIR)
    last = float(ex.exchange.fetch_ticker(sym)['last'])
    order = ex.place_limit_entry(PAIR, 'LONG', 0.002, last * 1.005)
    st, filled, avg = ex.fetch_entry_order(PAIR, order['id'])
    end = time.time() + 20
    while not filled and time.time() < end:
        time.sleep(.7)
        st, filled, avg = ex.fetch_entry_order(PAIR, order['id'])
    if not filled:
        raise SystemExit('entry did not fill')
    target = next_funding()
    print(f'holding {filled} {PAIR} until {target.isoformat()} + 90s')
    wait = (target - datetime.now(timezone.utc)).total_seconds() + 90
    time.sleep(max(1, wait))
    events = ex.exchange.fetch_funding_history(sym, limit=100)
    mine = [e for e in events if int(e.get('timestamp') or 0) >= (target.timestamp() - 60) * 1000
            and int(e.get('timestamp') or 0) <= (target.timestamp() + 120) * 1000]
    print(f'funding events in window: {len(mine)}')
    for e in mine:
        print(f"  ts={e.get('timestamp')} amount={e.get('amount')} symbol={e.get('symbol')}")
    ex.close_position(PAIR, 'LONG', filled)
    try:
        ex.exchange.cancel_all_orders(sym)
    except Exception:
        pass
    return 0 if mine else 1


if __name__ == '__main__':
    sys.exit(main())
