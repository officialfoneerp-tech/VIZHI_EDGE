# WALK-FORWARD ALIGNMENT AUDIT

Date: 2026-12-04 · V3.1 · evidence from a real re-run, not inspection alone

Scope: `tools/adaptive_walkforward.py` (ADP-WF in the trial ledger) and the
replay it calls, `tools/strategy_matrix.replay_pair`.

## What was audited

1. **Timestamp alignment.** Folds were cut by row index over each pair's own
   history. The twelve "unseen" pairs do not all start or end at the same bar,
   so the same fold index covered different calendar dates per pair, and the
   dates printed in the report came from whichever pair happened to be first.
2. **Indicator warm-up.** Fold 1 began at index 0 of the truncated dataset.
   `replay_pair` skips its first 250 bars, so fold 1 lost its first 250 hours
   of entries and started with a cold portfolio, while later folds had a warm
   window behind them.
3. **Fold boundaries.** Boundaries were index-based (`round(i*n/folds)`), so
   they were only calendar-equal if every pair had identical coverage.
4. **Leader alignment.** Adaptive's market filter (BTC) was sliced by the same
   positional index as the pair (`leader.iloc[s:hi]`). With unequal histories
   that hands the filter a different date range than the pair being replayed.
5. **Holdout independence.** Checked separately: folds do not overlap, no fold
   parameter is fed back into the strategy, the profile set is fixed a priori,
   and the unseen universe is disjoint from the design universe.

## Fixes (this commit)

- `common_fold_bounds()` cuts folds on the **common UTC window** every unseen
  pair shares, and excludes `warm` bars before fold 1, so fold 1 is evaluated
  on warm indicators exactly like folds 2-4.
- Each pair maps the shared boundary timestamps to its own indices with
  `searchsorted`, so every pair covers the same dates.
- The BTC leader is joined to the window with `merge_asof` on `ts`
  (backward-only), not by row position.
- The result JSON now records `fold_alignment: calendar-time`,
  `warmup_bars`, per-fold `coverage` (first/last ts and warm-up bars per pair)
  and `folds_disjoint`, and `validation_ok` requires disjoint folds.
- The HTF series was verified causal already: `replay_pair` only uses HTF bars
  whose close plus the HTF step is at or before the decision bar
  (`htf_close_ns + step <= cut`), so computing HTF indicators on the full
  history does not leak future bars into a decision.
- Funding is charged only to trades whose entry falls inside the fold, and
  entries are filtered to the fold's own start/end timestamps.

Tests: `tests/test_walkforward_alignment.py` (3 passed) pins the shared window,
warm-up reservation and disjointness; `tests/test_walkforward_audit.py` (the
completeness audit tool) is run separately.

## Re-run evidence

Command:

```
.venv/bin/python tools/adaptive_walkforward.py --exchange binance \
  --bars 12000 --folds 4 --json /tmp/ve-extended/wf_aligned.json
```

Rewritten folds are calendar-aligned and warm. Result on fold 1:

| Profile | Fold 1 return | Fold 1 max DD |
|---|---:|---:|
| adaptive_baseline_v1 | -16.04 % | 16.73 % |
| adaptive_conservative_v1 | -10.93 % | 11.24 % |
| production | -15.18 % | 16.61 % |

Fold 1 remains negative after the correction. The alignment defect was real and
is fixed, but it was **not** the cause of the fold-1 loss. See
`ADAPTIVE_FOLD1_ANALYSIS.md`.

## Holdout independence verdict

- Folds: contiguous, non-overlapping, calendar-aligned, enforced disjoint.
- No parameter was chosen using these folds; profiles are frozen constants.
- Universe: the twelve pairs are outside the eight used for candidate design.
- Remaining limitation, stated plainly: four windows on the same twelve pairs
  are four observations, not four independent markets. Venue instability
  (Binance vs Gate) already recorded in `STRATEGY_DISPOSITION.md` still stands.
