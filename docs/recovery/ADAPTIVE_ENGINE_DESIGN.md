# ADAPTIVE ENGINE DESIGN — implemented, not aspirational

Date: 2026-12-04

## 1. Setup path
`AdaptiveStrategy` (subclass of `SupplyDemandPro`) evaluates one pair at a time
on the last closed bar:

1. **Regime** — `_regime()` reads a causal higher-timeframe read: price versus
   a 200-period EMA and the EMA's 50-bar slope. Labels: `TREND_UP`,
   `TREND_DOWN`, `RANGE`, `TRANSITION`.
2. **Structure** — pivots (`pivot_left/right`, swing length 15) give
   `BULLISH`, `BEARISH`, `NEUTRAL`.
3. **Liquidity** — a sweep of a prior swing high/low within
   `sweep_lookback_bars`.
4. **Breakout/retest** — close beyond a 20-bar extreme and the retest level.
5. **Mode choice** — `BREAKOUT_RETEST`, `LIQUIDITY_REVERSAL`,
   `RANGE_SWEEP_REVERSAL`, otherwise trend pullback. The two reversal modes are
   in `DEFAULT_DISABLED_MODES`; a setup of a disabled mode is dropped, never
   relabelled.
6. **Score** — 0–100 from trend/regime, structure, sweep/breakout, momentum,
   relative volume and reward:risk. `min_trade_score` 82, strong 90.
7. **Leader filter** — BTC/USDT higher-timeframe ADX(14) ≥ 35 and direction
   over 168 × 1h bars must agree with the side. If the leader cannot be read,
   no trade.
8. **Risk** — stop is anchored to the sweep/structure extreme plus
   `stop_buffer_atr`, capped by `max_stop_loss_percent`; TP defaults to
   `tp_r_multiple` 2.6 where structure does not set a level.

All reads are causal; the engine passes only closed bars.

## 2. Execution
- Live: the setup is a resting limit order at the reported level; the engine
  TTL cancels it if unfilled (`resting_orders_ttl_only = True`).
- Paper: `_paper_fill` replays the same resting-order rule over the TTL window,
  enters at the reported level, and skips a setup whose own bar already ran the
  stop. Stop is checked before target.
- One trade per setup, cooldown after exit, max fills per zone.

## 3. Current measured behaviour
- 20 pairs × 3,000 bars: **68 trades**, 58.8 % win, **+1.040 R**, PF 3.35,
  max DD −5.38 R, funding charged.
- 8 pairs × 5,000 bars: **49 trades**, 57.1 % win, **+0.983 R**, PF 3.13.
- Both chronological halves and up/down/flat regimes positive.
- Frequency: 80 raw setups in 11,000 bars; 55 blocked by leader ADX, 1 by
  direction, 24 allowed. The low trade count is the filter, not a stalled loop.
- A/B: leader ADX 35 (+0.845 R, PF 2.69) beats 30 (+0.668, 2.20) and 25
  (+0.640, 2.12) on the same 8 pairs and costs.

## 4. What is deliberately NOT built
- No machine learning, RL, neural network or unvalidated confidence score.
- No automatic parameter rewriting from recent P&L.
- No unified multi-strategy router. The live engine runs the account's saved
  strategy plus management of any positions it already owns.
- No automatic promotion. Adaptive remains paper-only until a forward record
  exists and the owner approves.

## 5. Known failure conditions
- A sustained low-ADX market produces no trades (by design; current BTC ADX
  32.9 is below 35).
- Sudden volatility/liquidity gaps can fill a resting order at a worse price
  than the replay's close-through assumption.
- The 3,000/5,000-bar windows are not a full market cycle.
