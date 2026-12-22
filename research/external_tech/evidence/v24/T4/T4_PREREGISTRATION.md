# V24-T4 — Pre-registration: Adaptive volatility/regime context

**Stage:** DRAFT PRE-REGISTRATION ONLY. **No fresh data has been fetched, no
backtest has been run, and no result for this trial exists yet.** This file is
written before any fetch, panel build or calculation. No rule, feature,
threshold, pair, period, split, seed or gate may be changed after results are
seen.

**Research-only declaration.** This trial is an authorised autonomous
research investigation. It does **not** create or modify a strategy rule, does
not re-enable a disabled mode, does not change `config.yaml`, risk limits,
qualification thresholds, paper state, services, deployment, or any
production/live/real-money trading, and does **not** place or permit any order
(paper/research data only, no exchange account, no credential, no paid API).
Any candidate promotion, implementation or deployment requires a separate
explicit owner approval after this trial ends.

---

## Required header

| Field | Value |
|---|---|
| Trial ID | `V24-T4` |
| Date (UTC) | 2026-12-22 |
| Owner approval | Owner authorization of 2026-12-21 for autonomous V23/V24 independent investigation of T1–T4 (research-only; no strategy/config/risk/paper-state/service/production change; any candidate promotion or deployment requires separate explicit owner approval). Recorded exactly as authorized: research-only, **no promotion approval**. |
| Pre-registration commit | Recorded in `research/external_tech/evidence/v24/T4/PREREGISTRATION_COMMIT.json`, written by the runner immediately after committing this file and before any fresh data fetch/analysis; that JSON records the exact git commit hash and the SHA-256 of this pre-registration file (the file itself cannot embed its own commit hash, so the commit record is the external JSON, not a placeholder here). |
| Status | `APPROVED_TO_RUN` (research-only, no promotion) |
| Parent/family | `ADAPTIVE` (existing family: frozen `core/adaptive_strategy.py`; prior adaptive passes V17-ADP1, V17-ADP2, V18-ADP structure filters, V18-730 baseline completion, P23 `adaptive_committed` descriptive stream) |
| Cumulative trial count | 103 ledger trials recorded at P23 + V24 T1–T4 (4 new this cycle) = **107** used for DSR/PBO accounting; family ADAPTIVE count after this trial: 5 recorded adaptive passes (B-ADP baseline, V17-ADP1, V17-ADP2, V18-730, V24-T4) |
| Fresh data spec | `research/external_tech/evidence/v24/FRESH_DATA_SPEC.json` (spec_version 1, `tasks.T4`, `context_only`) |
| Hypothesis family | Adaptive volatility/regime context (single fixed causal rule) |

---

## 1. Hypothesis and mechanism

### 1.1 Hypothesis (one falsifiable sentence)

For the frozen `AdaptiveStrategy` (frozen rules, both reversal modes kept
disabled, frozen market filter kept), a single fixed causal BTC 4h
volatility-regime entry condition — *enter only when the decision-time causal
BTC 4h ATR/close percentile rank is in the "high" bucket* — improves net
expectancy per trade and profit factor versus the frozen baseline and does
not worsen max drawdown in R, on fresh unseen Binance USD-M 1h pairs in the
pre-registered evaluation window 2024-12-15T00:00:00Z … 2026-12-15T00:00:00Z,
after realistic fees (7 bps/side) and all settled funding.

### 1.2 Economic/statistical mechanism

