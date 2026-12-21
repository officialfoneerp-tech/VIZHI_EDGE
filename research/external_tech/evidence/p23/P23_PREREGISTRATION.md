# P23-REGIME — Pre-registered regime, short-bias and trade-quality investigation

**Date:** 2026-12-21 (UTC) · **Trial ID:** `P23-REGIME` (investigation only, not
a strategy trial) · **Base:** `research/v22-p0-p1` @ `266ffd9` · **Branch:**
`research/p2-3-regime-investigation`.
**Owner approval:** P2-3 investigation only (owner accepted V22 P0/P1 evidence
and approved P2-3 investigation; no implementation of corrections, risk
changes, architecture replacement, production deployment or real-money trading
is authorized).
**Status:** committed **before** building the unified analysis panel, fetching
the boundary bars, or running any new calculation. No threshold, feature,
bucket, test, pair, period or gate is changed after results are seen.

**Safety / freeze:** this is a read-only descriptive investigation of existing
strategies using maximum available verified public market data and committed
historical evidence. It does **not** create a strategy, modify an existing
strategy rule, change `config.yaml`, risk limits, paper state, services,
production or live trading, and does **not** reopen any binding rejection.
Correction proposals in the final report are recommendations only and stop at
owner approval.

---

## 1. Questions and pre-registered hypotheses

The investigation answers the owner's P2-3 questions:

1. **Q1 — Short-signal bias:** why do existing strategies, especially the
   current C2/VOL forward books and staging Adaptive book, produce
   predominantly SHORT signals/trades?
2. **Q2 — Regime dependence:** does historical profitability of each existing
   strategy depend on causal market regime (trend, volatility, trend reversal,
   pair-local regime), side, funding context or calendar period?
3. **Q3 — Trade quality:** for every trade in the analysed streams, what were
   entry quality, exit efficiency, MFE, MAE, unrealised-profit giveback,
   directional exposure and market conditions?
4. **Q4 — External comparison:** how do established academic, institutional
   and reproducible open-source systems address trend/momentum regime risk,
   short/carry asymmetry, trade management (MFE/MAE/giveback), regime
   classification and multiple testing, and how do those findings compare
   with our actual market and trade datasets?
5. **Q5 — Correction plan:** what evidence-backed corrections, if any, should
   be considered for existing strategies, with expected benefits, risks and
   validation requirements?

**Pre-registered hypotheses (stated before any calculation, no directional
claim is assumed for H2–H3):**

- **H1 (mechanical short bias):** the observed SHORT dominance is explained by
  (a) the frozen directional trend rules (`C2` requires EMA50<EMA200 for
  SHORT; `VOL` requires close<EMA200 and down close; Adaptive requires bearish
  regime/structure; funding-tailwind gate favours the side receiving positive
  funding) and (b) the market time spent in those states in the relevant
  window, rather than by a parity or execution defect. Test: raw-signal and
  accepted-trade side counts by causal regime, pair and year, plus rule
  condition audit. H1 is **confirmed/mixed/refuted** only by these counts.
- **H2 (regime dependence):** at least one existing strategy's trade
  expectancy differs across pre-registered causal market-regime buckets
  (BTC trend, BTC volatility, BTC trend-reversal, pair-local trend) beyond
  multiplicity-adjusted chance. Primary test is a permutation test of
  bucket label dependence with BH-FDR across the pre-registered strategy ×
  dimension family; bucket-level CIs are descriptive/exploratory.
- **H3 (trade-management / giveback):** MFE, MAE, giveback and exit
  efficiency differ by side and causal regime in the analysed streams.
  This is descriptive; no exit rule is changed or selected from these results.
- **H4 (external synthesis):** external literature and implementations
  predict (i) crypto trend/momentum tail crashes and regime dependence,
  (ii) funding/carry and short crowding asymmetries, and (iii) material
  stop/target/giveback trade-offs; these predictions are compared with our
  measurements without treating external evidence as a new VIZHI trial.
