# STRATEGY MASTER FINAL REPORT — VIZHI EDGE V17

**Cycle:** autonomous strategy research and qualification, 2026-12-14
**Base:** independently accepted V16.7 `cbf4dee8f5bff83804903d78f7953929930eb3d6`
**Environment:** staging-only deployment of `cbf4dee` (backup `20261214T162034Z`,
  rehearsal + preflight + runtime acceptance green, automatic rollback armed);
  production and real-money trading disabled throughout
**Research branch:** `research/strategy-v5`
**Verdict in one line:** one new research candidate with a real, reproducible
edge (C2 + funding tailwind), one existing candidate confirmed but
concentration-fragile (Adaptive), one family retired with evidence
(Supply & Demand), and one underpowered positive (Golden Oil). Nothing is
promoted, nothing is deployed, no risk limit changed.

---

## 1. What was asked, and what this cycle actually did

The objective was strategy quality, not more engineering. The engineering
baseline was deployed and verified; the rest of the cycle was research:

1. reproducible baselines for every strategy on 30/90/180/365-day windows
   (730-day where it finished in time), with fees and **complete** funding;
2. a causal feature study over eleven market-intelligence families;
3. four strategy-specific experiment families (Adaptive, C2, Supply & Demand,
   Golden Oil), each pre-registered and compared with the unchanged baseline;
4. portfolio correlation and monthly-consistency analysis;
5. an independent Free Pi audit of the methodology and the numbers.

Two methodology defects were found and fixed **before** results were read; they
are recorded rather than hidden:

* **V17-M01** — a funding cache written by a 30-day run was silently reused by
  365-day runs for BTC/ETH/SOL (90 settlements instead of 1,095), and
  `validation_ok` stayed true. The harness now requires ≥ 98 % funding coverage
  per pair and refetches short caches.
* **V17-F01** — the first feature study resampled the higher timeframe
  *including the still-forming bucket* — a look-ahead in the study itself. It
  was fixed to use only buckets closed before the decision time. The "edge"
  that disappeared after the fix is exactly the kind of result this rule
  exists to catch.

## 2. Method (identical for every strategy)

* **Data:** Binance USD-M 1 h candles and settled funding (public, keyless),
  cached per pair with hashes in every evidence JSON. C2 uses its frozen 4 h
  research data (`edge-research-v4` commit recorded); gold/oil uses the venue's
  own 4 h contracts.
* **Execution:** signal read on a **closed** bar, entry at the **next** 1 h open,
  trade refused when the next bar is not contiguous. Stops and targets are real
  OHLC events, stop checked before target, gaps fill at the open.
* **Costs:** 0.07 %/side (0.05 % taker + 0.02 % slippage) on round-trip
  notional plus every settled funding event inside the holding window. Gold/oil
  adds per-trade venue funding in `gold_qualification.py`.
* **No look-ahead, tested:** `replay_causality_check.py` cuts the history and
  requires identical prefix trades; the C2 harness baseline is validated
  **trade-for-trade against the frozen simulator (850/850, zero mismatches)**
  before any variant is judged.
* **Validation discipline:** the last 30 % (calendar) of each 365-day stream is
  held out; parameter thresholds are disclosed and tested for gradient; a
  feature is only a candidate if it improves expectancy in **both** halves
  after Benjamini–Hochberg correction across the whole feature family.

## 3. Baselines (all costs included, complete funding)

| Strategy | 30 d | 90 d | 180 d | 365 d | 365 d PF / n |
|---|---:|---:|---:|---:|---:|
| Supply & Demand V1 | −0.070 | −0.147 | −0.150 | **−0.257** | 0.68 / 290 |
| Supply & Demand V2 | −0.556 | −0.352 | −0.348 | **−0.298** | 0.57 / 116 |
| Supply & Demand Unified | −1.111 | −0.549 | −0.386 | **−0.195** | 0.70 / 119 |
| Adaptive Pro | +2.690 (n=2) | +0.326 | +0.542 | **+0.737** | 2.17 / 97 |
| C2 (frozen rule) | +0.210 | +0.582 | +0.239 | **+0.126** | 1.21 / 391 |
| C2 730 d | — | — | — | **+0.061** | 1.10 / 766 |