`AdaptiveStrategy` trades breakouts-and-retests and trend pullbacks in the
direction of the BTC market leader's strong trend (`market_filter`: BTC
4h ADX ≥ 35 and direction over 7 days), with 0.65 ATR stops and a 2.6R target
pulled to the nearest confirmed swing. Volatility clusters in time (vol
persistence) and breakout follow-through is conditional on the volatility
state: in low/mid BTC volatility the 2.6R target is rarely reached before the
stop is clipped, while in high BTC volatility moves extend far enough for the
positive-skew 2.6R payoff to be realised. The other side of these trades is
liquidity-providing mean-reversion flow that is compensated in quiet (low
volatility) conditions and replenished only when volatility is elevated; a
breakout trader who trades the same rule in quiet regimes pays fees and
stop-outs to those providers. P23 measured exactly this conditional structure
on the existing committed Adaptive stream (8 core pairs, 2022-09-24..2026-12-04,
318 trades): BTC vol high **+0.430R**, mid **−0.273R**, low **−0.624R**,
permutation BH-adjusted p = 0.0224 — a *hypothesis*, not a verified rule
(overall CI −0.209..0.414 includes 0, low bucket n=45, 3× cost stress
−0.010R). This trial tests the one fixed causal rule implied by that
hypothesis on data never used to form it.

### 1.3 What is new versus binding rejections (explicit non-overlap)

This trial does **not** re-run, re-tune or rescue any of the binding
rejections: V21-T1, V21-T2, V21-T3, V21-T4, V19-IMP-1, V19-IMP-2, V19-IMP-3,
V20-C2-E4, DERISK, CORR-0.8, XASSET, M1, M2, M3, H4, H5, H6, CARRY-8H,
CARRY-7D, SD-V1, SD-V2, SD-U, SD-RJ.

Differences from the rejected / insufficient Adaptive variants:

- **V17-ADP1 (`strict_trend`, pair 4h EMA50/200 + slope), V17-ADP2 / F-2
  (BTC 4h structure filter), V18-ADP (structure filters), F-1 (4h
  structure):** those filtered on *trend/structure* (EMA50/200, slope,
  breakout structure). This trial conditions on the **volatility level**
  (BTC 4h ATR/close percentile rank), a different causal dimension, and does
  not touch structure, trend or the already-enforced trend gate.
- **F-3 (pair ATR%/volume z-score filter family, including the negative
  Adaptive low-ATR bucket):** F-3 filtered on **pair-local** `atr_pct` of the
  traded pair using in-sample FDR bucket selection and was rejected as a
  filter family (its single FDR survivor was negative and reversed in
  holdout). This trial uses a **market-leader (BTC) 4h** volatility *rank*
  (relative, rolling 200-bar, no full-sample quantile) with the threshold
  fixed in advance from the published P23 definition (high = rank ≥ 0.70),
  on fresh unseen pairs/window; it does not re-select any bucket from results.
- **V18-730 / B-ADP Adaptive baseline (INSUFFICIENT_EVIDENCE, 730-day
  +0.094R, PF 1.12) and V18-ADP-CONC (June concentration):** this trial does
  not re-run the 730-day 10-pair panel or the June/365-day evidence; it runs
  on 8 disjoint fresh pairs on a fresh window.
- **V18-PORT / V19-PORT / V21-T3 / V21-T4 portfolio overlays:** no portfolio
  combination, allocation, risk-fraction or correlation claim is made; single
  book only, frozen risk (1% per trade research convention).
- **T3 exit-policy (giveback) and T1/T2 C2/VOL regime/funding-gate work of
  V24:** different strategy (Adaptive), different mechanism (leader
  volatility regime on entries), different pair group. V24-T4 uses the T4
  fresh pair group only (disjoint from T1/T2/T3).

No post-hoc overlay, no threshold rescue, no re-selection of a rejected
family. One candidate rule, one evaluation, all gates fixed here.

---

## 2. Data and manifest

### 2.1 Primary venue/feed

Binance USD-M mainnet **public keyless** data only:
`https://fapi.binance.com/fapi/v1/klines` (1h candles per traded pair; 4h
candles for the context-only BTC series) and
`https://fapi.binance.com/fapi/v1/fundingRate` (settled funding). Never
staging testnet data. No paid feed, no credential. Raw files are read from the
read-only mount `/tmp/data/fresh` in the implementation/review sandbox; the
raw host cache outside the sandbox is never committed.

### 2.2 Pairs (fixed; T4 fresh group)

