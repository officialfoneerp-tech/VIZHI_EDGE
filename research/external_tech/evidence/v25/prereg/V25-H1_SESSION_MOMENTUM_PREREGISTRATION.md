# V25-H1-SESSION-MOMENTUM — Pre-Registration (2026-12-23, research-only)

**Trial ID:** `V25-H1-SESSION-MOMENTUM`
**Parent/family:** NEW — intraday time-of-day session momentum (not an existing VIZHI family)
**Owner approval:** 2026-12-23 owner instruction "Start V25 Research Reset" (research-only; no promotion/deployment/live trading)
**Status:** `APPROVED_TO_RUN` (research-only)
**Pre-registration commit:** recorded immediately after this commit in
`research/external_tech/evidence/v25/prereg/PREREGISTRATION_COMMIT.json` before
any validation market data is fetched.
**Cumulative trial count:** 110 (107 through V24-T4 + 3 V25 hypotheses).

## 1. Hypothesis and mechanism

**Falsifiable hypothesis:** On Binance USD-M alt perpetuals in the fixed unseen
validation universe, the sign of the first UTC hourly bar return (00:00-01:00)
positively predicts the sign of the last UTC hourly bar return (23:00-00:00) of
the same UTC day, net of 7 bps/side fees and settled funding, on both sides and
in both chronological halves.

**Mechanism / evidence:** Shen, Urquhart & Wang (2022), "Bitcoin intraday time
series momentum", *Financial Review* 57(2):319-344, DOI 10.1111/fire.12290:
first half-hour positively predicts last half-hour; strongest in high-volume/
volatility sessions; interpreted as liquidity provision rather than late-informed
trading. Wen, Bouri, Xu & Zhao (2022), "Intraday return predictability in the
cryptocurrency markets: Momentum, reversal, or both", *North American Journal of
Economics and Finance* 62:101733, DOI 10.1016/j.najef.2022.101733: intraday
momentum and reversal in BTC/ETH/LTC/XRP; timing strategy beats always-long/buy-
hold; patterns change around jumps, FOMC releases, liquidity, COVID. These
published results are supportive context, not proof for our hourly alt-perp
adaptation.

**Why not a duplicate:** no supply/demand zone, structure/BOS/quality filter
(SD-*), no Adaptive/regime/BTC-vol gate (ADP*, V24-T4), no EMA/trend continuation
(TREND), no multi-day momentum M1/M2/M3 (this is a 1-hour time-of-day session
effect), no range mean reversion H4 (no range state), no volatility-contraction
breakout H5 (no volatility formation), no funding carry H6/CARRY-8H/CARRY-7D
(signal is price, not funding; funding is only a cost), no Donchian Gold/Oil, no
portfolio risk overlay (DERISK/CORR-0.8/XASSET/V5-BUDGET), no C2/VOL funding-
tailwind/V19/V20/V21/V24 guard/exit rework. It is a single fixed new rule.

## 2. Data and window

Validation universe and data protocol are locked in
`V25_COMMON_PROTOCOL.md` and `UNIVERSE_AUDIT_V25.json`: 12 genuinely unseen
Binance USD-M USDT perpetuals (`STRK`, `ONDO`, `TAO`, `MEME`, `XLM`, `EGLD`,
`ETHFI`, `LDO`, `PENDLE`, `JTO`, `CKB`, `NOT` against USDT), 1h klines and
settled funding fetched only after the pre-registration commit. Fetch cutoff
`2026-12-22T00:00:00Z`; evaluation daily buckets `2025-01-06T00:00:00Z` through
`2026-12-22T00:00:00Z` (715 UTC days, 2025-01-06..2026-12-21); full listing
history is used only for causal warm-up/context, never for fitting.

## 3. Fixed rule (exactly one variant; no grid)

For every validation pair and each UTC day D from `2025-01-06` through
`2026-12-20` inclusive:
1. After the `D 00:00` UTC hourly bar closes at `D 01:00`, compute
   `d = sign(close_00 / open_00 - 1)`. If `d == 0`, no trade for that pair-day.
   Any missing/invalid required bar fails data-quality gate G1 (no gap tolerance;
   there is no skip-and-continue fallback).
2. Enter at the open of the same day's `D 23:00` UTC hourly bar in direction `d`
   (long if +1, short if -1). Exit at the open of `D+1 00:00` UTC bar (the close
   of the 23:00 bar; 1-hour holding period). No stop, no target, no trailing exit.
3. One position per pair per day; no overlapping same-pair positions; up to 12
   concurrent sleeves. Sizing: each active signal gets +1/12 or -1/12 of
   portfolio notional (signed direction); gross exposure = active_count/12 <= 1.0;
   no leverage. Signal at 01:00, entry 22 hours later, exit 1 hour later.
4. Fees: 7.0 bps/side on entry notional and exit notional (applied to each active
   sleeve). Funding: every settled funding event with
   `entry_ms < funding_ts <= exit_ms` (including the 00:00 UTC settlement at exit)
   is included fail-closed with cash flow `-w * rate` (long pays positive funding,
   short receives positive funding). Missing bar or unsettled 8h bucket fails G1.
5. Benchmarks (same evaluation window/daily buckets):
   - `NO_TRADE`: flat, daily return 0.
   - `BUY_HOLD`: equal-weight long all 12 pairs (1/12 each), enter at
     `2025-01-06T00:00Z` open, exit at `2026-12-22T00:00Z` open, 7 bps/side,
     all settled funding `(entry_ms, exit_ms]`.
   - `ALWAYS_LONG_SESSION`: same 23:00 entry / 00:00 exit, 1/12 sleeve per pair
     every day (both sides long), same costs/funding.

## 4. Costs and fixed gates

Common protocol and gates G1-G10 in `V25_COMMON_PROTOCOL.md` apply unchanged.
Trial-specific thresholds:
- G2: `n_closed_trades >= 100`; total net return > 0; mean net PnL per closed
  trade > 0 at 1x fees/funding.
- G3: PF on net closed-trade PnL (gross positive net PnL / |gross negative net
  PnL|) >= 1.10.
- G4: 2x/3x fees: net return > 0 and PF > 1.00 on the same trades.
- G5: both chronological halves net PnL > 0; >= 5/8 calendar quarters positive;
  max quarter <= 50% of total net PnL. All daily/bucket/halves/quarters PnL use
  the exact daily PnL equations/attribution in `V25_COMMON_PROTOCOL.md` §6:
  components assigned to UTC date of bar timestamp, exit-boundary costs assigned
  to the final bucket; G2/G3/G6 use closed-trade net PnL sums as defined in §6.
- G6: >=100 trades; long subset and short subset each net PnL > 0 and each >=20%
  of trades; no single pair >35% of total net PnL.
- G7: daily MTM Sharpe strictly > 0 and strictly > `BUY_HOLD` and
  `ALWAYS_LONG_SESSION`; block-bootstrap P(maxDD >=15%) <=0.10 at 1x gross;
  P(DD>=10%) reported; net return > `NO_TRADE` (0).
- G8: BH q<=0.10 across the 3 V25 hypotheses; DSR>=0.95; CSCV PBO<=0.20 as
  defined in the common protocol.
- G9: clean-room reproduction exact count, net/funding within +/-0.5 pp.

## 5. Rollback and safety

Files: research-only evidence/tools/tests under V25 branch. No changes to
strategies, `config.yaml`, risk limits, paper state/services, or production.
Rollback: revert V25 commit(s); no production impact. No real-money orders,
no API keys, no paid credits; only native `free-pi-cli` Free Unlimited models
for AI research/review.
