"""Read-only Binance Demo (testnet) reconciliation (V6).

Answers: does the Demo account hold leftover positions/orders, and do the
signed funding records reconcile with what the platform believes? It issues
ONLY read calls (balance, positions, open orders, trades, income history) and
refuses any non-Demo endpoint. It never creates, cancels or amends an order.

    .venv/bin/python tools/demo_funding_verify.py --json evidence/demo.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
from datetime import datetime, timezone

from dotenv import dotenv_values
import ccxt.async_support as ccxt

from core.binance_demo import (apply_demo_urls, assert_demo_endpoints,
                               guard_requests)

ENV = os.path.expanduser('~/.config/vizhi-edge/binance-demo.env')


async def run():
    cfg = dotenv_values(ENV)
    ex = ccxt.binanceusdm({'apiKey': cfg.get('BINANCE_DEMO_API_KEY'),
                           'secret': cfg.get('BINANCE_DEMO_API_SECRET'),
                           'enableRateLimit': True,
                           'options': {'defaultType': 'future',
                                       'fetchOpenOrders': {
                                           'warnWithoutSymbol': False}}})
    ex.enable_demo_trading(True)
    apply_demo_urls(ex)
    assert_demo_endpoints(ex)
    guard_requests(ex)
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'host': ex.urls['api'].get('fapiPublic'),
           'read_only': True, 'errors': []}
    try:
        bal = await ex.fetch_balance()
        out['balance'] = {k: bal.get(k) for k in ('total', 'free', 'used')}
    except Exception as e:
        out['errors'].append(f'balance: {type(e).__name__}: {e}')
    try:
        pos = await ex.fetch_positions()
        live = [{'symbol': p.get('symbol'), 'side': p.get('side'),
                 'contracts': p.get('contracts'),
                 'notional': p.get('notional'),
                 'unrealizedPnl': p.get('unrealizedPnl'),
                 'leverage': p.get('leverage')}
                for p in pos if float(p.get('contracts') or 0) != 0]
        out['positions'] = live
    except Exception as e:
        out['errors'].append(f'positions: {type(e).__name__}: {e}')
        out['positions'] = []
    try:
        orders = await ex.fetch_open_orders()
        out['open_orders'] = [{'id': o.get('id'), 'symbol': o.get('symbol'),
                               'side': o.get('side'), 'type': o.get('type'),
                               'amount': o.get('amount'),
                               'price': o.get('price')} for o in orders]
    except Exception as e:
        out['errors'].append(f'open_orders: {type(e).__name__}: {e}')
        out['open_orders'] = []
    # trades require a symbol on binanceusdm; use the symbols we already saw
    symbols = sorted({p['symbol'] for p in out.get('positions') or []}
                     | {'BTCUSDT'})
    out['recent_trades'] = []
    for sym in symbols:
        try:
            for t in await ex.fetch_my_trades(sym, limit=20):
                out['recent_trades'].append({
                    'symbol': t.get('symbol'), 'side': t.get('side'),
                    'amount': t.get('amount'), 'price': t.get('price'),
                    'fee': t.get('fee'), 'timestamp': t.get('datetime')})
        except Exception as e:
            out['errors'].append(f'trades {sym}: {type(e).__name__}: {e}')
    income = []
    try:
        rows = await ex.fapiPrivateGetIncome({'incomeType': 'FUNDING_FEE',
                                              'limit': 100})
        for x in rows or []:
            income.append({'symbol': x.get('symbol'),
                           'incomeType': x.get('incomeType'),
                           'income': float(x.get('income') or 0),
                           'asset': x.get('asset'),
                           'time': int(x.get('time') or 0)})
    except Exception as e:
        out['errors'].append(f'income: {type(e).__name__}: {e}')
    out['funding_records'] = income
    out['funding_total'] = float(sum(x['income'] for x in income))
    await ex.close()
    return out


def _funding_log():
    path = '/home/ubuntu/edge-staging/logs/funding.log'
    last = None
    try:
        for line in open(path, errors='replace'):
            if 'amount=' in line and 'symbol=' in line:
                parts = dict(x.split('=', 1) for x in line.split()
                             if '=' in x)
                last = {'amount': float(parts.get('amount', 0)),
                        'symbol': parts.get('symbol'),
                        'ts': int(parts.get('ts', 0))}
    except Exception:
        pass
    return last


def reconcile_db(out, db_path='/home/ubuntu/edge-staging/data/staging.db'):
    rec = {'database': db_path}
    try:
        con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
        rec['trades_rows'] = con.execute('select count(*) from trades').fetchone()[0]
        rec['paper_funding_rows'] = con.execute(
            'select count(*) from paper_funding').fetchone()[0]
        rec['venue_execution_events'] = con.execute(
            'select count(*) from venue_execution_events').fetchone()[0]
        rec['paper_trades_closed'] = con.execute(
            "select count(*) from trades where status='CLOSED'").fetchone()[0]
        rec['paper_trades_missing_funding'] = con.execute(
            "select count(*) from trades where funding is null").fetchone()[0] \
            if 'funding' in [c[1] for c in con.execute(
                'pragma table_info(trades)')] else None
        con.close()
    except Exception as e:
        rec['error'] = f'{type(e).__name__}: {e}'
    rec['demo_positions'] = len(out.get('positions') or [])
    rec['demo_open_orders'] = len(out.get('open_orders') or [])
    rec['funding_records'] = len(out.get('funding_records') or [])
    log = _funding_log()
    rec['funding_log'] = log
    rec['funding_log_matches_exchange'] = bool(
        log and out.get('funding_records') and abs(
            log['amount'] - out['funding_records'][0]['income']) < 1e-9)
    rec['all_paper_trades_closed'] = (rec.get('paper_trades_closed')
                                      == rec.get('trades_rows'))
    rec['passed'] = bool(not (out.get('positions') or [])
                         and not (out.get('open_orders') or [])
                         and rec['funding_log_matches_exchange']
                         and rec['all_paper_trades_closed']
                         and not out.get('errors'))
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default='/tmp/ve/demo_verify.json')
    args = ap.parse_args(argv)
    out = asyncio.run(run())
    out['reconciliation'] = reconcile_db(out)
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=float)
    print(json.dumps({k: v for k, v in out.items()
                      if k in ('balance', 'positions', 'open_orders',
                               'funding_total', 'funding_records',
                               'reconciliation', 'errors')},
                     indent=1, default=float)[:3000])
    print('written', args.json)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
