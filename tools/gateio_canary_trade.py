"""The ONE Gate.io real-money canary: plan it, or execute it.

    python tools/gateio_canary_trade.py --plan        READ-ONLY. Fresh account
                                                      checks, contract minimums,
                                                      safety limits, and the
                                                      exact trade it would send.

    python tools/gateio_canary_trade.py --execute     PLACES ONE REAL ORDER.
                                                      Asks you to type CANARY.

--execute walks the real VIZHI EDGE Gate execution path, in the order run_live
uses it, and stops dead on anything ambiguous:

    DB row first -> isolated leverage verified -> ONE marketable LIMIT entry
    -> settle (filled / partial / resting / unknown) -> stop-loss + take-profit,
    both reduce-only, both read back from Gate -> Telegram open card
    -> ONE reduce-only close -> cancel the leftover protection
    -> verify flat -> close the DB row -> Telegram close card

Rules it enforces on itself:
  * exactly ONE entry. It never re-sends, never places a second order, and
    never "forces" a fill.
  * the smallest EXCHANGE-valid size: order_size_min contracts, nothing larger.
  * if the stop cannot be placed AND verified, the position is closed
    reduce-only immediately - the production policy.
  * any unknown/unverifiable state aborts and prints what to inspect by hand.
    It never guesses, and it never cancels or closes anything it did not create.

LOCAL ONLY: the account and DB are the canary ones under scratch/gateio-canary/.
Credentials come from that database (encrypted) - never from the command line,
never printed.
"""
import argparse
import os
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from gateio_canary_user import app_and_db, report, setup_home          # noqa: E402

UID = 2
# Liquid majors, cheapest single contract first at the time of writing. The
# script re-prices them live and picks the smallest that passes every check.
CANDIDATES = ['BNB/USDT', 'DOGE/USDT', 'SUI/USDT', 'ADA/USDT', 'XRP/USDT',
              'LTC/USDT', 'ETH/USDT', 'BTC/USDT']
SLIP = 0.001        # marketable limit: 0.1% through the ask, so it fills at once
STOP_PCT = 0.05     # 5% away, so neither leg can fire during the canary
TAKE_PCT = 0.05
MAX_SPREAD_BPS = 25.0
CAP_PCT, PER_TRADE_PCT, RESERVE_PCT = 0.50, 0.10, 0.05


class Captured:
    """The real notifier with only the HTTP send replaced, so the cards are
    composed by the production code path and can be shown here.

    The card is captured at `notify_user`, which is where the composed message
    exists. Capturing at `send_message` instead was wrong: that only fires once
    `db.telegram_target(uid)` finds a linked chat, so a canary on an account
    with no Telegram linked printed "(none)" for a trade whose card had in fact
    been built correctly. Delivery is now reported separately from composition.
    """

    def __init__(self):
        from core.notifier import TelegramNotifier
        self.n = TelegramNotifier({})
        self.n.enabled = True
        self.n.chat_id = 'canary'
        self.cards = []          # every card the product composed
        self.sends = []          # (chat_id, message) actually handed to transport
        deliver = self.n.notify_user

        def notify_user(db, trade, message, buttons=None):
            self.cards.append(message)
            return deliver(db, trade, message, buttons=buttons)
        self.n.notify_user = notify_user
        self.n.send_message = lambda message, chat_id=None, **kw: (
            self.sends.append((chat_id, message)), True)[1]

    def __getattr__(self, name):
        return getattr(self.n, name)

    def show(self, label):
        """Print the newest card as Telegram renders it, and say plainly
        whether it reached a chat."""
        import re
        print('\n   ' + label)
        if not self.cards:
            print('   (none - the product composed NO card; that is a reporting fault)')
            return
        text = re.sub(r'<[^>]+>', '', self.cards[-1])
        print('   ' + '\n   '.join(text.splitlines()))
        if self.sends:
            print('   delivered to chat ' + repr(self.sends[-1][0]))
        else:
            print('   NOT delivered: this account has no Telegram chat linked '
                  '(db.telegram_target returned None). The card above is what a '
                  'linked account would receive.')


