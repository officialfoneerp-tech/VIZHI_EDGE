"""V1 Supply & Demand upgrades (2026-11-26) - offline tests.

U1  entry mode / one effective TTL (live + paper)
U2  zone quality gate (V2's scorer reused, never a second formula)
U3  ADX(14) chop filter
U6  same-side cap (config only)
T0  with every flag OFF, output is byte-identical to the pre-upgrade code

Fake exchange / DB only - no network, no credentials, no orders.
Run:  venv/bin/python -m pytest -q tests/test_sd_upgrades.py
"""
import types
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from core import supply_demand as sd_mod
from core.supply_demand import (SupplyDemand, _ZoneList, compute_adx,
                                record_gate_rejection)
from core.supply_demand_v2 import SupplyDemandV2
from tests.test_live_entry_safety import (FakeDB, FakeExchange, market, run,
                                          signal, strategy)


# --------------------------------------------------------------- fixtures
def make_df(n=180, seed=7):
    """Deterministic candles used by the golden test and every U2/U3 case."""
    rng = np.random.default_rng(seed)
    x = np.arange(n)
    base = 100 - 0.05 * x + 2.0 * np.sin(x / 4.0) + 0.8 * np.sin(x / 1.7)
    close = base + rng.normal(0, 0.15, n)
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) + 0.3 + rng.random(n) * 0.2
    low = np.minimum(open_, close) - 0.3 - rng.random(n) * 0.2
    ts = pd.to_datetime([1729000000000 + i * 3600000 for i in range(n)], unit='ms')
    tr = np.maximum(high - low, np.maximum(abs(high - np.r_[close[0], close[:-1]]),
                                           abs(low - np.r_[close[0], close[:-1]])))
    atr = pd.Series(tr).ewm(alpha=1 / 20, adjust=False).mean().to_numpy()
    return pd.DataFrame({'timestamp': ts, 'open': open_, 'high': high, 'low': low,
                         'close': close, 'volume': 1.0 + rng.random(n), 'atr': atr})


BASE = {'supply_demand': {'stop_buffer_atr': 1.0, 'tp_atr_mult': 2.5,
                          'zone_height_atr': 1.0}}
RISK_2PCT = {'risk': {'max_stop_loss_percent': 2.0}}


def down_trend(n):
    c = 100 - 0.02 * np.arange(n)
    ts = pd.to_datetime([1729000000000 + i * 3600000 for i in range(n)], unit='ms')
    return pd.DataFrame({'timestamp': ts, 'close': c, 'open': c,
                         'high': c + 0.1, 'low': c - 0.1, 'volume': 1.0})


def fixture(touch=True):
    """The 180-bar frame; the last bar reaches the 97.37-98.62 supply zone."""
    df = make_df()
    if touch:
        df.loc[df.index[-1], ['high', 'close', 'open', 'low']] = [98.05, 97.50, 96.80, 96.70]
    return df, down_trend(len(df))


def cfg(**sd_kw):
    c = {'supply_demand': dict(BASE['supply_demand'])}
    c['supply_demand'].update(sd_kw)
    return c


# ============================================================ T0 regression
GOLDEN = {
    'entry_atr': 1.18727356598759,
    'entry_price': 97.99829525720631,
    'entry_reason': 'S&D Supply zone 97.3746-98.622, HTF trend DOWN',
    'market_regime': 'DOWN',
    'pair': 'AAA/USDT',
    'reward': 2.968183914968975,
    'risk': 1.8710636995463545,
    'side': 'SHORT',
    'signal_score': None,
    'stop_loss': 99.86935895675266,
    'stopped_on_entry_bar': False,
    'take_profit': 95.03011134223733,
    'zone': 'Supply 97.3746-98.622',
    'zone_high': 98.6219831570551,
    'zone_key': '1_AAA/USDT_SD_Supply_2024-10-19 12:46:40_LIVE',
    'zone_low': 97.37460735735752,
}


