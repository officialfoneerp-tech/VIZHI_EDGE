# STRATEGY COMPARISON REPORT — V18

All figures are R per trade after costs (0.07 %/side + settled funding) unless
stated; portfolio rows are mark-to-market at 0.5 % risk per trade, 5 slots.
Sources: `research/external_tech/evidence/strategy/*.json` (baselines),
`research/external_tech/evidence/v18/*.json` (V18 studies). V17 verified these
baselines; this report adds the 730-day window, the two forward paper books,
the new mechanisms and the portfolio view.

## 1. Headline comparison

| Strategy | n (window) | Win % | Exp R | PF | Max DD | Monthly + | Class |
|---|---:|---:|---:|---:|---:|---:|---|
| C2 Short-only Funding Tailwind | 278 (730 d) | 43.9 | **+0.348** | 1.63 | −13.9 R | 8/11 active 2026 | **PROMISING_RESEARCH_CANDIDATE** — forward book running |
| C2 Funding Tailwind | 309 (730 d) | 42.1 | **+0.284** | 1.49 | −16.5 R | 8/13 (last 13 mo) | **PROMISING_RESEARCH_CANDIDATE** — forward book running |
| Adaptive Pro | 204 (730 d) | 29.4 | **+0.094** | 1.12 | −61.8 R | 6/22 | **INSUFFICIENT_EVIDENCE** over 730 d (365 d +0.737, June = 75.8 % of it) |
| Volatility Expansion 4H | 1203 (730 d) | 42.4 | **+0.197** | 1.36 | −34.1 R | 7/13 | **PROMISING_RESEARCH_CANDIDATE** (holdout +0.048; decaying) |
| Golden Oil (executable, funded) | 141 (all) | 49.6 | +0.459 pooled | 1.91 | n/a small | 31/42 | **INSUFFICIENT_EVIDENCE** |
| OI-build control (post-hoc) | 268 (180 d pilot) | 38.1 | +0.160 | 1.27 | — | mixed | **INSUFFICIENT_EVIDENCE** (lead only) |
| C2 baseline | 391 (365 d) | 38.6 | +0.126 | 1.21 | −45.4 R | 9/13 | paper-only (baseline) |
| Supply & Demand V1 | 604 (730 d) | 32.5 | **−0.179** | 0.76 | −112.9 R | 6/25 | **REJECTED** (365 d −0.257) |
| Supply & Demand V2 | 241 (730 d) | 40.2 | **−0.202** | 0.69 | −49.3 R | 7/25 | **REJECTED** (365 d −0.298) |
| Supply & Demand Unified | 238 (730 d) | 42.0 | **−0.139** | 0.78 | −32.7 R | 8/25 | **REJECTED** (365 d −0.195) |
| Momentum Breakout 4H | 1926 (730 d) | 32.3 | +0.010 | 1.01 | −165 R | 7/13 | **REJECTED** (holdout −0.062) |
| Trend Retest 4H | 1714 (730 d) | 31.3 | −0.027 | 0.96 | −173 R | 7/13 | **REJECTED** |
| RSI2 Mean Reversion 4H | 777 (730 d) | 58.2 | −0.073 | 0.70 | −59.3 R | 7/13 | **REJECTED** |
| Funding Divergence 4H | 31 (730 d) | 38.7 | +0.060 | 1.10 | −7.3 R | 3/7 | **INSUFFICIENT** (holdout −0.546, n=3) |
| **Vol Expansion + funding tailwind (V18-CONT-1)** | 328 (730 d) | 52.7 | **+0.479** | 2.07 | −16.8 R | 4/4 folds | **PROMISING_RESEARCH_CANDIDATE** (post-hoc overlay; no forward book) |
| OI Flow Reversal (pilot) | 272 (180 d) | 32.7 | −0.054 | 0.91 | — | — | **REJECTED** |

## 2. Risk-adjusted and robustness

| Strategy | PF | Holdout exp | Bootstrap P(E≤0) | Doubled cost exp | Pairs positive | Folds positive |
|---|---:|---:|---:|---:|---:|---:|
| C2 Funding Tailwind (365 d) | 1.61 | +0.715 | 1.8 % | — | 8/8 | 4/4 full-history; 3/4 in-window |
| C2 Short-only (365 d) | 1.81 | +0.706 | 0.9 % | — | 8/8 | 4/4 full-history; 3/4 in-window |
| Adaptive Pro (730 d) | 1.12 | n/a (365 d +0.388) | 39.8 % | — | n/a | 1/4 |
| Volatility Expansion 4H | 1.36 | +0.048 | 0.5 % | +0.156 (PF 1.27; 3× +0.115) | 20/20 | 4/4 |
| Vol Expansion + funding tailwind (V18-CONT-1) | 2.07 | +0.412 | 0.0 % | +0.440 (PF 1.95) | 20/20 | 4/4 |
| Golden Oil (funded) | 1.47–2.49 | — | n/a | +0.22 to +0.62 (5/5) | 5/5 | n/a (small n) |

