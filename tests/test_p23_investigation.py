"""P23-REGIME investigation tests: data manifest, causality, metrics, parity,
statistics and publication evidence."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tools'))
from tools import p23_common as pc  # noqa: E402
from tools import statistical_validation as sv  # noqa: E402

EVID = ROOT / 'research/external_tech/evidence/p23'
TRADES = EVID / 'trades'


def test_p23_data_manifest_pass_and_hashes():
    m = json.loads((EVID / 'data_manifest.json').read_text())
    assert m['ok'] is True and not m['failures']
    t = m['totals']
    assert t['pairs'] == 20 and t['pairs_ok'] == 20
    assert t['funding_ok'] == 20 and t['boundary_fetched'] == 20
    assert t['rows'] == 1063442 and t['funding_rows'] == 133082
    for k in ('missing_bars', 'duplicates', 'misaligned', 'ohlc_violations',
              'nan_rows', 'nonpositive_prices'):
        assert t[k] == 0, k
    assert m['pre_registration_commit'].startswith('2665185')
    # every pair has source and unified sha256
    for pair, rec in m['pairs'].items():
        assert rec['ok'] is True
        assert len(rec['unified']['candles']['sha256']) == 64
        assert len(rec['unified']['funding']['sha256']) == 64
        assert len(rec['sources']['boundary_2024_12_14']['raw_sha256']) == 64


def test_closed_bar_context_never_uses_future_bar():
    frame = pd.DataFrame({
        'ts': [0, pc.TF4_MS, 2 * pc.TF4_MS],
        'label': ['bar0', 'bar1', 'bar2'],
    })
    # At ts=TF4_MS the bar opening at TF4_MS has not closed yet; latest closed
    # bar is bar0 (which closed at TF4_MS).
    assert pc._at_closed_bar(frame, pc.TF4_MS)['label'] == 'bar0'
    assert pc._at_closed_bar(frame, pc.TF4_MS - 1) is None
    assert pc._at_closed_bar(frame, 2 * pc.TF4_MS)['label'] == 'bar1'
    assert pc._at_closed_bar(frame, 2 * pc.TF4_MS - 1)['label'] == 'bar0'
    # perturbing a future bar does not affect an earlier decision context
    before = pc._at_closed_bar(frame, pc.TF4_MS)['label']
    frame2 = frame.copy()
    frame2.loc[frame2.ts == 2 * pc.TF4_MS, 'label'] = 'future_changed'
    after = pc._at_closed_bar(frame2, pc.TF4_MS)['label']
    assert before == after == 'bar0'


def test_all_evidence_trade_context_is_causal():
    checked = 0
    for p in sorted(TRADES.glob('trades_*.csv.gz')):
        d = pd.read_csv(p)
        if 'ctx_bar_ts' not in d.columns or 'entry_ms' not in d.columns:
            continue
        sub = d[d['ctx_bar_ts'].notna()]
        if not len(sub):
            continue
        ts = pd.to_numeric(sub['ctx_bar_ts'], errors='coerce')
        ent = pd.to_numeric(sub['entry_ms'], errors='coerce')
        assert (ts + pc.TF4_MS <= ent).all(), p.name
        checked += len(sub)
    assert checked > 1000


def test_excursions_mfe_mae_and_giveback_synthetic():
    bars = pd.DataFrame({
        'ts': [0, 3_600_000],
        'high': [110.0, 106.0], 'low': [95.0, 98.0],
        'close': [105.0, 101.0],
    })
    long = pc.excursions_bars(bars, 3_600_000, 0, 7_200_000, 'LONG', 100.0, 10.0)
    assert long['mfe_r'] == pytest.approx(1.0)
    assert long['mae_r'] == pytest.approx(-0.5)
    assert long['time_to_mfe_bars'] == 0
    short = pc.excursions_bars(bars, 3_600_000, 0, 7_200_000, 'SHORT', 100.0, 10.0)
    assert short['mfe_r'] == pytest.approx(0.5)
    assert short['mae_r'] == pytest.approx(-1.0)
    # empty window is explicit zero, not fabricated
    empty = pc.excursions_bars(bars, 3_600_000, 10_000_000, 20_000_000, 'LONG', 100.0, 10.0)
    assert empty['mfe_r'] == 0.0 and empty['mae_r'] == 0.0
    r = np.array([1.0, -1.0, 2.0, -0.5, 0.25])
    st = pc.stats_summary(r)
    assert st['n'] == 5 and st['expectancy_r'] == pytest.approx(0.35)
    assert st['profit_factor'] == pytest.approx(3.25 / 1.5, rel=1e-3)


def test_parity_gates_pass_and_full_history_diagnostic_documented():
    pv = json.loads((EVID / 'parity_vol.json').read_text())
    assert pv['ok'] is True and pv['matched'] == 357 and pv['value_diffs'] == 0
    pc2 = json.loads((EVID / 'parity_c2.json').read_text())
    for prefix, expected in (('loop_v4_baseline', 850),
                             ('loop_v4_funding_tailwind', 321),
                             ('loop_v4_funding_short_only', 290),
                             ('shipped_simulator', 850)):
        keys = [k for k in pc2 if k.startswith(prefix)]
        assert len(keys) == 8, prefix
        assert all(pc2[k]['ok'] is True for k in keys), prefix
        assert sum(pc2[k]['committed_n'] for k in keys) == expected
    # unified full-history comparison is explicitly diagnostic (not a loop
    # parity failure, see addendum 04)
    assert pc2['unified_c2_baseline']['matched'] >= 848


def test_stream_invariants_and_staging_excluded():
    expected = {
        'c2_baseline': 5902, 'c2_funding_tailwind': 2392,
        'c2_funding_short_only': 2012, 'vol_funding_tailwind': 1324,
        'vol_unfiltered': 3352, 'adaptive_committed': 318,
        'gold_oil_actual': 81, 'gold_oil_actual_estimated_funding': 13,
        'gold_oil_paxg': 47, 'legacy_supply_demand': 329,
        'legacy_supply_demand_v2': 143, 'legacy_supply_demand_unified': 144,
        'forward_mainnet': 37,
    }
    for name, n in expected.items():
        d = pd.read_csv(TRADES / f'trades_{name}.csv.gz')
        assert len(d) == n, name
        assert set(d['side']).issubset({'LONG', 'SHORT'}), name
        assert d['r'].notna().all(), name
        assert (pd.to_numeric(d['entry_ms']) <= pd.to_numeric(d['exit_ms'])).all(), name
        assert not d['book'].fillna('').str.contains('staging').any(), name
    fw = pd.read_csv(TRADES / 'trades_forward_mainnet.csv.gz')
    assert len(fw) == 37 and set(fw['side']) == {'SHORT'}
    assert (pd.to_numeric(fw['ctx_bar_ts']) + pc.TF4_MS <= pd.to_numeric(fw['entry_ms'])).all()
    ops = json.loads((EVID / 'staging_ops_only.json').read_text())
    assert 'D-V22-03' in ops['policy']
    assert all(b.get('strategy_evidence') is False for b in ops['books'])


def test_statistics_fixed_families_and_multiple_testing():
    st = json.loads((EVID / 'statistics.json').read_text())
    assert len(st['primary_family']) == 16
    assert st['primary_family_summary']['tests'] == 16
    assert st['primary_family_summary']['k_rejected'] == 5
    assert st['primary_family_summary']['q'] == 0.10
    assert len(st['secondary_bucket_family']) == 32
    assert st['secondary_bucket_family_summary']['k_rejected'] == 8
    assert len(st['side_family']) == 4
    # BH-adjusted p >= raw p and within [0, 1]
    for v in st['primary_family'].values():
        assert 0.0 <= v['p_value'] <= 1.0
        assert v['p_adj_bh'] >= v['p_value'] - 1e-12
        assert 0.0 <= v['p_adj_bh'] <= 1.0
    # deterministic regeneration of one permutation test
    a = pc.permutation_anova_p([1, 2, 3, -1, -2, -3, 0.5, -0.5],
                               ['a', 'a', 'a', 'b', 'b', 'b', 'a', 'b'],
                               n_perm=100, seed=20261221)
    b = pc.permutation_anova_p([1, 2, 3, -1, -2, -3, 0.5, -0.5],
                               ['a', 'a', 'a', 'b', 'b', 'b', 'a', 'b'],
                               n_perm=100, seed=20261221)
    assert a == b and 0.0 < a['p_value'] <= 1.0


def test_publication_docs_and_research_register_exist():
    for name in ('P23_FINAL_REPORT.md', 'EXTERNAL_RESEARCH_P23.md',
                 'COMPARISON_MATRIX_P23.md', 'CONFIRMED_WEAKNESSES_VS_UNCERTAINTY.md',
                 'P23_CORRECTION_PLAN.md', 'DATA_MANIFEST_P23.md'):
        assert (EVID / name).is_file() and (EVID / name).stat().st_size > 500
    reg = (EVID / 'EXTERNAL_RESEARCH_P23.md').read_text()
    for rid in ('R33', 'R34', 'R44', 'R56', 'R61', 'R64', 'R65'):
        assert f'| {rid} |' in reg
    plan = (EVID / 'P23_CORRECTION_PLAN.md').read_text()
    assert 'NOT IMPLEMENTED' in plan and 'owner approval' in plan.lower()
    assert (EVID / 'oss_metadata_p23.json').is_file()