- **H5 (correction candidates):** any proposed correction must be labelled
  **NOT IMPLEMENTED**, preserve all binding rejections, state expected benefit,
  risk and the pre-registration/validation gates required before any owner
  approval.

## 2. Data panel and validation (maximum verified history)

### 2.1 Crypto panel (20 Binance USD-M perpetual pairs)

Pairs fixed before analysis (same 20-pair universe as V21):

- Core 8: `BTC/USDT:USDT`, `ETH/USDT:USDT`, `SOL/USDT:USDT`,
  `XRP/USDT:USDT`, `DOGE/USDT:USDT`, `ADA/USDT:USDT`, `BNB/USDT:USDT`,
  `LTC/USDT:USDT`.
- Extra 12: `AVAX/USDT:USDT`, `LINK/USDT:USDT`, `DOT/USDT:USDT`,
  `BCH/USDT:USDT`, `TRX/USDT:USDT`, `NEAR/USDT:USDT`, `APT/USDT:USDT`,
  `ARB/USDT:USDT`, `OP/USDT:USDT`, `SUI/USDT:USDT`, `INJ/USDT:USDT`,
  `ATOM/USDT:USDT`.

Sources (public keyless Binance USD-M; existing verified caches and manifests):

1. **Pre-2024 full listing history:** `/tmp/ve-v19` (core 8; manifest
   `research/external_tech/evidence/v19/unseen_data_manifest.json`, SHA-256,
   0 gaps, funding grid coverage 1.0, ends 2024-12-13 23:00 UTC) and
   `/tmp/ve-v21-unseen` (extra 12; manifest
   `research/external_tech/evidence/v21/unseen_extra_manifest.json`, SHA-256,
   0 gaps, funding grid coverage 1.0, ends 2024-12-13 23:00 UTC).
2. **Recent 730 days:** `/tmp/ve-qual/binance/*_1h_17520.csv` and
   `/tmp/ve-qual/funding/binance_*.csv` (20 pairs, 17,520 1h bars per pair,
   manifest `research/external_tech/evidence/v18/data_manifest.json`; fixed
   data cut 2026-12-15 00:00 UTC, usable bars through 2026-12-14 19:00 UTC).
3. **Boundary gap:** pre-2024 caches end 2024-12-13 23:00 UTC and the 730-day
   cache starts 2024-12-14 20:00 UTC (20 missing 1h buckets per pair). We will
   fetch exactly the missing `2024-12-14 00:00..19:00 UTC` 20 1h bars per pair
   from the public keyless Binance USD-M endpoint
   `https://fapi.binance.com/fapi/v1/klines` (symbol/interval=1h/startTime/
   endTime/limit) into `/tmp/ve-p23/boundary/`, record request URLs, response
   SHA-256 and checksums, and merge only if every bar passes OHLCV schema,
   timestamp alignment, positive prices and continuity checks. **Fail closed:**
   no interpolation/synthetic bars; if any pair's boundary fetch/validation
   fails, that pair's unified series is not built across the gap and the pair
   is analysed as separate eras with a documented gap (no indicators computed
   across the gap), and the failure is reported.
4. **Unified series:** 1h `ts,open,high,low,close,volume` per pair from first
   listing bar through 2026-12-14 19:00 UTC (earliest listing dates:
   BTC 2019-09-08, ETH 2019-11-27, others from listing through 2023; fixed by
   source manifests). Funding merged from pre-2024 and 730-day settled files;
   duplicate timestamp canonicalisation is fail-closed. Data-quality gate must
   report 20/20 pairs, 0 missing bars, 0 duplicates, 0 misaligned, 0 OHLC
   violations, 0 NaN/non-positive prices, and funding grid/tail coverage
   complete for every trade hold before any trade is used. Raw cache stays in
   `/tmp/ve-p23` and is not committed; the manifest with URLs/SHA-256/hashes,
   row counts and validation results is committed under `evidence/p23/`.

