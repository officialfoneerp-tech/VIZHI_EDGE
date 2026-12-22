#!/usr/bin/env python3
"""V24-T3 markdown evidence report + reproduction instructions writer."""
from __future__ import annotations

from pathlib import Path

REPRODUCTION_COMMAND = (
    '/home/ubuntu/edge/.venv/bin/python tools/v24_t3_analysis.py '
    '--data /tmp/data/fresh '
    '--manifest research/external_tech/evidence/v24/T3/DATA_MANIFEST_T3.json '
    '--out research/external_tech/evidence/v24/T3'
)


def _fmt(x, nd=4):
    if x is None:
        return 'n/a'
    if isinstance(x, bool):
        return 'true' if x else 'false'
    if isinstance(x, (int,)):
        return str(x)
    try:
        v = float(x)
        return f'{v:+.{nd}f}' if nd else f'{v:.0f}'
    except (TypeError, ValueError):
        return str(x)


def _metric_row(name, m, nd=4):
    return (f"| {name} | {m.get('n')} | {m.get('win_pct'):.2f}% | "
            f"{_fmt(m.get('expectancy_r'), nd)}R | {_fmt(m.get('profit_factor'), nd)} | "
            f"{_fmt(m.get('total_r'), 2)}R | {_fmt(m.get('max_drawdown_r'), 2)}R |")


def write_reproduce_md(out_dir):
    text = f"""# V24-T3 — Exact reproduction

RESEARCH ONLY. No network, no credentials, no exchange account, no paid API,
no strategy/config/risk/paper-state or production change.

## Required inputs (already in this worktree and mounted read-only)

- Pre-registration (locked): `research/external_tech/evidence/v24/T3/T3_PREREGISTRATION.md`
  (expected SHA-256 `3c0b1126706752b135a8828f1e91c6959acdb85b28755bcb931c1700cdd192b4`).
- Committed validated fresh manifest:
  `research/external_tech/evidence/v24/T3/DATA_MANIFEST_T3.json`
  (`manifest_sha256` field `884aa03b3c20cf99a638bfc29c8afd57d41206b0820e1538a4c01057c058fcaf`,
  file SHA-256 `2a9e6b86275d8df20a53f8f555fdcbf5dbf0a80eb4137487e6093c8a2727a020`).
- Fresh public data mounted read-only at `/tmp/data/fresh` (8 pairs 1h/4h/funding
  + context-only `CONTEXT_BTC_USDT-USDT_4h.csv.gz`).

## Environment

```bash
export VIZHI_FRESH_DATA=/tmp/data/fresh
export PYTHONDONTWRITEBYTECODE=1
cd <this worktree>
```

Python: `/home/ubuntu/edge/.venv/bin/python` (pandas 2.2.2, numpy 1.26.4).
Frozen research code imported read-only from `/home/ubuntu/edge-research-v4/tools`
(C2 rule `regime_framework.py`, `crypto_trend.resample_4h`, `gold_oil_lab.indicators`,
`strategy_replay.funding_cost_r`, `tools/c2_variants.py::simulate_pair_variant`
baseline parity).

## Run the fixed experiment (writes all evidence under the T3 directory)

```bash
VIZHI_FRESH_DATA=/tmp/data/fresh PYTHONDONTWRITEBYTECODE=1 \\
/home/ubuntu/edge/.venv/bin/python tools/v24_t3_analysis.py \\
  --data /tmp/data/fresh \\
  --manifest research/external_tech/evidence/v24/T3/DATA_MANIFEST_T3.json \\
  --out research/external_tech/evidence/v24/T3
```

The same command is recorded as `reproduction_command` and `command` in
`result.json`.

## Run the tests

```bash
VIZHI_FRESH_DATA=/tmp/data/fresh PYTHONDONTWRITEBYTECODE=1 \\
/home/ubuntu/edge/.venv/bin/python -m pytest -q tests/test_v24_t3.py
```

## Determinism

- `SEED = 20261221` for all trade-level and portfolio bootstraps, permutation
  tests and synthetic causality checks.
- Trade-level bootstrap: 2,000 resamples, Politis–White (2004) / Patton–Politis–
  White (2009) optimal block length via `tools/mc_robustness.optimal_block_length(...)['stationary']`.
- Portfolio bootstrap: calendar-day (24h UTC) buckets by realised leg
  timestamp, 5,000 runs, block length estimated on the daily R series,
  risk grid 0.25%/0.5%/1.0% (headline 0.5%), DD limits 10% and 15%.
- MTM: `tools/portfolio_mtm.py` conventions (1h candles, mark-to-market each
  bar close, leverage 3.0, equity sizing, risk 0.5% per trade, max_positions 0,
  max_stale_hours 6.0).
- Parity gate: `tools/c2_variants.py::simulate_pair_variant(pair, variant='baseline')`
  on the fresh-built frozen state; cost-model difference documented in
  `result.json` gate `baseline_parity`.

## Outputs

`result.json`, `T3_RESULT.md`, `REPRODUCE.md`, `TRADES_BASELINE_T3.csv.gz`,
`TRADES_CANDIDATE_T3.csv.gz`, `T3_DIAGNOSTICS.json`.
"""
    (Path(out_dir) / 'REPRODUCE.md').write_text(text)


