# V24-T1 pre-registration — C2/VOL causal BTC regime/side guard

**Stage:** REVISED PRE-REGISTRATION (revision addresses the independent
reviewer findings in `T1_PREREG_REVIEW.md`; no gate was added, removed or
weakened and no rule or threshold was changed). No data are fetched, no
backtest is run and no result exists yet at the time this file is written.
The runner records the commit hash and SHA-256 of this document in
`research/external_tech/evidence/v24/T1/PREREGISTRATION_COMMIT.json`
immediately after committing it and before any fresh data fetch/evaluation.
Any execution before that commit record exists is an unregistered trial and
cannot support adoption.

## Required header

| Field | Value |
|---|---|
| Trial ID | `V24-T1` |
| Date (UTC) | 2026-12-21 |
| Owner approval | Owner authorization 2026-12-21: autonomous V23/V24 independent investigation of T1–T4 — research-only; no strategy/config/risk/paper-state/service/production change; any candidate promotion or deployment requires separate explicit owner approval. Research-only, no promotion. |
| Pre-registration commit | Recorded in `research/external_tech/evidence/v24/T1/PREREGISTRATION_COMMIT.json` (exact git commit hash and SHA-256 of this file, written by the runner immediately after committing this pre-registration and before any fresh data fetch/analysis). The run must not start until this record exists and its SHA-256 matches this document; an absent or mismatched record is a hard abort. |
| Status | `APPROVED_TO_RUN` (research-only, no promotion) |
| Parent/family | C2/VOL funding-tailwind family (frozen C2 `trend_pullback`, frozen V19 gate-first `VOL_EXPANSION_4H` + funding tailwind); investigation parent `P23-REGIME`, correction-plan item T1 (research only) |
| Cumulative trial count | 2 new fixed arms this trial / family ledger count recorded at run from `docs/recovery/STRATEGY_TRIAL_LEDGER.md`; no unregistered variants |

**Safety declaration (binding):** research-only. This document and any later
T1 run touch only research files under
`research/external_tech/evidence/v24/T1/`. It does not modify frozen
strategies (`core/supply_demand*.py`, `core/adaptive_strategy.py`,
`tools/research_v4/*`), risk limits, `config.yaml`, qualification thresholds,
paper state/books, services, deployment, staging or live/real-money orders.
No paid API, model or credit is used. The frozen research code at
`/home/ubuntu/edge-research-v4/tools` and `/home/ubuntu/edge/.venv/bin/python`
are used read-only; the fresh public data cache lives under `/tmp` and is
never committed.

## 1. Hypothesis and mechanism

- **Hypothesis:** a single fixed, causal BTC-regime/side guard applied
  gate-first to the frozen C2 funding-tailwind and frozen V19 gate-first VOL
  funding-tailwind rules reduces exposure to the historically negative
  bull/`reversal_up` short buckets and improves net expectancy, profit factor
  and max drawdown (R) versus each frozen baseline on the fresh unseen T1
  pairs.
- **Economic/statistical mechanism:** the frozen funding-tailwind gate is
  structurally short-selective (P23: C2 gate-pass 88.1% SHORT, VOL gate-pass
  92.8% SHORT; accepted C2 funding 2,012 SHORT / 380 LONG). Positive funding
  is often paid by crowded longs during uptrends, so the gate selects SHORT
  entries into positive-carry rallies. In P23 causal BTC-trend buckets, the
  frozen funding-tailwind streams were weakest in `bull` and strongest in
  `bear`/`range`, and C2 funding was weakest in `reversal_up` (P23 primary
  BH-FDR associations: C2 funding `btc_trend` adj p=0.089, `btc_reversal`
  adj p=0.0496; VOL funding `btc_trend` adj p=0.0496). The counterparty is
  the carry-paying crowd and trend-continuation flow; in an established BTC
  bull trend the same funding tailwind can be compensation for fighting the
  dominant trend. The guard avoids new SHORT risk while BTC's causal trend is
  bull/`reversal_up`, without changing entry, stop, target, hold cap,
  funding gate or cost model. This is a hypothesis to test on unseen pairs,
  not a proven causal edge; P23 associations were measured on already-used
  data.