class TestT0Regression:
    def test_all_flags_off_returns_the_exact_pre_upgrade_dict(self):
        df, htf = fixture()
        sd = SupplyDemand(cfg())
        sig = sd.check_entry(1, 'AAA/USDT', df, htf_df=htf)
        assert sig == GOLDEN
        # No upgrade key leaks into the baseline metadata.
        assert 'upgrades' not in sig and 'adx' not in sig
        assert sd.upgrades_stamp() == {}

    def test_all_flags_off_zones_return_a_plain_list_and_no_scorer(self):
        df, _ = fixture()
        sd = SupplyDemand(cfg())
        zones = sd.zones_for(df)
        assert type(zones) is list and sd._scorer is None
        # pivot_idx is identity, and is carried even with the gate off.
        assert all('pivot_idx' in z for z in zones)

    def test_all_flags_off_no_gate_rejection_is_recorded(self):
        df, htf = fixture()
        sd = SupplyDemand(cfg())
        seen = []
        sd.check_entry(1, 'AAA/USDT', df, htf_df=htf,
                       reject_cb=lambda p, r: seen.append((p, r)))
        assert seen == []

    def test_run_live_and_run_paper_rows_are_unchanged_with_flags_off(self):
        # live: one resting entry, same fields as today
        ex, db = FakeExchange(), FakeDB()
        ex.config = {'risk': {'max_resting_hours': 24}}
        run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
        row = next(iter(db.rows.values()))
        assert row.status == 'PENDING' and row.entry_order_id == 'E1'
        # paper: the fill-or-cancel rule is unchanged
        dbp = PaperDB()
        sdp = SupplyDemand(cfg())
        df, htf = fixture()
        df.loc[df.index[-1], ['high', 'close']] = [98.15, 98.10]
        sd_mod.run_paper(sdp, 1, dbp, {'AAA/USDT': {'df': df, 'htf': htf}},
                         1000.0, strategy_name='supply_demand')
        assert len(dbp.rows) == 1 and dbp.rows[1].status == 'OPEN'


# =============================================================== U1 entry/TTL
class TestEntryGeometry:
    def test_near_uses_the_zone_edge_and_the_same_stop_formula(self):
        df, htf = fixture()
        mid = SupplyDemand(cfg(entry_at='mid'))
        near = SupplyDemand(cfg(entry_at='near'))
        a = mid.check_entry(1, 'AAA/USDT', df, htf_df=htf)
        b = near.check_entry(1, 'AAA/USDT', df, htf_df=htf)
        assert a and b and a['side'] == b['side'] == 'SHORT'
        assert b['entry_price'] == pytest.approx(97.37460735735752)  # zone bottom
        assert b['stop_loss'] == pytest.approx(a['stop_loss'])      # unchanged
        assert b['risk'] > a['risk']                                # wider
        assert b['upgrades'] == {'entry_at': 'near'}

    def test_near_is_rejected_when_risk_exceeds_max_stop_loss_percent(self):
        df, htf = fixture()
        mid = SupplyDemand({**cfg(entry_at='mid'), **RISK_2PCT})
        near = SupplyDemand({**cfg(entry_at='near'), **RISK_2PCT})
        assert mid.check_entry(1, 'AAA/USDT', df, htf_df=htf) is not None
        # near risk is ~2.56% of price, over the 2% cap
        assert near.check_entry(1, 'AAA/USDT', df, htf_df=htf) is None


