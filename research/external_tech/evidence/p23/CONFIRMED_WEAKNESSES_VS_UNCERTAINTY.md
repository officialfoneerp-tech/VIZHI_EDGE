# P23-REGIME — Confirmed Weaknesses vs Statistical Uncertainty vs Unverified Hypotheses

Generated: 2026-12-21 (UTC). Evidence: `streams_summary.json`,
`side_bias_summary.json/.md`, `regime_summary.json/.md`,
`trade_quality_summary.json/.md`, `statistics.json/.md`,
`forward_quality_summary.json/.md`, `parity_c2.json`, `parity_vol.json`,
`data_manifest.json`, and per-trade files under `trades/`.

## 1. Confirmed weaknesses / facts

These are directly measured or code-level confirmed; they do **not** by
themselves authorize a strategy change.

### 1.1 Short-signal dominance is mechanical, not a parity/execution bug

- C2 raw signals over 20 pairs / 2019-09..2026-12: **31,277** total,
  **18,070 SHORT (57.8%)** vs 13,207 LONG (42.2%). By causal BTC trend:
  bear 11,212 raw (10,450 SHORT / 762 LONG), bull 10,386 (1,764 / 8,622),
  range 9,679 (5,856 / 3,823).
- The frozen funding-tailwind gate (`carry = -side * rate >= 0.00005`)
  amplifies the asymmetry: C2 gate-pass **8,444 SHORT vs 1,138 LONG (88.1%
  SHORT)**; accepted `c2_funding_tailwind` **2,012 SHORT / 380 LONG (84.1%
  SHORT)**; `c2_funding_short_only` 2,012 SHORT only.
- VOL_EXPANSION_4H raw signals: **4,155** (2,934 SHORT = 70.6%); gate-pass
  **1,456 SHORT vs 113 LONG (92.8%)**; accepted `vol_funding_tailwind`
  **1,219 SHORT / 105 LONG (92.1%)**.
- Adaptive committed historical stream is **not** structurally short-biased:
  318 trades = 161 SHORT / 157 LONG (50.6% short).
- Forward mainnet books currently have **37/37 SHORT** closed trades; staging
  advisory Adaptive has 11/11 SHORT closed testnet trades (operations-only,
  D-V22-03), and staging Gold/Oil has 2 open XAU/USDT SHORT positions
  (operations-only, marks explicitly unavailable). No staging data is included
  in strategy/regime evidence.
- Exact same-source parity passes: C2 baseline 850/850, funding_tailwind
  321/321, funding_short_only 290/290 (0 diffs >1e-8; shipped
  `rf.simulate_pair` 850/850); VOL gate-first 357/357 (0 diffs >1e-8).
  The full-history C2 extension differs from the shorter committed replay only
  as documented in addendum 04 (earlier history/position sequence and ATR
  warm-up seed; one partial V4 final bar). No execution/parity defect explains
  the forward SHORT dominance.

### 1.2 Directional/regime dependence is statistically associated with performance

Pre-registered primary family (4 streams × 4 causal dimensions = 16
permutation tests, 10,000 permutations, seed 20261221, BH-FDR q=0.10):
**5/16 rejected** (descriptive association, not proof of a causal filter):

| Test | n | raw p | BH adj p | Bucket effect (exp R) |
|---|---:|---:|---:|---|
| c2_funding_tailwind :: btc_trend | 2392 | 0.0279 | 0.0893 | bull −0.0521 (n=456), bear +0.1097 (n=1051), range +0.1938 (n=885) |
| c2_funding_tailwind :: btc_reversal | 2392 | 0.0124 | 0.0496 | reversal_up −0.1723 (n=211), reversal_down +0.2426 (n=494), stable +0.0909 (n=1180) |
| vol_funding_tailwind :: btc_trend | 1324 | 0.0103 | 0.0496 | bull −0.0162 (n=246), bear +0.3352 (n=510), range +0.2725 (n=568) |
| vol_funding_tailwind :: btc_vol | 1324 | 0.0038 | 0.0304 | low +0.5740 (n=209), mid +0.2015 (n=505), high +0.1640 (n=610) |
| adaptive_committed :: btc_vol | 318 | 0.0014 | 0.0224 | high +0.4303 (n=179), low −0.6244 (n=45), mid −0.2732 (n=94) |

Other primary tests were not BH-rejected: c2_baseline btc_trend raw p=0.0479
(adj 0.1127), btc_vol/btc_reversal/pair_trend non-significant; c2_funding
btc_vol/pair_trend not significant; VOL btc_reversal/pair_trend not
significant; Adaptive trend/reversal/pair_trend not significant.
Secondary exploratory 32 bucket-vs-rest contrasts: 8/32 BH-rejected,
including c2_funding reversal_up vs rest −0.310R (adj 0.055), VOL bull vs
rest −0.318R (adj 0.026), VOL low-vol vs rest +0.393R (adj 0.016), Adaptive
high-vol vs rest +0.817R (adj 0.013), Adaptive low-vol vs rest −0.813R
(adj 0.070), C2 baseline bear vs rest −0.102R (adj 0.070), C2 funding bull
vs rest −0.200R (adj 0.072), VOL pair-bear vs rest +0.200R (adj 0.070).
CIs on many primary buckets still include zero; secondary contrasts are
exploratory and not a basis for filters.

