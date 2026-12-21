# V24-T3 — Pre-registration: Exit-policy giveback candidate

**STAGE: DRAFT PRE-REGISTRATION ONLY — RESEARCH-ONLY — NO RESULT EXISTS YET.**
This file is written **before any fresh data fetch, panel build, replay or
analysis** for V24-T3. No fresh data has been read, no backtest has been run
and no result exists for this trial. Nothing in this trial changes a strategy
rule, `config.yaml`, risk limit, paper state, service or production/live
system; any candidate promotion or deployment requires separate explicit owner
approval.

## Required header

| Field | Value |
|---|---|
| Trial ID | `V24-T3` |
| Date (UTC) | 2026-12-21 |
| Owner approval | Owner authorization 2026-12-21 — autonomous V23/V24 independent investigation of T1–T4 (research-only; no strategy/config/risk/paper-state/service/production change; any candidate promotion or deployment requires separate explicit owner approval) |
| Pre-registration commit | `PENDING_RUNNER_RECORD` — the runner commits this completed pre-registration before any fresh data fetch/analysis and immediately records the exact commit hash and SHA-256 of this file in `research/external_tech/evidence/v24/T3/PREREGISTRATION_COMMIT.json`, referenced by this header; no data are fetched before that record exists |
| Status | `APPROVED_TO_RUN` (research-only trial; no promotion) |
| Parent/family | Existing family: frozen C2 `trend_pullback` (Binance USD-M 4h). Subfamily: exit policy / giveback management. This is the first pre-registered fresh-data exit-policy trial for C2. |
| Cumulative trial count | New trials this cycle: 1 (V24-T3). V22 audit snapshot: 103 recorded rows; V24-T1 and V24-T2 registered before this trial; V24-T3 is the 106th recorded trial. DSR uses `n_trials = 106`. |

**Template:** `docs/recovery/EXPERIMENT_PREREGISTRATION_TEMPLATE.md`.
**Task brief:** V24-T3 "Exit-policy giveback candidate"; fresh data spec
`research/external_tech/evidence/v24/FRESH_DATA_SPEC.json` (T3 section).

---

## 1. Hypothesis and mechanism

### 1.1 Falsifiable hypothesis

On the fresh unseen 8-pair Binance USD-M panel and the fixed window in §2, a
single pre-registered exit amendment to the frozen C2 `trend_pullback` rule —
**taking 50% of the position as a resting limit at +1.0R while leaving the
remaining 50% under the frozen 1.5-ATR stop, 3R target and 30-bar cap** —
produces a higher net expectancy, a higher profit factor and a no-worse
maximum drawdown R than the frozen C2 baseline on the same entries, after
7 bps/side fees and all settled funding, and passes every pre-registered gate
in §4.3.

**One fixed candidate rule; one fixed frozen baseline; no other exit variant,
threshold, fraction, target, cap, pair set, window or cost model is run or
selected.** A failure of any gate rejects the trial; there is no rescue,
re-tuning or second evaluation.

### 1.2 Economic/statistical mechanism

