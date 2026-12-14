# STRATEGY EXPERIMENT LEDGER — V17 (2026-12-14)

Every experiment is registered before it is run, with the metric, data window,
costs, split and gate fixed in advance. A variant is accepted for further paper
work only when its own pre-registered gates pass; a positive full-window number
alone is never enough. Unsuccessful experiments are recorded with the same care
as successful ones.

**Environment.** Base commit `cbf4dee` (independently accepted V16.7), research
worktree `research/strategy-v5`, staging-only deployment of `cbf4dee` verified
at 2026-12-14T16:22Z. All replays use the shipped strategy code and
`config.yaml` unchanged. Costs: 0.07 %/side (0.05 % taker + 0.02 % slippage)
plus settled funding, entry at the next 1 h open after a closed signal bar.

**Data.** Binance USD-M 1 h candles and settled funding (public, keyless),
cached under `/tmp/ve-qual`; C2 uses its frozen 4 h research data; gold/oil uses
the venue's own 4 h contracts. Every window requires full bars and funding
coverage ≥ 98 % of the window (a defect where a shorter cache was reused is
recorded as V17-M01 and fixed before any result below).

**Gates (fixed before any run).**

1. Positive net expectancy after fees and funding in the full window **and** in
   the calendar holdout.
2. Profit factor ≥ 1.15 in the full window.
3. Bootstrap `P(expectancy ≤ 0) ≤ 0.10` (stationary bootstrap, 1 % risk).
4. At least 60 % of the tested robustness cuts (windows, folds, pairs)
   positive.
5. No parameter chosen from the final holdout.

Status vocabulary: `BASELINE`, `SUPPORTED`, `REJECTED`, `INSUFFICIENT`.

---

## V17-M01 — funding coverage defect in the qualification harness

| Field | Value |
|---|---|
| Weakness | a funding cache written by a 30-day run was silently reused by 365-day runs for BTC/ETH/SOL (90 events instead of 1,095), and `validation_ok` stayed true |
| Hypothesis | n/a — correctness defect |
| Finding | the 365-day baseline under-charged funding for 3 of 10 pairs; the report's "complete funding" claim was false for those pairs |
| Fix | `funding_coverage()` requires ≥ 98 % endpoint span **and** ≥ 98 % event-count coverage (audit A1-F1: a 4-of-541 endpoint-only cache passed the span test); a short cache is refetched; `validation_ok` requires complete funding for every pair **and** every requested pair to load (audit A1-F2) |
| Decision | **FIXED before any result below**; the affected V16.5 tables are superseded by V17 baselines |

## V17-B — reproducible baselines

| ID | Stream | Windows | Cost / data | Result | Decision |
|---|---|---|---|---|---|
| B-SD1 | Supply & Demand V1 | 90/180/365 d (730 d pending) | Binance 20 pairs (365 d = 10 pairs), fees+funding | 90 d −0.147 R (PF 0.81); 180 d −0.150 R (n=293); 365 d −0.257 R (PF 0.68, n=290) | BASELINE (negative) |
| B-SD2 | Supply & Demand V2 | same | same | 90 d −0.352 R; 365 d −0.298 R (PF 0.57) | BASELINE (negative) |
| B-SDU | Supply & Demand Unified | same | same | 90 d −0.549 R; 365 d −0.196 R (PF 0.70) | BASELINE (negative) |
| B-ADP | Adaptive Pro | 90/180/365 d | same | 90 d +0.326 R (PF 1.49); 180 d +0.542 R (PF 1.91, n=89); 365 d +0.737 R (PF 2.17, n=97) | BASELINE (positive) |
| B-C2 | C2 trend pullback | 30–730 d | frozen 4 h simulator, 8 pairs, commission+spread+impact+funding | 365 d +0.126 R (PF 1.21, n=391); 730 d +0.061 R | BASELINE |
| B-GOLD | Golden Oil | 365 d + all-time | venue 4 h contracts, TP 6 %/SL 3 %, funding screen | positive every instrument (see V17-GOLD); n=20–27 per instrument per year | BASELINE (small n) |