# --------------------------------------------------------------- live TTL
def resting_live(age_hours, ttl_hours=24, bars=0, foc=False, cancel_ok=True,
                 gone_after_cancel=True):
    """Place one live entry, age it, then settle it with a strategy carrying
    the U1 config. Returns (row, exchange, result, db)."""
    ex, db = FakeExchange(), FakeDB()
    ex.config = {'risk': {'max_resting_hours': ttl_hours}}
    run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
    row = next(iter(db.rows.values()))
    assert row.status == 'PENDING'
    row.entry_time = (datetime.now(timezone.utc).replace(tzinfo=None)
                      - timedelta(hours=age_hours))
    ex.entries[row.entry_order_id] = [('open', 0.0, None)]

    def cancel(pair, oid):
        ex.cancels.append(oid)
        if cancel_ok and gone_after_cancel:
            ex.entries.pop(oid, None)
        return cancel_ok
    ex.cancel_entry_order = cancel

    s = strategy({}, zones=True)
    s.entry_ttl_bars = bars
    s.timeframe_hours = 1.0
    s.entry_fill_or_cancel = foc
    res = sd_mod.run_live(s, 1, db, market(['AAA/USDT']), ex, 16.79,
                          max_open=10, can_enter=False,
                          strategy_name='supply_demand', timeframe_s=3600)
    return row, ex, res, db


def cancel_reason(db):
    return next((c[2] for c in db.calls if c[0] == 'cancel_pending'), None)


class TestLiveTtl:
    def test_three_bars_on_one_hour_keeps_the_order_just_inside(self):
        row, ex, _res, _ = resting_live(age_hours=2.9, bars=3)
        assert row.status == 'PENDING' and ex.cancels == []

    def test_three_bars_cancels_at_three_hours_with_ttl_expired(self):
        row, ex, res, db = resting_live(age_hours=3.1, bars=3)
        assert row.status == 'CANCELLED' and res['dropped'] == ['AAA/USDT']
        assert cancel_reason(db) == 'TTL Expired'

    def test_the_smallest_positive_ttl_wins(self):
        # max_resting_hours=2 vs 3 bars (3h) -> 2h is the effective TTL
        row, _ex, _res, db = resting_live(age_hours=2.5, ttl_hours=2, bars=3)
        assert row.status == 'CANCELLED' and cancel_reason(db) == 'TTL Expired'

    def test_fill_or_cancel_keeps_priority_over_the_bar_ttl(self):
        row, _ex, _res, db = resting_live(age_hours=0.02, ttl_hours=24, bars=99, foc=True)
        assert row.status == 'CANCELLED'
        assert cancel_reason(db) == 'Not filled on placement'

    def test_fill_or_cancel_reason_wins_even_when_the_bar_ttl_has_passed(self):
        row, _ex, _res, db = resting_live(age_hours=5, ttl_hours=24, bars=3, foc=True)
        assert row.status == 'CANCELLED'
        assert cancel_reason(db) == 'Not filled on placement'

    def test_a_failed_cancel_under_the_bar_ttl_keeps_the_row_pending(self):
        row, _ex, res, _ = resting_live(age_hours=3.1, bars=3, cancel_ok=False)
        assert row.status == 'PENDING'
        assert any('kept PENDING' in e for e in res['errors'])

    def test_an_unconfirmed_cancel_under_the_bar_ttl_keeps_the_row_pending(self):
        row, _ex, res, _ = resting_live(age_hours=3.1, bars=3, gone_after_cancel=False)
        assert row.status == 'PENDING'
        assert any('unconfirmed' in e for e in res['errors'])

    def test_a_partial_fill_before_the_ttl_is_protected_not_cancelled(self):
        ex, db = FakeExchange(), FakeDB()
        ex.config = {'risk': {'max_resting_hours': 24}}
        run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
        row = next(iter(db.rows.values()))
        row.entry_time = (datetime.now(timezone.utc).replace(tzinfo=None)
                          - timedelta(hours=99))
        ex.entries[row.entry_order_id] = [('open', 5.0, 1.0)]
        ex.positions['AAA/USDT'] = 5.0
        s = strategy({}, zones=True)
        s.entry_ttl_bars = 3
        s.timeframe_hours = 1.0
        s.entry_fill_or_cancel = False
        sd_mod.run_live(s, 1, db, market(['AAA/USDT']), ex, 16.79,
                        max_open=10, can_enter=False, strategy_name='supply_demand',
                        timeframe_s=3600)
        assert row.status == 'OPEN' and row.amount == 5.0
        assert row.stop_order_id and row.tp_order_id
        assert [c for c in db.calls if c[0] == 'cancel_pending'] == []


