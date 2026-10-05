"""Gate.io LIVE lifecycle through the UNCHANGED engine code.

core.supply_demand.run_live() and core.user_runtime.UserRuntime are the same
functions Binance runs; here they are given a real GateioHandler over the
Gate REST simulator (gate_sim.py). What is asserted is the engine's behaviour
- DB status follows confirmed exchange state, no duplicate entry, a position
is never knowingly left unprotected - together with the requests that
actually reached "Gate".

    NEW ENTRY -> DB PENDING -> limit order -> immediate settlement check
    -> FILLED / PARTIAL / RESTING / GONE / UNKNOWN -> OPEN on confirmed fill
    -> protection -> reconciliation
"""
import types

import ccxt
import pytest

import gate_sim as gs
from core import supply_demand as sd_mod
from core.gateio_handler import GateioHandler
from test_live_entry_safety import FakeDB as _BaseDB, signal, strategy, market, reasons

CFG = {'exchange': 'binance', 'market_type': 'futures', 'dry_run': False,
       'risk': {'leverage': {'default': 10}, 'margin_mode': 'isolated'}}
EQUITY = 1000.0
# 2% of $1000 over a 2.5% stop at 1.0  ->  800 units, $800 notional, $80 margin at 10x
SIG = {'AAA/USDT': signal(1.0, 0.975)}


class DB(_BaseDB):
    def __init__(self, rows=()):
        super().__init__(rows)
        self.closed, self.health = {}, []

    def close_trade(self, tid, exit_px, pnl, reason, fees=None):
        r = self.rows[tid]
        r.status = 'CLOSED'
        self.closed[tid] = (exit_px, reason)
        return {'id': tid, 'pair': r.pair}

    def update_open_amount(self, tid, amount):
        self.rows[tid].amount = amount

    def set_user_health_status(self, uid, status, reason=None):
        self.health.append((status, reason))
        return True


def setup(**sim_kw):
    sim = gs.GateSim(**sim_kw)
    h = GateioHandler(CFG, api_key=gs.GOOD_KEY, api_secret=gs.GOOD_SECRET, user_id=1,
                      client_class=sim.client_class())
    return h, sim, DB()


def run(h, db, signals=None, can_enter=True, zones=True, pairs=None, **kw):
    signals = signals or {}
    mk = market(pairs if pairs is not None else list(signals))
    return sd_mod.run_live(strategy(signals, zones=zones), 1, db, h.tradable_market(mk), h, EQUITY,
                           max_open=10, can_enter=can_enter, strategy_name='supply_demand', **kw)


def only_row(db):
    assert len(db.rows) == 1
    return next(iter(db.rows.values()))


def entries(sim):
    return sim.calls('POST', '/futures/usdt/orders$')


def entry_orders(sim):
    return [r for r in entries(sim) if not r['body'].get('reduce_only')]


def open_triggers(sim):
    return {str(p['id']): p for p in sim.price_orders.values() if p['status'] == 'open'}


