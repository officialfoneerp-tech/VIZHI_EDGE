# V24-T2 — Result: C2/VOL funding-gate selection rework (COFG)

- Trial: `V24-T2` (research-only; no promotion; no strategy/config/risk/
  paper-state/service change)
- Verdict: **REJECT** (`decision = REJECTED_AT_DEV`)
- Seed: `20261221` (all bootstraps/permutations; Politis–White block lengths
  via `tools/mc_robustness.optimal_block_length`)
- Pre-registration SHA-256:
  `7e731420438de279eca5e674f6860cd6ad4498f04667ed4e90f99de0b6e68b65`
- Fresh manifest SHA-256:
  `09f91087bb7afb2737f61db84af6df458a028d779aa79e4cb53ac24b9b0a0c4e`
- Data: `/tmp/data/fresh` (read-only), 8 fixed unseen pairs,
  listing → `2026-12-15T00:00:00Z`; costs 7.0 bps/side + all settled funding
  strictly in `(entry, exit]`; no look-ahead; no parameter search.
- Command:
  `VIZHI_FRESH_DATA=/tmp/data/fresh /home/ubuntu/edge/.venv/bin/python tools/v24_t2_funding_gate.py --data /tmp/data/fresh --manifest research/external_tech/evidence/v24/T2/DATA_MANIFEST_T2.json --out research/external_tech/evidence/v24/T2 --seed 20261221 --arms c2,vol --gate c2_tailwind_5e-5,cofg_k90`
- Evidence: `result.json`, `statistics.json`, `quality_gate.json`,
  `trades/trades_t2_*.csv.gz` (+ `.json`), `REPRODUCE.md`,
  `tests/test_v24_t2.py` (12 passed).

## Fixed mechanism tested

Both frozen arms (C2 `trend_pullback`, VOL expansion) were replayed with the
frozen signal/exit/entry/cost/funding rules on the identical fresh data; only
the gate predicate changed. Baseline: `carry = −side·last_settled_rate ≥
+5e-5` (inclusive). Candidate **COFG**: admit iff `(SHORT and dev > 0)` or
`(LONG and dev < 0)` with `dev = rate[k*] − median(rate[k*−90 .. k*−1])`,
`k*` = last settlement with `ts ≤ D_i = signal_bar_ts + 4h`; `k* < 90`,
missing funding, and `dev == 0` reject fail-closed.

## Data quality, parity, causality

- `data_quality = true`: 8/8 pairs + context-only BTC 4h `ok`; 382,838 1h bars,
  95,715 4h bars, 50,939 funding rows; 0 missing/duplicate/misaligned/OHLC/
  NaN/non-positive; funding 0 misaligned/non-finite/duplicate, 0 missing 8h
  grid boundaries; all manifest SHA-256/rows re-verified; dynamic funding
  intervals counted (e.g. AXS 1h:208, 4h:1934, 8h:5654, other:0; other pairs
  8h only). Per-decision funding: 0 missing decisions and 0 warm-up rejections
  in all streams; every hold covered every expected settlement.
- `baseline_parity = true`: 16/16 frozen parity checks (8 pairs × 2 arms) with
  0 mismatches on pair/side/entry_ms/exit_ms/reason/entry/exit/risk0/bars and
  recomputed `r` (max abs diff 0.0); 32/32 truncation-parity checks at
  T* = 2025-12-15T00:00:00Z (0 diffs, crossings excluded and counted); all 6
  causality unit tests pass.

## Headline metrics (net of 7 bps/side + settled funding)

| Stream | n | win % | expectancy R | PF | total R | signed maxDD R |
|---|---:|---:|---:|---:|---:|---:|
| Baseline C2 | 1025 | 39.80 | 0.1324 | 1.2251 | 135.70 | −59.36 |
| Candidate C2 | 770 | 37.01 | 0.0765 | 1.1249 | 58.88 | −39.76 |
| Baseline VOL | 635 | 43.15 | 0.1657 | 1.3144 | 105.21 | −18.65 |
| Candidate VOL | 333 | 40.84 | 0.1682 | 1.3104 | 56.00 | −19.04 |
| Baseline pooled | 1660 | 41.08 | 0.1451 | 1.2570 | 240.90 | −52.84 |
| Candidate pooled | 1103 | 38.17 | 0.1042 | 1.1763 | 114.88 | −35.30 |

The candidate is net positive with PF ≥ 1.10 in every arm and pooled, and has
a shallower pooled/C2 drawdown, but it **loses to the frozen baseline on
expectancy and PF** in C2 and pooled (VOL expectancy is +0.0025 R, PF is
−0.0040 lower and maxDD slightly deeper). Signed maxDD convention:
`min(run − running_max) ≤ 0`; "no worse" = signed candidate ≥ signed baseline.

