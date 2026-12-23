# Independent Audit — V25-H2-XS-FUNDING-CARRY

**Audit date:** 2026-12-23 (UTC)  
**Scope:** independent audit of **V25-H2-XS-FUNDING-CARRY only** (reported
+143.09% historical net return) against the raw keyless Binance USD-M cache and
the committed V25 evidence.  
**Mode:** audit/diagnostic only. No strategy, config, risk limit, qualification
threshold, paper book or monitoring service is changed. No real-money order, no
retry, no re-tuning, no promotion. The binding V25 verdict remains **REJECT**.

## Verdict

**INSUFFICIENT EVIDENCE — NOT A GENUINE VALIDATED SIGNAL.** The reported
**+143.09%** is arithmetically reproducible from the raw cache under the locked
protocol; it is **not** an irreproducible or fabricated statistic. However it is
**not acceptable evidence of a funded-carry edge** and it fails the two gates it
was required to pass:

1. **G7 risk FAIL:** independent stationary-bootstrap
   **P(maxDD ≥ 15%) = 0.4636** (46.4%), versus the locked `≤ 0.10` limit;
   **P(DD ≥ 10%) = 0.844**. Realized additive maxDD is only 12.04%, but the
   bootstrap distribution has median maxDD 14.51% and p95 28.41%. The failure
   persists across bootstrap block lengths 1–63 days (38.65%–47.4%).
2. **G8 multiplicity FAIL:** **DSR = 7.61e-11 → reported 0.0** at
   `n_trials=110` (expected-max daily Sharpe 0.3443 vs candidate 0.11327), below
   the locked 0.95. BH q=0.0048 across only the 3 V25 hypotheses and PBO=0.0
   pass, but neither rescues the DSR failure.
3. **Mechanism is not clean funding carry:** **92.55%** of net PnL is unhedged
   **price** PnL (+132.43%), while funding contributes only **+16.82%**
   (11.76% of net) and fees cost 6.16%. There is no spot leg: this is a
   long/short alt-perp relative-value portfolio, not delta-neutral cash-and-carry.
4. **Funding-schedule/ranking confound:** the rule ranks raw per-event mean
   funding across 7 pairs on a 4h schedule (42 events/week) and 5 pairs on an 8h
   schedule (21 events/week), plus 334 one-hour MEME settlements. Per-event mean
   is not comparable annualized carry across schedules. Observed legs are
   **76.6% schedule-aligned** (long 4h / short 8h) versus 50% under random
   schedule-blind selection; those two aligned sleeves contribute **77.5%** of
   gross price+funding PnL. The factor is structurally entangled with a
   funding-frequency tilt; the “funding carry” label overstates what was tested.
5. **Fragility and implementation constraints:** the top 5 of 102 weeks produce
   **50.47%** of net PnL (top 5 days 31.33%); positive days are only 360/715
   (50.3%) with kurtosis 11.88. At a $1M gross book, 14.5% of rebalance trades
   exceed 5% of trailing 24h quote volume (6.3% exceed 10%; p95 = 11.1%), and no
   spread, slippage or market-impact model exists beyond 7 bps/side. The 12-pair
   universe was selected one day after the evaluation window by then-current 24h
   volume among still-trading pairs, so delisted/survivor and recency selection
   bias cannot be excluded. None of this invalidates the arithmetic; it makes
   the result insufficient for promotion or for a strong funding-carry claim.

**Bottom line:** this is **not a pure statistical artifact** — the PnL
reproduces exactly and the funding component is genuinely positive — but it is
**insufficient evidence** for the claimed funding-carry mechanism and is a
**binding REJECT** under the pre-registered gates. The audit stops here for
owner review.

## 1. Integrity and independent reconstruction

- Raw cache: 12 Binance USD-M USDT perpetuals, **391,256** 1h bars and
  **71,051** funding rows; independently checked for duplicates, NaN/non-finite,
  non-positive prices, OHLC ordering, negative volume and funding grid
  alignment: **0 issues**. All 24 raw file SHA-256 hashes match the committed
  manifest. The canonical manifest self-hash is reproducible.