# --------------------------------------------------------------- paper TTL
class PaperDB:
    """Minimal paper-book DB: pending entries, promotions, closes."""

    def __init__(self):
        self.rows = {}
        self._n = 0
        self.events = []

    def _row(self, **kw):
        self._n += 1
        base = dict(
            id=self._n, status='PENDING', entry_order_id=None, stop_order_id=None,
            tp_order_id=None, be_stop_order_id=None, is_paper=True,
            entry_time=datetime.now(timezone.utc).replace(tzinfo=None),
            exit_reason=None, pnl=None)
        base.update(kw)
        r = types.SimpleNamespace(**base)
        self.rows[self._n] = r
        return r

    def create_pending(self, d):
        r = self._row(pair=d['pair'], side=d['side'], amount=d['amount'],
                      entry_price=d['entry_price'], stop_loss=d.get('stop_loss'),
                      take_profit=d.get('take_profit'), strategy=d.get('strategy'),
                      zone_key=d.get('zone_key'), signal_score=d.get('signal_score'),
                      signal_metadata=d.get('signal_metadata'),
                      entry_atr=d.get('entry_atr'))
        return {'id': r.id, 'pair': r.pair, 'side': r.side, 'amount': r.amount,
                'entry_price': r.entry_price}

    def log_trade(self, d):
        r = self._row(status='OPEN', pair=d['pair'], side=d['side'], amount=d['amount'],
                      entry_price=d['entry_price'], stop_loss=d.get('stop_loss'),
                      take_profit=d.get('take_profit'), strategy=d.get('strategy'),
                      zone_key=d.get('zone_key'), original_stop_loss=d.get('stop_loss'),
                      signal_score=d.get('signal_score'),
                      signal_metadata=d.get('signal_metadata'),
                      entry_atr=d.get('entry_atr'))
        return {'id': r.id, 'pair': r.pair, 'side': r.side, 'amount': r.amount,
                'entry_price': r.entry_price}

    def get_open_trades(self, user_id=None, include_paper=False):
        return [r for r in self.rows.values() if r.status == 'OPEN']

    def get_pending_trades(self, user_id=None, strategy=None):
        return [r for r in self.rows.values() if r.status == 'PENDING']

    def promote_pending(self, tid, entry_price, amount, entry_time=None):
        r = self.rows[tid]
        if r.status != 'PENDING':
            return None
        r.status, r.entry_price, r.amount = 'OPEN', float(entry_price), float(amount)
        r.entry_time = (entry_time if entry_time is not None
                        else datetime.now(timezone.utc).replace(tzinfo=None))
        return {'id': r.id, 'pair': r.pair, 'side': r.side, 'amount': r.amount,
                'entry_price': r.entry_price, 'stop_loss': r.stop_loss,
                'take_profit': r.take_profit, 'zone_key': r.zone_key}

    def cancel_pending(self, tid, reason=None):
        r = self.rows[tid]
        if r.status == 'PENDING':
            r.status, r.exit_reason = 'CANCELLED', reason
        return True

    def close_trade(self, tid, exit_price, pnl, reason=None, fees=None):
        r = self.rows[tid]
        r.status, r.exit_price, r.pnl, r.exit_reason = 'CLOSED', exit_price, pnl, reason
        return {'id': tid, 'pnl': pnl, 'exit_reason': reason}

    def log_signal_event(self, d):
        self.events.append(d)
        return {'id': len(self.events)}

    def update_signal_event(self, eid, status, trade_id=None, rejection_reason=None):
        if 0 < eid <= len(self.events):
            self.events[eid - 1]['signal_status'] = status
            if rejection_reason:
                self.events[eid - 1]['rejection_reason'] = rejection_reason

    def has_signal_for_candle(self, *a, **k):
        return False


