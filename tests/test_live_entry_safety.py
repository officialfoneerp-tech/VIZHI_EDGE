"""Live entry safety in run_live():

  A. an entry that fills on placement is promoted and protected in the SAME
     run_live() call (not ~60 s later on the next cycle);
  B. PENDING settlement: only a confirmed OrderNotFound means "gone";
     transient errors keep the row PENDING (retried next cycle);
  C. zone-drop: the row is CANCELLED only after a confirmed cancellation;
  D. deterministic account-level margin budget before any entry is sent,
     failing closed when the margin snapshot cannot be read.

Fake exchange / DB only - no network, no credentials, no orders.
"""
import types

import ccxt
import pandas as pd
import pytest

from core import supply_demand as sd_mod
from core.exchange_handler import ExchangeHandler


# ----------------------------------------------------------------- fakes
class FakeExchange:
    """Stateful Binance stand-in. Entry orders: id -> list of
    (status, filled, avg) replies consumed per fetch (last one sticky)."""
    dry_run = False

    def __init__(self, wallet=16.79, available=16.0, position_margin=0.0, order_margin=0.0,
                 leverage=10, snapshot_error=None, fill_on_place=(), partial_on_place=(),
                 reject=(), unknown=(), sl_lag=False, sl_rejected=False):
        self.wallet, self.available = wallet, available
        self.position_margin, self.order_margin = position_margin, order_margin
        self.leverage, self.snapshot_error = leverage, snapshot_error
        self.fill_on_place, self.partial_on_place = set(fill_on_place), set(partial_on_place)
        self.reject, self.unknown = set(reject), set(unknown)
        self.sl_lag, self.sl_rejected = sl_lag, sl_rejected
        self.entries = {}            # order id -> replies
        self.positions = {}          # 'XXX/USDT' -> signed size
        self.algo = {}               # algo id -> {'status','reads'}
        self.limit_orders, self.leverage_calls, self.closes, self.cancels = [], [], [], []
        self.sl_placed, self.tp_placed = [], []
        self.snapshot_reads = 0
        self._n = 0
        self.rules = types.SimpleNamespace(format_amount=lambda s, a: float(a), format_price=lambda s, p: float(p))
        self.exchange = types.SimpleNamespace(fetch_my_trades=lambda *a, **k: [],
                                              fetch_open_orders=lambda *a, **k: [])

    normalize_symbol = staticmethod(ExchangeHandler.normalize_symbol)

    # -- margin
    def get_margin_snapshot(self):
        self.snapshot_reads += 1
        if self.snapshot_error:
            raise self.snapshot_error
        return {'wallet': self.wallet, 'available': self.available,
                'position_margin': self.position_margin, 'order_margin': self.order_margin}

    def _calculate_dynamic_leverage(self, atr_pct):
        return self.leverage

    def setup_futures_symbol(self, pair, atr_pct=None):
        self.leverage_calls.append(pair)
        return True

    # -- entries
    def place_limit_entry(self, pair, side, amount, price):
        self.limit_orders.append((pair, side, amount, price))
        if pair in self.reject:
            return {'error': 'rejected', 'message': '-2019 Margin is insufficient'}
        if pair in self.unknown:
            return {'error': 'unknown', 'message': 'timeout'}
        self._n += 1
        oid = f'E{self._n}'
        margin = amount * price / self.leverage
        if pair in self.fill_on_place:
            self.entries[oid] = [('closed', amount, price)]
            self.positions[pair] = amount if side == 'LONG' else -amount
            self.position_margin += margin
        elif pair in self.partial_on_place:
            half = amount / 2
            self.entries[oid] = [('open', half, price), ('closed', half, price)]
            self.positions[pair] = half if side == 'LONG' else -half
            self.position_margin += margin / 2
        else:
            self.entries[oid] = [('open', 0.0, None)]
            self.order_margin += margin
        self.available -= margin
        return {'id': oid}

    def fetch_entry_order(self, pair, oid):
        q = self.entries.get(oid)
        if q is None:
            return ('gone', 0.0, None)
        v = q.pop(0) if len(q) > 1 else q[0]
        if isinstance(v, BaseException):
            return ('unknown', 0.0, None)
        return v

    def cancel_entry_order(self, pair, oid):
        self.cancels.append(oid)
        return True

    def cancel_order(self, oid, pair):
        self.cancels.append(oid)
        return True

    # -- brackets
    def _place_algo(self, kind, pair):
        self._n += 1
        aid = f'{kind}{self._n}'
        status = 'stale' if (kind == 'SL' and self.sl_rejected) else 'open'
        self.algo[aid] = {'status': status, 'lag': 1 if self.sl_lag else 0}
        return aid

    def place_stop_loss_order(self, pair, side, amount, price):
        self.sl_placed.append(pair)
        return self._place_algo('SL', pair)

    def place_take_profit_order(self, pair, side, amount, price):
        self.tp_placed.append(pair)
        return self._place_algo('TP', pair)

    def fetch_order_status(self, oid, pair):
        a = self.algo.get(str(oid))
        if a is None:
            return {'status': 'gone'}
        if a['lag'] > 0:                 # Binance fresh algo-order lag
            a['lag'] -= 1
            return {'status': 'gone'}
        return {'status': a['status']}

    def close_position(self, pair, side, amount):
        self.closes.append(pair)
        self.positions.pop(pair, None)
        return {'id': 'CLOSE'}

    def fetch_positions_cached(self, max_age_s=30):
        return [{'symbol': p + ':USDT', 'contracts': abs(v)} for p, v in self.positions.items()]