- Pre-registration timeline: pre-registration commit
  `d5909e04b4aae976a5e4c1a08365fbad6ace3965` (2026-12-23T10:19:33Z), hash-record
  commit `5c1367ca103c4b421157211c8dcb64d2b5a7175d` at the same timestamp,
  record written 10:19:33.318Z with `validation_data_fetched=false`; manifest
  generated 10:24:44.979Z. Locked hash checks on all pre-registration files pass.
  No pre-registration hash or threshold was altered by this audit.
- The first fetch failed closed on a 1–2 ms funding-timestamp hour-grid jitter
  issue and was corrected before the final manifest; the final files pass all
  checks. Two independent keyless Binance API re-fetches (STRK week 1 and CKB
  week 99) matched every sampled kline and funding row exactly (169+169 bars,
  42+21 funding rows, zero mismatches).
- Window: 715 UTC daily buckets, 2025-01-06 through 2026-12-21; 102 Monday
  weekly periods, 2025-01-06 through 2026-12-14. **25,704** required 8h signal
  boundaries and **25,704** hold-period 8h boundaries checked across all
  12 pairs × 102 weeks: **0 missing**. Dynamic 1h/4h/8h schedules are present in
  the raw data and are used as settled events, with no zero-funding fallback.
- **Accounting parity:** an independent simulator (no imports of `v25_core` or
  `v25_run`) reproduces all 102 weekly price/funding/fee/net rows, pair
  attribution, long/short leg attribution, the 715-day daily series, and both
  G7 benchmarks to **< 1e-12 absolute** (machine precision). Reported total net
  is stored rounded to 8 decimal places; the 3.46e-9 difference is report
  rounding, not a discrepancy.
- **Causality/no-lookahead:** signal window is
  `[prev Monday 00:00Z, current Monday 00:00Z)`, decision at current Monday
  01:00Z, entry at 02:00Z open (one hour after decision), exit next Monday
  02:00Z open. Future-funding perturbation (all post-decision rates set to
  arbitrary value) leaves every signal unchanged; all hold funding events lie in
  `(entry_ms, exit_ms]`; exit-boundary inclusion is fail-closed. **No leakage or
  timing defect found.**
- Clean-room verification already recorded in `verification_v25.json` also
  passes; this audit adds raw-row reconstruction and independent statistical
  code.

### Reproduction scorecard (1x gross, 7 bps/side, all settled funding)

| Item | Reported | Independent audit | Result |
|---|---:|---:|---|
| Weekly periods | 102 | 102 | exact |
| Total net (linear fixed-base) | +143.0907% | +143.090688% | exact (rounding 3.5e-9) |
| Price PnL | +132.4276% | +132.427617% | exact |
| Funding PnL | +16.8231% | +16.823071% | exact |
| Fee cost | 6.1600% | 6.160000% | exact |
| Profit factor (weekly net) | 2.26003 | 2.2600304 | exact |
| Annualized daily Sharpe | 2.163991 | 2.1639912 | exact |
| Additive realized maxDD | 12.04% | 12.0416% | exact (reported rounded to 2 dp) |
| Halves (early / late daily) | +78.7849% / +64.3057% | same | exact |
| Positive quarters | 7/8 | 7/8 | exact; max share 21.2545% |
| Long / short leg net | +53.2814% / +89.8093% | +53.2814% / +89.8093% | exact |
| Max pair share | 26.3948% (CKB) | 26.3948% | exact |
| 2x / 3x fee stress net | +136.9307% / +130.7707% | same | exact; PF 2.1800 / 2.1033 |
| P(DD ≥ 15%) bootstrap | 0.4636 | 0.4636 | exact; gate limit ≤0.10 → **FAIL** |
| P(DD ≥ 10%) bootstrap | 0.844 | 0.844 | exact |
| BH raw p / q (3 V25 tests) | 0.00159984 / 0.00479952 | same: p = (1+15)/10001; 15 exceedances in 10,000 draws | exact; q ≤0.10 passes |
| DSR at n_trials=110 | 0.0 | 7.61e-11 | **FAIL** (<0.95) |
| CSCV PBO (3 candidates) | 0.0 | 0/70 failures | exact |
| Clean-room daily/benchmark rebuild | — | <1e-12 diff | exact |