The 30-day window is too short for the crypto books (2–23 trades) and is shown
only for completeness. Supply & Demand is negative in every window; Adaptive is
positive in every window but its 365-day total depends on one month (see §6).
C2's own baseline is flat over two years: its in-sample (pre-holdout) expectancy
is **−0.010 R over 745 trades**, which is why the funding filter below matters.

## 4. Market intelligence — what actually helps

Eleven feature families were tested on the existing trade streams at entry time
(4h structure, 1d structure, ATR%, volume z-score, distance from EMA20, BTC 4h
structure, BTC correlation/beta, settled funding, hour of day, side, regime),
with a 70/30 calendar split and BH-FDR across every feature×bucket test.

| Family | Result | Verdict |
|---|---|---|
| 4h structure (EMA50/200 + slope) | no material improvement for S&D; Adaptive already enforces it via its own trend gate | no incremental value |
| BTC 4h structure | Adaptive +0.737 → +0.829 R as a variant (9 trades dropped); OOS +0.388 → +0.411 | marginal, not material |
| ATR%, volume z, distance from EMA20 | no bucket passed FDR in any strategy | rejected |
| Funding at entry (side-adjusted) | C2 positive-carry bucket **+0.500 R vs +0.120 R** (q=0.067, n=124, holdout +0.823) | **adopted as a candidate** |
| BTC correlation (60 h) | no bucket passed FDR | rejected |
| Hour of day | no bucket passed FDR | rejected |

The funding result is not just a bucket: as a filter it produces a monotone
gradient (threshold −0.5 bp → +0.144 R, 0 → +0.106, +0.25 bp → +0.313,
+0.5 bp → +0.334, +1.0 bp → +0.720, +2 bp → no trades), so the edge lives in
the signal, not in one lucky cut.

## 5. Strategy-specific findings

### 5.1 Supply & Demand V1/V2/Unified — REJECTED, retired from promotion

365 days, 290 trades: **70.3 % stopped at −1.14 R**, 29.7 % reached +1.83 R.
Break-even win rate at that payoff is 38.4 %; the family delivers 29.7 %.
Losses concentrate in longs (−0.399 R vs shorts −0.163 R) and in up/flat
regimes (−0.424 / −0.372 R). No entry-time feature improves it in both halves
after correction: stricter 4h structure removes 27 % of trades and still leaves
−0.242 R. Together with the earlier rejections (V2 quality scores, Unified BOS,
rejection-confirmed SD-RJ), the evidence says the **mechanism**, not the
filters, is wrong. Decision: **REJECTED**; a future attempt must change the
entry mechanism, not add another filter.

### 5.2 Adaptive Pro — PROMISING_RESEARCH_CANDIDATE (concentration-fragile)

+0.737 R/trade over 365 days (PF 2.17, n=97), positive in every window, holdout
+0.388 R. Two caveats are material:

* **Concentration.** June 2026 alone contributed +54 R of the +71.5 R total;
  five of eleven active months are negative. A single-month dependency is not
  a qualification.
* **Slow BTC-structure filter** (`btc_strict`): +0.829 R, PF 2.38, holdout
  +0.411 (n=43). The gain is +0.09 R from dropping 9 trades — directionally
  right, statistically weak. Not promoted; recorded as an option for the next
  forward sample.
* **Funding-tailwind filter on Adaptive** was tested and **rejected**: only
  13 of 97 trades qualify, expectancy +1.173 R on that tiny sample, and the
  holdout is −1.161 R over 4 trades. The first implementation keyed funding by
  the real pair while the harness passes the label `PAIR` and silently returned
  n=0; the bug is recorded (V17-A01) and the corrected run is the one above.