### 1.3 Large unrealised-profit giveback / exit inefficiency is confirmed descriptively

All streams show substantial giveback after the best open point; winners and
losers must be read separately (R62/R63):

| Stream | Winners | Losers | Giveback med W / L (R) | MFE>=0.5R then ≤0 | MFE>=1R then ≤0 | Exit mix |
|---|---:|---:|---|---:|---:|---|
| c2_baseline | 2092 | 3810 | 0.604 / 1.510 | 1963 (33.3%) | 925 (15.7%) | TP 17.3%, SL 59.7%, Time 22.8%, End 0.1% |
| c2_funding_tailwind | 887 | 1505 | 0.605 / 1.498 | 776 (32.4%) | 375 (15.7%) | TP 18.4%, SL 58.4%, Time 23.1% |
| vol_funding_tailwind | 593 | 731 | 0.709 / 1.397 | 352 (26.6%) | 135 (10.2%) | TP 16.7%, SL 48.4%, Time 34.9% |
| adaptive_committed | 97 | 221 | 0.360 / 1.618 | 121 (38.1%) | 67 (21.1%) | TP 30.5%, SL 69.5% |
| gold_oil_actual | 36 | 45 | 0.197 / 1.516 | 24 (29.6%) | 12 (14.8%) | TP 43.2%, SL 51.9%, Time/End 4.9% |
| forward_mainnet (1m) | 9 | 28 | 0.502 / 1.626 | 16 (43.2%) | 5 (13.5%) | SL 28, Time 9, TP 0 |

Example: C2 baseline median MFE is 0.992R and median MAE −1.051R; winners
median MFE 2.966R vs losers 0.522R. Forward mainnet median MFE 0.761R, MAE
−1.208R, giveback 1.452R (p90 2.292R); 28/37 stopped, 9 time exits, 0 target
exits. This confirms the path/giveback weakness, but does not prove that a
different target/trailing rule would improve net expectancy (see §3).

### 1.4 Forward mainnet paper performance is negative in the current window

37 closed mainnet trades (all SHORT; 2026 entries; read-only snapshot):
win 24.3%, expectancy **−0.541R**, total −20.02R, PF 0.303, max drawdown
27.73R, bootstrap CI95 −1.027..0.030 (includes 0). 1m replay: entry fill
delay median 169 s (range 11–599 s), entry vs bar open median −1.8 bp
(mean −2.4 bp; ≈0.006R), first touch STOP 28 / Time/NA 9, gap-through-stop 0;
causal BTC context: trend bear 37/37; ATR vol low 27 exp −1.027R, high 8
exp +0.729R, mid 2 +0.936R; reversal_down 5 +0.400R, stable 32 −0.688R.
Execution/parity was clean in V22; the loss is a directional/regime episode
plus small-sample uncertainty, not a confirmed engine defect.

### 1.5 Historical profitability is modest and thin to costs

Full-history 20-pair replay expectations: C2 baseline +0.049R (CI −0.030..
0.124; PF 1.08; maxDD 132.6R), C2 funding +0.110R (CI −0.002..0.232; PF 1.18;
maxDD 70.5R), VOL funding +0.243R (CI 0.113..0.379; PF 1.47; maxDD 50.0R),
Adaptive committed +0.073R (CI −0.209..0.414; PF 1.10; maxDD 58.7R),
Gold/Oil actual +0.319R (n=81; CI −0.038..0.688; PF 1.59; maxDD 7.3R),
legacy supply_demand −0.193R (n=329; CI −0.369..−0.016), v2 −0.103R (n=143),
unified −0.066R (n=144). 3× fee/cost stress: C2 baseline −0.013R/PF 0.98,
C2 funding +0.044R/PF 1.07, VOL funding +0.171R/PF 1.31, Adaptive −0.010R/
PF 0.99. Chronological halves: C2 baseline +0.069/+0.036; C2 funding
+0.068/+0.135; VOL +0.129/+0.322; Adaptive −0.105/+0.216; forward
+0.729/−0.892 (first 8 vs last 29 entries). Legacy S&D remains negative and
its binding rejections stand; no revival.

### 1.6 Research-evidence defect found in V22 descriptive study

`tools/v22_market_condition_study.py::btc_context` used `btc[btc['ts'] <= ms]`,
which includes the 4h bar opening at the entry timestamp whose close/high/low
are future at decision time; it also split 30d realized vol at the cross-trade
median instead of causal trailing ATR ranks. Its high/low-vol labels
(22 high-vol 0% win vs 15 low-vol 60% win) are therefore not causal and are
superseded by P23 causal buckets (forward low ATR-vol 27 trades −1.027R vs
high 8 +0.729R). No strategy or paper state was affected. The original non-causal V22
artifact is preserved at `V22_market_condition_study_original_non_causal.*`;
the V22 script/evidence were corrected in place under owner T0 approval
(2026-12-21) with causal closed-bar alignment and hold window; original
preserved under `V22_market_condition_study_original_non_causal.*`. The
correction is recorded here and in `RESEARCH_DEFECT_LEDGER.md`; P23 causal
ATR-rank outputs remain authoritative for this investigation.

