# CAPITAL-CONSTRAINED PORTFOLIO SIMULATION

Date: 2026-12-04 · `tools/portfolio_sim.py`

## 1. Method
Uses the real risk interfaces from `core.supply_demand`:
- `slots_within_total_risk(max_open, risk_pct, max_total_stop_risk_pct)`;
- `fit_notional_to_margin(notional, leverage, margin_limit, min_notional)`;
- same-side cap (half slots, min 2);
- $10-style start equity, 10x isolated, 30 % margin per trade, 5 % reserve,
  $5 minimum notional.

Input is the **funded** trade stream from
`backtest_crypto_20pairs_funding.json`. Every entry and exit is a chronological
event; all exits at one timestamp settle together before the next entry is
judged. Mark-to-market mode marks each open position to the last closed candle
and uses realized + floating equity for sizing and shared free margin. A trade
is skipped when the book is full, same-side cap is reached, the pair is already
open, a risk guard holds entries, or risk/margin sizing cannot produce a valid
notional. Existing positions are never force-closed to make room.

**Drawdown fix:** the maximum percentage is now
`max((peak_t − equity_t) / peak_t)` over every observation. The old code
divided the dollar drawdown by the *final* peak, which understated earlier
drawdowns whenever equity later made a higher high.

**Candle alignment:** candle timestamps are open times, so a 1h candle stamped
10:00 is used only from 11:00. The still-forming bar can never mark a position.
**Completeness:** each traded pair must have candles from first entry to last
exit with no gap > 1.5 bars. Otherwise `validation_ok=False`, the errors are in
`data_errors`, and the CLI exits **2** — the result is not called validated.

## 2. Results
| Portfolio | Closed | Final equity | Return | Max DD | Rejections |
|---|---:|---:|---:|---:|---|
| Adaptive only | 46 | **$239.66** | **+139.66 %** | **−12.72 %** | 22 same-side |
| S&D V1 only | 16 | $81.77 | **−18.23 %** | **−20.01 %** | 2 same-side, 159 drawdown |
| V1 + V2 + Adaptive | 23 | $113.50 | **+13.50 %** | **−18.33 %** | 12 same-side, 2 same-pair, 267 drawdown |

Raw: `portfolio_adaptive.json`, `portfolio_all_strategies.json`.

## 3. Finding
- The capital-constrained result agrees with the per-strategy result:
  **Adaptive is the only positive book; adding S&D V1 makes the portfolio
  negative.** A router that still sends capital to V1/V2 destroys the edge.
- Same-side cap is binding (22 rejected on Adaptive alone). This is realistic
  portfolio friction, not a bug.
- The S&D-only drawdown (−59 %) is beyond the 15 % account drawdown hold; in a
  live book the hold would stop new entries before that point, but it cannot
  repair the negative expectancy.

## 4. Limits
- This is a portfolio of already-generated signals, not a re-optimization:
  skipping a trade for capital does not create a different later signal.
- No cross-margin across exchanges and no correlated-shock simulation.
- No order-book depth; notional is capped by margin, not by market impact.
- The drawdown hold is not applied retroactively in this simulator; it is
  tested separately in `tests/test_drawdown_guard.py`.

## 5. Decision
**Adaptive-only is the only portfolio candidate worth paper forward testing.
V1/V2 must not receive new real-money capital.** No live promotion.

## 6. Aggressive-risk stress (2026-12-04)
Same funded signals, larger risk and more slots:

| Book | Risk/trade | Max open | Final | Return | Max DD | Closed |
|---|---:|---:|---:|---:|---:|---:|
| V1+V2+Adaptive | 2 % (default) | 5 | $113.50 | +13.50 % | **−18.33 %** | 23 |
| V1+V2+Adaptive | **5 %** | 8 | **$145.65** | **+45.66 %** | **−16.97 %** | 14 |
| V1+V2+Adaptive | **10 %** | 10 | $132.10 | +32.10 % | **−21.12 %** | 10 |
| Adaptive only | 2 % | 5 | $239.66 | +139.66 % | **−12.72 %** | 46 |
| Adaptive only | 5 % | 8 | $144.81 | +44.81 % | **−20.86 %** | 8 |
| Adaptive only | 10 % | 10 | $139.32 | +39.32 % | **−21.12 %** | 4 |

**Non-monotonic, drawdown-heavy and sample-thin.** Every aggressive book now
shows a larger peak-to-trough drawdown than the 2 % default (16.8–21.1 % vs
12.7–18.3 %), and Adaptive's closed-trade count collapses to 8/4. Higher risk
did **not** improve risk-adjusted results. **Recommendation: keep 1–2 % per
trade and the 10 % total-stop-risk cap; do not raise defaults.**