def die(why, detail=''):
    print(f'\nABORT: {why}')
    if detail:
        print(f'       {detail}')
    print('       Nothing further was sent. Inspect the account before retrying.')
    sys.exit(2)


def handler(db):
    """The Gate adapter built the way the engine builds it, from the stored key.

    Built SAFE: dry_run is forced True here whatever the canary config says, so
    nothing this function returns can place an order. Only arm(), after the
    typed confirmation on --execute, clears it. The first canary attempt sent
    an order id of 'dryrun' precisely because the config's dry_run was carried
    in silently - now the value is decided here, explicitly, every time.
    """
    from core.config_writer import ConfigWriter
    from core.gateio_handler import GateioHandler
    cw = ConfigWriter()
    st = db.get_user_settings(UID) or {}
    if not st.get('api_key_enc') or not st.get('api_secret_enc'):
        die('no Gate.io credential is stored for the canary user')
    cfg = cw.load_config()
    cfg['exchange'] = 'gateio'
    cfg['dry_run'] = True
    h = GateioHandler(cfg, api_key=cw.decrypt_secret(st['api_key_enc']),
                      api_secret=cw.decrypt_secret(st['api_secret_enc']), user_id=UID)
    return h, cfg


def assert_live(h):
    """Refuse to go near an order unless this handler can really place one."""
    if h.dry_run is not False:
        die('refusing to trade: the handler is in dry-run', f'dry_run={h.dry_run!r}')
    if h.public_only is not False:
        die('refusing to trade: the handler has no credentials', f'public_only={h.public_only!r}')
    if h.is_testnet():
        die('refusing: this handler points at the Gate.io testnet, not the live account')
    return True


def assert_real_order_id(oid):
    """A stub id must stop the run, never flow onward as if it were an order."""
    if not oid or str(oid).strip().lower() in ('dryrun', 'none', 'null', 'mock', '0', ''):
        die('the exchange returned a STUB order id, not a real one', f'id={oid!r}')
    return str(oid)


def verify_leverage(h, pair, want):
    """Read the position back from Gate.io. setup_futures_symbol() returns True
    unconditionally in dry-run and says nothing about what the exchange holds,
    so the answer is taken from the exchange instead of from that boolean."""
    from core.gateio_handler import SETTLE, GateioHandler
    m = h._market(pair)
    try:
        raw = h._client.privateFuturesGetSettlePositionsContract(
            {'settle': SETTLE, 'contract': m['id']})
    except Exception as e:
        return False, f'position read failed: {type(e).__name__}'
    if not isinstance(raw, dict):
        return False, f'unexpected position reply type {type(raw).__name__} (dual mode?)'
    lev = raw.get('leverage')
    mode = raw.get('mode') or 'single'
    pmm = raw.get('pos_margin_mode')
    cross = raw.get('cross_leverage_limit')
    detail = (f'leverage={lev!r} mode={mode!r} pos_margin_mode={pmm!r} '
              f'cross_leverage_limit={cross!r} (not a margin-mode signal)')
    # One implementation of the rule, the adapter's, so the tool and the engine
    # can never disagree about what "isolated 10x" means.
    return GateioHandler._leverage_confirmed(raw, want), detail