## 2. Drawdown-risk gate (G7) — robust, severe failure

- The committed 5,000-run stationary bootstrap (Politis–Romano; block length
  from the locked Politis–White flat-top c=2 estimator, seed 20260101) gives
  **P(DD ≥ 15%) = 0.4636** and **P(DD ≥ 10%) = 0.844**. Our independent
  implementation reproduces both to machine precision.
- The block estimator returns **1.0 day** on the 715 daily returns because daily
  autocorrelations are small. This is not an artifact of a too-short block:
  diagnostic fixed stationary blocks of 5, 10, 21, 42 and 63 days (2,000 runs
  each, same seed) give P(DD ≥ 15%) = 0.436, 0.405, 0.407, 0.3865 and 0.392 —
  all far above the 0.10 gate. The bootstrap distribution has median maxDD
  **14.51%** and p95 **28.41%**; P(DD ≥ 20%) = 21.72%.
- The official 12.04% maxDD is computed on the protocol's **linear fixed-base
  additive** NAV. It is not the path of a compounding account. For disclosure,
  compounding the same weekly PnLs gives +269.38% and maxDD 22.26%; compounding
  the daily PnLs gives maxDD 24.89%. Those compounded diagnostics are not the
  pre-registered metric and are not used to change any gate; they confirm the
  risk is understated by referring only to the additive 12.04% figure.
- **Conclusion:** the risk rejection is not marginal, not seed-specific and not
  block-specific. It is robust to reasonable dependence assumptions.

## 3. Multiplicity (G8), return distribution and statistical validity

- **BH-FDR** bootstrap p-values (10,000 stationary-bootstrap draws, block 5,
  seed 20260102, centered means) are H1=1.0,
  H2 = (1+15)/(10,000+1) = 0.00159984 (15 bootstrap means ≥ observed) and
  H3=0.99870013. BH adjustment across the 3 V25 hypotheses gives H2
  **q=0.00479952**, passing q≤0.10. This test covers only the 3 V25 candidates;
  the 107 prior trials enter only through the pre-registered DSR.
- **DSR** uses exactly the 7 named daily streams (H1, H2, H3, BUY_HOLD,
  ALWAYS_LONG_SESSION, STATIC_LS, CONTINUATION), giving trial-Sharpe variance
  0.01802875, `n_trials=110`, expected max daily Sharpe **0.34426548**.
  Candidate daily Sharpe is **0.11326848** (annualized 2.163991), so
  **DSR = 7.61e-11** (reported 0.0) and the gate fails. The PSR against zero is
  0.999155. Diagnostic sensitivity: even with only 2 trials DSR is 0.886 (<0.95);
  with 3 trials it is 0.486; with 10 trials 0.0033. The failure does not depend
  on the exact count 110.
- **PBO = 0.0** (H2 is the in-sample best stream in all 70/70 CSCV splits, 8
  contiguous blocks). This is expected when the other two V25 candidates are
  strongly negative and the controls are weak; it indicates H2 beat H1/H3
  in-sample, not that H2 is robust against the broader search record or risk.
- **Distribution/concentration:** weekly PF is 2.260, 62/102 positive weeks;
  daily skew +0.933, kurtosis 11.88, only 360/715 positive days. The five best
  weeks produce **50.47%** of total net PnL (largest week +22.25%); five best
  days produce **31.33%**. Excluding the top five weeks leaves +70.87% over 97
  weeks with PF 1.624, annualized weekly Sharpe 1.362 and maxDD 13.5% — still
  positive, so the result is not solely one outlier, but substantially more
  fragile than the headline. One quarter (2026Q3) loses −16.24%.
- No arithmetic defect was found in PF, Sharpe, G5 quarter/half sums, DSR, BH or
  PBO. The rejection is mandated by the frozen gates and is consistent with the
  distribution's tail risk.

## 4. Return attribution and mechanism

The locked protocol's linear components are:

- **Price: +132.4276%** (92.55% of net PnL; 88.73% of gross price+funding);
  daily component annualized Sharpe 2.025, total positive days 359/715.
- **Funding: +16.8231%** (11.76% of net; 8.59% annualized on the initial base);
  daily funding component is positive and stable (601/715 positive days,
  component PF 8.11), but this component metric excludes the price risk carried
  by the same positions and is **not** an independently investable return.
- **Fees: −6.1600%** (turnover 88.0 gross units × 7 bps). Fee stress 2x/3x still
  leaves +136.93% / +130.77%, because the breakeven fee before other costs is
  about **169.6 bps/side**. Trading-fee level is not the reason for rejection.

Long leg net is +53.28% and short leg +89.81%. The largest single-pair share is
CKB at +37.77% of total net (26.39% share; price +34.98%, funding +3.42%);
EGLD +26.20%, JTO +21.44%, TAO +17.69%, and three pairs are negative (MEME,
PENDLE, NOT). Concentration passes the 35% single-pair gate, but the return is
still dominated by unhedged alt-coin relative price moves, not by collected
funding.

### Funding-schedule / ranking confound (audit finding, not a retest)

The locked signal is the **arithmetic mean per settled funding event**, not the
weekly total or an annualized rate. Of the 12 pairs, 7 are on a 4h schedule
(~42 events/week; STRK, ONDO, TAO, MEME, ETHFI, JTO, NOT) and 5 on an 8h
schedule (~21 events/week; XLM, EGLD, LDO, PENDLE, CKB); MEME also had 334 1h
events and one 2h event during the window. For equal annualized carry, an 8h
pair has roughly double the per-event rate of a 4h pair, so ranking raw
per-event mean mechanically favors shorting 8h names and longing 4h names.

Observed selection across 612 weekly sleeves:

- Longs: 216/306 (70.6%) are 4h names (schedule-blind expectation 7/12 = 58.3%;
  expected count 178.5).
- Shorts: 253/306 (82.7%) are 8h names (random share 5/12 = 41.7%; expected
  count 127.5).
- Overall schedule-aligned share = 469/612 = **76.63%** vs **50%** random.
- The aligned sleeves (long 4h + short 8h) contribute **77.52%** of gross
  price+funding PnL; all four schedule/leg cells are positive (long4 +37.34%,
  short8 +78.35%, long8 +19.34%, short4 +14.21% of gross).

The data also shows genuine carry differences (median per-pair weekly sum is
about 10.21 bp for 8h pairs vs 6.58 bp for 4h pairs; median per-event mean
0.486 bp vs 0.157 bp), so the tilt is not solely a unit error. But the factor
mixes “higher annualized funding” with “more frequent funding schedule”; it is
not a clean cross-sectional carry measure and should not be interpreted as one.

An **audit-only diagnostic** (not a candidate, not a retry, not to be promoted)
re-ranks the same 12 pairs by weekly total funding sum instead of per-event mean:
total net +144.71%, with funding +11.74%, price +139.78%, fees −6.81%, positive
weeks 64/102, but weekly-index halves collapse to early +119.22% / late +25.49%
(weekly-index split diagnostic, distinct from the protocol's daily-bucket G5
halves). This is
evidence that the result is sensitive to the funding-unit definition and late
sample performance; it is not a replacement strategy.

## 5. Funding accuracy, costs, liquidity and selection bias

- **Funding accounting:** sign convention `-w_i * rate` for signed weight is
  correct (long pays positive funding, short receives; low-funding long /
  high-funding short earns `-w*rate` when the spread is positive). All 25,704
  hold 8h boundaries have settled events; all 25,704 signal boundaries have at
  least one settled event; all events are included in `(entry, exit]` with no
  lookahead. Dynamic intervals are used as actual events. Raw sample re-fetch
  matches the exchange. No funding-accuracy defect found.
- **Timing:** decision at 01:00Z after the 00:00 signal close, entry 02:00Z,
  exit next Monday 02:00Z; no future funding or bar enters the signal.
- **Execution costs:** fee stress 2x/3x passes; breakeven fee 169.6 bps/side.
  However, 7 bps/side is a taker-fee assumption only: the protocol has **no
  spread, funding-borrow/margin, slippage, order-book or market-impact model**.
