"""Regression tests for the bugs fixed in the pre-deploy review.

  1. Paper break-even for SHORT trades tracked the highest high instead of the
     lowest low after the first bar, so a short was never protected.
  2. The same-side cap counted only the book before the cycle: three same-side
     signals on one bar all passed a cap of two.
  3. A paper position moved to break-even was closed at its entry by the
     fill-bar stop check, which read the moved stop.
  4. A paper account with an API key was orphan-checked against its real
     account at startup and could be latched SAFE.
  5. Emergency close-all left resting entry orders on the exchange.
  6. The candle cache served a frame from before the bar boundary, and served
     a stale frame without limit when the exchange could not be read.
"""
import types
import uuid

import pandas as pd

from core import supply_demand as sd_mod
from core.exchange_handler import ExchangeHandler
from core.user_runtime import UserRuntime
from tests.test_live_safety import FakeDB
from tests.test_paper_upgrades import PaperSD, paper_db, resting_sig
from tests.test_risk_guards import EntrySD, RunExchange, entry_sig


def frame(highs, lows, start_ms=1729003600000):
    n = len(highs)
    ts = pd.to_datetime([start_ms + i * 3600000 for i in range(n)], unit='ms')
    return pd.DataFrame({'timestamp': ts, 'open': [100.0] * n, 'high': highs, 'low': lows,
                         'close': [100.0] * n, 'volume': [1.0] * n, 'atr': [1.0] * n})


# ------------------------------------------------ 1. SHORT paper break-even
def test_short_paper_trade_is_moved_to_break_even():
    db = paper_db()
    t = types.SimpleNamespace(
        id=901, pair='UB/USDT', side='SHORT', amount=10.0, entry_price=100.0,
        stop_loss=102.0, original_stop_loss=102.0, take_profit=90.0, is_paper=True,
        entry_time=None, strategy='supply_demand_v2', zone_key=None, pnl=None)
    db._paper_rows.append(t)
    # bar 1 runs 1.5R in favour (low 97); bar 2 comes back up without touching the stop
    market = {'UB/USDT': {'df': frame([100.5, 101.0], [97.0, 99.5])}}
    closed = sd_mod.manage_paper(PaperSD(resting_sig(side='SHORT', entry=100.0, stop=102.0, tp=90.0)),
                                 1, db, market, strategy_name='supply_demand_v2', breakeven_at_r=1.0)
    assert not closed
    assert t.stop_loss == 100.0, 'a short that reached +1.5R must be protected at its entry'


# ------------------------------------------------------ 2. same-side cap
def test_same_side_cap_counts_entries_accepted_in_the_same_cycle():
    ex, db = RunExchange(), FakeDB()
    df = pd.DataFrame({'close': [100.0]})
    market = {p: {'df': df} for p in ('AA/USDT', 'BB/USDT', 'CC/USDT')}
    # max_open 3 -> at most 2 on one side; three LONG signals arrive together
    sd_mod.run_live(EntrySD(entry_sig(side='LONG', stop=95.0)), 1, db, market, ex, 1000.0,
                    notifier=None, can_enter=True, strategy_name='supply_demand', max_open=3)
    assert len(db.called('create_pending')) == 2
    assert any('SAME_SIDE_CAP' in str(c) for c in db.calls)


# ------------------------------------- 3. fill-bar check after break-even
def test_fill_bar_check_uses_the_stop_the_trade_was_opened_with():
    import importlib.util
    import pathlib
    spec = importlib.util.spec_from_file_location(
        'review_fix_main', pathlib.Path(__file__).resolve().parents[1] / 'main.py')
    main = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(main)

    df = frame([101.0, 103.0], [99.5, 100.2])          # fill bar low 99.5: through the entry, above 98
    entry_time = (df['timestamp'].iloc[0] + pd.Timedelta(hours=1, minutes=1)).to_pydatetime()
    t = types.SimpleNamespace(side='LONG', entry_time=entry_time, entry_price=100.0,
                              stop_loss=100.0, original_stop_loss=98.0)      # stop already at break-even
    assert main._fill_bar_ran_stop(t, df, 3600) is False
    t.stop_loss = 98.0
    t.original_stop_loss = 99.8                          # an original stop the fill bar did reach
    assert main._fill_bar_ran_stop(t, df, 3600) is True


# --------------------------------------- 4. paper account, startup check
def test_paper_runtime_with_a_key_is_not_orphan_checked_at_startup():
    rt = UserRuntime.__new__(UserRuntime)
    rt.user_id, rt.paper, rt.credentialless = 7, True, False       # paper, key connected
    rt.health_status, rt.startup_preflight_complete = 'READY', False
    rt.startup_transient_failures = 0

    def boom(db):
        raise AssertionError('a paper runtime must not read the real account')
    rt._account_orphans = boom
    rt._trigger_safe_mode = lambda *a, **k: (_ for _ in ()).throw(AssertionError('no SAFE for paper'))
    rt.reconcile_startup(db=None)
    assert rt.startup_preflight_complete is True and rt.health_status == 'READY'