def preflight(h, cfg):
    """Steps 3 and 4: fresh read-only checks, then the smallest valid trade."""
    print('3. fresh READ-ONLY Gate.io check')
    acct = h._futures_account()
    classic = str(acct.get('margin_mode', '0')) == '0'
    oneway = acct.get('in_dual_mode') in (False, 'false', None)
    report('total USDT', acct.get('total'))
    report('available USDT', acct.get('available'))
    report('position margin', acct.get('position_margin'))
    report('order margin', acct.get('order_margin'))
    report('classic account', classic)
    report('one-way (single) mode', oneway)
    if not classic or not oneway:
        die('the account is not Classic + one-way', f'margin_mode={acct.get("margin_mode")!r} '
                                                    f'in_dual_mode={acct.get("in_dual_mode")!r}')
    snap = h.get_margin_snapshot()
    positions = h.fetch_positions_cached(max_age_s=0)
    orders = h.fetch_account_open_orders()
    triggers = h.fetch_account_trigger_orders()
    report('open positions', len(positions))
    report('open regular orders', len(orders))
    report('open trigger orders', len(triggers))
    if positions or orders or triggers:
        die('the account is not flat', f'{len(positions)} positions, {len(orders)} orders, '
                                       f'{len(triggers)} trigger orders')

    wallet = snap['wallet']
    limits = {'cap': wallet * CAP_PCT, 'per_trade': wallet * PER_TRADE_PCT,
              'reserve': wallet * RESERVE_PCT}
    limits['spendable'] = snap['available'] - limits['reserve']
    print('\n   safety limits in force (50% / 10% / 5%)')
    for k in ('cap', 'per_trade', 'reserve', 'spendable'):
        report(f'   {k}', f'${limits[k]:.4f}')

    print('\n4. smallest valid liquid USDT perpetual')
    lev = float((cfg.get('risk', {}).get('leverage') or {}).get('default', 10))
    tickers = {t['contract']: t for t in h._client.publicFuturesGetSettleTickers({'settle': 'usdt'})}
    rows = []
    for pair in CANDIDATES:
        try:
            m = h._market(pair)
        except Exception:
            continue
        t = tickers.get(m['id'])
        if not t or not h._tradable(m):
            continue
        last = float(t['last'])
        bid, ask = float(t.get('highest_bid') or 0), float(t.get('lowest_ask') or 0)
        spread = ((ask - bid) / last * 1e4) if (bid and ask) else 9e9
        contracts = h.min_contracts(pair)
        base = h.to_base(pair, contracts)
        notional = base * (ask or last)
        margin = notional / lev * 1.001
        ok = (margin <= limits['per_trade'] and margin <= limits['cap']
              and margin <= limits['spendable'] and spread <= MAX_SPREAD_BPS)
        rows.append({'pair': pair, 'last': last, 'ask': ask or last, 'spread': spread,
                     'contracts': contracts, 'base': base, 'notional': notional,
                     'margin': margin, 'ok': ok, 'market': m})
    rows.sort(key=lambda r: r['notional'])
    print(f"   {'pair':<11}{'1ct notional':>13}{'margin':>10}{'spread bps':>12}{'fits':>7}")
    for r in rows:
        print(f"   {r['pair']:<11}{'$%.4f' % r['notional']:>13}{'$%.4f' % r['margin']:>10}"
              f"{r['spread']:>12.2f}{'yes' if r['ok'] else 'NO':>7}")
    usable = [r for r in rows if r['ok']]
    if not usable:
        die('no candidate fits the balance and the safety limits')
    pick = usable[0]

    entry = h.rules.format_price(pick['pair'], pick['ask'] * (1 + SLIP))
    plan = {
        'pair': pick['pair'], 'side': 'LONG', 'contracts': pick['contracts'],
        'base': pick['base'], 'limit_price': entry,
        'stop': h.rules.format_price(pick['pair'], pick['ask'] * (1 - STOP_PCT)),
        'target': h.rules.format_price(pick['pair'], pick['ask'] * (1 + TAKE_PCT)),
        'notional': pick['base'] * entry, 'margin': pick['margin'], 'leverage': lev,
        'taker_fee': float(pick['market']['taker']),
    }
    plan['round_trip_fee'] = plan['notional'] * plan['taker_fee'] * 2
    print('\n   the ONE trade this would send')
    for k in ('pair', 'side', 'contracts', 'base', 'limit_price', 'stop', 'target',
              'notional', 'margin', 'leverage', 'round_trip_fee'):
        report(f'   {k}', plan[k])
    report('   fills immediately', f"marketable: limit {plan['limit_price']} vs ask {pick['ask']}")
    return plan, limits, snap


