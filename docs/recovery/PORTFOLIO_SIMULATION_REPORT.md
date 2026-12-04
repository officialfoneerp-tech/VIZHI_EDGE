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
`backtest_crypto_20pairs_funding.json`. Entries are processed chronologically;
a trade is skipped when the book is full, same-side cap is reached, the pair is
already open, or risk/margin sizing cannot produce a valid notional. Existing
positions are never force-closed to make room. Equity compounds, and drawdown is
measured on portfolio equity.

## 2. Results
| Portfolio | Closed | Final equity | Return | Max DD | Rejections |
|---|---:|---:|---:|---:|---|
| Adaptive only | 46 | **$236.85** | **+136.85 %** | **−5.96 %** | 22 same-side |
| S&D V1 only | 155 | $44.03 | **−55.97 %** | −59.33 % | 22 same-side |
| V1 + V2 + Adaptive | 193 | $98.98 | **−1.02 %** | −40.65 % | 79 same-side, 32 same-pair |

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
| V1+V2+Adaptive | 2 % (default) | 5 | $98.98 | −1.02 % | −40.65 % | 193 |
| V1+V2+Adaptive | **5 %** | 8 | **$69.76** | **−30.24 %** | **−67.63 %** | 151 |
| V1+V2+Adaptive | **10 %** | 10 | $115.19 | +15.19 % | −62.28 % | 89 |
| Adaptive only | 2 % | 5 | $236.85 | +136.85 % | −5.96 % | 46 |
| Adaptive only | 5 % | 8 | $361.35 | +261.35 % | −13.82 % | 35 |
| Adaptive only | 10 % | 10 | $306.98 | +206.98 % | −15.22 % | 21 |

**Non-monotonic and sample-thin.** A 5 % book doubled the losing strategies'
damage (−67.6 % DD) while Adaptive's headline improved mostly by taking fewer,
larger trades. That is not evidence for aggressive defaults. **Recommendation:
keep 1–2 % per trade and the 10 % total-stop-risk cap; do not raise defaults.**
