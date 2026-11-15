"""Regression tests for the 2026-09-29 UNPROTECTED_POSITION_FLATTENED incident.

What happened (logs + Binance order history): AGLD, KITE, MAGIC and KAS
filled; the bot placed the stop and target as Binance algo orders; ~0.3 s
later it read them back and Binance's algo service answered
-2013 "Order does not exist." for orders it had just created (they DID exist:
Binance lists all eight as created at placement time and later CANCELED by
the bot). The bot treated that as "no stop", emergency-flattened each
position and latched SAFE.

The live fix (edited on the server at 16:23:39 UTC, synced here):
  - ExchangeHandler.fetch_order_status: not-found on BOTH the regular and the
    algo lookup is a definitive 'gone'; any other failure is 'unknown'.
  - ExchangeHandler.fetch_entry_order: only OrderNotFound is 'gone'; an
    unreadable order is 'unknown' (settle nothing).
  - run_live: a 'gone' for an SL/TP id placed in THIS cycle is propagation
    lag -> 'unknown': not flattened, id kept, re-checked next cycle.

These tests drive the real run_live and the real ExchangeHandler methods;
only the ccxt layer (FakeBinance) and the DB are faked.
"""
import types

import ccxt
import pytest

from core.exchange_handler import ExchangeHandler
from core.supply_demand import run_live

ERR_2013 = 'binance {"code":-2013,"msg":"Order does not exist."}'

# The four live trades of the incident: pair, entry order, qty, fill, stop, target.
INCIDENT = [
    ('AGLD/USDT', '4012356412', 60.0, 0.2087, 0.2033, 0.2169),
    ('KITE/USDT', '1868790543', 70.0, 0.13532, 0.13086, 0.14135),
    ('MAGIC/USDT', '5686020297', 168.7, 0.05192, 0.05007, 0.05372),
    ('KAS/USDT', '3183619823', 231.0, 0.04483, 0.04343, 0.04657),
]


# --------------------------------------------------------------------------
# fakes
# --------------------------------------------------------------------------
class FakeBinance:
    """The ccxt layer. Algo orders become visible `lag` cycles after they
    are created (None = never); until then /fapi/v1/algoOrder answers -2013,
    exactly as Binance did. The regular endpoint never knows algo ids."""

    def __init__(self, lag=1):
        self.lag = lag
        self.cycle = 0
        self.regular = {}          # order id -> ccxt-style order dict
        self.algo = {}             # algo id -> {'created': cycle, 'status': ...}
        self.algo_error = None     # force an exception from the algo lookup
        self.regular_error = None  # force an exception from fetch_order

    def market(self, symbol):
        return {'id': symbol.split(':')[0].replace('/', '')}

    def fetch_order(self, order_id, symbol=None):
        if self.regular_error:
            raise self.regular_error
        if str(order_id) in self.regular:
            return dict(self.regular[str(order_id)])
        raise ccxt.OrderNotFound(ERR_2013)

    def fapiPrivateGetAlgoOrder(self, params):
        if self.algo_error:
            raise self.algo_error
        a = self.algo.get(str(params['algoId']))
        if a is None or self.lag is None or self.cycle < a['created'] + self.lag:
            raise ccxt.OrderNotFound(ERR_2013)
        return {'algoId': params['algoId'], 'algoStatus': a['status'],
                'triggerPrice': a['trigger'], 'quantity': a['qty']}


class IncidentHandler(ExchangeHandler):
    """Real fetch_order_status / fetch_entry_order (inherited, the code under
    test); placement, positions and closing are simulated."""

    def __init__(self, lag=1):                      # never touches ccxt/network
        self.dry_run = False
        self.public_only = False                     # set by the real constructor
        self.exchange_id = 'binance'
        self.market_type = 'futures'
        self.exchange = FakeBinance(lag)
        self.positions = {}
        self.placed = []                             # (kind, pair, id)
        self.closed = []                             # emergency closes
        self.cancelled = []
        self.fail_stop = False
        self._next = 4000001933541153

    def _new_algo(self, kind, pair, amount, trigger):
        oid = str(self._next)
        self._next += 5
        self.exchange.algo[oid] = {'created': self.exchange.cycle, 'status': 'NEW',
                                   'trigger': trigger, 'qty': amount}
        self.placed.append((kind, pair, oid))
        return {'id': oid}

    def place_stop_loss_order(self, symbol, trade_side, amount, stop_price):
        if self.fail_stop:
            raise ccxt.ExchangeError('binance {"code":-4045,"msg":"simulated stop rejection"}')
        return self._new_algo('SL', symbol, amount, stop_price)

    def place_take_profit_order(self, symbol, trade_side, amount, tp_price):
        return self._new_algo('TP', symbol, amount, tp_price)

    def close_position(self, symbol, side, amount):
        self.closed.append(symbol)
        self.positions.pop(symbol, None)
        return True

    def cancel_order(self, order_id, symbol):
        self.cancelled.append(str(order_id))
        return True

    def cancel_entry_order(self, symbol, order_id):
        self.cancelled.append(str(order_id))
        return True

    def fetch_positions_cached(self, max_age_s=0):
        return [{'symbol': f'{p}:USDT', 'contracts': a} for p, a in self.positions.items()]

    def normalize_symbol(self, symbol):
        return symbol.split(':')[0]


