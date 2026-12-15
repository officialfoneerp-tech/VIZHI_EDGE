"""V18 funding-filter variants of the isolated C2 paper engine (no network).

The original C2 book must be unchanged: with C2_PAPER_VARIANT unset the gate
returns allowed without reading funding. The two filtered books apply the
settled public funding rate at the decision time and fail closed when it
cannot be read.
"""
from __future__ import annotations

import json
import os
import sys
import time

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import c2_paper_engine as eng


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(eng, 'STATE_DIR', str(tmp_path))
    monkeypatch.setattr(eng, 'STATE_PATH', str(tmp_path / 'state.json'))
    monkeypatch.setattr(eng, 'HEALTH_PATH', str(tmp_path / 'health.json'))
    monkeypatch.setattr(eng, 'EVENTS_PATH', str(tmp_path / 'events.jsonl'))
    monkeypatch.setattr(eng, 'LOCK_PATH', str(tmp_path / 'engine.lock'))


def _rates(*pairs):
    return ([(int(ts), float(rate)) for ts, rate in pairs], None)


class TestGate:
    def test_original_makes_no_funding_read(self, monkeypatch):
        called = []
        monkeypatch.setattr(eng, 'VARIANT', 'original')

        def fetch(*a, **k):
            called.append(a)
            raise AssertionError('funding must not be read for the original book')

        allowed, reason, detail = eng.variant_gate(
            'BTC/USDT:USDT', 'SHORT', 10_000, fetch=fetch)
        assert allowed is True and reason is None and detail is None
        assert called == []

    def test_original_rule_text_is_the_old_rule(self, monkeypatch):
        monkeypatch.setattr(eng, 'VARIANT', 'original')
        assert eng.rule_text() == eng.RULE

    def test_variant_rule_text_is_distinct(self):
        assert 'funding tailwind' in eng.rule_text('funding_tailwind', 0.00005)
        assert 'short-only' in eng.rule_text('funding_short_only', 0.00005)

    @pytest.mark.parametrize('rate,side,allowed', [
        (0.00005, 'SHORT', True),          # at the threshold, tailwind for short
        (0.000049, 'SHORT', False),        # just below
        (0.0002, 'SHORT', True),
        (-0.00005, 'LONG', True),          # negative rate: longs receive
        (-0.00001, 'LONG', False),
        (0.0001, 'LONG', False),           # positive rate: long pays
        (0.0, 'SHORT', False),
    ])
    def test_tailwind_rule(self, monkeypatch, rate, side, allowed):
        monkeypatch.setattr(eng, 'VARIANT', 'funding_tailwind')
        monkeypatch.setattr(eng, 'FILTER_THRESHOLD', 0.00005)
        fetch = lambda p, s: _rates((_entry() - eng.FUNDING_MS, rate))
        got, reason, detail = eng.variant_gate('BTC/USDT:USDT', side, _entry(),
                                               fetch=fetch)
        assert got is allowed, (rate, side, reason)
        assert detail['carry'] == pytest.approx(-rate if side == 'LONG' else rate)

    @pytest.mark.parametrize('rate,side,allowed', [
        (0.0002, 'SHORT', True),
        (0.0002, 'LONG', False),           # long always rejected in short-only
        (-0.0002, 'LONG', False),
        (0.00001, 'SHORT', False),
    ])
    def test_short_only_rule(self, monkeypatch, rate, side, allowed):
        monkeypatch.setattr(eng, 'VARIANT', 'funding_short_only')
        monkeypatch.setattr(eng, 'FILTER_THRESHOLD', 0.00005)
        fetch = lambda p, s: _rates((_entry() - eng.FUNDING_MS, rate))
        got, reason, detail = eng.variant_gate('BTC/USDT:USDT', side, _entry(),
                                               fetch=fetch)
        assert got is allowed, (rate, side, reason)

    def test_uses_the_last_settlement_not_a_future_one(self, monkeypatch):
        monkeypatch.setattr(eng, 'VARIANT', 'funding_tailwind')
        monkeypatch.setattr(eng, 'FILTER_THRESHOLD', 0.00005)
        entry = _entry()
        # old rate is a headwind, a later settlement after entry is a tailwind
        fetch = lambda p, s: _rates((entry - 3 * eng.FUNDING_MS, 0.0001),
                                    (entry - eng.FUNDING_MS, 0.000001),
                                    (entry + eng.FUNDING_MS, 0.001))
        got, reason, detail = eng.variant_gate('BTC/USDT:USDT', 'SHORT', entry,
                                               fetch=fetch)
        assert got is False
        assert detail['rate'] == pytest.approx(0.000001)

    def test_at_entry_timestamp_is_known(self, monkeypatch):
        monkeypatch.setattr(eng, 'VARIANT', 'funding_tailwind')
        monkeypatch.setattr(eng, 'FILTER_THRESHOLD', 0.00005)
        entry = _entry()
        fetch = lambda p, s: _rates((entry, 0.0001))
        got, _, detail = eng.variant_gate('BTC/USDT:USDT', 'SHORT', entry,
                                          fetch=fetch)
        assert got is True and detail['rate'] == pytest.approx(0.0001)

    def test_fails_closed_when_funding_cannot_be_read(self, monkeypatch):
        monkeypatch.setattr(eng, 'VARIANT', 'funding_tailwind')
        fetch = lambda p, s: ([], 'network down')
        got, reason, _ = eng.variant_gate('BTC/USDT:USDT', 'SHORT', _entry(),
                                          fetch=fetch)
        assert got is False and 'unavailable' in reason

    def test_fails_closed_with_no_settlement_before_entry(self, monkeypatch):
        monkeypatch.setattr(eng, 'VARIANT', 'funding_tailwind')
        fetch = lambda p, s: _rates((_entry() + eng.FUNDING_MS, 0.001))
        got, reason, _ = eng.variant_gate('BTC/USDT:USDT', 'SHORT', _entry(),
                                          fetch=fetch)
        assert got is False and 'no settlement' in reason

    def test_threshold_is_configurable(self, monkeypatch):
        monkeypatch.setattr(eng, 'VARIANT', 'funding_tailwind')
        monkeypatch.setattr(eng, 'FILTER_THRESHOLD', 0.0001)
        fetch = lambda p, s: _rates((_entry() - eng.FUNDING_MS, 0.00008))
        assert eng.variant_gate('BTC/USDT:USDT', 'SHORT', _entry(),
                                fetch=fetch)[0] is False
        monkeypatch.setattr(eng, 'FILTER_THRESHOLD', 0.00005)
        assert eng.variant_gate('BTC/USDT:USDT', 'SHORT', _entry(),
                                fetch=fetch)[0] is True