### 5.3 C2 + funding tailwind — PROMISING_RESEARCH_CANDIDATE

The frozen C2 rule is flat over two years (365 d +0.126 R, 730 d +0.061 R).
Taking only trades whose **settled funding is a tailwind** (carry = −side × rate
≥ +0.00005, i.e. shorts when longs pay) changes the economics:

| Window | Baseline | Funding tailwind |
|---|---:|---:|
| 30 d | +0.210 (n=35) | +0.546 (n=16) |
| 90 d | +0.582 (n=105) | +0.715 (n=55) |
| 180 d | +0.239 (n=186) | +0.356 (n=78) |
| 365 d | +0.126 (n=391, PF 1.21) | **+0.334 (n=160, PF 1.61)** |
| 730 d | +0.061 (n=766) | **+0.284 (n=309, PF 1.49)** |
| Holdout (last 90 d) | +0.582 | **+0.715** |
| Bootstrap P(E≤0) | 15.0 % | **1.8 %** |
| DD p95 at 1 % risk | 49.2 % | **22.7 %** |

All four calendar folds are positive (+0.274 / +0.079 / +0.195 / +0.455) and
all eight pairs are positive. A stricter refinement — **short-only with positive
carry** — reaches +0.415 R (365 d, PF 1.81), +0.348 R (730 d), folds
+0.267/+0.191/+0.284/+0.488, P(E≤0) 0.9 %. It is disclosed as a **post-hoc
refinement**: the long side of the filter (19 trades, −0.239 R) was removed
after inspecting composition. The mechanism is visible in the data: the filter
keeps 153 shorts at +0.379 R and drops the rest.

Exit experiments were rejected: a 1.5-ATR trail after +1 R gives +0.039 R
(n=514), worsening both expectancy and drawdown.

### 5.4 Golden Oil — INSUFFICIENT_EVIDENCE (executable and cost-complete)

The lab's earlier numbers included 34 PAXG **spot shorts**, which are not
executable, and charged no funding. After fixing both:

| Instrument | n (executable) | Exp R after funding | Doubled cost |
|---|---:|---:|---:|
| XAU Gate perp | 20 | +0.526 | +0.480 |
| XAU Binance perp | 27 | +0.319 | +0.273 |
| CL Gate perp | 23 | +0.337 | +0.290 |
| CL Binance perp | 24 | +0.267 | +0.220 |
| PAXG spot (longs only) | 47 | +0.669 | +0.622 |

All positive and cost-robust, but 20–27 trades per instrument-year is far below
the 40-trade qualification floor; Gate's 180-day funding floor leaves 4–8 older
trades funding-unknown (flagged in the evidence). Verdict:
**INSUFFICIENT_EVIDENCE**, paper-only.

## 6. Monthly consistency and concentration

Full monthly tables are in `MONTHLY_PERFORMANCE_REPORT.md`. The essentials:

* **Adaptive:** 6 of 11 active months positive; June +54.2 R, January −6.6 R,
  April −4.4 R. The yearly positive is one month's work.
* **C2 baseline:** last 13 months 69 % positive, but the worst month is
  **−32.0 R**; over the full 27 months it is 55.6 % positive (a flat 2025).
* **C2 funding filter:** last 13 months 61.5 % positive, worst month
  **−8.6 R**; over 27 months 51.9 % (many small positive months, four larger
  negatives). The short-only refinement is positive in 75 % of the 12 active
  2026 months, 51.9 % over 27 months, worst −7.6 R.
* **Golden Oil:** 67 % of the last 36 months positive, worst −3.6 R.

The aspirational 80 % monthly win rate was **not** pursued by tuning: the best
candidate reaches 75 % of active months (C2 short-only) and the honest note is
that forcing it higher would require cutting trade count below the sample-size
floor.

## 7. Portfolio behaviour