class FakeDB:
    def __init__(self, rows=()):
        self.rows = {r.id: r for r in rows}
        self.calls, self.events, self.shadows = [], {}, []
        self._id = 5000

    def get_open_trades(self, user_id=None, include_paper=False):
        return [r for r in self.rows.values() if r.status == 'OPEN']

    def get_pending_trades(self, user_id=None, strategy=None):
        return [r for r in self.rows.values() if r.status == 'PENDING']

    def create_pending(self, d):
        self._id += 1
        self.rows[self._id] = types.SimpleNamespace(
            id=self._id, pair=d['pair'], side=d['side'], amount=d['amount'], entry_price=d['entry_price'],
            stop_loss=d['stop_loss'], take_profit=d['take_profit'], status='PENDING', entry_order_id=None,
            stop_order_id=None, tp_order_id=None, strategy=d['strategy'], is_paper=False, zone_key=None)
        return {'id': self._id}

    def set_entry_order_id(self, tid, oid):
        self.rows[tid].entry_order_id = oid

    def promote_pending(self, tid, px, amt):
        self.calls.append(('promote_pending', tid))
        r = self.rows[tid]
        if r.status != 'PENDING':
            return None
        r.status, r.entry_price, r.amount = 'OPEN', px, amt
        return {'id': r.id, 'pair': r.pair, 'side': r.side, 'amount': amt, 'entry_price': px,
                'stop_loss': r.stop_loss, 'take_profit': r.take_profit, 'zone_key': None}

    def cancel_pending(self, tid, reason=None):
        self.calls.append(('cancel_pending', tid, reason))
        if self.rows[tid].status == 'PENDING':
            self.rows[tid].status = 'CANCELLED'

    def update_stop_loss(self, tid, sl, oid=None):
        if oid is not None:
            self.rows[tid].stop_order_id = oid

    def set_tp_order_id(self, tid, oid):
        self.rows[tid].tp_order_id = oid

    def clear_bracket_ids(self, tid, clear_sl, clear_tp):
        if clear_sl:
            self.rows[tid].stop_order_id = None
        if clear_tp:
            self.rows[tid].tp_order_id = None

    def log_signal_event(self, d):
        eid = len(self.events) + 1
        self.events[eid] = {'pair': d['symbol'], 'status': 'DETECTED', 'reason': None}
        return {'id': eid}

    def update_signal_event(self, eid, status, rejection_reason=None, trade_id=None):
        self.events[eid].update(status=status, reason=rejection_reason)

    def create_shadow_signal(self, d):
        self.shadows.append((d['pair'], d['discard_reason']))

    def __getattr__(self, name):
        return lambda *a, **k: None


def signal(entry, stop, rr=2.0, side='LONG'):
    risk = abs(entry - stop)
    tp = entry + rr * risk if side == 'LONG' else entry - rr * risk
    return {'side': side, 'entry_price': entry, 'stop_loss': stop, 'take_profit': tp,
            'reward': rr * risk, 'risk': risk, 'entry_atr': risk, 'zone': 'Demand zone'}


