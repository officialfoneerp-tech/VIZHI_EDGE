# GOLD & OIL — EXTENDED INDEPENDENT VALIDATION

Date: 2026-12-05 · branch `recovery/production-v2` · research only

Tool: `tools/gold_oil_lab.py --cached` · evidence `gold_oil_halves.json`
Rule (unchanged, fixed before any run): Donchian-20 high/low breakout in the
direction of EMA50 vs EMA200, stop 3 %, target 10 %, 0.07 %/side, next-bar
execution, stop checked before target.

## 1. Two venues, actual contracts (not proxies)

| Venue | Instrument | Bars | Window | Buy & hold | n | Expectancy | PF | Total R |
|---|---|---|---:|---:|---:|---:|---:|---:|
| Gate.io | XAU/USDT:USDT | 1,946 | 2026-01 → 2026-12 | −19.3 % | 9 | **+0.879 R** | 2.51 | +7.9 R |
| Gate.io | CL/USDT:USDT | 1,311 | 2026-04 → 2026-12 | −24.0 % | 17 | **+0.545 R** | 1.89 | +9.3 R |
| Binance | PAXG/USDT (gold token) | 3,704 | 2025-03 → 2026-12 | +21.1 % | 23 | **+1.026 R** | 2.88 | +23.6 R |
| Binance | XAU/USDT:USDT | 2,150 | 2025-12 → 2026-12 | −11.6 % | 15 | **+0.398 R** | 1.57 | +6.0 R |
| Binance | CL/USDT:USDT | 1,484 | 2026-04 → 2026-12 | −16.7 % | 19 | **+0.378 R** | 1.57 | +7.2 R |

All five are positive on both venues and for both instruments. The rule is
symmetric (it takes the short side too), which is why it profits while gold and
oil *fell* over these windows — that is the mechanism working, not a bias
toward the sample.

## 2. Stability checks

| Instrument | 1st half | 2nd half | Positive quarters | Doubled cost exp / PF |
|---|---:|---:|---:|---|
| Gate XAU | +4.48 R | +3.43 R | 3 / 4 | +0.833 R / 2.37 |
| Gate CL | +0.29 R | +8.98 R | 3 / 3 | +0.499 R / 1.77 |
| Binance PAXG | +14.49 R | +9.11 R | 5 / 7 | +0.979 R / 2.72 |
| Binance XAU | +1.34 R | +4.63 R | 3 / 4 | +0.351 R / 1.48 |
| Binance CL | **−0.75 R** | +7.94 R | 3 / 3 | +0.332 R / 1.48 |

- **Doubled cost: all five survive** (PF 1.48–2.72), which is the gate that
  killed the momentum and carry candidates.
- Both halves positive in 4 of 5; Binance CL is negative in its first half.
- Every instrument has at least 3 positive quarters, but the windows are only
  3–7 quarters long.

## 3. What still blocks promotion

Sample size is the binding constraint: **n = 9–23 trades**. Nothing else in the
screen fails, but 9 trades cannot distinguish an edge from luck, and the two
shortest histories (Gate XAU from January, Binance CL from April) exist only
because those contracts were listed then.

Residual, unchanged:
- contract rollover and session gaps are not modelled;
- no forward record;
- the gold *token* (PAXG) is a proxy and is kept separate from the XAU perp on
  purpose rather than merged into one "gold" result.

## 4. Verdict

**PAPER_ONLY — strengthened but not promoted.** The candidate now passes the
doubled-cost gate and is positive on two independent venues and for both
instruments, which is more than any crypto candidate achieved. It cannot be
promoted on 9–23 trades, and no parameter was changed to increase the sample.
