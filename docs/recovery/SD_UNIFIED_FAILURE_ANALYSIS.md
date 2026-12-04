# SUPPLY & DEMAND UNIFIED — FAILURE ANALYSIS AND REDESIGN TEST

Date: 2026-12-04 · research only · not registered or routed

## 1. Known failure conditions
The earlier 8-pair × 5,000-bar funded replay had:

- 46 trades, 45.7 % win, +0.0246 R raw, PF 1.039, first half negative;
- almost all profit in the down regime;
- losses in the up and flat regimes;
- the near-edge entry filling into continuation rather than a reversal;
- doubled costs turning the result negative.

These are structural symptoms, not a missing indicator: a symmetric zone
retest assumes the same behaviour in trend and range, and the losing up-regime
longs show that assumption is false.

## 2. Tested redesign: down-regime-only
A real redesign hypothesis was registered: **trade the same zone/structure
engine only when the measured market regime is down**. No parameter was
changed. It was tested on independent extended datasets with actual strategy
code, funding and OHLC stops.

| Dataset | Variant | n | Win | Expectancy | PF | Portfolio return | Max DD |
|---|---|---:|---:|---:|---:|---:|---:|
| Binance 8 × 3,000 | All signals | 30 | 33.3 % | −0.259 R | 0.658 | −11.48 % | −16.14 % |
| Binance 8 × 3,000 | Down-only | 11 | 18.2 % | −0.835 R | 0.099 | −15.01 % | −16.76 % |
| Gate.io 8 × 3,000 | All signals | 27 | 40.7 % | +0.029 R | 1.042 | +1.61 % | −13.09 % |
| Gate.io 8 × 3,000 | Down-only | 8 | 37.5 % | −0.258 R | 0.630 | −4.36 % | −11.07 % |

**REJECTED.** The down-only redesign did not improve either independent
dataset; on Binance it was substantially worse. The earlier down-regime
concentration was sample-specific and does not survive independent data.

## 3. What would be required next
Do not repackage the same zone retest with another filter. A credible new
hypothesis needs a different economic mechanism, for example:
- a confirmed rejection candle after the zone tap (the current near-edge limit
  fill cannot verify rejection);
- explicit funding/regime carry, tested without using the same sample that
  selected it;
- a portfolio-level allocation model, not another entry rule.

Any such candidate must pass the same pre-registered gates and independent
holdout. Until then, Unified remains **REJECTED / PAPER_ONLY**, not routed.

Artifacts: `/tmp/ve/sd_unified_binance_8x3000.json`,
`/tmp/ve/sd_unified_gate_8x3000.json`; raw candles remain outside git.