## 3. Portfolio view (365 d MTM, 0.5 % risk, 5 slots)

| Combination | Return | Max DD | Positive months | Worst month |
|---|---:|---:|---:|---:|
| Adaptive alone | +31.8 % | 5.4 % | 6/11 | −3.2 % |
| C2 funding tailwind alone | +22.6 % | 6.3 % | 8/13 | −3.5 % |
| C2 short-only alone | +25.2 % | 5.6 % | 8/12 | −3.0 % |
| Volatility Expansion alone | +22.4 % | 11.7 % | 8/13 | −7.5 % |
| Golden Oil alone (funded) | +18.7 % | 4.4 % | 8/13 | −1.1 % |
| Adaptive + C2 funding tailwind | +60.2 % | 7.8 % | 9/13 | −3.4 % |
| **Adaptive + C2 short-only** | **+62.8 %** | **6.6 %** | 9/13 | −2.9 % |
| Adaptive + C2 funding + Gold | +58.3 % | 7.5 % | 9/13 | −3.7 % |
| Adaptive + C2 funding + Vol Expansion | +50.6 % | 12.5 % | 8/13 | −5.7 % |
| All five | +33.6 % | 13.0 % | 9/13 | −6.1 % |

Daily R correlation (302 active days): Adaptive–C2 funding 0.089,
Adaptive–C2 short 0.100, C2 funding–C2 short 0.942, Adaptive–Volatility
Expansion 0.292, C2 funding–Volatility Expansion 0.113, Gold ≤ 0.09. The
two-book crypto portfolio (Adaptive + C2 short) earns ~2× either book at
6.6 % DD — slightly above either alone (5.4 %, 5.6 %) but far below C2
baseline (12.3 %). Adding Volatility Expansion at full risk after the exit
timestamp fix lowers return and raises drawdown (50.6 %/12.5 % vs 60.2 %/7.8 %
for Adaptive + C2 funding; all five 33.6 %/13.0 %).

## 4. The 80 % monthly win-rate aspiration

Interpreted as **monthly consistency** — the share of active months with
positive net R:

| Strategy / book | Positive months |
|---|---:|
| Adaptive (365 d) | 6/11 months (55 %); June 2026 69 % trade wins |
| C2 funding tailwind (last 13 months) | 8/13 positive months |
| C2 short-only | 8/11 active 2026 months (73 %) |
| Volatility Expansion | 7/13 positive months |
| Two-book portfolio (Adaptive + C2 short) | 9/13 positive months (69 %) |

Under the trade-level reading the best surviving 365-day candidate is C2
short-only at 48.2 % winning trades (overall); a small-sample month can exceed
80 % by chance (June 2026 Adaptive 68.8 %), but no candidate sustains it.
No strategy reaches 80 % under either reading and none was tuned toward it.
Forcing it would require far fewer trades (below the sample floor) or
synthetic selection.

## 5. What changed since V17

* **Two forward paper books started** (C2 funding tailwind, C2 short-only) with
  verified parity to the historical replay and independent audit acceptance —
  the first time a V17 research candidate is being observed prospectively.
* **730-day baseline completed**: S&D is confirmed REJECTED (all three
  full-window expectancies negative, 10 of 12 span folds negative); Adaptive
  over two years is +0.094 R (PF 1.12, P(E≤0) 39.8 %, 1/4 folds positive) →
  downgraded to **INSUFFICIENT_EVIDENCE**; the 365-day edge was one crash
  month.
* **Adaptive concentration** measured; the pre-registered monthly profit lock
  does **not** materially reduce June's share once realised P&L is booked on
  exit (no-lock 57.3 %; +10 R 56.5 %; +5 R cuts to 51.6 % but loses 2.77 R OOS
  and 16.05 R total). An earlier apparent gain was a look-ahead bug, fixed and
  disclosed. Not supported, not enabled.
* **C2 negative quarter** explained as a family-wide whipsaw; the filter beats
  baseline in 7/7 regime cuts for short-only.
* **Volatility Expansion 4H** is the only new mechanism that survives every
  cut (all pairs, all folds, doubled costs, second venue) — but it is decaying
  (+0.197 R, PF 1.36, holdout +0.048) and not qualified. The mechanism-family
  tools initially skipped funding because of a timestamp-unit bug; fixed and
  rerun, all verdicts unchanged.
* **OI divergence** is limited to a 180-day Gate pilot; the pre-registered
  hypothesis failed and the index-build control is an unconfirmed lead.
