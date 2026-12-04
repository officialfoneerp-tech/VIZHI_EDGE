"""U4 - break-even at 1R, live and paper (2026-11-26).

The live path places the NEW stop at the entry price, verifies it, and only
then cancels the old one. A failed placement leaves the old stop untouched; an
unreadable state keeps both. The new id is written to `be_stop_order_id` the
moment the order exists, so a restart can finish a half-done swap. Paper is
already candle-based (manage_paper) and is covered here for parity.

Fake exchange / DB only - no network, no credentials, no orders.
Run:  venv/bin/python -m pytest -q tests/test_sd_live_breakeven.py
"""
import types
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from core import supply_demand as sd_mod
from core.supply_demand import SupplyDemand, TAKER_FEE
from core.exchange_handler import ExchangeHandler


def _ts(i):
    return pd.Timestamp('2026-09-30 19:00') + pd.Timedelta(hours=i)


def market_df(highs, lows=None, closes=None):
    n = len(highs)
    lows = lows or [h - 1.0 for h in highs]
    closes = closes or [(h + l) / 2 for h, l in zip(highs, lows)]
    return pd.DataFrame({
        'timestamp': [_ts(i) for i in range(n)],
        'open': closes, 'high': highs, 'low': lows, 'close': closes,
        'volume': [1.0] * n, 'atr': [1.0] * n})


class BeExchange:
    dry_run = False

    def __init__(self, reject_sl=False, new_stop_status='open',
                 fail_cancel_ids=()):
        self.positions = {'AAA/USDT': 10.0}
        self.algo = {'S1': {'status': 'open', 'price': 98.0, 'kind': 'SL'},
                     'T1': {'status': 'open', 'price': 106.0, 'kind': 'TP'}}
        self.reject_sl = reject_sl
        self.new_stop_status = new_stop_status
        self.fail_cancel_ids = set(fail_cancel_ids)
        self.sl_placed = []          # prices of NEW stops placed
        self.cancels = []
        self.closes = []
        self._n = 0
        self.rules = types.SimpleNamespace(
            format_amount=lambda s, a: float(a),
            format_price=lambda s, p: float(p))
        self.exchange = types.SimpleNamespace(
            fetch_my_trades=lambda *a, **k: [], fetch_open_orders=lambda *a, **k: [])
        self.config = {'risk': {'breakeven_at_r': 1.0, 'max_resting_hours': 24}}

    normalize_symbol = staticmethod(ExchangeHandler.normalize_symbol)

    # -- reads
    def fetch_positions_cached(self, max_age_s=30):
        return [{'symbol': p + ':USDT', 'contracts': abs(v)}
                for p, v in self.positions.items()]

    def fetch_order_status(self, oid, pair):
        a = self.algo.get(str(oid))
        return {'status': a['status']} if a else {'status': 'gone'}

    def get_margin_snapshot(self):
        return {'wallet': 1000.0, 'available': 1000.0,
                'position_margin': 0.0, 'order_margin': 0.0}

    def _calculate_dynamic_leverage(self, atr_pct):
        return 10.0

    def setup_futures_symbol(self, pair, atr_pct=None):
        return True

    def fetch_entry_order(self, pair, oid):
        return ('gone', 0.0, None)

    def cancel_entry_order(self, pair, oid):
        return self.cancel_order(oid, pair)

    # -- writes
    def place_stop_loss_order(self, pair, side, amount, price):
        if self.reject_sl:
            raise RuntimeError('exchange rejected the second reduce-only stop')
        self._n += 1
        oid = f'SLX{self._n}'
        self.algo[oid] = {'status': self.new_stop_status, 'price': float(price), 'kind': 'SL'}
        self.sl_placed.append(float(price))
        return {'id': oid}

    def place_take_profit_order(self, pair, side, amount, price):
        self._n += 1
        oid = f'TPX{self._n}'
        self.algo[oid] = {'status': 'open', 'price': float(price), 'kind': 'TP'}
        return {'id': oid}

    def cancel_order(self, oid, pair):
        self.cancels.append(str(oid))
        if str(oid) in self.fail_cancel_ids:
            return False
        a = self.algo.get(str(oid))
        if a:
            a['status'] = 'stale'
        return True

    def close_position(self, pair, side, amount):
        self.closes.append(pair)
        self.positions.pop(pair, None)
        return {'id': 'CLOSE'}

    def open_stops(self):
        return [k for k, v in self.algo.items()
                if v['kind'] == 'SL' and v['status'] == 'open']


