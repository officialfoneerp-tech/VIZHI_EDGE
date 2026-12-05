# CORRELATED-POSITION CONTROL — MEASURED IMPACT

Date: 2026-12-05 · branch `recovery/production-v2` · research only

Tool: `tools/correlation_study.py` · evidence `correlation_study.json`
Simulator option: `portfolio_sim(correlation_limit=..., correlation_window=...)`

> **Post-R03 note.** This experiment was computed on the pre-R03 walk-forward
> run. The conclusion is directionally unchanged, but exact fold returns moved
> by up to ~1 pp after the leader join was clipped by timestamp. Current fold
> values are in `HOLDOUT_REPORT.md` §6.

## 1. What was missing

The financial audit marked **correlated positions PARTIAL**: the book capped
same-direction *count* (`max_same_side_positions`) and per-pair ownership, but
nothing knew whether two open positions actually move together. Two highly
correlated alts in the same direction are one bet in two tickets, and their
stops fire together.

The guard added: refuse a new position if its recent returns correlate **≥ 0.8**
(120 bars, 5 days of 1h) with an existing position **on the same side**.
Positive correlation only — a strongly anti-correlated long is a hedge, and
blocking it would reject the diversifying trade. Correlation is computed from
candle *availability* times, so a future bar can never enter it (tested).

Pre-registered before running: limit 0.8, window 120. Default in the simulator
is `None` (off).

## 2. Result — helps the smallest book, hurts the larger ones

| Profile | Mean return now | Guarded | Worst DD now | Guarded | Return/DD now | Guarded | Trades blocked |
|---|---:|---:|---:|---:|---:|---:|---:|
| baseline (2 %/5) | 34.20 % | **28.44 %** | 16.73 % | **18.00 %** | 2.04 | **1.58** | 24 |
| conservative (0.5 %/3) | 3.63 % | **3.53 %** | 11.24 % | **8.59 %** | 0.32 | **0.41** | 34 |
| production (3 %) | 27.66 % | **24.67 %** | 16.61 % | **19.05 %** | 1.67 | **1.30** | 15 |

Per fold, conservative is the only profile where the guard helps the bad fold:

| Fold | conservative now | guarded | baseline now → guarded | production now → guarded |
|---|---:|---:|---|---|
| 1 | −10.93 % | **−8.21 %** | −16.04 → −17.08 % | −15.18 → −17.79 % |
| 2 | +2.53 % | +2.94 % | +17.24 → +8.45 % | +11.83 → +12.60 % |
| 3 | +10.84 % | +9.49 % | +57.82 → +53.93 % | +66.60 → +56.47 % |
| 4 | +12.08 % | +9.89 % | +77.77 → +68.47 % | +47.38 → +47.38 % |

## 3. Reading

- **Not a general improvement.** For the two larger books the guard makes both
  return and drawdown worse: it removes trades that were contributing, and the
  remaining book is more concentrated in time relative to its risk unit.
- **For the 0.5 % / 3-slot book it is a real risk improvement**: worst drawdown
  falls from 11.24 % to 8.59 % (−24 % relative) for a 2.7 % relative return
  cost, and the bad fold improves from −10.93 % to −8.21 %. Return per unit of
  drawdown rises 0.32 → 0.41.
- The mechanism is consistent with the explanation: a small-risk book has few
  concurrent positions, so blocking a co-moving duplicate actually changes the
  composition of its risk, whereas a 2–3 % book is already capacity-bound and
  the block just removes trades.

## 4. Verdict

**NOT ENABLED BY DEFAULT.** The pre-registered conditions for a general change
(higher return and no worse drawdown for every profile) are not met. The
guard stays in the simulator as a tested, off-by-default option, and the
conservative result is recorded as the first control to improve that book's
drawdown without destroying its return.

It is **not** promoted and not applied to the paper runner: choosing it now
would be selecting a control on the same four folds it was measured on. If it
is to be used, the pre-registered next step is a paper-forward comparison
(conservative with and without the guard) over a genuinely forward window,
which is what the isolated paper books exist to produce.