The combined window spans 2019-09 through 2026-12 for the earliest pairs
(including the 2020–2021 bull/crash cycles, 2022 bear market, 2023 range and
recovery, 2024–2026 data through the fixed cut) and each pair's full Binance
USD-M listing history; no pair is dropped or replaced after results.

### 2.2 Existing strategy evidence streams

All analysis is frozen-rule / existing-evidence based; no new strategy is
created and no rule parameter is tuned.

1. **C2 frozen `trend_pullback`** (research repo `/home/ubuntu/edge-research-v4`,
   `tools/research_v4/regime_framework.py`; commit recorded in evidence):
   - full-history replay on the unified 20-pair 4h panel (EMA20/50/200,
     RSI14, ADX14, ATR14; `classify`/`_signal('trend_pullback')` imported from
     the frozen research repo; next 4h open entry; 1.5 ATR stop; 3R target;
     30-bar cap; stop checked before target, gap-through fills at open;
     7 bps/side + settled funding; long/short symmetric rule as frozen).
   - C2 baseline (no funding filter), C2 funding-tailwind gate-first
     (`carry = -side * last_settled_rate >= +0.00005`, threshold fixed by
     V19; applied before entry, rejected signal consumes only its own bar),
     C2 short-only subset (descriptive; already a paper book variant).
   - **Parity gate before analysis:** reproduce committed
     `research/external_tech/evidence/strategy/c2_variants.json` baseline and
     funding_tailwind and `c2_short_only.json` funding_short_only trade IDs,
     entries, exits and R within `1e-8` on the overlapping 730-day panel;
     abort/report if mismatch.
2. **VOL_EXPANSION_4H + funding tailwind** (frozen V19 gate-first rule;
   `tools/v18_mechanisms.py::signals_vol_expansion` and
   `tools/v19_vol_funding.py::replay_pair_gate_first`, threshold `+0.00005`,
   1.5 ATR stop, 3R target, 20-bar cap, next-open, 7 bps/side + settled
   funding, stop-first/gap-at-open): full-history replay on the same unified
   20-pair 4h panel, plus unfiltered VOL (`threshold=None`) for signal/attrition
   description only. **Parity gate:** reproduce committed
   `research/external_tech/evidence/v19/vol_funding_gate_first.json` trades
   on the overlapping 730-day panel (IDs/entries/exits/R within `1e-8`);
   abort/report if mismatch.
3. **Adaptive** (frozen `core/adaptive_strategy.py`): primary historical
   stream from existing committed next-open Binance 8-pair 12,000-bar evidence
   `/home/ubuntu/edge-research-v4/docs/research_v4/evidence/binance_adaptive_nextopen.json`
   (36,792 bars per pair, 2022-09-24..2026-12-04; exact frozen engine,
   funding-audited); no new full-history Adaptive replay is attempted because
   the frozen strategy's bar-by-bar engine replay on full 7-year 20-pair 1h
   data is computationally disproportionate for a descriptive investigation
   and the committed stream is the existing parity-validated evidence. Report
   the committed stream separately per pair/run; never pool duplicate runs.
   Staging Adaptive closed trades (11 testnet-only, D-V22-03) are reporting
   **operations-only, excluded from strategy evidence** (separate section).
4. **Gold/Oil** (frozen `core/gold_oil.py`): committed actual-instrument
   evidence `/home/ubuntu/edge-research-v4/docs/research_v4/evidence/gold_oil_executable_v4.json`
   / `gold_oil_independent.json` (XAU/USDT and CL/USDT on Gate and Binance;
   PAXG supplementary token reported separately, never substituted for an
   actual oil/gold contract). Instrument 4h caches `/tmp/XAU_*_4h.csv`,
   `/tmp/CL_*_4h.csv`; staging gold_oil open positions are operations-only
   and explicitly unavailable marks unless real marks exist.
5. **Legacy Supply & Demand V1/V2** (already binding REJECT; descriptive
   context only): committed
   `/home/ubuntu/edge-research-v4/docs/research_v4/evidence/binance_sd_12k_nextopen.json`
   streams; no re-open/tuning/recommendation to revive.
