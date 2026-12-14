# STRATEGY COMPARISON REPORT — V17

Side-by-side comparison of every strategy on the same basis: R per trade after
0.07 %/side fees and settled funding, next-open entry, the shipped rules
unchanged. Source: `tools/report_numbers.py` over the committed evidence JSONs.
Numbers are point estimates; the bootstrap column is the honest uncertainty.

## 1. Headline comparison (365 days unless stated)

| Strategy | n | Win % | Exp R | PF | Max DD (R) | Bootstrap P(E≤0) | Holdout Exp R | Verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Adaptive Pro | 97 | 43.3 | **+0.737** | 2.17 | −14.7 | 3.0 % | +0.388 | PROMISING_RESEARCH_CANDIDATE |
| Adaptive + BTC-structure filter | 88 | — | +0.829 | 2.38 | — | — | +0.411 | rejected as not material |
| C2 + funding tailwind | 160 | 45.0 | **+0.334** | 1.61 | −13.5 | 1.8 % | +0.715 | PROMISING_RESEARCH_CANDIDATE |
| C2 short-only funding | 141 | — | +0.415 | 1.81 | — | 0.9 % | +0.706 | refinement, disclosed post-hoc |
| C2 baseline | 391 | 38.6 | +0.126 | 1.21 | −45.4 | 15.0 % | +0.582 | paper-only |
| C2 baseline 730 d | 766 | 36.6 | +0.061 | 1.10 | −45.4 | 21.4 % | — | flat long run |
| Golden Oil (executable, all history) | 141 | 50.4 | **+0.459** (funding-adjusted; Gate XAU falls to +0.172 on its 11 fully observed trades) | 1.88 | −3.6 worst month | n/a (n small) | — | INSUFFICIENT_EVIDENCE |
| S&D V1 | 290 | 29.7 | **−0.257** | 0.68 | −95.6 | 99.5 % | −0.358 | REJECTED |
| S&D V2 | 116 | 37.9 | **−0.298** | 0.57 | −34.5 | 98.9 % | −0.264 | REJECTED |
| S&D Unified | 119 | 41.2 | **−0.196** | 0.70 | −23.9 | 92.8 % | −0.490 | REJECTED |

Golden Oil is the pooled executable set (PAXG long-only, XAU/CL perps,
funding-adjusted); per-instrument numbers are in the master report §5.4
(20–47 trades each).

## 2. Window-by-window (crypto)

| Strategy | 30 d | 90 d | 180 d | 365 d |
|---|---:|---:|---:|---:|
| Adaptive Pro | +2.690 (n=2) | +0.326 | +0.542 | +0.737 |
| S&D V1 | −0.070 | −0.147 | −0.150 | −0.257 |
| S&D V2 | −0.556 | −0.352 | −0.348 | −0.298 |
| S&D Unified | −1.111 | −0.549 | −0.386 | −0.196 |
| C2 baseline | +0.210 | +0.582 | +0.239 | +0.126 |
| C2 funding tailwind | +0.546 | +0.715 | +0.356 | +0.334 |

## 3. Risk-adjusted view

| Strategy | Exp R | DD p95 at 1 % risk | P(DD ≥ 15 %) | Return / DD (bootstrap) |
|---|---:|---:|---:|---:|
| Adaptive Pro | +0.737 | 22.8 % | 31.8 % | 0.737 / 14.7 realised = 0.050 |
| C2 funding tailwind | +0.334 | 22.7 % | 34.5 % | 0.334 / 13.5 = 0.025 |
| C2 short-only | +0.415 | 19.3 % | 18.9 % | 0.415 / 13.0 = 0.032 |
| C2 baseline | +0.126 | 49.2 % | 97.0 % | 0.126 / 45.4 = 0.003 |

The funding filter roughly halves C2's drawdown probability at the same risk
budget; Adaptive earns more per trade but with a heavier tail, a single-month
dependency and a negative in-window quarter for the C2 candidate.

## 4. Consistency

| Strategy | Positive months (last 13) | Positive months (full history) | Worst month |
|---|---:|---:|---:|
| Adaptive Pro | 6 / 11 | 6 / 11 | −6.6 R |
| C2 funding tailwind | 8 / 13 | 14 / 27 | −8.6 R |
| C2 short-only | 8 / 11 active (73 %) | 14 / 27 | −7.6 R |
| C2 baseline | 9 / 13 | 15 / 27 | −32.0 R |
| Golden Oil | 9 / 12 | 24 / 36 (trade months) | −3.6 R |

## 5. What separates the candidates from the rejected

* **Mechanism, not parameters.** The C2 improvement comes from a different
  selection variable (settled funding), not from moving a stop or a target.
  Supply & Demand failures are structural: 70 % stop-outs against a 38.4 %
  break-even win rate.
* **Robustness cuts mostly agree.** C2 funding is positive in all 4
  full-history folds, all 8 pairs, and 3 of 4 in-window quarters (Jun–Sep 2026
  is −0.426 R, disclosed); Adaptive is positive in all windows but
  76 % of the year is one month; Supply & Demand is negative in every window,
  half and regime.
* **Sample sizes differ by an order of magnitude.** 290 S&D trades, 160–391 C2
  trades, 97 Adaptive trades, 20–47 gold trades per instrument. The rejections
  are well-sampled; the gold positive is not.

## 6. What was tested and did not help

| Idea | Result |
|---|---|
| Pair 4h EMA50/200 structure as an Adaptive filter | no effect (already enforced) |
| BTC 4h structure as an Adaptive filter | +0.09 R, 9 trades; not material |
| ATR / volume / distance-from-EMA / hour / BTC correlation filters | no bucket survived FDR |
| ATR trailing exit for C2 | +0.039 R vs +0.126 baseline — worse |
| Supply & Demand stricter structure | −0.242 R, still negative |

## 7. Bottom line

There is one genuinely new, reproducible improvement in this cycle: **C2's
funding-tailwind selection**. There is one existing candidate whose numbers
survive scrutiny but whose monthly concentration does not: **Adaptive Pro**.
There is one family that should stop being researched as-is: **Supply &
Demand**. And one positive result that is too small to qualify: **Golden Oil**.