Traded pairs (8, exact):

`RSR/USDT:USDT`, `BEL/USDT:USDT`, `ZEN/USDT:USDT`, `SFP/USDT:USDT`,
`COTI/USDT:USDT`, `CHR/USDT:USDT`, `ALICE/USDT:USDT`, `GTC/USDT:USDT`.

Every market-data path must verify the venue lists the symbol (its own
`markets`/`exchangeInfo` answer) before requesting it; an unsupported symbol
is skipped and logged once (no silent fallback to another venue). This group
is disjoint from the P23 20-pair panel, the Adaptive committed 8-pair stream
(BTC/ETH/SOL/XRP/DOGE/ADA/BNB/LTC), the V4/V18/V21 universes, and the T1/T2/T3
groups in `FRESH_DATA_SPEC.json`.

**Context-only series (never traded, no funding requirement):**
`BTC/USDT:USDT` 4h candles from the same public keyless klines endpoint, used
only for the causal `btc_vol` context (and for reporting the other P23 causal
BTC context labels). Per `FRESH_DATA_SPEC.json` `context_only`: included in
the data-quality gate and manifest with SHA-256/row counts; **failure is
fail-closed (abort the task data)**.

### 2.3 Window, cutoff, splits

- **Cutoff:** `2026-12-15T00:00:00Z` — no bar with close time after the cutoff
  is used; funding settlements after the cutoff are ignored.
- **Evaluation window (entries):** entries with decision/entry timestamp in
  `[2024-12-15T00:00:00Z, 2026-12-15T00:00:00Z)` (entries fixed to
  2024-12-15..2026-12-14 per `FRESH_DATA_SPEC.json`). Warmup uses each pair's
  full history from its listing (indicators must be at their mature values
  before 2024-12-15; no trade before 2024-12-15T00:00:00Z counts). No exit
  executes after the last usable closed bar, 2026-12-14 23:00 UTC (the bar
  open at 23:00 closes at the 2026-12-15T00:00:00Z cutoff), and no bar after
  the cutoff is read. A position still open at that last usable closed bar
  is closed at that bar's close with reason `End`, reported (`n_end`); this
  `End` close is a truncation convention applied identically to both streams
  (`T4-BASE` and `T4-C1`) and is covered by the truncation-parity causality
  test of §2.6(c) (the same convention is replayed on truncated data).
- **Chronological halves (fixed):** early half = entries `< 2025-12-15T00:00:00Z`;
  late half = entries `>= 2025-12-15T00:00:00Z`. Both halves of both streams
  (baseline and candidate) reported with the same metrics.
- **Calendar-year buckets (fixed):** by entry calendar year → 2024 (partial,
  17 days), 2025 (full), 2026 (partial, to Dec 14). The ≥60% positive-bucket
  gate is applied exactly as stated in §4.4 over buckets with n ≥ 5.
- **Unseen status:** this window and pair group are fresh unseen data for the
  Adaptive strategy family (never used in P23 or any prior VIZHI trial). The
  evaluation is run **once**; there is no dev/holdout unlock sequence inside
  this pre-registration, so the single fresh evaluation is the whole test and
  a failure ends the trial without rescue.

### 2.4 Manifest

The validated manifest committed on the task branch is
`research/external_tech/evidence/v24/T4/DATA_MANIFEST_T4.json`. It is built
during the implementation stage from the read-only mount `/tmp/data/fresh`
and must contain, for every traded pair (1h klines + funding) and for the
context-only BTC 4h series: source URL pattern, request parameters, row
count, first/last bar timestamp, SHA-256 of every raw file, gaps/missing
bars, duplicates, alignment, OHLC violations, NaN/non-positive prices,
zero-volume bars, and the funding grid/tail coverage result. Raw files are
referenced at `/tmp/data/fresh` and never committed; only the manifest and
evidence JSON are committed. At this draft stage the manifest path is
declared here, not yet produced — no data has been fetched.

