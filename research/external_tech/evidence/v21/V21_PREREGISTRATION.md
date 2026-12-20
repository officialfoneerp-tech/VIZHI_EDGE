# V21 pre-registration — breadth regime filters and portfolio exposure controls

**Date:** 2026-12-20 (UTC) · **Base:** `research/strategy-v7` @ `ad982f4`
**Scope:** research-only validation and monitoring. No strategy, risk limit,
`config.yaml`, deployed engine, paper state, production service or real-money
execution is changed.

This file is written **before** running any V21 candidate replay, before
computing any candidate result on the development, holdout or unseen panels,
and before fetching the additional unseen pairs beyond their public listing
metadata. The rules, splits, thresholds, gates and number of trials below are
fixed. No threshold, parameter, pair, cost or gate is changed after results.

## 1. Questions

V20 validated the frozen C2 rule and its funding filters on the pre-2024
8-pair panel and found the BTC-range filter an in-sample artefact (E4 FAIL).
The C2 original paper book then gave back ~$74 / 6.9 % through a cluster of
simultaneous short stop-outs while broad crypto rallied. V21 asks four
genuinely new, fixed questions:

1. **V21-T1 C2-BREADTH:** does aligning C2 trend-pullback entries with a
   causal broad-market EMA50 breadth majority improve net expectancy, PF and
   drawdown versus frozen C2 baseline?
2. **V21-T2 VOL-FUND-BREADTH:** does the same causal breadth alignment improve
   the frozen V19 gate-first VOL_EXPANSION_4H + funding-tailwind rule?
3. **V21-T3 PORTFOLIO-CORR:** on the combined C2 funding-tailwind + VOL
   funding-tailwind crypto book, does refusing a new same-side entry whose
   5-day 4h return correlation with an open same-side position is >= 0.8 reduce
   drawdown without giving up more than 10 % of net return (and improve
   return/drawdown)?
4. **V21-T4 PORTFOLIO-SAMESIDE:** on the same combined book, does capping
   concurrent same-side positions to 1 reduce drawdown with at least 90 % of
   baseline net return retention and improved return/drawdown?

Wall-clock date, data-source incidence and all prior V18/V19/V20 results are
not changed. Negative results are recorded with their numbers; no rescue
tuning is allowed.

## 2. Data and causality

- **Development (dev):** entries `2024-12-15T00:00:00Z <= entry_dt <
  2026-06-14T00:00:00Z`, 20 Binance USD-M pairs from the existing V18/V19
  730-day 1h cache `/tmp/ve-qual` (funding complete 20/20; manifest
  `research/external_tech/evidence/v18/data_manifest.json`).
- **Holdout:** entries `>= 2026-06-14T00:00:00Z` in the same 730-day cache
  (through 2026-12-14/15). Baselines were described in V18/V19; the V21
  candidate overlays have not been evaluated on it.
- **Unseen panel:** public keyless Binance USD-M 1h candles and settled
  funding strictly before `2024-12-14T00:00:00Z`, all 20 pairs:
  - 8 core pairs from the V19 unseen cache `/tmp/ve-v19` (manifest
    `research/external_tech/evidence/v19/unseen_data_manifest.json`), already
    used in V19/V20 for different rules;
  - **12 additional pairs** (`AVAX`, `LINK`, `DOT`, `BCH`, `TRX`, `NEAR`,
    `APT`, `ARB`, `OP`, `SUI`, `INJ`, `ATOM`) fetched fresh keyless into
    `/tmp/ve-v21-unseen` and recorded in
    `research/external_tech/evidence/v21/unseen_extra_manifest.json`.
  - **Primary unseen gate** uses all 20 pairs. Pre-registered component cuts
    are the 12 new pairs and the 8 core pairs separately; they are reported
    descriptively. No pair is selected after seeing results.
- **Funding validity:** every cached pair must cover its full era with zero
  missing 8h settlements (`funding_grid_missing == 0`, coverage 1.0) before
  any trial runs; any trade whose holding interval lacks a settlement fails
  closed. Data overlap between unseen (ends exclusive `2024-12-14 00:00Z`)
  and V18/V19 730d window is checked to be zero before any replay.