class BeDB:
    def __init__(self, rows=()):
        self.rows = {r.id: r for r in rows}
        self.calls = []
        self.shadows = []
        self.events = {}

    def get_open_trades(self, user_id=None, include_paper=False):
        return [r for r in self.rows.values() if r.status == 'OPEN'
                and (include_paper or not r.is_paper)]

    def get_pending_trades(self, user_id=None, strategy=None):
        return []

    def update_stop_loss(self, tid, sl, oid=None, be_trigger_ms=None):
        self.calls.append(('update_stop_loss', tid, float(sl), oid))
        self.rows[tid].stop_loss = float(sl)
        if be_trigger_ms is not None:
            from datetime import datetime, timedelta
            self.rows[tid].be_trigger_close = (
                datetime(1970, 1, 1) + timedelta(milliseconds=int(be_trigger_ms)))
        if oid is not None:
            self.rows[tid].stop_order_id = oid

    def set_be_stop_order_id(self, tid, oid):
        self.calls.append(('set_be_stop_order_id', tid, oid))
        self.rows[tid].be_stop_order_id = oid
        return True

    def finalize_break_even(self, tid, sl, oid):
        self.calls.append(('finalize_break_even', tid, float(sl), oid))
        r = self.rows[tid]
        r.stop_loss, r.stop_order_id, r.be_stop_order_id = float(sl), oid, None
        return True

    def clear_bracket_ids(self, tid, clear_sl, clear_tp):
        if clear_sl:
            self.rows[tid].stop_order_id = None
        if clear_tp:
            self.rows[tid].tp_order_id = None

    def set_tp_order_id(self, tid, oid):
        self.rows[tid].tp_order_id = oid

    def update_open_amount(self, tid, amount):
        self.rows[tid].amount = amount

    def create_shadow_signal(self, d):
        self.shadows.append((d['pair'], d['discard_reason']))

    def log_signal_event(self, d):
        return {'id': 1}

    def update_signal_event(self, *a, **k):
        pass

    def __getattr__(self, name):
        return lambda *a, **k: None


def open_row(**kw):
    base = dict(id=1, pair='AAA/USDT', side='LONG', amount=10.0, entry_price=100.0,
                stop_loss=98.0, original_stop_loss=98.0, take_profit=106.0,
                stop_order_id='S1', tp_order_id='T1', be_stop_order_id=None,
                entry_order_id=None, status='OPEN', strategy='supply_demand',
                is_paper=False, zone_key=None, entry_time=_ts(0) + timedelta(hours=1))
    base.update(kw)
    return types.SimpleNamespace(**base)


def run_cycle(ex, db, be_r=1.0, df=None):
    ex.config = {'risk': {'breakeven_at_r': be_r, 'max_resting_hours': 24}}
    m = {'AAA/USDT': {'df': df if df is not None else market_df([100, 101.5, 102.5])}}
    sd = SupplyDemand({})
    return sd_mod.run_live(sd, 1, db, m, ex, 1000.0, max_open=10,
                           can_enter=False, strategy_name='supply_demand',
                           timeframe_s=3600)


# ------------------------------------------------------------------ paper
class PaperDB:
    def __init__(self, row):
        self.row = row

    def get_open_trades(self, user_id=None, include_paper=False):
        return [self.row]

    def get_pending_trades(self, user_id=None, strategy=None):
        return []

    def update_stop_loss(self, tid, sl, oid=None, be_trigger_ms=None):
        self.row.stop_loss = float(sl)
        if be_trigger_ms is not None:
            from datetime import datetime, timedelta
            self.row.be_trigger_close = (
                datetime(1970, 1, 1) + timedelta(milliseconds=int(be_trigger_ms)))

    def close_trade(self, tid, exit_price, pnl, reason=None, fees=None):
        self.row.status = 'CLOSED'
        self.row.exit_price, self.row.pnl, self.row.exit_reason = exit_price, pnl, reason
        return {'id': tid, 'pnl': pnl, 'exit_reason': reason,
                'pair': self.row.pair, 'is_paper': True}

    def __getattr__(self, name):
        return lambda *a, **k: None


