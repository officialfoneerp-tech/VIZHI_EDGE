# V20 pre-registration — C2 unseen validation and drawdown review

**Date:** 2026-12-20 (UTC) · **Base:** `research/strategy-v7` @ `4f03193`
**Scope:** research-only validation and monitoring. No strategy, risk limit,
`config.yaml`, deployed engine, paper state, production service or real-money
execution is changed.

## 1. Why this cycle exists

The V16.7 release reports for `20261217T1019Z-24h` and `20261218T1019Z-24h`
are PASS (97/97 samples, 0 gaps/restarts, verify ok). During those two windows
the C2 original book gave back its December gains through a cluster of
same-direction short stop-outs. The C2 funding-tailwind and short-only books
opened later and also took losses; the VOL Funding Tailwind book has three
closed stop-outs. The questions for V20 are therefore:

1. Is the live C2 drawdown consistent with the frozen rule's historical
   behaviour, or is it evidence of a defect/regime break?
2. Do the frozen C2 rule and its two funding filters replicate on genuinely
   unseen pre-V18 data (2019–2024)?
3. Does a pre-registered BTC-range filter improve C2 out-of-sample, or is it
   an in-sample artefact?
4. Are all paper books and V16.7 monitoring still healthy, with no rule or
   risk change?

## 2. Data and causality

- **Unseen data:** keyless public Binance USD-M 1h candles + settled funding
  for the 8 core pairs in the existing V19 unseen cache (`/tmp/ve-v19`,
  manifest `research/external_tech/evidence/v19/unseen_data_manifest.json`).
  Period ends **exclusive at 2024-12-14 00:00Z**; the V18/V19 730-day window
  starts 2024-12-14. Zero overlapping bars. Funding coverage is 1.000 for all
  8 pairs; any missing settlement fails closed (trade skipped).
- **Bar construction:** 1h → aligned complete 4h bars; incomplete buckets are
  dropped. Indicators are built with the same definitions as the frozen C2
  simulator (`edge-research-v4/tools/research_v4/regime_framework.py`):
  EMA20/50/200, RSI14, ADX14, ATR14, Donchian20, volume ratio, SMA20/STD20.
  Signals use only the closed signal bar; entry is the next 4h open.
- **Costs/execution:** frozen C2 convention — 0.07 %/side execution cost model
  (commission + spread + impact via the frozen simulator), settled Binance
  funding on entry notional for every settlement in `(entry_ms, exit_ms]`,
  stop checked before target on ambiguous bars, 1.5×ATR stop, 3R target,
  30-bar cap. Stats are in R.
- **Adapter check:** before any unseen result is read, the replay function must
  reproduce the committed 730-day baseline (`c2_variants.json`, 850 trades)
  trade-for-trade. Any mismatch aborts the study.
- **No tuning:** no threshold, stop, target, hold-cap, pair or cost parameter
  is changed in any trial. Thresholds and gates below are fixed before the
  unseen run.

## 3. Pre-registered trials

### V20-C2-E1 — frozen C2 baseline on unseen data (validation)

- Rule: frozen C2 trend-pullback (`trend_pullback` in `regime_framework.py`).
- Acceptance gate (all required):
  1. `n >= 40`;
  2. expectancy `> 0 R`;
  3. profit factor `>= 1.10`;
  4. at least 60 % of calendar-year buckets with `n >= 5` have positive
     expectancy.
- Verdict: `PASS` if all; `INSUFFICIENT` if `n < 40`; otherwise `FAIL`.
- Descriptive outputs: by year, BTC trend/vol regime, side, pair, exit reason,
  drawdown and losing-streak statistics. No subgroup may be promoted from
  this descriptive output.

### V20-C2-E2 — C2 + funding tailwind filter on unseen data

- Rule: E1 plus `carry = -side * last_settled_rate <= entry_ms >= +0.00005`
  (numeric threshold unchanged from V17/V18; 0.5 bp). Fail closed if no
  settlement is known before entry. No threshold sweep.
- Gate (all required): `n >= 40`, expectancy `> 0`, PF `>= 1.10`, >= 60 % of
  year buckets (`n >= 5`) positive, and unseen expectancy `>` unseen E1
  baseline expectancy.
- Verdict: `PASS` / `INSUFFICIENT` / `FAIL` as above.

### V20-C2-E3 — C2 + short-only funding tailwind filter on unseen data

- Rule: E2 plus `side == SHORT`.
- Gate: identical to E2.
- Verdict: `PASS` / `INSUFFICIENT` / `FAIL`.

### V20-C2-E4 — C2 only in BTC-range regime (exploratory, unseen OOS)

- Rule: E1 plus causal BTC context at the signal bar: bull if BTC close > EMA50
  > EMA200 and 6-bar EMA50 slope > 0; bear if close < EMA50 < EMA200 and
  slope < 0; otherwise range. Take C2 only when BTC context is `range`.
- Disclosure: this cut was observed in V18's descriptive 730-day table
  (baseline range +0.1935 R vs all +0.0634 R), so the 730-day data is **not**
  out-of-sample for this hypothesis. The pre-2024 unseen data is the only
  clean OOS test.
- Gate (all required): `n >= 40`, expectancy `> 0`, PF `>= 1.10`, >= 60 % of
  year buckets (`n >= 5`) positive, and unseen expectancy `>` unseen E1
  baseline expectancy.
- Verdict: `PASS_EXPLORATORY` / `INSUFFICIENT` / `FAIL`. Even a pass is only a
  research lead requiring independent replication and audit; no live/paper
  change.

## 4. Drawdown review (descriptive, no rule change)

`tools/v20_c2_drawdown.py` will read the live C2 state and events (read-only)
and the committed 730-day baseline trade stream. It reports peak/trough,
depth, duration, per-trade attribution, consecutive-loss and rolling-drawdown
context, plus the same metrics on the unseen data once E1 is run. The purpose
is diagnosis only: no C2 filter, risk fraction, max-open limit or exit rule is
modified.

## 5. Reporting discipline

- Negative results are recorded with their measured numbers; rejected trials
  are not rescued by changing the gate after the run.
- Paper forward observations are separated from historical/unseen replay.
- No strategy is qualified or promoted in V20. The 100-closed-trade forward
  floor remains far away for all new books.