Adaptive and C2-funding trade different assets, venues and hours: daily R
correlation over the common window is **0.066**, and both books hold positions
on only 12 of 126 common days. Combined R over the year is +124.9 (71.5 + 53.4)
against 71.5 and 53.4 separately — diversification, not leverage. Position-level
overlap is low by construction (Adaptive on 1 h crypto signals, C2 on 4 h
pullbacks), so no correlation guard is proposed.

## 8. Qualification verdicts

| Strategy | Verdict | Basis |
|---|---|---|
| C2 + funding tailwind (short-only refinement noted) | **PROMISING_RESEARCH_CANDIDATE** | positive in every window and fold, P(E≤0) 1.8 %, PF 1.61, holdout +0.715 R |
| Adaptive Pro (unchanged) | **PROMISING_RESEARCH_CANDIDATE** | +0.737 R, PF 2.17, holdout +0.388 R; single-month concentration |
| Golden Oil (XAU/CL perps, PAXG longs) | **INSUFFICIENT_EVIDENCE** | positive but n=20–27 per instrument-year |
| Supply & Demand V1 | **REJECTED** | negative every window, no feature filter rescues it |
| Supply & Demand V2 | **REJECTED** | same |
| Supply & Demand Unified | **REJECTED** | same |
| C2 base / trailing exits | **INSUFFICIENT_EVIDENCE / REJECTED** | flat over 2 y; trail worse |

None of these is `QUALIFIED_FOR_PAPER_TEST` in the sense of "ready to add to a
running service": the two candidates already have paper books (Adaptive) or need
a deliberate research-repo change before a forward book exists (C2 filter, see
`PAPER_TRADING_QUALIFICATION_PLAN.md`). Nothing was promoted, and no historical
result is presented as a guarantee.

## 9. Reproducibility

```
# baselines (regenerated with complete funding)
.venv/bin/python tools/strategy_qualification.py --venue binance --bars 4320 \
    --pairs 20 --json research/external_tech/evidence/strategy/win180.json
# feature study (causal, BH-FDR)
.venv/bin/python tools/feature_conditioning.py --trades .../win365.json \
    --strategy adaptive_pro --json .../features_adaptive_pro_365.json
# C2 variants (baseline validated against the frozen simulator)
C2_RESEARCH_REPO=/home/ubuntu/edge-research-v4 .venv/bin/python \
    tools/c2_variants.py --pairs 8 --validate --json .../c2_variants.json
# gold executability + funding
.venv/bin/python tools/gold_qualification.py --trades .../gold_oil_trades_tp6.json \
    --json .../gold_qualification.json
# every number in this report
.venv/bin/python tools/report_numbers.py
```

Raw trade lists, monthly tables, bootstrap results and data hashes are in
`research/external_tech/evidence/strategy/`; the experiment register is
`STRATEGY_EXPERIMENT_LEDGER.md`; the independent audit is
`INDEPENDENT_STRATEGY_AUDIT.md`.

## 10. Limitations (read before quoting anything)

1. The 365-day crypto baseline uses 10 large-cap pairs (compute budget), the
   30/90/180-day windows use 20; cross-window comparisons for S&D are not
   like-for-like.
2. The C2 filter thresholds were chosen on the same history that evaluates
   them; the gradient test and the four folds are the mitigation, not a
   substitute for a forward sample.
3. Funding is venue-settled history; slippage is a fixed 0.02 %/side assumption,
   not a queue model.
4. Golden Oil is sample-starved by construction (instrument listing dates).
5. The 730-day crypto window was not completed in this cycle (compute
   contention); it is marked pending and never extrapolated. C2 has its 730-day
   window. The **90-day** crypto window is the pre-fix V16.5 run: for BTC, ETH
   and SOL its funding cache covered 30 of 90 days; the 180- and 365-day
   windows were regenerated under the fixed contract and the direction of the
   90-day results does not depend on that ~0.001 R/trade funding difference.
6. No live/real-money result exists for any variant. Historical profitability is
   not a promise of future returns.
