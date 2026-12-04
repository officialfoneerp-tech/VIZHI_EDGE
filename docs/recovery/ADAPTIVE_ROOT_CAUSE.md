# ADAPTIVE / ADAPTIVE PRO — ROOT-CAUSE ANALYSIS

Date: 2026-12-04 · real `AdaptiveStrategy` · diagnostic only

## 1. Scope
There is no separate `AdaptiveProStrategy` class in this branch. “Adaptive Pro”
is the same engine/config family as `adaptive`; this analysis therefore applies
to both labels. No live default was changed.

## 2. Identical-data comparison
Same 8 instruments, same last 3,000 × 1h bars ending 2026-12-04, same fees
(0.07 %/side), actual funding, next-bar fills, real OHLC stops and the same
portfolio assumptions.

| Venue | Raw n | Raw win | Raw exp | Raw PF | Portfolio n | Return | Max DD |
|---|---:|---:|---:|---:|---:|---:|---:|
| Binance | 40 | 40.0 % | +0.353R | 1.538 | 35 | **+43.52 %** | 15.43 % |
| Gate.io | 30 | 53.3 % | +0.842R | 2.679 | 28 | **+67.05 %** | 11.13 % |

The identical 3,000-bar window is positive on both venues. The earlier Binance
**−14.57 %** came from the longer 12,000-bar window, not from a different
strategy or execution rule.

## 3. Longer Binance window — why raw positive became portfolio negative
| Measure | Value |
|---|---|
| Raw signals | 126 |
| Raw expectancy / PF | **+0.2046 R / 1.293** |
| Live-default closed | **7** |
| Live-default return / DD | **−14.57 % / 15.71 %** |
| First drawdown breach | 2025-08-22T15:00Z, equity 85.43 from peak 101.35 |
| Raw signals after breach | **118** |
| Raw expectancy after breach | **+0.2925 R** |
| Rejections | `drawdown=118`, `same_side=1` |

The drawdown guard is not misbehaving: raw peak-to-trough was already −17.16R
before the guard. At the 2 % live risk unit, the early 2025-07/08 cluster
produced a 15.7 % book drawdown and the remaining 118 signals were correctly
held. The apparent contradiction is a **risk-sizing/window mismatch**: the raw
edge is positive but too weak relative to the early loss cluster.

### Losing periods
Months with negative raw R: 2025-08 −8.73R (0 % win), 2025-09 −0.57R,
2025-10 −5.23R, 2025-11 −2.94R, 2026-01 −5.31R, 2026-04 −1.97R, 2026-05
−2.26R, 2026-07 −1.09R, 2026-10 −3.37R. Positive months include 2026-02
+16.22R and 2026-06 +22.16R. The edge is not smooth; the guard stops it after
the first cluster.

### Signal quality and correlation
- 81 Stop Loss / 45 Take Profit; 35.7 % win rate in the 12k window.
- Regime expectancy: down +0.166R (n=90), up +0.212R (n=33), flat +1.292R
  (n=3). No regime is the sole source.
- Maximum simultaneous signals: 4; maximum same-side signals: 4. Entry
  clusters: 88 single, 11 double, 4 triple, 1 quadruple. Concentration is
  modest, so correlation alone does not explain the drawdown.

## 4. Conservative scenarios (diagnostic, not new defaults)
| Scenario (12k Binance) | Closed | Return | Max DD |
|---|---:|---:|---:|
| live defaults (2 %, 5 slots, DD 15 %) | 7 | −14.57 % | 15.71 % |
| no drawdown/daily guard | 111 | +45.92 % | 36.20 % |
| 1 % risk | 32 | −15.73 % | 16.29 % |
| 1 % risk, 3 slots | 38 | −15.22 % | 16.11 % |
| 1 % risk, no drawdown guard | 111 | +23.31 % | 19.70 % |
| 0.5 % risk, 3 slots | 93 | **+10.84 %** | **8.34 %** |
| DD 20 % (stress only) | 26 | −19.82 % | 20.89 % |

A smaller risk unit and fewer slots is the only scenario that keeps the
drawdown below the live limit while remaining positive. That is a
**post-observation** result, so it is not promoted. The pre-registered next
step is paper-forward at 0.5 % risk / 3 slots, with no live promotion.

## 5. Verdict
- **Root cause:** positive raw expectancy was destroyed by a real early
  drawdown cluster at 2 % risk; the 15 % drawdown guard then correctly blocked
  the recovery. This is a risk-sizing / window-stability failure, not a
  stop-execution or timestamp bug after the fixes.
- **Adaptive / Adaptive Pro:** **PAPER_ONLY**. Do not change live defaults and
  do not promote from this diagnostic.
- The 0.5 % / 3-slot scenario must be forward-tested before any approval.

Artifacts: `/tmp/ve/adaptive_root_binance_8x12000.json`,
`/tmp/ve/adaptive_root_binance_8x3000.json`,
`/tmp/ve/adaptive_root_gate_8x3000.json`.
