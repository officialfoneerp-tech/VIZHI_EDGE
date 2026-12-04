# STRATEGY HYPOTHESES V3 (pre-registered)

Date: 2026-12-04 · rules fixed BEFORE the run; results are appended, not tuned

Everything already rejected is listed in `STRATEGY_TRIAL_LEDGER.md`
(SD-V1/V2/U, trend continuation, M1-M3 momentum, H4 range mean reversion,
H5 volatility breakout, SD-RJ rejection). None of those families is retested
here. Each hypothesis below has a different economic driver.

## H6 — Funding carry (RUN)

**Claim.** Perp funding is a carry paid between longs and shorts. When it is
positive, a short is paid to hold; the edge is the carry, not a price forecast.

**Rules (fixed before the run).**
- Universe: the twelve unseen pairs of the walk-forward.
- Direction at settlement t: `-sign(funding_rate_at_t)`.
- Entry: first 1h OPEN strictly after t (rate known at t; next open is the
  earliest executable price).
- Exit: open 8h later. Time exit only, no stop, no compounding.
- Costs: 0.07 % per side (0.14 % round trip).
- Filter: |rate| >= 0.01 % per 8h. Unfiltered is only a sensitivity.
- Reject unless aggregate net expectancy > 0 on **both** venues.

**Result** (`docs/recovery/funding_carry_h6.json`):

| Venue | n | Gross / trade | Net / trade | PF | Win rate |
|---|---:|---:|---:|---:|---:|
| Binance | 7,678 | +0.108 % | **-0.032 %** | 0.963 | 48.1 % |
| Gate.io | 5,247 | +0.055 % | **-0.085 %** | 0.901 | 48.0 % |

**Verdict: REJECT.** The carry itself is positive in gross terms - the
economic effect is real - but at 0.07 %/side the round trip costs more than one
8h funding interval pays. This is a fee-dominance result, not a claim that
funding is uninformative: a maker/rebate execution or a longer hold could
change the arithmetic, and that is a *new* pre-registered trial, not a tweak of
this one.

## H7 — Liquidation-cascade reversal (NOT TESTED: data unavailable)

**Claim.** Forced liquidations overshoot; the reversal is driven by leverage
flushing, not by price patterns.
**Blocked:** needs open-interest / liquidation prints per bar. The cached
dataset has OHLCV + funding only. Recorded as BLOCKED rather than approximated
from candles (approximating liquidations from wicks would be the same test as
H4/H5, already rejected).

## H8 — Session/liquidity asymmetry (NOT TESTED)

**Claim.** The same trend signal has different expectancy when it triggers in
the Asia session vs the US close, because the marginal liquidity differs.
**Why not run now:** it needs an intraday session split on a *fixed* rule set,
and the only fixed rule set available (Adaptive) already failed venue
robustness. Running it on a strategy that is not venue-stable would measure the
session effect through a confound. Prerequisite: a venue-stable base signal.

## H9 — Cross-venue lead-lag (NOT TESTED: data alignment)

**Claim.** One venue's move leads the other's by seconds to minutes; the edge
is latency/arbitrage, not prediction.
**Blocked:** the cached candles are 1h bars fetched per venue at different
times. A 1h lead-lag test on non-synchronised bars is not a test of this
hypothesis.

## Ledger rule

Only H6 was run. It was rejected on its pre-registered gate. No rejected
family was retried with new parameters, and no result here is presented as
evidence of profitability.
