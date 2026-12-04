# ADAPTIVE / ADAPTIVE PRO — EXTENDED VALIDATION

Date: 2026-12-04 · actual `core/adaptive_strategy.py` · research only

## 1. Scope and naming
There is **no separate `AdaptiveProStrategy` class** in this branch. The
product label “Adaptive Pro” is the same engine/config family as `adaptive`
(see `STRATEGY_MASTER_PLAN_V3.md` and `STRATEGY_DISPOSITION.md`). This is the
validation of that executable family. No separate Pro promotion is implied,
and no strategy is registered or routed.

## 2. Method
- `tools/adaptive_validate.py` drives the real `AdaptiveStrategy` through
  `strategy_matrix.replay_pair()` on the extended manifest.
- 8 liquid USDT perps, 1h, next-bar fills, actual funding settlements,
  0.07 %/side, fixed risk interfaces and strict portfolio completeness.
- Binance: 20-pair manifest, first 8 pairs, 12,000 bars each.
- Gate.io: same 8 pairs, last 3,000 bars (public funding is only available for
  180 days; the 9,000-bar Gate run is inspection-only and is not used here).
- No parameter was changed after seeing these results.

## 3. Results
| Dataset | Raw n | Raw win | Raw exp R | Raw PF | Portfolio n | Return | Max DD |
|---|---:|---:|---:|---:|---:|---:|---:|
| Binance 8 × 12,000 | 126 | 35.7 % | +0.2045 | 1.293 | 7 | **−14.57 %** | −15.70 % |
| Gate.io 8 × 3,000 | 30 | 53.3 % | +0.8421 | 2.678 | 28 | **+67.05 %** | −11.13 % |

Funding audits: **0 errors** on both runs; all candle pairs complete, 0 gaps,
0 duplicates.

## 4. Interpretation
The raw signal stream is positive on both venues, but the capital-constrained
portfolio is not: Binance hits the 15 % peak-drawdown hold after seven closed
trades and rejects 118 later signals; Gate.io compounds to +67 % with an
11.13 % drawdown. That is **venue/window instability**, not a robust edge.
The Binance result is exactly what the drawdown guard exists to prevent: a
positive-looking raw expectancy cannot be promoted when the executable book
breaches the risk limit.

## 5. Decision
**PAPER_ONLY.** Keep Adaptive/Adaptive Pro paper-tested. Do not promote to
`APPROVED_FOR_LIVE` from this evidence. A longer forward record with positive
net performance and no guard breach is still required.

Artifacts: `adaptive_binance_8x12000.json`, `adaptive_gate_8x3000.json`,
`docs/recovery/exit_research_summary.json`.

## 6. Root-cause follow-up (identical 3k window)
On identical 8-instrument, last-3,000-bar windows both venues were positive:
Binance +43.52 %/DD 15.43 %, Gate +67.05 %/DD 11.13 %. The earlier Binance
−14.57 % came from the longer 12,000-bar window: raw +0.205R/PF 1.29, first
drawdown breach 2025-08-22 at 15.71 %, then **118 later raw signals averaging
+0.2925R** were held by the 15 % drawdown guard. The guard is correct; the
2 % risk unit is too large for the early loss cluster.

Conservative diagnostic (not live defaults): 0.5 % risk / 3 slots gives
**+10.84 % / DD 8.34 %** on the 12k window; 1 % risk / 3 slots is −15.22 % /
DD 16.11 %. The 0.5 % configuration is a paper-forward candidate, not a
promotion. Full details: `ADAPTIVE_ROOT_CAUSE.md`.
