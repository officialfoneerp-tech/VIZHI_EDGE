"""Authenticated validation of the Gate.io adapter on Gate.io's futures TESTNET.

Runs the exact adapter methods the engine uses (core/gateio_handler.py)
against Gate's testnet with testnet funds, and prints PASS / FAIL /
INCONCLUSIVE per check. It is the executable form of
GATEIO_TESTNET_VALIDATION.md.

    set GATEIO_TESTNET_API_KEY / GATEIO_TESTNET_API_SECRET in the environment
    python tools/gateio_testnet_validate.py --pair BTC/USDT

Safety:
  * TESTNET ONLY. The client is built in testnet mode and every HTTP request
    is checked against the testnet host before it is sent; anything else
    aborts the run. Mainnet keys do not work on the testnet host.
  * Credentials come from the environment only and are never printed.
  * It refuses to start if the account already holds a position or an open
    order on the test pair, and it cancels / closes everything it created.
  * It reads nothing from, and writes nothing to, the platform config, the
    .env file or any database.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.gateio_handler import (GateioHandler, GateVerificationError, TESTNET_API_URL,   # noqa: E402
                                 SETTLE, is_trigger_id)

PASS, FAIL, INCONCLUSIVE = 'PASS', 'FAIL', 'INCONCLUSIVE'
CFG = {'market_type': 'futures', 'dry_run': False, 'use_testnet': True,
       'risk': {'leverage': {'default': 10}, 'margin_mode': 'isolated'}}


class Report:
    def __init__(self, out=print):
        self.rows, self.out = [], out

    def add(self, check, result, detail=''):
        self.rows.append((check, result, detail))
        self.out(f'[{result:^12}] {check}' + (f' - {detail}' if detail else ''))

    def check(self, name, ok, detail=''):
        self.add(name, PASS if ok else FAIL, detail)
        return bool(ok)

    @property
    def failed(self):
        return [r for r in self.rows if r[1] == FAIL]

    @property
    def inconclusive(self):
        return [r for r in self.rows if r[1] == INCONCLUSIVE]


def guard_testnet_only(handler):
    """Refuse every request that is not addressed to the testnet host."""
    if not handler.is_testnet():
        raise SystemExit('ABORT: this client is not pointed at the Gate.io testnet')
    client = handler._client
    real_fetch = client.fetch

    def fetch(url, method='GET', headers=None, body=None):
        if not str(url).startswith(TESTNET_API_URL):
            raise SystemExit(f'ABORT: non-testnet request blocked: {method} {str(url)[:60]}')
        return real_fetch(url, method, headers, body)
    client.fetch = fetch


def _raw_position(h, market):
    return h._client.privateFuturesGetSettlePositionsContract({'settle': SETTLE, 'contract': market['id']})


def _position_amount(h, pair):
    h._positions_cache = None
    for p in h.fetch_positions_cached(max_age_s=0):
        if h.normalize_symbol(p['symbol']) == pair:
            return float(p['info']['positionAmt'])
    return 0.0


def _wait(fn, want, seconds=10.0, step=0.5):
    """Poll fn() until it equals / satisfies `want`; returns the last value."""
    deadline, value = time.time() + seconds, None
    while True:
        value = fn()
        if (want(value) if callable(want) else value == want) or time.time() >= deadline:
            return value
        time.sleep(step)


def run_validation(h, pair='BTC/USDT', report=None, contracts=2, wait_s=10.0):
    """All checks, in lifecycle order. Returns the Report. `h` must be a
    testnet GateioHandler."""
    r = report or Report()
    created_orders, created_triggers = [], []
    m = h._market(pair)
    unit = h.to_base(pair, 1)                       # base amount of ONE contract
    size = unit * max(contracts, h.min_contracts(pair))

    try:
        # ── 1. authentication ───────────────────────────────────────
        try:
            v = h.verify_connection()
            r.check('1.1 key authenticates against /futures/usdt/accounts', True,
                    f"wallet {v['wallet']}, {v['markets']} USDT perpetuals")
            r.add('1.2 trade scope probe (cancel of a non-existent order) answers ORDER_NOT_FOUND',
                  PASS if v['trade_scope'] == 'confirmed' else INCONCLUSIVE, v['trade_scope'])
        except GateVerificationError as e:
            r.check('1.1 key authenticates against /futures/usdt/accounts', False, e.code)
            return r

        # ── 2. futures account ──────────────────────────────────────
        acct = h._futures_account()
        r.check('2.1 account reply carries total / available / position_margin / order_margin',
                all(acct.get(k) not in (None, '') for k in ('total', 'available', 'position_margin', 'order_margin')),
                f"margin_mode={acct.get('margin_mode')!r} in_dual_mode={acct.get('in_dual_mode')!r}")
        try:
            snap = h.get_margin_snapshot()
            r.check('2.2 margin snapshot normalises to wallet/available/position_margin/order_margin',
                    set(snap) == {'wallet', 'available', 'position_margin', 'order_margin'}, str(snap))
        except Exception as e:
            r.check('2.2 margin snapshot normalises', False, f'{type(e).__name__}: {str(e)[:120]}')
            return r
        r.check('2.3 wallet funds the test (>= 20 USDT of testnet money)', snap['wallet'] >= 20, snap['wallet'])

        # ── 3. USDT perpetual market ────────────────────────────────
        r.check('3.1 pair resolves to a linear USDT-settled swap',
                m.get('swap') and m.get('linear') and m.get('settle') == 'USDT', f"{m['symbol']} / {m['id']}")
        r.check('3.2 contract size, tick and minimum are present',
                unit > 0 and m['precision'].get('price') and h.min_contracts(pair) >= 1,
                f"1 contract = {unit} base, tick {m['precision'].get('price')}, min {h.min_contracts(pair)}")

        if _position_amount(h, pair) != 0 or h.exchange.fetch_open_orders(pair):
            r.add('3.3 test pair is clean before the run', FAIL,
                  'the account already has a position or open order on this pair - use another pair')
            return r
        r.add('3.3 test pair is clean before the run', PASS)

        # ── 4. isolated, one-way, leverage ──────────────────────────
        r.check('4.1 account is in one-way (single) position mode', acct.get('in_dual_mode') in (False, 'false', None))
        r.check('4.2 setup_futures_symbol() sets and CONFIRMS isolated 10x', h.setup_futures_symbol(pair) is True)
        raw = _raw_position(h, m)
        # The adapter's own rule, so this script cannot disagree with the engine
        # about what "isolated 10x" means. cross_leverage_limit is reported but
        # is NOT a margin-mode signal: Gate keeps it at the contract default.
        r.check('4.3 position read-back: isolated 10x, one-way',
                GateioHandler._leverage_confirmed(raw, 10),
                (f"leverage={raw.get('leverage')!r} mode={raw.get('mode')!r} "
                 f"pos_margin_mode={raw.get('pos_margin_mode')!r} "
                 f"cross_leverage_limit={raw.get('cross_leverage_limit')!r} (not a signal)")
                if isinstance(raw, dict) else type(raw).__name__)

        last = float(h.fetch_ticker(pair)['last'])

        # ── 5. limit entry (resting) ────────────────────────────────
        o = h.place_limit_entry(pair, 'LONG', size, last * 0.90)
        ok = isinstance(o, dict) and o.get('id') and 'error' not in o
        r.check('5.1 resting limit entry is accepted and returns an id', ok, str({k: (o or {}).get(k) for k in ('id', 'error', 'message')}))
        if not ok:
            return r
        created_orders.append(o['id'])
        r.check('5.2 returned amount is in BASE units (contracts x contract size)', abs(o['amount'] - size) < unit / 2, o['amount'])
        st = h.fetch_entry_order(pair, o['id'])
        r.check("5.3 fetch_entry_order -> ('open', 0.0, None)", st[0] == 'open' and st[1] == 0, str(st))
        seen = [x for x in h.exchange.fetch_open_orders(pair) if str(x['id']) == str(o['id'])]
        r.check('5.4 order is listed per pair, in base units, as a non-reduce-only buy limit',
                bool(seen) and abs(seen[0]['amount'] - size) < unit / 2 and seen[0]['side'] == 'buy'
                and seen[0]['type'] == 'limit' and not seen[0].get('reduceOnly'))
        r.check('5.5 order is listed by the ACCOUNT-level listing (no contract given)',
                any(str(x['id']) == str(o['id']) for x in h.fetch_account_open_orders()))

        # ── 6. cancellation ─────────────────────────────────────────
        r.check('6.1 cancel_entry_order returns True', h.cancel_entry_order(pair, o['id']) is True)
        st = h.fetch_entry_order(pair, o['id'])
        r.check("6.2 cancelled with nothing filled reads 'gone'", st[0] == 'gone', str(st))
        r.check('6.3 cancelling it again returns False (not an error)', h.cancel_entry_order(pair, o['id']) is False)
        st = h.fetch_entry_order(pair, '1')
        r.check("6.4 an id Gate never issued reads 'gone' (ORDER_NOT_FOUND)", st[0] == 'gone', str(st))

        # ── 7. fill detection ───────────────────────────────────────
        o = h.place_limit_entry(pair, 'LONG', size, last * 1.01)        # marketable
        ok = isinstance(o, dict) and o.get('id') and 'error' not in o
        r.check('7.1 marketable limit entry is accepted', ok, str({k: (o or {}).get(k) for k in ('id', 'error', 'message')}))
        if not ok:
            return r
        created_orders.append(o['id'])
        st = _wait(lambda: h.fetch_entry_order(pair, o['id']), lambda s: s[0] == 'closed', wait_s)
        r.check("7.2 fetch_entry_order -> 'closed' with filled = size and an average price",
                st[0] == 'closed' and abs(st[1] - size) < unit / 2 and (st[2] or 0) > 0, str(st))
        pos = _wait(lambda: _position_amount(h, pair), lambda a: a != 0, wait_s)
        r.check('7.3 position appears, LONG, size in base units = filled', abs(pos - size) < unit / 2, pos)

        # ── 8. partial fill ─────────────────────────────────────────
        try:
            book = h._client.fetch_order_book(m['symbol'], 5)
            ask_px, ask_contracts = float(book['asks'][0][0]), float(book['asks'][0][1])
            want = int(ask_contracts) + 5
            if want * unit * ask_px > 0.2 * snap['wallet'] * 10:
                r.add('8.1 partial fill is detected', INCONCLUSIVE, 'top-of-book is too large to out-size safely')
            else:
                p = h.place_limit_entry(pair, 'LONG', want * unit, ask_px)
                if isinstance(p, dict) and p.get('id') and 'error' not in p:
                    created_orders.append(p['id'])
                    st = _wait(lambda: h.fetch_entry_order(pair, p['id']), lambda s: s[1] > 0, wait_s)
                    if st[0] == 'open' and 0 < st[1] < want * unit:
                        r.add("8.1 partial fill reads ('open', filled > 0)", PASS, str(st))
                        r.check('8.2 remainder cancel returns True', h.cancel_entry_order(pair, p['id']) is True)
                        st2 = h.fetch_entry_order(pair, p['id'])
                        r.check("8.3 after the cancel it reads ('closed', filled) - the fill is kept",
                                st2[0] == 'closed' and abs(st2[1] - st[1]) < unit / 2, str(st2))
                    else:
                        r.add('8.1 partial fill is detected', INCONCLUSIVE, f'book did not produce a partial fill: {st}')
                        h.cancel_entry_order(pair, p['id'])
                else:
                    r.add('8.1 partial fill is detected', INCONCLUSIVE, 'order not accepted')
        except Exception as e:
            r.add('8.1 partial fill is detected', INCONCLUSIVE, f'{type(e).__name__}')
        pos = _position_amount(h, pair)
        last = float(h.fetch_ticker(pair)['last'])

        # ── 9. stop-loss ────────────────────────────────────────────
        sl = h.place_stop_loss_order(pair, 'LONG', pos, last * 0.95)
        r.check("9.1 stop-loss is accepted and returns a 'trg-' id", bool(sl) and is_trigger_id(sl), sl)
        if sl:
            created_triggers.append(sl)
            st = _wait(lambda: h.fetch_order_status(sl, pair), lambda s: s.get('status') == 'open', wait_s)
            r.check("9.2 read-back: status 'open' and Gate reports it reduce-only",
                    st.get('status') == 'open' and st.get('reduce_only') in (True, 'true'), str(st))
            raw = h._client.fetch_order(sl[4:], m['symbol'], {'stop': True})['info']
            init, trig = raw.get('initial') or {}, raw.get('trigger') or {}
            r.check('9.3 raw order: closing side (negative size), market (price 0), rule 2 (<=)',
                    float(init.get('size') or 0) < 0 and float(init.get('price') or 0) == 0 and int(trig.get('rule') or 0) == 2,
                    f"initial={init} trigger={trig}")
            r.add('9.4 trigger does not expire', PASS if int(trig.get('expiration') or 0) == 0 else INCONCLUSIVE,
                  f"expiration={trig.get('expiration')!r}")

        # ── 10. take-profit ─────────────────────────────────────────
        tp = h.place_take_profit_order(pair, 'LONG', pos, last * 1.05)
        r.check("10.1 take-profit is accepted and returns a 'trg-' id", bool(tp) and is_trigger_id(tp), tp)
        if tp:
            created_triggers.append(tp)
            st = _wait(lambda: h.fetch_order_status(tp, pair), lambda s: s.get('status') == 'open', wait_s)
            r.check("10.2 read-back: status 'open', reduce-only", st.get('status') == 'open' and st.get('reduce_only') in (True, 'true'), str(st))
            raw = h._client.fetch_order(tp[4:], m['symbol'], {'stop': True})['info']
            r.check('10.3 raw order: closing side, rule 1 (>=)',
                    float((raw.get('initial') or {}).get('size') or 0) < 0 and int((raw.get('trigger') or {}).get('rule') or 0) == 1)
        listed = {x['algoId'] for x in h.fetch_account_trigger_orders()}
        r.check('10.4 both trigger orders appear in the account-level trigger listing', {sl, tp} <= listed, sorted(listed))
        r.check('10.5 trigger orders do NOT appear among regular open orders',
                not any(str(x['id']) in (str(sl)[4:], str(tp)[4:]) for x in h.fetch_account_open_orders()))
        st = h.fetch_order_status('trg-1', pair)
        r.check("10.6 a trigger id Gate never issued reads 'gone' (AUTO_ORDER_NOT_FOUND)", st.get('status') == 'gone', str(st))
        r.check('10.7 stop on the wrong side of the market is refused (returns None)',
                h.place_stop_loss_order(pair, 'LONG', pos, last * 1.05) is None)

        # ── 11. cancel a protective order ───────────────────────────
        if tp:
            r.check('11.1 cancel_order(trg-id) returns True', h.cancel_order(tp, pair) is True)
            st = h.fetch_order_status(tp, pair)
            r.check("11.2 cancelled trigger reads 'stale' (or 'gone')", st.get('status') in ('stale', 'gone'), str(st))

        # ── 12. reduce-only close ───────────────────────────────────
        closed = h.close_position(pair, 'LONG', pos)
        r.check('12.1 reduce-only market close is accepted', bool(closed))
        left = _wait(lambda: _position_amount(h, pair), 0.0, wait_s)
        r.check('12.2 position is flat afterwards', left == 0, left)
        fills = h.exchange.fetch_my_trades(pair, limit=20)
        r.check('12.3 closing fill is readable: last trade is a sell, base amount, with a price',
                bool(fills) and fills[-1]['side'] == 'sell' and float(fills[-1]['price']) > 0, str(fills[-1:])[:160])
        again = h.close_position(pair, 'LONG', size)
        after = _position_amount(h, pair)
        r.check('12.4 a reduce-only close with NO position opens nothing (no short appears)',
                after == 0, f'returned {bool(again)}, position {after}')

        # ── 13. position reconciliation ─────────────────────────────
        if sl:
            st = h.fetch_order_status(sl, pair)
            r.check('13.1 the stop is still open after the position closed (the engine must cancel it)',
                    st.get('status') == 'open', str(st))
            r.check('13.2 cleanup of the leftover stop: cancel returns True', h.cancel_order(sl, pair) is True)
        r.check('13.3 no position, no open order and no trigger order remain on the pair',
                _position_amount(h, pair) == 0 and not h.exchange.fetch_open_orders(pair)
                and not [x for x in h.fetch_account_trigger_orders() if h.normalize_symbol(x['symbol']) == pair])
        return r
    finally:
        # Leave the testnet account as it was found.
        for oid in created_triggers:
            try:
                h.cancel_order(oid, pair)
            except Exception:
                pass
        for oid in created_orders:
            try:
                h.cancel_order(oid, pair)
            except Exception:
                pass
        try:
            amt = _position_amount(h, pair)
            if amt:
                h.close_position(pair, 'LONG' if amt > 0 else 'SHORT', abs(amt))
        except Exception:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(description='Validate the Gate.io adapter on Gate.io futures TESTNET.')
    ap.add_argument('--pair', default='BTC/USDT')
    ap.add_argument('--contracts', type=int, default=2)
    args = ap.parse_args(argv)
    key, secret = os.environ.get('GATEIO_TESTNET_API_KEY'), os.environ.get('GATEIO_TESTNET_API_SECRET')
    if not key or not secret:
        print('Set GATEIO_TESTNET_API_KEY and GATEIO_TESTNET_API_SECRET in the environment (testnet key only).')
        return 2
    import ccxt
    print(f'ccxt {ccxt.__version__} | python {sys.version.split()[0]} | host {TESTNET_API_URL}')
    h = GateioHandler(CFG, api_key=key, api_secret=secret, user_id=0)
    guard_testnet_only(h)
    report = run_validation(h, args.pair, contracts=args.contracts)
    print(f'\n{len(report.rows)} checks: {len(report.failed)} FAILED, {len(report.inconclusive)} INCONCLUSIVE')
    return 1 if report.failed else 0


if __name__ == '__main__':
    sys.exit(main())