class TestPaperTtl:
    def test_a_candidate_that_did_not_trade_through_rests_as_pending(self):
        df, htf = fixture()            # high 98.05 < entry + 0.05*ATR
        sd = SupplyDemand(cfg(entry_ttl_bars=3, entry_fill_or_cancel=False))
        db = PaperDB()
        res = sd_mod.run_paper(sd, 1, db, {'AAA/USDT': {'df': df, 'htf': htf}},
                               1000.0, strategy_name='supply_demand')
        assert res['resting'] == ['AAA/USDT'] and res['opened'] == []
        row = db.rows[1]
        assert row.status == 'PENDING' and row.entry_price == pytest.approx(97.99829525720631)

    def test_a_resting_paper_entry_fills_only_on_trade_through(self):
        df, htf = fixture()
        sd = SupplyDemand(cfg(entry_ttl_bars=3, entry_fill_or_cancel=False))
        db = PaperDB()
        row = db._row(pair='AAA/USDT', side='SHORT', amount=10.0,
                      entry_price=97.99829525720631, stop_loss=99.86935895675266,
                      take_profit=95.0, strategy='supply_demand', zone_key='k')
        row.entry_time = df['timestamp'].iloc[-1] + timedelta(hours=1)
        later = df.copy()
        extra = later.iloc[[-1]].copy()
        extra['timestamp'] = df['timestamp'].iloc[-1] + timedelta(hours=1)
        extra['high'] = 98.5
        extra['open'] = 98.0
        extra['low'] = 98.0
        extra['close'] = 98.4
        later = pd.concat([later, extra], ignore_index=True)
        sd_mod._settle_paper_entries(sd, 1, db, {'AAA/USDT': {'df': later}},
                                     timeframe_s=3600, strategy_name='supply_demand')
        assert row.status == 'OPEN' and row.entry_price == pytest.approx(97.99829525720631)

    def test_a_resting_paper_entry_expires_after_its_bars(self):
        df, htf = fixture()
        sd = SupplyDemand(cfg(entry_ttl_bars=3, entry_fill_or_cancel=False))
        db = PaperDB()
        row = db._row(pair='AAA/USDT', side='SHORT', amount=10.0,
                      entry_price=97.99829525720631, stop_loss=99.87,
                      take_profit=95.0, strategy='supply_demand', zone_key='k')
        row.entry_time = df['timestamp'].iloc[-1] - timedelta(hours=3)
        sd_mod._settle_paper_entries(sd, 1, db, {'AAA/USDT': {'df': df}},
                                     timeframe_s=3600, strategy_name='supply_demand')
        assert row.status == 'CANCELLED' and row.exit_reason == 'TTL Expired'


