# V25 Research Reset — Stage R: Independent Candidate Assessment and Selection

> **Commit-readiness reconciliation (2026-12-23):** This Stage R draft was
> produced by primary DeepSeek in an isolated directory before the authoritative
> universe/ledger audit and was then reconciled to the GLM independent review
> required changes 1–15. The locked `V25_COMMON_PROTOCOL.md`, the three H1/H2/H3
> pre-registration files and `UNIVERSE_AUDIT_V25.json` are authoritative; this
> document now states the same locked universe, window, bootstrap/DSR/PBO
> definitions, fail-closed gap/funding rules and attribution rules.

Scope: research-only, local-only. No network/server tools, no data fetch, no
strategy/config/risk/paper-state/production change, no orders. Evidence is taken
from `SOURCE_PACK.md`; no external source was queried. The evaluation data for the
proposed validation universe has not been fetched and must remain unseen until the
pre-registration commit is recorded.

## 1. Candidate assessments

### Candidate A — Intraday session momentum (first hour predicts last hour)

**Mechanism / economic rationale.** The first hourly return of the UTC day proxies
for overnight/session information and liquidity demand. If part of that move is
temporary price pressure or the compensation for providing liquidity, the last
hour of the same UTC day may continue in the same direction. Shen, Urquhart &
Wang (2022, *Financial Review* 57(2):319-344, DOI 10.1111/fire.12290) report that
the first half-hour positively predicts the last half-hour return, strongest in
high-volume/high-volatility sessions, and interpret this as liquidity provision
rather than late-informed trading. Wen, Bouri, Xu & Zhao (2022, *NAJEF* 62:101733,
DOI 10.1016/j.najef.2022.101733) find intraday momentum and reversal in BTC, ETH,
LTC and XRP, with economic value from intraday predictors and regime changes around
jumps, FOMC releases, liquidity and COVID. Evidence is supportive but based on
published abstracts, other venues/sample periods and half-hour candles; the hourly
Binance USD-M alt-perp adaptation is unproven.

**Duplicate check against every rejected family.** Distinct from SD-V1/V2/U/RJ
(no zone/structure/BOS/quality filter), Adaptive/ADP1-3 and V24-T4 (no market
regime filter or BTC-vol gate), trend continuation/EMA pullback (no trend/EMA
state; signal is one 00:00 UTC hourly bar), M1/M2/M3 time-series/cross-sectional
momentum (different horizon and construction: intraday time-of-day session effect,
1h hold, not multi-day momentum), H4 range mean reversion (no range fade), H5
volatility-contraction breakout (no vol compression or breakout), H6/CARRY-8H and
CARRY-7D (no funding signal), Gold/Oil Donchian (different asset/rule), DERISK,
CORR-0.8, XASSET, V5-BUDGET (not risk overlays), C2/VOL funding-tailwind,
V19-IMP-1/2/3, V19-CORR1, V21 breadth/correlation/same-side, V21-T1..T4,
V24-T1/T2/T3, V20-C2-E4 (no funding/vol regime/scale-out rule). The rule uses a
fixed time-of-day trigger only. Distinctness should still be re-audited against
the authoritative ledgers before data fetch, as required for every V25 hypothesis.

**Main failure risks.** (i) Cost floor: 14 bps round-trip on a 1h hold; the
academic effect is small and may not cover 7 bps/side on alt perps. (ii) Every
trade holds 23:00→00:00 UTC, crossing the 00:00 UTC funding settlement; under the
fail-closed rule the 00:00 settlement is charged/credited at exit and can erase
the edge. (iii) The 00:00/23:00 UTC boundary has high liquidity but also
maintenance/data-gap risk. (iv) The long/short mix is not market-neutral: all 12
pairs can point the same way. (v) Path dependence from using only the first hour's
sign, zero-return days and missing bars. (vi) Published evidence uses BTC and
half-hour bars; small-cap alt perps may behave differently.

**Decision: SELECT** as H1, fixed a priori and subject to all gates below.

### Candidate B — Cross-sectional funding-rate carry (long low funding / short high funding)