- **Bars and causality:** 1h OHLCV resampled to aligned complete 4h bars
  (`ts` is open time; a bar stamps `ts` and is available at `ts + 4h`). Signal
  indicators use only closed bars through the signal bar. Entry is the next
  4h open. Stop is checked before target on ambiguous bars; gaps through stop
  fill at the open. Costs are the frozen 0.07 %/side execution model plus
  settled funding for every settlement in `(entry_ms, exit_ms]`. No
  look-ahead; unit tests must prove the breadth/regime join is causal.

## 3. Fixed breadth definition

- Core breadth universe: exactly the 8 core pairs `BTC/USDT:USDT`,
  `ETH/USDT:USDT`, `BNB/USDT:USDT`, `XRP/USDT:USDT`, `LTC/USDT:USDT`,
  `ADA/USDT:USDT`, `DOGE/USDT:USDT`, `SOL/USDT:USDT`.
- At a 4h signal bar with open timestamp `ts`, for each core pair take the
  aligned 4h bar with the same `ts` and its closed `close` and `EMA50`
  (`span=50`, `adjust=False`, computed from aligned 4h closes so far). A core
  pair is **eligible** only if it has at least 100 closed 4h bars up to and
  including that bar and finite EMA50. Breadth = (`# eligible with close >
  EMA50`) / (`# eligible`).
- Require at least 6 eligible core pairs; otherwise the breadth gate rejects
  (fail closed). Alignment rule: **LONG allowed only if breadth > 0.50;
  SHORT allowed only if breadth < 0.50; breadth == 0.50 rejects.**
- The gate is applied before entry and consumes only its own signal bar
  (gate-first, causal). No threshold sweep.

## 4. Fixed trials and acceptance gates

A trial that fails a stage is **REJECTED** at that stage; its later holdout /
unseen results are not used to rescue it (the pipeline records the stage
verdict and stops evaluation for that trial).

### V21-T1 — C2-BREADTH (validation + candidate)

Rule: frozen C2 `trend_pullback` (1.5×ATR stop, 3R target, 30-bar cap,
next-open entry, 7 bps/side + settled funding) with the breadth alignment
above. Baseline: frozen C2 baseline on the identical data/panel.

Acceptance gate (all required):
- **Development:** candidate `n >= 0.50 * baseline dev n`; candidate expectancy
  `>` baseline dev expectancy; candidate PF `>=` baseline dev PF; candidate
  `maxdd_r >=` baseline dev `maxdd_r` (no worse).
- **Holdout:** same four comparisons against baseline holdout.
- **Unseen (all 20 pairs):** `n >= 40`; expectancy `> 0`; PF `>= 1.10`; at
  least 60 % of calendar-year buckets with `n >= 5` have positive expectancy
  (and at least 2 such year buckets exist); candidate `n >= 0.50 * baseline
  unseen n`; candidate expectancy `>` baseline unseen expectancy; candidate PF
  `>=` baseline unseen PF; candidate `maxdd_r >=` baseline unseen `maxdd_r`.
- Verdict: `PASS_CANDIDATE` if all hold; otherwise `REJECTED_AT_DEV`,
  `REJECTED_AT_HOLDOUT`, `REJECTED_AT_UNSEEN` (or `INSUFFICIENT` if `n < 40`).

### V21-T2 — VOL-FUND-BREADTH

Rule: frozen V19 gate-first `VOL_EXPANSION_4H` + settled funding tailwind
(`carry = -side * last_settled_rate >= +0.00005`, fail closed if unknown)
with the breadth alignment above. Baseline: frozen V19 gate-first
VOL+funding rule on the identical data/panel.

Gate: same staged gate as T1, comparing against the VOL+funding baseline on
the identical dev / holdout / unseen panels.

### V21-T3 — PORTFOLIO-CORR