# =============================================================== U2 scoring
class TestZoneScore:
    def _scored(self, **kw):
        sd = SupplyDemand(cfg(min_zone_score=kw.pop('min_zone_score', 1), **kw))
        df, htf = fixture()
        zones = sd.zones_for(df)
        return sd, df, htf, zones

    def test_scores_match_v2_on_the_same_candles(self):
        sd, df, _htf, zones = self._scored()
        v2 = SupplyDemandV2({'supply_demand_v2': {'min_zone_score': 0}})
        vzones = v2.zones_for(df)
        assert [(z['type'], z['born']) for z in zones] == \
               [(z['type'], z['born']) for z in vzones]
        for a, b in zip(zones, vzones):
            mine = sd._scorer._score_zone(a, 'DOWN', zones.structure, len(df))
            theirs = v2._score_zone(b, 'DOWN', vzones.structure, len(df))
            assert mine == theirs

    def test_a_low_score_zone_is_skipped_and_a_later_zone_is_still_taken(self):
        sd = SupplyDemand(cfg(min_zone_score=60))
        df, htf = fixture()
        idx = len(df) - 1
        hi = float(df['high'].iloc[idx])
        ts = df['timestamp'].iloc[idx]

        def zone(bottom, top, born, score, kind='Supply'):
            return {'top': top, 'bottom': bottom, 'type': kind, 'broken': False,
                    'born': born, 'born_ts': ts, 'atr20': 1.0, 'pivot_idx': born,
                    'touch_count': 0, 'departure_strength': 0, 'volume_surge': 0,
                    'atr_expansion': 1.0, 'clean_departure': False, 'sweep': False,
                    '_score': score}

        zl = _ZoneList([zone(hi - 1.0, hi - 0.1, 10, 40),   # reached, low score
                        zone(hi - 2.0, hi - 0.2, 20, 80)])  # reached, good score
        zl.structure = None
        sd.zones_for = lambda _df: zl

        class Stub:
            def _score_zone(self, z, trend, structure, n):
                return z['_score'], []
        sd._scorer = Stub()

        seen = []
        sig = sd.check_entry(1, 'AAA/USDT', df, htf_df=htf,
                             reject_cb=lambda p, r: seen.append((p['zone'], r)))
        assert sig is not None
        assert sig['zone'].endswith(f"{hi - 2.0:.6g}-{hi - 0.2:.6g}")
        assert sig['signal_score'] == 80
        assert seen and seen[0][1].startswith('LOW_ZONE_SCORE (40)')

    def test_gate_off_costs_nothing_and_writes_no_score(self):
        df, htf = fixture()
        sd = SupplyDemand(cfg(min_zone_score=0))
        sig = sd.check_entry(1, 'AAA/USDT', df, htf_df=htf)
        assert sig['signal_score'] is None and sd._scorer is None

    def test_signal_score_is_kept_on_the_paper_row_and_in_metadata(self):
        df, htf = fixture()
        df.loc[df.index[-1], ['high', 'close']] = [98.15, 98.10]
        sd = SupplyDemand(cfg(min_zone_score=1))
        db = PaperDB()
        sd_mod.run_paper(sd, 1, db, {'AAA/USDT': {'df': df, 'htf': htf}},
                         1000.0, strategy_name='supply_demand')
        row = next(r for r in db.rows.values() if r.status == 'OPEN')
        assert row.signal_score is not None and row.signal_score >= 1
        assert '"min_zone_score"' in (row.signal_metadata or '')

    def test_rejection_is_written_to_signal_events_with_the_same_fields(self):
        class EventDB:
            def __init__(self):
                self.events = []

            def log_signal_event(self, d):
                self.events.append(d)
                return {'id': len(self.events)}

        db = EventDB()
        payload = {'side': 'SHORT', 'entry_price': 1.0, 'stop_loss': 1.02,
                   'take_profit': 0.95, 'zone_score': 40, 'signal_score': 40,
                   'zone_low': 0.99, 'zone_high': 1.01, 'zone': 'Supply 0.99-1.01',
                   'market_regime': 'DOWN', 'source_candle_time': '2026-09-30 19:00:00'}
        record_gate_rejection(db, 1, 'AAA/USDT', 'supply_demand', payload,
                              'LOW_ZONE_SCORE (40)')
        evt = db.events[0]
        assert evt['signal_status'] == 'REJECTED'
        assert evt['rejection_reason'] == 'LOW_ZONE_SCORE (40)'
        assert evt['signal_score'] == 40 and evt['symbol'] == 'AAA/USDT'

    def test_no_lookahead_appending_future_candles_does_not_change_the_score(self):
        sd, df, _htf, zones = self._scored()
        target = next(z for z in zones if z['born'] == 49)
        before = sd._scorer._score_zone(target, 'DOWN', zones.structure, len(df))[0]
        # Append 5 quiet candles that never reach the zone (below its bottom)
        # and add no new confirmed pivot (swing_len=15).
        extra = pd.DataFrame({
            'timestamp': [df['timestamp'].iloc[-1] + timedelta(hours=i) for i in range(1, 6)],
            'open': [90.0] * 5, 'high': [90.5] * 5, 'low': [89.5] * 5,
            'close': [90.0] * 5, 'volume': [1.0] * 5, 'atr': [1.0] * 5})
        grown = pd.concat([df, extra], ignore_index=True)
        z2 = sd.zones_for(grown)
        target2 = next(z for z in z2 if z['born'] == 49)
        after = sd._scorer._score_zone(target2, 'DOWN', z2.structure, len(grown))[0]
        assert after == before


