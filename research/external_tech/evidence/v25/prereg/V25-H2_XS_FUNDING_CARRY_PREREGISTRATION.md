# V25-H2-XS-FUNDING-CARRY — Pre-Registration (2026-12-23, research-only)

**Trial ID:** `V25-H2-XS-FUNDING-CARRY`
**Parent/family:** NEW — single-venue cross-sectional funding-rate carry factor
(distinct from rejected single-asset time-series H6/CARRY-8H/CARRY-7D)
**Owner approval:** 2026-12-23 owner instruction "Start V25 Research Reset" (research-only; no promotion/deployment/live trading)
**Status:** `APPROVED_TO_RUN` (research-only)
**Pre-registration commit:** recorded after this commit in
`research/external_tech/evidence/v25/prereg/PREREGISTRATION_COMMIT.json` before
any validation market/funding history is fetched.
**Cumulative trial count:** 110 (107 through V24-T4 + 3 V25 hypotheses).

## 1. Hypothesis and mechanism

**Falsifiable hypothesis:** On the fixed unseen 12-pair Binance USD-M perpetual
universe, a weekly (7-day) cross-sectional long lowest-trailing-funding / short
highest-trailing-funding equal-weight factor (0.5 long + 0.5 short gross 1x,
weekly rebalance, 7 bps/side and all settled funding) produces positive net
portfolio return, PF>=1.10, positive halves/quarters, both legs positive, and
risk-adjusted improvement over NO_TRADE, BUY_HOLD and STATIC_LS.

