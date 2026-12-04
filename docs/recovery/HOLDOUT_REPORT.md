# OUT-OF-SAMPLE HOLDOUT REPORT

Date: 2026-12-04 · frozen rules, one read · `tools/holdout_eval.py`

## 1. Design
- Fetched **9,000 × 1h** Gate.io USDT-perp candles for the same 8 pairs
  (2025-11-24 → 2026-12-04), adding ~4,000 hours older than any dataset used
  in earlier tuning.
- The **oldest 2,000 hours** (approx. 2025-11-24 → 2026-02-19) were never used
  in any earlier S&D/Adaptive parameter decision. They are the holdout.
- All strategies were **frozen before this run**. No parameter, filter or
  symbol was changed after seeing holdout results. Costs: 0.07 %/side + real
  Gate.io funding settlements.
- The remaining ~7,000 hours are reported separately as "after".

## 2. Results
| Strategy | Holdout n | Holdout exp | Holdout PF | Holdout total | After n | After exp |
|---|---:|---:|---:|---:|---:|---:|
| S&D V1 | 57 | +0.1793 R | 1.30 | +10.2 R | 203 | −0.2810 R |
| S&D V2 | 36 | **−0.2447 R** | 0.63 | −8.8 R | 76 | −0.1509 R |
| Adaptive | 20 | **+0.5448 R** | 1.90 | +10.9 R | 66 | +0.7707 R |

Full JSON: `holdout_eval.json`; source replay: `backtest_8x9000_all.json`.

## 3. Full 9,000-bar context
| Strategy | Trades | Win | Expectancy | PF | Total R | Max DD |
|---|---:|---:|---:|---:|---:|---:|
| S&D V1 | 260 | 33.1 % | −0.1801 R | 0.765 | −46.8 R | −62.6 R |
| S&D V2 | 112 | 42.0 % | −0.1810 R | 0.729 | −20.3 R | −29.8 R |
| Adaptive | 86 | 50.0 % | **+0.7182 R** | **2.318** | **+61.8 R** | **−7.8 R** |

## 4. Interpretation
- **Adaptive survives genuinely out-of-sample**: +0.545 R in the untouched
  20-trade window and +0.771 R after it. This is the strongest evidence in the
  project, but 20 holdout trades are still a small sample and the holdout is
  the oldest (not the most recent) regime.
- **S&D V1's holdout is positive before the later window** (+0.179 R) and
  strongly negative after the holdout; the 260-trade aggregate is clearly
  negative. The earlier 5,000-bar sign flip does not repeat.
- **S&D V2 fails its holdout outright** (−0.245 R). The weak positive at 5,000
  bars (+0.025 R) does not survive more history.
- No strategy was promoted and no live rule changed because of this report.

## 5. Residual limits
- Holdout window is old and small for Adaptive (n=26).
- The 8-pair universe and 1h/4h timeframes are unchanged; this is not a new
  universe test.
- Funding settlements are historical, not stressed; doubled-cost/bootstrap
  are in `STRESS_TEST_REPORT.md`.