def paper_row(**kw):
    base = dict(id=1, pair='AAA/USDT', side='LONG', amount=10.0, entry_price=100.0,
                stop_loss=98.0, original_stop_loss=98.0, take_profit=106.0,
                stop_order_id=None, tp_order_id=None, be_stop_order_id=None,
                status='OPEN', strategy='supply_demand', is_paper=True,
                zone_key=None, entry_time=_ts(0) + timedelta(hours=1))
    base.update(kw)
    return types.SimpleNamespace(**base)


def paper_cycle(row, df, be_r=1.0):
    db = PaperDB(row)
    sd = SupplyDemand({})
    sd_mod.manage_paper(sd, 1, db, {'AAA/USDT': {'df': df}}, timeframe_s=3600,
                        strategy_name='supply_demand', breakeven_at_r=be_r)
    return row


class TestPaperParity:
    def test_price_reaching_one_r_by_candle_high_moves_the_stop_to_entry(self):
        row = paper_row()
        paper_cycle(row, market_df([100, 102.5, 102.2], lows=[99, 100, 100.5]))
        assert row.stop_loss == pytest.approx(100.0) and row.status == 'OPEN'

    def test_zero_point_nine_nine_r_leaves_the_stop_alone(self):
        row = paper_row()
        paper_cycle(row, market_df([100, 101.98, 101.5], lows=[99, 100, 100.5]))
        assert row.stop_loss == pytest.approx(98.0)

    def test_the_entry_bar_is_ignored_for_the_trigger(self):
        row = paper_row()
        # entry bar ran to 110 (5R) but every bar AFTER it only reached 101
        paper_cycle(row, market_df([110, 101, 101], lows=[99, 100, 100]))
        assert row.stop_loss == pytest.approx(98.0)

    def test_after_break_even_a_pullback_closes_at_entry_not_minus_one_r(self):
        row = paper_row()
        paper_cycle(row, market_df([100, 102.5, 102.2], lows=[99, 100, 100.5]))
        assert row.stop_loss == pytest.approx(100.0)
        # next cycle: price pulls back through the entry
        paper_cycle(row, market_df([100, 102.5, 99.5], lows=[99, 100, 99.0]))
        assert row.status == 'CLOSED'
        assert row.exit_reason == 'Stop Loss'
        assert row.exit_price == pytest.approx(100.0)
        assert row.pnl == pytest.approx(-(100.0 + 100.0) * 10.0 * TAKER_FEE)

    def test_break_even_zero_is_completely_inert(self):
        row = paper_row()
        paper_cycle(row, market_df([100, 102.5, 102.2], lows=[99, 100, 100.5]), be_r=0.0)
        assert row.stop_loss == pytest.approx(98.0)