- **What is new versus binding rejections:** this does not re-run, re-tune or
  rescue any binding rejection: V21-T1/T2 (broad-market EMA50 breadth),
  V21-T3/T4 (5-day correlation >= 0.8 / same-side cap 3->1),
  V19-IMP-1/2/3 (carry threshold 1 bp, short-only, ATR rank 0.80),
  V20-C2-E4 (BTC-range filter), DERISK, CORR-0.8, XASSET, M1, M2, M3, H4, H5,
  H6, CARRY-8H, CARRY-7D, SD-V1, SD-V2, SD-U, SD-RJ. The only new object is
  one fixed gate-first side/regime guard defined below, evaluated on pairs
  never used in P23 or prior VIZHI manifests/trials. It is not a parameter
  sweep, not a threshold change, and not a selection among candidate rules.
  **Distinction from V20-C2-E4 (binding rejection):** V20-C2-E4 rejected a
  "C2 only when causal BTC context is `range`" filter (unseen n=567, +0.0651R,
  PF 1.106, did not beat baseline), i.e. an *entry-condition* that removed
  non-range signals for both sides. Guard G is materially different: it
  changes no entry/exit rule at all, keeps every LONG entry, keeps every SHORT
  entry in bear/range/stable BTC context, and rejects only SHORT entries while
  the causal BTC trend is bull/`reversal_up` (a side/regime-exposure cap, not
  a range-only filter). G is therefore not a re-run of V20-C2-E4.

## 2. Data and manifest

- **Fresh data spec (authoritative):**
  `research/external_tech/evidence/v24/FRESH_DATA_SPEC.json`. No other data
  source, traded pair or era is used for the primary decision; the only
  non-traded series is the context-only BTC series explicitly authorized
  below.
- **Venue/feed:** Binance USD-M mainnet public keyless
  `/fapi/v1/klines` (1h) and `/fapi/v1/fundingRate`; no paid feed, no
  credential, no testnet data as evidence, no fallback venue.
- **Pairs (exactly 8, fresh/unseen T1 group):**
  `NEO/USDT:USDT`, `DASH/USDT:USDT`, `ZRX/USDT:USDT`, `BAT/USDT:USDT`,
  `ONT/USDT:USDT`, `QTUM/USDT:USDT`, `KAVA/USDT:USDT`, `SUSHI/USDT:USDT`.
  Venue-native symbol validation is required before request
  (`supports_symbol`, else venue `markets`); unsupported symbols are skipped
  before any request; `BadSymbol`/`MarketNotFound` is learned once and logged
  at INFO, never retried every cycle and never counted as an outage. No pair
  is added, dropped or replaced after results.
- **Context-only BTC series (authorized, never traded):** causal BTC regime
  context requires `BTC/USDT:USDT` 4h candles, fetched from the same public
  keyless Binance USD-M `/fapi/v1/klines` endpoint (`interval=4h`) from BTC's
  first available bar through the fixed cutoff
  `2026-12-15T00:00:00Z`. This series is **context-only**: it is never traded,
  never enters the trade list or any P&L, has no funding requirement beyond
  what the frozen replay needs (none for BTC, which is not traded), and is
  authorized as context-only data under the V24-T1 brief and
  `FRESH_DATA_SPEC.json` (`context_only` for causal BTC regime context).
  Its raw cache lives under `/tmp/v24-t1` (never committed) and it is a
  mandatory input: BTC context data failure (missing bars, venue
  rejection, truncated coverage or data-quality failure) is **fail-closed —
  the trial aborts**, consistent with the "missing/undefined context → reject
  signal" rule. A synthetic BTC context may never be substituted.