def settle(h, pair, oid, want_base):
    """The entry's real state. Returns (filled_base, avg). Aborts on anything
    that is not a clean full or partial fill."""
    for attempt in range(6):
        status, filled, avg = h.fetch_entry_order(pair, oid)
        print(f'   settle attempt {attempt + 1}: status={status} filled={filled} avg={avg}')
        if status == 'closed' and filled > 0:
            return filled, avg
        if status == 'open' and filled > 0:
            print('   partial fill - cancelling the remainder (the production rule)')
            if not h.cancel_entry_order(pair, oid):
                die('partial fill and the remainder could not be cancelled', f'order {oid}')
            status, filled, avg = h.fetch_entry_order(pair, oid)
            if status != 'closed' or filled <= 0:
                die('remainder cancelled but the order state is not settled',
                    f'order {oid} status={status} filled={filled}')
            return filled, avg
        if status == 'gone':
            die('the entry order is gone with nothing filled', f'order {oid}')
        time.sleep(1.5)
    die('the entry order never reached a settled state', f'order {oid} - inspect it on Gate.io')


def protect(h, plan, filled):
    """Stop-loss then take-profit, both verified reduce-only on Gate."""
    sl = h.place_stop_loss_order(plan['pair'], 'LONG', filled, plan['stop'])
    if not sl:
        return None, None, 'sl_failed'
    st = h.fetch_order_status(sl, plan['pair'])
    print(f"   SL {sl}: {st}")
    if not st or st.get('status') != 'open':
        return sl, None, 'sl_unverified'
    if st.get('reduce_only') not in (True, 'true'):
        return sl, None, 'sl_not_reduce_only'
    tp = h.place_take_profit_order(plan['pair'], 'LONG', filled, plan['target'])
    if not tp:
        return sl, None, 'tp_failed'
    st2 = h.fetch_order_status(tp, plan['pair'])
    print(f"   TP {tp}: {st2}")
    if not st2 or st2.get('status') != 'open':
        return sl, tp, 'tp_unverified'
    if st2.get('reduce_only') not in (True, 'true'):
        return sl, tp, 'tp_not_reduce_only'
    return sl, tp, 'ok'


