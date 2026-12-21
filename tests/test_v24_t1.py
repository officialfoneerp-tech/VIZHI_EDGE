"""Tests for V24-T1 fixed experiment (C2/VOL causal BTC regime/side guard).

Research-only tests.  They verify the pre-registered guard, causal BTC join,
P23 regime definitions, fail-closed funding coverage, synthetic future-return
IC ~ 0, multi-timestamp truncation parity and trade-for-trade baseline parity
against the frozen reference implementations on the fresh T1 data.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import v24_t1_common as vc  # noqa: E402
from tools import v24_t1_replay as vr  # noqa: E402
from tools import v24_t1 as vt  # noqa: E402

HAS_FRESH = vc.FRESH.exists() and vc.fresh_path(vc.PAIRS[0], '1h').exists()


def _fake_btc():
    return pd.DataFrame({
        'ts': [0, vc.TF4_MS, 2 * vc.TF4_MS, 3 * vc.TF4_MS],
        'trend': ['bull', 'bull', 'bear', 'range'],
        'reversal': ['stable', 'reversal_up', 'reversal_down', 'stable'],
        'vol_bucket': ['mid', 'high', 'low', 'mid'],
        'vol_rank': [0.5, 0.8, 0.1, 0.4],
        'ret_7d': [0.0, 0.1, -0.1, 0.0],
        'ret_30d': [0.0, 0.2, -0.2, 0.0],
    })


def test_guard_rejects_short_in_bull_or_reversal_up_and_fail_closed():
    btc = _fake_btc()
    # decision 8h sees ts=4h (bull/reversal_up) -> SHORT rejected, LONG allowed
    dec = 2 * vc.TF4_MS
    allowed, why, row = vc.guard_decision(btc, -1, dec)
    assert allowed is False and 'bull' in why and int(row['ts']) == vc.TF4_MS
    allowed_long, why_long, _ = vc.guard_decision(btc, 1, dec)
    assert allowed_long is True and why_long is None
    # decision 16h sees ts=8h (bear/reversal_down) -> SHORT allowed
    allowed, _, row = vc.guard_decision(btc, -1, 3 * vc.TF4_MS)
    assert allowed is True and str(row['trend']) == 'bear'
    # decision 16h sees ts=12h (range/stable) -> SHORT allowed too
    allowed, _, row = vc.guard_decision(btc, -1, 4 * vc.TF4_MS)
    assert allowed is True and str(row['trend']) == 'range'
    # missing context (before first close) -> SHORT fails closed, LONG allowed
    allowed, why, row = vc.guard_decision(btc, -1, vc.TF4_MS - 1)
    assert allowed is False and why == 'missing_btc_context' and row is None
    assert vc.guard_decision(btc, 1, vc.TF4_MS - 1)[0] is True
    # undefined / insufficient history -> SHORT fails closed
    undef = pd.DataFrame({'ts': [0], 'trend': ['unknown'],
                          'reversal': ['unknown'], 'vol_bucket': ['unknown'],
                          'vol_rank': [np.nan], 'ret_7d': [np.nan],
                          'ret_30d': [np.nan]})
    allowed, why, _ = vc.guard_decision(undef, -1, vc.TF4_MS)
    assert allowed is False and 'undefined' in why
    assert vc.guard_decision(undef, 1, vc.TF4_MS)[0] is True


def test_btc_join_uses_closed_bars_only():
    fake = pd.DataFrame({'ts': [0, vc.TF4_MS, 2 * vc.TF4_MS],
                         'trend': ['bull', 'bear', 'range'],
                         'reversal': ['stable', 'reversal_down', 'stable']})
    # bar ts=0 closes at 4h and is usable at exactly 4h
    b = vc.row_at_closed(fake, vc.TF4_MS)
    assert b is not None and int(b['ts']) == 0
    # one ms before close, ts=0 is not usable (no future data)
    assert vc.row_at_closed(fake, vc.TF4_MS - 1) is None
    # at 8h the 4h bar (closing at 8h) is the latest usable, never the 8h bar
    b = vc.row_at_closed(fake, 2 * vc.TF4_MS)
    assert b is not None and int(b['ts']) == vc.TF4_MS
    # exact strictness: bar with ts+4h > decision must never be returned
    for decision in (0, 1, vc.TF4_MS - 1, vc.TF4_MS, vc.TF4_MS + 1,
                     2 * vc.TF4_MS, 2 * vc.TF4_MS + 1):
        r = vc.row_at_closed(fake, decision)
        if r is not None:
            assert int(r['ts']) + vc.TF4_MS <= decision


def test_truncation_check_btc_join_boundary_actual():
    if not HAS_FRESH:
        pytest.skip('fresh data not mounted')
    btc_raw = vc.load_raw_4h(vc.CONTEXT_PAIR)
    btc_ctx = vc.build_btc_context(btc_raw)
    chk = vt.btc_join_check(btc_ctx)
    assert chk['ok'] is True and chk['boundary_ok'] is True


def test_p23_regime_definitions_and_reversal_subset():
    if not HAS_FRESH:
        pytest.skip('fresh data not mounted')
    btc_ctx = vc.build_btc_context(vc.load_raw_4h(vc.CONTEXT_PAIR))
    assert set(btc_ctx['trend']).issubset({'bull', 'bear', 'range', 'unknown'})
    assert set(btc_ctx['reversal']).issubset(
        {'reversal_up', 'reversal_down', 'stable', 'other', 'unknown'})
    assert set(btc_ctx['vol_bucket']).issubset(
        {'high', 'mid', 'low', 'unknown'})
    # reversal_up is a subset of btc_trend == bull under the P23 definition
    up = btc_ctx[btc_ctx['reversal'] == 'reversal_up']
    assert len(up) > 0
    assert (up['trend'] == 'bull').all()
    down = btc_ctx[btc_ctx['reversal'] == 'reversal_down']
    assert len(down) > 0 and (down['trend'] == 'bear').all()
    # high/mid/low boundaries on the trailing 200-bar percentile rank
    valid = btc_ctx[np.isfinite(btc_ctx['vol_rank'])]
    assert (valid.loc[valid['vol_bucket'] == 'high', 'vol_rank'] >= 0.70).all()
    assert (valid.loc[valid['vol_bucket'] == 'low', 'vol_rank'] <= 0.30).all()


def test_synthetic_future_return_ic_is_zero():
    chk = vc.synthetic_causality_check(vc.SEED)
    assert chk['ok'] is True
    assert abs(chk['contemporaneous_feature_ic_vs_future']) < 0.10
    assert abs(chk['causal_ema_feature_ic_vs_future']) < 0.10


def test_funding_complete_fail_closed_and_dynamic_events():
    h = vc.FUNDING_MS
    rows = [(h, 0.0001), (2 * h, 0.0001), (3 * h, 0.0001)]
    f = vc.FundingData(rows)
    assert f.complete(h, 3 * h) is True
    assert f.complete(h + 1, 3 * h) is True
    # missing interior 8h settlement fails closed
    f_missing = vc.FundingData([(h, 0.0001), (3 * h, 0.0001)])
    assert f_missing.complete(h, 3 * h) is False
    # dynamic 4h/1h extra settlements are preserved and do not break coverage
    f_dyn = vc.FundingData([(h, 0.0001), (h + h // 2, 0.0002),
                            (2 * h, 0.0001), (3 * h, 0.0001)])
    assert f_dyn.complete(h, 3 * h) is True
    assert f_dyn.last_rate(h + h // 2) == 0.0002
    assert f_dyn.last_rate(h + h // 2 - 1) == 0.0001
    # a hold starting before the first known settlement or past the last fails
    assert f.complete(0, 3 * h) is False
    assert f.complete(h, 4 * h) is False


def test_cost_stress_and_drawdown_metrics():
    rows = [
        {'pair': 'X', 'entry_ms': 1, 'r': 1.0, 'fee_r': 0.05},
        {'pair': 'X', 'entry_ms': 2, 'r': -0.5, 'fee_r': 0.05},
        {'pair': 'X', 'entry_ms': 3, 'r': -0.5, 'fee_r': 0.05},
        {'pair': 'X', 'entry_ms': 4, 'r': 2.0, 'fee_r': 0.05},
    ]
    s1 = vc.trade_stats(rows)
    assert s1['n'] == 4
    assert abs(s1['expectancy_r'] - 0.5) < 1e-12
    assert abs(s1['max_drawdown_r'] - 1.0) < 1e-12
    assert s1['max_losing_streak'] == 2
    assert abs(s1['profit_factor'] - 3.0) < 1e-12
    s2 = vc.trade_stats(vc.stressed_rows(rows, 2))
    assert abs(s2['expectancy_r'] - (0.5 - 0.05)) < 1e-12
    s3 = vc.trade_stats(vc.stressed_rows(rows, 3))
    assert abs(s3['expectancy_r'] - (0.5 - 0.10)) < 1e-12


@pytest.mark.skipif(not HAS_FRESH, reason='fresh data not mounted')
def test_truncation_parity_multiple_cuts_on_fresh_pair():
    ctx = {
        'raw1': {vc.PAIRS[0]: vc.load_raw_1h(vc.PAIRS[0])},
        'raw4': {vc.PAIRS[0]: vc.load_raw_4h(vc.PAIRS[0])},
        'btc_raw4': vc.load_raw_4h(vc.CONTEXT_PAIR),
        'funding': {vc.PAIRS[0]: vc.FundingData(
            vc.load_funding_rows(vc.PAIRS[0]))},
    }
    chk = vt.truncation_parity_check(
        ctx, pair=vc.PAIRS[0], cut_indices=[3300, 4300])
    assert chk['ok'] is True, chk
    assert len(chk['cuts']) == 2


@pytest.mark.skipif(not HAS_FRESH, reason='fresh data not mounted')
def test_baseline_parity_trade_for_trade_one_pair():
    pair = vc.PAIRS[0]
    raw1 = vc.load_raw_1h(pair)
    raw4 = vc.load_raw_4h(pair)
    funding = vc.FundingData(vc.load_funding_rows(pair))
    c2 = vc.build_c2_frame(raw1)
    vol = vc.build_vol_frame(raw1)
    pctx = vc.build_pair_context(raw4)
    btc_ctx = vc.build_btc_context(vc.load_raw_4h(vc.CONTEXT_PAIR))
    ours_c2 = vr.replay_c2_pair(pair, c2, funding, 'funding_tailwind',
                                btc_ctx=btc_ctx, guard=False, pair_ctx=pctx)
    ref_c2 = vr.filter_reference_for_cutoff(
        vr.reference_c2_via_frozen(pair, (raw1, c2, funding.rows),
                                   'funding_tailwind'), funding)
    chk = vr.parity_compare(ours_c2, ref_c2, 'c2')
    assert chk['ok'] is True, chk
    assert chk['matched'] > 0
    ours_vol = vr.replay_vol_pair(pair, vol, funding, btc_ctx=btc_ctx,
                                  guard=False, pair_ctx=pctx)
    ref_vol = vr.filter_reference_for_cutoff(
        vr.reference_vol_via_frozen(pair, vol, funding), funding)
    chk_vol = vr.parity_compare(ours_vol, ref_vol, 'vol')
    assert chk_vol['ok'] is True, chk_vol
    assert chk_vol['matched'] > 0


@pytest.mark.skipif(not HAS_FRESH, reason='fresh data not mounted')
def test_manifest_prereg_and_quality_gate_one_pair():
    meta = vc.verify_manifest_and_prereg()
    assert meta['pre_registration_sha256'] == \
        '138cc1c8f0d050c5f72ade6dc342ef185abec4e8827ccc07b5d6ee699257d4f7'
    assert meta['fresh_manifest_sha256'] == \
        'ac2c25a5d787c34c059f021d51a940f6697f46bf95bd3b433597dd42b0a6babd'
    quality = vc.validate_fresh_data()
    assert quality['ok'] is True
    assert all(p['ok'] for p in quality['pairs'].values())
    assert quality['context']['ok'] is True
