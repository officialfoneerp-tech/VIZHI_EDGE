# STRATEGY ENGINEERING — S&D V1/V2 and Adaptive

Date: 2026-12-04 · Branch `recovery/production-v2` · production untouched

## 1. What was extended
The earlier 3,000-bar replay was extended in three ways:

1. **Funding costs are now included.** Gate.io settled funding is fetched for
   every pair and charged per trade: a long pays a positive rate, a short
   receives it, settlements after entry and at/before exit only. 375 events
   per pair were available for the 3,000-bar window. No funding data → zero,
   reported rather than guessed.
2. **A second, longer window was run** — 8 pairs × 5,000 × 1h (~7 months),
   same costs, fills and exits.
3. **Live rules were swept**, never tuned on the reported window: entry at
   near edge instead of mid, tighter/wider stops, TP 1.5/3.0, ADX filters,
   zone-score gate, slower trend EMA, long-only. Adaptive's leader-ADX
   threshold was tested at 35 (shipped), 30 and 25.

All results are in R after 0.07 %/side **and funding**. No rule was adopted
because no variant cleared the bar: positive over the full window **and** both
chronological halves.

## 2. Baseline with funding

| Strategy | Window | n | Win | Expectancy | Net | PF | Max DD | Funding charged |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| S&D V1 | 20 pairs × 3,000 | 177 | 30.5 % | **−0.2119 R** | −37.50 R | 0.727 | −42.89 R | +0.043 R |
| S&D V2 | 20 pairs × 3,000 | 59 | 37.3 % | **−0.1597 R** | −9.42 R | 0.772 | −14.40 R | +0.056 R |
| Adaptive | 20 pairs × 3,000 | 68 | 58.8 % | **+1.0401 R** | +70.73 R | 3.350 | −5.38 R | +0.405 R |
| S&D V1 | 8 pairs × 5,000 | 153 | 31.4 % | **−0.2110 R** | −32.28 R | 0.733 | −41.02 R | +0.039 R |
| S&D V2 | 8 pairs × 5,000 | 46 | 45.7 % | **+0.0246 R** | +1.13 R | 1.039 | −9.41 R | +0.012 R |
| Adaptive | 8 pairs × 5,000 | 49 | 57.1 % | **+0.9826 R** | +48.15 R | 3.129 | −7.56 R | +0.097 R |

Funding is small per trade but material to the honest result: V1's short book
receives funding, long pays; the aggregate is +0.04 R over 177 trades.

### Extended halves and regimes (8 pairs × 5,000)
| Strategy | 1st half | 2nd half | Up | Down | Flat |
|---|---:|---:|---:|---:|---:|
| S&D V1 | −0.211 R | −0.211 R | −0.224 R | −0.122 R | −0.347 R |
| S&D V2 | −0.280 R | +0.329 R | −0.203 R | +0.340 R | −0.253 R |
| Adaptive | **+1.476 R** | **+0.509 R** | +1.227 R | +0.836 R | +2.532 R |

V2's full-window figure is only positive because the second half is positive;
it loses in the first half and in two of three regimes. That is not a repaired
strategy. Adaptive is positive in both halves and all three regimes.

## 3. S&D V1 sweep (8 pairs × 3,000, funding excluded from the variant run)
| Variant | n | Win | Expectancy | PF | 1st half | 2nd half |
|---|---:|---:|---:|---:|---:|---:|
| baseline | 83 | 30.1 % | −0.272 R | 0.66 | −0.273 | −0.271 |
| entry at near edge | 142 | 33.8 % | −0.240 R | 0.67 | −0.207 | −0.273 |
| TP 1.5× ATR | 85 | 37.6 % | −0.289 R | 0.60 | −0.253 | −0.323 |
| TP 3.0× ATR | 81 | 27.2 % | −0.257 R | 0.69 | −0.225 | −0.289 |
| ADX ≥ 20 | 27 | 37.0 % | −0.084 R | 0.88 | **+0.472** | **−0.600** |
| zone score ≥ 65 | 44 | 27.3 % | −0.358 R | 0.57 | −0.189 | −0.526 |
| trend EMA 100 | 102 | 32.4 % | −0.198 R | 0.74 | −0.017 | −0.380 |
| stop 0.5× ATR | 66 | 28.8 % | −0.119 R | 0.86 | −0.052 | −0.186 |
| near + stop 0.5 + ADX 20 | 54 | 35.2 % | +0.008 R | 1.01 | +0.461 | −0.446 |
| near + stop 0.5 + ADX 20 + EMA100 | 80 | 36.3 % | +0.110 R | 1.15 | +0.647 | −0.427 |
| long-only | 40 | 30.0 % | −0.248 R | 0.69 | −0.129 | −0.368 |
| long-only + near + stop 0.5 | 67 | 29.9 % | −0.185 R | 0.78 | −0.151 | −0.218 |

Only the ADX-filtered combinations go positive on the full sample, and every
one of them reverses in the second half. This is the signature of a filter
fitted to one market phase, not an edge. **Not adopted.**

## 4. S&D V2 sweep (8 pairs × 3,000)
V2's scorer/gate changes did not alter its trades: entry_near, TP 1.5, TP 3.0,
ADX 20 and zone-score 65 all produced the identical 25 trades / +0.310 R that
the 8-pair baseline produced. Widening the stop to 1.0× ATR cut expectancy to
+0.112 R. The 20-pair baseline is **negative**, and the 5,000-bar run is
positive only in its second half. **Not adopted.**

## 5. Adaptive low trade frequency — measured, not guessed
At each of 2,750 bars per pair the real `_setup()` found:

| Pair | Raw setups | Blocked by leader ADX | Blocked by direction | Allowed |
|---|---:|---:|---:|---:|
| BTC | 19 | 14 | 0 | 5 |
| ETH | 24 | 16 | 0 | 8 |
| SOL | 20 | 14 | 0 | 6 |
| XRP | 17 | 11 | 1 | 5 |
| **Total** | **80** | **55** | **1** | **24** |

The setup detector is not starved. The shipped leader filter rejects 55 of 80
because BTC 4h ADX is below 35 on ~73 % of bars (median 26.4). The current
forward market (ADX 32.9) is correctly flat.

A/B on the same 8 pairs and costs:
| Leader ADX | n | Win | Expectancy | PF |
|---|---:|---:|---:|---:|
| **35 (shipped)** | **30** | **53.3 %** | **+0.845 R** | **2.69** |
| 30 | 33 | 48.5 % | +0.668 R | 2.20 |
| 25 | 50 | 48.0 % | +0.640 R | 2.12 |

Lowering the threshold buys trades and loses expectancy/PF. The documented
frequency is the price of the filter, not a defect. **No change adopted.**

## 6. Verdict
| Strategy | Status |
|---|---|
| S&D V1 | **NOT REPAIRED — negative in every robust cut.** Paper only; retire from real money. |
| S&D V2 | **NOT REPAIRED — unstable, first half and two regimes negative.** Paper only. |
| Adaptive | **Positive replay in both windows, both halves, all regimes; paper-only candidate** until a forward record with enough elapsed time and trades exists. |

No live rule, risk default or real-money switch was changed. Replacing V1/V2
with Adaptive, or retiring them, is an owner decision.