**Mechanism / economic rationale.** Perpetual funding is the price that equilibrates
perp and spot when perp demand is one-sided; longs pay shorts when perp trades
above spot. Schmeling, Schrimpf & Todorov (2023, BIS Working Paper 1087;
*Management Science* DOI 10.1287/mnsc.2024.05069) document large, volatile crypto
futures/perp carry (up to 60% p.a.) linked to convenience yield and trend-chasing
leverage demand, and warn that high carry predicts later crashes. He, Manela,
Ross & von Wachter (arXiv:2212.06888v5) explain the long-pay/short-receive funding
mechanism and its cross-coin/time variation. PERP3 (IREF 2026,
S1059056026010816) and SSRN 7736138 provide supporting cross-sectional funding
context; they are not used as empirical proof of this rule. Open-source evidence:
`hummingbot/hummingbot` (Apache-2.0, `scripts/v2_funding_rate_arb.py`) implements
cross-exchange funding differentials, not our single-venue cross-section;
`Mykola-Quant/funding-rate-carry-falsification` (MIT, HEAD
14a0aeda326b7693febd79226074de4a7fa79fce) falsifies single-asset delta-neutral
funding timing (BTC/ETH/SOL, 90d percentile, 24h hold, 0.48% round-trip taker
cost) with negative results across variants; `blitzcrieg1/sentinel-trader-research`
(MIT, HEAD f5d348e071ffcf524110d26a0bbb44b38a747aff) claims alt-perp delta-neutral
carry of ~10-20%/yr but has no long live track record and claims are unverified;
`santzmr/funding-rate-arbitrage` (no license shown; read-only) reports single-asset
BTC carry -1.52% over 3.2y on 33 trades at taker fees. The cost evidence is a
caution, not proof against a diversified cross-sectional weekly factor.

**Duplicate check against every rejected family.** H6/CARRY-8H/CARRY-7D are
single-asset time-series funding carry (one settlement / weekly amortised) and are
rejected; this candidate is cross-sectional relative-value: rank all 12 pairs by
trailing 7-day mean settled funding, long the 3 lowest and short the 3 highest,
equal-weight, weekly rebalance, market-neutral in notional. It is not a relabel of
H6/CARRY. V24-T2 is a pair-centred funding *gate* on a different strategy, not a
standalone cross-sectional carry portfolio; C2/VOL funding-tailwind and V19-IMP
variants are single-asset funding/vol overlays; V21 breadth/correlation/same-side
and V24-T1/T3 are regime/side/exit guards. Distinct from M1-M3 (no momentum),
H4/H5 (no price range/vol formation), SD/Adaptive/Donchian (no zones/filters/
breakouts), DERISK/CORR-0.8/XASSET/V5-BUDGET (no portfolio risk overlay). The
only shared primitive with rejected H6/CARRY is the funding data field; signal
construction, universe, leg structure and holding period are different. Re-audit
against the full ledger before data fetch.

**Main failure risks.** (i) No spot leg means this is *not* delta-neutral: the
portfolio is long 3 alt perps and short 3 alt perps, so crypto market beta and
relative price moves can dominate funding P&L. (ii) Carry crashes: high-funding
shorts can squeeze and low-funding longs can fall; high carry predicts crashes
per Schmeling et al. (iii) Funding regime/persistence risk and possible
crowding. (iv) With 12 pairs, only 3 per side and one venue; concentration in a
single name is possible. (v) Weekly turnover and 7 bps/side costs; 2x/3x stress
may turn the factor negative (falsification evidence warns cost floors are real).
(vi) Funding completeness: every 8h grid bucket in the 7-day signal window (21
buckets) and every 8h bucket during each hold must contain at least one settled
event; any missing bucket fails G1 fail-closed. (vii) Funding intervals can
change dynamically per symbol; must use actual settled records, not assumed 8h
schedules.

**Decision: SELECT** as H2, fixed a priori and subject to all gates below.

### Candidate C — Volume-shock short-term reversal (event-driven liquidity provision)

