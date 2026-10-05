"""READ-ONLY look at a Gate.io USDT futures account.

Prints the balance, account mode, position mode, open positions and open
orders of the account whose key is in the environment. It cannot trade:
every request that is not an HTTP GET is refused before it is sent, and the
script calls no order, leverage or position-mode endpoint at all.

    create a READ-ONLY APIv4 key in Gate.io (Perpetual Futures: Read only)
    set GATEIO_READONLY_API_KEY / GATEIO_READONLY_API_SECRET in the environment
    python tools/gateio_account_readonly.py

Credentials come from the environment only and are never printed. Nothing is
read from or written to the platform config, .env or any database.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.gateio_handler import GateioHandler, SETTLE   # noqa: E402

CFG = {'market_type': 'futures', 'dry_run': False,
       'risk': {'leverage': {'default': 10}, 'margin_mode': 'isolated'}}


def get_only(handler):
    """Refuse anything but GET at the HTTP layer."""
    client = handler._client
    real_fetch = client.fetch

    def fetch(url, method='GET', headers=None, body=None):
        if str(method).upper() != 'GET':
            raise SystemExit(f'ABORT: {method} request blocked - this tool is read-only')
        return real_fetch(url, method, headers, body)
    client.fetch = fetch


def report(h, out=print):
    acct = h._futures_account()
    out('futures account (USDT):')
    for k in ('total', 'available', 'position_margin', 'order_margin', 'unrealised_pnl',
              'cross_available', 'bonus', 'point'):
        if k in acct:
            out(f'  {k:18} {acct.get(k)}')
    out('account / position mode:')
    for k in ('margin_mode', 'in_dual_mode', 'enable_new_dual_mode', 'enable_credit',
              'enable_evolved_classic', 'position_mode'):
        if k in acct:
            out(f'  {k:22} {acct.get(k)!r}')
    dual = acct.get('in_dual_mode') in (True, 'true', 'True')
    out(f"  -> position mode: {'DUAL / hedge (NOT supported)' if dual else 'one-way (single)'}")
    try:
        snap = h.get_margin_snapshot()
        out(f'adapter margin snapshot: {snap}')
        w = snap['wallet']
        out(f"  50% cap ${w * 0.5:.4f} | per-trade max ${w * 0.1:.4f} | reserve ${w * 0.05:.4f} | "
            f"spendable ${snap['available'] - w * 0.05:.4f}")
    except Exception as e:
        out(f'adapter margin snapshot REFUSED (entries would be blocked): {type(e).__name__}: {str(e)[:120]}')
    try:
        pos = h.fetch_positions_cached(max_age_s=0)
        out(f'open positions: {len(pos)}')
        for p in pos:
            out(f"  {p['symbol']} {p['side']} {p['contracts']} lev {p['info'].get('leverage')} mode {p['info'].get('mode')}")
    except Exception as e:
        out(f'positions unreadable: {type(e).__name__}: {str(e)[:120]}')
    try:
        out(f'open regular orders: {len(h.fetch_account_open_orders())}')
        out(f'open trigger orders: {len(h.fetch_account_trigger_orders())}')
    except Exception as e:
        out(f'orders unreadable: {type(e).__name__}: {str(e)[:120]}')
    return acct


def main():
    key, secret = os.environ.get('GATEIO_READONLY_API_KEY'), os.environ.get('GATEIO_READONLY_API_SECRET')
    if not key or not secret:
        print('Set GATEIO_READONLY_API_KEY and GATEIO_READONLY_API_SECRET in the environment '
              '(a read-only Gate.io key).')
        return 2
    h = GateioHandler(CFG, api_key=key, api_secret=secret, user_id=0)
    get_only(h)
    print(f'settle: {SETTLE} | host: {h._client.urls["api"]["private"]["futures"]}')
    report(h)
    return 0


if __name__ == '__main__':
    sys.exit(main())