class FakeDB:
    def __init__(self):
        self.trades = {}

    def add_pending(self, tid, pair, order_id, amount, entry, stop, tp):
        self.trades[tid] = types.SimpleNamespace(
            id=tid, user_id=1, pair=pair, side='LONG', amount=amount, entry_price=entry,
            stop_loss=stop, take_profit=tp, stop_order_id=None, tp_order_id=None,
            entry_order_id=order_id, status='PENDING', strategy='supply_demand',
            is_paper=False, zone_key=None, exit_reason=None)

    def get_open_trades(self, user_id=None):
        return [t for t in self.trades.values() if t.status == 'OPEN']

    def get_pending_trades(self, user_id=None, strategy=None):
        return [t for t in self.trades.values() if t.status == 'PENDING']

    def promote_pending(self, tid, price, amount):
        t = self.trades[tid]
        t.status, t.entry_price, t.amount = 'OPEN', price, amount
        return {'id': t.id, 'pair': t.pair, 'side': t.side, 'amount': t.amount,
                'stop_loss': t.stop_loss, 'take_profit': t.take_profit,
                'stop_order_id': None, 'tp_order_id': None, 'zone_key': None}

    def update_stop_loss(self, tid, stop, order_id=None):
        self.trades[tid].stop_loss = stop
        self.trades[tid].stop_order_id = order_id

    def set_tp_order_id(self, tid, order_id):
        self.trades[tid].tp_order_id = order_id

    def clear_bracket_ids(self, tid, clear_sl=False, clear_tp=False):
        if clear_sl:
            self.trades[tid].stop_order_id = None
        if clear_tp:
            self.trades[tid].tp_order_id = None

    def update_open_amount(self, tid, amount):
        self.trades[tid].amount = amount

    def close_trade(self, tid, price, pnl, reason, fees=None):
        t = self.trades[tid]
        t.status, t.exit_reason = 'CLOSED', reason
        return {'id': tid}

    def cancel_pending(self, tid, reason):
        self.trades[tid].status = 'CANCELLED'


class FakeSD:
    risk_percent = 2.0

    def record_fill(self, zone_key):
        pass

    def start_cooldown(self, *a, **k):
        pass

    def zones_for(self, df):
        return [object()]


def incident(lag=1, rows=INCIDENT):
    """The account at 16:02 UTC: each entry order filled, position open."""
    ex, db = IncidentHandler(lag), FakeDB()
    for i, (pair, oid, qty, px, stop, tp) in enumerate(rows):
        db.add_pending(1130 + i, pair, oid, qty, px, stop, tp)
        ex.exchange.regular[oid] = {'id': oid, 'status': 'closed', 'filled': qty, 'average': px}
        ex.positions[pair] = qty
    return ex, db


def cycle(ex, db):
    return run_live(FakeSD(), 1, db, {}, ex, 100.0, notifier=None, can_enter=False)


# --------------------------------------------------------------------------
# ExchangeHandler: what -2013 means
# --------------------------------------------------------------------------
def test_fresh_algo_2013_on_both_lookups_is_gone_not_none():
    ex = IncidentHandler()
    # the incident read: regular endpoint and algo endpoint both answer -2013
    assert ex.fetch_order_status('4000001933541153', 'AGLD/USDT') == {'status': 'gone'}


def test_unreadable_algo_order_is_unknown_not_missing():
    ex = IncidentHandler()
    ex.exchange.algo_error = ccxt.NetworkError('binance GET /fapi/v1/algoOrder timed out')
    assert ex.fetch_order_status('4000001933541153', 'AGLD/USDT') == {'status': 'unknown'}


def test_visible_algo_order_is_open_and_cancelled_is_stale():
    ex = IncidentHandler(lag=0)
    sl = ex.place_stop_loss_order('AGLD/USDT', 'LONG', 60.0, 0.2033)['id']
    assert ex.fetch_order_status(sl, 'AGLD/USDT')['status'] == 'open'
    ex.exchange.algo[sl]['status'] = 'CANCELED'
    assert ex.fetch_order_status(sl, 'AGLD/USDT')['status'] == 'stale'