# ================================================================= ENTRY
class TestEntryLifecycle:
    def test_new_entry_rests_and_the_row_stays_pending(self):
        h, sim, db = setup()
        res = run(h, db, SIG)
        row = only_row(db)
        assert row.status == 'PENDING' and row.entry_order_id in sim.orders
        assert entries(sim)[0]['body'] == {'contract': 'AAA_USDT', 'size': 800, 'price': '1'}
        assert res['placed'] == ['AAA/USDT'] and sim.price_orders == {}
        assert sim.calls('POST', 'leverage')[0]['query'] == {'leverage': '10'}      # isolated 10x first

    def test_row_is_written_before_the_order_is_sent(self):
        h, sim, db = setup()
        seen = {}
        real = sim._create_order

        def spy(*a, **k):
            seen['rows'] = [r.status for r in db.rows.values()]
            return real(*a, **k)
        sim._create_order = spy
        run(h, db, SIG)
        assert seen['rows'] == ['PENDING']

    def test_immediate_fill_is_protected_in_the_same_call(self):
        h, sim, db = setup()
        sim.fill_mode['AAA_USDT'] = 'fill'
        res = run(h, db, SIG)
        row = only_row(db)
        assert row.status == 'OPEN' and row.amount == pytest.approx(800)
        assert row.stop_order_id.startswith('trg-') and row.tp_order_id.startswith('trg-')
        live = open_triggers(sim)
        assert {row.stop_order_id[4:], row.tp_order_id[4:]} == set(live)           # real remote ids stored
        assert all(p['initial']['is_reduce_only'] and p['initial']['size'] == -800 for p in live.values())
        assert res['filled'] == ['AAA/USDT'] and res['safe_mode_trigger'] is None
        assert sim.positions['AAA_USDT']['size'] == 800

    def test_partial_fill_cancels_the_remainder_and_protects_the_filled_part(self):
        h, sim, db = setup()
        sim.fill_mode['AAA_USDT'] = 'partial'
        run(h, db, SIG)
        row = only_row(db)
        assert row.status == 'OPEN' and row.amount == pytest.approx(400)
        assert sim.orders[row.entry_order_id]['finish_as'] == 'cancelled'
        assert [p['initial']['size'] for p in open_triggers(sim).values()] == [-400, -400]
        assert sim.positions['AAA_USDT']['size'] == 400

    def test_resting_order_that_fills_later_is_promoted_and_protected(self):
        h, sim, db = setup()
        run(h, db, SIG)
        row = only_row(db)
        sim.fill(row.entry_order_id)
        res = run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert row.status == 'OPEN' and row.stop_order_id and row.tp_order_id
        assert res['filled'] == ['AAA/USDT'] and len(open_triggers(sim)) == 2

    def test_partial_fill_of_a_resting_order_on_a_later_cycle(self):
        h, sim, db = setup()
        run(h, db, SIG)
        row = only_row(db)
        sim.fill(row.entry_order_id, contracts=300)
        run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert row.status == 'OPEN' and row.amount == pytest.approx(300)
        assert sim.orders[row.entry_order_id]['status'] == 'finished'
        assert [p['initial']['size'] for p in open_triggers(sim).values()] == [-300, -300]

    def test_order_gone_from_the_exchange_cancels_the_row(self):
        h, sim, db = setup()
        run(h, db, SIG)
        row = only_row(db)
        h.cancel_order(row.entry_order_id, 'AAA/USDT')                # cancelled outside the bot
        run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert row.status == 'CANCELLED' and sim.price_orders == {}

    @pytest.mark.parametrize('fault', [ccxt.RequestTimeout, ccxt.NetworkError, 'TOO_BUSY', 'TOO_FAST',
                                       'INVALID_SIGNATURE'])
    def test_temporary_fetch_error_never_cancels_a_real_pending_order(self, fault):
        h, sim, db = setup()
        run(h, db, SIG)
        row = only_row(db)
        sim.inject('GET', '/futures/usdt/orders/', fault, times=3)
        run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert row.status == 'PENDING' and sim.orders[row.entry_order_id]['status'] == 'open'
        run(h, db, can_enter=False, pairs=['AAA/USDT'])                # readable again: still resting
        assert row.status == 'PENDING'

    def test_unknown_placement_is_never_sent_twice_and_is_adopted(self):
        """The POST times out AFTER Gate accepted the order. The row stays
        PENDING with no id, nothing is re-sent, and the next cycle finds the
        resting order and adopts it."""
        h, sim, db = setup()
        real = sim._create_order

        def accepted_then_timeout(*a, **k):
            real(*a, **k)
            raise ccxt.RequestTimeout('read timed out')
        sim._create_order = accepted_then_timeout
        run(h, db, SIG)
        row = only_row(db)
        assert row.status == 'PENDING' and row.entry_order_id is None
        sim._create_order = real
        res = run(h, db, SIG)                                          # same signal again
        assert len(entry_orders(sim)) == 1                             # NOT duplicated
        assert row.entry_order_id == str(next(iter(sim.orders)))       # adopted
        assert row.status == 'PENDING' and res['safe_mode_trigger'] is None

    def test_unknown_placement_that_never_reached_gate_is_cancelled_when_confirmed_absent(self):
        h, sim, db = setup()
        sim.inject('POST', '/futures/usdt/orders$', ccxt.RequestTimeout)
        run(h, db, SIG)
        row = only_row(db)
        assert row.status == 'PENDING' and row.entry_order_id is None
        run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert row.status == 'CANCELLED' and len(entry_orders(sim)) == 1

    def test_unknown_placement_that_became_a_position_raises_safe(self):
        h, sim, db = setup()
        sim.fill_mode['AAA_USDT'] = 'fill'
        real = sim._create_order

        def filled_then_timeout(*a, **k):
            real(*a, **k)
            raise ccxt.RequestTimeout('read timed out')
        sim._create_order = filled_then_timeout
        run(h, db, SIG)
        sim._create_order = real
        res = run(h, db, SIG)
        assert res['safe_mode_trigger'] == 'UNTRACKED_POSITION_FROM_LOST_ORDER'
        assert only_row(db).status == 'PENDING' and len(entry_orders(sim)) == 1

    def test_no_duplicate_entry_while_the_pair_is_busy(self):
        h, sim, db = setup()
        for _ in range(3):
            run(h, db, SIG)
        assert len(entry_orders(sim)) == 1 and len(db.rows) == 1

    def test_definitive_rejection_cancels_the_row_without_exchange_text(self):
        h, sim, db = setup()
        sim.inject('POST', '/futures/usdt/orders$', 'BALANCE_NOT_ENOUGH')
        run(h, db, SIG)
        assert only_row(db).status == 'CANCELLED'
        reason = [c for c in db.calls if c[0] == 'cancel_pending'][0][2]
        assert reason == 'Exchange rejected: insufficient_margin'
        assert 'BALANCE_NOT_ENOUGH' not in reasons(db)['AAA/USDT'][1]

    def test_leverage_not_confirmed_places_nothing(self):
        h, sim, db = setup()
        sim.inject('POST', 'leverage', 'LEVERAGE_TOO_HIGH')
        run(h, db, SIG)
        assert db.rows == {} and entries(sim) == []
        assert reasons(db)['AAA/USDT'] == ('REJECTED', 'LEVERAGE_SETUP_FAILED')

    def test_pairs_gate_does_not_list_are_not_offered_to_the_strategy(self):
        h, sim, db = setup()
        res = run(h, db, {'1000PEPE/USDT': signal(1.0, 0.975), 'DELIST/USDT': signal(1.0, 0.975)})
        assert db.rows == {} and entries(sim) == [] and res['placed'] == []

    def test_dry_run_sends_nothing(self):
        h, sim, db = setup()
        h.dry_run = True
        run(h, db, SIG)
        assert not sim.calls('POST')

    def test_zone_drop_cancels_only_after_confirmation(self):
        h, sim, db = setup()
        run(h, db, SIG)
        row = only_row(db)
        sim.inject('DELETE', '/futures/usdt/orders/', ccxt.RequestTimeout)
        run(h, db, can_enter=False, zones=False, pairs=['AAA/USDT'])
        assert row.status == 'PENDING'                                 # cancel failed: kept
        run(h, db, can_enter=False, zones=False, pairs=['AAA/USDT'])
        assert row.status == 'CANCELLED' and sim.orders[row.entry_order_id]['finish_as'] == 'cancelled'