def strategy(signals, zones=True):
    return types.SimpleNamespace(
        risk_percent=2.0, zones_for=lambda df: ['z'] if zones else [], record_fill=lambda k: None,
        start_cooldown=lambda *a: None,
        check_entry=lambda uid, pair, df, htf_df=None: dict(signals[pair]) if pair in signals else None)


def market(pairs):
    df = pd.DataFrame({'timestamp': [pd.Timestamp('2026-09-30 19:00')], 'rvol': [1.0]})
    return {p: {'df': df} for p in pairs}


def run(ex, db, signals, max_open=10, equity=16.79, **kw):
    return sd_mod.run_live(strategy(signals), 1, db, market(signals), ex, equity,
                           max_open=max_open, can_enter=True, strategy_name='supply_demand', **kw)


def reasons(db):
    return {e['pair']: (e['status'], e['reason']) for e in db.events.values()}


# ======================================================= A. instant fills
class TestInstantFill:
    def test_fill_on_placement_is_protected_in_the_same_call(self):
        ex, db = FakeExchange(fill_on_place={'AAA/USDT'}), FakeDB()
        res = run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
        row = next(iter(db.rows.values()))
        assert row.status == 'OPEN'
        assert row.stop_order_id and row.tp_order_id
        assert (ex.sl_placed, ex.tp_placed) == (['AAA/USDT'], ['AAA/USDT'])
        assert res['filled'] == ['AAA/USDT'] and res['placed'] == []
        assert ex.closes == [] and res['safe_mode_trigger'] is None

    def test_no_double_bracket_on_the_next_cycle(self):
        ex, db = FakeExchange(fill_on_place={'AAA/USDT'}), FakeDB()
        run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
        run(ex, db, {})                                           # next cycle
        assert (len(ex.sl_placed), len(ex.tp_placed)) == (1, 1)
        assert [c for c in db.calls if c[0] == 'promote_pending'] == [('promote_pending', 5001)]

    def test_partial_fill_on_placement_cancels_rest_and_protects_filled_part(self):
        ex, db = FakeExchange(partial_on_place={'AAA/USDT'}), FakeDB()
        run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
        row = next(iter(db.rows.values()))
        assert row.status == 'OPEN' and ex.cancels == ['E1']
        assert row.amount == pytest.approx(ex.limit_orders[0][2] / 2)
        assert ex.sl_placed == ['AAA/USDT']

    def test_resting_order_is_left_pending(self):
        ex, db = FakeExchange(), FakeDB()
        res = run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
        row = next(iter(db.rows.values()))
        assert row.status == 'PENDING' and ex.sl_placed == [] and res['placed'] == ['AAA/USDT']

    @pytest.mark.parametrize('reply', [('unknown', 0.0, None), ('gone', 0.0, None)])
    def test_unverifiable_or_missing_right_after_placing_is_left_pending(self, reply):
        ex, db = FakeExchange(), FakeDB()
        orig = ex.place_limit_entry

        def place(*a):
            o = orig(*a)
            if reply[0] == 'gone':
                ex.entries.pop(o['id'])
            else:
                ex.entries[o['id']] = [ccxt.RequestTimeout('t')]
            return o
        ex.place_limit_entry = place
        run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
        row = next(iter(db.rows.values()))
        assert row.status == 'PENDING' and ex.sl_placed == [] and ex.closes == []

    def test_instant_fill_with_algo_lag_is_not_flattened(self):
        ex, db = FakeExchange(fill_on_place={'AAA/USDT'}, sl_lag=True), FakeDB()
        res = run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
        assert ex.closes == [] and res['safe_mode_trigger'] is None
        assert next(iter(db.rows.values())).stop_order_id

    def test_instant_fill_whose_stop_is_rejected_flattens_and_stops_further_entries(self):
        ex = FakeExchange(fill_on_place={'AAA/USDT'}, sl_rejected=True)
        db = FakeDB()
        sigs = {'AAA/USDT': signal(1.0, 0.975, rr=5), 'BBB/USDT': signal(1.0, 0.975, rr=2)}
        res = run(ex, db, sigs)
        assert ex.closes == ['AAA/USDT']
        assert res['safe_mode_trigger'] == 'UNPROTECTED_POSITION_FLATTENED'
        assert [o[0] for o in ex.limit_orders] == ['AAA/USDT']     # BBB never sent

    def test_dry_run_still_sends_nothing(self):
        ex, db = FakeExchange(fill_on_place={'AAA/USDT'}), FakeDB()
        ex.dry_run = True
        run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
        assert ex.limit_orders == [] and ex.snapshot_reads == 0