**Mechanism / economic rationale.** A large 1h return accompanied by abnormally
high volume may reflect an uninformed liquidity demand shock or inventory
imbalance; liquidity providers absorb the shock and are compensated when price
partially reverses. Bianchi, Babiak & Dickerson (2022, *Journal of Banking &
Finance* 142; Riksbank Working Paper 413) find short-term reversal/liquidity
provision returns concentrated in lower-activity pairs, with a panel interaction
of lagged returns × volume predicting returns, consistent with inventory risk and
adverse selection. Zaremba (2021, ScienceDirect S1057521921002349) provides
background on short-term reversal/momentum and liquidity effects. Shen et al.
(2022) and Wen et al. (2022) note that intraday patterns change around jumps and
liquidity conditions, motivating a volume-confirmed shock definition. Evidence is
academic and indirect for this exact 1h event rule; the fixed thresholds (3σ and
2x volume) are not tuned.

**Duplicate check against every rejected family.** Distinct from H4 range mean
reversion (H4 fades a 4h range/location state; C is a 1h high-volatility,
high-volume return-shock event with a fixed 4h hold), H5 volatility-contraction
breakout (C requires volatility expansion and volume shock, and trades contrarian),
M1/M2/M3 momentum (C is contrarian, event-driven, 4h), H6/CARRY (no funding
signal), SD/Adaptive/Donchian (no zones/filters/breakout), DERISK/CORR-0.8/
XASSET/V5-BUDGET and V19/V21/V24 guard variants (no regime/side/risk overlay).
V24-T3 +1R 50% scale-out is rejected; C has no stop/target and no scale-out.
Calendar/time-series/short-term mechanisms listed in the source pack are stated
not to be in historical trials; C is the only volume-shock event rule. Re-audit
against the authoritative ledgers before data fetch; if any unlisted prior
short-term reversal trial exists, stop and re-audit.

**Main failure risks.** (i) 14 bps round-trip costs on a 4h hold; shocks may be
too rare or edge too small. (ii) Liquidity/slippage in stressed hours is worse
than 7 bps/side; 2x/3x stress is decisive. (iii) Many correlated events in a
crash can exceed the 12-sleeve cap; FIFO alphabetical skipping introduces path
dependence and possibly adverse selection. (iv) Short entries during crashes face
squeeze/gap risk; no stop/target means tail risk. (v) Funding settlement can
occur in the 4h window and is charged fail-closed. (vi) Base/quote volume and
missing-bar handling must be exact. (vii) Lower-activity pairs may have thinner
books (the academic effect concentrates there, but execution cost rises).

**Decision: SELECT** as H3, fixed a priori and subject to all gates below.

## 2. Duplicate-check matrix against binding rejected families

Notation: D = distinct and non-duplicate; all entries below are D.

| Rejected family | A intraday session momentum | B cross-sectional funding carry | C volume-shock reversal |
|---|---|---|---|
| SD-V1/V2/U/RJ supply-demand zones, structure/BOS/quality/rejection filters | D: no zones/structure | D: no zones/structure | D: no zones/structure |
| Adaptive / Adaptive Pro, ADP1/ADP2/ADP3, walk-forward | D: no market filter | D: no market filter | D: no market filter |
| V24-T4 high-BTC-vol gate for Adaptive | D: no vol gate | D: no vol gate | D: no vol gate |
| Trend continuation / EMA pullback | D: 1h time-of-day sign, not trend | D: cross-sectional funding rank | D: contrarian event, not trend |
| M1/M2/M3 time-series/cross-sectional momentum | D: intraday session horizon/construction | D: funding, not price momentum | D: contrarian, event-driven |
| H4 range mean reversion | D: no range state | D: no range state | D: 1h shock event, not range |
| H5 volatility-contraction breakout | D: no vol contraction/breakout | D: no vol contraction/breakout | D: vol expansion + volume shock, contrarian |
| H6/CARRY-8H, CARRY-7D single-asset funding carry | D: no funding | D: cross-sectional 12-pair long/short, not single-asset time series | D: no funding signal |
| Gold/Oil Donchian breakout | D: different asset/rule | D: different asset/rule | D: different asset/rule |
| DERISK, CORR-0.8, XASSET, V5-BUDGET | D: not a risk overlay | D: not a risk overlay | D: not a risk overlay |
| C2/VOL funding-tailwind, V19-IMP-1/2/3, V19-CORR1 | D: no funding/vol overlay | D: standalone cross-sectional factor | D: no funding/vol overlay |
| V21 breadth/correlation/same-side, V21-T1..T4 | D: no portfolio/side guard | D: no portfolio/side guard | D: no portfolio/side guard |
| V20-C2-E4, V24-T1, V24-T2 pair-centred funding gate, V24-T3 scale-out | D: no funding gate, no regime guard, no scale-out | D: no gate; cross-sectional factor itself | D: no funding gate, no regime guard, no scale-out |