The 30/90/180/365 d windows were regenerated under the fixed funding contract;
730 d is pending for the crypto books (C2 has its 730 d window). `win30.json`
and `win90.json` carry the pair-count fields natively; `win180.json` and
`win365.json` were generated just before those two fields were added and are
not rewritten — `coverage_audit.json` re-evaluates all four under the current
gate (20/20 pairs for 30/90/180, 10/10 for 365; minimum event coverage
99.4–100 %; all pass). The tables are in
`research/external_tech/evidence/strategy/`.

## V17-F — feature conditioning study

**Pre-registration.** Features computed at the entry bar's close only
(`feature_conditioning.py`); 70/30 calendar split; BH-FDR across the whole
feature×bucket family; a feature is only a candidate filter when it improves
expectancy by ≥ 0.10 R in both halves with a corrected q < 0.10.

| ID | Feature family | Result | Decision |
|---|---|---|---|
| F-1 | 4h structure (EMA50/200 + slope) | S&D: no material improvement (−0.257 → −0.242 R); Adaptive: 0.737 → 0.917 R but the filter is already enforced by the shipped trend gate | **No incremental value for S&D; redundant for Adaptive** |
| F-2 | BTC 4h structure | Adaptive 0.737 → 1.028 R (n=77); C2 +0.120 → +0.075 R (no help) | **Candidate for Adaptive only** (tested as V17-ADP2; not material) |
| F-3 | ATR% / volume z / distance from EMA20 | no *positive* bucket passed FDR; the family's single FDR survivor is negative (Adaptive atr_pct 0.4–0.8 %: n=16, −0.880 R, q=0.0019, holdout −1.20 R) | REJECTED as filters (the negative bucket is noted, not turned into a rule) |
| F-4 | Funding at entry (side-adjusted carry) | C2 positive-carry bucket: IS +0.292 R vs −0.165 R, uncorrected p=0.035, **BH q=0.61** on the in-sample half (the first run tested the pooled stream and overstated it; corrected per audit A2-F1) | **Not an FDR discovery**; carried to a direct variant test (V17-C2F) |
| F-5 | Correlation with BTC (60 h) | no bucket passed FDR | REJECTED |
| F-6 | Hour of day | no bucket passed FDR | REJECTED |

**Correction (audit A2-F1).** The first version computed p-values and the BH
family on all rows (in-sample + holdout); the code now computes them on the
in-sample half only, and all feature JSONs were regenerated. After that change
**no bucket that would improve a strategy survives FDR**, including C2 funding;
the family's one FDR survivor is the negative Adaptive low-ATR bucket above.

**Correction recorded.** The first F-1/F-2 run resampled the higher timeframe
including the still-forming bucket, which is look-ahead. The study was fixed to
use only buckets whose close is ≤ the decision time, and every number above is
from the corrected run. The mislabelled "mixed regime" edge disappeared once
the leak was removed — a useful reminder that feature studies need the same
causality proof as strategies.

## V17-SD — why Supply & Demand loses, and retirement

| Field | Value |
|---|---|
| Diagnosis | 365 d: 290 trades, 70 % stopped at −1.14 R, 30 % at +1.83 R; break-even win rate is 38.4 %, actual 29.7 %. Losses concentrate in longs (−0.399 R) and in up/flat regimes (−0.424 / −0.372 R). No entry-time feature (structure, BTC, ATR, volume, funding, hour, correlation) improves expectancy in both halves after correction. |
| Hypothesis tested | stricter 4h structure would remove the losers — it removes only 27 % of trades and leaves −0.242 R |
| Prior art | V2, Unified, rejection-confirmed (SD-RJ), quality scores and BOS confirmation were all rejected earlier; nothing in this cycle contradicts those results |
| Decision | **REJECTED — retire V1/V2/Unified from research promotion.** Further parameter search on the same entry logic has no prior probability of success; a future attempt needs a different mechanism (e.g. order-flow based entry), not another filter |

## V17-ADP — Adaptive Pro variants