- The P23 trade-quality evidence shows that the frozen C2/VOL exits give back
  substantial open profit on **historical (already-used) data**: C2 baseline
  33.3% of trades reached ≥0.5R and closed ≤0, 15.7% reached ≥1R then ≤0, 49.7%
  reached MFE ≥1R (winners' median giveback 0.604R vs losers 1.510R); C2
  funding-tailwind 51.25% MFE ≥1R and 62.33% MFE>0 but loss; the 37-trade
  forward book 43.2% reached ≥0.5R then lost with 0/37 target exits. MFE is
  retrospective and is **not** treated as an entry feature or as proof that
  any specific exit improves net expectancy; it is the prior motivation for
  one fixed rule.
- Mechanism: a trend-continuation entry in an established trend can travel
  through +1R and then mean-revert before reaching the 3R target or the time
  cap. A resting scale-out at +1R books a positive result on half the
  position before that retracement. Whoever is on the other side is the
  short-horizon liquidity provider / mean-reversion flow that absorbs pullbacks
  after an extension; the cost of the rule is that half of every 3R winner is
  capped at +1R (a trend-following positive-skew trade-off, R56/R57).
- Exact gross break-even condition (no new parameters): for any trade that
  touches +1R and whose residual exits at full-size R `R_full` (the frozen
  stop/target/cap outcome, which the candidate does not change), candidate
  minus baseline gross R = `0.5 * (1 - R_full)`. So the candidate improves on
  average iff the mean `R_full` of +1R-touching trades is below 1.0R. On the
  historical C2 baseline, `P(MFE >= 1R) = 49.7%` with a 15.7% ≥1R→≤0 round-trip
  share; whether the fresh unseen data has the same conditional structure is
  exactly the falsifiable question. Net expectancy also charges the one extra
  exit-leg fee and the exact per-leg funding difference (§3).
- Fee/funding arithmetic is exact, not rounded: fee and funding are applied per
  leg to the traded notional (§3 and §4.2).

### 1.3 What is new versus binding rejections (explicitly not re-run)

This trial does **not** repeat, re-tune or rescue any binding rejection:
V21-T1/T2 (entry breadth filters), V21-T3/T4 (portfolio correlation/same-side
caps), V19-IMP-1/2/3 (funding threshold, short-only, ATR-rank 0.80),
V20-C2-E4 (BTC-range entry filter), DERISK (progressive drawdown de-risk),
CORR-0.8 (correlation guard), XASSET (shared risk budget), M1/M2/M3/H4/H5
(other strategies / trailing exits on other universes), H6/CARRY-8H/CARRY-7D
(funding carry), SD-V1/SD-V2/SD-U/SD-RJ (supply & demand). It is also **not**
the previously rejected exit variants: V17-C2T `trail_1.5` (ATR trailing stop
after +1R — rejected, worse than baseline) and `funding_trail` (trail adds
nothing), nor the frozen simulator's `be_1r` breakeven switch, nor a target,
cap, stop-distance, funding-gate or entry-rule change.

What is new is a **single fixed partial-TP exit amendment** with:
1. identical entries, identical stop distance, identical stop price (never
   moved), identical 3R target and identical 30-bar cap (so the residual leg
   is the frozen trade);
2. no trailing, no breakeven and no parameter threshold — the 50% fraction and
   +1.0R level are fixed a priori from the P23 giveback observation, not
   chosen from any fresh-data path;
3. a fresh unseen pair set disjoint from the P23 20-pair panel, V4/V18/V21
   universes and all binding-rejection pair sets (FRESH_DATA_SPEC T3
   `unseen_note`), evaluated once.

---

## 2. Data and manifest

### 2.1 Primary venue/feed, pairs, windows

- **Primary venue/feed:** Binance USD-M mainnet public keyless
  `https://fapi.binance.com/fapi/v1/klines` and `/fapi/v1/fundingRate` (no
  credentials, no paid API, no testnet data). Raw data are mounted read-only
  at `/tmp/data/fresh` after the pre-registration commit; raw cache is never
  committed. The validated manifest committed on the task branch is
  `research/external_tech/evidence/v24/T3/DATA_MANIFEST_T3.json` (produced by
  `tools/v24_fetch_fresh_data.py --spec research/external_tech/evidence/v24/FRESH_DATA_SPEC.json --task T3`), and
  `FRESH_DATA_SPEC.json` is the authoritative data plan (referenced, not
  duplicated).
- **Pairs (exact, fixed, 8):** `1000SHIB/USDT:USDT`, `MASK/USDT:USDT`,
  `FLOW/USDT:USDT`, `GMT/USDT:USDT`, `ROSE/USDT:USDT`, `API3/USDT:USDT`,
  `AR/USDT:USDT`, `PEOPLE/USDT:USDT`.
- **Cutoff:** `2026-12-15T00:00:00Z`; only bars with open `ts < cutoff` are
  used (a 4h bar at `ts` is usable only after `ts+4h`; the last usable 4h bar
  opens 2026-12-14 20:00 UTC and closes at the cutoff).
- **Evaluation window:** `{'start_utc': 'listing', 'end_utc': '2026-12-15T00:00:00Z'}`
  per FRESH_DATA_SPEC T3. Signals are scanned from bar index 210 of each
  pair's 4h series (frozen warm-up); the first usable signal follows the
  listing warm-up. No pair is dropped or replaced after results.
- **Context-only series (never traded, no funding requirement):**
  `BTC/USDT:USDT` 4h candles from the same public keyless endpoint
  (`FRESH_DATA_SPEC.json` `context_only`), used only for causal BTC regime
  context (`btc_trend`, `btc_vol`, `btc_reversal`). Closed 4h bars only
  (`ts + 4h <= decision`). It is included in the data-quality gate and the
  manifest; any failure is fail-closed (abort the task data).
- **Fresh/unseen status:** per FRESH_DATA_SPEC the 8 pairs are disjoint from
  P23's 20-pair panel and prior VIZHI universes/trials. This fresh panel is
  the single evaluation window for this candidate; no further holdout exists.
  The trial is read once; no re-split, re-run or re-selection on these data is
  permitted after results. Chronological halves and regime buckets are
  stability diagnostics inside this one panel, not additional trials.

### 2.2 Manifest content and data-quality gate (fail-closed)

The committed manifest `DATA_MANIFEST_T3.json` records, per pair: 1h/4h/funding
row counts, first/last timestamps, SHA-256 of each cached file, kline/funding
source URL templates, funding interval histogram (dynamic 1h/4h/8h allowed,
±60 s settlement jitter, never rescaled), the per-pair validation results, the
context-only BTC 4h record, the spec SHA-256, the evaluation window and the
totals/failures block. Raw files stay in `/tmp/data/fresh` and are never
committed.

**Gate (must pass before any replay/result; any failure aborts the trial and
is reported as a data-quality failure, no exclusion/replacement):**
- 8/8 pairs `ok`, `failures == []`, `manifest.ok == true`, totals
  `pairs_ok == pairs_requested == 8`, `context_ok == context_requested == 1`.
- 1h and 4h candles: 0 missing bars, 0 duplicates, 0 misaligned timestamps,
  0 OHLC violations, 0 NaN rows, 0 non-positive prices (zero-volume bars are
  flagged/counted, not silently dropped).
- 4h bars are complete resampled buckets from the validated 1h series.
- Funding: 0 misaligned (not within 60 s of an hour grid), 0 non-finite, 0
  duplicate timestamps, **0 missing expected 8h grid boundaries** between the
  first and last candle, and funding history starts no later than 8 days after
  the first candle.
- Context-only BTC 4h: validates clean (same OHLCV rules), 0 missing
  bars/duplicates/misaligned; failure is fail-closed.

### 2.3 Causality and frozen rule definitions

All indicators and decisions use closed bars only. Candle timestamps are bar
**open** times; a 4h bar at `ts` is closed at `ts+4h`. The frozen C2 state is
built exactly as `tools/research_v4/regime_framework.py::_state` /
`classify` / `_signal('trend_pullback', ...)` (imported read-only from
`/home/ubuntu/edge-research-v4/tools`): aligned 4h OHLCV buckets from the 1h
series; EMA20/EMA50/EMA200 (`span`, `adjust=False`), RSI14, ADX14, ATR14,
volume ratio vs 20-bar mean, SMA20/STD20 over closed bars through bar `i`;
regime `classify` on bar `i` (trend/pullback/range/breakout/uncertain).
`_signal('trend_pullback', d, i, regime)` returns LONG/SHORT with `dist = 1.5 *
ATR14(i)` only when the regime is `trend` or `pullback` and the frozen
EMA20/EMA50/EMA200/RSI conditions hold.

- **Entry:** next 4h **open** (bar `i+1` open), never the signal close.
- **Risk unit:** `risk0 = |entry - stop| = 1.5 * ATR14(i)` (ATR known at the
  signal close); stop = `entry - side*risk0`; skip if `risk0 <= 0` or
  `risk0/entry > 0.15` (frozen guard); target = `entry + side*3.0*risk0`;
  `max_bars = 30`; scan resumes at `i = exit_i + 1` (frozen loop, no
  overlapping trades per pair).
- **Execution order on a bar (frozen baseline):** opening gap through the stop
  fills at the bar open; opening gap through the target fills at the bar open;
  intrabar stop is checked **before** target; time exit at the close of bar
  `j` when `j - i >= 30`; a still-open position at data end closes at the last
  available close (`End of Data`).
- **Funding context:** the last settled rate with `ts <= entry_ms` is
  recorded; missing funding before entry fails closed. Hold funding counts
  every settlement with `entry_ms < ts <= exit_ms`, dynamic intervals allowed
  (§3).
- **Causal regime context (descriptive gates, never entry features):**
  `btc_trend` (bull/bear/range from closed BTC 4h bars:
  `close > EMA50 > EMA200` and `EMA50(t)-EMA50(t-6) > 0`, symmetric bear,
  else range); `btc_vol` (ATR14/close rank among trailing 200 closed BTC 4h
  bars including `i`: high ≥0.70, low ≤0.30, else mid); `btc_reversal`
  (causal `btc_trend(i)` vs `btc_trend(i-30)`: reversal_up/reversal_down/
  stable/other); `pair_trend` (same formula on the traded pair's own 4h
  bars). All use closed bars only; no full-sample quantiles or smoothing.
- **No look-ahead proof (unit tests in the implementation, required before
  results):**
  1. *future-bar perturbation*: perturbing bars after index `k` cannot change
     any signal, entry, exit, partial fill or R of trades decided at or before
     `k`;
  2. *truncation parity*: replaying on data truncated at 3 pre-registered
     cutoffs (70%, 80%, 90% of each pair's bars) reproduces every trade whose
     exit is at/before the cutoff identically (pair, side, entry_dt, exit_dt,
     reason, R within 1e-9) for both arms; zero differences;
  3. *next-open assertion*: `entry_ts == signal_bar_ts + 4h` for 100% of trades;
  4. *contemporaneous/future-return IC*: a synthetic future-return perturbation
     cannot change causal signal/regime features (future-return IC ≈ 0, as in
     P23's causality test);
  5. *funding causality*: entry context uses only `ts <= entry_ms`; hold
     funding uses only `entry_ms < ts <= leg_exit_ms`;
  6. *synthetic known cases*: hand-computed long/short examples confirm the
     stop-first, target and partial-TP ordering and the leg R/fee/funding
     arithmetic below.

---

## 3. Costs and funding

- **Fees (primary):** `fee_per_side_bps = 7.0` (0.0007) of traded notional on
  entry and on every exit leg (`FRESH_DATA_SPEC.json` costs). No separate
  slippage term; gap-through stop exits fill at the bar open (reported), stop
  is checked first on ambiguous bars, no optimistic synthetic better price.
- **Cost stress:** 1× / 2× / 3× fees = 7 / 14 / 21 bps per side; funding
  unchanged (actual settled rates). Both arms are stressed identically.
- **Funding:** all **settled** settlements strictly after entry through exit
  (`entry_ms < ts <= exit_ms`; a settlement exactly at entry is not charged),
  dynamic 1h/4h/8h intervals allowed, never rescaled; positive rate means
  longs pay, shorts receive; `funding_r` per leg uses
  `tools/strategy_replay.py::funding_cost_r` on the leg notional (half-size
  legs: 0.5 × the full-size R for that leg's hold window). **Fail closed:** if
  any expected settlement in a hold window is missing (an 8h grid boundary or
  an actual settlement timestamp absent from the series), the trial aborts and
  reports a data-quality failure. No zero-funding fallback, no interpolation.
- **Execution model:** next-4h-open entries; intrabar stop-before-target;
  opening gaps fill at the open; partial limit fills at the exact +1R level
  (see §4.2); no partial fills/exchange outages modelled beyond the stated
  rules; `exit_available_dt = exit bar ts + 4h` for both legs. The fresh panel
  provides 1h/4h candles only (no 1m replay), so intrabar ordering beyond the
  pre-registered stop-first rule cannot be resolved; ambiguous bars are
  resolved conservatively (stop wins, no better synthetic fill), gap-through
  exits are counted and reported, and no second intrabar bound is claimed.

---

## 4. Fixed trials and gates

### 4.1 Exact trials (no additional variants after results)

Exactly **two arms** on the same fresh data, same entries, same risk unit:

- **B — frozen baseline:** C2 `trend_pullback` frozen rule and frozen exits:
  1.5-ATR stop, 3.0R target, 30-bar cap, next-open entry, stop-first,
  gap-at-open, 7 bps/side + settled funding.
- **C — the single candidate:** identical C2 entries, stop, target, cap and
  funding convention, plus **one fixed exit amendment**: a resting limit
  order to close **50%** of the position at **+1.0R**
  (`level = entry + side * risk0`), with the remaining 50% left under the
  original stop, original 3R target and original 30-bar cap (the stop is
  **never** moved; there is no trail and no breakeven).

No other fraction, R level, trail, breakeven, target, cap, funding gate,
entry filter, pair or parameter is run; no grid or threshold sweep; all
secondary tables (sides, years, halves, regimes, cost stress, portfolio
risk/MTM) are diagnostics of these two arms only and cannot alter the rule.

### 4.2 Exact candidate mechanics and leg accounting (fixed before results)

For each C2 entry (side `s = +1` LONG / `-1` SHORT, entry `E`, `risk0`, stop
`E - s*risk0`, target `E + s*3*risk0`, signal bar `i`), scan bars `j = i+1...`:

1. opening gap through stop (`open <= stop` for LONG / `open >= stop` for
   SHORT) → **full** exit at open, reason `Stop Loss`;
2. opening gap through target → **full** exit at open, reason `Take Profit`
   (identical to frozen baseline; no partial fill on a gapped open);
3. intrabar stop touched (`low <= stop` / `high >= stop`) → **full** exit at
   stop, reason `Stop Loss` (stop wins over target and over the +1R level on
   the same bar; partial not filled);
4. intrabar target touched (`high >= target` / `low <= target`) → if the
   partial has not filled yet: 50% exits at `level = E + s*risk0` and 50% at
   the target in the same bar (a continuous path reaching +3R necessarily
   crosses +1R), else residual 50% exits at target; reason `Take Profit`;
5. else if the +1R level is touched (`high >= E+risk0` / `low <= E-risk0`)
   and the partial is not yet filled: 50% exits at exactly the +1R level on
   that bar; the residual keeps the original stop, target and cap;
6. time cap: for the residual, at close of bar `j` with `j - i >= 30` → exit
   at close, reason `Time`;
7. end of data: residual closes at last close, reason `End of Data`.

If the +1R level is never touched, the candidate trade is identical to
baseline (same exit price, reason and R). Partial fill price/time, residual
exit price/time and whether the partial filled are recorded per trade.

**Leg accounting (in original R units, `risk0` unchanged):** with partial leg
exit price `px1` at `t1` and residual leg exit price `px2` at `t2`
(`px1 = px2, t1 = t2 = exit` when no partial fills):

- `r_gross = 0.5 * s*(px1 - E)/risk0 + 0.5 * s*(px2 - E)/risk0`
- `fee_r = fee * [E + 0.5*px1 + 0.5*px2] / risk0`
  (entry fee on the full notional + 7 bps on each exit leg's notional; with
  `px1 = px2 = exit` this equals the baseline `fee*(E + exit)/risk0`);
- `funding_r = 0.5 * F(entry_ms, t1_ms) + 0.5 * F(entry_ms, t2_ms)` where
  `F` is `funding_cost_r` on the full-size notional for settlements
  `entry_ms < ts <= leg_exit_ms` (with `t1 = t2 = exit` it equals the baseline
  `F`);
- `r = r_gross - fee_r - funding_r`; trade-level `r` is the one number per
  entry used in trade-level metrics; the partial leg's cashflow is realised at
  `t1` for the leg-level/portfolio/MTM diagnostics.

**Matched risk:** both arms share identical entries, identical initial
stop/risk0 and identical position notional; the candidate only reduces
exposure by half after +1R and never increases risk. Portfolio bootstrap and
MTM use the same risk fraction (headline 0.5% per trade) and same sizing
conventions for both arms.

### 4.3 Primary metrics and pre-registered gates (no gate added/removed/weakened after results)

Metrics are computed on the pooled 8-pair trade set. Conventions:
`expectancy_r = mean(net R)`, `profit_factor = sum(positive R)/|sum(negative R)|`,
`total_r = sum(R)`, `win%`, `max_drawdown_r` = maximum peak-to-trough of the
cumulative net-R sequence ordered by `(exit_available_dt, pair, side)` (one R
per entry; headline). Trade-level 95% CI: stationary bootstrap with
Politis–White (2004)/Patton–Politis–White (2009) optimal block length
(`tools/mc_robustness.optimal_block_length(...)['stationary']`), 2,000
resamples, seed 20261221. Portfolio bootstrap: calendar-day (24h UTC) buckets
by realised timestamp (partial leg at `t1`, residual at `t2`), stationary
bootstrap with block length estimated on the daily R series, 5,000 runs, seed
20261221, risk grid 0.25%/0.5%/1.0% per trade, headline 0.5%, DD limits 10%
and 15%. MTM: `tools/portfolio_mtm.py` conventions (1h candles, mark-to-market
each bar close, concurrent positions/margin capacity, leverage 3.0, equity
sizing, risk 0.5% per trade, max_positions 0, max_stale_hours 6.0, gaps shown,
liquidation flag, oracle identity). All gates must pass; **any failed gate =
REJECTED_AT_DEV / REJECT**, recorded with the measured effect and no rescue.

| # | Gate | Pass condition (fixed before results) |
|---|---|---|
| 1 | data_quality | `DATA_MANIFEST_T3.json` `ok == true`; 8/8 pairs, context 1/1; 0 missing/duplicate/misaligned/OHLC/NaN/non-positive bars; funding 0 missing 8h grid boundaries / misaligned / non-finite / duplicate; fail-closed abort on any failure |
| 2 | baseline_parity | the harness baseline reproduces the frozen `simulate_pair_variant(pair, variant='baseline')` replay on all 8 fresh pairs trade-for-trade: count, `(pair, side, entry_dt, exit_available_dt, reason)`, `entry`, `exit`, `risk0` and `r_gross` within 1e-8, 0 missing / 0 extra / 0 diffs; net R recomputed under the uniform 7 bps/side model for both arms with the cost-model difference documented (no other mismatch) |
| 3 | causality_truncation | all §2.3 unit tests pass; 0 diffs on 3-cutoff truncation parity for both arms; 100% next-open entries; future-bar perturbation invariance; future-return IC ≈ 0 |
| 4 | adequacy | `n_candidate >= 40` and `n_baseline >= 40`; at least 2 calendar-year buckets with n≥5 (otherwise the trial is INCONCLUSIVE/REJECT); per-side and per-regime cells with n<20 are marked insufficient and never inferentially claimed |
| 5 | net_expectancy | candidate net expectancy > 0 (strict) |
| 6 | profit_factor | candidate PF ≥ 1.10 |
| 7 | vs_baseline_return | candidate expectancy > baseline expectancy **and** candidate PF > baseline PF (both strict, same costs/funding/entries) |
| 8 | drawdown_no_worse | candidate headline max_drawdown_r no worse than baseline: `maxDD_cand >= maxDD_base` (signed, i.e. |maxDD_cand| ≤ |maxDD_base|); and candidate MTM max DD ≤ baseline MTM max DD with no liquidation in either arm |
| 9 | year_bucket_stability | among calendar-year buckets (UTC entry year) with n≥5 in the candidate arm, ≥60% have positive expectancy |
| 10 | chronological_halves | split pooled trades at the common pooled median entry timestamp (entries identical across arms): candidate expectancy > 0 in **both** halves and candidate expectancy ≥ baseline expectancy in **both** halves; report per-arm own-median splits as diagnostics |
| 11 | cost_stress | at 2× and 3× fees: candidate expectancy > 0 and candidate PF > 1.0; report both arms at 1×/2×/3× |
| 12 | side_metrics | separate LONG/SHORT metrics always reported (n, win%, expectancy, PF, total R, maxDD); gate: every side with n≥20 in the candidate arm has candidate expectancy > 0 |
| 13 | regime_context | for each causal dimension (`btc_trend`, `btc_vol`, `btc_reversal`, `pair_trend`) every candidate bucket with n≥20 has candidate expectancy ≥ 0 and is no worse than the same baseline bucket by more than 0.05R; n<20 buckets reported as insufficient |
| 14 | ci_positive | trade-level stationary-bootstrap 95% CI lower bound of candidate mean net R > 0 (2,000 resamples, seed 20261221, Politis–White block length) |
| 15 | multiple_testing | paired trade-level sign-flip permutation test (10,000 permutations, seed 20261221, one-sided H1: mean paired difference candidate−baseline > 0), BH-FDR q=0.10 over the single pre-registered primary contrast (`adj p <= 0.10`); **DSR > 0.50 at `n_trials = 106`** on the pooled candidate arm net-R series (harness check name `dsr_gt_0p50`; see §4.4 — this is the single DSR decision rule for the trial); PBO reported as a diagnostic (see §4.4) |
| 16 | portfolio_risk | headline 0.5% risk/trade: `P(DD >= 10%)_candidate <= P(DD >= 10%)_baseline`, `P(DD >= 15%)_candidate <= 0.15`, candidate `dd_p95 <= baseline dd_p95`, ruin reported; report `P(DD >= limit)` at 10% and 15% for 0.25%/0.5%/1.0% risk and the trade-level bootstrap comparison |
| 17 | mtm_cross_check | candidate MTM `max_dd_mtm <= baseline max_dd_mtm`, `liquidated == false`, report `max_dd_realized`, `mtm_over_realised`, count of exits worse than −1R, `gap_losses`, peak open positions, skipped capacity; if MTM and bootstrap disagree by >2× state which is trusted and why |
| 18 | independent_reproduction | reviewer recomputes every headline metric from committed per-trade evidence and confirms the pre-registration SHA-256 unchanged; reproduction command committed; `reproduction_command` present in `result.json` |

**Overall decision:** all gates pass → `PASSED_DEV` (research-only candidate;
no strategy/config/risk/paper-state change, no promotion — note that any
`PAPER_ONLY`/`ADOPTED` promotion additionally requires the skill gate PF ≥ 1.5,
the same DSR > 0.50 threshold of gate 15 (the 0.10 figure is only a reporting
diagnostic, not a decision rule) and separate explicit owner approval). Any gate fails →
`REJECTED_AT_DEV` / `REJECT` with the measured effect recorded and the trial
closed; no retry, re-tuning or rescue on these data or a re-used pair set.

### 4.4 Multiple-testing and statistical validation

- **Pre-registered family:** one primary contrast for this trial
  (`candidate − baseline` paired mean net R, plus the return/PF/drawdown gate
  family above). There is no sweep over exit parameters, so no
  multiplicity from variants inside the trial. `m = 1` primary test, BH-FDR
  q = 0.10; for transparency the secondary year/side/regime tables are reported
  as fixed descriptive tables and any bucket contrast is labelled exploratory
  and BH-adjusted within its own family for reporting only, never used to
  select a rule.
- **DSR:** Deflated Sharpe Ratio via `tools/statistical_validation.py` with
  `n_trials = 106` (103 V22 ledger rows + V24-T1 + V24-T2 + V24-T3),
  evaluated on the pooled candidate arm net-R series, using
  the trial-SR-variance from the two arm Sharpes (`base`, `cand`) as the
  (optimistic) variant and also reporting the conservative default
  `trial_sr_variance = 1.0` diagnostic. **Single DSR decision rule (gate 15):**
  DSR > 0.50 (`dsr_gt_0p50`, the executed V24 family harness convention;
  stricter than the 0.10 skill floor and therefore always permitted). The
  skill-floor value DSR > 0.10 is reported as an informational diagnostic only
  and is never used to pass a gate.
- **PBO:** probability of backtest overfitting via
  `tools/statistical_validation.py::probability_of_backtest_overfitting` on the
  calendar-month net-R matrix of the two arms (CSCV splits). With only two
  columns PBO is degenerate/weakly informative, so it is reported as a
  diagnostic (no standalone gate) and the DSR/BH gates carry the multiplicity
  control; this limitation is stated in the result.
- **Non-overlapping targets / dependence:** inference uses trade-level paired
  differences (identical entries, one difference per entry) and calendar-day
  buckets for portfolio inference; overlapping holds across pairs are handled
  by the calendar-day portfolio bootstrap and the MTM cross-check, not by
  treating trades as independent. Regime MC is not used to lower any risk
  number (diagnostic only, and not run here).
- **Cost stress and sides/halves/regimes:** gates in §4.3 (#9–#13).
- **Independent reproduction:** committed per-trade CSVs/JSON under
  `research/external_tech/evidence/v24/T3/` plus the reviewer rerun of the
  stated command.

### 4.5 Holdout/unseen rule and kill criteria

- The fresh 8-pair unseen panel is the single evaluation. It is read only
  after the pre-registration commit and `PREREGISTRATION_COMMIT.json` exist;
  it is evaluated once.
- **Kill / abort criteria:** (i) data-quality gate failure or manifest
  `ok != true`; (ii) baseline parity failure; (iii) any causality/truncation
  test failure; (iv) any missing hold funding settlement; (v) `n < 40` or
  fewer than 2 year buckets with n≥5; (vi) any pre-registered gate failure →
  immediate `REJECTED_AT_DEV`, no rescue. Also stop before analysis if the
  fresh data mount contains any pair outside the fixed 8-pair list or a
  cutoff mismatch.

---

## 5. Rollback and safety

- **Files/state touched:** research-only files under
  `research/external_tech/evidence/v24/T3/` (this pre-registration, the
  committed validated manifest `DATA_MANIFEST_T3.json`, per-trade evidence,
  result JSON/MD, tests/scripts added only in the implementation phase). No
  frozen strategy (`core/supply_demand*.py`, `core/adaptive_strategy.py`),
  `config.yaml`, risk limit, qualification threshold, paper state, service,
  production or live order is touched. Frozen research code
  `/home/ubuntu/edge-research-v4/tools` and `/home/ubuntu/edge/.venv/bin/python`
  are read-only imports.
- **Rollback:** revert the research commit(s); no production impact, no
  state migration, no config rollback needed.
- **Safety declaration:** paper/research only; public keyless data only; no
  real-money orders; no paid API/model/credit; no credentials; all binding
  rejections and historical FAILs remain closed and are not relabelled. Owner
  approval for any promotion is separate and not claimed here.

---

## 6. Results and decision (filled after the run only — NO RESULT EXISTS YET)

| Field | Value |
|---|---|
| Completed UTC | TO BE COMPLETED AFTER THE RUN |
| Raw evidence path(s) | `research/external_tech/evidence/v24/T3/` (`DATA_MANIFEST_T3.json`, `TRADES_BASELINE_T3.csv.gz`, `TRADES_CANDIDATE_T3.csv.gz`, `result.json`, `T3_RESULT.md`, `PREREGISTRATION_COMMIT.json`, diagnostics JSON) |
| n / win % / expectancy R / PF / total R / max DD | TO BE COMPLETED AFTER THE RUN (both arms) |
| Cost stress 1× / 2× / 3× | TO BE COMPLETED AFTER THE RUN |
| Fold/regime stability (years, halves, sides, regimes) | TO BE COMPLETED AFTER THE RUN |
| Out-of-sample result | fresh unseen panel is the single evaluation (no further holdout) |
| Multiple-testing diagnostics (paired permutation, BH-FDR, DSR n=106, PBO) | TO BE COMPLETED AFTER THE RUN |
| Decision | TO BE COMPLETED AFTER THE RUN: `PASSED_DEV` if all §4.3 gates pass (research-only, no promotion), else `REJECTED_AT_DEV` / `INCONCLUSIVE` |
| Limitations and next trigger | MFE-based motivation is retrospective; one fixed rule and one pair set only; no parameter-neighbour sweep; 8 alt-perp pairs with listing-dependent histories; any pass is a research candidate requiring separate owner approval and fresh forward evidence |

**Reproduction command (to be recorded in `result.json` after implementation):**
`/home/ubuntu/edge/.venv/bin/python tools/v24_t3_analysis.py --data /tmp/data/fresh --manifest research/external_tech/evidence/v24/T3/DATA_MANIFEST_T3.json --out research/external_tech/evidence/v24/T3` (exact committed tool name/args fixed in the implementation commit; the command and the pre-registration SHA-256 are checked by the independent reviewer).

**Explicit statement:** this is research-only; no strategy/config/risk/paper-state
change is made or proposed; no fresh data has been fetched or analysed; no
result exists yet for V24-T3.