def _entry():
    return 1_800_000_000_000


class TestStateIsolation:
    def test_fresh_state_records_variant_and_filter(self, tmp_path, monkeypatch):
        _isolate(tmp_path, monkeypatch)
        monkeypatch.setattr(eng, 'VARIANT', 'funding_tailwind')
        s = eng._load_state()
        assert s['variant'] == 'funding_tailwind'
        assert s['filter']['threshold'] == eng.FILTER_THRESHOLD
        assert 'funding tailwind' in s['rule']
        assert s['start_equity'] == eng.START_EQUITY

    def test_original_fresh_state_shape_is_unchanged(self, tmp_path, monkeypatch):
        _isolate(tmp_path, monkeypatch)
        monkeypatch.setattr(eng, 'VARIANT', 'original')
        s = eng._load_state()
        assert 'variant' not in s and 'filter' not in s
        assert s['rule'] == eng.RULE

    def test_short_only_fresh_state(self, tmp_path, monkeypatch):
        _isolate(tmp_path, monkeypatch)
        monkeypatch.setattr(eng, 'VARIANT', 'funding_short_only')
        s = eng._load_state()
        assert s['variant'] == 'funding_short_only'
        assert 'short-only' in s['rule']

    def test_health_carries_variant_rule(self, tmp_path, monkeypatch):
        _isolate(tmp_path, monkeypatch)
        monkeypatch.setattr(eng, 'VARIANT', 'funding_short_only')
        s = eng._load_state()
        h = eng._health(s)
        assert 'short-only' in h['rule']


