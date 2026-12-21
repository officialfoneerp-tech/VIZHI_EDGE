#!/usr/bin/env python3
"""V24-T2 causality unit checks (pre-registration §2.3 i-vi).

These are deterministic, synthetic and fast. They are imported by both the
evidence run (gate `baseline_parity`) and tests/test_v24_t2.py. No data file
is read.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT), str(ROOT / 'tools'), '/home/ubuntu/edge-research-v4',
           '/home/ubuntu/edge-research-v4/tools'):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools import v24_t2_data as d24  # noqa: E402
from tools import v24_t2_engine as e24  # noqa: E402

TF_MS = d24.TF4_MS
FUNDING_MS = d24.FUNDING_MS


def _base_ts() -> int:
    return int(np.ceil(1_600_000_000_000 / FUNDING_MS) * FUNDING_MS)


def _flat_funding(start_ms, n_events, rate=0.0001):
    return [(int(start_ms) + k * FUNDING_MS, float(rate)) for k in range(n_events)]


def check_median_excludes_current() -> dict:
    """(iii) the median reference excludes the current settlement."""
    start = _base_ts()
    n = 200
    rates = [0.0001 * (k % 7) + 1e-5 for k in range(n)]
    frows = [(start + k * FUNDING_MS, rates[k]) for k in range(n)]
    gate = e24.Gate(e24.CANDIDATE_GATE, frows)
    D = start + 150 * FUNDING_MS
    admit, meta = gate.decide(-1, D)
    expected_median = float(np.median(rates[60:150]))
    idx = int(np.searchsorted(gate.ts, D, side='left'))
    slice_ok = bool(idx == 150 and np.allclose(gate.rates[idx - 90:idx],
                                               rates[60:150]))
    # perturbing the current settlement must not change the median
    frows2 = list(frows)
    frows2[150] = (frows2[150][0], 9.0)
    gate2 = e24.Gate(e24.CANDIDATE_GATE, frows2)
    _, meta2 = gate2.decide(-1, D)
    ok = (meta['k_star'] == 150
          and abs(meta['median'] - expected_median) < 1e-15
          and abs(meta2['median'] - meta['median']) < 1e-15
          and meta2['dev'] != meta['dev']
          and slice_ok)
    return {'ok': bool(ok), 'k_star': meta['k_star'],
            'median': meta['median'], 'expected_median': expected_median,
            'median_unchanged_after_perturbing_current':
                abs(meta2['median'] - meta['median']) < 1e-15,
            'searchsorted_left_slice_ok': slice_ok}


def check_synthetic_decisions() -> dict:
    """(iv) pre-specified synthetic funding decisions."""
    start = _base_ts()
    out = {}
    # constant rates -> dev = 0 -> reject both sides (fail-closed tie)
    frows = _flat_funding(start, 140, 0.0001)
    gate = e24.Gate(e24.CANDIDATE_GATE, frows)
    D = start + 120 * FUNDING_MS
    c = gate.new_counters()
    short_const, m1 = gate.decide(-1, D, c)
    long_const, m2 = gate.decide(1, D, c)
    out['constant_dev_zero_reject_both'] = bool(
        (not short_const) and (not long_const)
        and m1['dev'] == 0.0 and m2['dev'] == 0.0)
    # [..., 1, 1, 2] bp -> SHORT admitted, LONG rejected
    rates = [1.0] * 96
    rates[93] = 1.0
    rates[94] = 1.0
    rates[95] = 2.0
    frows = [(start + k * FUNDING_MS, rates[k]) for k in range(len(rates))]
    gate = e24.Gate(e24.CANDIDATE_GATE, frows)
    D95 = start + 95 * FUNDING_MS
    c = gate.new_counters()
    short_up, m3 = gate.decide(-1, D95, c)
    long_up, m4 = gate.decide(1, D95, c)
    out['seq_1_1_2_short_admitted_long_rejected'] = bool(
        short_up and (not long_up) and m3['dev'] > 0 and m4['dev'] > 0
        and abs(m3['dev'] - 1.0) < 1e-15 and abs(m3['median'] - 1.0) < 1e-15)
    # mirror sequence -> LONG admitted, SHORT rejected
    rates2 = list(rates)
    rates2[95] = 0.0
    frows2 = [(start + k * FUNDING_MS, rates2[k]) for k in range(len(rates2))]
    gate2 = e24.Gate(e24.CANDIDATE_GATE, frows2)
    short_dn, m5 = gate2.decide(-1, D95, c)
    long_dn, m6 = gate2.decide(1, D95, c)
    out['mirror_sequence_long_admitted_short_rejected'] = bool(
        long_dn and (not short_dn) and m5['dev'] < 0 and m6['dev'] < 0)
    # k* < 90 -> both rejected (fail-closed warm-up)
    frows3 = _flat_funding(start, 50, 0.0001)
    frows3[45] = (frows3[45][0], 0.0002)
    gate3 = e24.Gate(e24.CANDIDATE_GATE, frows3)
    Dk = start + 45 * FUNDING_MS
    c3 = gate3.new_counters()
    r_s, _ = gate3.decide(-1, Dk, c3)
    r_l, _ = gate3.decide(1, Dk, c3)
    out['k_star_lt_90_reject_both'] = bool(
        (not r_s) and (not r_l)
        and c3['warmup_insufficient_funding_history'] == 2)
    # no settled funding at/before D -> reject + counted
    Dnone = start - 1
    c4 = gate3.new_counters()
    r0, _ = gate3.decide(1, Dnone, c4)
    out['missing_funding_reject_counted'] = bool(
        (not r0) and c4['missing_funding_decisions'] == 1)
    out['ok'] = bool(all(out.values()))
    return out


def _synthetic_raw_1h(n_bars=1200, seed=1234):
    rng = np.random.default_rng(seed)
    start = _base_ts()
    ts = start + np.arange(n_bars, dtype='int64') * d24.HOUR_MS
    ret = rng.normal(0.0, 0.004, n_bars)
    close = 100.0 * np.exp(np.cumsum(ret))
    open_ = np.concatenate([[100.0], close[:-1]])
    high = np.maximum(open_, close) * (1.0 + np.abs(rng.normal(0, 0.002, n_bars)))
    low = np.minimum(open_, close) * (1.0 - np.abs(rng.normal(0, 0.002, n_bars)))
    vol = rng.uniform(1000.0, 5000.0, n_bars)
    return pd.DataFrame({'ts': ts, 'open': open_, 'high': high, 'low': low,
                         'close': close, 'volume': vol})


def check_bar_perturbation_invariance() -> dict:
    """(i) perturbing bars with open time > D_i leaves decision at i intact."""
    raw = _synthetic_raw_1h()
    start = _base_ts()
    frows = [(start + k * FUNDING_MS, 0.0001 * ((k * 7) % 9 - 4))
             for k in range(400)]
    out = {}
    for arm in ('c2', 'vol'):
        if arm == 'c2':
            _raw, d, _f = d24.build_c2_state(raw, frows)
        else:
            d, _fund = d24.build_vol_state(raw, frows)
        gate = e24.Gate(e24.CANDIDATE_GATE, frows)
        # pick the first bar with an actual signal so the gate is exercised
        i = None
        for k in range(210, len(d) - 1):
            dec0 = e24.decision_at_bar(arm, d, k, gate)
            if dec0['signal'] is not None:
                i = k
                break
        if i is None:
            out[f'{arm}_identical'] = False
            out[f'{arm}_signal'] = None
            out[f'{arm}_note'] = 'synthetic series produced no signal'
            continue
        dec_before = e24.decision_at_bar(arm, d, i, gate)
        D_i = int(d['ts'].iloc[i]) + TF_MS
        # perturb every 1h bar with open time strictly > D_i
        rng = np.random.default_rng(99)
        raw2 = raw.copy()
        mask = raw2['ts'].to_numpy() > D_i
        factor = 1.0 + rng.uniform(-0.08, 0.08, int(mask.sum()))
        for col in ('open', 'high', 'low', 'close'):
            raw2.loc[mask, col] = raw2.loc[mask, col].to_numpy() * factor
        raw2.loc[mask, 'volume'] = (raw2.loc[mask, 'volume'].to_numpy()
                                    * rng.uniform(0.5, 1.5, int(mask.sum())))
        if arm == 'c2':
            _raw2, d2, _f2 = d24.build_c2_state(raw2, frows)
        else:
            d2, _fund2 = d24.build_vol_state(raw2, frows)
        gate2 = e24.Gate(e24.CANDIDATE_GATE, frows)
        dec_after = e24.decision_at_bar(arm, d2, i, gate2)
        same = (dec_before == dec_after and dec_before['gate_admits'] is not None)
        out[f'{arm}_identical'] = bool(same)
        out[f'{arm}_bar_index'] = int(i)
        out[f'{arm}_signal'] = dec_before['signal']
        out[f'{arm}_gate_admits'] = dec_before['gate_admits']
        out[f'{arm}_gate_meta'] = dec_before['gate_meta']
    out['ok'] = bool(out.get('c2_identical') and out.get('vol_identical'))
    return out


def check_funding_perturbation_invariance() -> dict:
    """(ii) perturbing settlements with ts > D_i leaves gate decision intact."""
    start = _base_ts()
    n = 200
    rates = [0.0001 * ((k * 13) % 11 - 5) for k in range(n)]
    frows = [(start + k * FUNDING_MS, rates[k]) for k in range(n)]
    D = start + 150 * FUNDING_MS
    gate = e24.Gate(e24.CANDIDATE_GATE, frows)
    a1, m1 = gate.decide(-1, D)
    a2, m2 = gate.decide(1, D)
    frows2 = [(ts, (rate * 3.7 + 0.01) if ts > D else rate)
              for ts, rate in frows]
    gate2 = e24.Gate(e24.CANDIDATE_GATE, frows2)
    b1, n1 = gate2.decide(-1, D)
    b2, n2 = gate2.decide(1, D)
    ok = (a1 == b1 and a2 == b2 and m1 == n1 and m2 == n2)
    return {'ok': bool(ok), 'short_admit': a1, 'long_admit': a2,
            'meta_equal': bool(m1 == n1 and m2 == n2)}


def check_future_return_ic_zero() -> dict:
    """(v) synthetic contemporaneous signal: future-return IC ~ 0."""
    start = _base_ts()
    rng = np.random.default_rng(20261221)
    n = 600
    # independent funding path and price path
    rates = rng.normal(0.0001, 0.0003, n)
    frows = [(start + k * FUNDING_MS, float(rates[k])) for k in range(n)]
    px = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.01, n)))
    ks, devs, fwds = [], [], []
    for k in range(100, n - 2):
        D = start + k * FUNDING_MS
        gate = e24.Gate(e24.CANDIDATE_GATE, frows[:k + 1])
        _, meta = gate.decide(-1, D)
        # forward return over the next funding interval after the decision
        fwd = px[k + 2] / px[k + 1] - 1.0
        ks.append(k)
        devs.append(meta['dev'])
        fwds.append(fwd)
    devs = np.asarray(devs)
    fwds = np.asarray(fwds)
    ic = float(np.corrcoef(devs, fwds)[0, 1])
    gate_ind = np.asarray([1.0 if (-1.0 * d) > 0 else 0.0 for d in devs])
    ic_gate = float(np.corrcoef(gate_ind, fwds)[0, 1])
    ok = abs(ic) < 0.12 and abs(ic_gate) < 0.12
    return {'ok': bool(ok), 'n': len(devs), 'ic_dev_future_return': ic,
            'ic_gate_indicator_future_return': ic_gate}


def _synthetic_c2_frame(n=320, seed=7):
    start = _base_ts()
    ts = start + np.arange(n, dtype='int64') * TF_MS
    close = 100.0 + np.arange(n, dtype=float) * 0.5
    o = close - 0.25
    h = close + 0.25
    l = close - 0.25
    d = pd.DataFrame({'ts': ts, 'dt': pd.to_datetime(ts, unit='ms', utc=True),
                      'o': o, 'h': h, 'l': l, 'c': close,
                      'v': np.full(n, 1000.0)})
    d['atr'] = 1.0
    d['ema20'] = close
    d['ema50'] = close - 1.0
    d['ema200'] = close - 5.0
    d['rsi'] = 50.0
    d['adx'] = 30.0
    d['dc20h'] = close + 1000.0
    d['dc20l'] = 0.0
    d['vol_ratio'] = 1.0
    d['sma20'] = close
    d['std20'] = 1.0
    return d


def _synthetic_vol_frame(n=320):
    start = _base_ts()
    ts = start + np.arange(n, dtype='int64') * TF_MS
    d = pd.DataFrame({'ts': ts,
                      'open': np.full(n, 100.0),
                      'high': np.full(n, 102.0),
                      'low': np.full(n, 99.0),
                      'close': np.full(n, 101.0),
                      'atr': np.full(n, 1.0),
                      'ema200': np.full(n, 50.0)})
    rank = np.where(np.arange(n) % 2 == 0, 0.5, 0.8)
    d['atr_pct_rank'] = rank
    return d


def check_next_open_entry_timestamp() -> dict:
    """(vi) next-open entry timestamp equals ts_i + 4h for every trade."""
    start = _base_ts()
    frows = _flat_funding(start, 400, 0.0001)
    gate = e24.Gate('unfiltered', frows)
    d_c2 = _synthetic_c2_frame()
    c2_rows = e24.replay_c2('SYN/USDT:USDT', d_c2, frows, gate,
                            'syn_c2', gate.new_counters())
    d_vol = _synthetic_vol_frame()
    fund = {'rows': frows, 'ts': np.array([x[0] for x in frows]),
            'z': np.full(len(frows), np.nan)}
    vol_rows = e24.replay_vol('SYN/USDT:USDT', d_vol, fund, frows, gate,
                              'syn_vol', gate.new_counters())
    c2_ok = bool(c2_rows) and all(
        int(t['entry_ms']) == int(t['signal_bar_ts']) + TF_MS for t in c2_rows)
    vol_ok = bool(vol_rows) and all(
        int(t['entry_ms']) == int(t['signal_bar_ts']) + TF_MS for t in vol_rows)
    return {'ok': bool(c2_ok and vol_ok),
            'c2_n': len(c2_rows), 'vol_n': len(vol_rows),
            'c2_all_next_open': c2_ok, 'vol_all_next_open': vol_ok}


def run_causality_checks() -> dict:
    checks = {
        'i_bar_perturbation_invariance': check_bar_perturbation_invariance(),
        'ii_funding_perturbation_invariance':
            check_funding_perturbation_invariance(),
        'iii_median_excludes_current': check_median_excludes_current(),
        'iv_synthetic_decisions': check_synthetic_decisions(),
        'v_future_return_ic_zero': check_future_return_ic_zero(),
        'vi_next_open_entry_timestamp': check_next_open_entry_timestamp(),
    }
    return {'ok': all(bool(v.get('ok')) for v in checks.values()),
            'checks': checks}
