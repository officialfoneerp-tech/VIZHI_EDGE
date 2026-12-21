# P23-REGIME pre-registration addendum 04 — parity gate interpretation

**Date:** 2026-12-21 (UTC) · **Parent:** `2665185` + addenda 01–03
**Status:** written after the stream/parity build and before any regime,
side-bias, trade-quality or statistical analysis was run. No hypothesis,
feature, bucket, test, multiplicity rule or strategy rule is changed.

## Parity results

1. **Exact same-source parity PASS (loop equivalence):** running the frozen
   `tools/c2_variants.py::simulate_pair_variant` harness on the exact V4 source
   states used by the committed evidence reproduces:
   - committed C2 baseline: 850/850 trades, 8/8 pairs, 0 value diffs >1e-8;
   - committed C2 funding_tailwind: 321/321 trades, 8/8 pairs, 0 diffs;
   - committed C2 funding_short_only: 290/290 trades, 8/8 pairs, 0 diffs;
   - the shipped `regime_framework.simulate_pair` baseline: 850/850 trades,
     8/8 pairs, 0 diffs.
   VOL_EXPANSION_4H gate-first parity on the exact 730-day `/tmp/ve-qual`
   source: 357/357 trades matched, 0 missing/extra/value diffs >1e-8.
   All parity results are in `parity_c2.json` / `parity_vol.json`.

2. **Unified full-history C2 comparison (diagnostic, not a loop-parity
   failure):** comparing the full-history 2019-2026 20-pair replay against the
   committed 2024-09..2026-12 C2 trade list shows expected structural
   differences: the committed V4 cache starts 2024-09-01 (210-bar warm-up
   before first signal), while the unified panel starts at each pair's 2019/2020
   listing, so (a) the full-history replay has 1,759 additional earlier trades
   (out of 2,607), which occupy position slots and change a few 2024-10
   entries (2 baseline, 1 funding), and (b) a handful of risk/ATR values differ
   by <=4.8e-6 due to RMA/EMA warm-up seed differences from the earlier
   history; one V4 cache last-bar (2026-12-13 18:00) is partial/forming
   (close 48025.0 vs unified completed close 47966.5), which does not affect
   the exact same-source parity check.
   This is the intended full-history extension, not a mismatch of the frozen
   rule or execution loop. The exact same-source parity gates above are the
   pre-registered parity evidence; the full-history streams are used for the
   retrospective regime investigation with this limitation documented.
   No strategy parameter, threshold, cost or rule is changed, and no committed
   evidence file is relabelled.

All other pre-registered methodology is unchanged. This addendum is committed
and pushed before the regime/statistical analysis is run.
