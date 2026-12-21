# P23-REGIME pre-registration addendum 03 — exact primary test family

**Date:** 2026-12-21 (UTC) · **Parent:** `2665185` + addenda 01/02
**Status:** written after panel validation and before any strategy replay,
trade metric, regime test or result was computed. No hypothesis, feature,
bucket, test or decision rule is changed; this only names explicitly the four
primary streams implied by the pre-registered `4 strategies × 4 dimensions =
16 tests` family.

## Fixed primary family

Primary streams (4) for the pre-registered permutation regime-dependence
family and the side/expectancy family:

1. `c2_baseline` — frozen C2 trend_pullback baseline full-history replay.
2. `c2_funding_tailwind` — frozen C2 gate-first funding-tailwind replay.
3. `vol_funding_tailwind` — frozen V19 gate-first VOL_EXPANSION_4H + funding
   tailwind full-history replay.
4. `adaptive_committed` — existing committed Binance Adaptive 8-pair
   12,000-bar next-open evidence stream (2022-09-24..2026-12-04).

Dimensions (4, pre-registered exact definitions in §3):
`btc_trend` (3 buckets), `btc_vol` (3), `btc_reversal` (4), `pair_trend` (3).
Primary permutation family = 4 streams × 4 dimensions = **16 tests**,
BH-FDR q=0.10. Side/expectancy family = 4 tests, BH-FDR q=0.10.

All other streams are descriptive/secondary and not included in the primary
BH-FDR family: `c2_short_only`, `c2_funding_short_only`, `vol_unfiltered`
(signal/attrition description), Gold/Oil actual-instrument committed stream,
legacy Supply & Demand committed streams, live forward mainnet paper trades,
and staging ops-only records. Secondary bucket-vs-rest tests remain
exploratory with their own stated BH-FDR family.

All other pre-registered methodology is unchanged. This addendum is committed
and pushed before any replay or analysis output is produced.