# ======================================== B/C. settlement fixes (regression)
def pending_row(**kw):
    base = dict(id=900, pair='AAA/USDT', side='LONG', amount=10.0, entry_price=1.0, stop_loss=0.98,
                take_profit=1.04, status='PENDING', entry_order_id='E900', stop_order_id=None,
                tp_order_id=None, strategy='supply_demand', is_paper=False, zone_key=None)
    base.update(kw)
    return types.SimpleNamespace(**base)


def handler_with(fetch_exc=None, reply=None, cancel_exc=None):
    h = ExchangeHandler.__new__(ExchangeHandler)
    h.dry_run, h.public_only, h.exchange_id, h.market_type = False, False, 'binance', 'futures'

    def fetch_order(oid, sym):
        if fetch_exc:
            raise fetch_exc
        return reply

    def cancel_order(oid, sym):
        if cancel_exc:
            raise cancel_exc
        return {'id': oid}

    h.exchange = types.SimpleNamespace(fetch_order=fetch_order, cancel_order=cancel_order,
                                       market=lambda s: {'id': s.replace('/', '')},
                                       fapiPrivateDeleteAlgoOrder=lambda p: (_ for _ in ()).throw(ccxt.ExchangeError('x')))
    return h


class TestSettlementFixes:
    def test_only_order_not_found_is_gone(self):
        assert handler_with(ccxt.OrderNotFound('-2013')).fetch_entry_order('AAA/USDT', '1')[0] == 'gone'

    @pytest.mark.parametrize('exc', [ccxt.RequestTimeout('t'), ccxt.NetworkError('n'), ccxt.RateLimitExceeded('r'),
                                     ccxt.AuthenticationError('a'), ccxt.ExchangeError('e'), ValueError('v')])
    def test_transient_errors_are_unknown(self, exc):
        assert handler_with(exc).fetch_entry_order('AAA/USDT', '1')[0] == 'unknown'

    def test_transient_error_keeps_pending_row(self):
        ex, db = FakeExchange(), FakeDB([pending_row()])
        ex.entries['E900'] = [ccxt.RequestTimeout('t')]
        sd_mod.run_live(strategy({}), 1, db, market([]), ex, 16.79, can_enter=False)
        assert db.rows[900].status == 'PENDING'

    def test_zone_drop_cancel_confirmed_marks_cancelled(self):
        ex, db = FakeExchange(), FakeDB([pending_row()])
        ex.entries['E900'] = [('open', 0.0, None), ('gone', 0.0, None)]
        sd_mod.run_live(strategy({}, zones=False), 1, db, market(['AAA/USDT']), ex, 16.79, can_enter=False)
        assert db.rows[900].status == 'CANCELLED'

    def test_zone_drop_cancel_failed_keeps_pending(self):
        ex, db = FakeExchange(), FakeDB([pending_row()])
        ex.entries['E900'] = [('open', 0.0, None)]
        ex.cancel_entry_order = lambda pair, oid: False
        sd_mod.run_live(strategy({}, zones=False), 1, db, market(['AAA/USDT']), ex, 16.79, can_enter=False)
        assert db.rows[900].status == 'PENDING'


