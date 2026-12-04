# ADAPTIVE — WHY IT TRADES SO LITTLE

Date: 2026-12-04 · real `AdaptiveStrategy._setup()` + `market_allows()` · 4 pairs × 3,000 × 1h

Tool: `tools/adaptive_frequency.py`. It asks the shipped setup detector and the
shipped leader filter at every bar in the same 250-bar frame the engine uses.
It does not invent a second rule.

| Pair | Bars | Raw setups | Blocked by leader ADX | Blocked by direction | Allowed |
|---|---:|---:|---:|---:|---:|
| BTC/USDT | 2,750 | 19 | 14 | 0 | 5 |
| ETH/USDT | 2,750 | 24 | 16 | 0 | 8 |
| SOL/USDT | 2,750 | 20 | 14 | 0 | 6 |
| XRP/USDT | 2,750 | 17 | 11 | 1 | 5 |
| **Total** | **11,000** | **80** | **55** | **1** | **24** |

All raw setups were `BREAKOUT_RETEST`; the two disabled reversal modes never
appear (they are dropped before this count). BTC 4h ADX is below 35 on ~73 % of
bars (p50 **26.4**, p95 **59.3**), so the filter is the binding constraint, not
the setup detector.

## Interpretation
- The strategy is not broken or silently failing: 80 genuine setups existed.
- It trades ~24 of them (30 %), which is why 20 pairs over 3.5 months produced
  only 68 trades. This is deliberate selectivity, not a bug.
- Lowering `min_leader_adx` is a testable lever: `adaptive_ab.py` now runs
  `adx_30` and `adx_25` against the shipped 35 on identical candles/costs. A
  lower threshold is only acceptable if it improves expectancy in **both**
  chronological halves; more trades alone are not an improvement.
- The current live market (BTC ADX 32.9) is below 35, so the forward book is
  correctly flat. This is not a stalled engine.