# ================================================================= U3 ADX
class TestAdx:
    def test_matches_a_reference_wilder_adx(self):
        n = 80
        close = np.arange(n, dtype=float) + 100
        df = pd.DataFrame({'timestamp': pd.to_datetime(
            1729000000000 + np.arange(n) * 3600000, unit='ms'),
            'open': close, 'high': close + 1, 'low': close - 1,
            'close': close, 'volume': 1.0})
        got = compute_adx(df, 14)
        # reference: the same Wilder recursion, written independently
        high, low, c = df['high'], df['low'], df['close']
        up, down = high.diff(), -low.diff()
        pdm = ((up > down) & (up > 0)) * up
        mdm = ((down > up) & (down > 0)) * down
        pc = c.shift()
        tr = pd.concat([high - low, (high - pc).abs(), (low - pc).abs()], axis=1).max(axis=1)
        a = 1 / 14
        atr = tr.ewm(alpha=a, adjust=False).mean()
        p = pdm.ewm(alpha=a, adjust=False).mean()
        m = mdm.ewm(alpha=a, adjust=False).mean()
        dx = ((p - m).abs() / (p + m)) * 100
        ref = float(dx.ewm(alpha=a, adjust=False).mean().iloc[-1])
        assert got == pytest.approx(ref, abs=1e-9)
        assert got > 25

    def test_a_sideways_series_scores_below_fifteen(self):
        n = 80
        close = 100 + 0.5 * np.sin(np.arange(n) / 1.5)
        df = pd.DataFrame({'timestamp': pd.to_datetime(
            1729000000000 + np.arange(n) * 3600000, unit='ms'),
            'open': close, 'high': close + 0.6, 'low': close - 0.6,
            'close': close, 'volume': 1.0})
        assert compute_adx(df, 14) < 15

    def test_threshold_blocks_below_and_passes_above(self, monkeypatch):
        df, htf = fixture()
        sd = SupplyDemand(cfg(min_adx=20))
        monkeypatch.setattr(sd_mod, 'compute_adx', lambda *_a, **_k: 19.9)
        assert sd.check_entry(1, 'AAA/USDT', df, htf_df=htf) is None
        sd._last_bar.clear()
        monkeypatch.setattr(sd_mod, 'compute_adx', lambda *_a, **_k: 20.1)
        sig = sd.check_entry(1, 'AAA/USDT', df, htf_df=htf)
        assert sig is not None and sig['adx'] == 20.1

    def test_an_unreadable_adx_fails_closed(self, monkeypatch):
        df, htf = fixture()
        sd = SupplyDemand(cfg(min_adx=20))
        monkeypatch.setattr(sd_mod, 'compute_adx', lambda *_a, **_k: None)
        assert sd.check_entry(1, 'AAA/USDT', df, htf_df=htf) is None
        assert compute_adx(df.iloc[:20], 14) is None      # < 2*period

    def test_low_adx_writes_a_rejection_and_marks_the_bar_judged(self, monkeypatch):
        df, htf = fixture()
        sd = SupplyDemand(cfg(min_adx=20))
        monkeypatch.setattr(sd_mod, 'compute_adx', lambda *_a, **_k: 12.0)
        seen = []
        assert sd.check_entry(1, 'AAA/USDT', df, htf_df=htf,
                              reject_cb=lambda p, r: seen.append(r)) is None
        assert seen == ['LOW_ADX (12.00)']
        assert (1, 'AAA/USDT') in sd._last_bar           # one judgement per bar
        assert sd.check_entry(1, 'AAA/USDT', df, htf_df=htf) is None

    def test_min_adx_zero_skips_the_filter(self, monkeypatch):
        df, htf = fixture()
        sd = SupplyDemand(cfg())
        called = []
        monkeypatch.setattr(sd_mod, 'compute_adx', lambda *a, **k: called.append(1) or 1.0)
        sig = sd.check_entry(1, 'AAA/USDT', df, htf_df=htf)
        assert sig is not None and 'adx' not in sig
        assert called == []