# ============================================================ PROTECTION
def filled(sim_kw=None):
    h, sim, db = setup(**(sim_kw or {}))
    sim.fill_mode['AAA_USDT'] = 'fill'
    return h, sim, db


class TestProtectionSafety:
    def test_sl_and_tp_are_created_verified_and_stored(self):
        h, sim, db = filled()
        res = run(h, db, SIG)
        row = only_row(db)
        sl, tp = sim.price_orders[row.stop_order_id[4:]], sim.price_orders[row.tp_order_id[4:]]
        assert (sl['trigger']['rule'], sl['trigger']['price']) == (2, '0.975')
        assert (tp['trigger']['rule'], tp['trigger']['price']) == (1, '1.05')
        assert res['bracketed'] == ['AAA/USDT']                        # read back as open
        assert sim.calls('GET', '/futures/usdt/price_orders/')

    def test_sl_failure_closes_reduce_only_and_requests_safe(self):
        h, sim, db = filled()
        sim.inject('POST', '/futures/usdt/price_orders', 'AUTO_TRIGGER_PRICE_LESS_LAST')   # the SL
        res = run(h, db, SIG)
        assert res['safe_mode_trigger'] == 'UNPROTECTED_POSITION_FLATTENED'
        assert sim.positions['AAA_USDT']['size'] == 0
        close = entries(sim)[-1]['body']
        assert close['reduce_only'] is True and close['size'] == -800 and close['tif'] == 'ioc'
        # next cycle: the row is closed from the real fill, the leftover target is cleaned up
        row = only_row(db)
        run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert row.status == 'CLOSED' and open_triggers(sim) == {}

    def test_sl_failure_blocks_further_entries_in_the_same_cycle(self):
        h, sim, db = filled()
        sim.fill_mode['BBB_USDT'] = 'fill'
        sim.inject('POST', '/futures/usdt/price_orders', ccxt.RequestTimeout)
        sigs = {'AAA/USDT': signal(1.0, 0.975, rr=5), 'BBB/USDT': signal(1.0, 0.975, rr=2)}
        res = run(h, db, sigs)
        assert res['safe_mode_trigger'] == 'UNPROTECTED_POSITION_FLATTENED'
        assert [r['body']['contract'] for r in entry_orders(sim)] == ['AAA_USDT']

    def test_sl_failure_and_close_failure_is_reported_as_exposed(self):
        h, sim, db = filled()
        real = sim._create_order

        def no_closes(client, url, method, headers, data):
            if data.get('reduce_only'):
                raise ccxt.RequestTimeout('close timed out')
            return real(client, url, method, headers, data)
        sim._create_order = no_closes
        sim.inject('POST', '/futures/usdt/price_orders', 'BALANCE_NOT_ENOUGH', times=1)
        res = run(h, db, SIG)
        assert res['safe_mode_trigger'] == 'UNPROTECTED_POSITION_CLOSE_FAILED'
        row = only_row(db)
        assert row.status == 'OPEN' and sim.positions['AAA_USDT']['size'] == 800
        # the stop is retried every cycle while the position is exposed
        run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert row.stop_order_id and row.stop_order_id[4:] in open_triggers(sim)

    def test_sl_that_gate_does_not_mark_reduce_only_is_treated_as_failed(self):
        h, sim, db = filled()
        sim.ignore_reduce_only = True
        real = sim._create_order

        def regular_orders_behave(c, u, m, hd, d):      # only the trigger service misbehaves
            sim.ignore_reduce_only = False
            try:
                return real(c, u, m, hd, d)
            finally:
                sim.ignore_reduce_only = True
        sim._create_order = regular_orders_behave
        res = run(h, db, SIG)
        assert res['safe_mode_trigger'] == 'UNPROTECTED_POSITION_FLATTENED'
        assert open_triggers(sim) == {} and sim.positions['AAA_USDT']['size'] == 0

    def test_tp_failure_keeps_the_position_and_retries(self):
        h, sim, db = filled()
        real_tp, calls = h.place_take_profit_order, []

        def flaky(*a):
            calls.append(a)
            return None if len(calls) == 1 else real_tp(*a)
        h.place_take_profit_order = flaky
        res = run(h, db, SIG)
        row = only_row(db)
        assert res['safe_mode_trigger'] is None and row.status == 'OPEN'
        assert row.stop_order_id and not row.tp_order_id
        assert sim.positions['AAA_USDT']['size'] == 800                # kept: the stop is verified
        run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert row.tp_order_id and len(open_triggers(sim)) == 2
        assert len(sim.calls('POST', '/futures/usdt/price_orders')) == 2      # SL once, TP once

    def test_no_double_bracket_over_many_cycles(self):
        h, sim, db = filled()
        run(h, db, SIG)
        for _ in range(4):
            run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert len(sim.price_orders) == 2 and len(open_triggers(sim)) == 2

    def test_unverifiable_stop_is_kept_not_flattened_and_not_duplicated(self):
        h, sim, db = filled()
        sim.inject('GET', '/futures/usdt/price_orders/', ccxt.RequestTimeout, times=10)
        res = run(h, db, SIG)
        row = only_row(db)
        assert res['safe_mode_trigger'] is None and sim.positions['AAA_USDT']['size'] == 800
        assert row.stop_order_id                                       # id stored, re-checked later
        sim._faults.clear()
        run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert len(sim.price_orders) == 2                              # SL not re-placed

    def test_fresh_trigger_order_not_visible_yet_is_not_treated_as_missing(self):
        h, sim, db = filled()
        sim.price_order_lag = 3
        res = run(h, db, SIG)
        assert res['safe_mode_trigger'] is None and sim.positions['AAA_USDT']['size'] == 800
        assert only_row(db).stop_order_id

    def test_cancelled_stop_is_replaced_exactly_once(self):
        h, sim, db = filled()
        run(h, db, SIG)
        row = only_row(db)
        first = row.stop_order_id
        h.cancel_order(first, 'AAA/USDT')                              # cancelled outside the bot
        run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert row.stop_order_id and row.stop_order_id != first
        assert len(open_triggers(sim)) == 2
        run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert len(open_triggers(sim)) == 2

    def test_short_entry_is_protected_on_the_buy_side(self):
        h, sim, db = filled()
        run(h, db, {'AAA/USDT': signal(1.0, 1.025, side='SHORT')})
        row = only_row(db)
        assert sim.positions['AAA_USDT']['size'] == -800
        sl, tp = sim.price_orders[row.stop_order_id[4:]], sim.price_orders[row.tp_order_id[4:]]
        assert sl['initial']['size'] == 800 and sl['trigger']['rule'] == 1
        assert tp['initial']['size'] == 800 and tp['trigger']['rule'] == 2
        assert sl['initial']['is_reduce_only'] and tp['initial']['is_reduce_only']