- **Window:** per-pair Binance USD-M listing/first available bar through
  entry/exit strictly before the fixed cutoff `2026-12-15T00:00:00Z`.
  Evaluation entries: listing start through `2026-12-15T00:00:00Z`; any
  position or settlement at/after cutoff is excluded/truncated per
  fail-closed rule. There is no dev/holdout reuse from earlier trials: this
  entire T1 panel is the fresh unseen evaluation. Splits below are fixed
  before the fetch.
- **Fixed chronological splits (pre-registered, not data-dependent):**
  primary full-window result; chronological halves by entry timestamp split
  at `2023-06-15T00:00:00Z` (half 1 < split, half 2 >= split); calendar-year
  buckets by entry UTC year; causal regime cuts `btc_trend`
  (bull/bear/range), `btc_reversal` (reversal_up/reversal_down/stable/other),
  `btc_vol` (high/mid/low), side (LONG/SHORT) and pair. These cuts are
  descriptive/stability cuts; no cut is selected for promotion after results.
- **Manifest:** after the approved fetch, the run writes
  `research/external_tech/evidence/v24/T1/DATA_MANIFEST_T1.json` with per-pair
  row counts, first/last timestamps, SHA-256 of raw candle and funding files,
  coverage, request URLs/hashes, data-quality counts and parity evidence,
  **plus the same entries for the context-only `BTC/USDT:USDT` 4h series
  (own row count, first/last timestamp, coverage, SHA-256 of the raw 4h
  candle file and data-quality counts)**. Raw cache path `/tmp/v24-t1` (never
  committed). Only hashes, manifest and evidence JSON are committed.
- **Data-quality gate (fail closed):** same P23 gate on all 8 traded pairs and
  on the context-only BTC/USDT:USDT 4h series (4h bar continuity, zero
  missing/duplicate/misaligned bars, zero OHLC violations, zero NaN or
  non-positive prices, complete coverage through the cutoff; any BTC context
  data failure aborts the trial): zero
  missing/duplicate/misaligned bars, zero OHLC violations, zero NaN or
  non-positive prices, complete aligned 4h resampling; funding zero missing
  expected 8h grid boundaries and zero misaligned/non-finite/duplicate
  settlement rows; dynamic 1h/4h/8h settlement intervals allowed and preserved;
  any pair failing is excluded with an explicit documented reason and the
  run reports the failure. No interpolation, no synthetic bars, no silent
  drop. Trading without full funding coverage fails closed.
- **Causality and no look-ahead:** 1h timestamps are bar open times; aligned
  complete 4h bars use open time `ts` and are only available at `ts + 4h`.
  Indicators and causal context use closed bars through the signal bar `i`
  only: EMA20/50/200 (`span`, `adjust=False`), RSI14, ADX14, ATR14, Donchian
  as in the frozen framework. Entry is the next 4h open; stop is checked
  before target; gaps through stop fill at the open; no future data in any
  feature. Regime definitions are exactly P23 causal definitions:
  - `btc_trend`: `bull` if BTC closed 4h `close > EMA50 > EMA200` and
    `EMA50(t) - EMA50(t-6) > 0`; `bear` if `close < EMA50 < EMA200` and
    `EMA50(t) - EMA50(t-6) < 0`; otherwise `range`.
  - `btc_reversal`: with `btc_trend(i)` and `btc_trend(i-30)` (30 x 4h = 5
    days), `reversal_up` if current `bull` and 30 bars ago not `bull`;
    `reversal_down` if current `bear` and 30 bars ago not `bear`; `stable`
    if unchanged; `other` otherwise/insufficient history. Uses only past
    closed bars.
  - `btc_vol`: `ATR14/close` at `i`, trailing 200 closed-bar percentile rank;
    `high` >= 0.70, `low` <= 0.30, otherwise `mid` (descriptive only for this
    trial; not in the guard).
  - Pair-local `pair_trend`: same formula as `btc_trend` on the traded pair.
  - Funding context: last settled rate with timestamp `<=` entry decision;
    `carry = -side * rate`.
  Required causality proofs before results: a unit test with a synthetic
  contemporaneous signal must show future-return IC ~ 0; a truncation-parity
  test must show that re-running with data truncated at multiple timestamps
  reproduces identical features, labels, entries and trades strictly before
  each truncation; the BTC regime join must use only bars with
  `bar_ts + 4h <= signal_bar_close` / decision time. Any failure aborts the
  trial.