| ID | Variant | Hypothesis | Result | Decision |
|---|---|---|---|---|
| ADP1 | `strict_trend` (pair 4h EMA50>EMA200 + slope) | remove mixed-structure trades | committed 10-pair 365 d run (`adaptive_strict_trend_365.json`): n=87, +0.887 R, PF 2.49, holdout +0.428 (vs baseline n=97, +0.737, PF 2.17, +0.388). The 5-pair/90-day probe had shown no effect; over a year it drops 10 trades | **REJECTED as not material**: +0.15 R in-sample but only +0.04 R out of sample (n=46) — same conclusion as ADP2 |
| ADP2 | `btc_strict` (BTC 4h EMA50/200 structure) | the shipping BTC filter (ADX≥35 + 7-day direction) misses slow BTC structure | n=88, +0.829 R, PF 2.38, holdout +0.411 (vs +0.737 / 2.17 / +0.388 baseline) | **REJECTED as not material** (+0.09 R from 9 trades) |
| ADP3 | `funding_tailwind` (side-adjusted settled funding ≥ 5 bp before entry) | funding carry identifies crowded, mean-reverting conditions | after fixing a pair-label bug (V17-A01): n=13 of 97, +1.173 R, PF 2.68, holdout −1.161 R on 4 trades | **REJECTED (too few trades, holdout negative)** |

## V17-C2F — C2 funding-tailwind filter

| Field | Value |
|---|---|
| Hypothesis | C2 shorts earn when longs pay funding; taking only trades whose settled funding is a tailwind (carry = −side × rate ≥ +0.00005) selects crowded, mean-reverting conditions and improves expectancy |
| Implementation | frozen C2 rule imported from `edge-research-v4`; the harness baseline reproduces `simulate_pair` **trade-for-trade (850 trades, 0 mismatches)** before any variant is judged |
| Data | 8 pairs, 4 h, Binance commission+spread+impact+settled funding, 2024-10 → 2026-12 |
| Result | 365 d: +0.334 R (PF 1.61, n=160) vs +0.126 R baseline; 730 d +0.284 R; OOS 90 d +0.715 R; P(E≤0) 1.8 %; all 8 pairs positive in 365 d |
| Fold disclosure | full-history span quarters (exit-month attribution): +0.274 / +0.079 / +0.195 / +0.455 — all positive. **365-day window quarters (entry attribution): +0.338 / +0.279 / −0.426 (n=25, PF 0.42) / +0.748** — the Jun–Sep 2026 quarter is negative (`c2_robustness.json`). Two different cuts, both reported |
| Composition (365 d) | keeps 141 shorts at +0.415 R; the 19 kept longs average −0.270 R |
| Sensitivity | monotone in the threshold: −0.5 bp +0.144 R (n=345) → 0 +0.106 (n=291) → +0.25 bp +0.313 (n=211) → +0.5 bp +0.334 (n=160) → +1.0 bp +0.720 (n=61); +2 bp produces no trades. A gradient, not a knife-edge |
| Decision | **SUPPORTED as a research candidate** — paper-forward only; no production change; the negative in-window quarter and the post-hoc short-only refinement are explicit |

## V17-C2T — C2 exit variants

| Variant | Result (365 d) | Decision |
|---|---|---|
| `trail_1.5` (ATR trail after +1 R) | +0.039 R (PF 1.08, n=514) vs +0.126 baseline; drawdown worse | **REJECTED** |
| `funding_trail` (filter + trail) | +0.220 R (PF 1.49) — worse than the filter alone | REJECTED (trail adds nothing) |

## V17-GOLD — executability, funding and instrument facts

| Field | Value |
|---|---|
| Weakness | the gold/oil lab closed shorts on PAXG, a spot token that cannot be shorted, and charged no funding |
| Instrument check | Gate `XAU/USDT:USDT` and `CL/USDT:USDT` perps exist and are active; Binance `XAU/USDT:USDT` and `CL/USDT:USDT` perps exist; `PAXG/USDT` is spot (long-only) |
| Correction | PAXG: 34 of 81 trades were non-executable shorts and are excluded; per-trade funding is charged where the venue publishes the holding window (Binance full history; Gate clamped to 180 days, 4–8 older trades flagged funding-unknown) |
| Result (executable, funding-adjusted, median fallback for pre-floor trades) | XAU Gate +0.529 R (n=20; excluding the 9 unknown-funding trades n=11, +0.172 R), XAU Binance +0.319 R (n=27), CL Gate +0.337 R (n=23; excluding 4: n=19, +0.471 R), CL Binance +0.267 R (n=24), PAXG long-only +0.669 R (n=47); doubled cost still positive everywhere |
| Decision | **INSUFFICIENT_EVIDENCE** (n < 30 per instrument-year); paper-only |