## 2. Statistical uncertainty (do not overstate)

1. **Small forward sample:** 37 closed mainnet trades vs 100-trade floor;
   expectancy CI includes 0 (−1.027..0.030); 37/37 SHORT is one directional
   episode (all 2026); no evidence of structural decay from 37 trades.
2. **Modest historical CIs:** C2 baseline and Adaptive CIs include 0;
   C2 funding CI includes 0 marginally; C2/VOL/Adaptive full-history data were
   already used in prior V18–V21 research, so this is retrospective
   descriptive evidence, not new out-of-sample validation.
3. **Multiple testing:** 5/16 primary tests rejected at BH q=0.10; tests are
   correlated (trend/vol/reversal share bars), CIs wide, effective independent
   count lower; secondary 8/32 exploratory contrasts are hypothesis-generating
   only. Per-bucket n<20 cells are marked insufficient (e.g., Gold/Oil
   estimated-funding n=13, Adaptive low-vol n=45, VOL pair-bull n=47).
4. **DSR diagnostic caveat:** with the conservative default trial Sharpe
   variance 1.0 and 103 ledger trials, expected max per-trade SR = 2.541 and
   DSR = 0.0 for every stream; this is an uninformative scale-conservative
   bound here (trade-level R units, not a return series), not evidence that
   strategies have zero edge. Proper future trial accounting must store
   cross-trial Sharpe variance; no new trial was run.
5. **MFE/MAE resolution:** historical streams use 1h OHLC extremes during
   hold; Gold/Oil uses 4h bars; forward uses committed 1m replay. Historical
   4h rule paths cannot resolve intrabar stop-vs-target ordering (stop-first
   assumption) and MFE/MAE extremes are not executable exit guarantees.
6. **Data/universe limitations:** liquid 20-pair survivorship-selected Binance
   USD-M universe; current listing set (not point-in-time delisted coins);
   boundary bars fetched keyless and validated, zero gaps;
   funding intervals dynamic (SOL 2h/4h/8h); no Gate data in the 2019–2026
   crypto panel; Gold/Oil actual XAU/CL histories start only 2025/2026.
7. **Cost/execution:** 7 bps/side + settled funding for historical replay;
   forward 1m replay shows small fill delay/slippage and zero gap-through; no
   demo/live execution study authorized; no real-money order.
8. **No causal proof:** regime buckets are associations at entry, not
   randomized interventions; external literature is mixed and mostly
   cross-sectional/other assets.

## 3. Unverified hypotheses (NOT tested as rules, NOT adopted)

- **H-A: regime-conditioned side/exposure filter** (e.g., avoid shorts in
  BTC bull/reversal_up, avoid trend entries in low-vol for Adaptive). Basis:
  primary associations above. Not implemented; prior V21-T1/T2 breadth gates
  were REJECTED_AT_DEV; requires new pre-registration, fresh unseen/forward
  window, long/short metrics, costs/funding, DSR/PBO/BH-FDR, no re-tuning.
- **H-B: exit management** (trailing stop, breakeven, earlier TP, shorter
  time cap, MFE-based exit). Basis: giveback table above. MFE is retrospective
  and low capture can be rational for trend-following; requires pre-registered
  exit-policy trial on fresh data with purged/embargoed or walk-forward
  validation, matched costs/funding, no parameter sweep.
- **H-C: funding filter decomposition / threshold** — separate funding carry
  from directional/regime selection; prior V19 IMP-1/2/3 and V21 breadth
  rejected; no threshold change.
- **H-D: Adaptive high-vol edge** — n=318, high +0.430R vs low −0.624R,
  CI wide; could be regime/sample artifact; needs fresh data and explicit
  regime model, not a fitted HMM on this sample.
- **H-E: Gold/Oil longer history / session/rollover robustness** — 81 actual
  trades, CI includes 0, only 2026; paper-only, collect forward.
- **H-F: external long-leg/vol-scaling/ensemble approaches** (R36/R37/R40)
  — untested in VIZHI; require new data/mechanism, pre-registration, fresh
  unseen evidence and owner approval.
- **H-G: portfolio allocation/risk changes** — out of scope; V21 T3/T4
  rejected; matched-risk portfolio bootstrap/MTM required; no risk changes.

## 4. Status labels

- **Confirmed:** short-bias mechanics, funding-gate directional amplification,
  primary regime associations listed in §1.2, giveback/exit-path description,
  current forward paper loss and clean execution parity, legacy S&D negative,
  V22 descriptive lookahead correction.
- **Statistical uncertainty:** all small-sample/CI/multiplicity/path-resolution
  items in §2; no decay claim and no new edge claim.
- **Unverified:** §3 hypotheses; all are NOT IMPLEMENTED.
- **Unchanged:** strategy rules, frozen strategies, `config.yaml`, risk
  limits, paper state, services, production/live trading; P2-1..P2-7 other
  than P2-3 investigation remain deferred.
