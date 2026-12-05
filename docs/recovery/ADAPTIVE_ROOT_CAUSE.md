# ADAPTIVE / ADAPTIVE PRO — ROOT-CAUSE ANALYSIS

Date: 2026-12-05 (post-R03 leader-join rerun) · real `AdaptiveStrategy` · diagnostic only

## 1. Scope
There is no separate `AdaptiveProStrategy` class. “Adaptive Pro” is the same
engine/config family as `adaptive`. No live default was changed. The replay
now runs through the corrected leader join (R03): the leader's 1h and 4h
windows are clipped by closed timestamp, so no leader bar can close after the
decision.

## 2. Identical-data comparison
8 instruments, last 3,000 × 1h bars, same fees (0.07 %/side), actual funding,
next-bar fills, real OHLC stops and the same portfolio engine.

| Venue | Raw n | Raw win | Raw exp | Raw PF | Profile | Closed | Return | Max DD |
|---|---:|---:|---:|---:|---|---:|---:|---:|
| Binance | 40 | 40.0 % | +0.3526R | 1.538 | production 3 % / 5 | 29 | **+72.66 %** | 13.37 % |
| Binance | 40 | 40.0 % | +0.3526R | 1.538 | baseline 2 % / 5 | 35 | **+43.65 %** | 14.68 % |
| Binance | 40 | 40.0 % | +0.3526R | 1.538 | conservative 0.5 % / 3 | 29 | **+9.66 %** | 2.91 % |
| Gate.io | 30 | 53.3 % | +0.8426R | 2.681 | production 3 % / 5 | 22 | **+89.45 %** | 11.34 % |
| Gate.io | 30 | 53.3 % | +0.8426R | 2.681 | baseline 2 % / 5 | 28 | **+67.06 %** | 11.12 % |
| Gate.io | 30 | 53.3 % | +0.8426R | 2.681 | conservative 0.5 % / 3 | 22 | **+12.05 %** | 1.98 % |

The identical 3,000-bar window is positive on both venues for all three risk
profiles. The Binance negative result below comes from the longer window, not
from a different strategy or execution rule.

## 3. Longer Binance window — why raw positive became portfolio negative
| Measure | Production (3 %) | Research baseline (2 %) |
|---|---:|---:|
| Raw signals | 126 | 126 |
| Raw expectancy / PF | **+0.2048 R / 1.293** | +0.2048 R / 1.293 |
| Closed | **6** | **7** |
| Return / DD | **−16.94 % / 17.33 %** | **−14.58 % / 15.71 %** |
| First drawdown breach | 2025-08-22T03:00Z, equity 84.70 from peak 100.47 | same window |
| Raw signals after breach | **118** | **118** |
| Raw expectancy after breach | **+0.2927 R** | +0.2927 R |
| Rejections | `drawdown=118`, `same_side=2` | `drawdown=118`, `same_side=1` |

The drawdown guard is not misbehaving: raw peak-to-trough was already −17.16R
before the guard. At the 2 % research unit the early 2025-07/08 cluster
produced a 15.7 % book drawdown; at the production 3 % unit the same cluster
produced 17.3 %. The remaining 118 signals were correctly held. The apparent
contradiction is a **risk-sizing/window mismatch**, not a stop, timestamp or
leader-join bug.

### Losing periods
Months with negative raw R: 2025-08 −8.73R, 2025-09 −0.57R, 2025-10 −5.23R,
2025-11 −2.94R, 2026-01 −5.31R, 2026-04 −1.97R, 2026-05 −2.26R, 2026-07
−1.09R, 2026-10 −3.37R. Positive months include 2026-02 +16.22R and 2026-06
+22.16R. The edge is not smooth; the guard stops it after the first cluster.

### Signal quality and correlation
- 81 Stop Loss / 45 Take Profit; 35.7 % win rate in the 12k window.
- Regime expectancy: down +0.165R (n=90), up +0.213R (n=33), flat +1.292R
  (n=3). No regime is the sole source.
- Maximum simultaneous signals: 4; maximum same-side signals: 4. Entry
  clusters: 88 single, 11 double, 4 triple, 1 quadruple. Concentration is
  modest, so correlation alone does not explain the drawdown.
- Pair concentration is extreme: BNB +15.57R and ETH +10.20R are **99.8 %** of
  the +25.80R total. Removing those two leaves +0.04R over the other 90 trades.

## 4. Conservative scenarios (diagnostic, not new defaults)
| Scenario (12k Binance) | Closed | Return | Max DD |
|---|---:|---:|---:|
| production (3 %, 5 slots, DD 15 %) | 6 | −16.94 % | 17.33 % |
| research baseline (2 %, 5 slots, DD 15 %) | 7 | −14.58 % | 15.71 % |
| no drawdown/daily guard, production size | 95 | +64.92 % | 41.28 % |
| 1 % risk, 3 slots | 38 | −15.18 % | 16.08 % |
| 0.5 % risk, 3 slots | 95 | **+9.62 %** | **8.40 %** |
| research baseline, no drawdown guard | 111 | +46.00 % | 36.22 % |

A smaller risk unit and fewer slots is the only scenario that keeps the
drawdown below the live limit while remaining positive. That is a
**post-observation** result, so it is not promoted. The pre-registered next
step is paper-forward at 0.5 % / 3 slots, with no live promotion.

## 5. Verdict
- **Root cause:** positive raw expectancy was destroyed by a real early
  drawdown cluster at both 2 % and 3 % risk; the 15 % drawdown guard then
  correctly blocked the recovery. This is a risk-sizing / window-stability
  failure, not a stop-execution, timestamp or leader-join defect.
- **Adaptive / Adaptive Pro:** **PAPER_ONLY**. Do not change live defaults and
  do not promote from this diagnostic.
- The 0.5 % / 3-slot scenario must be forward-tested before any approval.

Artifacts (post-R03): `adaptive_root_binance_8x12000.json`,
`adaptive_root_binance_8x3000.json`, `adaptive_root_gate_8x3000.json`.