FIXED_BOUNDARY = (1_800_000_000_000 // eng.TF_MS) * eng.TF_MS


def _bars(n=225, at_ms=None):
    now_ms = int(time.time() * 1000) if at_ms is None else int(at_ms)
    last = (now_ms // eng.TF_MS) * eng.TF_MS - eng.TF_MS
    ts = [last - (n - 1 - i) * eng.TF_MS for i in range(n)]
    return pd.DataFrame({
        'ts': ts, 'dt': pd.to_datetime(ts, unit='ms', utc=True),
        'o': [100.0] * n, 'h': [101.0] * n, 'l': [99.0] * n,
        'c': [100.0] * n, 'v': [1000.0] * n,
        'adx': [25.0] * n, 'rsi': [50.0] * n, 'atr': [2.0] * n,
        'vol_ratio': [1.0] * n,
    })


def _cycle_env(tmp_path, monkeypatch, variant, side, funding_result):
    _isolate(tmp_path, monkeypatch)
    # Run the cycle 5 seconds after a 4h close, exactly like the live loop.
    frozen = FIXED_BOUNDARY + 5000
    import types as _types
    monkeypatch.setattr(eng, 'time', _types.SimpleNamespace(
        time=lambda: frozen / 1000.0, sleep=lambda s: None,
        monotonic=lambda: frozen / 1000.0))
    monkeypatch.setattr(eng, 'VARIANT', variant)
    monkeypatch.setattr(eng, 'PAIRS', ['BTC/USDT:USDT'])
    monkeypatch.setattr(eng, 'fetch_bars',
                        lambda pair, limit=320: _bars(at_ms=frozen))
    monkeypatch.setattr(eng, '_signal', lambda *a, **k: (
        side, 2.0, None, 'TREND_PULLBACK'))
    monkeypatch.setattr(eng, 'classify', lambda d, i: ('pullback', 0.7))
    monkeypatch.setattr(eng, 'fetch_last_price', lambda pair: 100.0)
    monkeypatch.setattr(eng, 'fetch_funding', lambda *a, **k: funding_result)
    monkeypatch.setattr(eng, '_apply_funding', lambda *a, **k: (True, None))
    monkeypatch.setattr(eng, '_reconcile_closed_funding', lambda s: 0)
    monkeypatch.setattr(eng, 'now', lambda: pd.Timestamp(
        '2026-12-15 00:00:00', tz='UTC').to_pydatetime())


def _events(tmp_path):
    p = tmp_path / 'events.jsonl'
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


class TestCycle:
    def test_tailwind_rejects_headwind_signal_with_event(self, tmp_path,
                                                         monkeypatch):
        entry_ms = FIXED_BOUNDARY
        _cycle_env(tmp_path, monkeypatch, 'funding_tailwind', 'SHORT',
                   _rates((entry_ms - eng.FUNDING_MS, -0.0001)))
        eng.cycle()
        s = eng._load_state()
        assert s['positions'] == []
        ev = [e for e in _events(tmp_path) if e['kind'] == 'filtered']
        assert len(ev) == 1
        assert ev[0]['reason'].startswith('funding headwind')
        assert ev[0]['side'] == 'SHORT'

    def test_tailwind_accepts_tailwind_short(self, tmp_path, monkeypatch):
        entry_ms = FIXED_BOUNDARY
        _cycle_env(tmp_path, monkeypatch, 'funding_tailwind', 'SHORT',
                   _rates((entry_ms - eng.FUNDING_MS, 0.0001)))
        eng.cycle()
        s = eng._load_state()
        assert len(s['positions']) == 1
        assert s['positions'][0]['side'] == 'SHORT'
        assert s['positions'][0]['entry_bar_ms'] == entry_ms

    def test_short_only_rejects_long_even_with_tailwind(self, tmp_path,
                                                        monkeypatch):
        entry_ms = FIXED_BOUNDARY
        _cycle_env(tmp_path, monkeypatch, 'funding_short_only', 'LONG',
                   _rates((entry_ms - eng.FUNDING_MS, -0.0002)))
        eng.cycle()
        s = eng._load_state()
        assert s['positions'] == []
        ev = [e for e in _events(tmp_path) if e['kind'] == 'filtered']
        assert ev and 'short_only' in ev[0]['reason']

    def test_original_enters_without_funding_read(self, tmp_path, monkeypatch):
        _cycle_env(tmp_path, monkeypatch, 'original', 'LONG', ([], 'down'))
        eng.cycle()
        s = eng._load_state()
        assert len(s['positions']) == 1
        assert [e for e in _events(tmp_path) if e['kind'] == 'filtered'] == []

    def test_sizing_and_risk_are_the_same_for_every_variant(self, tmp_path,
                                                            monkeypatch):
        entry_ms = FIXED_BOUNDARY
        for variant, rate in (('original', 0.0001),
                              ('funding_tailwind', 0.0001),
                              ('funding_short_only', 0.0001)):
            d = tmp_path / variant
            d.mkdir()
            _cycle_env(d, monkeypatch, variant, 'SHORT',
                       _rates((entry_ms - eng.FUNDING_MS, rate)))
            eng.cycle()
            s = eng._load_state()
            p = s['positions'][0]
            assert p['risk_dollars'] == pytest.approx(
                eng.START_EQUITY * eng.RISK_PCT / 100.0)
            side_sign = -1 if p['side'] == 'SHORT' else 1
            assert p['target'] == pytest.approx(
                p['entry'] + side_sign * 3.0 * p['risk0'])
            assert p['qty'] == pytest.approx(p['risk_dollars'] / p['risk0'])

    def test_unknown_variant_is_refused(self):
        out = os.popen(
            f'cd {ROOT} && C2_PAPER_VARIANT=typo {sys.executable} -c '
            '"import tools.research_v4.c2_paper_engine" 2>&1').read()
        assert 'unknown C2_PAPER_VARIANT' in out
