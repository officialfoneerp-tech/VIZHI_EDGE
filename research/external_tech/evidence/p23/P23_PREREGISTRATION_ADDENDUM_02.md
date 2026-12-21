# P23-REGIME pre-registration addendum 02 — dynamic funding interval validation

**Date:** 2026-12-21 (UTC) · **Parent:** `2665185` / addendum 01 `f583490`
**Status:** written during panel validation, before any replay, trade metric,
regime test or result was computed. No hypothesis, feature, bucket, test,
multiplicity rule or decision rule is changed.

## Observed data-source property

The SOL/USDT:USDT settled-funding cache contains 75 valid settlement events
that fall on 4-hour boundaries rather than the 8-hour grid (Binance USD-M
supports dynamic 1h/4h/8h funding intervals; already recorded in V22 R29).
The first panel-validation build wrongly flagged these valid 4h events as
"misaligned" by comparing every timestamp to an 8h grid only. This is a
validation-code defect, not a data defect and not a result-driven change.

## Fixed amendment

1. Funding validation continues to require:
   - zero duplicate timestamp conflicts, zero non-finite rates;
   - every 8h grid boundary from the first to last settlement present
     (so no expected 8h settlement is missing);
   - every settlement timestamp within 60 s of an hour boundary (1h grid),
     allowing valid 1h/4h/8h exchange funding intervals; intervals are
     recorded in the manifest for transparency;
   - funding coverage over first..last 8h grid 1.0 and last >= candle last.
2. All valid settlement events (including 4h/1h intervals) are retained and
   every settlement strictly inside a trade hold is counted in funding cost;
   per-trade hold completeness remains fail-closed.
3. `misaligned_gt_60s` is therefore measured against the 1h boundary grid;
   the manifest records settlement interval counts. No synthetic funding row
   is added or removed.

All other pre-registered methodology is unchanged. This addendum is committed
and pushed before re-running the panel build or any analysis.
