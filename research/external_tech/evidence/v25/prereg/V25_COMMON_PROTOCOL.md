# V25 Research Reset — Common Pre-Registration Protocol (2026-12-23)

**Owner authorization:** 2026-12-23 owner instruction "Start V25 Research Reset"
(research-only; no production deployment, no real-money trading, no strategy/config/
risk/paper-state/service change, no paid credits). This protocol and the three
hypothesis files in this directory are locked before any validation market data
is fetched.

**Trial IDs / files:**
- `V25-H1-SESSION-MOMENTUM` — `V25-H1_SESSION_MOMENTUM_PREREGISTRATION.md`
- `V25-H2-XS-FUNDING-CARRY` — `V25-H2_XS_FUNDING_CARRY_PREREGISTRATION.md`
- `V25-H3-VOLSHOCK-REVERSAL` — `V25-H3_VOLSHOCK_REVERSAL_PREREGISTRATION.md`

**Cumulative trial count:** 107 recorded VIZHI trial/decision rows through V24-T4
plus the 3 pre-registered V25 hypotheses = **110** for DSR/PBO reporting. The
three V25 hypotheses are distinct new mechanisms; no rejected hypothesis is
retried, rescaled or relabelled.

**Research-only safety:** no strategy, `config.yaml`, risk limit, paper book,
service, credential, live order or production system is modified. All validation
is offline on public keyless Binance USD-M klines/funding. Raw cache is never
committed.

## 1. Validation universe (genuinely unseen)

Investigated before any market/funding history fetch using only public
exchangeInfo/ticker metadata at `2026-12-23T10:00Z`:
- Eligible: Binance USD-M USDT-margined perpetual, status TRADING, onboard date
  <= `2024-06-01`, base symbol not appearing as a pair token in any prior VIZHI
  committed manifest/config/evidence or P23/V24 universe.
- Rank eligible symbols descending by 24h quote volume; lock the first 12:
  `STRK/USDT:USDT`, `ONDO/USDT:USDT`, `TAO/USDT:USDT`, `MEME/USDT:USDT`,
  `XLM/USDT:USDT`, `EGLD/USDT:USDT`, `ETHFI/USDT:USDT`, `LDO/USDT:USDT`,
  `PENDLE/USDT:USDT`, `JTO/USDT:USDT`, `CKB/USDT:USDT`, `NOT/USDT:USDT`.
- No replacement based on returns/data. The exact pair-token overlap audit is
  recorded in `UNIVERSE_AUDIT_V25.json`. No kline/funding data for these symbols
  is fetched before the pre-registration commit and `PREREGISTRATION_COMMIT.json`
  record.
