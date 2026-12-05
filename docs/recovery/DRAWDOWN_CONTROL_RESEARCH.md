# DRAWDOWN CONTROL — PROGRESSIVE DE-RISK vs HARD BRAKE

Date: 2026-12-05 · branch `recovery/production-v2` · research only

Tool: `tools/derisk_study.py` · evidence `derisk_study.json`
Simulator: `tools/portfolio_sim.py` (`derisk_schedule`)

> **Post-R03 note.** This experiment was computed on the pre-R03 walk-forward
> run. The conclusion is directionally unchanged, but exact fold returns moved
> by up to ~1 pp after the leader join was clipped by timestamp. Current fold
> values are in `HOLDOUT_REPORT.md` §6.

## 1. The hypothesis (fixed before the run)

The documented root cause of the negative walk-forward fold is a **hard brake**
at 15 % drawdown: after the early loss cluster tripped it, every later signal
was held for the rest of the window, and those held signals averaged +0.29 R.

So: instead of stopping trades outright, **scale the risk down** with the
drawdown and keep participating.

| Drawdown | Risk multiplier |
|---|---:|
| < 8 % | 1.00 |
| ≥ 8 % | 0.50 |
| ≥ 12 % | 0.25 |

The 15 % hard hold stayed in place in **both** arms. The schedule changes only
how much is risked, never which trades are taken, and it was applied unchanged
to every profile and every fold. All four folds are reported.

## 2. Result — it fixes the bad fold and costs more in the good ones

| Fold | baseline current | baseline de-risk | conservative current | conservative de-risk | production current | production de-risk |
|---|---:|---:|---:|---:|---:|---:|
| 1 | −16.04 % / DD 16.73 | **−15.11 % / DD 15.81** | −10.93 % / DD 11.24 | **−9.91 % / DD 10.23** | −15.18 % / DD 16.61 | **−13.74 % / DD 15.19** |
| 2 | +17.24 % | **+14.41 %** | +2.53 % | +2.53 % | +11.83 % | **+7.87 %** |
| 3 | +57.82 % | **+57.55 %** | +10.84 % | +10.84 % | +66.60 % | **+41.59 %** |
| 4 | +77.77 % | **+66.32 %** | +12.08 % | +12.08 % | +47.38 % | **+41.91 %** |

| Profile | Mean return now | Mean return de-risked | Worst DD now | Worst DD de-risked | Folds improved |
|---|---:|---:|---:|---:|---:|
| baseline (2 %/5) | 34.20 % | **30.79 %** | 16.73 % | **15.81 %** | 1 / 4 |
| conservative (0.5 %/3) | 3.63 % | **3.88 %** | 11.24 % | **10.23 %** | 1 / 4 |
| production (3 %) | 27.66 % | **19.41 %** | 16.61 % | **15.61 %** | 1 / 4 |

## 3. Verdict: **DERISK_NOT_SUPPORTED**

The pre-registered screen required, for every profile: a higher mean return,
no worse worst-fold drawdown, and at least 3 of 4 folds improved. **Exactly one
fold improves** in every profile — fold 1, the one the hypothesis was built
from. Folds 2–4 pay for it, because a de-risked book takes the same trades with
less size exactly when the strategy is working.

The one genuinely interesting observation is the conservative book: it is the
only profile where de-risking is net positive (+3.88 % vs +3.63 %) *and* cuts
worst drawdown by 1 pp. That is consistent with its already-small risk unit
having less to give up — but 1 of 4 folds improving is not evidence, and it was
not promoted.

## 4. Why this is the right answer

This is the experiment that a strategy-with-a-bad-fold usually gets used to
justify: tune the sizing until the bad fold looks better. The honest reading is
that de-risking is a **drawdown/loss-recovery trade-off**, not a free edge:

- it reliably converts ~1–3 pp of tail loss into ~10–25 pp of foregone gains;
- it cannot create expectancy the entries do not have;
- for a small-risk book the trade-off is roughly neutral, which is what the
  conservative profile shows.

Nothing was changed in the engine, no default moved, and the hard brake stays
as the shipped behaviour. The `derisk_schedule` parameter exists in the
simulator as a documented, tested research option (default `None` = unchanged).

## 5. Consequence for the candidate

Adaptive remains **PAPER_ONLY**. The fold-1 loss is a regime/loss-cluster
effect that a sizing change cannot remove without damaging the other folds, so
the only valid path to a verdict is the forward record, which the paper books
are accumulating.