# ============================================================== POSITION
class TestPositionReconciliation:
    def test_stop_fired_on_gate_closes_the_row_and_cancels_the_target(self):
        h, sim, db = filled()
        run(h, db, SIG)
        row = only_row(db)
        sim.set_price('AAA_USDT', 0.974)
        sim.trigger(row.stop_order_id[4:])
        res = run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert row.status == 'CLOSED' and db.closed[row.id] == (0.974, 'Stop Loss')
        assert res['reconciled'] == ['AAA/USDT']
        assert open_triggers(sim) == {}                                # opposite protective order removed
        assert sim.positions['AAA_USDT']['size'] == 0

    def test_target_fired_on_gate_closes_the_row_and_cancels_the_stop(self):
        h, sim, db = filled()
        run(h, db, SIG)
        row = only_row(db)
        sim.set_price('AAA_USDT', 1.051)
        sim.trigger(row.tp_order_id[4:])
        run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert db.closed[row.id] == (1.051, 'Take Profit') and open_triggers(sim) == {}

    def test_position_that_disappeared_is_closed_from_the_real_fill(self):
        h, sim, db = filled()
        run(h, db, SIG)
        row = only_row(db)
        sim.set_price('AAA_USDT', 1.01)
        assert h.close_position('AAA/USDT', 'LONG', 800)               # closed outside the strategy
        run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert row.status == 'CLOSED' and db.closed[row.id][0] == 1.01
        assert open_triggers(sim) == {}

    def test_protection_is_not_cancelled_while_the_position_is_open(self):
        h, sim, db = filled()
        run(h, db, SIG)
        for _ in range(3):
            run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert not sim.calls('DELETE', '/futures/usdt/price_orders/')

    def test_unreadable_positions_skip_reconciliation_and_close_nothing(self):
        h, sim, db = filled()
        run(h, db, SIG)
        row = only_row(db)
        sim.inject('GET', '/futures/usdt/positions', ccxt.RequestTimeout)
        run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert row.status == 'OPEN' and len(open_triggers(sim)) == 2

    def test_partially_reduced_position_is_realigned_and_reprotected(self):
        h, sim, db = filled()
        run(h, db, SIG)
        row = only_row(db)
        assert h.close_position('AAA/USDT', 'LONG', 300)               # manual partial close
        run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert row.amount == pytest.approx(500)
        assert [p['initial']['size'] for p in open_triggers(sim).values()] == [-500, -500]

    def test_position_larger_than_the_row_requests_safe(self):
        h, sim, db = filled()
        run(h, db, SIG)
        sim.positions['AAA_USDT']['size'] = 1200                       # someone added to it
        res = run(h, db, can_enter=False, pairs=['AAA/USDT'])
        assert res['safe_mode_trigger'] == 'ORPHAN_POSITION_SIZE_INCREASE'