# ------------------------------------------------------------------- live
class TestLiveBreakEven:
    def test_trigger_parity_a_high_between_polls_still_moves_the_stop(self):
        # the last CLOSE is 100.1; only the candle HIGH reached 1R
        ex, db = BeExchange(), BeDB([open_row()])
        df = market_df([100, 101.5, 102.5], closes=[100, 100.2, 100.1])
        run_cycle(ex, db, df=df)
        assert ex.sl_placed == [100.0]
        assert db.rows[1].stop_loss == pytest.approx(100.0)

    def test_happy_path_one_verified_stop_and_the_old_one_retired(self):
        ex, db = BeExchange(), BeDB([open_row()])
        res = run_cycle(ex, db)
        row = db.rows[1]
        assert ex.sl_placed == [100.0]
        assert ex.cancels == ['S1']
        assert row.stop_loss == pytest.approx(100.0)
        assert row.stop_order_id == 'SLX1' and row.be_stop_order_id is None
        assert ex.open_stops() == ['SLX1']                  # exactly one
        assert res['safe_mode_trigger'] is None

    def test_placement_failure_leaves_the_old_stop_untouched_and_retries(self):
        ex, db = BeExchange(reject_sl=True), BeDB([open_row()])
        res = run_cycle(ex, db)
        row = db.rows[1]
        assert ex.sl_placed == [] and ex.cancels == []
        assert row.stop_loss == pytest.approx(98.0)         # intent rolled back
        assert row.stop_order_id == 'S1' and row.be_stop_order_id is None
        assert ex.open_stops() == ['S1']                    # still protected
        assert res['safe_mode_trigger'] is None             # NOT a SAFE event
        # next cycle tries again, with the same outcome
        run_cycle(ex, db)
        assert len(ex.sl_placed) == 0 and ex.open_stops() == ['S1']

    def test_old_stop_cancel_failure_keeps_both_and_retries(self):
        ex = BeExchange(fail_cancel_ids={'S1'})
        db = BeDB([open_row()])
        run_cycle(ex, db)
        row = db.rows[1]
        assert len(ex.sl_placed) == 1                       # new stop is live
        assert row.be_stop_order_id == 'SLX1'               # recorded, swap pending
        assert row.stop_order_id == 'S1'                    # old id still tracked
        assert set(ex.open_stops()) == {'S1', 'SLX1'}
        # the next cycle cancels it and finishes the swap
        ex.fail_cancel_ids = set()
        run_cycle(ex, db)
        row = db.rows[1]
        assert row.stop_order_id == 'SLX1' and row.be_stop_order_id is None
        assert ex.open_stops() == ['SLX1']

    def test_an_unreadable_new_stop_keeps_both_stops_and_does_not_cancel(self):
        ex = BeExchange(new_stop_status='unknown')
        db = BeDB([open_row()])
        run_cycle(ex, db)
        row = db.rows[1]
        assert ex.cancels == []                             # never cancel blind
        assert row.be_stop_order_id == 'SLX1' and row.stop_order_id == 'S1'
        # when the read becomes definitive, the swap completes
        ex.algo['SLX1']['status'] = 'open'
        run_cycle(ex, db)
        assert db.rows[1].stop_order_id == 'SLX1' and ex.open_stops() == ['SLX1']

    def test_restart_after_the_new_stop_is_recorded_finishes_without_a_duplicate(self):
        # Simulates a crash between recording be_stop_order_id and the swap.
        ex = BeExchange()
        ex.algo['SLX9'] = {'status': 'open', 'price': 100.0, 'kind': 'SL'}
        row = open_row(stop_loss=100.0, be_stop_order_id='SLX9')
        db = BeDB([row])
        run_cycle(ex, db)
        assert ex.sl_placed == []                           # no second stop
        assert ex.cancels == ['S1']
        assert row.stop_order_id == 'SLX9' and row.be_stop_order_id is None
        assert ex.open_stops() == ['SLX9']

    def test_running_the_step_twice_does_nothing_the_second_time(self):
        ex, db = BeExchange(), BeDB([open_row()])
        run_cycle(ex, db)
        ex.sl_placed.clear(); ex.cancels.clear()
        run_cycle(ex, db)
        assert ex.sl_placed == [] and ex.cancels == []
        assert db.rows[1].stop_order_id == 'SLX1'

    def test_break_even_zero_is_inert(self):
        ex, db = BeExchange(), BeDB([open_row()])
        run_cycle(ex, db, be_r=0.0)
        assert ex.sl_placed == [] and ex.cancels == []
        assert db.rows[1].stop_loss == pytest.approx(98.0)

    def test_a_position_with_no_stop_still_uses_the_existing_safe_path(self):
        # stop missing, and the exchange rejects the replacement stop: the
        # existing EMERGENCY CLOSE + SAFE_MODE path must still fire.
        ex = BeExchange(reject_sl=True)
        db = BeDB([open_row(stop_order_id=None)])
        res = run_cycle(ex, db)
        assert ex.closes == ['AAA/USDT']
        assert res['safe_mode_trigger'] == 'UNPROTECTED_POSITION_FLATTENED'
