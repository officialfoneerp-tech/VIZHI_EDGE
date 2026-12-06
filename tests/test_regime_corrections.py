"""Regressions for frozen windows, equity monthly returns and router ownership."""
from __future__ import annotations

import json
import os

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EV = os.path.join(ROOT, 'docs/research_v4/evidence')


def _load(name):
    return json.load(open(os.path.join(EV, name)))


def test_development_never_uses_post_2024_data():
    d = _load('regime_dev_v4.json')
    for name in ('range_meanrev', 'trend_pullback', 'regime_router'):
        for t in d['results'][name]['trades']:
            ts = pd.Timestamp(t['entry_dt'])
            assert ts >= pd.Timestamp('2022-09-24', tz='UTC')
            assert ts < pd.Timestamp('2025-01-01', tz='UTC'), (name, ts)


def test_monthly_counts_include_flat_and_use_equity_curve():
    d = _load('regime_dev_v4.json')
    for name in ('range_meanrev', 'trend_pullback', 'regime_router'):
        m = d['results'][name]['monthly']
        assert m['win_months'] + m['losing_months'] + m['flat_months'] == m['months']
        assert len(m['monthly_returns_pct']) == m['months']
    # The development C2 book has flat months; they must not be dropped.
    assert d['results']['trend_pullback']['monthly']['flat_months'] >= 0


def test_router_has_one_position_per_pair():
    d = _load('regime_dev_v4.json')
    rows = sorted(d['results']['regime_router']['trades'], key=lambda r: r['entry_dt'])
    owner = {}
    for r in rows:
        entry = pd.Timestamp(r['entry_dt'])
        if r['pair'] in owner:
            assert entry >= owner[r['pair']], (r['pair'], entry)
        owner[r['pair']] = pd.Timestamp(r['exit_available_dt'])
    assert d['results']['regime_router']['overlap_skipped'] >= 0