# ================================================ ACCOUNT-LEVEL ORPHAN CHECK
def runtime(h):
    from core.user_runtime import UserRuntime
    rt = UserRuntime.__new__(UserRuntime)
    rt.user_id, rt.paper, rt.credentialless = 1, False, False
    rt.health_status, rt.safe_mode_reason, rt.last_safe_mode_reason = 'READY', None, None
    rt.startup_preflight_complete, rt.exchange = False, h
    return rt


class TestOrphans:
    def test_a_fully_tracked_account_has_no_orphans(self):
        h, sim, db = filled()
        run(h, db, SIG)                                                # position + SL + TP
        run(h, db, {'BBB/USDT': signal(1.0, 0.975)})                   # plus a resting entry
        positions, orders = runtime(h)._account_orphans(db)
        assert positions == [] and orders == []
        assert runtime(h).reconcile_cycle(db) is True

    def test_untracked_position_is_an_orphan_and_latches_safe(self):
        h, sim, db = setup()
        o = h.place_limit_entry('DOGE/USDT', 'LONG', 500, 0.19)
        sim.fill(o['id'])
        rt = runtime(h)
        positions, _ = rt._account_orphans(db)
        assert positions == [{'symbol': 'DOGE/USDT', 'side': 'LONG', 'amount': 500.0, 'reason': 'untracked'}]
        assert rt.reconcile_cycle(db) is False
        assert db.health[0][0] == 'SAFE' and db.health[0][1] == 'ORPHAN_POSITION'

    def test_untracked_resting_order_is_an_orphan(self):
        h, sim, db = setup()
        o = h.place_limit_entry('DOGE/USDT', 'LONG', 500, 0.19)
        _, orders = runtime(h)._account_orphans(db)
        assert [(x['id'], x['symbol'], x['kind'], x['amount']) for x in orders] == \
               [(o['id'], 'DOGE/USDT', 'regular', 500.0)]

    def test_untracked_trigger_order_is_an_orphan(self):
        h, sim, db = filled()
        run(h, db, SIG)
        extra = h.place_take_profit_order('AAA/USDT', 'LONG', 800, 1.2)     # not on any row
        rt = runtime(h)
        _, orders = rt._account_orphans(db)
        assert [(x['id'], x['kind']) for x in orders] == [(extra, 'algo')]
        assert rt.reconcile_cycle(db) is False and db.health[0][1] == 'ORPHAN_ORDER'

    def test_side_mismatch_and_oversize_are_orphans(self):
        h, sim, db = filled()
        run(h, db, SIG)
        sim.positions['AAA_USDT']['size'] = -800
        assert runtime(h)._account_orphans(db)[0][0]['reason'] == 'side_mismatch'
        sim.positions['AAA_USDT']['size'] = 900
        h._positions_cache = None
        assert runtime(h)._account_orphans(db)[0][0]['reason'].startswith('size_exceeds_tracked')

    def test_unreadable_account_holds_entries_without_latching_safe(self):
        h, sim, db = setup()
        sim.inject('GET', '/futures/usdt/price_orders', ccxt.RequestTimeout)
        rt = runtime(h)
        assert rt.reconcile_cycle(db) is False and db.health == []

    def test_unreadable_account_at_startup_is_safe(self):
        h, sim, db = setup()
        sim.inject('GET', '/futures/usdt/positions', ccxt.RequestTimeout)
        rt = runtime(h)
        rt.reconcile_startup(db)
        assert db.health[0] == ('SAFE', 'EXCHANGE_API_ERROR')

    def test_hedge_mode_account_is_never_traded(self):
        h, sim, db = setup(dual_mode=True)
        res = run(h, db, SIG)
        assert entries(sim) == [] and db.rows == {}
        assert reasons(db)['AAA/USDT'][1] == 'MARGIN_SNAPSHOT_UNAVAILABLE'
        assert res['safe_mode_trigger'] is None


