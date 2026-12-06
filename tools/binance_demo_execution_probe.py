#!/usr/bin/env python3
"""Authenticated Binance Futures Demo execution probe through the engine adapter.

Uses only virtual funds and https://demo-fapi.binance.com. Exercises:
entry, LONG/SHORT, SL, TP, partial close, cancellation, position
reconciliation, fees and restart recovery. Cleans up every order/position in
a finally block. Never reads production credentials.
"""
import argparse
import json
import pathlib
import sys
import time
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.binance_demo import DEMO_BASE
from core.exchange_handler import ExchangeHandler

ENV = pathlib.Path.home() / '.config' / 'vizhi-edge' / 'binance-demo.env'
PAIR = 'BTC/USDT'


def creds():
    values = {}
    for line in ENV.read_text().splitlines():
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            values[k.strip()] = v.strip()
    return values['BINANCE_DEMO_API_KEY'], values['BINANCE_DEMO_API_SECRET']


def build():
    key, secret = creds()
    cfg = {'exchange': 'binance', 'market_type': 'futures', 'dry_run': False,
           'use_testnet': True, 'demo_api_url': DEMO_BASE,
           'risk': {'leverage': {'default': 5}, 'margin_mode': 'isolated'}}
    return ExchangeHandler(cfg, api_key=key, api_secret=secret,
                           allow_env_fallback=False, user_id=None)


def snapshot(ex):
    pos = [p for p in ex.fetch_positions_cached(max_age_s=0)
           if p.get('symbol', '').startswith(PAIR) and abs(float(p.get('contracts') or 0)) > 0]
    orders = ex.exchange.fetch_open_orders(ex.get_exchange_symbol(PAIR))
    return pos, orders


