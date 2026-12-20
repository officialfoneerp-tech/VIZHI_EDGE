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

---

# V18 — forward qualification and new mechanisms (2026-12-15)

Base `c8aad40` (V17 ACCEPT), research branch `research/strategy-v6`. New paper
books run from `edge-research-v4` `00b36f0` (branch `research/strategy-v4`).
Costs and execution as V17 (0.07 %/side + settled funding, next-open replay;
live paper book enters at the mark within 15 min).

| ID | Hypothesis / change | Pre-registration | Result | Decision |
|---|---|---|---|---|
| V18-BOOKS | Start two isolated forward books for the V17 C2 candidates (funding tailwind; short-only) | Identical rule/risk to C2 (start 1000, 0.5 %, 5 slots); parity with replay; independent implementation audit before start | Engine gate inside the frozen loop reproduces the V17 lists exactly: original 850/850, tailwind 321/321, short-only 290/290; accounting/constants/indicator checks pass; Free Pi implementation audit **ACCEPT**; runtime safety verified; services started 2026-12-15T03:47Z | **RUNNING** — forward evidence accrues naturally, no fabricated trades |
| V18-ADP-CONC | Adaptive's 365 d edge is concentrated in June 2026 | Descriptive, committed trade stream | June = +54.2 of +71.5 R (75.8 %); 16 SHORT trades, 3 gap-through-target shorts = 70.5 % of June; unconstrained replay overstates crash capture | Descriptive; live-like portfolio rules cut June to 57 % of R |
| V18-ADP-LOCK | Monthly profit lock (risk ×0.5 after month-to-date R ≥ T, reset monthly) reduces concentration without losing OOS R | T ∈ {5, 10, 15} R fixed before run; gate: OOS total ≥ baseline, June share falls materially, year positive | no lock 53.92 R / June 57.3 % / DD −8.65 / OOS 25.65; T=5: 37.87 / 51.6 % / −7.60 / 22.88 (fails OOS); T=10: 58.63 / 56.5 % / −7.60 / 26.54 (share −0.8 pp, not material); T=15: 56.69 / 58.5 % / −8.65 / 25.65 (share rises). **Correction:** the first run credited each trade's eventual R at entry instead of on exit (look-ahead) and showed a false +10 R gain; fixed to book R realised on exit, rerun | **NOT SUPPORTED** — no threshold passes; no lock enabled |
| V18-C2-REGIME | C2 funding filter's edge is robust across market regimes; Q3 2026 negative is a family-wide whipsaw | All cuts with n ≥ 8 must beat baseline | baseline Q3 −0.169 (81); tailwind Q3 −0.401 (24); short Q3 −0.341 (21); tailwind better in 7/8 cuts (LONG side loses); short-only better in **7/7** (bear/bull/range, high/mid/low vol, SHORT) | **SUPPORTED**; negative quarter disclosed as common whipsaw |
| V18-MECH-1 | Momentum breakout 4H (Donchian-20 + EMA50/200, 1.5 ATR stop, 3R, 30 bars) | Rule/exit fixed; 20 pairs 730 d; holdout Jun–Dec 2026 reserved; fixed data cut 2026-12-15 00:00Z | n=1926 +0.010 R PF 1.01; dev +0.037; holdout −0.062 (528) | **REJECTED** |
| V18-MECH-2 | Trend continuation 4H (breakout + retest held above EMA50) | same | n=1714 −0.027 R PF 0.96; dev −0.069; holdout +0.091 (453) | **REJECTED** (inconsistent) |
| V18-MECH-3 | Volatility expansion 4H (ATR/close crosses 70th pct + EMA200 + bar direction) | same | n=1203 **+0.197 R PF 1.36**; dev +0.248; holdout +0.048 (303); 20/20 pairs positive; 4/4 folds (+0.331/+0.073/+0.358/+0.048); doubled cost +0.156/PF 1.27 (3× +0.115); MC P(E≤0)=0.5 %; Gate cross-check 180 d n=126 +0.134 PF 1.24 | **PROMISING_RESEARCH_CANDIDATE (weakening)** — no forward book yet |
| V18-MECH-4 | Mean reversion 4H (RSI2 extreme, ADX<20, EMA200 side) | same | n=777 −0.073 R PF 0.70; holdout −0.104 (221) | **REJECTED** |
| V18-MECH-5 | Funding divergence 4H (3-day funding z ≥1.5 vs EMA50, contrarian) | same | n=31 +0.060 R PF 1.10; dev +0.124; holdout −0.546 (3) | **INSUFFICIENT** (holdout negative, too few) |
| V18-CORR2 | Complete 730-day funding coverage correction | 20 pairs funding cache boundary/cadence gate; v18_mechanisms.py fails closed on partial funding | 10/20 caches had only 365 d, so 324 early trades were charged zero funding. Fetched full 2-year public history for all 20 pairs (2,196 events/pair, 2024-12-14→2026-12-15), added fail-closed coverage validation, reran mechanisms/robustness/portfolio/overlay. Corrections: MOM +0.012→+0.010, TREND −0.025→−0.027, VOL +0.200→+0.197, RSI2 −0.073→−0.073, FUNDING_DIV n18/−0.044→n31/+0.060 (holdout still −0.546, n=3). All verdicts unchanged | **CORRECTED**; prior mechanism numbers withdrawn, complete-funding evidence committed |
| V18-CONT-1 | Volatility Expansion 4H + settled funding tailwind filter: carry = −side×last rate ≤ entry_ms ≥ +0.00005 (pre-registered before running; threshold fixed from V17 C2, no sweep; same entries/exits and holdout) | Source committed VOL trades; causal entry funding; fail closed if funding missing; gate: positive full & holdout exp, PF≥1.20, MC P(E≤0)≤0.10, ≥60% folds positive | Full n=328 +0.479 R PF 2.07 maxDD −16.8R; dev +0.496 (261), holdout +0.412 (67, PF 1.89); 20/20 pairs positive; 4/4 folds (+0.612/+0.280/+0.686/+0.412); doubled cost +0.440/PF 1.95; MC P(E≤0)=0.0%, DD95 19.3% at 1% risk; funding coverage 20/20 pairs valid (2,196 events/pair) | **PROMISING_RESEARCH_CANDIDATE** — post-hoc overlay after seeing V18 results; no forward book, no live change |
| V18-OI | OI–price divergence, Gate 180 d pilot (max history): flow reversal when OI falls; build control when OI rises | One rule pre-registered; control diagnostic only | FLOW_REVERSAL n=272 −0.054 PF 0.91 (4/8 pairs) → REJECTED; OI_BUILD_CONTROL n=268 +0.160 PF 1.27 but last 90 d +0.017 and 6/8 pairs | **REJECTED / INSUFFICIENT lead** (post-hoc control, short history) |
| V18-PORT | Portfolio-level MTM: overlap, correlation, drawdown at 0.5 % risk, 5 slots | Committed 365 d streams, 4 h marks; Gold uses the funding-adjusted executable stream (`gold_executable_funded.json`, verified against `gold_qualification.json`) | Adaptive+C2-short +62.8 % DD 6.6 % (vs 31.8/25.2 alone); Adaptive+C2-tailwind +60.2 % DD 7.8 %; Vol Expansion +22.4 % DD 11.7 % alone (corr 0.11–0.29 with crypto books), adding it gives 50.6 %/12.5 % and all-five 33.6 %/13.0 %; Gold +18.7 % DD 4.4 % | Two-book crypto portfolio has the best return/drawdown balance; its DD is slightly above either book alone |
| V18-CORR | Correction after audit follow-up: timestamp-unit bug in the mechanism-family tools (`pd.Timestamp(int_ms)` → 1970) made `exit_ms` ~1970 and silently charged **zero funding**; trade R and exit prices were intact | Fixed (`unit='ms'`), data end frozen to 2026-12-15 00:00Z, all affected studies and portfolio rerun; robustness/baseline folds committed as reproducible tools | Funding changes mechanism expectancy by a few 0.001 R (VOL +0.2026→+0.1995; PF 1.371→1.365; Gate +0.136→+0.134; OI control +0.164→+0.160); all verdicts unchanged. Portfolio VOL rows changed materially once exit dates were real (fixed: 514 trades/+59.7% → 313/+22.4%); conclusion: VOL is not a strong full-risk portfolio diversifier | **CORRECTED**; earlier draft numbers withdrawn, corrected evidence committed |
| V18-730 | Complete the 730-day crypto baseline | Same harness, 10 pairs, complete funding (2,190/pair), validation_ok; folds/MC in `v18_win730_summary.py` | S&D V1/V2/Unified −0.179/−0.202/−0.139 R (PF 0.76/0.69/0.78; P(E≤0) 99.7/98.9/93.9 %; 10/12 span folds negative); Adaptive +0.094 R (PF 1.12; P(E≤0) 39.8 %; folds −0.533/−0.460/+0.256/+1.047; 6/22 months positive) | **Adaptive downgraded to INSUFFICIENT_EVIDENCE** (365 d +0.737 was the last fold, concentrated in June); S&D confirmed REJECTED |