## 3. Fixed selection and evaluation protocol

### 3.1 Validation universe (locked by authoritative audit)

The sole authoritative validation universe locked in `UNIVERSE_AUDIT_V25.json`
(12 Binance USD-M USDT-margined trading perpetuals, onboard <= 2024-06-01,
zero exact pair-token matches in all prior VIZHI worktrees/config/evidence,
metadata-only selection at 2026-12-23T10:00Z) is:

`STRK/USDT:USDT`, `ONDO/USDT:USDT`, `TAO/USDT:USDT`, `MEME/USDT:USDT`,
`XLM/USDT:USDT`, `EGLD/USDT:USDT`, `ETHFI/USDT:USDT`, `LDO/USDT:USDT`,
`PENDLE/USDT:USDT`, `JTO/USDT:USDT`, `CKB/USDT:USDT`, `NOT/USDT:USDT`.

No alternative pair list, reserve list or post-hoc replacement exists. No
kline, funding, return or evaluation-window bar was consulted; the only market
statistic was the 24h quote-volume ticker at 2026-12-23T10:00Z (disclosed
recency/selection-bias limitation in `V25_COMMON_PROTOCOL.md` §1). Data is
fetched only after the pre-registration commit and hash record.

### 3.2 Common evaluation window and data protocol

- Evaluation window: `2025-01-06T00:00:00Z` through `2026-12-22T00:00:00Z`
  (715 daily UTC buckets, 2025-01-06..2026-12-21 inclusive). Cutoff: `2026-12-22T00:00:00Z`.
- Timezone/bar convention: closed 1h UTC bars, bar stamped by open time; a bar
  stamped `t` is only known after it closes at `t+1h`. A signal using bar `t` is
  known at `t+1h` and may only enter at an open at or after `t+1h` (in practice,
  the fixed rules below use a strict next-open or delayed entry).
- Funding: use actual settled funding events and timestamps from the venue;
  never assume a static 8h schedule. For any position, cash flow = `-weight * rate`
  for every settled event with `entry_ms < funding_ts <= exit_ms`, where `weight`
  is signed portfolio weight at that event. Any missing settlement for a held
  position is a fail-closed data failure: reject the hypothesis.
- Costs: 7.0 bps/side on traded notional at entry, exit and every rebalance weight
  change. For a weight change, cost = `0.0007 * sum_i |w_new_i - w_old_i|` in
  portfolio NAV terms; entry from flat costs 7 bps on 1.0 gross, exit to flat
  costs 7 bps on 1.0 gross. Stress tests use 14 bps/side (2x) and 21 bps/side (3x).
  No leverage; 1x gross maximum.
- No parameter grid, no sweep, no result-driven tuning. Any threshold change
  invalidates the hypothesis and requires a new pre-registration.

### 3.3 Fixed pass/fail gates (apply to each selected hypothesis)

G1. **Data quality / causality / parity.** No bar used before close; no
lookahead; independent parity audit recomputes all fills, costs and funding from
raw records and matches exactly; zero missing 1h bars in each fetched range
(zero gap tolerance, fail-closed), zero missing required 8h funding buckets;
funding completeness = 100% for held/signal positions (0 missing settlements,
fail-closed).

G2. **Net expectancy / return.** With 7 bps/side and settled funding, net
portfolio return over `2025-01-06..2026-12-21` > 0 and mean net PnL per closed
trade > 0 (H1, H3) or mean net PnL per weekly portfolio period > 0 (H2).

G3. **Profit factor.** PF = gross profit / |gross loss| on net trade PnL (H1,
H3) or net weekly portfolio PnL (H2) must be >= 1.10 at 1x costs.

G4. **Cost stress.** At 2x (14 bps/side) and 3x (21 bps/side) costs, net return
> 0 and PF > 1.00 for both stress levels.

G5. **Chronological halves / year/quarter buckets.** Halves split at
`2025-12-29T00:00:00Z`; both halves net return > 0. Calendar quarters
2025Q1-2026Q4: at least 5 of 8 quarters with positive net PnL and the largest
single-quarter contribution <= 50% of total net PnL.

