"""Real exchange-client verification — PUBLIC endpoints only, no orders.

Runs the project's own adapters (`core.exchange_handler.ExchangeHandler` for
Binance USDT-M futures and `core.gateio_handler.GateioHandler` for Gate.io)
against the live public APIs and checks the things a bot depends on:

  * real OHLCV retrieval and closed-candle discipline
  * exchange clock skew
  * market metadata / symbol normalisation
  * price and quantity precision, minimum size / minimum notional
  * rate-limit configuration

It never sends an order and never reads a key: both clients are built with
`allow_env_fallback=False`, so they are PUBLIC DATA ONLY even if .env holds
live credentials. Authenticated order placement, stop-loss / take-profit,
partial fills, cancellation and position reconciliation require testnet keys
and are reported BLOCKED here when none are supplied — never faked.

Run:
    venv/bin/python tools/live_client_verify.py
    venv/bin/python tools/live_client_verify.py --json /tmp/client_verify.json
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.exchange_handler import ExchangeHandler      # noqa: E402
from core.gateio_handler import GateioHandler          # noqa: E402

BINANCE_SYMBOL = 'BTC/USDT'
GATE_SYMBOLS = ('BTC/USDT', 'XAU/USDT')


def _public_config():
    with open(os.path.join(ROOT, 'config.yaml')) as f:
        cfg = yaml.safe_load(f)
    cfg['dry_run'] = True          # belt and braces: no live path is installable
    cfg['use_testnet'] = False
    return cfg


def _check(results, venue, name, fn):
    t0 = time.time()
    try:
        value = fn()
        ok = value is not None and value is not False
        results.append({'venue': venue, 'check': name,
                        'status': 'PASS' if ok else 'FAIL',
                        'value': str(value)[:200],
                        'ms': int((time.time() - t0) * 1000)})
        return value
    except Exception as e:
        results.append({'venue': venue, 'check': name, 'status': 'FAIL',
                        'value': f'{type(e).__name__}: {str(e)[:180]}',
                        'ms': int((time.time() - t0) * 1000)})
        return None


def verify_binance(cfg):
    results = []
    try:
        ex = ExchangeHandler(cfg, allow_env_fallback=False)
    except Exception as e:
        return [{'venue': 'binance', 'check': 'construct adapter',
                 'status': 'FAIL', 'value': f'{type(e).__name__}: {e}', 'ms': 0}]

    _check(results, 'binance', 'public-only client (no key used)',
           lambda: ex.public_only is True)
    _check(results, 'binance', 'markets load + BTC/USDT futures symbol',
           lambda: ex.get_exchange_symbol(BINANCE_SYMBOL))

    def candles():
        df = ex.fetch_ohlcv(BINANCE_SYMBOL, '1h', limit=210)
        assert df is not None and len(df) >= 200, f'got {0 if df is None else len(df)} bars'
        step = (df['timestamp'].iloc[-1] - df['timestamp'].iloc[-2]).total_seconds()
        assert step == 3600, f'bar step {step}s'
        assert (df['close'] > 0).all()
        # last bar must be CLOSED: its close time is not in the future
        close_at = df['timestamp'].iloc[-1].tz_convert('UTC').to_pydatetime() \
            if getattr(df['timestamp'].iloc[-1], 'tzinfo', None) else df['timestamp'].iloc[-1]
        assert close_at.timestamp() + 3600 <= time.time() + 5, 'forming bar returned'
        return f'{len(df)} bars, {df["timestamp"].iloc[0]} -> {df["timestamp"].iloc[-1]}'
    _check(results, 'binance', 'real 1h OHLCV (closed bars only)', candles)

    def skew():
        server = ex.exchange.fetch_time()
        delta = abs(server - ex.exchange.milliseconds())
        assert delta < 5000, f'{delta} ms skew'
        return f'{delta} ms'
    _check(results, 'binance', 'exchange clock skew < 5 s', skew)

    _check(results, 'binance', 'market metadata: contract size',
           lambda: (ex.rules.get_market_rules(ex.get_exchange_symbol(BINANCE_SYMBOL))
                    .get('contractSize')))
    _check(results, 'binance', 'price precision',
           lambda: ex.rules.format_price(BINANCE_SYMBOL, 61234.56789))
    _check(results, 'binance', 'amount precision (step)',
           lambda: str(ex.rules.format_amount(BINANCE_SYMBOL, 0.0012345)))

    def limits():
        amt = ex.rules.format_amount(BINANCE_SYMBOL, 0.002)
        ok, msg, min_cost = ex.rules.validate_notional(BINANCE_SYMBOL, amt, 60000.0)
        return f'amount={amt} notional_ok={ok} min_cost={min_cost} ({msg})'
    _check(results, 'binance', 'minimum notional rules read', limits)
    _check(results, 'binance', 'rate-limit configured',
           lambda: ex.exchange.rateLimit and f'rateLimit={ex.exchange.rateLimit}ms')
    return results


def verify_gate(cfg):
    results = []
    try:
        ex = GateioHandler(cfg, allow_env_fallback=False)
    except Exception as e:
        return [{'venue': 'gateio', 'check': 'construct adapter',
                 'status': 'FAIL', 'value': f'{type(e).__name__}: {e}', 'ms': 0}]

    for sym in GATE_SYMBOLS:
        def candles(sym=sym):
            df = ex.fetch_ohlcv(sym, '1h', limit=210)
            assert df is not None and len(df) >= 200, f'got {0 if df is None else len(df)} bars'
            assert (df['close'] > 0).all()
            return f'{len(df)} bars, {df["timestamp"].iloc[0]} -> {df["timestamp"].iloc[-1]}'
        _check(results, 'gateio', f'real 1h OHLCV {sym}', candles)
        _check(results, 'gateio', f'market metadata {sym}',
               lambda sym=sym: (
                   (ex.rules.get_market_rules(sym) or {}).get('contractSize'),
                   ex.rules.format_price(sym, 123.456789),
                   str(ex.rules.format_amount(sym, 12.345678))))
        _check(results, 'gateio', f'min size {sym}',
               lambda sym=sym: ex.rules.min_amount(sym))

    def skew():
        server = ex.exchange.fetch_time()
        delta = abs(server - ex.exchange.milliseconds())
        assert delta < 5000, f'{delta} ms skew'
        return f'{delta} ms'
    _check(results, 'gateio', 'exchange clock skew < 5 s', skew)
    _check(results, 'gateio', 'one-way position mode is never written',
           lambda: ex.ensure_one_way_position_mode() is None)
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=None)
    args = ap.parse_args()
    cfg = _public_config()
    results = verify_binance(cfg) + verify_gate(cfg)

    # The parts that need a key. SQLite/QQ: never inferred from a PASS above.
    for venue in ('binance', 'gateio'):
        for name in ('testnet order placement', 'testnet stop-loss / take-profit',
                     'testnet partial fill + cancel', 'authenticated position reconciliation'):
            results.append({'venue': venue, 'check': name, 'status': 'BLOCKED',
                            'value': 'no testnet API credentials supplied', 'ms': 0})

    print(f"{'VENUE':8} {'STATUS':8} {'CHECK':48} VALUE")
    for r in results:
        print(f"{r['venue']:8} {r['status']:8} {r['check'][:48]:48} {r['value'][:80]}")
    counts = {}
    for r in results:
        counts[r['status']] = counts.get(r['status'], 0) + 1
    print('\n' + '  '.join(f'{k}={v}' for k, v in sorted(counts.items())))
    public_fail = [r for r in results if r['status'] == 'FAIL']
    print('PUBLIC VERDICT:', 'FAIL' if public_fail else 'PASS')
    if args.json:
        with open(args.json, 'w') as f:
            json.dump({'generated': datetime.now(timezone.utc).isoformat(),
                       'counts': counts, 'results': results}, f, indent=2)
        print('written:', args.json)
    return 1 if public_fail else 0


if __name__ == '__main__':
    sys.exit(main())
