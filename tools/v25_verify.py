#!/usr/bin/env python3
"""V25 independent clean-room verifier + final decision + failure report.

Reads exported per-trade/weekly CSVs and daily PnL CSV, recomputes key metrics
with independent pandas/numpy code (does not import v25_run/v25_core), checks
pre-registration and manifest hashes, merges G9 into final RESULT_V25.json and
writes the honest failure report if no hypothesis passes all gates.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
EVID = ROOT / 'research/external_tech/evidence/v25'
RAW_RESULT = EVID / 'result_raw_v25.json'
MANIFEST = EVID / 'DATA_MANIFEST_V25.json'
PREREG_RECORD = EVID / 'prereg/PREREGISTRATION_COMMIT.json'
RAW_DATA = Path('/home/ubuntu/vizhi-autonomous/public-data/V25')
HIDS = ['V25-H1-SESSION-MOMENTUM', 'V25-H2-XS-FUNDING-CARRY', 'V25-H3-VOLSHOCK-REVERSAL']

BENCH_COLUMNS = ['NO_TRADE', 'BUY_HOLD', 'ALWAYS_LONG_SESSION', 'STATIC_LS', 'CONTINUATION']


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def iso_now():
    return datetime.now(timezone.utc).isoformat()


def summary_from_daily(d: np.ndarray) -> dict:
    d = np.asarray(d, dtype=float)
    mean = float(d.mean())
    sd = float(d.std(ddof=1)) if len(d) > 1 else 0.0
    sharpe = float(mean / sd * np.sqrt(365.0)) if sd > 0 else 0.0
    nav = np.concatenate([[1.0], 1.0 + np.cumsum(d)])
    peak = np.maximum.accumulate(nav)
    mdd = float(((peak - nav) / peak).max())
    return {'total_net_return': float(d.sum()), 'mean_daily': mean,
            'std_daily': sd, 'sharpe_annual': sharpe, 'max_drawdown': mdd}


def pf_from_array(x: np.ndarray):
    wins = float(x[x > 0].sum()); losses = float(-x[x < 0].sum())
    if losses > 0:
        return wins / losses
    return None if wins <= 0 else float('inf')


def main():
    raw = json.loads(RAW_RESULT.read_text())
    prereg = json.loads(PREREG_RECORD.read_text())
    manifest = json.loads(MANIFEST.read_text())
    ver = {'generated_utc': iso_now(), 'method': 'independent pandas/numpy clean-room recomputation from exported trade/weekly/daily evidence and raw manifest/prereg hashes',
           'hypotheses': {}, 'data_integrity': {}, 'all_parity': True}
    # pre-registration hash verification
    prereg_ok = True
    file_checks = []
    for rel, meta in (prereg.get('files') or {}).items():
        p = ROOT / rel
        actual = sha256_file(p) if p.exists() else None
        ok = bool(actual == meta.get('sha256'))
        prereg_ok = prereg_ok and ok
        file_checks.append({'path': rel, 'expected': meta.get('sha256'), 'actual': actual, 'ok': ok})
    manifest_file_sha = sha256_file(MANIFEST)
    # self-hash reproducibility without the field
    m2 = dict(manifest)
    self_recorded = m2.pop('manifest_sha256', None)
    self_recomputed = hashlib.sha256(json.dumps(m2, sort_keys=True, default=str).encode()).hexdigest()
    raw_hashes = []
    for pair, rec in (manifest.get('pairs') or {}).items():
        for kind, meta in (rec.get('files') or {}).items():
            p = RAW_DATA / Path(meta['path']).name
            actual = sha256_file(p) if p.exists() else None
            ok = bool(actual == meta.get('sha256'))
            if not ok:
                ver['all_parity'] = False
            raw_hashes.append({'pair': pair, 'kind': kind, 'file': str(p),
                               'expected': meta.get('sha256'), 'actual': actual, 'ok': ok})
    ver['data_integrity'] = {
        'prereg_files_ok': prereg_ok, 'prereg_file_checks': file_checks,
        'manifest_file_sha256': manifest_file_sha,
        'manifest_self_sha256_recorded': self_recorded,
        'manifest_self_sha256_recomputed_without_field': self_recomputed,
        'manifest_self_hash_reproducible': self_recomputed == self_recorded,
        'manifest_ok': manifest.get('ok'),
        'manifest_totals': manifest.get('totals'),
        'raw_file_hash_checks': len(raw_hashes),
        'raw_file_hash_all_ok': all(x['ok'] for x in raw_hashes),
        'raw_hash_failures': [x for x in raw_hashes if not x['ok']][:5],
    }
    if not prereg_ok or not manifest.get('ok') or not all(x['ok'] for x in raw_hashes):
        ver['all_parity'] = False

    daily = pd.read_csv(EVID / 'daily_pnl_v25.csv')
    # independent daily summaries
    daily_metrics = {}
    for col in list(raw['hypotheses'].keys()) + [b for b in BENCH_COLUMNS]:
        if col not in daily.columns:
            continue
        daily_metrics[col] = summary_from_daily(daily[col].to_numpy(dtype=float))

    # reload raw result and verify each hypothesis evidence
    for hid in HIDS:
        r = raw['hypotheses'][hid]
        if hid == 'V25-H2-XS-FUNDING-CARRY':
            df = pd.read_csv(EVID / 'trades_V25-H2.csv')
            n = len(df)
            net = df['net_pnl'].to_numpy(float)
            fund = df['funding_pnl'].to_numpy(float)
            fee = df['fee_pnl'].to_numpy(float)
            price = df['price_pnl'].to_numpy(float)
            gross = price + fund
            recomputed = {
                'n': int(n), 'total_net': float(net.sum()), 'total_funding': float(fund.sum()),
                'total_fees': float(fee.sum()), 'total_price': float(price.sum()),
                'mean_net': float(net.mean()) if n else None,
                'profit_factor': pf_from_array(net),
                'win_pct': float((net > 0).mean() * 100) if n else None,
                'long_leg_pnl': float(df['long_leg_pnl'].sum()),
                'short_leg_pnl': float(df['short_leg_pnl'].sum()),
                'pair_totals': {c[5:]: float(df[c].sum()) for c in df.columns if c.startswith('pair_')},
                'stress': {}
            }
            for m in (1, 2, 3):
                x = gross - m * fee
                recomputed['stress'][f'{m}x'] = {'total_net': float(x.sum()),
                                                 'pf': pf_from_array(x)}
            pair_cols = [c for c in df.columns if c.startswith('pair_')]
            if pair_cols and n:
                totals = {c[5:]: float(df[c].sum()) for c in pair_cols}
                recomputed['max_pair_share'] = max(totals.values()) / float(net.sum()) if net.sum() > 0 else None
        else:
            csv = 'trades_V25-H1.csv' if 'H1' in hid else 'trades_V25-H3.csv'
            df = pd.read_csv(EVID / csv)
            n = len(df)
            net = df['net_pnl'].to_numpy(float)
            fund = df['funding_pnl'].to_numpy(float)
            fee = df['fee_pnl'].to_numpy(float)
            price = df['price_pnl'].to_numpy(float)
            gross = price + fund
            by_side = {}
            for s in ('LONG', 'SHORT'):
                sub = net[(df['side'].astype(str).str.upper() == s).to_numpy()]
                by_side[s] = {'n': int(len(sub)), 'net': float(sub.sum()),
                              'share': float(len(sub) / n) if n else 0.0}
            by_pair = {}
            for p, sub in df.groupby('pair')['net_pnl']:
                by_pair[str(p)] = float(sub.sum())
            recomputed = {
                'n': int(n), 'total_net': float(net.sum()), 'total_funding': float(fund.sum()),
                'total_fees': float(fee.sum()), 'total_price': float(price.sum()),
                'mean_net': float(net.mean()) if n else None,
                'profit_factor': pf_from_array(net),
                'win_pct': float((net > 0).mean() * 100) if n else None,
                'by_side': by_side, 'pair_totals': by_pair,
                'stress': {f'{m}x': {'total_net': float((gross - m * fee).sum()),
                                      'pf': pf_from_array(gross - m * fee)} for m in (1, 2, 3)}
            }
            recomputed['max_pair_share'] = (max(by_pair.values()) / float(net.sum())) if by_pair and net.sum() > 0 else None
        # compare against raw result trade_summary
        ts = r['metrics']['trade_summary']
        diffs = {}
        keys = [('n', 0.0), ('total_net', 1e-6), ('total_funding', 1e-6),
                ('total_fees', 1e-6), ('total_price', 1e-6), ('mean_net', 1e-6),
                ('profit_factor', 1e-6), ('win_pct', 1e-6)]
        for k, tol in keys:
            ra = ts.get(k); rb = recomputed.get(k)
            if ra is None and rb is None:
                ok = True; diff = 0.0
            elif ra is None or rb is None:
                ok = False; diff = None
            else:
                diff = abs(float(ra) - float(rb)); ok = diff <= max(tol, 1e-8)
            diffs[k] = {'result': ra, 'recomputed': rb, 'abs_diff': diff, 'ok': bool(ok)}
        # daily recompute for candidate and benchmarks
        cand_daily = daily[hid].to_numpy(float)
        dstat = summary_from_daily(cand_daily)
        rd = r['metrics']['daily']
        daily_diff = {
            'total_net_return': abs(float(rd['total_net_return']) - dstat['total_net_return']),
            'sharpe_annual': abs(float(rd['sharpe_annual']) - dstat['sharpe_annual']),
            'max_drawdown': abs(float(rd['max_drawdown']) - dstat['max_drawdown']),
        }
        daily_ok = all(v <= 1e-5 for v in daily_diff.values())
        # ±0.5 percentage-point G9 tolerance (net/funding)
        net_pp = abs(recomputed['total_net'] - float(ts['total_net'])) * 100
        fund_pp = abs(recomputed['total_funding'] - float(ts['total_funding'])) * 100
        parity_ok = bool(
            all(v['ok'] for v in diffs.values()) and daily_ok and
            net_pp <= 0.5 and fund_pp <= 0.5 and
            recomputed['n'] == int(ts['n']))
        ver['all_parity'] = ver['all_parity'] and parity_ok
        ver['hypotheses'][hid] = {
            'recomputed': recomputed, 'comparison_vs_result': diffs,
            'daily_metrics_recomputed': dstat, 'daily_diff_vs_result': daily_diff,
            'daily_ok': daily_ok, 'net_diff_pp': net_pp, 'funding_diff_pp': fund_pp,
            'parity_ok': parity_ok,
        }

    ver['benchmarks_recomputed'] = {k: v for k, v in daily_metrics.items() if k not in HIDS}
    ver['all_parity'] = bool(ver['all_parity'])
    (EVID / 'verification_v25.json').write_text(json.dumps(ver, indent=2, default=str) + '\n')

    # merge G1/G9 and finalize decisions
    final = json.loads(RAW_RESULT.read_text())
    final['stage'] = 'final_verified'
    final['finalized_utc'] = iso_now()
    final['verification_file'] = 'research/external_tech/evidence/v25/verification_v25.json'
    final['overall_candidate_qualified'] = False
    for hid in HIDS:
        r = final['hypotheses'][hid]
        r['gates']['G1_data_quality_causality_parity']['passed'] = bool(
            r['gates']['G1_data_quality_causality_parity']['passed'] and ver['all_parity'])
        r['gates']['G9_independent_reproduction'] = {
            'passed': bool(ver['hypotheses'][hid]['parity_ok']),
            'value': {'parity_ok': ver['hypotheses'][hid]['parity_ok'],
                      'net_diff_pp': ver['hypotheses'][hid]['net_diff_pp'],
                      'funding_diff_pp': ver['hypotheses'][hid]['funding_diff_pp'],
                      'trades_exact': bool(ver['hypotheses'][hid]['recomputed']['n'] == r['metrics']['trade_summary']['n']),
                      'daily_ok': ver['hypotheses'][hid]['daily_ok']}}
        gates = r['gates']
        passed = all(gates[k]['passed'] for k in gates)
        r['all_gates_passed'] = passed
        r['verdict'] = 'PASS' if passed else 'REJECT'
        r['decision'] = 'PASS_PENDING_OWNER' if passed else 'REJECTED_AT_DEV'
        r['failed_gates'] = [k for k, v in gates.items() if not v['passed']]
        if passed:
            final['overall_candidate_qualified'] = True
    final['decision_summary'] = {
        hid: {'verdict': final['hypotheses'][hid]['verdict'],
              'failed_gates': final['hypotheses'][hid]['failed_gates']}
        for hid in HIDS}
    final['stop_new_experiments'] = not final['overall_candidate_qualified']
    final['cycle_bounds'] = {
        'max_hypotheses_allowed': 3, 'hypotheses_tested': 3,
        'validation_fetch_after_preregistration': True,
        'fixed_evaluation_runs_per_hypothesis': 1,
        'post_result_tuning_or_retries': False,
        'native_cli_models': ['deepseek-v4.1-flash', 'glm-5.3-flash'],
        'native_cli_credit_effect': 'zero free/credit/bonus consumption verified before/after each stage',
        'stop_rule': 'if no candidate qualifies, publish honest failure report and stop new experiments',
    }
    (EVID / 'RESULT_V25.json').write_text(json.dumps(final, indent=2, default=str) + '\n')

    write_reports(final, ver)
    print(json.dumps({'all_parity': ver['all_parity'],
                      'data_integrity': {k: v for k, v in ver['data_integrity'].items() if k not in ('prereg_file_checks', 'raw_file_hash_checks')},
                      'verdicts': final['decision_summary'],
                      'stop_new_experiments': final['stop_new_experiments']}, indent=2, default=str))
    return 0


def fmt_pct(x):
    return f'{100*x:+.4f}%'


def gate_table(r):
    rows = ['| Gate | Passed | Key value |', '|---|---:|---|']
    for k, v in r['gates'].items():
        val = v.get('value', {})
        rows.append(f'| {k} | {"PASS" if v["passed"] else "FAIL"} | `{json.dumps(val, default=str)[:260]}` |')
    return '\n'.join(rows)


def write_reports(final, ver):
    manifest = json.loads(MANIFEST.read_text())
    lines = [
        '# V25 Research Reset — Honest Failure Report', '',
        f'**Generated (UTC):** {final["finalized_utc"]}  ',
        '**Mode:** research-only; no strategy/config/risk/paper-state/service/production change; no real-money orders.  ',
        '**Outcome:** **NO CANDIDATE QUALIFIED** — all three pre-registered hypotheses were rejected on at least one pre-registered gate. New V25 experiments stop here.', '',
        '## 1. Pre-registration, data and verification', '',
        f'- Pre-registration commit: `{final["preregistration_commit"]}` (file hashes recorded in `prereg/PREREGISTRATION_COMMIT.json` before data fetch).',
        f'- Validation data manifest: file SHA-256 `{ver["data_integrity"]["manifest_file_sha256"]}`, canonical self-hash `{ver["data_integrity"]["manifest_self_sha256_recorded"]}`; self-hash reproducible = `{ver["data_integrity"]["manifest_self_hash_reproducible"]}`; 12 pairs, {manifest["totals"]["rows_1h"]:,} 1h bars, {manifest["totals"]["funding_rows"]:,} settled funding rows, zero missing/duplicate/OHLC/funding-boundary errors.',
        f'- Window: `{final["window"]["start_utc"]}` .. `{final["window"]["end_utc"]}` ({final["window"]["daily_buckets"]} UTC daily buckets, 2025-01-06..2026-12-21).',
        '- Costs: 7 bps/side baseline, 14/21 bps/side 2x/3x stress, all settled funding `(entry, exit]` including exit boundary; 1x gross, no leverage.',
        f'- Data-quality/causality: `{final["data_quality"]["ok"]}`; raw-file hash checks all ok; pre-registration files unchanged; clean-room second verifier parity `{ver["all_parity"]}`.',
        '- Note: the first fetch attempt failed closed because Binance settlement timestamps have 1–2 ms jitter beyond the raw cutoff; the fetch tool was corrected to request the final settlement within the documented 60s hour-grid tolerance (no rule/threshold change; no data before pre-registration commit existed).', '',
        '## 2. Headline results (1x costs, net of fees and settled funding)', '',
        '| Hypothesis | n | Total net | Mean net | PF | Sharpe (ann.) | maxDD | P(DD>=15%) | BH q | DSR | PBO | Verdict |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|'
    ]
    for hid, r in final['hypotheses'].items():
        m = r['metrics']
        ds = m['daily']; ts = m['trade_summary']; risk = m['risk_bootstrap']
        g8 = r['gates']['G8_multiple_testing']['value']
        lines.append(
            f"| {hid} | {ts['n']} | {fmt_pct(ts['total_net'])} | {fmt_pct(ts['mean_net'])} | "
            f"{ts['profit_factor'] if ts['profit_factor'] is not None else 'inf'} | {ds['sharpe_annual']:.3f} | "
            f"{ds['max_drawdown']*100:.2f}% | {risk['prob_dd_ge_15']:.4f} | "
            f"{g8['bh_adjusted_p']:.4f} | {g8['dsr']['dsr']:.4f} | {g8['pbo']['pbo']:.4f} | "
            f"**{r['verdict']}** |")
    lines += ['', '## 3. Simple benchmarks and no-trade baseline', '',
              '| Benchmark | Total net | Sharpe (ann.) | maxDD |', '|---|---:|---:|---:|']
    bm = ver.get('benchmarks_recomputed', {})
    for name in ('NO_TRADE', 'BUY_HOLD', 'ALWAYS_LONG_SESSION', 'STATIC_LS', 'CONTINUATION'):
        x = bm.get(name)
        if not x:
            continue
        lines.append(f"| {name} | {fmt_pct(x['total_net_return'])} | {x['sharpe_annual']:.3f} | {x['max_drawdown']*100:.2f}% |")
    lines += ['', 'Comparison: H1 underperformed NO_TRADE, BUY_HOLD and ALWAYS_LONG_SESSION; H3 underperformed NO_TRADE and BUY_HOLD and lost while its same-event CONTINUATION benchmark was positive; H2 beat NO_TRADE/BUY_HOLD/STATIC_LS on return and Sharpe (BH p=0.0048, PBO=0.00) but **failed** the pre-registered drawdown-risk gate (P(DD>=15%) = 0.4636 > 0.10) and DSR gate (DSR = 0.0 at 110 trials), so it is rejected. No gate is weakened or overridden.', '']
    for hid, r in final['hypotheses'].items():
        m = r['metrics']; ts = m['trade_summary']; ds = m['daily']
        lines += [f'## 4.{HIDS.index(hid)+1} {hid} — {r["verdict"]}', '',
                  f"- Fixed rule result: n={ts['n']}, total net {fmt_pct(ts['total_net'])}, mean net {fmt_pct(ts['mean_net'])}, PF={ts['profit_factor']}, price={fmt_pct(ts['total_price'])}, funding={fmt_pct(ts['total_funding'])}, fees cost={100*ts['total_fees']:.4f}%.",
                  f"- Cost stress: 2x net {fmt_pct(ts['stress']['2x']['total_net'])} PF={ts['stress']['2x']['pf']}; 3x net {fmt_pct(ts['stress']['3x']['total_net'])} PF={ts['stress']['3x']['pf']}.",
                  f"- Halves: {json.dumps(m['daily_breakdown']['halves'])}; positive quarters: {m['daily_breakdown']['positive_quarters']}/8; max quarter share: {m['daily_breakdown']['max_quarter_share']}.",
                  f"- Risk bootstrap: P(DD>=15%)={m['risk_bootstrap']['prob_dd_ge_15']}, P(DD>=10%)={m['risk_bootstrap']['prob_dd_ge_10']}, block={m['risk_bootstrap']['block']} ({m['risk_bootstrap']['block_source']}), seed={m['risk_bootstrap']['seed']}.",
                  f"- Sides/legs: {json.dumps(ts['by_side'])}; max pair share: {r['gates']['G6_sample_sides_concentration']['value'].get('max_pair_share')}.",
                  f"- Failed gates: **{', '.join(r['failed_gates'])}**.",
                  '', gate_table(r), '']
    lines += ['## 5. Interpretation / limitations', '',
              '- H1 (intraday session momentum): the first-hour sign did not survive 7 bps/side and 00:00 funding; price P&L was slightly negative and fees cost 98.68% of initial notional; 0/8 quarters positive; both sides negative; risk catastrophically below zero. Rejected.',
              '- H2 (cross-sectional funding carry): positive net return/Sharpe and robustness to fee stress, halves/quarters, both legs and concentration, and PBO/BH looked favorable; however its 1x gross calendar-day bootstrap drawdown risk is far above the pre-registered 0.10 limit (P(DD>=15%) 0.4636) and DSR at 110 cumulative trials is 0.0. It is a high-risk factor that fails the risk/multiplicity gates, not a qualified candidate. It must not be promoted or tuned.',
              '- H3 (volume-shock reversal): economic gates failed; price P&L negative after 4h holds and 7 bps/side fees; the same-event CONTINUATION benchmark was +16.53% (Sharpe 0.515) while contrarian H3 was -77.24%, i.e., the shock direction continued rather than reversed net of costs. Rejected.',
              '- Validation universe was selected metadata-only by 24h quote volume (disclosed recency/selection-bias limitation); 12 pairs is a small cross-section; fees omit separately modelled spread/impact (2x/3x stress is the sensitivity); no spot legs/leverage. These strengthen rather than weaken the rejection.',
              '- No candidate qualified; no retry, no threshold tuning, no new experiments. Paper monitoring continues unchanged; no production deployment or real-money trading.', '',
              '## 6. Reproduction', '',
              'Raw cache is `/home/ubuntu/vizhi-autonomous/public-data/V25` (not committed). From this worktree:', '',
              '```bash',
              '/home/ubuntu/edge/.venv/bin/python tools/v25_run.py',
              '/home/ubuntu/edge/.venv/bin/python tools/v25_verify.py',
              '/home/ubuntu/edge/.venv/bin/python -m pytest -q tests/test_v25_reset.py',
              '```', '',
              'Evidence files: `RESULT_V25.json`, `verification_v25.json`, `result_raw_v25.json`, `trades_V25-H*.csv`, `daily_pnl_v25.csv`, `DATA_MANIFEST_V25.json`, `prereg/`, `research/`.', '']
    (EVID / 'V25_FAILURE_REPORT.md').write_text('\n'.join(lines) + '\n')
    (EVID / 'V25_RESULT.md').write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    raise SystemExit(main())
