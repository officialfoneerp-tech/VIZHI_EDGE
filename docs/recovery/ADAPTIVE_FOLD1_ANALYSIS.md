# ADAPTIVE — WHY FOLD 1 FAILS (without overfitting it)

Date: 2026-12-04, note added 2026-12-05 after R03 · evidence only; no
parameter was changed to "fix" this fold

> **Post-R03 update.** The fold-1 conclusion is unchanged. On the regenerated
> leader-clipped run the values are baseline −16.01 %, conservative −11.89 %,
> production −15.15 % (old pre-R03 run: −16.04/−10.93/−15.18 %). The fold still
> starts inside the same loss cluster and the brake still holds the recovery.

## Question

The four-fold walk-forward on twelve unseen pairs is negative in fold 1 for
every profile and strongly positive in folds 2-4. Is that a harness artifact,
a warm-up artifact, or the strategy?

## Evidence

| Source | Finding |
|---|---|
| `adaptive_walkforward_unseen.json` (pre-fix run) | fold 1 (2025-07-22..2025-11-24): baseline -16.04 %, conservative -10.45 %, production -15.18 % |
| Re-run after calendar alignment + reserved warm-up | fold 1 (2025-08-02..2025-12-02): baseline -16.04 %, conservative -10.93 %, production -15.18 % |
| `ADAPTIVE_ROOT_CAUSE.md` | the 2025-07/08 cluster produced a raw peak-to-trough of -17.16R **before** any guard; the 15 % drawdown brake first fired 2025-08-22 at equity 84.71 from a 100.47 peak |
| Same document | after that breach the brake correctly held 118 further signals whose raw expectancy was **+0.29R** |

The two runs differ in window construction and warm-up, yet fold 1 is
essentially unchanged (baseline identical to two decimals; the conservative
book moves by 0.5 pp). A warm-up or alignment defect would have moved the
result materially; it did not. Fold 1 fails because it starts **inside** the
strategy's worst loss cluster, and the drawdown brake then holds the recovery
signals for the rest of that window. That is the intended safety behaviour, not
a coding error: the brake protects the account and, by construction, locks in
the loss for the remainder of the fold.

## Regime reading (descriptive, not used for tuning)

Fold 1 covers the second half of 2025, the period in which the ADX/trend
filter produced a dense run of quick stop-outs. Folds 2-4 cover later windows
where the same fixed rules produced +2.5 % to +78 %. The sign change is a
regime effect on a *fixed* rule set; no fold-specific threshold is introduced
here.

## Why this is not an excuse

- The fix that was applied (calendar alignment + warm-up) is a correctness
  fix, and it was applied to **all** folds, not chosen because it helped fold 1.
- No threshold, filter or universe change was made after seeing fold 1.
- The honest conclusion in `STRATEGY_DISPOSITION.md` is unchanged: Adaptive is
  PAPER_ONLY / venue-unstable, not promoted.
- The conservative profile is the only variant that keeps fold-1 drawdown near
  its own limit (11.2 % vs the 15 % brake), which is why it remains the paper
  candidate rather than the 2 % baseline.

## What would change the verdict

Independent out-of-sample evidence on a different venue and a different time
window, with the same fixed rules - not a per-fold tune. Until then, fold 1 is
a recorded left tail, and any report that shows only folds 2-4 is incomplete.