def test_entry_order_not_found_is_gone_but_unreadable_is_unknown():
    ex = IncidentHandler()
    assert ex.fetch_entry_order('BOME/USDT', '8803691818')[0] == 'gone'
    ex.exchange.regular_error = ccxt.NetworkError('timed out')
    # a network blip must never settle (cancel) a resting entry's row
    assert ex.fetch_entry_order('BOME/USDT', '8803691818')[0] == 'unknown'


# --------------------------------------------------------------------------
# run_live: the incident, replayed
# --------------------------------------------------------------------------
@pytest.mark.parametrize('row', INCIDENT, ids=[r[0].split('/')[0] for r in INCIDENT])
def test_incident_fill_with_2013_on_fresh_bracket_is_not_flattened(row):
    ex, db = incident(lag=1, rows=[row])
    res = cycle(ex, db)
    t = db.trades[1130]
    assert ex.closed == [], 'a just-placed stop that Binance has not propagated yet must not flatten the position'
    assert res['safe_mode_trigger'] is None
    assert not any('STOP FAILED' in e for e in res['errors'])
    assert t.status == 'OPEN' and t.stop_order_id and t.tp_order_id      # ids kept for the re-check
    assert [k for k, _, _ in ex.placed] == ['SL', 'TP']                  # placed exactly once
    assert any('unverified' in e for e in res['errors'])


def test_incident_all_four_fills_in_one_cycle_no_flatten_no_safe():
    ex, db = incident(lag=1)
    res = cycle(ex, db)
    assert ex.closed == []
    assert res['safe_mode_trigger'] is None
    assert sorted(res['filled']) == sorted(r[0] for r in INCIDENT)
    assert all(t.status == 'OPEN' and t.stop_order_id for t in db.trades.values())
    # not merely "not flattened": every stop is recognised as placed-but-lagging,
    # never reported as a failed stop (older code left positions naked that way)
    assert not any('STOP FAILED' in e for e in res['errors'])
    assert sum('unverified' in e for e in res['errors']) >= len(INCIDENT)
    assert [k for k, _, _ in ex.placed].count('SL') == len(INCIDENT)


def test_next_cycle_the_propagated_bracket_is_verified_and_kept():
    ex, db = incident(lag=1, rows=INCIDENT[:1])
    cycle(ex, db)
    ids = (db.trades[1130].stop_order_id, db.trades[1130].tp_order_id)
    ex.exchange.cycle += 1                                   # 60 s later: Binance shows the orders
    res = cycle(ex, db)
    assert ex.closed == [] and res['safe_mode_trigger'] is None
    assert (db.trades[1130].stop_order_id, db.trades[1130].tp_order_id) == ids
    assert len(ex.placed) == 2                               # nothing re-placed
    assert not any('unverified' in e for e in res['errors'])


def test_stop_still_missing_next_cycle_is_replaced_not_flattened():
    ex, db = incident(lag=None, rows=INCIDENT[:1])           # never becomes visible
    cycle(ex, db)
    first = db.trades[1130].stop_order_id
    ex.exchange.cycle += 1
    res = cycle(ex, db)
    # next cycle 'gone' is definitive for the OLD id: it is cleared and a new
    # stop placed - still no flatten on a stop placed in the same cycle
    assert ex.closed == [] and res['safe_mode_trigger'] is None
    assert db.trades[1130].stop_order_id not in (None, first)
    assert [k for k, _, _ in ex.placed].count('SL') == 2


# --------------------------------------------------------------------------
# SAFE semantics are unchanged
# --------------------------------------------------------------------------
def test_a_stop_that_cannot_be_placed_still_flattens_and_latches_safe():
    ex, db = incident(lag=1, rows=INCIDENT[:1])
    ex.fail_stop = True
    res = cycle(ex, db)
    assert ex.closed == ['AGLD/USDT']
    assert res['safe_mode_trigger'] == 'UNPROTECTED_POSITION_FLATTENED'


def test_a_stop_from_an_earlier_cycle_that_is_gone_is_replaced_not_trusted():
    ex, db = incident(lag=0, rows=INCIDENT[:1])
    cycle(ex, db)
    old = db.trades[1130].stop_order_id
    del ex.exchange.algo[old]                                # the old stop really vanished
    ex.exchange.cycle += 1
    res = cycle(ex, db)
    assert db.trades[1130].stop_order_id not in (None, old)
    assert ex.closed == [] and res['safe_mode_trigger'] is None