Books: combined `c2_ft` (frozen C2 + funding tailwind, carry `>= +0.00005`)
and `vol_funding` (frozen V19 gate-first VOL + funding tailwind). Both on the
same 20-pair universe for each panel.

Fixed portfolio conventions (all arms identical): start equity `1000`,
risk `0.5 %`/trade, `max_open=5`, leverage `10`, `max_total_stop_risk_pct=10`,
`max_margin_per_trade_pct=30`, `min_notional=5`, block same pair, default
same-side cap (3), `max_drawdown_percent=0`, `daily_loss_limit_percent=0`,
mark-to-market on closed 4h candles (`bar_seconds=14400`), complete data
required, each panel starts fresh at 1000. Panels: dev entries in
`2024-12-15 .. 2026-06-14`, holdout entries `>= 2026-06-14` (730d cache), and
unseen all-20 pre-2024 panel.

Candidate overlay: `correlation_limit=0.8`, `correlation_window=30` closed 4h
bars (5 days), positive correlation only, same-side open positions only,
computed causally from candle availability times already implemented in
`portfolio_sim`. Baseline: same portfolio without the correlation guard.

Acceptance gate (all required at each stage, sequential dev -> holdout ->
unseen):
- `validation_ok` true;
- candidate `max_drawdown_pct <= baseline max_drawdown_pct - 0.10` percentage
  points (at least 0.10 pp lower drawdown);
- return retention: if baseline `return_pct > 0`, candidate `return_pct >=
  0.90 * baseline return_pct`; if baseline `return_pct <= 0`, candidate
  `return_pct > baseline return_pct`;
- candidate `return_pct / max_drawdown_pct >` baseline
  `return_pct / max_drawdown_pct` (with `max_drawdown_pct > 0`).
- Verdict `PASS_PORTFOLIO_CANDIDATE` if all stages pass; otherwise
  `REJECTED_AT_DEV` / `REJECTED_AT_HOLDOUT` / `REJECTED_AT_UNSEEN`.

### V21-T4 — PORTFOLIO-SAMESIDE

Same books, panels, conventions and gates as T3. Candidate overlay:
`same_side=1` (at most one concurrent open position on either side across the
combined book). Baseline: same portfolio with default same-side cap (3).

## 5. Comparison and reporting discipline

- Report for every candidate and for existing reference books/portfolios:
  `n`, win %, expectancy R, PF, total R, max drawdown R (or % for MTM
  portfolios), maximum losing streak, calendar monthly R / return and
  positive-month share, worst/best month, and cost-stress (doubled/tripled
  fee) for entry-rule trials.
- Existing strategies compared: C2 baseline, C2 funding tailwind, C2
  short-only tailwind, VOL funding tailwind (V19), Adaptive 365d, Gold
  executable funded, and the existing V19 portfolio cases. Paper-forward
  observations are reported separately with their tiny sample counts and are
  never mixed with replay statistics.
- Adapter/parity checks before results: recompute the committed 730d C2
  baseline and require 850/850 trade-for-trade match; recompute the committed
  V19 VOL gate-first stream and require 357/357; unseen core-8 C2 baseline
  check against V20 (1833) and C2 funding tailwind against V20-E2 (657); unseen
  core-8 VOL+funding against V19 unseen (436). Any mismatch aborts.
- Pre-registered number of new trials in this cycle: **4** (T1, T2, T3, T4).
  No other variants are tested. Multiple comparisons mean even a pass is a
  research candidate requiring independent replication/audit, never live
  promotion.
- No strategy is qualified, registered, routed or promoted by V21. The
  100-closed-trade forward floor remains unmet for every crypto paper book.
- Monitor fix `fix/v20-monitor-heartbeat-zero` @ `217609c` remains separate
  and **not deployed**; V21 only prepares a staging deployment proposal for
  owner approval.

## 6. Negative-result recording

Rejected trials are recorded with their stage numbers and exact gates. No
gate is relaxed, no subgroup is promoted, and no rescue tuning follows.
