#!/usr/bin/env python3
"""SIGKILL/restart recovery with an open Binance Demo position.

Parent -> child opens a real Demo position and persists the trade row, then the
parent sends SIGKILL. A fresh process reopens the same SQLite database and
engine adapter, verifies the position/protection, closes it and runs the real
`run_live` reconciler so the database P&L matches the venue fills.

No production credentials, no real money.
"""
import json
import os
import pathlib
import signal
import subprocess
import sys
import time
import types

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import supply_demand as sd_mod
from core.binance_demo import DEMO_BASE
from core.exchange_handler import ExchangeHandler
from database.db_handler import DBHandler
from database.models import Trade

PAIR = 'BTC/USDT'
DBPATH = pathlib.Path('/tmp/ve/demo_restart.db')
STATE = pathlib.Path('/tmp/ve/demo_restart_state.json')
ENV = pathlib.Path.home() / '.config' / 'vizhi-edge' / 'binance-demo.env'


def creds():
    v = {}
    for line in ENV.read_text().splitlines():
        if line and not line.startswith('#') and '=' in line:
            k, val = line.split('=', 1)
            v[k.strip()] = val.strip()
    return v['BINANCE_DEMO_API_KEY'], v['BINANCE_DEMO_API_SECRET']


def build():
    key, secret = creds()
    cfg = {'exchange': 'binance', 'market_type': 'futures', 'dry_run': False,
           'use_testnet': True, 'demo_api_url': DEMO_BASE,
           'risk': {'leverage': {'default': 5}, 'margin_mode': 'isolated'}}
    return ExchangeHandler(cfg, api_key=key, api_secret=secret,
                           allow_env_fallback=False)


def db():
    return DBHandler(f'sqlite:///{DBPATH}')


def positions(ex):
    return [p for p in ex.fetch_positions_cached(max_age_s=0)
            if p.get('symbol', '').startswith(PAIR)
            and abs(float(p.get('contracts') or 0)) > 0]


def cleanup(ex):
    try:
        ex.exchange.cancel_all_orders(ex.get_exchange_symbol(PAIR))
    except Exception:
        pass
    for p in positions(ex):
        ex.close_position(PAIR, (p.get('side') or 'LONG').upper(),
                          abs(float(p.get('contracts') or 0)))
    time.sleep(1)
    return positions(ex)


def child_open():
    handle = db()
    if not handle.get_user(1):
        handle.create_user('restart@example.test', 'password-x1', 'Restart')
    ex = build()
    sym = ex.get_exchange_symbol(PAIR)
    last = float(ex.exchange.fetch_ticker(sym)['last'])
    order = ex.place_limit_entry(PAIR, 'LONG', 0.002, last * 1.005)
    st, filled, avg = 'unknown', 0, None
    end = time.time() + 20
    while time.time() < end:
        st, filled, avg = ex.fetch_entry_order(PAIR, order['id'])
        if filled:
            break
        time.sleep(0.7)
    if not filled:
        raise SystemExit(f'entry not filled: {st}')
    avg = float(avg or last)
    stop = avg * 0.98
    target = avg * 1.02
    sl = ex.place_stop_loss_order(PAIR, 'LONG', filled, stop)
    tp = ex.place_take_profit_order(PAIR, 'LONG', filled, target)
    if not sl or not tp:
        cleanup(ex)
        raise SystemExit('protection placement failed')
    row = handle.log_trade({'user_id': 1, 'pair': PAIR, 'side': 'LONG',
                            'entry_price': avg, 'amount': filled,
                            'stop_loss': stop, 'take_profit': target,
                            'is_paper': False, 'strategy': 'supply_demand'})
    tid = row['id']
    handle.set_entry_order_id(tid, order['id'])
    handle.update_stop_loss(tid, stop, sl)
    handle.set_tp_order_id(tid, tp)
    STATE.write_text(json.dumps({'trade_id': tid, 'entry_id': order['id'],
                                 'stop_id': sl, 'tp_id': tp,
                                 'amount': filled, 'entry': avg,
                                 'opened_ms': int(time.time() * 1000)}))
    print('READY', flush=True)
    time.sleep(300)


