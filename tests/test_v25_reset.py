"""V25 research reset tests: data integrity, causality, fixed rules, simulator."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from tools import v25_core as c  # noqa: E402
from tools import v25_run as run  # noqa: E402

EVID = ROOT / 'research/external_tech/evidence/v25'


def test_manifest_prereg_and_evidence_hashes():
    manifest = json.loads((EVID / 'DATA_MANIFEST_V25.json').read_text())
    assert manifest['ok'] is True and not manifest['failures']
    assert manifest['totals']['pairs_ok'] == 12
    assert manifest['totals']['zero_volume_bars'] == 0
    m2 = dict(manifest); recorded = m2.pop('manifest_sha256')
    recomputed = hashlib.sha256(json.dumps(m2, sort_keys=True, default=str).encode()).hexdigest()
    assert recorded == recomputed
    assert set(manifest['pairs']) == set(c.PAIRS)
    prereg = json.loads((EVID / 'prereg/PREREGISTRATION_COMMIT.json').read_text())
    for rel, meta in prereg['files'].items():
        p = ROOT / rel
        assert p.exists(), rel
        assert hashlib.sha256(p.read_bytes()).hexdigest() == meta['sha256'], rel
    assert prereg['validation_data_fetched'] is False
    assert prereg['review_verdict'].startswith('PASS')
    # if raw cache exists (VPS), verify raw file hashes as well
    raw_dir = Path('/home/ubuntu/vizhi-autonomous/public-data/V25')
    if raw_dir.exists():
        for pair, rec in manifest['pairs'].items():
            for kind, meta in rec['files'].items():
                p = raw_dir / Path(meta['path']).name
                assert p.exists(), p
                assert c.sha256_file(p) == meta['sha256']


def test_h3_event_rule_is_causal_and_exact():
    # 32 prior bars; make prior returns nonzero so sigma > 0, then one 10% shock + 5x volume
    n = 45
    ts = [c.START_MS + i * c.HOUR_MS for i in range(n)]
    close = [100.0]
    for i in range(1, n):
        if i == 31:
            close.append(close[-1] * 1.10)
        elif i == 36:
            close.append(close[-1] * 0.90)
        else:
            close.append(close[-1] * (1.002 if i % 2 else 0.999))
    vol = [100.0] * n
    vol[31] = 500.0
    vol[36] = 600.0
    df = pd.DataFrame({'ts': ts, 'open': close, 'high': close, 'low': close,
                       'close': close, 'volume': vol, 'quote_volume': vol})
    ev = run.h3_candidates_df(df)
    shocks = [e for e in ev if e['bar_ts'] in (ts[31], ts[36])]
    assert len(shocks) == 2
    assert all(abs(e['r']) >= 3.0 * e['sigma'] and e['volume'] >= 2.0 * e['med'] for e in shocks)
    # event entry is next bar open, exit four hours later; known only after bar close
    for e in shocks:
        assert e['entry_ms'] == e['bar_ts'] + c.HOUR_MS
        assert e['exit_ms'] == e['bar_ts'] + 5 * c.HOUR_MS
    # future perturbation does not alter earlier events
    df2 = df.copy()
    m = df2['ts'] >= ts[31]
    df2.loc[m, ['open', 'high', 'low', 'close']] *= 7.3
    df2.loc[m, 'quote_volume'] *= 99.0
    ev2 = run.h3_candidates_df(df2)
    before = [(e['bar_ts'], round(e['r'], 12), round(e['sigma'], 12)) for e in ev if e['bar_ts'] < ts[31]]
    before2 = [(e['bar_ts'], round(e['r'], 12), round(e['sigma'], 12)) for e in ev2 if e['bar_ts'] < ts[31]]
    assert before == before2


def test_h2_weekly_ranking_and_fail_closed_boundary():
    # synthetic 1h funding events at every 8h boundary with constant per-pair rates
    start = c.START_MS - 7 * c.DAY_MS
    end = c.START_MS + 102 * 7 * c.DAY_MS
    eff = {}
    for j, pair in enumerate(c.PAIRS):
        t = start
        rows = []
        while t <= end:
            rows.append((t, (j + 1) * 1e-4))
            t += c.EIGHT_H_MS
        eff[pair] = pd.DataFrame({'ts_eff': [x[0] for x in rows],
                                  'rate': [x[1] for x in rows]})
    weeks, missing = run.build_weeks_h2({'O': None}, eff)
    assert not missing and len(weeks) == 102
    w0 = weeks[0]
    assert w0['valid'] is True
    assert w0['longs'] == c.PAIRS[:3]
    assert w0['shorts'] == c.PAIRS[-3:]
    assert abs(sum(w0['weights'].values())) < 1e-15
    assert abs(sum(abs(v) for v in w0['weights'].values()) - 1.0) < 1e-15
    assert all(w0['weights'][p] == pytest.approx(1/6) for p in c.PAIRS[:3])
    assert all(w0['weights'][p] == pytest.approx(-1/6) for p in c.PAIRS[-3:])
    # remove one required boundary in first signal window -> week invalid (fail closed)
    eff2 = {p: d.copy() for p, d in eff.items()}
    drop_t = c.START_MS - 7 * c.DAY_MS + 3 * c.EIGHT_H_MS
    eff2[c.PAIRS[0]] = eff2[c.PAIRS[0]][eff2[c.PAIRS[0]].ts_eff != drop_t].reset_index(drop=True)
    weeks2, missing2 = run.build_weeks_h2({'O': None}, eff2)
    assert missing2 and weeks2[0]['valid'] is False
    # perturb future funding after first decision does not change first-week signal
    eff3 = {p: d.copy() for p, d in eff.items()}
    for p in c.PAIRS:
        eff3[p].loc[eff3[p].ts_eff >= c.START_MS, 'rate'] = 0.5
    weeks3, missing3 = run.build_weeks_h2({'O': None}, eff3)
    assert not missing3
    assert weeks3[1]['weights'] is not None
    assert weeks3[0]['weights'] == w0['weights']


def test_hourly_linear_simulator_exit_boundary_funding_and_fees():
    n = c.N_REAL_BARS + 1
    O = np.full((n, c.N_PAIRS), 100.0)
    C = np.full((n, c.N_PAIRS), 100.0)
    F = np.zeros((n, c.N_PAIRS))
    W = np.zeros((n, c.N_PAIRS))
    j = 0
    O[100, j] = 100.0
    C[100, j] = 101.0
    O[101, j] = 101.0
    C[101, j] = 101.0
    W[100, j] = 1.0 / 12.0
    W[101, j] = 0.0
    F[101, j] = 0.001  # settlement at exit timestamp is included on old weight
    sim = c.simulate(W, O, C, F)
    w = 1.0 / 12.0
    expected = w * (101.0 / 100.0 - 1.0) + (-w * 0.001) - 2.0 * c.FEE_RATE * w
    assert sim['daily_pnl'].sum() == pytest.approx(expected, abs=1e-12)
    assert sim['open_fee'][100, j] == pytest.approx(c.FEE_RATE * w)
    assert sim['close_fee'][101, j] == pytest.approx(c.FEE_RATE * w)
    assert sim['funding_bar'][101, j] == pytest.approx(-w * 0.001)
    assert sim['daily_pnl'].sum() == pytest.approx(sim['bar_pnl'].sum(), abs=1e-12)


def test_statistical_helpers_and_dsr():
    # BH adjustment known ordering
    adj = c.bh_adjust({'a': 0.01, 'b': 0.04, 'c': 0.03})
    assert adj['a'] == pytest.approx(0.03)
    assert adj['c'] == pytest.approx(0.04)
    assert adj['b'] == pytest.approx(0.04)
    # constant positive drift yields tiny one-sided p; negative drift gives p=1
    rng = np.random.default_rng(7)
    pos = 0.001 + 0.002 * rng.standard_normal(715)
    neg = -0.001 + 0.002 * rng.standard_normal(715)
    assert c.p_value_mean_positive(pos, runs=2000, seed=1)['p_one_sided'] < 0.01
    assert c.p_value_mean_positive(neg, runs=2000, seed=1)['p_one_sided'] > 0.99
    s = c.stats_daily(np.zeros(715))
    assert s['sharpe_annual'] == 0.0 and s['total_net_return'] == 0.0


def test_final_result_is_honest_and_complete():
    p = EVID / 'RESULT_V25.json'
    assert p.exists()
    r = json.loads(p.read_text())
    v = json.loads((EVID / 'verification_v25.json').read_text())
    assert v['all_parity'] is True
    assert r['overall_candidate_qualified'] is False
    assert r['stop_new_experiments'] is True
    assert r['data_quality']['ok'] is True
    for hid, h in r['hypotheses'].items():
        assert h['verdict'] == 'REJECT'
        assert h['decision'] == 'REJECTED_AT_DEV'
        assert h['all_gates_passed'] is False
        assert h['failed_gates']
        assert h['gates']['G9_independent_reproduction']['passed'] is True
        assert h['gates']['G10_preregistration_integrity']['passed'] is True
    # H2 must have failed risk/multiplicity even though economic gates passed
    h2 = r['hypotheses']['V25-H2-XS-FUNDING-CARRY']
    assert h2['gates']['G2_net_return']['passed'] is True
    assert h2['gates']['G7_benchmarks_risk']['passed'] is False
    assert h2['gates']['G8_multiple_testing']['passed'] is False