# ================================================================ MARGIN
class TestMarginBudget:
    def test_normal_entry_fits_the_budget(self):
        h, sim, db = setup()                    # wallet 1000, used 100, available 900
        run(h, db, SIG)                         # needs ~$80: within every limit
        assert len(entry_orders(sim)) == 1

    def test_account_cap_50_percent(self):
        h, sim, db = setup(position_margin='430', order_margin='20')    # 450 of the 500 cap in use
        run(h, db, SIG)
        assert entries(sim) == [] and reasons(db)['AAA/USDT'][1].startswith('MARGIN_CAP')

    def test_per_trade_cap_10_percent(self):
        h, sim, db = setup()
        run(h, db, {'AAA/USDT': signal(1.0, 0.99)})                     # 1% stop -> $200 margin > $100
        assert entries(sim) == [] and reasons(db)['AAA/USDT'][1].startswith('MARGIN_PER_TRADE_CAP')

    def test_reserve_5_percent(self):
        h, sim, db = setup(available='120', position_margin='0', order_margin='0')
        run(h, db, SIG)                                                 # 120 - 50 reserve < 80 needed
        assert entries(sim) == []
        assert reasons(db)['AAA/USDT'][1].startswith('INSUFFICIENT_AVAILABLE_MARGIN')

    @pytest.mark.parametrize('breakage', ['timeout', 'missing', 'auth'])
    def test_snapshot_failure_fails_closed(self, breakage):
        h, sim, db = setup()
        if breakage == 'timeout':
            sim.inject('GET', '/futures/usdt/accounts', ccxt.RequestTimeout, times=5)
        elif breakage == 'auth':
            sim.inject('GET', '/futures/usdt/accounts', 'INVALID_KEY', times=5)
        else:
            del sim.account['position_margin']
        res = run(h, db, SIG)
        assert entries(sim) == [] and not sim.calls('POST')             # not even leverage
        assert reasons(db)['AAA/USDT'] == ('REJECTED', 'MARGIN_SNAPSHOT_UNAVAILABLE')
        assert res['placed'] == []

    def test_margin_limits_are_the_approved_values_and_unchanged(self):
        import inspect
        p = inspect.signature(sd_mod.run_live).parameters
        assert (p['max_margin_utilization_pct'].default, p['max_margin_per_trade_pct'].default,
                p['margin_reserve_pct'].default) == (50.0, 10.0, 5.0)

    def test_unknown_placement_is_charged_to_the_budget(self):
        h, sim, db = setup(position_margin='300', order_margin='0')     # cap left 200
        sim.inject('POST', '/futures/usdt/orders$', ccxt.RequestTimeout)
        sigs = {'AAA/USDT': signal(1.0, 0.975, rr=5), 'BBB/USDT': signal(1.0, 0.975, rr=4),
                'ETH/USDT': signal(3000.0, 2925.0, rr=3)}
        run(h, db, sigs)
        # AAA unknown (charged 80), BBB fits (80), ETH would exceed what is left
        assert [r['body']['contract'] for r in entries(sim)] == ['AAA_USDT', 'BBB_USDT']
        assert reasons(db)['ETH/USDT'][1].startswith('MARGIN_CAP')