- **Liquidity/capacity (descriptive, trailing 24h quote volume at each of 495
  target-weight changes):**
  - $1M gross book: median trade = 0.88% of trailing 24h volume; p95 = 11.06%;
    max = 58.94%; 45.9% of trades >1%, 14.5% >5%, 6.3% >10% of 24h volume;
    entry-hour median = 18.28% of that hour's volume.
  - $10M gross book: median 8.76%, p95 110.62%, max 589.35% of trailing 24h
    volume; 45.9% of trades >10%.
  - $100M: median 87.56% of daily volume; clearly not executable at that size.
  This does not affect the exact reproduction of the backtest, but at a $1M
  book a material share of trades would likely face impact/spread beyond 7 bps;
  capacity is unproven and was not modeled.
- **Universe/selection:** 12 pairs were chosen at 2026-12-23T10:00Z (one day
  after the window end) from pairs that were still `TRADING` on Binance USD-M,
  onboarded by 2024-06-01, ranked by then-current 24h quote volume. Selection
  used metadata only before data fetch and no prior VIZHI pair-token overlap;
  that is a genuine attempt at clean pre-registration, but conditioning on
  still-trading/high-current-volume names at the end of the sample creates
  survivor/recency selection bias and excludes delisted pairs. A 12-pair
  all-altcoin cross-section is also too small for broad external validity.
- **No short-spot or hedge:** the strategy is long 3 / short 3 perps; it is not
  delta-neutral and has no spot leg, stop, or basis hedge. It is exposed to
  relative alt price moves, short squeezes in high-funding names, and basis
  risk. The large price PnL contribution is therefore not evidence of funding
  carry alone.

## 6. Placement against academic and open-source evidence

- **BIS Working Paper 1087, “Crypto carry”** (Schmeling, Schrimpf & Todorov,
  4 Apr 2023; *Management Science* DOI 10.1287/mnsc.2024.05069): documents large
  volatile crypto carry (up to 60% p.a.) driven by convenience yield,
  trend-chasing leveraged demand and scarce arbitrage capital; **high carry
  predicts future crashes** and rises with crash-risk insurance. It studies
  cash-and-carry (long spot / short futures) on BTC/ETH, not a 12-alt-perp
  unhedged cross-section. It supports the existence and crash-risk nature of
  crypto carry, not this specific rule's 92.5%-price return.
- **He, Manela, Ross & von Wachter, “Fundamentals of Perpetual Futures”**
  (arXiv:2212.06888v7, 17 Sep 2026): funding is the equilibrium payment from
  longs to shorts when perps trade above spot; deviations are large and priced
  with frictions. This validates the sign/mechanism of funding but not the
  claimed profitability of this unhedged implementation.
- **Open-source falsification context:** `Mykola-Quant/funding-rate-carry-
  falsification` (commit 14a0aeda326b7693febd79226074de4a7fa79fce; README states
  MIT) pre-registered delta-neutral single-asset BTC/ETH/SOL timing and found
  negative OOS mean net returns in every symbol×variant after 0.48% round-trip
  costs; SOL in-sample funding income was erased by basis drift. Its rule is
  different (single-asset, delta-neutral, threshold timing), so it is cautionary
  context, not a test of H2. `blitzcrieg1/sentinel-trader-research` claims
  ~10–20%/yr delta-neutral alt-perp carry with ~$100k capacity but no long live
  track record; `santzmr/funding-rate-arbitrage` (student study; license not
  declared in the repository metadata) reports −1.52% over 3.2 years on BTC
  after taker fees. These are weak corroborative context only.
- Net: the academic/OSS evidence makes a funding-carry mechanism **plausible**
  and explicitly warns about crash/cost/basis risk. It does **not** validate
  V25-H2's unhedged 12-alt, price-dominated, schedule-tilted result and does
  not override the failed risk/multiplicity gates.

## 7. What the audit does not establish

- The audit does not attempt to estimate an order-book impact curve, margin/
  liquidation path or spot-hedge implementation; those are unmodeled risks, not
  measured losses.