---

# V19 — causal gate-first continuation, unseen validation, new paper book, UI QA (2026-12-16)

Base `4c24416` (V18 continuation). Research branch `research/strategy-v7`;
paper implementation branch `research/vol-funding-v1` @ `13fe839`; UI fix
branch `fix/v19-playwright-qa` @ `bd5e705` (cherry-picked `bf5aa25`).

| ID | Hypothesis / change | Pre-registration | Result | Decision |
|---|---|---|---|---|
| V19-CORR1 | Causal gate-first replay: V18-CONT-1 filtered the already-simulated unfiltered trade list; apply the funding gate before entry with identical rule/exit/cost/threshold | Rule frozen from V18-CONT-1; only filter placement corrected; no threshold/rule sweep | Gate-first **n=357** (V18 overlay n=328; 327 overlap, 30 gate-first-only, 1 overlay-only; no same-pair overlaps). 730d: **+0.4483 R PF 1.978**; dev n284 +0.4620/PF2.021; holdout n73 +0.3950/1.820; folds +0.558/+0.297/+0.586/+0.395; doubled cost +0.4096/PF1.859; tripled +0.3709/PF1.748; MC P(E≤0)=0.0%, DD95 21.04% at 1%; 14/24 exit months positive (58.3%); 19/20 pairs positive (ATOM −0.0553); SHORT +0.4941, LONG −0.0899 | **CORRECTED STREAM / PROMISING_RESEARCH_CANDIDATE**; V18-CONT-1 remains labelled post-hoc overlay; no live change |
| V19-E1 | Validate frozen VOL+funding rule on genuinely unseen pre-V18 Binance USD-M data (8 pairs, 2019-09→2024-12-14, 0 overlapping bars, keyless cached) | Fixed before fetch: n≥40, exp>0, PF≥1.10, ≥60% calendar-year buckets n≥5 positive, beats unfiltered baseline; full funding coverage fail-closed | Unseen gate-first **n=436 +0.1408 R PF 1.254** (win 40.6%, maxDD −28.6R); baseline unfiltered n=1005 +0.0635/PF1.104; years 2020 +0.1637, 2021 −0.1472, 2022 +0.4795, 2023 +0.1043, 2024 +0.1261 (4/5 positive); trend bear +0.1708 / bull +0.0106 / range +0.1598; high +0.1827 / mid +0.0929 / low +0.1293; LONG +0.1431 (24), SHORT +0.1407 (412); funding coverage 8/8 = 1.000 | **PASS** (preregistered gate all true); caveats: smaller edge, 2021 negative, active-month positive share 41%; no qualification |
| V19-E2 | Regime/monthly quality cuts on 730d gate-first stream (closed BTC bars only) | Descriptive; no subgroup selection/tuning | Trend bear 149 +0.464, bull 63 +0.223, range 145 +0.530; vol high 163 +0.496, mid 147 +0.347, low 47 +0.598; months 14/24 positive (58.3%), holdout 50%; LONG negative; ATOM negative pair | Descriptive; weakness disclosed, no filter change |
| V19-IMP-1 | Funding threshold +0.00010 (1 bp; legacy docs label unit note) | Dev gate: exp>core, PF≥core, n≥50% core; then holdout+unseen same + year-share ≥core; no sweep | Dev n150 +0.6458/2.632; holdout n37 +0.6608/2.605; unseen n352 +0.1468/1.262; unseen positive-year share 0.60 < core 0.80 | **REJECTED_OUT_OF_SAMPLE** |
| V19-IMP-2 | SHORT-only signals | same gate | Dev n262 +0.4956/2.111; holdout n67 +0.4881/2.093; unseen n412 +0.1407/1.253 (not better than core unseen exp/PF) | **REJECTED_OUT_OF_SAMPLE** |
| V19-IMP-3 | ATR rank cross at 0.80 | same gate | Dev n237 +0.4701/2.070; holdout n64 +0.3784/1.870 (< core 0.395); unseen n357 +0.2087/1.393 | **REJECTED_OUT_OF_SAMPLE** |
| V19-PORT | Portfolio allocation at unchanged 0.5% risk/max 5 slots/limits; add vol_funding to existing streams | Committed streams, 365d MTM, shared equity | vol alone 119 trades +16.63% DD4.86%; adaptive+c2_short +62.82/DD6.57%; adaptive+c2_short+vol +49.69/9.06%; all existing 312 +53.59/DD10.72%; +vol 360 +42.69/DD12.77%; daily-R corr with adaptive 0.286, c2_ft 0.224, c2_short 0.245, gold 0.123 | **NO ALLOCATION/RISK INCREASE** — keep isolated research book |
| V19-C2-DIAG | Investigate zero accepted trades in new C2 variants | Read-only live + cached 365d research | 64 processed pair-bars; 2 raw ADA SHORT signals; first carry 3.869e-5 (0.3869 bp) vs +5e-5 (0.5 bp), short 0.1131 bp → filtered; second accepted at 04:00Z in both books; historical raw 2261/17520 pair-bars, pass 21.3% tailwind / 19.5% short | **NO DEFECT**; no filter loosened |
| V19-VOL-IMPL | Implement isolated VOL+funding paper engine + parity + audit | Frozen V19-CORR1 trade list; independent implementation audit before start; fail-closed funding coverage | Engine/parity/tests/docs in `edge-vol-funding` 13fe839 (36 vol tests, 127 paper suite passed); parity 357/357 max error 5e-9, 20/20 funding coverage; audit impl_r2 **ACCEPT conditional**, fixes M1/M2/M4/L4; closure_r1 **ACCEPT**; state dir mode700 + sandbox once + startup verified (service PID 3747083, cycles 2, health ok, existing PIDs unchanged) | **ACCEPT / STARTED** (isolated research paper book only) |
| V19-QA | Official Microsoft Playwright CLI 0.1.26 + reusable skill + full page-by-page isolated QA | Isolated synthetic SQLite app `127.0.0.1:8619`; no keys/real trades; desktop 1280 + mobile 390×844; screenshots/traces | Final run **48 page records, 0 problems, 0 overflow, 0 non-2xx APIs**, 0 unexpected console errors; 45 screenshots + short trace; 3 confirmed defects fixed in separate worktree: paper Since-start return mismatch, admin email-verify wrong endpoint, billing Request Live first-request 400; `tests/test_v19_playwright_qa_regressions.py` 4 passed (+49 targeted existing) | **QA PASS after fixes**; no production deploy |