# ======================================================== RUNTIME WIRING
class TestRuntimeWiring:
    def _registry(self, monkeypatch, exchange_meta, paper=False, built=None):
        import core.user_runtime as ur
        built = built if built is not None else []

        class RecHandler:
            exchange_id = 'binance'
            def __init__(self, cfg, **kw):
                built.append(('binance', cfg.get('exchange'), kw.get('api_key')))
            def ensure_one_way_position_mode(self):
                pass

        class RecGate:
            exchange_id = 'gateio'
            def __init__(self, cfg, **kw):
                built.append(('gateio', cfg.get('exchange'), kw.get('api_key')))
            def ensure_one_way_position_mode(self):
                pass
        import core.gateio_handler as gh
        monkeypatch.setattr(ur, 'ExchangeHandler', RecHandler)
        monkeypatch.setattr(gh, 'GateioHandler', RecGate)

        class RDB:
            def list_trading_roster(self):
                return [{'id': 5, 'email': 'u@test', 'status': 'active', 'bot_enabled': True,
                         'paper_mode': paper, 'api_connected': True, 'role': 'user', 'sub_active': True}]
            def get_open_trades(self, **k):
                return []
            def get_user_settings(self, uid):
                return {'api_key_enc': 'K', 'api_secret_enc': 'S', 'paper_mode': paper}
            def get_meta(self, key):
                return exchange_meta
        reg = ur.RuntimeRegistry(dict(CFG))
        reg._cw = types.SimpleNamespace(decrypt_secret=lambda v: {'K': 'the-key', 'S': 'the-secret'}.get(v))
        return reg.sync(RDB()), built

    def test_gate_user_gets_the_gate_adapter(self, monkeypatch):
        monkeypatch.setenv('LIVE_ENABLED_EXCHANGES', 'gateio')
        rts, built = self._registry(monkeypatch, '{"x":"gateio","fp":"f"}')
        assert built == [('gateio', 'gateio', 'the-key')] and len(rts) == 1

    def test_gate_live_runtime_is_not_built_while_gate_live_is_off(self, monkeypatch):
        """Default: off. The engine sends no real Gate.io order even if a
        row says live - it does not rely on the dashboard gate."""
        monkeypatch.delenv('LIVE_ENABLED_EXCHANGES', raising=False)
        rts, built = self._registry(monkeypatch, '{"x":"gateio","fp":"f"}')
        assert rts == [] and built == []

    def test_gate_paper_user_still_runs_while_gate_live_is_off(self, monkeypatch):
        monkeypatch.delenv('LIVE_ENABLED_EXCHANGES', raising=False)
        rts, built = self._registry(monkeypatch, '{"x":"gateio","fp":"f"}', paper=True)
        assert built == [('gateio', 'gateio', 'the-key')] and len(rts) == 1

    def test_binance_user_gets_the_original_handler(self, monkeypatch):
        rts, built = self._registry(monkeypatch, '{"x":"binance","fp":"f"}')
        assert built == [('binance', 'binance', 'the-key')]

    def test_legacy_key_without_a_registry_entry_stays_on_the_platform_exchange(self, monkeypatch):
        rts, built = self._registry(monkeypatch, None)
        assert built == [('binance', 'binance', 'the-key')]

    def test_mexc_key_is_never_handed_to_a_live_runtime(self, monkeypatch):
        rts, built = self._registry(monkeypatch, '{"x":"mexc","fp":"f"}')
        assert rts == [] and built == []

    def test_mexc_paper_user_runs_without_its_key(self, monkeypatch):
        rts, built = self._registry(monkeypatch, '{"x":"mexc","fp":"f"}', paper=True)
        assert built == [('binance', 'binance', '')] and len(rts) == 1

    def test_main_narrows_the_market_for_adapters_that_need_it(self):
        import pathlib
        src = (pathlib.Path(__file__).resolve().parents[1] / 'main.py').read_text(encoding='utf-8')
        assert "getattr(rt.exchange, 'tradable_market', None)" in src
        assert 'rt.exchange,' in src and 'live_market' in src