- It does not rerun H1/H3 or propose a replacement candidate; only H2 was in
  scope. No parameter, threshold or gate was changed.
- The positive funding component (8.59% gross annualized on initial base with
  low component variance) is real in this sample, but the component is not a
  standalone investable strategy and its stability beyond this 2-year window is
  unproven.
- Only two short raw-data windows were re-fetched from the exchange (all raw
  files were hash-checked against the manifest); external repo claims were
  inspected as context, not reproduced.

## 8. Independent native review

**Completed (2026-12-23T18:45Z):** GLM 5.3 Flash via authenticated native
`free-pi-cli`, isolated runtime/workdir, **VERDICT: PASS_WITH_REQUIRED_CHANGES**
(documentation precision only). The reviewer independently recomputed the
headline arithmetic, bootstrap risk (0.4636/0.844), BH p/q, DSR 7.61e-11 and
sensitivity, PBO, timing/funding completeness, schedule selection counts
(216/253 aligned), provenance shares, liquidity ratios and gate outcomes, and
confirmed that no retry/tuning/promotion occurred and that the
**INSUFFICIENT EVIDENCE / NOT A GENUINE VALIDATED SIGNAL** verdict is defensible.
The four documentation corrections were incorporated: (1) BH p notation fixed to
`(1+15)/10001`; (2) weekly-index 51/51 halves in the JSON renamed with a note
that only `daily_buckets.halves` is the protocol G5 split; (3) this §8 updated
from pending; (4) the maxDD scorecard row notes reported 2-dp rounding. The
review is recorded in `V25_H2_AUDIT_REVIEW.md`; full native stage/session
evidence is in `native_audit_review_stage.json`.
- Credit guard for the native review: **Free Unlimited** label verified for
  `glm-5.3-flash`; native `/usage` before and after was unchanged at
  **3,389/4,000** free credits, credit 0, bonus 1,000 (deltas 0); 25 GLM calls
  with local read/bash/write tools only and **0 server tools**. The 3,389
  starting balance reflects concurrent non-audit account usage before/independent
  of this session; this audit session consumed 0 credits. No FreePI API or paid
  model API was used.

## 9. Reproduction and evidence

From this audit worktree (base `research/v25-reset` commit `4d30a2d`):

```bash
/home/ubuntu/edge/.venv/bin/python tools/v25_h2_audit.py
/home/ubuntu/edge/.venv/bin/python -m pytest -q tests/test_v25_h2_audit.py tests/test_v25_reset.py
```

Raw cache: `/home/ubuntu/vizhi-autonomous/public-data/V25` (not committed).
Evidence files (SHA-256 at final run):

- `RAW_RECHECK_V25_H2_AUDIT.json` —
  `5d0c660f44cef5f44e874134f8d7bb9a9d8404a7e64a3924374dd600fee49385`
- `weekly_recheck_V25_H2.csv` —
  `29c0a2852027deaff9390d1fc201cc0a6dbac201868df48b3fe4349695f5c131`
- `daily_recheck_V25_H2.csv` —
  `4dd2c7f294658dc23776674811384ddba3219be5a21b489177d95bf77a0d6955`
- `pair_recheck_V25_H2.csv` —
  `4e2d354b8677114cd24ca23c320d32c4953fad181cce75b0bac1cf385893288d`
- `V25_H2_AUDIT_REVIEW.md` —
  `ff1948f0201fe8e54bcd20738077d9e1f03887d543dcc62b529b7a4db6edf4ef`
- `native_audit_review_stage.json` —
  `d9e170ad95aa8d982b1482f8c202203ee9d646eafe426d97de63af504383d6ab`
- Tool: `tools/v25_h2_audit.py`
  (`518341238b7c7ed55481d554d4e2f9733edaf4ca4a52b92d421878e6bb1ffd61`);
  tests: `tests/test_v25_h2_audit.py`
  (`11441b8ffc769fc8b87acafa4adb3e9e5a3bb817bd0052b88e1f912a9aec44e6`),
  **12 passed** (6 audit tests + 6 existing V25 tests).