### 2.5 Data-quality gate (fail-closed)

Command (implementation stage):

```
/home/ubuntu/edge/.venv/bin/python tools/data_quality_gate.py \
  --manifest research/external_tech/evidence/v24/T4/DATA_MANIFEST_T4.json \
  --json research/external_tech/evidence/v24/T4/data_quality_gate_t4.json
```

Required result, identical to the P23 gate: for the 8 traded pairs and the
BTC 4h context series, **0 missing bars, 0 duplicates, 0 misaligned
timestamps, 0 OHLC violations, 0 NaN rows, 0 non-positive prices**; funding
**0 missing expected 8h grid boundaries, 0 misaligned, 0 non-finite, 0
duplicates** per pair over the required hold coverage, with the venue's
actual dynamic funding intervals (1h/4h/8h) accepted only when confirmed from
the venue's own settled records. Thresholds are fixed: any defect is
fail-closed.

- A pair that fails the gate is excluded with an explicit documented reason
  (never silently dropped, never back-filled, never replaced by another
  venue/pair).
- If **fewer than 6 of the 8 traded pairs** pass the gate, or the BTC 4h
  context fails validation, the trial aborts without a result
  (`INCONCLUSIVE — DATA`, kill criterion K1).
- A pair whose listing history provides fewer than the strategy's minimum 80
  closed 1h bars before 2024-12-15T00:00:00Z is documented as "insufficient
  warmup" and contributes no trades until it has 80 bars. This 80-bar figure
  is only a hard lower bound beneath the §2.3 maturity requirement: the
  frozen indicators (higher-timeframe EMA50, ADX, rolling volume/ATR
  windows) need several hundred closed bars, §2.3 requires mature indicator
  values before 2024-12-15, and all 8 pairs listed years earlier, so the
  80-bar floor never binds in this window. Only the 6-of-8 abort rule can
  stop the trial.

### 2.6 Causality (no look-ahead; fail-closed joins)

Candle timestamps are **bar OPEN times**; a 1h bar at `ts` is closed at
`ts+1h`, a 4h bar at `ts` is closed at `ts+4h`. Rules:

1. The setup is judged on closed bar `i` from bars `0..i` only (frozen
   `AdaptiveStrategy` `_setup` / `_frame` semantics, with pivots confirmed only
   once the bars to their right have printed).
2. **Entry is the next contiguous bar's open** (`i+1`); a missing or
   non-contiguous next bar skips the trade rather than inventing a fill.
3. The candidate's `btc_vol` label at the decision is computed from closed
   BTC 4h bars only with close time ≤ the decision time
   (`signal_bar_close = ts_i + 1h`): `btc_vol(i)` = rank of BTC 4h
   `ATR14/close` at the last BTC 4h bar closed by that time, among the
   trailing 200 closed BTC 4h bars including it (P23 definition with a
   stricter fail-closed warmup floor: `high` if rank ≥ 0.70, `low` if
   rank ≤ 0.30, else `mid`; rank = fraction of the 200 values ≤ the current
   value, ties included, as defined in `tools/p23_common.py`). Note that
   `tools/p23_common.py` labels `unknown` when fewer than 20 finite trailing
   values exist; this trial vetoes any label below the full 200 closed BTC 4h
   bars, which is strictly internal to the pre-registration and immaterial in
   practice (BTC has far more than 200 closed 4h bars before 2024-12-15). If
   fewer than 200 closed BTC 4h bars exist, or the rank is not finite, the
   label is `undefined` and the candidate **does not enter** (fail-closed).
4. No full-sample quantiles, no smoothing across the boundary, no future
   returns, no hindsight bucket labels in any entry feature. Post-hoc
   descriptive context (pair hold return, BTC hold return) is labelled
   ex-post and never used as an entry feature.
5. The frozen market filter's leader join is identical to the frozen engine
   (BTC 1h last closed bar at the decision, BTC 4h last closed bar current; a
   stale leader skips the decision, it does not trade on an old read), with
   the frozen `assert_leader_causality` check.