## 3. Costs and funding

- **Fees:** baseline 7.0 bps per side (`fee_per_side_bps`: 7.0); cost stress
  1x / 2x / 3x = 7 / 14 / 21 bps per side applied to both entry and exit.
- **Funding:** include every settled settlement strictly after entry
  through exit (`entry_ms < settlement_ts <= exit_ms`), with the venue's
  actual dynamic 1h/4h/8h intervals and direction sign as in the frozen
  replay. Fail closed on any missing hold settlement; no zero-funding
  fallback, no interpolation, no proxy venue.
- **Slippage/execution model:** frozen research simulator: signal at closed
  4h bar close, market entry at next 4h open, 7 bps/side fee; stop checked
  before target on ambiguous bars; gap-through stop fills at the bar open
  (adverse, not at the stop price); 3R target; frozen hold caps; no
  intrabar look-ahead. Where stop/target ordering matters, the frozen
  stop-first rule is the primary bound and gap-through is reported. 1m
  replay/gap-through count is reported where applicable as a validation
  cross-check, not used to change the rule.
- **Portfolio/MTM conventions for drawdown cross-check:** start equity 1000,
  0.5% equity risk per trade, `max_open=5`, leverage 10, block same pair,
  default same-side cap 3, mark-to-market on closed 4h candles
  (`bar_seconds=14400`) with complete-data requirement; identical
  conventions for baseline and candidate. All metrics are net of the costs
  above.

## 4. Fixed trials and gates

### 4.1 Exact frozen baselines and single fixed candidate guard

All rules import/port the frozen implementations from read-only
`/home/ubuntu/edge-research-v4/tools/research_v4/` (`regime_framework.py`,
`c2_paper_engine.py` / `c2_variant_parity.py`, and frozen V19 VOL gate-first
implementation/evidence as referenced in P23). No threshold, parameter, pair
or gate is tuned after results.

- **Frozen baseline B-C2-FT:** frozen C2 `trend_pullback` (EMA20/50/200,
  RSI14, ADX14, ATR14; frozen `classify`/`_signal('trend_pullback')`; 1.5 ATR
  stop, 3R target, 30-bar cap, next-open entry, stop-first/gap-at-open) with
  the frozen V19 gate-first funding-tailwind filter
  `carry = -side * last_settled_rate >= +0.00005`, applied before entry so a
  rejected signal consumes only its own bar.
- **Frozen baseline B-VOL-FT:** frozen V19 gate-first
  `VOL_EXPANSION_4H` + funding tailwind (`carry >= +0.00005`, gate before
  entry; 1.5 ATR stop, 3R target, 20-bar cap, next-open entry,
  stop-first/gap-at-open).
- **Reference-only B-C2 (no funding filter):** frozen C2 `trend_pullback`
  without the funding gate, reported on the identical fresh data as a
  descriptive reference. It has no adoption gate and cannot be selected as a
  candidate post-results. The primary C2 arm is B-C2-FT because the P23
  negative bull/`reversal_up` bucket evidence was measured on the frozen
  funding-tailwind stream; both C2 streams use the same frozen trend rule.
- **Single fixed candidate guard G (one rule, no sweep):** applied
  gate-first before entry, identically to B-C2-FT and B-VOL-FT:
  > For a new SHORT signal, reject the entry if causal
  > `btc_trend == bull` OR `btc_reversal == reversal_up`. LONG signals are
  > not filtered by G. If the causal BTC context is missing, undefined or has
  > insufficient history at the signal bar close, fail closed and reject the
  > signal.
  The guard consumes only its own signal bar; it does not alter any other
  entry condition, stop, target, hold cap, funding threshold, sizing or cost.
  Under the P23 definition `reversal_up` is a subset of `btc_trend == bull`,
  so the union is deliberately stated and is equivalent to rejecting SHORT
  entries while BTC causal trend is bull (plus the explicit fail-closed
  condition); no threshold, lookback or parameter is varied. No side/regime
  filter is applied to LONG entries and no other bucket condition is used.