def execute(h, db, cfg, plan, snap):
    from core.alerts import fmt_price                                    # noqa: F401
    notifier = Captured()
    pair = plan['pair']

    print('\n5. placing the ONE canary entry')
    assert_live(h)
    if not h.setup_futures_symbol(pair, None):
        die('isolated leverage could not be set')
    ok, detail = verify_leverage(h, pair, plan['leverage'])
    report('leverage read back FROM Gate.io', detail)
    if not ok:
        die('Gate.io does not report isolated one-way leverage as requested', detail)

    # Row BEFORE order, exactly as run_live does it.
    row = db.create_pending({
        'user_id': UID, 'pair': pair, 'side': 'LONG', 'amount': plan['base'],
        'entry_price': plan['limit_price'], 'stop_loss': plan['stop'],
        'take_profit': plan['target'], 'entry_atr': None, 'strategy': 'gateio_canary',
        'is_paper': False, 'zone_key': None})
    if not row:
        die('the pending DB row could not be created - nothing was sent')
    report('DB row (PENDING) id', row['id'])

    assert_live(h)                      # last gate before anything is sent
    order = h.place_limit_entry(pair, 'LONG', plan['base'], plan['limit_price'])
    if not isinstance(order, dict) or order.get('error') or not order.get('id'):
        db.cancel_pending(row['id'], f"canary: {(order or {}).get('message') or 'not accepted'}")
        die('the entry was not accepted', str(order)[:160])
    if str(order.get('id')).strip().lower() in ('dryrun', 'none', 'null', 'mock', '0', ''):
        db.cancel_pending(row['id'], 'dry-run stub, no real exchange order existed')
        die('the handler returned a STUB order id', f"id={order.get('id')!r} - row cancelled")
    oid = assert_real_order_id(order.get('id'))
    db.set_entry_order_id(row['id'], oid)
    report('ENTRY ORDER ID', oid)

    filled, avg = settle(h, pair, oid, plan['base'])
    report('FILLED base', filled)
    report('FILL price', avg)
    opened = db.promote_pending(row['id'], avg or plan['limit_price'], filled)
    if not opened:
        die('the fill could not be promoted in the DB', f'row {row["id"]} order {oid}')
    opened.update(user_id=UID, strategy='gateio_canary', is_paper=False)
    report('DB row now', 'OPEN')

    print('\n6. protection')
    sl, tp, state = protect(h, plan, filled)
    report('protection state', state)
    if state != 'ok':
        print('   protection is NOT confirmed - closing reduce-only immediately (production policy)')
        closed = h.close_position(pair, 'LONG', filled)
        report('emergency reduce-only close', bool(closed))
        for oid2 in (sl, tp):
            if oid2:
                h.cancel_order(oid2, pair)
        db.set_user_health_status(UID, 'SAFE', 'CANARY_PROTECTION_FAILED')
        die(f'protection could not be confirmed ({state}) - the position was flattened')
    db.update_stop_loss(opened['id'], plan['stop'], sl)
    if hasattr(db, 'set_tp_order_id'):
        db.set_tp_order_id(opened['id'], tp)
    report('SL ORDER ID', sl)
    report('TP ORDER ID', tp)

    lev = h.get_leverage(pair)
    notifier.notify_trade_open(opened, 'LIVE', db=db, balance=snap['wallet'],
                               exchange=h, leverage=lev, order_id=oid, protection=state)
    notifier.show('TELEGRAM OPEN CARD')

    print('\n7. closing with ONE reduce-only order')
    pos_before = h.fetch_positions_cached(max_age_s=0)
    report('position before close', [(p['symbol'], p['contracts']) for p in pos_before])
    closed = h.close_position(pair, 'LONG', filled)
    if not closed:
        die('the reduce-only close was not accepted - the position is STILL OPEN',
            f'{pair} {filled} - close it by hand on Gate.io')
    report('close accepted', True)

    flat = None
    for _ in range(8):
        time.sleep(1.5)
        flat = h.fetch_positions_cached(max_age_s=0)
        if not flat:
            break
    report('position after close', [(p['symbol'], p['contracts']) for p in (flat or [])])
    if flat:
        die('the position is not flat after the close', 'inspect it on Gate.io')

    print('   cancelling the leftover protection (both legs outlived the position)')
    for name, oid2 in (('SL', sl), ('TP', tp)):
        cancelled = h.cancel_order(oid2, pair)
        st = h.fetch_order_status(oid2, pair) or {}
        report(f'{name} {oid2}', f"cancel={cancelled} state={st.get('status')}")
        if st.get('status') not in ('stale', 'gone', 'closed'):
            die(f'{name} {oid2} is still live after the close', 'cancel it by hand on Gate.io')
    left_t = [x for x in h.fetch_account_trigger_orders()
              if h.normalize_symbol(x['symbol']) == h.normalize_symbol(pair)]
    left_o = h.fetch_account_open_orders()
    report('trigger orders left', len(left_t))
    report('regular orders left', len(left_o))
    if left_t or left_o:
        die('orders remain on the account after the canary')

    fills = h.exchange.fetch_my_trades(pair, limit=20) or []
    exit_px, fee_total = None, 0.0
    for f in fills:
        for fe in (f.get('fees') or []):
            try:
                fee_total += abs(float(fe.get('cost') or 0))
            except (TypeError, ValueError):
                pass
        if f.get('side') == 'sell':
            exit_px = float(f['price'])
    entry_px = float(avg or plan['limit_price'])
    gross = (exit_px - entry_px) * filled if exit_px else 0.0
    pnl = gross - fee_total
    report('EXIT price', exit_px)
    report('fees (from Gate fills)', f'{fee_total:.8f}')
    report('gross PnL', f'{gross:+.8f}')
    report('realized PnL (net)', f'{pnl:+.8f}')

    db_row = db.close_trade(opened['id'], exit_px or entry_px, pnl, 'Canary close', fees=fee_total)
    report('DB row now', 'CLOSED')
    card_row = dict(opened, exit_price=exit_px or entry_px, pnl=pnl,
                    entry_time=(db_row or {}).get('entry_time'),
                    exit_time=(db_row or {}).get('exit_time'))
    notifier.notify_trade_close(card_row, pnl, 'Canary close', 'LIVE', db=db,
                                balance=None, exchange=h, fee=fee_total, order_id=None)
    notifier.show('TELEGRAM CLOSE CARD')

    after = h._futures_account()
    print('\n   final state')
    report('Gate total USDT', after.get('total'))
    report('Gate available USDT', after.get('available'))
    report('positions', len(h.fetch_positions_cached(max_age_s=0)))
    report('wallet change', f"{float(after['total']) - snap['wallet']:+.8f}")
    return {'entry_order': oid, 'sl': sl, 'tp': tp, 'filled': filled, 'entry': entry_px,
            'exit': exit_px, 'fees': fee_total, 'pnl': pnl}