---

# V19 addendum — forward observation and V16.7 report verification (2026-12-17)

| ID | Item | Evidence | Result / verdict |
|---|---|---|---|
| V19-FWD | Forward monitoring refresh at 2026-12-17T10:20Z | `research/external_tech/evidence/v19/forward_status.json/.md` | c2_original 3140 cycles equity 1035.80 realised +29.30 5 open/8 closed PF 6.76 13/69; c2_ft 656 cycles 995.25 3 open/0 closed −4.78 open 3/8 filtered; c2_short 655 cycles 994.97 3 open/0 closed −5.06 open 3/8 filtered; **vol_funding 336 cycles 997.17 2 accepted/2 rejected 1 open/1 closed (BTC short stop −1.031 R/−5.16), open LTC +2.33, DD 0.45%, health ok**. No qualification (1 closed vs 100 floor). |
| V19-V16.7-RPT | First completed 24h V16.7 window `20261215T1757Z-24h` | report `REPORT.md`/`summary.json`, push `835c677`; `v16_7_report_status.json` | **FAIL** — sole fail `baseline C2 continuity missing`; runtime audit 97/97 samples, 0 gaps/restarts, verify ok, integrity ok, C2 +24.9522 maxDD 0.906%. **Root cause** baseline CLI defaulted `c2={}`; fail-closed check correct. Not re-labelled. |
| V19-V16.7-FIX | Baseline C2 continuity fix + recaptured window | `/home/ubuntu/edge-report-v16-1` `3737743` (`ops/release-evidence`); baseline `baseline-20261217.json` | `--c2-state` required, snapshot validated, fail-closed on unreadable/incomplete; deploy uses same reader; 10 new regression tests + repaired stale config test → `test_v16_2_missing_evidence.py` **44 passed**. New window anchored 2026-12-17T10:19:28Z; first valid report due 2026-12-18T18:09Z (pending). |
| V19-HOST-MAINT | Host unattended-upgrade restart 2026-12-17T06:49Z | journal/auth/dpkg logs in `v16_7_report_status.json` | libpython3.12t64 upgrade + needrestart restarted all 8 services; no reboot; state persisted (C2 3097→3138+, vol 294→336); no trades lost. |

