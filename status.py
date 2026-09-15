"""One-screen view of every trading account: balance, live positions, the
resting orders actually sitting on Binance, and today's trades.

Reads the exchange directly rather than trusting the database, so a drift
between the two shows up immediately.

Usage: ./venv/bin/python status.py
"""
import os
from datetime import datetime, timezone

import yaml
from dotenv import load_dotenv

load_dotenv()

from core.config_writer import ConfigWriter
from core.exchange_handler import ExchangeHandler
from database.db_handler import DBHandler


def main():
    cfg = yaml.safe_load(open('config.yaml'))
    cw = ConfigWriter()
    db = DBHandler(os.environ.get('DATABASE_URL', 'sqlite:///database/tradingbot.db'))

    beat = db.get_meta('last_cycle')
    if beat:
        parsed = datetime.fromisoformat(beat)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - parsed).total_seconds()
        state = 'ok' if age < 180 else 'STALE'
        print(f'engine last cycle: {int(age)}s ago  [{state}]')
    print(f'platform state   : {db.get_bot_state()}\n')

    for u in db.list_trading_roster():
        uid = u['id']
        st = db.get_user_settings(uid)
        flags = []
        if not u['api_connected']: flags.append('no api key')
        if not u['bot_enabled']:   flags.append('bot stopped')
        if not u['sub_active']:    flags.append('no subscription')
        if u['status'] != 'active': flags.append(u['status'])

        print(f"── user {uid}  {u['email']}")
        print(f"   risk {st['risk_per_trade_percent']}%/trade · max {st['max_open_trades']} open"
              + (f"   ⚠ {', '.join(flags)}" if flags else '   ✓ trading'))

        if not u['api_connected']:
            print()
            continue

        try:
            ex = ExchangeHandler(cfg,
                                 api_key=cw.decrypt_secret(st['api_key_enc']),
                                 api_secret=cw.decrypt_secret(st['api_secret_enc']),
                                 user_id=uid)
            wallet, avail = ex.get_wallet_balance(), ex.get_balance()
            print(f'   wallet ${wallet:,.2f}   available ${avail:,.2f}')

            positions = ex.fetch_positions_cached()
            db_open = {t.pair: t for t in db.get_open_trades(user_id=uid)}

            if positions:
                for p in positions:
                    i = p['info']
                    amt = float(i.get('positionAmt', 0) or 0)
                    sym = p['symbol'].replace(':USDT', '')
                    tracked = db_open.get(sym.replace(':USDT', ''))
                    mark = ex._num(i.get('markPrice'))
                    upnl = ex._num(i.get('unRealizedProfit'))
                    tag = '' if tracked else '  ⚠ NOT IN DB'
                    print(f"   position {sym} {'SHORT' if amt < 0 else 'LONG'} "
                          f"qty={abs(amt):g} mark={mark:g} uPnL=${upnl:+.4f}{tag}")
                    if tracked:
                        # Check the order ids the bot stored, not fetch_open_orders:
                        # stops and targets are placed as ALGO orders, which do
                        # not appear in the plain open-orders list and would look
                        # alarmingly "MISSING" when they are in fact live.
                        for label, oid in (('stop', tracked.stop_order_id),
                                           ('target', getattr(tracked, 'tp_order_id', None))):
                            if not oid:
                                print(f'     {label}: NONE PLACED')
                                continue
                            try:
                                o = ex.fetch_order_status(oid, tracked.pair)
                                state = (o or {}).get('status', 'unknown')
                                mark = 'live' if state == 'open' else state.upper()
                                print(f'     {label}: {mark}')
                            except Exception as e:
                                print(f'     {label}: check failed ({e})')
                        if abs(amt) - tracked.amount > tracked.amount * 0.01:
                            print(f'     ⚠ exchange holds {abs(amt):g} but the bot only opened '
                                  f'{tracked.amount:g} — the rest is unprotected manual size')
            else:
                print('   no open positions')

            # DB rows with no matching exchange position
            live_syms = {p['symbol'].replace(':USDT', '') for p in positions}
            for pair, t in db_open.items():
                if pair not in live_syms:
                    print(f'   ⚠ DB says #{t.id} {pair} is OPEN but the exchange has no position')
        except Exception as e:
            print(f'   exchange error: {e}')

        today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
        rows = [d for d in db.get_daily_reports(user_id=uid) if d['date'] == today]
        if rows:
            d = rows[0]
            print(f"   today: {d['total_trades']} trades, {d['wins']}W/{d['losses']}L, "
                  f"{d['win_rate']}% win, ${d['daily_pnl']:+.4f}")
        else:
            print('   today: no closed trades')
        print()


if __name__ == '__main__':
    main()