def main(argv=None):
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--plan', action='store_true', help='read-only; sends nothing')
    g.add_argument('--execute', action='store_true', help='PLACES ONE REAL ORDER')
    ap.add_argument('--yes', action='store_true', help='skip the typed confirmation')
    args = ap.parse_args(argv)

    setup_home()
    appmod, db = app_and_db()
    from dashboard import accounts
    user = db.get_user(UID)
    live = accounts.live_state(db, user)
    st = db.get_user_settings(UID) or {}
    print('canary account')
    report('user', f"{UID} {user['email']}")
    report('live allowed', live['allowed'])
    report('live status', live['status'])
    report('paper_mode', bool(st.get('paper_mode')))
    report('selected exchange', accounts.selected_exchange(db, UID))
    report('health', st.get('health_status'))
    if not live['allowed']:
        die('this account is not Live-approved')
    if st.get('paper_mode'):
        die('this account is still in paper mode')
    if (st.get('health_status') or 'READY') != 'READY':
        die(f"the safety gate is active: {st.get('safe_mode_reason')}")
    print()

    h, cfg = handler(db)
    if not h.is_testnet():
        print('   NOTE: this is Gate.io MAINNET with real funds.\n')
    plan, limits, snap = preflight(h, cfg)

    if args.plan:
        report('dry_run during --plan', h.dry_run)
        report('could this handler place an order?', 'NO - dry_run is True')
        print('\nPLAN ONLY - nothing was sent.')
        return 0

    print('\n' + '=' * 68)
    print('This will place ONE REAL order on Gate.io with REAL money:')
    print(f"  {plan['side']} {plan['contracts']} contract(s) of {plan['pair']} "
          f"= {plan['base']} base, about ${plan['notional']:.4f} notional, "
          f"${plan['margin']:.4f} margin at {plan['leverage']:g}x")
    print('  then a stop-loss and a take-profit, then ONE reduce-only close.')
    print('=' * 68)
    if not args.yes:
        if input('Type CANARY to send it: ').strip() != 'CANARY':
            print('not confirmed - nothing was sent')
            return 1

    # Armed ONLY here: --execute was asked for AND the confirmation was typed.
    report('dry_run before arming', h.dry_run)
    h.dry_run = False
    assert_live(h)
    report('dry_run after arming', h.dry_run)

    out = execute(h, db, cfg, plan, snap)
    print('\nCANARY COMPLETE')
    for k, v in out.items():
        report(k, v)
    return 0


if __name__ == '__main__':
    sys.exit(main())