G6. **Side / pair concentration and sample size.** Minimum closed trade count:
H1 >= 100, H3 >= 100; H2 >= 40 weekly rebalance periods. H1 and H3: long-side and
short-side subsets each have net PnL > 0 and each side represents >= 20% of closed
trades. H2: low-funding long leg and high-funding short leg each have net PnL > 0.
No single pair contributes > 35% of total net PnL.

G7. **Risk / benchmarks.** Daily mark-to-market returns over all 715 UTC
calendar days (flat days = 0; NO_TRADE Sharpe defined as 0). Annualized Sharpe
(mean/std_ddof1 × sqrt(365), rf=0) strictly > 0 and strictly > every fixed
benchmark Sharpe. Calendar-day stationary block bootstrap: 5,000 runs, seed
`20260101`, block length from `tools/mc_robustness.py::optimal_block_length(r_d)['stationary']`
(Politis-White 2004 flat-top estimator, c=2, cap min(3√n,n/3); fallback 5 days
if <10 nonzero days), resampled with `stationary_bootstrap_indices` (Politis-
Romano geometric); equity `E_t = 1 + cumsum(r_resampled)`, require
P(maxDD >= 15%) <= 0.10 at 1x gross; report P(DD >= 10%). Net return > NO_TRADE.
All daily PnL/NAV equations and attribution are in `V25_COMMON_PROTOCOL.md` §6.

G8. **Multiple testing.** BH-FDR q = 0.10 across the 3 hypotheses using one-sided
stationary block-bootstrap p-values for mean daily net return > 0 (centered
returns; 10,000 resamples, seed `20260102`, fixed block length 5 days; `p=(1+#{boot_mean>=obs_mean})/10001`), BH-adjusted p <= 0.10 required per candidate.
DSR >= 0.95 using daily returns, `n_trials=110`, empirical trial-Sharpe variance
from exactly the 7 streams (3 candidates + BUY_HOLD + ALWAYS_LONG_SESSION +
STATIC_LS + CONTINUATION); report conservative-variance DSR diagnostic. CSCV
PBO <= 0.20 exactly as protocol G8 defines: S=8 contiguous daily blocks, 70
splits, PBO = fraction of splits where the IS-best candidate is below the
cross-candidate median OOS Sharpe.

G9. **Independent reproduction.** A clean-room second implementation reproduces
per-pair closed trade counts exactly and net return and funding PnL within ±0.5
percentage points absolute; otherwise reject.

G10. **Pre-registration integrity.** Evaluation data fetched only after the
pre-registration commit; no threshold changes; any tuning or peeking voids the
test and is reported as a failed process.

## 4. H1 — Intraday session momentum (SELECTED)

**ID:** `V25-H1-SESSION-MOMENTUM`

**Fixed rule.** For each validation pair and each UTC day `D` from 2025-01-06
through 2026-12-20 inclusive:
1. At 01:00 UTC, after the 00:00-01:00 bar closes, compute
   `d = sign(close(00:00 bar) / open(00:00 bar) - 1)`; skip the pair-day only if
   the return is zero; any missing required bar fails G1.
2. Enter at the open of the same day's 23:00 UTC bar in direction `d`; exit at
   the open of the next day's 00:00 UTC bar (same as close of the 23:00 bar).
   Holding period: 1 hour. Any missing required bar/open fails G1 (zero gap
tolerance; no skip-and-log fallback).
3. No stop, no target, no trailing exit; no overlapping same-pair trades (one
   position per pair per day, non-overlapping by construction).
4. Sizing: equal 1/12 of portfolio notional per signal pair; up to 12 concurrent
   sleeves; gross <= 1.0; no leverage. No discretionary scaling or skipping.
5. Costs: 7.0 bps/side on entry and exit notional; all settled funding events in
   `(entry_ms, exit_ms]`. Because exit is at 00:00 UTC, the 00:00 settlement is
   included fail-closed.
6. No-lookahead: the signal is known at 01:00 UTC; entry is 22 hours later at
   23:00 UTC; no information after 01:00 is used.