- **Selection-statistic disclosure/limitation (binding):** the only market
  statistic consulted for universe selection was the 24h quote-volume ticker at
  `2026-12-23T10:00Z` (and exchangeInfo onboard/status metadata). That ticker
  covers the final 24 hours before selection (ending one day after the evaluation
  window's end). No evaluation-window bar, return, funding rate or other history
  was consulted. Ranking on recent-volume metadata could correlate with recent
  regime/liquidity and with the H3 lower-activity-pair rationale; this is a
  disclosed selection-bias limitation. The ranking rule was fixed by this
  protocol before any kline/funding fetch; no pair may be replaced after data
  is seen. The 12 pairs in `UNIVERSE_AUDIT_V25.json` are the sole authoritative
  universe; the Stage R research draft's provisional pair list is superseded
  and must not be used.

## 2. Data, manifest and quality gate

- Venue/source: Binance USD-M public keyless `fapi/v1/klines` (1h) and
  `fapi/v1/fundingRate`; data cached at
  `/home/ubuntu/vizhi-autonomous/public-data/V25` (not committed).
- Fetch cutoff: `2026-12-22T00:00:00Z` (bars stamped before cutoff; bar stamps are
  open times UTC). Full history from each pair's listing is fetched for causal
  warm-up; evaluation is restricted to the fixed window.
- Evaluation window: `2025-01-06T00:00:00Z` through `2026-12-22T00:00:00Z`
  (715 UTC daily buckets, 2025-01-06..2026-12-21 inclusive). Daily portfolio
  returns are mark-to-market on each UTC day; flat periods return 0.
- Manifest: `research/external_tech/evidence/v25/DATA_MANIFEST_V25.json` with
  file SHA-256, row counts, first/last timestamps, raw-cache path, and embedded
  canonical `manifest_sha256`. Both file hash and canonical self-hash are
  recorded in result evidence (avoiding the V24-T4 hash-alias defect).
- Data-quality gate (fail-closed): zero missing 1h bars in each fetched range,
  zero duplicates, zero misaligned timestamps, zero OHLC violations, zero NaN,
  zero non-positive prices, finite non-negative volume/quote_volume; funding
  timestamps on hour grid (60s tolerance), zero duplicates/non-finite rates,
  and at least one settled funding event in every 8h grid bucket over each
  pair's fetched range. Dynamic funding intervals (1h/4h/8h) use actual settled
  events; never assume an 8h-only schedule.
- Funding completeness for each holding/signal interval: every expected 8h
  bucket overlapping the interval must contain at least one settled funding
  event; any missing bucket or missing price bar required by a trade/signal is
  reported and fails the data-quality gate (no zero-funding fallback).
- Bar/price convention: bar stamped `t` covers `[t, t+1h)` and is known only
  after `t+1h`. All features use closed bars only. Entry is next open at or
  after decision; no future bars used. Causality/truncation tests and an
  independent parity recomputation are required.

## 3. Costs and sizing

- Baseline fee: **7.0 bps/side** on traded notional; stress **14 bps/side (2x)**
  and **21 bps/side (3x)** applied to the same fixed rules/trades (no re-selection).
  No separate spread/impact/slippage model beyond the fee; 2x/3x stress is the
  conservatism sensitivity and this limitation is disclosed.
- Funding: for signed portfolio weight `w` at a settled funding timestamp `f`,
  cash flow in portfolio return units = `-w * rate_f`. Include all settled
  events with `entry_ms < f <= exit_ms` (exit-boundary settlement included
  fail-closed). Funding paid/received on each leg; no spot leg.
- Sizing: 1x gross maximum, no leverage, no short spot, no liquidation model
  beyond self-financing 1x portfolio. Per-event sleeves as specified per trial;
  concurrent sleeve gross cap 1.0.
- Rebalance cost = `0.0007 * sum_i |w_new_i - w_old_i|` at the bar open; first
  entry from flat and final exit to flat included.

## 4. Fixed common gates (all must pass; no weakening)

**G1 Data/causality/parity.** Data-quality gate PASS; no lookahead; truncation
parity and future-bar perturbation invariance PASS; deterministic reproduction
from raw bars/funding PASS.

**G2 Net return/expectancy.** Candidate net return over the evaluation window
> 0 and mean net PnL per closed trade (H1/H3) or per weekly portfolio period
(H2) > 0 at 1x costs/funding.

**G3 Profit factor.** PF = gross wins / |gross losses| on net trade PnL (H1/H3)
or net weekly portfolio returns (H2) >= 1.10 at 1x.

**G4 Cost stress.** At 2x and 3x fees, net return > 0 and PF > 1.00 on the same
fixed trades/stream.

**G5 Halves and quarters.** Split at `2025-12-29T00:00:00Z`: both chronological
halves net return > 0. Of the 8 calendar quarters 2025Q1..2026Q4, at least 5
have positive net PnL and the largest single-quarter contribution <= 50% of
total net PnL (when total > 0).

**G6 Sample, sides, concentration.** Minimum closed trades: H1 >= 100, H3 >= 100;
H2 >= 40 weekly periods. H1/H3: long and short subsets each net PnL > 0 and each
>= 20% of trades. H2: low-funding long leg and high-funding short leg each net
PnL > 0. No single pair contributes > 35% of total net PnL.

**G7 Benchmarks and portfolio risk.** Daily MTM returns `r_d` over the fixed
715-day window (zero on flat days; `NO_TRADE` Sharpe is defined as 0), annualized
Sharpe `mean(r_d)/std(r_d, ddof=1)*sqrt(365)` (rf=0) strictly > 0, strictly >
NO_TRADE (0), and strictly > each pre-registered simple benchmark. Calendar-day
stationary block bootstrap: use the committed
`tools/mc_robustness.py::optimal_block_length(r_d)['stationary']` (Politis–White
2004 flat-top lag-window automatic block-length estimator, c=2 stationary,
capped at min(3*sqrt(n), n/3), inputs the 715 daily returns; if estimator raises
or fewer than 10 nonzero daily returns, fallback fixed 5.0 days), then
`tools/mc_robustness.py::stationary_bootstrap_indices(715, block, runs=5000,
rng=np.random.default_rng(20260101))` (Politis–Romano geometric block bootstrap).
For each resample build equity `E_t = 1 + cumsum(r_resampled)` and compute
`maxDD = max(peak - E_t)/peak`; require P(maxDD >= 15%) <= 0.10; report
P(maxDD >= 10%). Net return > NO_TRADE (0).

**G8 Multiple testing.** One-sided stationary block-bootstrap p-value for mean
daily net return > 0: center `r_d` by its sample mean, use
`stationary_bootstrap_indices(715, 5.0, 10000, rng=np.random.default_rng(20260102))`
(fixed block length 5 days), compute bootstrap means of centered returns, and
`p = (1 + count(boot_mean >= observed_mean)) / (10000 + 1)`; BH-FDR q=0.10 across
the 3 V25 hypotheses; each candidate must have BH-adjusted p <= 0.10. Deflated
Sharpe Ratio >= 0.95 using daily returns, `n_trials=110`, and empirical
trial-Sharpe variance from exactly these 7 non-flat pre-registered streams:
`V25-H1 candidate`, `V25-H2 candidate`, `V25-H3 candidate`, `BUY_HOLD`,
`ALWAYS_LONG_SESSION`, `STATIC_LS`, `CONTINUATION` (daily returns per stream;
arithmetic mean/std with ddof=1; `statistical_validation.deflated_sharpe_ratio`
called on the candidate daily returns with `trial_sharpes` = those 7 daily
Sharpes). Report the conservative default-variance DSR as diagnostic only. CSCV
PBO definition (only definition): split the 715 daily dates into S=8 contiguous
blocks; for each of the C(8,4)=70 choices of 4 in-sample blocks and complementary
4 out-of-sample blocks, compute daily-Sharpe for each of the 3 candidate streams
on IS and OOS; select the IS-best candidate (highest IS Sharpe; ties by
hypothesis ID ascending); look at its OOS Sharpe relative to the cross-candidate
median OOS Sharpe (of the 3 candidates); count it as failure if it is below the
median; PBO = failures / 70. Require PBO <= 0.20.

**G9 Independent reproduction.** Second clean-room verifier recomputes trade
counts exactly and net return and funding PnL within +/- 0.5 percentage points
from committed trade/position evidence and raw data; tests pass. All definitions
use the exact PnL equations in §6.

**G10 Pre-registration integrity.** No validation data fetched before the
pre-registration commit; thresholds unchanged; no tuning/re-selection after
results. Failed trial is recorded and not retried. If none passes, publish an
honest failure report and stop new experiments.

## 5. Selection rule and failures

A hypothesis is **REJECTED** if any gate fails, if data quality/funding fails,
or if minimum sample is not met. No promotion, deployment or real-money trading
is implied by any outcome. If no candidate qualifies, V25 ends with an honest
failure report and no further experiments.

## 6. Exact PnL, daily-return, attribution and reporting equations

**Portfolio base and weights.** Portfolio base is 1.0 unit of initial notional;
weights `w_i(t)` are signed fractions of that base (1x gross maximum; no
leverage). For each pair i and closed hourly bar stamped t (UTC, covers
`[t, t+1h)`), open `O_{i,t}`, close `C_{i,t}`, next bar open `O_{i,t+1}` (equal
to C in continuous klines; any gap is included explicitly). Portfolio PnL is
linear in the fixed base (no compounding of position size):
`Nav_t = 1 + sum_{u<=t} daily_pnl_u`; max drawdown at close of day d is
`max(peak_nav - Nav_d)/peak_nav` over daily closes within the window.
Daily simple return `r_d = daily_pnl_d` (fraction of initial notional).
Annualized Sharpe = `mean(r_d)/std(r_d, ddof=1)*sqrt(365)`.

**Hourly bar engine (used by H1/H3 and all benchmarks).** At the open of bar t,
first apply any funding settlement at timestamp t that belongs to an existing
position with `entry_ms < t <= exit_ms`: `-w_old_i * rate_i(t)` where `w_old_i`
is the signed weight held immediately before that bar's open (including a
position that exits at t). Then execute target weight changes to `w_new_i(t)`
and charge fee `fee_rate * sum_i |w_new_i(t) - w_old_i(t)|` (fee_rate=0.0007,
or 0.0014/0.0021 under stress). Then earn intra-bar price PnL
`sum_i w_new_i(t) * (C_{i,t}/O_{i,t} - 1)` plus any residual gap from prior
close to open on old weights `sum_i w_old_i * (O_{i,t}/C_{i,t-1} - 1)` for
t after the first bar. Entry/exit fees are charged at the bar open where the
weight changes (exit fee at exit bar open). PnL components are assigned to UTC
date of bar timestamp t; an event at the final boundary `2026-12-22T00:00Z`
is assigned to the final bucket 2026-12-21. Daily PnL is the sum of components
whose bar timestamp falls on that UTC date (715 buckets 2025-01-06..2026-12-21).
Trade-level net PnL for a closed trade is the sum of its entry fee, intra-bar
price returns from entry bar through the bar before exit, any exit-boundary
funding/fees at exit, and funding events with entry_ms < ts <= exit_ms.