- **Implementation/parity gate before candidate results:** independent
  adapter and frozen reference implementation must reproduce the same
  baseline trades trade-for-trade (IDs, entry/exit timestamps, side, R within
  1e-8) on the fresh baseline run; where the committed 730-day C2/VOL
  reference streams are available read-only, the parity gate must reproduce
  them (documented in P23: C2 850/850 baseline, 321/321 funding tailwind,
  VOL 357/357). Any mismatch aborts before candidate evaluation. Parity and
  no-look-ahead tests are written and run before any candidate numbers are
  read.

### 4.2 Fixed trials (no additional variants)

Exactly **2** new primary candidate trials are pre-registered, sharing the
single guard G; no grid, no threshold choices, no alternative lookbacks, no
alternative sides, no subgroup selection:

1. **V24-T1-C2:** B-C2-FT + G versus B-C2-FT, on the fresh T1 panel.
2. **V24-T1-VOL:** B-VOL-FT + G versus B-VOL-FT, on the fresh T1 panel.

Reference stream B-C2 (no funding filter) is reported descriptively only.
No other variant is run. If a code/parity/data-quality failure occurs, that
is reported as a failure, not repaired by changing the rule.

### 4.3 Primary metric and acceptance gates (all required per arm)

All metrics are net of fees 7 bps/side plus settled funding, on the fresh
T1 full window unless stated. `max_dd_r` is defined as the positive
peak-to-trough drawdown magnitude in R (0 = no drawdown); "no worse" means
candidate `max_dd_r <= baseline max_dd_r` (equivalently signed drawdown no
more negative). A candidate must pass **every** gate; no gate may be added,
removed or weakened after results:

1. **Data/parity:** 8/8 pair data-quality pass (or documented fail-closed
   exclusion), causality/truncation tests pass, parity gate passes.
2. **Sample adequacy:** candidate `n >= 40` trades on the fresh window; if
   `n < 40` the verdict is `INSUFFICIENT` (not a pass), and no rescue tuning
   is allowed. Baseline and candidate counts are both reported; candidate n
   may be lower due to rejected signals, but `n >= 40` is mandatory.
3. **Net expectancy:** candidate net expectancy R `> 0` and candidate
   expectancy `>` baseline expectancy on the identical data/window.
4. **Profit factor:** candidate PF `>= 1.10` and candidate PF `>` baseline
   PF on the identical data/window.
5. **Drawdown:** candidate `max_dd_r <= baseline max_dd_r` (no worse);
   total R, win %, losing streak and drawdown are reported.
6. **Year-bucket stability:** calendar-year buckets by entry UTC year with
   `n >= 5`; require at least 2 such buckets exist and `>= 60%` of them have
   positive candidate expectancy. (If fewer than 2 such buckets exist, the
   stability gate is not satisfied and the verdict is `INSUFFICIENT`.)
7. **Chronological halves:** each fixed half (`< 2023-06-15T00:00:00Z` and
   `>= 2023-06-15T00:00:00Z`) with `n >= 5` must have candidate net
   expectancy `> 0`; both halves' metrics versus baseline are reported. A
   half with `n < 5` is reported as insufficient, not silently dropped.
8. **Cost stress:** at 2x fees candidate net expectancy `> 0`, PF `>= 1.05`,
   and candidate expectancy/PF must still beat baseline at 2x; at 3x fees
   candidate net expectancy `> 0` (PF and total R reported). Funding stress
   is the same settled funding; missing funding fails closed.