# =============================================================== U6 same-side
def _open_row(**kw):
    base = dict(id=1, pair='AAA/USDT', side='SHORT', amount=10.0, entry_price=1.0,
                stop_loss=1.02, take_profit=0.95, status='OPEN', entry_order_id='E0',
                stop_order_id='S0', tp_order_id='T0', be_stop_order_id=None,
                strategy='supply_demand', is_paper=False, zone_key=None,
                original_stop_loss=1.02, entry_time=None)
    base.update(kw)
    return types.SimpleNamespace(**base)


class TestSameSideCap:
    def test_two_open_same_side_positions_block_a_third(self):
        ex = FakeExchange()
        rows = [_open_row(id=1, pair='AAA/USDT'), _open_row(id=2, pair='BBB/USDT')]
        # these two are held already; the exchange holds them too
        ex.positions = {'AAA/USDT': -10.0, 'BBB/USDT': -10.0}
        db = FakeDB(rows)
        sig = {'CCC/USDT': signal(1.0, 1.02, side='SHORT')}
        run(ex, db, sig, max_open=10, max_same_side_positions=2)
        assert ('CCC/USDT', 'SAME_SIDE_CAP') in db.shadows
        assert ex.limit_orders == []

    def test_none_keeps_the_derived_cap_and_zero_turns_it_off(self):
        for cap, capped in ((None, True), (0, False)):
            ex = FakeExchange()
            rows = [_open_row(id=1, pair='AAA/USDT'), _open_row(id=2, pair='BBB/USDT')]
            ex.positions = {'AAA/USDT': -10.0, 'BBB/USDT': -10.0}
            db = FakeDB(rows)
            run(ex, db, {'CCC/USDT': signal(1.0, 1.02, side='SHORT')},
                max_open=3, max_same_side_positions=cap)
            assert (('CCC/USDT', 'SAME_SIDE_CAP') in db.shadows) is capped

    def test_paper_book_honours_the_same_cap(self):
        db = PaperDB()
        for i, pair in enumerate(('AAA/USDT', 'BBB/USDT'), start=1):
            db._row(id=i, status='OPEN', pair=pair, side='LONG', amount=10.0,
                    entry_price=100.0, stop_loss=98.0, take_profit=106.0,
                    strategy='supply_demand', original_stop_loss=98.0)

        sig = {'side': 'LONG', 'entry_price': 100.0, 'stop_loss': 98.0,
               'take_profit': 106.0, 'risk': 2.0, 'reward': 6.0, 'entry_atr': 1.0,
               'zone_key': 'k', 'zone': 'Demand 99-101', 'stopped_on_entry_bar': False}
        sdp = types.SimpleNamespace(
            risk_percent=2.0, paper_start_equity=100.0, _last_bar={}, _cooldown={},
            entry_fill_or_cancel=True, entry_ttl_bars=0,
            check_entry=lambda *a, **k: dict(sig),
            record_fill=lambda *a, **k: None, start_cooldown=lambda *a, **k: None)
        df = pd.DataFrame({'timestamp': [pd.Timestamp('2026-09-30 19:00')],
                           'open': [99.0], 'high': [101.0],
                           'low': [98.5], 'close': [99.0], 'volume': [1.0],
                           'atr': [1.0], 'rvol': [1.0]})
        res = sd_mod.run_paper(sdp, 1, db, {'CCC/USDT': {'df': df}}, 1000.0,
                               max_same_side_positions=2,
                               strategy_name='supply_demand')
        assert res['opened'] == []
        assert any(e.get('rejection_reason') == 'SAME_SIDE_CAP (2)' for e in db.events)