**Benchmarks.** (i) NO_TRADE flat 0. (ii) BUY_HOLD: equal-weight all 12 pairs
(1/12 each, 1x gross), entered at open 2025-01-06 00:00 UTC, exited at open
2026-12-22 00:00 UTC, 7 bps/side, all settled funding. (iii)
ALWAYS_LONG_SESSION: identical timing, 1/12 sleeves, costs and funding to H1, but
always long both entry and exit each available day.

**Gates.** G1-G10 apply. Hypothesis-specific values: PF/PnL on closed trade net
PnL; both long and short trade subsets net > 0 and >= 20% of trades; min 100
trades; Sharpe must exceed NO_TRADE (0), BUY_HOLD and ALWAYS_LONG_SESSION.

**Risks.** 14 bps round-trip vs 1h edge; 00:00 UTC funding charged at exit on
every trade; daily-boundary liquidity/gaps; all pairs can align directionally;
sub-period instability; published evidence is half-hour/BTC-centric; no tuning
allowed.

## 5. H2 — Cross-sectional funding-rate carry (SELECTED)

**ID:** `V25-H2-XS-FUNDING-CARRY`

**Fixed rule.** Universe = 12 validation pairs.
1. Rebalance decisions: Mondays 01:00 UTC, first `2025-01-06T01:00Z`, last
   `2026-12-14T01:00Z`. Decision at Monday 01:00 is after the 00:00-01:00 bar
   closes and uses only settled funding events in
   `[previous Monday 00:00Z, current Monday 00:00Z)` (7 full days = 21 contiguous
   8h grid buckets; dynamic 1h/4h/8h settled events all included; `ts >= prev Monday
   00:00` and `ts < current Monday 00:00`).
2. For each pair compute the arithmetic mean of all settled funding rates in that
   window. Require >=1 settled event in every one of the 21 8h buckets and no
   missing bar; if any pair is invalid or fewer than 12 pairs are valid, the
   week's signal is invalid and fails G1 (fail-closed; reject, no partial book).
3. Rank ascending by mean funding; ties broken by symbol ascending (lower symbol
   ranks lower). Long the bottom 3 (lowest funding), short the top 3 (highest
   funding). Each of the 6 legs gets 1/6 portfolio notional: long total 0.5,
   short total 0.5, gross 1.0, net 0.
4. Entry at open of Monday 02:00 UTC bar (one full hour after decision); exit at
   open of the following Monday 02:00 UTC bar. Holding period: 7 days. An invalid
   signal week fails G1 and rejects the hypothesis (fail-closed; no flat fallback).
5. No stop, no target; weekly non-overlapping rebalances; no same-pair overlap.
6. Costs: `0.0007 * sum_i |w_new_i - w_old_i|` at each 02:00 rebalance; initial
   entry 7 bps on 1.0 gross; final liquidation 2026-12-21 02:00 charged 7 bps on
   1.0. All settled funding events in each holding period `(entry_ms, exit_ms]`
   credited per signed weight. Any missing settlement = fail-closed reject.
7. No-lookahead: funding window ends strictly before decision; entry is at least
   one full hour after decision.

**Benchmarks.** (i) NO_TRADE 0. (ii) BUY_HOLD equal-weight all 12 pairs, entry
2025-01-06 00:00 UTC open, exit 2026-12-22 00:00 UTC open, 7 bps/side, funding.
(iii) STATIC_LS: long the first 6 pairs alphabetically and short the last 6,
1/6 each (0.5/0.5), same weekly timing, costs and funding as H2.

**Gates.** G1-G10 apply. PF/PnL on weekly portfolio net PnL (102 available weekly
periods; min 40); both funding legs net > 0; single pair <= 35% of total net
PnL with pair PnL = sum of price contribution `w_i*ret_i` + funding `-w_i*rate`
- turnover fee `0.0007*|w_new_i-w_old_i|`; Sharpe must exceed NO_TRADE (0),
BUY_HOLD and STATIC_LS. All daily PnL/attribution follow protocol §6.

**Risks.** No spot hedge: not delta-neutral, market beta and relative price risk
dominate funding P&L; carry crash/short squeeze; funding regime shifts; 12-pair
cross-section concentration; weekly turnover cost and 2x/3x stress; 21-bucket signal/hold funding
completeness; dynamic funding intervals.

