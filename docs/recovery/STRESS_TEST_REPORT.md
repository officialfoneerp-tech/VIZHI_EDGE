# STRESS TEST REPORT

Date: 2026-12-04 · source `backtest_crypto_20pairs_funding.json`

Tool: `tools/stress_validation.py`. No new signals and no parameter search.
Doubled costs add one more 0.07 % per side to every existing trade. Walk-forward
folds are expanding chronological prefixes. Block bootstrap resamples contiguous
blocks of 5 trades, 1,000 rounds (seed 7), preserving short-run dependence.

## 1. Results
| Strategy | n | Base expectancy | Doubled-cost expectancy | Doubled PF | Bootstrap p05 | P(expectancy ≤ 0) | Walk-forward folds |
|---|---:|---:|---:|---:|---:|---:|---|
| **Adaptive** | 68 | **+1.0401 R** | **+0.9686 R** | **3.06** | **+0.4888 R** | **0.00** | +2.416 / +1.376 / +0.918 / +0.990 |
| S&D V1 | 177 | −0.2119 R | −0.3228 R | 0.62 | −0.5533 R | **0.98** | −0.476 / −0.073 / −0.252 / −0.354 |
| S&D V2 | 59 | −0.1597 R | −0.2720 R | 0.65 | −0.6270 R | **0.92** | +0.131 / −0.001 / −0.103 / −0.253 |

## 2. Reading
- **Adaptive survives doubled costs** and every chronological fold is positive.
  Bootstrap p05 is +0.489 R and the probability of non-positive expectancy is
  0.00 in this sample. This is the strongest result in the pack — still
  historical replay, not a forward record.
- **V1 fails even harder at doubled costs**; 98 % of block-bootstrap paths have
  non-positive expectancy.
- **V2 is negative in three of four folds** and 92 % of bootstrap paths are
  non-positive. Its 5,000-bar positive full-window number is not robust.

## 3. Limitations
- Block bootstrap preserves 5-trade blocks, not full market-regime dependence.
- No untouched final holdout; the 5,000-bar extension overlaps the 3,000-bar
  window.
- Funding is held constant at settled historical rates; no extreme-funding
  shock beyond that.
- Doubled costs are a stress, not an exchange outage/partial-fill test.

## 4. Verdict
**Adaptive: PASS for the stress screen at research level.** V1/V2: **FAIL**.
No strategy is promoted to real money.


## 7. Extended history and untouched holdout (2026-12-04)
Fetched 9,000 × 1h per pair, added ~4,000 older bars, froze every rule, then
read the oldest 2,000 hours once. Adaptive: **+0.545 R / PF 1.90 / n=20** in
the holdout and **+0.771 R** after it; full 9,000 samples **+0.718 R / PF 2.32
/ n=86**. S&D V1 holdout +0.179 R then −0.281 R; S&D V2 holdout −0.245 R.
Full detail in `HOLDOUT_REPORT.md`. Adaptive survives, but 20 holdout trades and
zero forward trades keep it **PAPER_ONLY**.
