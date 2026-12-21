# P23-REGIME pre-registration addendum 01 — boundary gap and common cut

**Date:** 2026-12-21 (UTC) · **Parent pre-registration commit:**
`26651856cf433ac0620a94fa2b7c0596bdb4eff2` · **Status:** written during the
data-manifest build after validation exposed per-pair cache boundary times,
**before any strategy replay, trade metric, regime test or result was
computed**. No hypothesis, feature, bucket, test, multiplicity rule or
decision rule is changed.

## Observed data-layout correction (metadata only)

The pre-registration described the boundary as a single 20-bar gap
(2024-12-14 00:00..19:00 UTC), based on the BTC 730-day file. Manifest
validation of all 20 sources showed the existing `/tmp/ve-qual` 17,520-bar
files have pair-specific start/end hours (first bar between 2024-12-14 20:00
and 2024-12-15 04:00 UTC; last bar correspondingly 2026-12-14 19:00 through
2026-12-15 03:00 UTC), while every pre-2024 cache ends 2024-12-13 23:00 UTC.
No strategy result or trade data was inspected to discover this; it is a raw
source layout property.

## Fixed amendment

1. For each pair, the boundary fetch covers exactly the missing contiguous 1h
   bars from `pre_last + 1h` through `recent_first - 1h` (at most 28 bars),
   from the same public keyless Binance USD-M `/fapi/v1/klines` endpoint.
   Each fetch must return the exact expected count, valid OHLCV, aligned 1h
   timestamps, positive prices and continuous steps; otherwise fail closed
   and do not merge that pair (no interpolation/synthetic bars).
2. All unified pair series are capped at the pre-registered common fixed cut:
   bars with open timestamp `< 2026-12-15 00:00 UTC` (same cut as
   `DATA_END_MS` in the frozen V18/V19 harness). Pairs whose source ends
   earlier simply have a shorter verified tail; no bar is fabricated or
   extended. Per-pair first/last verified bars are recorded in the manifest.
3. Funding validation records first/last and requires zero duplicate timestamp
   conflicts, zero non-finite rates, zero missing 8h grid settlements, zero
   misaligned timestamps (>60 s from the 8h grid), full grid coverage 1.0 over
   first..last, and funding last >= candle last. Funding first naturally follows
   the futures listing by 0–8 h; per-trade hold coverage remains fail-closed in
   every replay.

All other pre-registered methodology is unchanged. This addendum is committed
and pushed before re-running the panel build or any analysis.