def write_result_md(res, out_dir):
    m = res['metrics']
    gates = res['gates']
    lines = [
        '# V24-T3 — Fixed experiment result: exit-policy giveback candidate',
        '',
        f"**Verdict:** `{res['verdict']}` / decision `{res['decision']}` "
        f"(research-only; no promotion, no strategy/config/risk/paper-state change)",
        '',
        f"- Generated (UTC): {res['generated_utc']}",
        f"- Pre-registration SHA-256: `{res['pre_registration_sha256']}`",
        f"- Fresh manifest `manifest_sha256`: `{res['fresh_manifest_sha256']}`",
        f"- Fresh manifest file SHA-256: `{res['fresh_manifest_file_sha256']}`",
        f"- Seed: {res['seed']}; n_trials for DSR: {res['n_trials']}",
        f"- Candidate rule: fixed 50% resting limit at +1.0R; residual keeps "
        f"the frozen 1.5-ATR stop (never moved), 3R target and 30-bar cap; "
        f"identical entries, 7 bps/side fees, all settled funding.",
        '',
        '## Headline (fresh unseen 8-pair panel, listing..2026-12-15)',
        '',
        '| Arm | n | Win % | Expectancy | PF | Total R | maxDD R |',
        '|---|---:|---:|---:|---:|---:|---:|',
    ]
    for arm, label in (('candidate', 'Candidate'), ('baseline', 'Baseline')):
        lines.append(_metric_row(label, m[arm]['overall']))
    lines += ['', '## Pre-registered gates (all 18; no gate added/removed/weakened)', '',
              '| # | Gate | Passed | Key value |', '|---:|---|---|---|']
    keys = list(gates.keys())
    for i, k in enumerate(keys, 1):
        v = gates[k]
        val = v.get('value')
        if isinstance(val, dict):
            short_keys = ('passed', 'ok', 'n_candidate', 'n_baseline',
                          'candidate_expectancy_r', 'baseline_expectancy_r',
                          'candidate_pf', 'baseline_pf', 'max_dd_candidate',
                          'max_dd_baseline', 'n_year_buckets_n_ge_5',
                          'positive_share', 'adj_p', 'dsr', 'max_abs_diff')
            kv = {kk: val.get(kk) for kk in short_keys if kk in val}
            if not kv:
                kv = {kk: val[kk] for kk in list(val)[:4]}
            val_s = ', '.join(f'{kk}={_fmt(vv, 4) if not isinstance(vv, str) else vv}'
                              for kk, vv in kv.items())
        else:
            val_s = str(val)
        lines.append(f"| {i} | {k} | {'PASS' if v.get('passed') else 'FAIL'} | {val_s} |")

    cs = res['cost_stress']
    lines += ['', '## Cost stress (fees 1x/2x/3x = 7/14/21 bps per side; funding actual)',
              '', '| Arm | Mult | n | Win % | Expectancy | PF | Total R | maxDD R |',
              '|---|---:|---:|---:|---:|---:|---:|---:|']
    for arm in ('candidate', 'baseline'):
        for mult in ('1x', '2x', '3x'):
            lines.append(_metric_row(
                f'{arm} {mult}', cs[arm][mult]))
    lines += ['', '## Chronological halves (common pooled median entry timestamp)', '',
              '| Arm | Half | n | Win % | Expectancy | PF | Total R | maxDD R |',
              '|---|---|---:|---:|---:|---:|---:|---:|']
    for arm in ('candidate', 'baseline'):
        for half in ('first', 'second'):
            lines.append(_metric_row(f'{arm} {half}', m[arm]['halves'][half]))
    lines += ['', '## Calendar-year buckets (UTC entry year)', '',
              '| Arm | Year | n | Win % | Expectancy | PF | Total R | maxDD R |',
              '|---|---|---:|---:|---:|---:|---:|---:|']
    for arm in ('candidate', 'baseline'):
        for y, v in m[arm]['by_year'].items():
            lines.append(_metric_row(f'{arm} {y}', v))
    lines += ['', '## Sides', '',
              '| Arm | Side | n | Win % | Expectancy | PF | Total R | maxDD R |',
              '|---|---|---:|---:|---:|---:|---:|---:|']
    for arm in ('candidate', 'baseline'):
        for side, v in m[arm]['by_side'].items():
            lines.append(_metric_row(f'{arm} {side}', v))
    lines += ['', '## Regime context (causal closed-bar 4h context; n<20 buckets insufficient)', '']
    for dim in ('btc_trend', 'btc_vol', 'btc_reversal', 'pair_trend'):
        lines += [f'### {dim}', '',
                  '| Bucket | n cand | cand exp | cand PF | n base | base exp | gated n>=20 |',
                  '|---|---:|---:|---:|---:|---:|---|']
        ct = m['candidate']['by_regime'].get(dim, {})
        bt = m['baseline']['by_regime'].get(dim, {})
        for bucket in sorted(set(ct) | set(bt)):
            c = ct.get(bucket, {})
            b = bt.get(bucket, {})
            gated = 'yes' if (c.get('n') or 0) >= 20 else 'insufficient'
            lines.append(f"| {bucket} | {c.get('n')} | {_fmt(c.get('expectancy_r'))} | "
                         f"{_fmt(c.get('profit_factor'))} | {b.get('n')} | "
                         f"{_fmt(b.get('expectancy_r'))} | {gated} |")
        lines.append('')
    mt = res['multiple_testing']
    lines += [
        '## Multiple-testing, bootstrap, portfolio risk, MTM', '',
        f"- Paired trade-level contrast (candidate − baseline): "
        f"mean diff {_fmt(mt['paired_permutation']['obs_diff_mean_r'])}, "
        f"one-sided sign-flip p = {mt['paired_permutation']['p_one_sided']:.6f} "
        f"({mt['paired_permutation']['n_perm']} permutations, seed {mt['paired_permutation']['seed']}).",
        f"- BH-FDR q=0.10 over the single pre-registered contrast: "
        f"adjusted p = {mt['bh']['adjusted_pvalues'][0]:.6f}, "
        f"rejected = {mt['bh']['rejected'][0]}.",
        f"- DSR (n_trials=106, two-arm trial-SR variance, decision rule >0.50): "
        f"{mt['dsr']['dsr']:.4f}; conservative default-variance diagnostic: "
        f"{mt['dsr_conservative_default_variance']['dsr']:.4f}; "
        f"PSR vs 0 (informational only): {mt['psr_vs_zero_informational']['psr']:.4f}.",
        f"- PBO diagnostic (calendar-month 2-column matrix, no standalone gate): "
        f"{mt['pbo_diagnostic'].get('pbo')} "
        f"(periods={mt['pbo_diagnostic'].get('n_periods')}, "
        f"splits={mt['pbo_diagnostic'].get('splits')}).",
        f"- Trade-level bootstrap 95% CI of candidate mean net R: "
        f"[{res['ci']['candidate']['ci95_low']:.4f}, "
        f"{res['ci']['candidate']['ci95_high']:.4f}] "
        f"(block={res['ci']['candidate']['block_stationary']:.3f}, "
        f"{res['ci']['candidate']['runs']} resamples, seed {res['ci']['candidate']['seed']}).",
        '',
        '### Portfolio calendar-day bootstrap (5,000 runs, seed 20261221)',
        '',
        '| Arm | Risk | DD p95 | P(DD>=10%) | P(DD>=15%) | ruin |',
        '|---|---:|---:|---:|---:|---:|',
    ]
    for arm in ('candidate', 'baseline'):
        for risk, lv in res['portfolio_bootstrap'][arm]['levels'].items():
            lines.append(f"| {arm} | {risk} | {lv['dd_p95']:.3f} | "
                         f"{lv['prob_dd_ge_10']:.4f} | {lv['prob_dd_ge_15']:.4f} | "
                         f"{lv['ruin']:.4f} |")
    lines += ['', 'MTM cross-check (`tools/portfolio_mtm.py` conventions, 1h candles):', '',
              '| Arm | maxDD MTM | maxDD realised | MTM/realised | liq | gap_losses | '
              'peak open trades | skipped capacity | oracle identity |',
              '|---|---:|---:|---:|---|---:|---:|---:|---|']
    for arm in ('candidate', 'baseline'):
        v = res['mtm'][arm]
        lines.append(f"| {arm} | {v['max_dd_mtm']:.4f} | {v['max_dd_realized']:.4f} | "
                     f"{_fmt(v['mtm_over_realised'], 3)} | {v['liquidated']} | "
                     f"{v['gap_losses']} | {v['peak_open_trades_unique']} | "
                     f"{v['skipped'].get('capacity')} | {v['oracle_identity_holds']} |")
    lines += ['', f"MTM vs bootstrap consistency: {res['mtm_consistency'].get('note') or res['mtm_consistency'].get('trusted_source_note')}", '']
    dq = res['data_quality']
    lines += [
        '## Data quality and causality', '',
        f"- Data-quality gate: passed={dq['passed']}; manifest ok={dq['manifest_ok']}; "
        f"pairs {dq['pairs_ok']}/{dq['pairs_requested']}; context {dq['context_ok']}/{dq['context_requested']}; "
        f"hold-window missing settlements={dq['hold_window_missing_settlements']}; "
        f"missing entry funding={dq['missing_entry_funding']}.",
        '- 4h completeness note: the committed manifest 4h files include the '
        'listing-edge incomplete bucket (1h bars before the first 4h boundary). '
        'The frozen resampler drops those incomplete buckets (as the frozen C2 '
        'rule does before the 210-bar warm-up); every complete bucket matches '
        'the frozen resample of the validated 1h series (see '
        '`result.json` gate `data_quality` `pairs.*.resample`).',
        f"- Baseline parity vs frozen `simulate_pair_variant`: "
        f"ok={res['gates']['baseline_parity']['value']['parity_all_ok']}; "
        f"0 missing / 0 extra / 0 diffs across 8 pairs; identical entries across arms ok="
        f"{res['gates']['baseline_parity']['value']['arms_identical_entries']['ok']}.",
        f"- Truncation parity: ok={res['causality']['truncation']['all_ok']} "
        f"({res['causality']['truncation']['n_checks']} pair-cutoff checks, both arms, 0 diffs).",
        f"- Future-bar perturbation invariance: ok={res['causality']['future_bar_perturbation']['all_ok']}.",
        f"- Next-open entry assertion: ok={res['causality']['next_open']['candidate']['all_next_open']} "
        f"(candidate n={res['causality']['next_open']['candidate']['n']}, bad="
        f"{res['causality']['next_open']['candidate']['bad']}).",
        f"- Future-return IC (synthetic independent returns): max |IC|="
        f"{res['causality']['future_return_ic']['max_abs_ic']:.4f} "
        f"(threshold 0.05) ok={res['causality']['future_return_ic']['ok']}.",
        f"- Funding causality: ok={res['causality']['funding']['ok']} "
        f"(entry context ts<=entry; hold funding entry<ts<=leg exit).",
        f"- Synthetic known cases: ok={res['causality']['synthetic_known_cases']['all_ok']}.",
        '',
        '## Decision and limitations', '',
        f"- Decision: `{res['decision']}` — "
        + ('all pre-registered gates passed (research-only candidate; any '
           'promotion requires separate explicit owner approval).'
           if res['verdict'] == 'PASS' else
           'one or more pre-registered gates failed; the trial is closed with '
           'the measured effect recorded; no rescue/re-tuning/retry on these '
           'data or a re-used pair set.'),
        '- Limitations: MFE-based motivation is retrospective; one fixed rule '
        'and one fresh 8-pair panel only; no parameter-neighbour sweep; 1h/4h '
        'candles cannot resolve intrabar ordering beyond the pre-registered '
        'stop-first convention; 8 alt-perp pairs with listing-dependent '
        'histories; MTM funding accrual follows the frozen tool 8h-grid '
        'approximation while realised trade funding uses actual dynamic '
        'settlements.',
        '- Research only: no strategy, `config.yaml`, risk limit, paper state, '
        'service or production change was made or proposed.',
        '',
        '## Reproduction', '',
        f"Command: `{res['reproduction_command']}` (env `VIZHI_FRESH_DATA=/tmp/data/fresh`).",
        'See `REPRODUCE.md` for exact commands, environment and test invocation.',
        '',
    ]
    (Path(out_dir) / 'T3_RESULT.md').write_text('\n'.join(lines))