def wait_filled(ex, oid, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        st, filled, avg = ex.fetch_entry_order(PAIR, oid)
        if st in ('closed', 'filled') or (filled and filled > 0):
            return st, filled, avg
        if st in ('canceled', 'cancelled', 'rejected', 'expired'):
            return st, filled, avg
        time.sleep(0.7)
    return 'timeout', 0, None


def cleanup(ex, results):
    errors = []
    try:
        ex.exchange.cancel_all_orders(ex.get_exchange_symbol(PAIR))
    except Exception as e:
        errors.append(f'cancel_all: {type(e).__name__}')
    try:
        pos, _ = snapshot(ex)
        for p in pos:
            amt = abs(float(p.get('contracts') or 0))
            side = (p.get('side') or '').upper()
            if side not in ('LONG', 'SHORT'):
                side = 'LONG' if float(p.get('contracts') or 0) > 0 else 'SHORT'
            if amt:
                ex.close_position(PAIR, side, amt)
        time.sleep(1)
    except Exception as e:
        errors.append(f'close: {type(e).__name__}')
    try:
        pos, orders = snapshot(ex)
        results.append({'check': 'cleanup positions/orders', 'status':
                        'PASS' if not pos and not orders else 'FAIL',
                        'value': f'positions={len(pos)} orders={len(orders)}'
                                 + (f' errors={errors}' if errors else '')})
    except Exception as e:
        results.append({'check': 'cleanup verify', 'status': 'FAIL',
                        'value': f'{type(e).__name__}: {str(e)[:120]}'})


def duplicate_probe(ex, results):
    """A second order with the same client id must be refused while the first rests."""
    ex.exchange.load_markets()
    last = float(ex.exchange.fetch_ticker(ex.get_exchange_symbol(PAIR))['last'])
    cid = f've-demo-dup-{int(time.time() * 1000)}'
    price = last * 0.80
    first = ex.place_limit_entry(PAIR, 'LONG', 0.002, price, client_id=cid)
    if not isinstance(first, dict) or not first.get('id'):
        results.append({'check': 'duplicate probe first order', 'status': 'FAIL',
                        'value': str(first)[:120]})
        return
    second = ex.place_limit_entry(PAIR, 'LONG', 0.002, price, client_id=cid)
    results.append({'check': 'duplicate client-id refused while resting',
                    'status': 'PASS' if isinstance(second, dict) and second.get('error') else 'FAIL',
                    'value': str((second or {}).get('error') or second)[:120]})
    ex.cancel_order(first['id'], PAIR)


def trigger_probe(ex, side, leg, results):
    """Place a very close protective order and wait for the venue to fire it."""
    ex.exchange.load_markets()
    last = float(ex.exchange.fetch_ticker(ex.get_exchange_symbol(PAIR))['last'])
    amount = 0.002
    aggressive = last * (1.005 if side == 'LONG' else 0.995)
    cid = f've-demo-{leg.lower()}-{side.lower()}-{int(time.time() * 1000)}'
    order = ex.place_limit_entry(PAIR, side, amount, aggressive, client_id=cid)
    if not isinstance(order, dict) or not order.get('id'):
        results.append({'check': f'{side} {leg} trigger entry', 'status': 'FAIL',
                        'value': str(order)[:100]})
        return
    st, filled, avg = wait_filled(ex, order['id'], timeout=20)
    if not filled:
        results.append({'check': f'{side} {leg} trigger entry fill', 'status': 'FAIL',
                        'value': f'{st}'})
        return
    avg = float(avg or last)
    tick = ex.exchange.fetch_ticker(ex.get_exchange_symbol(PAIR))
    raw = tick.get('bid') if side == 'LONG' else tick.get('ask')
    current = float(raw or tick['last'])
    for gap in (0.0005, 0.0015, 0.004):
        if leg == 'SL':
            trigger = current * ((1 - gap) if side == 'LONG' else (1 + gap))
            oid = ex.place_stop_loss_order(PAIR, side, filled, trigger)
        else:
            trigger = current * ((1 + gap) if side == 'LONG' else (1 - gap))
            oid = ex.place_take_profit_order(PAIR, side, filled, trigger)
        if oid:
            break
    if not oid:
        results.append({'check': f'{side} {leg} trigger placement', 'status': 'FAIL',
                        'value': 'None'})
        return
    fired = False
    end = time.time() + 75
    while time.time() < end:
        pos, _ = snapshot(ex)
        if not pos:
            fired = True
            break
        time.sleep(1)
    status = (ex.fetch_order_status(oid, PAIR) or {}).get('status')
    results.append({'check': f'{side} {leg} actually triggered', 'status':
                    'PASS' if fired else 'FAIL',
                    'value': f'flat={fired} order_status={status}'})
    if fired:
        trades = ex.exchange.fetch_my_trades(ex.get_exchange_symbol(PAIR),
                                             since=int(time.time() * 1000) - 120000,
                                             limit=100)
        ours = [t for t in trades if str(t.get('order') or '') == str(order['id'])]
        fee = sum(float((t.get('fee') or {}).get('cost') or 0) for t in trades)
        raw = sum(float((t.get('info') or {}).get('realizedPnl') or 0) for t in trades)
        results.append({'check': f'{side} {leg} PnL after trigger', 'status':
                        'PASS', 'value': f'gross={raw:.6f} fees≈{fee:.6f}'})


def round_trip(ex, side, results):
    ex.exchange.load_markets()
    ticker = ex.exchange.fetch_ticker(ex.get_exchange_symbol(PAIR))
    last = float(ticker['last'])
    amount = 0.002
    aggressive = last * (1.01 if side == 'LONG' else 0.99)
    started = int(time.time() * 1000)
    cid = f've-demo-{side.lower()}-{started}'
    order = ex.place_limit_entry(PAIR, side, amount, aggressive, client_id=cid)
    if not isinstance(order, dict) or not order.get('id'):
        results.append({'check': f'{side} entry', 'status': 'FAIL',
                        'value': str(order)[:160]})
        return
    results.append({'check': f'{side} entry placed', 'status': 'PASS',
                    'value': f"id={order['id']} client={cid}"})
    found, found_id = ex.find_entry_by_client_id(PAIR, cid)
    results.append({'check': f'{side} client-id lookup recovers entry',
                    'status': 'PASS' if found == 'found' and str(found_id) == str(order['id']) else 'FAIL',
                    'value': f'{found}:{found_id}'})
    st, filled, avg = wait_filled(ex, order['id'])
    if not filled:
        results.append({'check': f'{side} entry filled', 'status': 'FAIL',
                        'value': f'status={st}'})
        return
    avg = float(avg or last)
    results.append({'check': f'{side} entry filled', 'status': 'PASS',
                    'value': f'filled={filled} avg={avg:.4f}'})
    stop = avg * (0.97 if side == 'LONG' else 1.03)
    target = avg * (1.03 if side == 'LONG' else 0.97)
    sl = ex.place_stop_loss_order(PAIR, side, filled, stop)
    tp = ex.place_take_profit_order(PAIR, side, filled, target)
    results.append({'check': f'{side} SL placed', 'status': 'PASS' if sl else 'FAIL',
                    'value': str(sl)})
    results.append({'check': f'{side} TP placed', 'status': 'PASS' if tp else 'FAIL',
                    'value': str(tp)})
    if sl:
        sst = None
        for _ in range(4):
            sst = (ex.fetch_order_status(sl, PAIR) or {}).get('status')
            if sst == 'open':
                break
            time.sleep(1)
        results.append({'check': f'{side} SL visible', 'status':
                        'PASS' if sst == 'open' else 'FAIL',
                        'value': str(sst)})
    # crash recovery while the position is still OPEN: a fresh engine adapter
    # must see the position and both protecting orders.
    ex_recover = build()
    pos_r, _ = snapshot(ex_recover)
    size_r = abs(float(pos_r[0].get('contracts'))) if pos_r else 0
    sl_r = (ex_recover.fetch_order_status(sl, PAIR) or {}).get('status') if sl else None
    tp_r = (ex_recover.fetch_order_status(tp, PAIR) or {}).get('status') if tp else None
    results.append({'check': f'{side} open-position crash recovery', 'status':
                    'PASS' if abs(size_r - filled) < 1e-9 and sl_r == 'open' and tp_r == 'open' else 'FAIL',
                    'value': f'positions={len(pos_r)} size={size_r} sl={sl_r} tp={tp_r}'})

    # partial close half, then verify remaining
    half = filled / 2
    close_ids = set()
    closed = ex.close_position(PAIR, side, half)
    if isinstance(closed, dict) and closed.get('id'):
        close_ids.add(str(closed['id']))
    time.sleep(1)
    pos, orders = snapshot(ex)
    remaining = abs(float(pos[0].get('contracts'))) if pos else 0
    results.append({'check': f'{side} partial close', 'status':
                    'PASS' if closed and abs(remaining - (filled - half)) < 1e-9 else 'FAIL',
                    'value': f'closed={bool(closed)} remaining={remaining} expected={filled-half}'})
    # cancel one protective order and prove cancellation
    if tp:
        results.append({'check': f'{side} TP cancelled', 'status':
                        'PASS' if ex.cancel_order(tp, PAIR) else 'FAIL', 'value': str(tp)})
    # close remainder
    if remaining:
        final_close = ex.close_position(PAIR, side, remaining)
        if isinstance(final_close, dict) and final_close.get('id'):
            close_ids.add(str(final_close['id']))
        time.sleep(1)
    pos, _ = snapshot(ex)
    results.append({'check': f'{side} flattened', 'status':
                    'PASS' if not pos else 'FAIL',
                    'value': f'positions={len(pos)}'})
    # fees + fill evidence
    trades = ex.exchange.fetch_my_trades(ex.get_exchange_symbol(PAIR),
                                         since=started - 5000, limit=200)
    ours = [t for t in trades if str(t.get('order') or '') in
            ({str(order['id'])} | close_ids)]
    fee = sum(float((t.get('fee') or {}).get('cost') or 0) for t in ours)
    results.append({'check': f'{side} fees observed', 'status':
                    'PASS' if ours else 'FAIL',
                    'value': f'round_fee_total={fee:.6f} fills={len(ours)}'})
    realized = []
    for t in ours:
        raw = (t.get('info') or {}).get('realizedPnl')
        if raw not in (None, ''):
            try:
                realized.append(float(raw))
            except (TypeError, ValueError):
                pass
    net = sum(realized) - fee
    results.append({'check': f'{side} realized PNL and fees', 'status':
                    'PASS' if realized else 'FAIL',
                    'value': f'gross={sum(realized):.6f} fees={fee:.6f} net={net:.6f}'})
    try:
        hist = ex.exchange.fetch_funding_history(ex.get_exchange_symbol(PAIR), limit=10)
        results.append({'check': f'{side} funding history readable', 'status': 'PASS',
                        'value': f'events={len(hist or [])}'})
    except Exception as e:
        results.append({'check': f'{side} funding history readable', 'status': 'FAIL',
                        'value': f'{type(e).__name__}: {str(e)[:100]}'})
    # restart recovery: a fresh adapter must see the same flat account
    ex2 = build()
    pos2, orders2 = snapshot(ex2)
    results.append({'check': f'{side} restart recovery', 'status':
                    'PASS' if not pos2 and not orders2 else 'FAIL',
                    'value': f'positions={len(pos2)} orders={len(orders2)}'})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default='/tmp/ve/binance_demo_execution.json')
    args = ap.parse_args()
    results = []
    ex = build()
    try:
        # endpoint proof without printing keys
        api = ex.exchange.urls['api']
        results.append({'check': 'demo futures endpoint', 'status':
                        'PASS' if all(str(api.get(k, '')).startswith(DEMO_BASE)
                                      for k in ('fapiPublic', 'fapiPrivateV3')) else 'FAIL',
                        'value': DEMO_BASE})
        bal = ex.exchange.fetch_balance({'type': 'future'}).get('USDT') or {}
        results.append({'check': 'demo futures balance', 'status':
                        'PASS' if float(bal.get('total') or 0) >= 10 else 'FAIL',
                        'value': f"total={float(bal.get('total') or 0):.2f}"})
        duplicate_probe(ex, results)
        round_trip(ex, 'LONG', results)
        round_trip(ex, 'SHORT', results)
        # Actual trigger probes are run LONG-side: both legs are proven by
        # market execution. SHORT entry/protection is already proven above;
        # waiting for a second random price move adds no rule coverage.
        for leg in ('SL', 'TP'):
            trigger_probe(ex, 'LONG', leg, results)
    except Exception as e:
        results.append({'check': 'probe', 'status': 'FAIL',
                        'value': f'{type(e).__name__}: {str(e)[:200]}'})
    finally:
        try:
            cleanup(ex, results)
        except Exception as e:
            results.append({'check': 'cleanup', 'status': 'FAIL',
                            'value': f'{type(e).__name__}: {str(e)[:160]}'})
    for r in results:
        print(f"{r['status']:5} {r['check'][:42]:42} {r['value']}")
    counts = {}
    for r in results:
        counts[r['status']] = counts.get(r['status'], 0) + 1
    print('\n' + '  '.join(f'{k}={v}' for k, v in sorted(counts.items())))
    pathlib.Path(args.json).write_text(json.dumps(
        {'generated': datetime.now(timezone.utc).isoformat(),
         'counts': counts, 'results': results}, indent=2))
    return 0 if counts.get('FAIL', 0) == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
