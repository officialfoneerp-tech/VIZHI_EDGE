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
- Holdout window is old and small for Adaptive (n=20).
- The 8-pair universe and 1h/4h timeframes are unchanged; this is not a new
  universe test.
- Funding settlements are historical, not stressed; doubled-cost/bootstrap
  are in `STRESS_TEST_REPORT.md`.

## 6. Genuine walk-forward on an unseen universe (post-R03, 2026-12-05)
Tool: `tools/adaptive_walkforward.py` · evidence `adaptive_walkforward_unseen.json`
(`validation_ok=True`, `funding_valid=True`). Re-run after the leader join was
clipped by closed timestamp; the old row-position join is not used anywhere in
this table.

The holdout above is a *time* split inside the design universe. The stronger
test is an *instrument* split plus a time split: the 12 current liquid Binance
perps **outside** the original 8-pair design set, cut into 4 contiguous
non-overlapping test windows. Each fold replays only its own window; the 250
bars before it are warm-up only, and an entry is kept only if its entry time
falls inside the window. Funding is loaded and audited per fold pair.

| Fold | Window | Trades | baseline v1 | conservative v1 | production |
|---|---:|---:|---:|---:|---:|
| 1 | 2025-08-02 → 2025-12-02 | 48 | −16.01 % / DD 16.68 % | **−11.89 %** / DD 12.20 % | −15.15 % / DD 16.55 % |
| 2 | 2025-12-02 → 2026-04-03 | 25 | +17.34 % / DD 9.46 % | +1.94 % / DD 2.42 % | +9.93 % / DD 12.14 % |
| 3 | 2026-04-03 → 2026-08-04 | 23 | +57.88 % / DD 12.37 % | +10.85 % / DD 2.16 % | +66.74 % / DD 12.49 % |
| 4 | 2026-08-04 → 2026-12-04 | 41 | +78.47 % / DD 15.60 % | +12.12 % / DD 3.76 % | +43.04 % / DD 17.70 % |

### What this establishes
- The positive folds are **not** an artefact of the design pairs: fold 2–4 are
  positive on instruments never used to choose the strategy.
- **Fold 1 is negative in every profile.** One of four contiguous windows loses
  money regardless of budget. That is the honest summary: the edge is
  window-dependent, so 3 of 4 positive folds is not a pass.
- The conservative 0.5 % / 3-slot profile is the only one that never breaches
  a 15 % drawdown (worst 12.20 %) and the only one whose loss in fold 1 is
  smaller than the baseline's; it still loses in fold 1.

### Verdict
Walk-forward: **CONSISTENTLY INCOMPLETE — does not pass.** Requirement is
positive in every fold; fold 1 is negative for all three profiles. Adaptive
remains **PAPER_ONLY** and the conservative profile remains a paper candidate.
No default changed, nothing promoted.