6. **Live forward paper trades:** read-only snapshot of the four mainnet paper
   books (`/home/ubuntu/c2-paper`, `/home/ubuntu/c2-ft-paper`,
   `/home/ubuntu/c2-short-paper`, `/home/ubuntu/vol-fund-paper`) at a fixed
   cutoff timestamp recorded in the evidence manifest (read-only copy saved);
   plus existing 1m replay evidence
   `research/external_tech/evidence/v22/forward_trade_replay.json`. Paper state
   is never modified. Staging DB (read-only `mode=ro`) is used only for the
   operations-only 11 Adaptive closed and 2 Gold/Oil open positions.

Any data/parity failure results in exclusion of the affected pair/stream with
an explicit reason; no silent drop, no fallback venue, no fabricated mark.

## 3. Causal definitions (no look-ahead)

All trade-level conditioning uses only information available at the signal
bar's close / entry decision. Candle timestamps are bar OPEN times; a 4h bar
at `ts` is closed/usable at `ts + 4h`; entry is the next 4h open (or recorded
live paper entry for forward books). No full-sample quantiles, future returns
or hindsight labels are used for trade features.

**4h resampling and indicators (from 1h unified data):**
- Aligned 4h OHLCV buckets (`open time` `ts`), complete buckets only; BTC is
  the market leader pair.
- Indicators use closed bars through the signal bar `i`: EMA20/50/200
  (`span`, `adjust=False`), RSI14 (Wilder-style as in the frozen framework),
  ADX14, ATR14, 20-bar Donchian high/low (shifted previous 20), ATR/close
  percentile rank over trailing 100 bars, volume ratio vs 20-bar average.
  Exact frozen `rf._state` / `v18_mechanisms.prepare` implementations are
  reused for each rule; parity gates above ensure consistency.

**Causal BTC market-regime buckets (computed at each signal bar close):**
- **BTC trend (`btc_trend`):** from closed BTC 4h bars:
  `bull` if `close > EMA50 > EMA200` and `EMA50(t) - EMA50(t-6) > 0`;
  `bear` if `close < EMA50 < EMA200` and `EMA50(t) - EMA50(t-6) < 0`;
  otherwise `range`. (Same definition as V18 `c2_regime.py`.)
- **BTC volatility (`btc_vol`):** `ATR14/close` at bar `i`; rank among the
  trailing 200 closed 4h bars including `i`; `high` if rank >= 0.70, `low` if
  rank <= 0.30, otherwise `mid` (same as V18 `c2_regime.py`).
- **BTC trend-reversal (`btc_reversal`):** using causal `btc_trend` at `i`
  and at `i-30` (30 × 4h = 5 days):
  `reversal_up` if `btc_trend(i)=bull` and `btc_trend(i-30) != bull`;
  `reversal_down` if `btc_trend(i)=bear` and `btc_trend(i-30) != bear`;
  `stable` if the trend label is unchanged; `other` otherwise (insufficient
  history or transition not covered). This is symmetric and uses only past
  closed bars.
- **Pair-local trend (`pair_trend`):** same exact formula as `btc_trend`
  applied to the traded pair's own 4h bars (bull/bear/range).
- **Funding context:** last settled funding rate with timestamp `<=` entry
  time; `carry = -side * rate` (positive = tailwind); `funding_rate` and
  `carry` reported as causal context; missing funding fails closed for a trade.
- **Secondary causal context (descriptive only):** pair 30-day and 7-day
  return using only closed bars up to signal close; BTC 30-day/7-day return;
  pair ATR percentile; calendar year and quarter (calendar fields are not
  used for conditioning claims of causality and are reported as context).

Ex-post outcome context (clearly labelled, never an entry feature): pair hold
return and BTC hold return over `[entry_time, exit_time]`, buy-and-hold
direction agreement, and realised `r`.

## 4. Trade-quality metrics (every trade, exact definitions)

For each trade in every analysed stream, write one row to a per-trade CSV/JSON
with trade ID, strategy/stream, book, pair, side, entry/exit timestamps and
prices, risk0, realised R, reason, bars held, and the following metrics:

1. **Entry quality:**
   - `entry_vs_next_open_bp` and `entry_delay_s` for forward/live trades from
     committed 1m replay; historical replays are next-open by construction
     (`0` by rule) and record signal bar/entry bar timestamps.
   - `entry_mfe_r`, `entry_mae_r`: favorable/adverse excursion in R over the
     holding path. For historical replays, compute from the unified 1h bars
     with open timestamps `>= entry_ms` and `< exit_ms` (the bars spanning the
     hold; exit at bar close), `MFE_r = max(side*(high-entry))/risk0`,
     `MAE_r = min(side*(low-entry))/risk0` (0 if no bar). For forward/live
     trades use committed 1m replay MFE/MAE (`forward_trade_replay.json`) as
     primary and 1h as cross-check; report source. OHLC extremes do not claim
     intrabar ordering for historical rules.
   - `time_to_mfe_bars`, `time_to_mae_bars` (bar count from entry to the bar
     attaining MFE/MAE; 1h units for historical; 1m units for forward where
     available, labelled by `mfe_timeframe`).
   - `entry_timing`: bars from signal bar close to entry (1 for next-open
     rules; actual delay for forward).
2. **Exit efficiency / giveback:**
   - `capture_ratio = realised_r / MFE_r` when `MFE_r > 0` else null.
   - `giveback_r = max(0, MFE_r - realised_r)`; `giveback_share_mfe =
     giveback_r / MFE_r` if `MFE_r > 0` else null.
   - `mfe_ge_0p5r`, `mfe_ge_1r`, `mfe_ge_2r` booleans; `mfepositive_but_loss`
     (MFE > 0 and realised_r <= 0); `winner_with_mae_le_neg1r` (realised_r > 0
     and MAE <= -1R); `exit_efficiency` for take-profit exits
     (`realised_r / target_r`) and stop exits (`realised_r` and gap/slippage
     fields from existing evidence); `exit_reason` distribution; `bars_held`.
   - `unrealised_profit_giveback_pct` in R and as share of MFE; also report
     trade price giveback `(best_price - exit_price)/risk0` where side-aware
     best price is available.
3. **Directional exposure:** side counts/shares overall and by strategy,
   year, pair and regime; long vs short expectancy/win/PF/total R; side share
   of gross profit/loss; net directional exposure (long minus short trade
   count/share; not a portfolio risk budget claim).
4. **Market conditions:** all causal buckets above; raw signal side counts
   and attrition from raw signal to accepted replay trade (where replay
   exposes signals); market-time share of BTC trend/vol/reversal states over
   each strategy's active bars; ex-post pair/BTC hold returns for attribution.

## 5. Statistical analysis and multiplicity control

- **Descriptive metrics:** for every strategy/stream and side/regime bucket
  with `n >= 20`, report n, win %, expectancy R, total R, PF, max drawdown R
  (trade sequence), median/std R and 95% confidence interval for expectancy
  using a stationary bootstrap of the trade R sequence (`2,000` resamples,
  block length estimated per stream by
  `tools/mc_robustness.optimal_block_length`, fixed seed `20261221`).
  Buckets with `n < 20` are marked insufficient and reported without
  inferential claims.
- **Primary regime dependence tests (pre-registered family):** for each
  strategy stream × pre-registered dimension
  (`btc_trend` 3, `btc_vol` 3, `btc_reversal` 4, `pair_trend` 3), a
  permutation test of the between-bucket variance of mean R (10,000 label
  permutations, fixed seed `20261221`) over trades with complete bucket
  labels. BH-FDR at `q = 0.10` across this pre-registered family
  (4 strategies × 4 dimensions = 16 tests where sample permits). Report raw
  and adjusted p-values and effect sizes; a dimension is called a
  **confirmed statistical association** only if BH-adjusted `p <= 0.10` and
  the bucket effect is not driven solely by a single bucket with n<20.
  Secondary bucket-vs-rest tests are labelled exploratory and BH-adjusted
  within their own family; no bucket is selected as a filter.