# ------------------------------------------ 5. emergency close-all (live)
class CloseAllExchange:
    def __init__(self, order_state='gone'):
        self.order_state, self.cancelled, self.closed = order_state, [], []

    def cancel_entry_order(self, pair, oid):
        self.cancelled.append((pair, oid))
        return True

    def fetch_entry_order(self, pair, oid):
        return (self.order_state, 0.0, None)

    def fetch_ticker(self, pair):
        return {'last': 100.0}

    def close_position(self, pair, side, amount):
        self.closed.append(pair)
        return True

    def cancel_order(self, oid, pair):
        return True


def _live_user_with_resting_order(env):
    r = env.db.create_user(f'closeall-{uuid.uuid4().hex[:10]}@test.local', 'password-x1', 'C')
    assert r['ok'], r
    uid = r['user_id']
    env.db.update_user_settings(uid, paper_mode=False, bot_enabled=True)
    row = env.db.create_pending({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG', 'amount': 0.01,
                                 'entry_price': 100.0, 'stop_loss': 95.0, 'take_profit': 110.0,
                                 'strategy': 'supply_demand', 'is_paper': False})
    tid = row['id'] if isinstance(row, dict) else row.id
    env.db.set_entry_order_id(tid, 'ORDER-1')
    return uid, tid


def _status(env, tid):
    from sqlalchemy import text
    with env.db.engine.connect() as c:
        return c.execute(text('SELECT status FROM trades WHERE id = :i'), {'i': tid}).scalar()


def test_emergency_close_all_cancels_resting_entry_orders(env, client_for, monkeypatch):
    uid, tid = _live_user_with_resting_order(env)
    ex = CloseAllExchange('gone')
    monkeypatch.setattr(env.mod, '_user_exchange', lambda u: ex)
    body = client_for(uid).post('/api/my_close_all', json={}).get_json()
    assert body['success'] and body['cancelled_orders'] == 1 and body['failed_count'] == 0
    assert ex.cancelled == [('BTC/USDT', 'ORDER-1')]
    assert _status(env, tid) == 'CANCELLED'


def test_emergency_close_all_keeps_a_row_whose_cancel_is_not_confirmed(env, client_for, monkeypatch):
    uid, tid = _live_user_with_resting_order(env)
    ex = CloseAllExchange('open')                         # still on the exchange after the cancel
    monkeypatch.setattr(env.mod, '_user_exchange', lambda u: ex)
    body = client_for(uid).post('/api/my_close_all', json={}).get_json()
    assert body['success'] and body['cancelled_orders'] == 0 and body['failed_count'] == 1
    assert _status(env, tid) == 'PENDING'                 # the engine still owns and protects it
    env.db.cancel_pending(tid, 'test cleanup')


# ------------------------------------------------------ 6. candle cache
def _cache_handler(fetch):
    import threading
    h = ExchangeHandler.__new__(ExchangeHandler)
    h._ohlcv_cache, h._ohlcv_lock = {}, threading.Lock()
    h.fetch_ohlcv = fetch
    return h


def test_cache_is_refetched_after_the_bar_boundary(monkeypatch):
    import core.exchange_handler as xh
    calls = []
    h = _cache_handler(lambda s, tf, limit=200: calls.append(tf) or f'frame{len(calls)}')
    now = [4 * 3600 * 1000 - 600.0]                       # ten minutes before a 4h boundary
    monkeypatch.setattr(xh.time, 'time', lambda: now[0])
    assert h.fetch_ohlcv_cached('BTC/USDT', '4h') == 'frame1'
    now[0] += 300                                         # same 4h bar: served from the cache
    assert h.fetch_ohlcv_cached('BTC/USDT', '4h') == 'frame1'
    now[0] += 330                                         # 30s past the boundary, inside max_age_s
    assert h.fetch_ohlcv_cached('BTC/USDT', '4h') == 'frame2'


def test_stale_frame_is_served_only_within_one_bar(monkeypatch):
    import core.exchange_handler as xh
    ok = [True]
    h = _cache_handler(lambda s, tf, limit=200: 'frame' if ok[0] else None)
    now = [1000 * 3600.0 + 10]
    monkeypatch.setattr(xh.time, 'time', lambda: now[0])
    assert h.fetch_ohlcv_cached('BTC/USDT', '1h', max_age_s=55) == 'frame'
    ok[0] = False
    now[0] += 1800                                        # half a bar later, exchange unreadable
    assert h.fetch_ohlcv_cached('BTC/USDT', '1h', max_age_s=55) == 'frame'
    now[0] += 3600                                        # more than a bar old: not the market any more
    assert h.fetch_ohlcv_cached('BTC/USDT', '1h', max_age_s=55) is None