## Gate table (all pre-registered, none changed after results)

| Gate | Passed | Value summary |
|---|---|---|
| `data_quality` | true | 8/8 pairs + BTC `ok`, 0 defects, manifest hashes verified |
| `baseline_parity` | true | 16/16 parity, 32/32 truncation, 6/6 causality |
| `adequacy` | true | pooled 1103, arm A 770, arm B 333 (all ≥ 40) |
| `arm_c2_return` | false | exp>0, PF 1.1249≥1.10, maxDD no worse; exp 0.0765 < 0.1324, PF 1.1249 < 1.2251 |
| `arm_vol_return` | false | exp>0, PF≥1.10, exp 0.1682 > 0.1657; PF 1.3104 not > 1.3144 (strict), maxDD −19.04 < −18.65 (worse) |
| `pooled_return` | false | exp 0.1042 > 0, PF 1.1763 ≥ 1.10; exp 0.1042 < 0.1451, PF 1.1763 < 1.2570 |
| `year_stability` | false | 4/7 (57.1 %) buckets with n≥5 positive (2020 −5.42, 2021 +24.56, 2022 +2.53, 2023 −1.12, 2024 −1.81, 2025 +34.94, 2026 +61.22 R) |
| `chronological_halves` | false | cand pooled halves 0.0521 / 0.1563 R < baseline 0.0961 / 0.1942 R; C2 candidate first half −0.0177 R < 0 |
| `regime_context` | false | all btc_trend buckets n≥20 positive (bear 0.1234, bull 0.0702, range 0.1068), but `range` is 0.089 R worse than baseline 0.1959 (> 0.05) |
| `side_metrics` | false | pooled candidate LONG n=351 exp −0.0569 R; SHORT n=752 exp +0.1794 R |
| `mechanism_short_share_reduced` | true | SHORT share C2 87.61→65.06 %, VOL 91.18→75.38 %, pooled 88.98→68.18 % (−20.80 pp) |
| `cost_stress` | true | pooled cand 2×: exp 0.0733 PF 1.120; 3×: exp 0.0424 PF 1.067; C2 2× 0.0453/1.072, 3× 0.0141/1.022; VOL 2× 0.1381/1.246, 3× 0.1079/1.187 |
| `ci_positive` | false | trade-level CI95 low: pooled −0.0049, C2 −0.0569, VOL +0.0020; paired daily diff mean −0.0565, CI95 low −0.1283 |
| `multiple_testing` | false | BH q=0.10 raw p A 0.7807 / B 0.4909 / pooled 0.7619, all adjusted 0.7807; DSR N=105 (trial_sharpes 0.0858/0.1144/0.0499/0.1130) = 0.3857 < 0.50; conservative default-variance DSR 0.0 |
| `pbo_diagnostic` | false | CSCV PBO 0.7429 > 0.50 (74 monthly periods × 4 streams, 8 splits) |
| `portfolio_risk` | true | 0.5 % risk: P(DD≥15 %) cand 0.8004 ≤ base 0.9846 (headline); P(DD≥10 %) 0.9906 vs 1.000; risk grid 0.25/0.5/1.0 % reported; MTM maxDD 19.85 % ≤ 27.18 %; MTM/realised 1.205 vs 1.103; exits < −1 R 572 vs 841 |
| `independent_reproduction` | true | local recomputation from committed CSVs max abs diff 1.42e-14; pre-registration SHA unchanged (reviewer rerun is a separate step) |

## Interpretation and honesty notes

- The falsifiable mechanism prediction **M1 is confirmed** (accepted-stream
  SHORT share lower in both arms and by 20.80 pp pooled), so the gate does
  de-couple carry from the structural short tilt. However, the profitability,
  stability, side, regime, confidence-interval and multiple-testing gates all
  fail; the candidate is not an improvement over the frozen baseline on this
  fresh unseen panel. The trial is therefore **REJECTED_AT_DEV**; nothing is
  re-tuned, re-run or rescued, and no binding rejection is re-opened.
- Candidate net expectancy remains positive and survives 2×/3× fees, and
  drawdown/risk gates pass, but improvement over baseline, LONG-side
  positivity, year/halves stability, regime robustness, bootstrap CI and
  DSR/PBO/BH evidence do not.
- Limitations: listing histories differ by pair; dynamic 1h/4h/8h funding
  intervals; 4h bar resolution (1h bars only for descriptive MFE/MAE and MTM);
  R-unit metrics with fixed 0.5 % risk conventions; PBO with 4 streams is a
  weak estimate (acknowledged pre-registered caveat); no decay/sequential claim
  is made. Any further test of this family needs a new pre-registration and
  fresh data; any promotion needs separate explicit owner approval.