## 6. H3 — Volume-shock short-term reversal (SELECTED)

**ID:** `V25-H3-VOLSHOCK-REVERSAL`

**Fixed rule.** Universe = 12 validation pairs; closed 1h UTC bars with quote
volume.
1. At the close of bar `t` (known at `t+1h`), compute:
   - `r_t = close_t / close_{t-1} - 1` (close-to-close 1h return);
   - `sigma_t` = population standard deviation (ddof=0) of the 30 returns
     `r_{t-30},...,r_{t-1}` (30 bars strictly before `t`);
   - `V_t` = quote-asset volume of bar `t`;
   - `M_t` = median of quote-asset volumes of bars `t-30,...,t-1` (30 bars
     strictly before `t`).
   Require all 31 prior closes/30 prior volume bars; any missing required bar
   fails G1 (zero gap tolerance); skip event if `sigma_t == 0`.
2. Event if `|r_t| >= 3.0 * sigma_t` AND `V_t >= 2.0 * M_t` (both inclusive
   thresholds evaluated on closed bar `t`).
3. Direction = contrarian: `-sign(r_t)`; enter at open of bar `t+1`; hold 4 hours;
   exit at open of bar `t+5`. No stop, no target. One trade per pair event; after
   an entry in a pair, skip any further event in that pair with entry time less
   than 24 hours after the prior entry (fixed 24h cooldown), so same-pair trades
   never overlap.
4. Sizing: each concurrent position 1/12 portfolio notional; gross <= 1.0; no
   leverage. At any timestamp, if existing plus new positions would exceed 12,
   retain existing positions and accept new signals in ascending alphabetical
   symbol order until 12; excess signals are skipped and logged.
5. Costs: 7.0 bps/side on entry and exit notional; all settled funding events in
   `(entry_ms, exit_ms]`; any missing settlement fail-closed reject.
6. Evaluation events: entry open >= `2025-01-06T01:00Z` and exit open <=
   `2026-12-22T00:00Z`. No-lookahead: event uses bar `t` closed at `t+1h`; entry
   is at open `t+1` (same timestamp as close, with slippage in 7 bps); no future
   data used. All daily PnL/attribution use `V25_COMMON_PROTOCOL.md` §6.

**Benchmarks.** (i) NO_TRADE 0. (ii) BUY_HOLD equal-weight all 12 pairs over the
evaluation window (entry 2025-01-06 00:00 UTC open, exit 2026-12-22 00:00 UTC
open), 7 bps/side, funding. (iii) CONTINUATION: exactly the same
events, entries, exits, 1/12 sizing, cooldown, cap, costs and funding as H3, but
position in the shock direction `sign(r_t)`.

**Gates.** G1-G10 apply. PF/PnL on closed trade net PnL; both long and short
event subsets net > 0 and >= 20% of trades; min 100 trades; single pair <= 35% of
total net PnL; Sharpe must exceed NO_TRADE (0), BUY_HOLD and CONTINUATION.

**Risks.** 14 bps round-trip on 4h holds; stressed-hour slippage; event clustering
in crashes and 12-sleeve FIFO path dependence; short squeeze/gap with no stop;
funding crossings; volume/missing-bar precision; lower-activity pairs have higher
execution cost even if the academic effect is concentrated there.

## 7. Selection summary

| ID | Hypothesis | Selected | Rejected? |
|---|---|---|---|
| V25-H1-SESSION-MOMENTUM | Intraday first-hour → last-hour session momentum | Yes | No |
| V25-H2-XS-FUNDING-CARRY | Cross-sectional 7-day funding carry, 3 long / 3 short | Yes | No |
| V25-H3-VOLSHOCK-REVERSAL | 1h 3σ + 2x-volume shock, 4h contrarian reversal | Yes | No |

Three genuinely different mechanisms are selected: time-of-day session momentum
(H1), cross-sectional funding-rate carry (H2), and event-driven volume-shock
reversal (H3). No source-pack candidate was rejected as too close to a binding
rejected family or unimplementable under the rules, subject to the mandatory
manifest-difference audit and all fail-closed gates above. If any hypothesis
fails a gate, it is rejected and not re-run or relabelled; if no candidate passes,
publish the honest failure report and stop new experiments.