**Mechanism / evidence:** Perpetual funding is the mechanism aligning perp and
spot prices; longs pay shorts when the perp trades above spot and longs receive
when perp is below spot (He, Manela, Ross & von Wachter, "Fundamentals of
Perpetual Futures", arXiv:2212.06888v5). Schmeling, Schrimpf & Todorov (2023),
"Crypto carry", BIS Working Paper 1087 (and *Management Science* DOI
10.1287/mnsc.2024.05069), document large, volatile crypto futures/perp carry
(up to 60% p.a.) tied to convenience-yield/trend-chasing leverage demand and
caution that high carry predicts later crashes. Cross-sectional funding context
is provided by PERP3 (International Review of Economics & Finance 2026,
S1059056026010816) and "What Funding Does to Crypto Factor Returns: Evidence
from Perpetual Futures" (SSRN 7736138); these are supporting context, not proof
of this rule. Open-source research: `hummingbot/hummingbot` (Apache-2.0,
`scripts/v2_funding_rate_arb.py`) implements cross-exchange funding-rate
arbitrage (not our single-venue cross-section); `Mykola-Quant/funding-rate-
carry-falsification` (MIT, HEAD 14a0aeda326b7693febd79226074de4a7fa79fce)
falsifies single-asset delta-neutral funding timing on BTC/ETH/SOL after
0.48% round-trip taker costs/basis risk (caution, not this cross-sectional
factor); `blitzcrieg1/sentinel-trader-research` (MIT, HEAD
f5d348e071ffcf524110d26a0bbb44b38a747aff) claims alt-perp delta-neutral carry
~10-20%/yr capacity-limited with no long live record (unverified);
`santzmr/funding-rate-arbitrage` (no license file shown; read-only evidence)
reports single-asset BTC carry -1.52% over 3.2y on 33 trades at taker fees.
No external code is copied or imported.

**Why not a duplicate:** H6/CARRY-8H/CARRY-7D are single-asset time-series
funding carries (one-settlement directional short-side carry) rejected for
fees/negative net. This is a cross-sectional long/short relative-value factor
across 12 pairs (long bottom 3 lowest funding, short top 3 highest funding,
weekly rebalance), not a single-asset carry. V24-T2 is a pair-centred funding
*gate* on a different strategy; C2/VOL funding tailwind and V19-IMP variants
are single-strategy selection overlays; V21/V24-T1/T3 are guards/exit changes;
none is a standalone cross-sectional carry factor. It has no supply-demand
zones, Adaptive/vol regime, trend/EMA, multi-day momentum, range mean reversion,
vol breakout, Donchian, risk overlay or scale-out.

## 2. Data and window

Universe, data-quality, funding completeness, costs, causality and window are
locked in `V25_COMMON_PROTOCOL.md` and `UNIVERSE_AUDIT_V25.json` (12 new unseen
pairs; data fetched only after the pre-registration commit; cutoff
`2026-12-22T00:00:00Z`; daily buckets `2025-01-06..2026-12-21` = 715 UTC days).

## 3. Fixed rule (exactly one variant; no grid)

1. **Decision times.** Mondays at `01:00 UTC`: first `2025-01-06T01:00Z`, last
   `2026-12-14T01:00Z`. At `01:00` the `00:00-01:00` hourly bar is closed, and
   all funding events through Monday `00:00` are settled/known.
2. **Signal.** For each pair compute the arithmetic mean of all settled funding
   rates with timestamps `prev_Monday 00:00:00Z <= ts < current_Monday 00:00:00Z`
   (7 calendar days, exactly 21 contiguous 8h grid buckets). Every one of the 21
   buckets must contain at least one settled funding event (dynamic 1h/4h/8h
   events are all included in the arithmetic mean; no fixed event count is
   assumed other than ≥1 per 8h bucket); otherwise the week's signal is invalid
   and fails G1 (fail-closed; no partial cross-section). Rank pairs ascending by
   `(mean_funding, symbol)`; lower symbol breaks ties. Long the 3 lowest-ranked
   (bottom 3); short the 3 highest-ranked (top 3). Each of the 6 legs gets signed
   weight ±1/6 portfolio notional: long total +0.5, short total -0.5, gross 1.0,
   net 0. No leverage, no levered/spot leg.
3. **Entry/exit.** Enter/rebalance at the open of Monday `02:00 UTC` bar (one
   full hour after decision; skip the 01:00 bar). Hold 7 days; exit/rebalance at
   open of next Monday `02:00 UTC` bar. Last rebalance exit is
   `2026-12-21T02:00Z` to flat. Weekly periods do not overlap. If any pair in
   the 12 is invalid/missing required signal data, the week is invalid and
   G1 fails (fail-closed; no partial cross-section).
4. **Costs/funding.** Fee on each Monday 02:00 rebalance:
   `0.0007 * sum_i |w_new_i - w_old_i|` (initial entry 7 bps on gross 1.0;
   final flat exit 7 bps on gross 1.0). Funding: for each settled event with
   `entry_ms < funding_ts <= exit_ms`, cash flow `-w_i * rate` for every held
   pair weight `w_i`. Every expected 8h bucket during the hold must have a
   settled event, else fail G1.
5. **Benchmarks:** (i) `NO_TRADE` flat 0. (ii) `BUY_HOLD` equal-weight long all
   12 pairs, entry `2025-01-06T00:00Z` open, exit `2026-12-22T00:00Z` open, 7
   bps/side, all settled funding. (iii) `STATIC_LS` at the same Monday 02:00
   rebalance times: long first 6 pairs alphabetically (`CKB, EGLD, ETHFI, JTO,
   LDO, MEME`, +1/12 each), short last 6 (`NOT, ONDO, PENDLE, STRK, TAO, XLM`,
   -1/12 each); same costs/funding; no signal.

## 4. Costs and fixed gates

Common protocol/gates G1-G10 in `V25_COMMON_PROTOCOL.md` apply unchanged.
Trial-specific:
- G2: >= 40 weekly periods; total net return > 0; mean net weekly portfolio
  return > 0 at 1x.
- G3: PF on weekly net portfolio returns >= 1.10.
- G4: 2x/3x fees net return > 0 and PF > 1.00 on the same weekly stream.
- G5: both halves net return > 0; >= 5/8 quarters positive; max quarter <=50%
  of total net PnL. 715 daily buckets defined by `V25_COMMON_PROTOCOL.md` §6:
  daily PnL is sum of price/funding/fee components assigned to UTC date of bar
  timestamp (final-boundary costs to last bucket); halves/quarters sum daily PnL.
- G6: >=40 weekly periods (102 available: 2025-01-06..2026-12-14 Mondays);
  low-funding long leg total PnL > 0; high-funding short leg total PnL > 0; no
  single pair >35% of total net PnL. Exact attribution from §6: pair i PnL =
  sum of its price contributions `w_i*price_return_i` + funding contributions
  `-w_i*rate` - its turnover fees `0.0007*|w_new_i-w_old_i|` at every rebalance
  (including final exit fee); long-leg/short-leg PnL = sum over weekly positions
  with w_i>0 / w_i<0 of that pair's weekly price + funding - fee contribution.
- G7: daily MTM Sharpe > 0 and > `BUY_HOLD` and `STATIC_LS`; stationary block
  bootstrap P(maxDD>=15%) <=0.10 at 1x gross; P(DD>=10%) reported. Daily PnL
  follows exact equations in §6 (Nav = 1 + cumulative daily PnL; linear fixed
  base, no compounding of weights).
- G8: BH q<=0.10 across 3 V25 hypotheses; DSR>=0.95 with n_trials=110 and the
  seven named trial Sharpen streams; CSCV cross-candidate PBO<=0.20 exactly as
  defined in protocol G8.
- G9: clean-room reproduction exact period counts and net/funding within
  +/-0.5 pp.

## 5. Rollback and safety

Research-only; no strategy/config/risk/paper-state/service/production change.
Rollback: revert V25 commits; no production impact. No real-money orders, no
API keys, no paid credits; native Free Unlimited CLI only for AI research/review.
