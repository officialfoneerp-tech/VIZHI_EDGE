# V25-H3-VOLSHOCK-REVERSAL — Pre-Registration (2026-12-23, research-only)

**Trial ID:** `V25-H3-VOLSHOCK-REVERSAL`
**Parent/family:** NEW — event-driven volume-confirmed 1h shock short-term
reversal / liquidity provision (distinct from H4 range mean reversion and all
rejected families)
**Owner approval:** 2026-12-23 owner instruction "Start V25 Research Reset" (research-only; no promotion/deployment/live trading)
**Status:** `APPROVED_TO_RUN` (research-only)
**Pre-registration commit:** recorded after this commit in
`research/external_tech/evidence/v25/prereg/PREREGISTRATION_COMMIT.json` before
any validation market data is fetched.
**Cumulative trial count:** 110 (107 through V24-T4 + 3 V25 hypotheses).

## 1. Hypothesis and mechanism

**Falsifiable hypothesis:** On the fixed unseen 12-pair Binance USD-M perpetual
universe, 1h price shocks >=3 rolling return standard deviations accompanied by
quote volume >=2x the prior 30-bar median reverse over the next 4 hours after
7 bps/side fees and settled funding, producing positive net PnL on both sides
and in both chronological halves.

**Mechanism / evidence:** Bianchi, Babiak & Dickerson (2022), "Trading volume
and liquidity provision in cryptocurrency markets", *Journal of Banking &
Finance* 142 (Riksbank Working Paper 413): short-term reversal / liquidity
provision returns concentrate in lower-activity pairs; panel interaction of
lagged returns with trading volume contains predictive information, consistent
with inventory risk and adverse selection. Zaremba (2021), "Up or down?
Short-term reversal, momentum, and liquidity effects in cryptocurrency markets"
(ScienceDirect S1057521921002349) provides background on short-term reversal
and liquidity effects. Shen et al. (2022) and Wen et al. (2022) note intraday
patterns change around jumps, liquidity and volatility. The exact 3σ/2x-volume
thresholds and 4h hold are fixed ex ante, not tuned; academic evidence is
supportive context, not a proof of this exact rule.

**Why not a duplicate:** H4 range mean reversion fades a range/EMA-location
state (no volume event); this is an event-driven 1h volatility + volume shock
with fixed 4h hold. H5 volatility-contraction breakout trades continuation after
low volatility; this trades contrarian after volatility/volume expansion. M1-M3
are multi-hour/day momentum; H6/CARRY are funding carry; SD/Adaptive/Donchian are
zones/filters/breakouts; DERISK/CORR-0.8/XASSET/V5-BUDGET are risk overlays;
V19/V20/V21/V24 are guards/exit changes on existing strategies; V24-T3 is a +1R
scale-out. This rule has no stop/target/scale-out, no regime gate and no funding
signal.

## 2. Data and window

Universe, data-quality, funding completeness, costs, causality and window are
locked in `V25_COMMON_PROTOCOL.md` and `UNIVERSE_AUDIT_V25.json`. Required
columns per pair/bar: open, high, low, close, base volume, quote_volume (USDT
quote-asset volume from Binance klines). Validation history from listing provides
the 30 closed-bar warm-up; evaluation entries only from the fixed window.

## 3. Fixed rule (exactly one variant; no grid)

1. Bars are closed 1h UTC bars stamped by open time `t`; bar `t` is known at
   `t+1h`. For each pair and each bar `t` with sufficient history (30 prior
   bars), define:
   - `r_t = close_t / close_{t-1} - 1` (close-to-close 1h return);
   - `sigma_t = population std (ddof=0)` of the 30 returns
     `r_{t-30}, ..., r_{t-1}` (all strictly before `t`);
   - `V_t = quote_volume_t` (USDT quote volume of bar `t`);
   - `M_t = median(quote_volume_{t-30}, ..., quote_volume_{t-1})` (30 bars
     strictly before `t`).
   Skip if any required prior bar is invalid or `sigma_t <= 0`.
2. **Event:** `abs(r_t) >= 3.0 * sigma_t` AND `V_t >= 2.0 * M_t` (inclusive).
3. **Trade:** direction = `-sign(r_t)` (contrarian). Enter at open of bar
   `t+1`; hold 4 hours; exit at open of bar `t+5`. No stop, no target, no
   trailing exit. Entry timestamps must be `>= 2025-01-06T01:00:00Z` and exit
   timestamps `<= 2026-12-22T00:00:00Z`. Warm-up bars before entry start are
   used only for rolling features.
4. **Cooldown / capacity:** after an entry in pair P at time T, ignore further
   events in P whose entry time is `< T + 24h` (so same-pair trades never
   overlap). At any bar open, keep existing positions; if new signals would
   make active positions exceed 12, accept new entries in ascending pair symbol
   order until 12, skip excess (logged). Each active position has signed weight
   ±1/12 portfolio notional; total gross <=1.0, no leverage.
5. **Costs/funding:** 7.0 bps/side on entry and exit notional. For every settled
   funding event with `entry_ms < funding_ts <= exit_ms`, apply `-w * rate`
   (long pays positive funding, short receives it). Missing required 8h funding
   bucket or bar fails G1. No spot leg/short spot.
6. **Benchmarks:** (i) `NO_TRADE` flat 0. (ii) `BUY_HOLD` equal-weight long all
   12 pairs, entry `2025-01-06T00:00Z` open, exit `2026-12-22T00:00Z` open,
   7 bps/side, all settled funding. (iii) `CONTINUATION`: identical events,
   cooldown, capacity, sizing, entries/exits, costs and funding as H3, but
   direction = `sign(r_t)` (trade in the shock direction).

## 4. Costs and fixed gates

Common protocol/gates G1-G10 in `V25_COMMON_PROTOCOL.md` apply unchanged.
Trial-specific:
- G2: >= 100 closed trades; total net return > 0; mean net PnL per closed trade
  > 0 at 1x.
- G3: PF on net closed-trade PnL >= 1.10.
- G4: 2x/3x fees net return > 0 and PF > 1.00 on same trades.
- G5: both chronological halves net PnL > 0; >=5/8 quarters positive; max
  quarter <=50% of total net PnL. Daily/bucket attribution follows
  `V25_COMMON_PROTOCOL.md` §6: components assigned to UTC date of bar timestamp
  (final-boundary exit costs to 2026-12-21 bucket); G2/G3/G6 use closed-trade
  net PnL sums.
- G6: >=100 closed trades; long and short subsets each net PnL > 0 and each
  >=20% of trades; no single pair >35% of total net PnL.
- G7: daily MTM Sharpe > 0 and > `BUY_HOLD` and `CONTINUATION`; stationary
  block-bootstrap P(maxDD>=15%) <=0.10 at 1x gross; P(DD>=10%) reported; exact
  daily PnL/NAV definitions in protocol §6.
- G8: BH q<=0.10 across 3 V25 hypotheses; DSR>=0.95 with n_trials=110 and the
  seven named trial-Sharpe streams; CSCV cross-candidate PBO<=0.20 exactly as
  defined in protocol G8.
- G9: clean-room reproduction exact counts and net/funding within +/-0.5 pp.

## 5. Rollback and safety

Research-only; no strategy/config/risk/paper-state/service/production change.
Rollback: revert V25 commits; no production impact. No real-money orders, no
API keys, no paid credits; native Free Unlimited CLI only for AI research/review.