9. **Side split:** LONG and SHORT metrics (n, win %, expectancy R, PF, max
   DD R, total R) are reported separately for candidate and baseline; no
   side is merged to hide a negative side and no side is selected for
   promotion after results. A side with `n >= 10` and negative expectancy is
   reported as a failed-side diagnostic and blocks a claim of symmetric
   improvement (it does not change the full-sample numeric gates).
10. **Portfolio drawdown/bootstrap and MTM:** using the fixed portfolio
    conventions above (0.5% risk/trade, max_open 5, leverage 10), compute
    calendar-bucket portfolio bootstrap `P(DD >= 15% of equity)` at the
    proposed risk fraction with the portfolio-bootstrap tool
    (`tools/portfolio_bootstrap.py`, resampling calendar buckets, not
    trade-level resampling) and cross-check with mark-to-market
    (`tools/portfolio_mtm.py`, realised/MTM drawdown, concurrency, margin,
    funding, gaps, count of exits < -1R). Require candidate
    `P(DD >= 15%) <= baseline` and MTM max drawdown no worse than baseline.
    The MTM cross-check is **mandatory** for this trial, not optional:
    `tools/portfolio_mtm.py` (present in the repo alongside
    `tools/portfolio_bootstrap.py`) must be applied under the stated
    conventions (start equity 1000, 0.5% risk/trade, `max_open=5`, leverage
    10, 4h mark `bar_seconds=14400`, complete-data requirement) to both
    baseline and candidate streams on the fresh T1 panel; if the tool cannot
    be applied (e.g. a documented data/concurrency limitation), the run must
    state the concrete technical reason and the counts that prevented it — a
    silent skip or "not applicable" without that record fails this gate. Both
    values and the exact tool commands are reported. Regime MC is diagnostic
    only and never lowers a risk number.
11. **Multiple-testing/statistical accounting:** see §5; candidate must pass
    the pre-registered BH-FDR/DSR/PBO accounting and the primary net
    expectancy test versus zero/baseline on non-overlapping/calendar-bucket
    inference (overlapping trades reported only as precision).
12. **Independent reproduction:** reviewer must independently reproduce the
    committed command, manifest hashes, parity, and all gate numbers from
    raw public data + frozen code; failure of reproducibility fails the
    trial.

### 4.4 Holdout/unseen rule and kill criteria

- The T1 fresh panel is unseen for this rule; it is evaluated once after the
  pre-registration commit and data-quality/parity/causality gates pass. No
  pricing, indicator, regime or gate may be recomputed after seeing results.
- Kill/stop rules: abort immediately on any data-quality/funding-coverage
  failure, any BTC context data failure (missing/truncated/invalid
  `BTC/USDT:USDT` 4h context), parity mismatch, causality/truncation failure,
  missing symbol validation, or if the frozen baseline cannot be reproduced. Stop the arm
  at its first failed gate; record the measured numbers and verdict; do not
  rescue or re-tune. A failed arm is not evaluated on ad-hoc subgroups and
  cannot be promoted from a later split.

## 5. Multiple-testing and statistical validation

- **Trial count and family:** this is **2** new primary candidate trials
  (C2 and VOL arms) in the C2/VOL funding-tailwind guard family; the ledger
  trial count and family count after this trial are recorded from
  `docs/recovery/STRATEGY_TRIAL_LEDGER.md` / the V22 audit register before
  results. No hidden variants, no extra pair/side/regime tests enter the
  primary family.
- **Fixed deterministic seeds (pre-registered, no post-hoc choice):** all
  resampling/permutation/bootstrap statistics (calendar-bucket portfolio
  bootstrap, half/regime cuts, cost-stress resampling, primary inference and
  DSR variance resampling) use seed **`20261221`** with **2,000 resamples**
  (minimum; more only if pre-stated and identical for baseline and
  candidate). The block-length estimator is fixed: **stationary bootstrap
  block length from `mc_robustness.optimal_block_length` (Politis–White 2004
  with the Patton–Politis–White 2009 correction), applied to the 24h
  calendar-bucket realised-R series (`bucket_hours=24`)**. If a tool's
  default seed differs (`mc_robustness.simulate`,
  `tools/portfolio_bootstrap.py` and `tools/portfolio_mtm.py` default
  `seed=7`), the run invokes the tool functions/CLI with `seed=20261221` (or
  records the exact seed used, identical for baseline and candidate) and
  commits the seed in the evidence JSON. No seed may be chosen after seeing
  results.
