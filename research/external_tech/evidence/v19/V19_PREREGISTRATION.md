# V19 pre-registration — Volatility Expansion 4H + Funding Tailwind

Written before running the V19 gate-first replay or any unseen-era data.

## V19-CORR1 — causal gate-first replay

The V18-CONT-1 overlay filtered the already-simulated *unfiltered* VOL trade
list. In that construction a signal rejected by the funding gate still
occupied a simulated position for up to 20 bars and could hide later signals.
The live paper engine applies the funding gate **before** entry, so a rejected
signal only consumes its own bar and frees the slot. V19 therefore re-runs the
frozen V18 rule with the gate in the loop (no parameter or threshold change):
same signal, 1.5 ATR stop, 3R target, 20-bar cap, next-open entry, settled
funding and 7 bps/side fee; only the filter placement changes. The corrected
trade stream is the parity target for the implementation.

## V19-E1 — genuinely unseen era

Hypothesis: the causal gate-first VOL_EXPANSION_4H + funding-tailwind rule has
positive expectancy on genuinely unseen pre-2024 data, and improves on the
unfiltered VOL_EXPANSION_4H rule from the same bars.

- Data: public Binance USD-M 1h candles and settled funding fetched keyless
  into `/tmp/ve-v19/` for the 8 core pairs, period ending 2024-12-14 (strictly
  before the V18 730-day window start 2024-12-14); no V18 window rows are
  included. Per-pair start is its Binance futures listing/first available bar.
- Rule: identical frozen V19 gate-first rule, threshold +0.00005, no sweep.
- Metrics: n, expectancy in R, PF, win rate, max drawdown R, dev/unseen split
  by calendar year, BTC trend/vol regime buckets from closed bars only.
- Acceptance gate fixed before running: unseen n >= 40, expectancy > 0,
  PF >= 1.10, at least 60% of calendar-year buckets with n >= 5 positive, and
  expectancy > unfiltered VOL baseline in the same unseen window. Otherwise
  the result is INSUFFICIENT or REJECTED, never tuned.
- Funding validity gate: every pair must cover its full era with >=98% of
  expected 8h settlements and every trade's holding window must have all
  settlements; otherwise fail closed.

## V19-E2 — additional regimes / overfitting guard

On the V18 730-day gate-first stream, evaluate fixed BTC trend (bull/bear/
range), BTC volatility (high/mid/low), side, calendar-half and pair cuts. No
subgroup is selected for promotion; a cut that is negative is reported. Any
attempt to rescue a failing cut by changing threshold/ATR/EMA/target is
REJECTED as overfitting unless a new independent pre-registration is written
before looking.

## V19-IMP — fixed improvement trials (no sweep)

Written before evaluating any candidate variant. Base rule is V19-CORR1
gate-first. Only three fixed candidates are tested; no grid/sweep:
- IMP-1 `carry_1bp`: funding carry threshold raised from +0.00005 to
  +0.00010 (fixed, double the pre-registered V17 numeric threshold).
  Unit note: +0.00010 is 1 bp (0.01 %); V18 reports labelled +0.00005 as
  "5 bp" but the numeric value is 0.5 bp. No threshold value changed.
- IMP-2 `short_only`: take SHORT signals only (observed LONG subset is small
  and weak in V18 development; this is a post-hoc hypothesis and must prove
  itself out of sample).
- IMP-3 `atr_cross_80`: rank-cross threshold raised from 0.70 to 0.80
  (higher volatility-expansion signal cutoff).
Selection gate (any candidate that fails is REJECTED, no rescue tuning):
on V18 development entries (< 2026-06-14): expectancy > core dev expectancy,
PF >= core dev PF, n >= 50% of core dev n. If it fails, stop. If it passes:
evaluate frozen candidate on V18 holdout (>=2026-06-14) and unseen
2020-2024 data; require expectancy > core in BOTH holdout and unseen, PF >=
core in both, n >= 50% of core in both, and unseen positive calendar-year
share >= core. Report monthly consistency and drawdown for every candidate.
No variant changes the live paper book's frozen rule.
