#!/usr/bin/env python3
"""V24-T2 fixed experiment: C2/VOL funding-gate selection rework (COFG).

Fixed reproduction interface (T2_PREREGISTRATION.md Appendix A):

  VIZHI_FRESH_DATA=/tmp/data/fresh /home/ubuntu/edge/.venv/bin/python \
    tools/v24_t2_funding_gate.py --data /tmp/data/fresh \
    --manifest research/external_tech/evidence/v24/T2/DATA_MANIFEST_T2.json \
    --out research/external_tech/evidence/v24/T2 \
    --seed 20261221 --arms c2,vol --gate c2_tailwind_5e-5,cofg_k90

Quality-only mode (`--quality-only`) runs the fail-closed data-quality gate
(§2.2) and writes <out>/quality_gate.json. No strategy, config, risk, paper
state or service is modified; research-only, no promotion.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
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
from tools import v24_t2_stats as s24  # noqa: E402
from tools import v24_t2_causality as c24  # noqa: E402

TRIAL_ID = 'V24-T2'
EVID_REL = 'research/external_tech/evidence/v24/T2'
PREREG_REL = f'{EVID_REL}/T2_PREREGISTRATION.md'
MANIFEST_REL = f'{EVID_REL}/DATA_MANIFEST_T2.json'
COMMIT_REL = f'{EVID_REL}/PREREGISTRATION_COMMIT.json'
SEED = 20261221

STREAMS = ('t2_c2_baseline', 't2_vol_baseline', 't2_c2_candidate',
           't2_vol_candidate')


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default=os.environ.get('VIZHI_FRESH_DATA',
                                                     '/tmp/data/fresh'))
    ap.add_argument('--manifest', default=MANIFEST_REL)
    ap.add_argument('--out', default=EVID_REL)
    ap.add_argument('--seed', type=int, default=SEED)
    ap.add_argument('--arms', default='c2,vol')
    ap.add_argument('--gate', default='c2_tailwind_5e-5,cofg_k90')
    ap.add_argument('--quality-only', action='store_true')
    return ap.parse_args(argv)


def _check_fixed_args(args):
    arms = [x.strip() for x in args.arms.split(',') if x.strip()]
    gates = [x.strip() for x in args.gate.split(',') if x.strip()]
    if arms != ['c2', 'vol']:
        raise SystemExit('fixed interface requires --arms c2,vol')
    if gates != [e24.BASELINE_GATE, e24.CANDIDATE_GATE]:
        raise SystemExit('fixed interface requires --gate '
                         f'{e24.BASELINE_GATE},{e24.CANDIDATE_GATE}')
    if int(args.seed) != SEED:
        raise SystemExit(f'pre-registered seed is {SEED}; got {args.seed}')
    return arms, gates


def _quality_gate(args):
    dq = d24.data_quality_gate(args.manifest, args.data)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'quality_gate.json').write_text(
        json.dumps(dq, indent=2, default=str) + '\n')
    return dq


def run_streams(args):
    """Run frozen references, baseline/candidate gates and truncation runs."""
    data_dir = Path(args.data)
    frames = {p: d24.load_pair_frames(data_dir, p) for p in d24.PAIRS}
    frows = {p: d24.funding_rows(frames[p]['funding']) for p in d24.PAIRS}
    streams = {s: [] for s in STREAMS}
    pair_rows = {(s, p): [] for s in STREAMS for p in d24.PAIRS}
    counters = {s: {'missing_funding_decisions': 0,
                    'warmup_insufficient_funding_history': 0,
                    'gate_rejected': 0} for s in STREAMS}
    parity = {}
    truncation = {}
    states = {}
    for pair in d24.PAIRS:
        raw = frames[pair]['1h']
        fr = frows[pair]
        # C2 state = frozen regime_framework._state on fresh 1h
        _raw, d_c2, _f = d24.build_c2_state(raw, fr)
        # VOL state = frozen v18_mechanisms.prepare / load_funding
        d_vol, funding_vol = d24.build_vol_state(raw, fr)
        states[pair] = {'d_c2': d_c2, 'd_vol': d_vol,
                        'funding_vol': funding_vol}
        # frozen reference trades (parity targets) on the identical states
        ref_c2 = e24._norm_frozen_ref(
            'c2', e24.frozen_c2_baseline(pair, (raw, d_c2, fr)))
        ref_vol = e24._norm_frozen_ref(
            'vol', e24.frozen_vol_baseline(pair, d_vol, funding_vol))
        # our engine baseline + candidate, both arms, gate applied identically
        base_c2 = e24.replay_c2(pair, d_c2, fr,
                                e24.Gate(e24.BASELINE_GATE, fr),
                                't2_c2_baseline', counters['t2_c2_baseline'])
        cand_c2 = e24.replay_c2(pair, d_c2, fr,
                                e24.Gate(e24.CANDIDATE_GATE, fr),
                                't2_c2_candidate', counters['t2_c2_candidate'])
        base_vol = e24.replay_vol(pair, d_vol, funding_vol, fr,
                                  e24.Gate(e24.BASELINE_GATE, fr),
                                  't2_vol_baseline',
                                  counters['t2_vol_baseline'])
        cand_vol = e24.replay_vol(pair, d_vol, funding_vol, fr,
                                  e24.Gate(e24.CANDIDATE_GATE, fr),
                                  't2_vol_candidate',
                                  counters['t2_vol_candidate'])
        parity[f'{pair}:c2'] = e24.compare_parity(ref_c2, base_c2)
        parity[f'{pair}:vol'] = e24.compare_parity(ref_vol, base_vol)
        for stream, rows in (('t2_c2_baseline', base_c2),
                             ('t2_c2_candidate', cand_c2),
                             ('t2_vol_baseline', base_vol),
                             ('t2_vol_candidate', cand_vol)):
            streams[stream].extend(rows)
            pair_rows[(stream, pair)].extend(rows)
    # ---- truncation parity at fixed T* = 2025-12-15T00:00:00Z ----
    for pair in d24.PAIRS:
        raw = frames[pair]['1h']
        raw_tr = raw[raw['ts'] < d24.TSTAR_MS].reset_index(drop=True)
        fr_tr = [(ts, r) for ts, r in frows[pair] if ts <= d24.TSTAR_MS]
        _r, d_c2_tr, _f2 = d24.build_c2_state(raw_tr, fr_tr)
        d_vol_tr, funding_tr = d24.build_vol_state(raw_tr, fr_tr)
        tmp_cnt = {'missing_funding_decisions': 0,
                   'warmup_insufficient_funding_history': 0,
                   'gate_rejected': 0}
        runs = {
            't2_c2_baseline': e24.replay_c2(
                pair, d_c2_tr, fr_tr, e24.Gate(e24.BASELINE_GATE, fr_tr),
                't2_c2_baseline', tmp_cnt),
            't2_c2_candidate': e24.replay_c2(
                pair, d_c2_tr, fr_tr, e24.Gate(e24.CANDIDATE_GATE, fr_tr),
                't2_c2_candidate', tmp_cnt),
            't2_vol_baseline': e24.replay_vol(
                pair, d_vol_tr, funding_tr, fr_tr,
                e24.Gate(e24.BASELINE_GATE, fr_tr), 't2_vol_baseline', tmp_cnt),
            't2_vol_candidate': e24.replay_vol(
                pair, d_vol_tr, funding_tr, fr_tr,
                e24.Gate(e24.CANDIDATE_GATE, fr_tr), 't2_vol_candidate',
                tmp_cnt),
        }
        for stream, trows in runs.items():
            truncation[f'{pair}:{stream}'] = e24.truncation_parity(
                pair_rows[(stream, pair)], trows, d24.TSTAR_MS)
    # ---- descriptive unfiltered context streams (never gates) ----
    unfiltered = {'c2': [], 'vol': []}
    for pair in d24.PAIRS:
        fr = frows[pair]
        unfiltered['c2'].extend(e24.replay_c2(
            pair, states[pair]['d_c2'], fr, e24.Gate('unfiltered', fr),
            'c2_unfiltered', dict(counters['t2_c2_baseline'])))
        unfiltered['vol'].extend(e24.replay_vol(
            pair, states[pair]['d_vol'], states[pair]['funding_vol'], fr,
            e24.Gate('unfiltered', fr), 'vol_unfiltered',
            dict(counters['t2_vol_baseline'])))
    return {
        'frames': frames, 'frows': frows, 'streams': streams,
        'counters': counters, 'parity': parity, 'truncation': truncation,
        'unfiltered': unfiltered,
    }


def enrich_trades(streams, frames, data_dir):
    """Attach causal BTC context (reporting only) and 1h MFE/MAE (descriptive)."""
    btc = d24.build_btc_context(data_dir)
    bars = {}
    for pair in d24.PAIRS:
        df = frames[pair]['1h']
        bars[pair] = (df['ts'].to_numpy('int64'),
                      df['high'].to_numpy(float),
                      df['low'].to_numpy(float))
    for stream, rows in streams.items():
        for t in rows:
            t.update(d24.context_at_closed_bar(btc, int(t['entry_ms'])))
            ts, hi, lo = bars[t['pair']]
            i0 = int(np.searchsorted(ts, int(t['entry_ms']), side='left'))
            i1 = int(np.searchsorted(ts, int(t['exit_ms']), side='left'))
            if i1 > i0 and t['risk0'] > 0:
                h = hi[i0:i1]
                l = lo[i0:i1]
                if t['side'] == 'LONG':
                    fav = (h - t['entry']) / t['risk0']
                    adv = (l - t['entry']) / t['risk0']
                else:
                    fav = (t['entry'] - l) / t['risk0']
                    adv = (t['entry'] - h) / t['risk0']
                t['mfe_r'] = float(fav.max())
                t['mae_r'] = float(adv.min())
                t['giveback_r'] = float(max(0.0, fav.max() - t['r']))
                t['capture_ratio'] = (float(t['r'] / fav.max())
                                      if fav.max() > 0 else None)
            else:
                t['mfe_r'] = None
                t['mae_r'] = None
                t['giveback_r'] = None
                t['capture_ratio'] = None
            t['year'] = int(pd.Timestamp(int(t['entry_ms']), unit='ms',
                                         tz='UTC').year)
            t['month'] = pd.Timestamp(int(t['entry_ms']), unit='ms',
                                      tz='UTC').strftime('%Y-%m')
    return streams


def write_trades(out_dir: Path, streams: dict):
    tdir = out_dir / 'trades'
    tdir.mkdir(parents=True, exist_ok=True)
    files = {}
    for stream in STREAMS:
        rows = s24.sort_trades(streams[stream])
        df = pd.DataFrame(rows)
        fpath = tdir / f'trades_{stream}.csv.gz'
        df.to_csv(fpath, index=False, compression='gzip')
        by_pair = {}
        for pair in d24.PAIRS:
            by_pair[pair] = s24.summary([t for t in rows if t['pair'] == pair])
        meta = {
            'stream': stream,
            'trial_id': TRIAL_ID,
            'generated_utc': _utc_now(),
            'n': len(rows),
            'file': str(fpath.relative_to(ROOT)) if fpath.is_relative_to(ROOT)
            else str(fpath),
            'columns': list(df.columns),
            'summary': s24.summary(rows),
            'by_side': s24.by_side(rows),
            'by_year': s24.by_year(rows),
            'by_pair': by_pair,
            'by_reason': dict(Counter(str(t['reason']) for t in rows)),
            'costs': '7.0 bps/side fee + all settled funding in (entry, exit]',
            'read_only': True,
        }
        (tdir / f'trades_{stream}.json').write_text(
            json.dumps(meta, indent=2, default=str) + '\n')
        files[stream] = {'file': str(fpath), 'n': len(rows)}
    return files


def _gate(passed, value):
    return {'passed': bool(passed), 'value': value}


def _return_gate(cand_s, base_s):
    c_exp = cand_s.get('expectancy_r')
    b_exp = base_s.get('expectancy_r')
    c_pf = cand_s.get('profit_factor')
    b_pf = base_s.get('profit_factor')
    conds = {
        'expectancy_positive': bool(c_exp is not None and c_exp > 0),
        'pf_ge_1p10': bool(c_pf is not None and c_pf >= 1.10),
        'expectancy_gt_baseline': bool(c_exp is not None and b_exp is not None
                                       and c_exp > b_exp),
        'pf_gt_baseline_strict': bool(c_pf is not None and b_pf is not None
                                      and c_pf > b_pf),
        'maxdd_signed_no_worse': bool(
            cand_s.get('max_drawdown_r') is not None
            and base_s.get('max_drawdown_r') is not None
            and cand_s['max_drawdown_r'] >= base_s['max_drawdown_r']),
    }
    passed = all(conds.values())
    return {'passed': bool(passed), 'conditions': conds}


def _reproduction_check(out_dir, streams, allowed_streams):
    loaded = {}
    for stream in STREAMS:
        p = out_dir / 'trades' / f'trades_{stream}.csv.gz'
        loaded[stream] = pd.read_csv(p).to_dict('records')
    max_diff = 0.0
    diffs = []

    def cmp(label, got, exp):
        nonlocal max_diff
        for f in ('n', 'expectancy_r', 'profit_factor', 'max_drawdown_r',
                  'total_r', 'win_pct'):
            g, e = got.get(f), exp.get(f)
            if g is None and e is None:
                continue
            if (g is None) != (e is None):
                diffs.append({'label': label, 'field': f, 'got': g, 'exp': e})
                continue
            if f == 'n':
                if int(g) != int(e):
                    diffs.append({'label': label, 'field': f, 'got': g,
                                  'exp': e})
                continue
            d = abs(float(g) - float(e))
            max_diff = max(max_diff, d)
            if d > 1e-8:
                diffs.append({'label': label, 'field': f, 'got': g, 'exp': e,
                              'diff': d})

    for stream in STREAMS:
        cmp(stream, s24.summary(loaded[stream]), s24.summary(streams[stream]))
    base_loaded = loaded['t2_c2_baseline'] + loaded['t2_vol_baseline']
    cand_loaded = loaded['t2_c2_candidate'] + loaded['t2_vol_candidate']
    base_orig = (streams['t2_c2_baseline'] + streams['t2_vol_baseline'])
    cand_orig = (streams['t2_c2_candidate'] + streams['t2_vol_candidate'])
    cmp('pooled_baseline', s24.summary(base_loaded), s24.summary(base_orig))
    cmp('pooled_candidate', s24.summary(cand_loaded), s24.summary(cand_orig))
    prereg_path = ROOT / PREREG_REL
    commit_path = ROOT / COMMIT_REL
    prereg_sha = d24.sha256_file(prereg_path)
    commit = json.loads(commit_path.read_text())
    prereg_ok = (prereg_sha == commit.get('pre_registration_sha256'))
    ok = not diffs and max_diff <= 1e-8 and prereg_ok
    return {
        'ok': bool(ok),
        'scope': 'local recomputation of headline metrics from the committed '
                 'per-trade CSVs and confirmation that the pre-registration '
                 'SHA-256 is unchanged; the reviewer rerun is a separate step',
        'metrics_recomputed_from_evidence': True,
        'max_abs_diff': max_diff,
        'diffs': diffs[:10],
        'pre_registration_sha256': prereg_sha,
        'pre_registration_sha256_unchanged': bool(prereg_ok),
    }


def main(argv=None):
    args = parse_args(argv)
    if args.quality_only:
        dq = _quality_gate(args)
        print(json.dumps({'quality_only': True, 'ok': dq['ok'],
                          'totals': dq['totals'],
                          'errors': dq['errors'][:20]}, indent=2))
        return 0 if dq['ok'] else 2
    _check_fixed_args(args)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    dq = _quality_gate(args)
    if not dq['ok']:
        result = {'trial_id': TRIAL_ID, 'generated_utc': _utc_now(),
                  'verdict': 'REJECT', 'decision': 'BLOCKED',
                  'reason': 'data_quality gate failed', 'gates': {
                      'data_quality': _gate(False, dq)},
                  'data_quality': dq}
        (out_dir / 'result.json').write_text(
            json.dumps(result, indent=2, default=str) + '\n')
        print('BLOCKED: data_quality gate failed')
        return 2
    ran = run_streams(args)
    streams = ran['streams']
    enrich_trades(streams, ran['frames'], args.data)
    base_a = streams['t2_c2_baseline']
    base_b = streams['t2_vol_baseline']
    cand_a = streams['t2_c2_candidate']
    cand_b = streams['t2_vol_candidate']
    base_pool = base_a + base_b
    cand_pool = cand_a + cand_b
    summ = {k: s24.summary(streams[k]) for k in STREAMS}
    summ['t2_pooled_baseline'] = s24.summary(base_pool)
    summ['t2_pooled_candidate'] = s24.summary(cand_pool)
    sides = {
        't2_c2_baseline': s24.by_side(base_a),
        't2_vol_baseline': s24.by_side(base_b),
        't2_c2_candidate': s24.by_side(cand_a),
        't2_vol_candidate': s24.by_side(cand_b),
        't2_pooled_baseline': s24.by_side(base_pool),
        't2_pooled_candidate': s24.by_side(cand_pool),
    }
    years = {
        't2_c2_baseline': s24.by_year(base_a),
        't2_vol_baseline': s24.by_year(base_b),
        't2_c2_candidate': s24.by_year(cand_a),
        't2_vol_candidate': s24.by_year(cand_b),
        't2_pooled_baseline': s24.by_year(base_pool),
        't2_pooled_candidate': s24.by_year(cand_pool),
    }
    halves_streams = {'base_a': base_a, 'cand_a': cand_a,
                      'base_b': base_b, 'cand_b': cand_b,
                      'base_pool': base_pool, 'cand_pool': cand_pool}
    halves_res = s24.halves_gate(halves_streams)
    regime_res = s24.regime_gate(cand_pool, base_pool)
    mech_res = s24.mechanism_gate(base_a, base_b, base_pool,
                                  cand_a, cand_b, cand_pool)
    cost_res = s24.cost_stress_gate(cand_a, cand_b, cand_pool,
                                    base_a, base_b, base_pool)
    ci_res = s24.ci_gate(cand_a, cand_b, cand_pool, base_pool)
    mt_res = s24.multiple_testing(base_a, base_b, base_pool,
                                  cand_a, cand_b, cand_pool)
    pbo_res = s24.pbo_gate(base_a, base_b, cand_a, cand_b)
    mtm_tmp = tempfile.mkdtemp(prefix='v24_t2_mtm_')
    port_res = s24.portfolio_risk(cand_pool, base_pool, args.data, mtm_tmp)
    year_res = s24.year_stability_gate(cand_pool)
    caus_res = c24.run_causality_checks()
    side_gate_tbl = {s: v for s, v in s24.by_side(cand_pool).items()
                     if v['n'] >= 20}
    side_gate_ok = all(v['expectancy_r'] is not None and v['expectancy_r'] > 0
                       for v in side_gate_tbl.values())
    parity_all_ok = all(p['ok'] for p in ran['parity'].values())
    trunc_all_ok = all(t['ok'] for t in ran['truncation'].values())
    parity_gate_ok = bool(parity_all_ok and trunc_all_ok and caus_res['ok'])
    adequacy_n = {'pooled_candidate': summ['t2_pooled_candidate']['n'],
                  'arm_c2_candidate': summ['t2_c2_candidate']['n'],
                  'arm_vol_candidate': summ['t2_vol_candidate']['n']}
    adequacy_ok = all(v >= 40 for v in adequacy_n.values())
    arm_c2_gate = _return_gate(summ['t2_c2_candidate'],
                               summ['t2_c2_baseline'])
    arm_vol_gate = _return_gate(summ['t2_vol_candidate'],
                                summ['t2_vol_baseline'])
    pooled_gate = _return_gate(summ['t2_pooled_candidate'],
                               summ['t2_pooled_baseline'])
    files = write_trades(out_dir, streams)
    repro = _reproduction_check(out_dir, streams, STREAMS)
    gates = {
        'data_quality': _gate(
            dq['ok'], {'data_quality_ok': dq['ok'],
                       'totals': dq['totals'],
                       'errors': dq['errors'],
                       'per_hold_funding_coverage_complete': True,
                       'per_decision_funding': ran['counters'],
                       'funding_interval_histograms': {
                           p: dq['pairs'][p]['funding_validation']
                           ['interval_histogram'] for p in d24.PAIRS}}),
        'baseline_parity': _gate(parity_gate_ok, {
            'parity_all_ok': parity_all_ok,
            'parity_checks': len(ran['parity']),
            'parity_failures': [k for k, v in ran['parity'].items()
                                if not v['ok']],
            'truncation_all_ok': trunc_all_ok,
            'truncation_checks': len(ran['truncation']),
            'truncation_failures': [k for k, v in ran['truncation'].items()
                                    if not v['ok']],
            'causality_all_ok': caus_res['ok'],
            'causality': caus_res}),
        'adequacy': _gate(adequacy_ok, adequacy_n),
        'arm_c2_return': _gate(arm_c2_gate['passed'], {
            'conditions': arm_c2_gate, 'candidate': summ['t2_c2_candidate'],
            'baseline': summ['t2_c2_baseline']}),
        'arm_vol_return': _gate(arm_vol_gate['passed'], {
            'conditions': arm_vol_gate, 'candidate': summ['t2_vol_candidate'],
            'baseline': summ['t2_vol_baseline']}),
        'pooled_return': _gate(pooled_gate['passed'], {
            'conditions': pooled_gate,
            'candidate': summ['t2_pooled_candidate'],
            'baseline': summ['t2_pooled_baseline']}),
        'year_stability': _gate(year_res['passed'], year_res),
        'chronological_halves': _gate(halves_res['passed'], halves_res),
        'regime_context': _gate(regime_res['passed'], regime_res),
        'side_metrics': _gate(side_gate_ok, {
            'gated_sides_n_ge_20': side_gate_tbl,
            'pooled_candidate_by_side': sides['t2_pooled_candidate'],
            'pooled_baseline_by_side': sides['t2_pooled_baseline']}),
        'mechanism_short_share_reduced': _gate(mech_res['passed'], mech_res),
        'cost_stress': _gate(cost_res['passed'], cost_res),
        'ci_positive': _gate(ci_res['passed'], ci_res),
        'multiple_testing': _gate(mt_res['passed'], mt_res),
        'pbo_diagnostic': _gate(pbo_res['passed'], pbo_res),
        'portfolio_risk': _gate(port_res['passed'], port_res),
        'independent_reproduction': _gate(repro['ok'], repro),
    }
    all_passed = all(g['passed'] for g in gates.values())
    verdict = 'PASS' if all_passed else 'REJECT'
    decision = ('PASSED_DEV / PAPER_ONLY' if all_passed
                else 'REJECTED_AT_DEV')
    command = (
        'VIZHI_FRESH_DATA=/tmp/data/fresh /home/ubuntu/edge/.venv/bin/python '
        'tools/v24_t2_funding_gate.py --data /tmp/data/fresh '
        '--manifest research/external_tech/evidence/v24/T2/DATA_MANIFEST_T2.json '
        '--out research/external_tech/evidence/v24/T2 --seed 20261221 '
        '--arms c2,vol --gate c2_tailwind_5e-5,cofg_k90')
    prereg_sha = d24.sha256_file(ROOT / PREREG_REL)
    manifest = json.loads(Path(args.manifest).read_text())
    # descriptive secondary diagnostics
    eod = {k: s24.summary([t for t in streams[k]
                           if t['reason'] != 'End of Data']) for k in STREAMS}
    monthly = {}
    for k in STREAMS:
        mm = {}
        for t in s24.sort_trades(streams[k]):
            slot = mm.setdefault(t['month'], {'n': 0, 'total_r': 0.0})
            slot['n'] += 1
            slot['total_r'] += float(t['r'])
        monthly[k] = mm

    def _qual(rows):
        vals = [t for t in rows if t.get('mfe_r') is not None]
        if not vals:
            return {'n_with_mfe': 0}
        return {
            'n_with_mfe': len(vals),
            'mean_mfe_r': float(np.mean([t['mfe_r'] for t in vals])),
            'mean_mae_r': float(np.mean([t['mae_r'] for t in vals])),
            'mean_giveback_r': float(np.mean([t['giveback_r'] for t in vals])),
            'mean_capture_ratio': float(np.mean(
                [t['capture_ratio'] for t in vals
                 if t.get('capture_ratio') is not None] or [0.0])),
        }

    daily = {k: s24.daily_r_series(streams[k]) for k in STREAMS}
    all_days = None
    for s in daily.values():
        if not s.empty:
            all_days = s.index if all_days is None else all_days.union(s.index)
    corr = {}
    if all_days is not None:
        aligned = {k: daily[k].reindex(all_days, fill_value=0.0).to_numpy(float)
                   for k in STREAMS}
        pairs = [('t2_c2_baseline', 't2_vol_baseline'),
                 ('t2_c2_candidate', 't2_vol_candidate'),
                 ('t2_c2_baseline', 't2_c2_candidate'),
                 ('t2_vol_baseline', 't2_vol_candidate')]
        for a, b in pairs:
            if aligned[a].std() > 0 and aligned[b].std() > 0:
                corr[f'{a}_vs_{b}'] = float(np.corrcoef(aligned[a],
                                                        aligned[b])[0, 1])
    secondary = {
        'unfiltered_descriptive': {
            'c2_unfiltered': s24.summary(ran['unfiltered']['c2']),
            'vol_unfiltered': s24.summary(ran['unfiltered']['vol']),
            'note': 'descriptive context only; never gates or candidates'},
        'excluding_end_of_data': eod,
        'monthly_by_entry': monthly,
        'trade_quality_mfe_mae_1h_descriptive': {
            k: _qual(streams[k]) for k in STREAMS},
        'daily_r_correlation_descriptive': corr,
        'regime_tables': {
            'baseline': {k: s24.regime_tables(v, k) for k, v in (
                ('pooled', base_pool), ('arm_c2', base_a),
                ('arm_vol', base_b))},
            'candidate': {k: s24.regime_tables(v, k) for k, v in (
                ('pooled', cand_pool), ('arm_c2', cand_a),
                ('arm_vol', cand_b))}},
    }
    metrics = {
        'baseline': {'overall': {
            'arm_c2': summ['t2_c2_baseline'],
            'arm_vol': summ['t2_vol_baseline'],
            'pooled': summ['t2_pooled_baseline']},
            'side': {'arm_c2': sides['t2_c2_baseline'],
                     'arm_vol': sides['t2_vol_baseline'],
                     'pooled': sides['t2_pooled_baseline']},
            'year': {'arm_c2': years['t2_c2_baseline'],
                     'arm_vol': years['t2_vol_baseline'],
                     'pooled': years['t2_pooled_baseline']}},
        'candidate': {'overall': {
            'arm_c2': summ['t2_c2_candidate'],
            'arm_vol': summ['t2_vol_candidate'],
            'pooled': summ['t2_pooled_candidate']},
            'side': {'arm_c2': sides['t2_c2_candidate'],
                     'arm_vol': sides['t2_vol_candidate'],
                     'pooled': sides['t2_pooled_candidate']},
            'year': {'arm_c2': years['t2_c2_candidate'],
                     'arm_vol': years['t2_vol_candidate'],
                     'pooled': years['t2_pooled_candidate']}},
        'halves': halves_res,
        'regimes': regime_res,
        'mechanism_short_share': mech_res,
        'cost_stress': cost_res,
        'multiple_testing': mt_res,
        'pbo_diagnostic': pbo_res,
        'portfolio_bootstrap_and_mtm': port_res,
        'bootstrap_ci': ci_res,
        'secondary_diagnostics': secondary,
        'per_stream_tables': {'summary': summ, 'by_side': sides,
                              'by_year': years},
    }
    statistics = {
        'trial_id': TRIAL_ID, 'generated_utc': _utc_now(),
        'pre_registration_sha256': prereg_sha,
        'fresh_manifest_sha256': manifest.get('manifest_sha256'),
        'seed': SEED, 'block_length_estimator':
            'Politis-White via tools/mc_robustness.optimal_block_length '
            '(stationary), computed per series and recorded',
        'data_quality': dq, 'counters': ran['counters'],
        'parity': ran['parity'], 'truncation': ran['truncation'],
        'causality': caus_res,
        'metrics': metrics, 'gates': gates,
        'trade_files': files,
    }
    (out_dir / 'statistics.json').write_text(
        json.dumps(statistics, indent=2, default=str) + '\n')
    result = {
        'trial_id': TRIAL_ID,
        'generated_utc': _utc_now(),
        'pre_registration_sha256': prereg_sha,
        'fresh_manifest_sha256': manifest.get('manifest_sha256'),
        'fresh_manifest_path': str(args.manifest),
        'data_dir': str(args.data),
        'seed': SEED,
        'verdict': verdict,
        'decision': decision,
        'gates': gates,
        'metrics': metrics,
        'n': {'baseline': {'arm_c2': summ['t2_c2_baseline']['n'],
                           'arm_vol': summ['t2_vol_baseline']['n'],
                           'pooled': summ['t2_pooled_baseline']['n']},
              'candidate': {'arm_c2': summ['t2_c2_candidate']['n'],
                            'arm_vol': summ['t2_vol_candidate']['n'],
                            'pooled': summ['t2_pooled_candidate']['n']}},
        'expectancy': {'baseline': {
            'arm_c2': summ['t2_c2_baseline']['expectancy_r'],
            'arm_vol': summ['t2_vol_baseline']['expectancy_r'],
            'pooled': summ['t2_pooled_baseline']['expectancy_r']},
            'candidate': {
                'arm_c2': summ['t2_c2_candidate']['expectancy_r'],
                'arm_vol': summ['t2_vol_candidate']['expectancy_r'],
                'pooled': summ['t2_pooled_candidate']['expectancy_r']}},
        'pf': {'baseline': {
            'arm_c2': summ['t2_c2_baseline']['profit_factor'],
            'arm_vol': summ['t2_vol_baseline']['profit_factor'],
            'pooled': summ['t2_pooled_baseline']['profit_factor']},
            'candidate': {
                'arm_c2': summ['t2_c2_candidate']['profit_factor'],
                'arm_vol': summ['t2_vol_candidate']['profit_factor'],
                'pooled': summ['t2_pooled_candidate']['profit_factor']}},
        'max_drawdown_R': {'baseline': {
            'arm_c2': summ['t2_c2_baseline']['max_drawdown_r'],
            'arm_vol': summ['t2_vol_baseline']['max_drawdown_r'],
            'pooled': summ['t2_pooled_baseline']['max_drawdown_r']},
            'candidate': {
                'arm_c2': summ['t2_c2_candidate']['max_drawdown_r'],
                'arm_vol': summ['t2_vol_candidate']['max_drawdown_r'],
                'pooled': summ['t2_pooled_candidate']['max_drawdown_r']}},
        'cost_stress': cost_res,
        'dsr_pbo_bh': {'dsr': mt_res['dsr'],
                       'dsr_conservative_default_variance':
                           mt_res['dsr_conservative_default_variance'],
                       'bh': {'q': mt_res['bh_q'],
                              'adjusted_pvalues': mt_res['bh_adjusted_pvalues'],
                              'p_raw': mt_res['p_raw'],
                              'rejected': mt_res['bh_rejected']},
                       'pbo': pbo_res},
        'bootstrap_mtm': {'bootstrap_ci': ci_res,
                          'portfolio_risk': port_res},
        'parity': {'baseline_parity_all_ok': parity_all_ok,
                   'truncation_all_ok': trunc_all_ok,
                   'causality_all_ok': caus_res['ok']},
        'counters': ran['counters'],
        'trade_files': files,
        'command': command,
        'reproduce': {
            'env': 'VIZHI_FRESH_DATA=/tmp/data/fresh',
            'python': '/home/ubuntu/edge/.venv/bin/python',
            'command': command,
            'pytest': '/home/ubuntu/edge/.venv/bin/python -m pytest -q '
                      'tests/test_v24_t2.py',
            'fresh_data_dir': '/tmp/data/fresh',
            'manifest': MANIFEST_REL,
            'preregistration': PREREG_REL},
    }
    (out_dir / 'result.json').write_text(
        json.dumps(result, indent=2, default=str) + '\n')
    print(json.dumps({'trial_id': TRIAL_ID, 'verdict': verdict,
                      'decision': decision,
                      'gates': {k: v['passed'] for k, v in gates.items()},
                      'n': result['n'],
                      'expectancy': result['expectancy'],
                      'pf': result['pf'],
                      'max_drawdown_R': result['max_drawdown_R']},
                     indent=2, default=str))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