def child_verify():
    state = json.loads(STATE.read_text())
    handle = db()
    row = [r for r in handle.get_open_trades(1) if r.id == state['trade_id']]
    if len(row) != 1:
        raise SystemExit('persisted trade row missing after kill')
    ex = build()
    pos = positions(ex)
    sl = (ex.fetch_order_status(state['stop_id'], PAIR) or {}).get('status')
    tp = (ex.fetch_order_status(state['tp_id'], PAIR) or {}).get('status')
    print(f"RESTART position={len(pos)} size={pos[0].get('contracts') if pos else 0} "
          f"sl={sl} tp={tp}")
    if len(pos) != 1 or sl != 'open' or tp != 'open':
        cleanup(ex)
        raise SystemExit('open position or protection was not recovered')
    ex.close_position(PAIR, 'LONG', abs(float(pos[0].get('contracts') or 0)))
    time.sleep(1)

    class SD:
        risk_percent = 2.0
        def start_cooldown(self, *a, **k): pass
        def record_fill(self, *a, **k): pass
        def zones_for(self, df): return []
        def check_entry(self, *a, **k): return None

    res = sd_mod.run_live(SD(), 1, handle, {}, ex, 5000.0,
                          can_enter=False, strategy_name='supply_demand')
    session = handle.get_session()
    try:
        t = session.get(Trade, state['trade_id'])
        if t is None or t.status != 'CLOSED':
            print('reconcile errors:', res.get('errors'))
            cleanup(ex)
            raise SystemExit('database row was not reconciled to CLOSED')
        if t.pnl is None or t.fees is None:
            cleanup(ex)
            raise SystemExit('database PNL/fees missing')
        # The database row must equal the venue's actual fills, not an
        # estimate: realised gross from the closing fills, fees from both legs.
        fills = ex.exchange.fetch_my_trades(ex.get_exchange_symbol(PAIR),
                                           since=int(state['opened_ms']) - 5000,
                                           limit=200) or []
        mine = [f for f in fills if int(f.get('timestamp') or 0)
                >= int(state['opened_ms']) - 2000]
        for f in mine:
            print(f"  FILL {f.get('side')} px={f.get('price')} qty={f.get('amount')} "
                  f"order={f.get('order')} ts={f.get('timestamp')} "
                  f"fee={(f.get('fee') or {}).get('cost')}")
        closes = [f for f in mine if (f.get('side') or '').lower() == 'sell']
        gross = sum((float(f.get('price') or 0) - float(state['entry']))
                    * float(f.get('amount') or 0) for f in closes)
        fee_sum = sum(float((f.get('fee') or {}).get('cost') or 0) for f in mine)
        net = gross - fee_sum     # the ledger books realised PnL net of fees
        pnl_ok = abs(float(t.pnl) - net) <= max(0.02, abs(net) * 0.01)
        fee_ok = abs(float(t.fees) - fee_sum) <= max(0.02, abs(fee_sum) * 0.01)
        print(f"RECONCILED status=CLOSED exit={t.exit_price} pnl={t.pnl} "
              f"fees={t.fees}")
        print(f"VENUE_FILLS closes={len(closes)} gross={gross:.6f} "
              f"fees={fee_sum:.6f} net={net:.6f}")
        if not (pnl_ok and fee_ok):
            cleanup(ex)
            raise SystemExit(f'database != venue fills (pnl_ok={pnl_ok} '
                             f'fee_ok={fee_ok})')
        print('DB_EQUALS_VENUE')
    finally:
        handle.Session.remove()
    left = cleanup(ex)
    if left:
        raise SystemExit('cleanup left a position')
    print('CLEAN positions=0')


def main():
    if len(sys.argv) > 1 and sys.argv[1] == '--child-open':
        child_open()
        return
    if len(sys.argv) > 1 and sys.argv[1] == '--child-verify':
        child_verify()
        return
    DBPATH.parent.mkdir(parents=True, exist_ok=True)
    for p in (DBPATH, STATE):
        p.unlink(missing_ok=True)
    child = subprocess.Popen([sys.executable, __file__, '--child-open'],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True)
    try:
        end = time.time() + 90
        while time.time() < end and not STATE.exists():
            if child.poll() is not None:
                print(child.stdout.read())
                raise SystemExit('opening child died')
            time.sleep(0.5)
        if not STATE.exists():
            raise SystemExit('opening child did not reach READY')
        os.kill(child.pid, signal.SIGKILL)
        child.wait(timeout=10)
        print('KILLED', child.pid)
    finally:
        if child.poll() is None:
            child.kill()
    verify = subprocess.run([sys.executable, __file__, '--child-verify'],
                            capture_output=True, text=True, timeout=120)
    print(verify.stdout.strip())
    if verify.returncode != 0:
        print(verify.stderr.strip())
        # Best-effort cleanup with a fresh process.
        subprocess.run([sys.executable, __file__, '--child-verify'],
                       capture_output=True, text=True, timeout=60)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