**Required causality proof (before any result is trusted):**
(a) synthetic contemporaneous-signal test — a fabricated signal using the
entry bar's own return must show future-return IC ≈ 0 and the rule must still
enter at the next open; (b) future-bar perturbation — replacing all bars
after an intermediate timestamp `T` with perturbed data must leave every
trade, label and feature strictly before `T` bit-identical; (c) truncation
parity — replaying on data truncated at `T` must reproduce the same trades
before `T` (1e-12) as the full run; (d) label-alignment unit tests for the
`btc_vol` rank boundaries (rank exactly 0.70 → high, 0.30 → low) and for the
`ts+4h ≤ decision` join. A failed causality test fails the trial
(kill criterion K3).

---

## 3. Costs and funding

- **Fees (baseline):** **7.0 bps per side** (`FRESH_DATA_SPEC.json`
  `costs.fee_per_side_bps = 7.0`), charged on entry notional and exit notional
  (round trip 14 bps expressed in R via the trade's risk `risk0`).
- **Cost stress (fixed):** 2× = 14 bps/side, 3× = 21 bps/side, recomputed on
  the same trades (deterministic re-costing, identical entries/exits).
- **Execution/slippage model (fixed, frozen-v4 next-open conventions):**
  signal on the closed bar, entry at the next contiguous bar's **open**; for
  exits: an opening gap through stop or target fills at the open (gap-through
  reported), otherwise intrabar **stop is checked before target** (ambiguous
  bars resolve stop-first), exit at the stop or the target (2.6R target pulled
  to the nearest confirmed swing obstacle, frozen `_target`); no time cap (the
  frozen Adaptive has none — P23 exit mix 30.5% TP / 69.5% SL with 0 time
  exits); `breakeven_at_r = 0` (no stop move); cooldown 3 bars after an exit;
  one fill per setup. No additional spread or impact term is added beyond the
  7 bps/side baseline; the 2×/3× stress is the pre-registered cushion, and the
  count of exits worse than −1R is reported alongside gap-through exits.
- **Funding:** every **settled** funding settlement **strictly after entry
  through exit** (entry time < settlement time ≤ exit time), charged to R via
  the side sign (`funding_cost_r` exactly as the frozen research replay), with
  the venue's dynamic 1h/4h/8h intervals allowed. **Fail closed on any missing
  hold settlement:** a trade whose hold window has a missing/incomplete
  funding settlement is excluded and counted (`excluded_incomplete_funding`),
  never assumed zero; if any pair has incomplete funding coverage over the
  window the pair is documented and the funding coverage gate must report
  100% for every counted trade hold before any trade is used.
- **Cost accounting is reported for both streams** (baseline and candidate)
  and at 1×/2×/3×, with gross R, net R, fee R and funding R per trade.

---

## 4. Fixed trials and gates

### 4.1 Exact frozen baseline (stream `T4-BASE`)

The frozen `AdaptiveStrategy` from this repository's
`core/adaptive_strategy.py` (commit of the task branch; frozen, not modified),
driven by the frozen research next-open replay engine
(`/home/ubuntu/edge-research-v4/tools/research_v4/replay.py` semantics, read
only), on the 8 traded pairs, 1h, with 4h higher-timeframe regime frames, and
the BTC `market_filter` leader context. Parameters are exactly the shipped
config + code defaults:

`disabled_modes = {LIQUIDITY_REVERSAL, RANGE_SWEEP_REVERSAL}` (preserved
disabled), `market_filter.enabled=true`, `leader=BTC/USDT`,
`min_leader_adx=35`, `require_leader_direction=true`,
`direction_lookback_bars=168`, `tp_r_multiple=2.6`, `min_trade_score=82`,
`strong_trade_score=90`, `structure_lookback=20`, `pivot_left=2`,
`pivot_right=2`, `adx_trend=23`, `adx_range=17`, `rsi_long_trigger=52`,
`rsi_short_trigger=48`, `min_rvol=0.85`, `breakout_rvol=1.20`,
`stop_buffer_atr=0.65`, `max_stop_loss_percent=5.0`,
`require_sweep_for_reversal=true`, `cooldown_bars_after_exit=3`,
`max_fills_per_zone=1`, `trend_ema=50`, `setup_ttl_bars=24` (24h / 1h),
`risk_percent=1.0` (research convention, paper start equity 100),
`breakeven_at_r=0`. **No frozen rule is changed.**

### 4.2 Exact single candidate rule (stream `T4-C1`)

`T4-C1` = the frozen baseline of §4.1 with **one** added causal entry veto,
identical in every other respect (same setups, scoring, market filter, stop,
target, cooldown, size, disabled modes, exits, costs):

> **C1 — High-BTC-volatility entry gate:** drop any entry whose decision-time
> causal `btc_vol` label (BTC/USDT:USDT 4h, closed bars only, close time ≤
> signal-bar close, `ATR14/close` percentile rank over the trailing 200 closed
> 4h bars including the current one, ties-included rank, P23 definition) is
> **not `high`**, where `high` means rank ≥ 0.70. `mid`, `low` and `undefined`
> all veto the entry. A vetoed setup is dropped on its own bar: it consumes
> that decision and the engine continues normally on subsequent bars (no
> re-entry on the same setup, no relaxing of any other gate).

There is **no** parameter sweep of the 0.70 threshold, no "mid-or-high"
variant, no side-specific or size-scaled variant, no change to `btc_vol`
definition, and no alternative threshold. The candidate trade set must be an
exact subset of the baseline trade set: every `T4-C1` trade must match a
`T4-BASE` trade on pair, side, entry timestamp/price, exit timestamp/price,
stop, target, and differ only by being retained by the gate; any mismatch
fails the parity audit (kill criterion K4).

### 4.3 Exact trials list (no variants after results)

| # | Stream | Rule | Cost levels |
|---|---|---|---|
| 1 | `T4-BASE` | frozen AdaptiveStrategy (§4.1) | 1×, 2×, 3× (same trades re-costed) |
| 2 | `T4-C1` | frozen AdaptiveStrategy + C1 high-BTC-vol entry gate (§4.2) | 1×, 2×, 3× (same trades re-costed) |

That is the complete, closed set of runs. No additional variant, threshold,
pair, window, side filter or parameter neighbour is run after results. (If a
post-result run is wanted it requires a new trial ID and a new
pre-registration.)

### 4.4 Gates (fixed before running; pass needs ALL; stricter than minimum)

Primary metric: net expectancy per trade in R at 1× cost on the fresh window
`2024-12-15..2026-12-14`, reported with the frozen-baseline comparison.

| Gate | Threshold (candidate `T4-C1`, 1× cost unless stated) |
|---|---|
| G1 net expectancy | > 0 R per trade |
| G2 profit factor | ≥ 1.10 |
| G3 improvement vs baseline | candidate expectancy > baseline expectancy **and** candidate PF > baseline PF |
| G4 drawdown | candidate trade-sequence max drawdown in R **≤** baseline max drawdown in R (no worse) |
| G5 sample adequacy | candidate n ≥ 40 trades (otherwise `INCONCLUSIVE — n`), and n ≥ 60% of baseline trades for the comparison claim to be called broad |
| G6 calendar-year buckets | ≥ 60% of buckets with n ≥ 5 positive (only enforced when ≥ 2 such buckets exist; else reported as insufficient buckets) |
| G7 chronological halves | candidate expectancy > 0 in both fixed halves (early `<2025-12-15T00:00:00Z`, late `≥2025-12-15T00:00:00Z`) |
| G8 cost stress | candidate net expectancy > 0 at **2×** and at **3×** fee stress |
| G9 sides | for each side (LONG, SHORT) with n ≥ 15: candidate expectancy ≥ 0; sides with n < 15 reported as insufficient (no claim) |
| G10 funding integrity | 100% of counted candidate + baseline trades have complete settled-funding coverage over their hold; 0 excluded for missing funding, or an explicit documented count with the trade excluded (fail-closed) |
| G11 concentration | no single pair contributes > 50% of candidate total R (when candidate total R > 0) |
| G12 portfolio bootstrap | calendar-bucket stationary bootstrap `P(DD ≥ 15% at 1% risk/trade)` ≤ 0.10 **and** ≤ baseline `P(DD ≥ 15%)`; `P(DD ≥ 10%)` reported for both at 1% risk (5,000 resamples, seed 20261221, block length from `tools/mc_robustness.optimal_block_length` / Politis–White, fallback fixed 5-day block if < 10 non-zero days) |
| G13 MTM cross-check | `tools/portfolio_mtm.py` at matched 1% risk: candidate MTM max drawdown ≤ baseline MTM max drawdown; MTM/realised, concurrency, margin, funding and count of exits worse than −1R reported for both |
| G14 parity/causality | baseline parity (`T4-BASE` reproduces frozen engine semantics; leader causality assertion passes), candidate ⊂ baseline audit, all §2.6 causality tests pass, truncation parity passes |
| G15 independent reproduction | reviewer independently re-runs the evaluation from committed evidence (per-trade CSV/JSON for `T4-BASE` and `T4-C1`, the documented replay commands, fixed seed 20261221, frozen/read-only code and the committed manifest) and reproduces the reported expectancy/PF/max-DD/bucket/bootstrap metrics to deterministic tolerance; any mismatch is recorded and blocks the decision |

Statistical-gate items reported (not pass/fail thresholds unless stated):
two-sided permutation test of the high-vol gate effect (10,000 label
permutations of the `btc_vol` label across decision bars with the exact rule
re-applied, seed 20261221), BH-FDR at q < 0.10 across the pre-registered
primary test family (this trial's single primary test; the four V24 T1–T4
primary tests are BH-adjusted together when all four are reported),
DSR/PBO diagnostics from `tools/statistical_validation.py` with trial count
**107** (103 ledger + V24 T1–T4) and explicit caveat that these are trade-R
sequences, 95% CI for expectancy via stationary bootstrap (2,000 resamples,
seed 20261221, block length as above), cost stress 1×/2×/3×, regime tables
(`btc_vol`, `btc_trend`, `btc_reversal`, `pair_trend`) with n and CIs as
descriptive context only (no bucket may be selected as a filter from these
results).

**Independent reproduction (binding).** No decision is recorded in §6 until
the reviewer has independently re-run the evaluation from the committed
evidence — the per-trade CSV/JSON for `T4-BASE` and `T4-C1`, the documented
replay commands, fixed seeds 20261221, the frozen read-only code and the
committed manifest `research/external_tech/evidence/v24/T4/DATA_MANIFEST_T4.json`
— and reproduced the reported expectancy, PF, max drawdown in R,
calendar-year/half bucket metrics and portfolio-bootstrap metrics to
deterministic tolerance. Any mismatch is recorded in §6 and blocks the
decision (kill criterion K7).

### 4.5 Holdout / unseen rule and decision rule

The fresh unseen window is the **only** evaluation; it is run once. There is
no second unlock and no post-result parameter adjustment. A failed gate ends
the trial (`REJECTED_OOS` / `INCONCLUSIVE` as appropriate) with the measured
effect recorded (including negative expectation/negative gate results) in the
trial ledger and evidence; no rescue run, no re-tuning, no re-selection.

### 4.6 Kill criteria (stop immediately, record reason)

- **K1:** data-quality gate fails for the BTC 4h context, or fewer than 6 of
  the 8 traded pairs pass the gate, or the committed manifest/hash check fails.
- **K2:** funding coverage for any counted hold is incomplete and unresolved
  (fail-closed).
- **K3:** any causality test fails (synthetic contemporaneous IC,
  future-bar perturbation, truncation parity, label alignment/join).
- **K4:** baseline parity or candidate-subset-of-baseline audit fails.
- **K5:** candidate n < 40 trades (trial reports `INCONCLUSIVE — n`, no edge
  claim).
- **K6:** any evidence that a gate was added/removed/weakened after results, or
  any parameter/threshold/pair/window change after results (trial void,
  recorded as rejected).
- **K7:** independent reviewer reproduction (§4.4 G15) mismatches the reported
  metrics beyond deterministic tolerance (decision blocked and mismatch
  recorded until resolved).

---

## 5. Rollback and safety

- **Files/state touched (planned, implementation stage only):** research
  files under `research/external_tech/evidence/v24/T4/` (pre-registration,
  manifest, replay scripts/evidence, gate/statistics JSON) and, if needed, a
  research-only script under `tools/`/`research/` and a test under `tests/`.
  Nothing else.
- **Explicitly NOT touched:** frozen strategies (`core/adaptive_strategy.py`,
  `core/supply_demand*.py`, `core/gold_oil.py`, `core/indicators.py`),
  `config.yaml`, risk limits, qualification thresholds, paper state
  directories, live/staging services, running books, databases,
  `STRATEGY_TRIAL_LEDGER.md` history (only a new evidence row for this trial
  is added to the trial register evidence, not to running state).
- **Rollback:** revert the research commit(s) for this trial; no production
  impact; the pre-registration itself stays committed as the record (a failed
  trial is recorded, never deleted).
- **Safety declaration:** paper/research only; no real-money order; no
  exchange account or credential; no paid API/model/credit; no MCP/plugin
  with order capability; `bandit`/`pip-audit` clean (no new dependency is
  added by this trial; the frozen replay and statistics tools are reused
  read-only); read-only mount `/tmp/data/fresh`; no network writes.
- **Binding-rule statement:** this trial preserves all binding rejections,
  all frozen rules, both disabled Adaptive reversal modes and the frozen
  market filter. It is research-only until a separate explicit owner approval
  (a promotion decision is not requested and not granted here).

---

## 6. Results and decision (filled after the run only)

**No result exists yet.** Nothing in this section is populated at
pre-registration time; the table is completed once, after the single
evaluation, from committed evidence JSON, and no gate may change then.

| Field | Value |
|---|---|
| Completed UTC | — (not run yet) |
| Raw evidence path(s) | planned: `research/external_tech/evidence/v24/T4/` (replay evidence JSON, `data_quality_gate_t4.json`, `statistics_t4.json`, `portfolio_bootstrap_t4.json`, `portfolio_mtm_t4.json`, per-trade CSV/JSON for `T4-BASE` and `T4-C1`) |
| n / win % / expectancy R / PF / total R / max DD | — (not run yet) |
| Cost stress 1× / 2× / 3× | — (not run yet) |
| Fold/regime stability (halves, calendar years, BTC vol/trend/reversal, pair) | — (not run yet) |
| Out-of-sample result (single fresh window) | — (not run yet) |
| Multiple-testing diagnostics (DSR/PBO/BH-FDR, trials=107) | — (not run yet) |
| Independent reproduction | — (not run yet; required before the Decision row is filled: reviewer re-runs from committed per-trade evidence, documented commands, seed 20261221, frozen code and the committed manifest and reproduces expectancy/PF/max-DD/bucket/bootstrap to deterministic tolerance; any mismatch is recorded and blocks the decision, K7) |
| Decision | — (`ADOPTED` / `PAPER_ONLY` / `REJECTED_AT_DEV` / `REJECTED_OOS` / `INCONCLUSIVE`; filled after run and only after independent reproduction under G15/K7) |
| Limitations and next trigger | — (filled after run) |

---

*End of V24-T4 pre-registration. Committed before any fresh data fetch or
analysis. Research-only; no strategy/config/risk/paper-state/service/production
change; no promotion approval.*