- **Side/expectancy tests:** permutation difference in mean R for
  LONG vs SHORT within each strategy (10,000 permutations, seed `20261221`);
  BH-FDR across strategies; descriptive even when non-significant.
- **Trial/multiple-testing and overfitting diagnostics:** report trade-level
  Sharpe and Deflated Sharpe Ratio (`tools/statistical_validation.py`) using
  the ledger trial count `103` as a conservative diagnostic where applicable,
  with explicit caveat that these are R-multiple trade sequences, not new
  trials; report 1×/2×/3× cost stress where fee/cost components exist.
- **Time stability:** chronological halves (by entry date within each stream)
  and calendar-year tables; no claim of decay from a point estimate; no
  sequential-test adoption without stated false-alarm rate (use existing
  `edge_monitor` only if pre-registered power/sample permits; otherwise
  absent).
- **No strategy selection/tuning:** all candidate correction ideas are
  hypotheses for future pre-registered trials, not adopted filters; no
  in-sample bucket is promoted; prior rejected trials remain closed.

## 6. Required verification before results are trusted

1. Pre-registration committed and pushed before any new panel build,
   boundary fetch or analysis run.
2. Data manifest: SHA-256 of every raw file, URLs for boundary fetch, row
   counts, gaps/duplicates/alignment/OHLC/NaN/positive checks, funding grid
   and tail coverage 100% per era, boundary continuity check; fail closed on
   any defect.
3. Parity checks: C2 baseline/funding variants and VOL gate-first reproduce
   committed trades on the overlapping 730-day panel within `1e-8`; abort on
   mismatch.
4. Causality unit tests: future-bar perturbation cannot change past regime or
   signal features; next-open entry; no future returns in trade features;
   known synthetic long/short cases align with rule definitions.
5. Per-trade calculations reproducible from committed scripts + evidence
   manifest; all numbers in reports traceable to JSON/CSV; scripts do not
   modify strategy/config/risk/paper state/services.
6. External research register records URL, source type, date/version/commit,
   license, method, finding, limitations and implementation inspection notes
   for every source cited.

## 7. Deliverables

Under `research/external_tech/evidence/p23/` (and a consolidated report):

- `P23_PREREGISTRATION.md` (this file; commit hash recorded in manifest/report)
- `data_manifest.json` / `DATA_MANIFEST.md` (unified 20-pair manifest + boundary
  fetch record + checksums + validation summary)
- `trades_<strategy>.csv.gz` + `trades_<strategy>.json` (every trade metrics)
  for C2 baseline/funding/short-only, VOL funding/filtered, Adaptive committed
  stream, Gold/Oil executable actual instruments, legacy S&D, forward mainnet
  paper (and staging ops-only separately)
- `regime_summary.json/.md`, `side_bias_summary.json/.md`,
  `trade_quality_summary.json/.md`, `statistics.json/.md`
  (all tables, CIs, permutation/BH-FDR results, parity/data-gate results)
- `EXTERNAL_RESEARCH_P23.md` (extended research register with inspected
  open-source implementations)
- `COMPARISON_MATRIX_P23.md` (external findings vs actual VIZHI measurements)
- `CONFIRMED_WEAKNESSES_VS_UNCERTAINTY.md` (confirmed weaknesses,
  statistical uncertainty, unverified hypotheses)
- `P23_CORRECTION_PLAN.md` (evidence-backed recommendations, expected
  benefits, risks, validation requirements; **NOT IMPLEMENTED**, stop at owner
  approval)
- `P23_FINAL_REPORT.md`
- tests under `tests/test_p23_*.py` for causality/data-gate/parity/report
  reproducibility.

**Decision rule:** this investigation produces no strategy change and no
new strategy. It ends with an evidence-backed assessment and correction plan,
all work committed and pushed to the research branch, and stops at owner
approval before any implementation. Existing paper monitoring continues
unchanged. P2-3 only; other P2 items remain deferred.