*Worked formula A (H1 single trade):* direction d=±1, weight w=d/12, entry at
open 23:00 bar price O_23, exit at next 00:00 bar open O_00 (equal C_23); price
PnL = w*(C_23/O_23 - 1); entry fee = 0.0007*|w| at 23:00 bar; exit fee =
0.0007*|w| at 00:00 bar; funding at 00:00 settlement = -w*rate_00; trade net =
price + funding - entry fee - exit fee. Price/entry fee go to day D bucket;
exit fee/funding at 00:00 go to day D+1 bucket (final boundary rule above).

**Weekly engine for H2.** Target weights are constant from Monday 02:00 bar
through the following Monday 02:00 bar. At each Monday 02:00 open, apply
funding at that timestamp to old positions (if any), charge
`0.0007*sum_i|w_new_i-w_old_i|`, and for each bar in the week earn
`sum_i w_i*(C_{i,t}/O_{i,t}-1)` plus close-to-open gap adjustments. For each
funding event in the interval, add `-w_i*rate`. Pair PnL attribution: for each
pair i, sum its intra-bar/gap price PnL (`w_i(t)*price_return_i`), its funding
PnL (`-w_i*rate_i`) and its own turnover fee (`0.0007*|w_new_i-w_old_i|`) at
every rebalance. Long-leg PnL = sum over weekly positions with w_i>0 of that
week's pair price+funding-fee contribution; short-leg PnL = same for w_i<0.
Weekly-period net PnL = sum of all daily PnL components belonging to positions
entered at that week's Monday 02:00 rebalance (including their exit fees and
exit-boundary funding at next Monday 02:00). Each weekly period has one net
return in fraction of initial base; PF uses these 102 weekly net returns (more
precisely, number of Monday periods in the window: 2025-01-06 through
2026-12-14 inclusive = 102 periods; minimum required 40).

**Trade-level G2/G3/G6.** H1/H3 use closed-trade net PnL in fraction of initial
base (price + all funding - entry/exit fees) for PF, mean PnL and side/pair
attribution. Pair attribution sums closed-trade PnL by pair; long/short subsets
sum by trade direction. H2 uses weekly net returns/pair contributions as above.
All gate metric signs use net PnL positive for profits, negative for losses.
NO_TRADE daily returns and every PnL component are exactly 0; its Sharpe is 0.