- **Primary inference:** for each arm test candidate net expectancy > 0 and
  candidate > baseline using a calendar-bucket bootstrap / block resampling
  that respects time overlap (non-overlapping targets for inference;
  overlapping windows may be reported for precision only), with seed
  `20261221`, 2,000 resamples and the stationary block-length estimator
  above. Report effect size, CI and p-value. BH-FDR at `q < 0.10` across
  the 2 pre-registered primary arm tests (and the ledger multiplicity
  accounting); a pass requires the adjusted primary result to meet the gate,
  not only an unadjusted point estimate. Sixteen-block CSCV PBO is reported where trade count
  permits (`n >= 32`); if not meaningful it is reported `NA` with reason, not
  treated as a pass. DSR is computed against the cumulative ledger trial
  count/variance and must be `>= 0.95` for a candidate to be called a pass;
  the raw trial/variance inputs and code are committed.
- **Descriptive tests:** calendar-year, half, regime, side and pair cuts are
  reported with their n and are not used to select a different rule. No
  subgroup p-hacking, no post-hoc threshold search, no claiming significance
  from an unadjusted cut.
- **Metrics reported for every arm and reference:** n, win %, expectancy R
  with CI, PF, total R, max drawdown R, losing streak, cost-stress 1x/2x/3x,
  yearly and half stability, side split, regime bucket table, portfolio
  bootstrap `P(DD >= 15%)`, MTM drawdown and exits < -1R, plus exact
  commands, seeds, manifests and raw evidence JSON paths.

## 6. Rollback and safety

- **Files/state touched:** only research files under
  `research/external_tech/evidence/v24/T1/` (this pre-registration, later
  manifest/evidence/README if the approved run happens). No frozen strategy,
  risk setting, `config.yaml`, qualification threshold, paper state/book,
  service, deployment, staging or live/real-money state is touched.
- **Rollback:** revert the research commit(s); no production impact. The
  approved run must be reproducible from raw `/tmp/v24-t1` hashes and must
  not commit raw data.
- **Safety:** paper/research only; no real-money orders; no exchange
  accounts; no credentials; no paid API/model/credit; no modification of
  running rules. Any future implementation or paper trial requires separate
  owner approval and separate pre-registration.

## 7. Results and decision (to be completed after the run only)

**No result exists yet.** This is a draft pre-registration; all fields below
are intentionally blank until an owner-approved, committed run completes.
No data were fetched and no backtest was run for this file.

| Field | Value |
|---|---|
| Completed UTC | PENDING |
| Raw evidence path(s) | PENDING (`research/external_tech/evidence/v24/T1/...`) |
| n / win % / expectancy R / PF / total R / max DD | PENDING |
| Cost stress 1x / 2x / 3x | PENDING |
| Fold/regime stability | PENDING |
| Out-of-sample result (if unlocked) | PENDING — T1 fresh panel is the unseen evaluation; no holdout reuse |
| Multiple-testing diagnostics | PENDING |
| Decision | PENDING (`ADOPTED` / `PAPER_ONLY` / `REJECTED_AT_DEV` / `REJECTED_OOS` / `INCONCLUSIVE`) |
| Limitations and next trigger | PENDING |

**Decision rule to apply later:** each arm is `PASS_CANDIDATE` only if every
gate in §4.3 and §5 passes; otherwise it is `REJECTED` at the first failed
stage or `INSUFFICIENT` for n/data limitations, with measured effect
recorded and no rescue tuning. A passing arm is at most a paper-only research
candidate pending independent reproduction and separate owner approval; no
strategy/config/risk/paper-state change is authorized by this trial.