# ======================================================= D. margin budget
class TestMarginBudget:
    # wallet 16.79, 10x, 2% risk: margin = 0.3358/stop/10 (x1.001 fees) - a 2.5% stop
    # needs ~$1.34, a 2% stop ~$1.68 (just over the $1.679 per-trade cap).
    def test_snapshot_failure_fails_closed(self):
        ex = FakeExchange(snapshot_error=ccxt.NetworkError('timeout'), fill_on_place={'AAA/USDT'})
        db = FakeDB()
        res = run(ex, db, {'AAA/USDT': signal(1.0, 0.975), 'BBB/USDT': signal(1.0, 0.97)})
        assert ex.limit_orders == [] and ex.leverage_calls == [] and res['placed'] == []
        assert {r[0] for r in reasons(db).values()} == {'REJECTED'}
        assert all(r[1] == 'MARGIN_SNAPSHOT_UNAVAILABLE' for r in reasons(db).values())
        assert ex.snapshot_reads == 1                             # read once, cached as failed

    @pytest.mark.parametrize('bad', [{'totalWalletBalance': ''}, {'availableBalance': None}])
    def test_malformed_snapshot_raises(self, bad):
        h = ExchangeHandler.__new__(ExchangeHandler)
        h.public_only = False
        info = {'totalWalletBalance': '16.79', 'availableBalance': '10', 'totalPositionInitialMargin': '1',
                'totalOpenOrderInitialMargin': '0'}
        info.update(bad)
        h.exchange = types.SimpleNamespace(fetch_balance=lambda: {'info': info})
        with pytest.raises(ValueError):
            h.get_margin_snapshot()

    def test_snapshot_reads_the_four_binance_fields(self):
        h = ExchangeHandler.__new__(ExchangeHandler)
        h.public_only = False
        h.exchange = types.SimpleNamespace(fetch_balance=lambda: {'info': {
            'totalWalletBalance': '16.79', 'availableBalance': '1.71',
            'totalPositionInitialMargin': '12.05', 'totalOpenOrderInitialMargin': '3.07'}})
        assert h.get_margin_snapshot() == {'wallet': 16.79, 'available': 1.71,
                                           'position_margin': 12.05, 'order_margin': 3.07}

    def test_per_trade_cap_rejects_a_wide_margin_trade(self):
        ex, db = FakeExchange(), FakeDB()
        run(ex, db, {'TIGHT/USDT': signal(1.0, 0.99)})            # 1% stop -> ~20% of wallet margin
        assert ex.limit_orders == [] and ex.leverage_calls == []
        assert reasons(db)['TIGHT/USDT'][1].startswith('MARGIN_PER_TRADE_CAP')

    def test_aggregate_cap_in_rank_order_then_smaller_fits(self):
        # used margin already 6.0 of an 8.395 cap (50% of 16.79)
        ex, db = FakeExchange(position_margin=6.0, available=10.0), FakeDB()
        sigs = {'BIG/USDT': signal(1.0, 0.975, rr=5),              # ~$1.34 margin, ranked first
                'MID/USDT': signal(1.0, 0.975, rr=4),              # ~$1.34 -> exceeds the ~$1.05 left
                'SMALL/USDT': signal(1.0, 0.96, rr=3)}            # ~$0.84 -> still fits
        run(ex, db, sigs)
        assert [o[0] for o in ex.limit_orders] == ['BIG/USDT', 'SMALL/USDT']
        assert reasons(db)['MID/USDT'][1].startswith('MARGIN_CAP')
        assert reasons(db)['BIG/USDT'][0] == 'ACCEPTED' and reasons(db)['SMALL/USDT'][0] == 'ACCEPTED'

    def test_reserve_on_available_balance(self):
        # cap has room, but available (1.71) minus reserve (5% = 0.84) is too small
        ex, db = FakeExchange(available=1.71, position_margin=0.0), FakeDB()
        run(ex, db, {'AAA/USDT': signal(1.0, 0.97)})
        assert ex.limit_orders == []
        assert reasons(db)['AAA/USDT'][1].startswith('INSUFFICIENT_AVAILABLE_MARGIN')

    def test_margin_used_by_anything_else_counts(self):
        ex, db = FakeExchange(order_margin=8.2, available=8.0), FakeDB()   # e.g. a manual order
        run(ex, db, {'AAA/USDT': signal(1.0, 0.97)})
        assert ex.limit_orders == [] and reasons(db)['AAA/USDT'][1].startswith('MARGIN_CAP')

    def test_leverage_in_the_check_is_the_leverage_that_will_be_set(self):
        ex5, db5 = FakeExchange(leverage=5), FakeDB()             # 5x doubles the margin needed
        run(ex5, db5, {'AAA/USDT': signal(1.0, 0.97)})            # ~$11.2 notional -> $2.25 > $1.68
        assert ex5.limit_orders == [] and reasons(db5)['AAA/USDT'][1].startswith('MARGIN_PER_TRADE_CAP')
        ex10, db10 = FakeExchange(leverage=10), FakeDB()
        run(ex10, db10, {'AAA/USDT': signal(1.0, 0.97)})          # -> $1.12 fits
        assert len(ex10.limit_orders) == 1

    def test_exchange_rejection_does_not_consume_budget_unknown_does(self):
        ex, db = FakeExchange(position_margin=5.5, available=10.0, reject={'AAA/USDT'}), FakeDB()
        sigs = {'AAA/USDT': signal(1.0, 0.97, rr=5), 'BBB/USDT': signal(1.0, 0.97, rr=4),
                'CCC/USDT': signal(1.0, 0.97, rr=3)}
        run(ex, db, sigs)                     # cap left 2.895: AAA rejected (no charge), BBB+CCC fit? 1.12 each
        assert [o[0] for o in ex.limit_orders] == ['AAA/USDT', 'BBB/USDT', 'CCC/USDT']
        ex2, db2 = FakeExchange(position_margin=5.5, available=10.0, unknown={'AAA/USDT'}), FakeDB()
        sigs2 = {'AAA/USDT': signal(1.0, 0.97, rr=5), 'BBB/USDT': signal(1.0, 0.97, rr=4),
                 'CCC/USDT': signal(1.0, 0.97, rr=3)}
        run(ex2, db2, sigs2)                  # unknown AAA is charged: only BBB fits after it
        assert [o[0] for o in ex2.limit_orders] == ['AAA/USDT', 'BBB/USDT']
        assert reasons(db2)['CCC/USDT'][1].startswith('MARGIN_CAP')

    def test_rejected_candidates_get_shadow_records(self):
        ex, db = FakeExchange(snapshot_error=RuntimeError('down')), FakeDB()
        run(ex, db, {'AAA/USDT': signal(1.0, 0.97)})
        assert ('AAA/USDT', 'MARGIN_SNAPSHOT_UNAVAILABLE') in db.shadows

    def test_each_call_reads_a_fresh_snapshot_so_strategies_share_the_budget(self):
        ex = FakeExchange(position_margin=6.0, available=10.0)
        db1, db2 = FakeDB(), FakeDB()
        run(ex, db1, {'AAA/USDT': signal(1.0, 0.97)})             # uses 1.12 of 2.395
        run(ex, db2, {'BBB/USDT': signal(1.0, 0.97)})             # sees the order margin above
        run(ex, FakeDB(), {'CCC/USDT': signal(1.0, 0.97)})        # 6 + 1.12 + 1.12 + 1.12 > 8.395
        assert [o[0] for o in ex.limit_orders] == ['AAA/USDT', 'BBB/USDT']
        assert ex.snapshot_reads == 3

    def test_replay_2026_09_30_post_resume_cycle(self):
        """Wallet $16.79 with TRUTH's ~$4.06 already in use; the 8 candidates
        placed live on 2026-09-30 19:31 (stop distances as measured). With the
        50% cap only the best-ranked that fit are sent."""
        ex, db = FakeExchange(wallet=16.79, available=12.7, position_margin=4.06), FakeDB()
        stops = {'FOLKS/USDT': 0.0201, 'VELVET/USDT': 0.0227, 'CYS/USDT': 0.0212, 'XMR/USDT': 0.0142,
                 'PYTH/USDT': 0.0300, 'STO/USDT': 0.0165, 'IMX/USDT': 0.0269, 'CELO/USDT': 0.0323}
        sigs = {p: signal(1.0, 1.0 - d, rr=2.0 + i * 0.01) for i, (p, d) in enumerate(stops.items())}
        run(ex, db, sigs)
        used = 4.06 + sum(o[2] * o[3] / 10 for o in ex.limit_orders)
        assert used <= 16.79 * 0.5 + 1e-6
        assert 'XMR/USDT' not in [o[0] for o in ex.limit_orders]  # 13.6% of wallet > 10% per-trade cap
        assert len(ex.limit_orders) < 8
        assert all(r[0] in ('ACCEPTED', 'REJECTED') for r in reasons(db).values())

    def test_margin_settings_default_to_the_approved_values(self):
        import inspect
        p = inspect.signature(sd_mod.run_live).parameters
        assert (p['max_margin_utilization_pct'].default, p['max_margin_per_trade_pct'].default,
                p['margin_reserve_pct'].default) == (50.0, 10.0, 5.0)

    def test_main_passes_the_margin_settings(self):
        import pathlib
        src = (pathlib.Path(__file__).resolve().parents[1] / 'main.py').read_text(encoding='utf-8')
        for key in ('max_margin_utilization_pct', 'max_margin_per_trade_pct', 'margin_reserve_pct'):
            assert f"rt.config['risk'].get('{key}'" in src