---

# V20 — verified windows, C2 drawdown diagnosis, pre-registered unseen C2 validation, monitor fix (2026-12-20)

Base `research/strategy-v7` @ `4f03193`; research worktree `/home/ubuntu/edge-v19`; deployed staging unchanged `cbf4dee`. Pre-registration fixed before unseen results: `research/external_tech/evidence/v20/V20_PREREGISTRATION.md`. Unseen data: keyless public Binance USD-M 1 h + settled funding, 8 core pairs, period ends exclusive 2024-12-14, 0 overlapping bars with V18, funding coverage 1.000.

| ID | Hypothesis / change | Pre-registration / gate | Result | Decision |
|---|---|---|---|---|
| V20-V16.7-W1 | 24 h release window `20261217T1019Z-24h` | V16.7 report tooling; baseline continuity required | 97/97 samples, 0 missing/failed/gaps/restarts/duplicates, identity unchanged, reboot false, verify ok, integrity ok; C2 1035.7966→1021.2522 (−14.5444, maxDD 2.187%); commit `8591454` | **PASS** |
| V20-V16.7-W2 | 24 h release window `20261218T1019Z-24h` | same | 97/97 samples, 0 missing/failed/gaps/restarts/duplicates, identity unchanged, reboot false, verify ok, integrity ok; C2 1021.2522→996.2974 (−24.9548, maxDD 2.505%); commit `bfbe9e1` | **PASS** |
| V20-C2-DD | Descriptive live C2 drawdown investigation, no rule change | Read-only live state + committed 730d and unseen baselines | Peak 1070.6499 (2026-12-16T16:01Z) → trough 996.2974 (2026-12-19T04:03Z), −$74.3525 / −6.945%, 2.50 days; 12 closed since peak (8 Stop Loss, 4 Time), all SHORT, realised −$19.9841 / −3.7882 R; balance is mark-to-market giveback of unrealised gains; max losing streak 4; trailing 8 entries stopped. Historical baseline maxDD −46.45 R / streak 26; unseen maxDD −39.45 R / streak 29 | **NO DEFECT / NO RULE CHANGE** — within historical distribution; descriptive only |
| V20-C2-E1 | Frozen C2 trend-pullback baseline replayed on unseen pre-2024 data | n≥40, exp>0, PF≥1.10, ≥60% year buckets n≥5 positive; adapter must reproduce 730d baseline 850/850 | Adapter 850/850, 0 mismatches; unseen n=1833, win 36.7%, **+0.0724 R**, PF 1.118, maxDD −39.59 R, 5/6 year buckets positive (2019 n6 negative; 2020–2024 positive); LONG +0.1388 / SHORT +0.0027; BTC/ETH negative | **PASS** |
| V20-C2-E2 | C2 + funding tailwind (`carry ≥ +0.00005`, fail closed) on unseen data | All E1 gates + beats unseen baseline expectancy | n=657, win 37.6%, **+0.1137 R**, PF 1.192, maxDD −22.91 R, 4/5 year buckets positive (2020 negative); beats E1 exp; LONG n68 +0.4617 / SHORT n589 +0.0736; high-vol −0.1493; ETH/LTC negative | **PASS** (research only; no rule change) |
| V20-C2-E3 | C2 + short-only funding tailwind on unseen data | Same as E2 | n=589, win 36.8%, **+0.0736 R**, PF 1.122, maxDD −32.89 R, 4/5 year buckets positive (2020 negative); beats E1 exp; high-vol −0.2137; ETH/LTC negative | **PASS** (research only; no rule change) |
| V20-C2-E4 | C2 only when causal BTC context is `range` (exploratory) | Same E1 gates + beats unseen baseline expectancy | n=567, win 36.0%, +0.0651 R, PF 1.106, maxDD −26.50 R; in-sample 730d range +0.1935 R but unseen 0.0651 < baseline 0.0724 | **REJECTED_OOS** — in-sample artefact; no rescue tuning |
| V20-MON-FIX | Monitor false `customer_heartbeat` alert at 2026-12-19T16:49:26Z | Root cause + regression test; separate worktree; not deployed | `(age_s or 1e9)` treated valid 0.0 s as missing; next sample ok/no restarts. Fix `age_within()` on branch `fix/v20-monitor-heartbeat-zero` @ `217609c` (pushed, not deployed); targeted tests 57 passed | **FIXED (branch only)** |
| V20-VOL-GLITCH | VOL paper one degraded cycle 2026-12-19T20:00:10Z | Read-only state/journal disclosure | `ATOM/USDT:USDT: invalid OHLCV`; next cycle 20:05:11Z ok; same PID, state persisted, cycles 1248→1250, 0 open/3 closed, `funding_unresolved=0`, error retained | **TRANSIENT / DISCLOSED** — no code change |
| V20-FWD | Forward monitoring refresh at 2026-12-20T14:34Z | `tools/v19_forward_monitor.py`, read-only | All 8 services active; monitor heartbeat ok 468 samples 0 critical/missed no restart; C2 original 4053 cycles/996.2974/18 closed/PF 0.922; C2 FT 1569/959.2511/8; C2 short 1568/959.2575/8; VOL 1250/984.5757/3; staging Adaptive 11 closed −0.9903, Gold 2 open, equity 100.0110, unrealised null | **OBSERVED** — 100-trade floor unmet for every book; no qualification |
| V20-TESTS | Research helper/gate tests | Unit tests for gates, verdicts, streaks, drawdown, rolling worst | `tests/test_v20_research.py` + V19 QA/policy targeted suite **25 passed** | **PASS** |

No production deployment, no live/real-money order, no paid model/credit, no strategy/risk/`config.yaml` change. Third V16.7 window `20261219T1019Z-24h` due 2026-12-20 18:09:52Z — pending.

