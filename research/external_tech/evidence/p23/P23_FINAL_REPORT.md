# P23-REGIME Final Report — Historical Regime, Short-Bias and Trade-Quality Investigation

**Date:** 2026-12-21 (UTC) · **Branch:** `research/p2-3-regime-investigation`
(worktree `/home/ubuntu/edge-v22`, based on `research/v22-p0-p1` @ `266ffd9`)
· **Owner scope:** P2-3 investigation only approved; V22 P0/P1 implementation
evidence accepted. **Safety:** no new strategy, no strategy rule change, no
`config.yaml`/risk/paper-state/service/production/live/real-money change; no
paid API/model/credit. P2-3 investigation stops at owner approval before any
strategy correction implementation. Existing paper monitoring continues
unchanged.

**Pre-registration:** `P23_PREREGISTRATION.md` committed **before** panel
build/analysis at `2665185`; addenda 01–05 committed before analysis at
`f583490`, `851159e`, `8f4489e`, `ccf0c9c`, `797f20d`
(boundary/funding layout, primary test family, parity interpretation,
current TP6 Gold/Oil stream). No threshold, feature, bucket, test, gate or
strategy rule was changed after results.

---

## 1. Executive summary

1. **Why predominantly SHORT?** It is mechanical from the frozen directional
   rules plus a funding-tailwind gate that structurally favours the side
   receiving positive funding, amplified by the 2026 bear/range window:
   - C2 raw signals over 20 pairs / 2019–2026: 31,277 signals,
     **18,070 SHORT (57.8%) / 13,207 LONG**. Bear regime raw signals are
     10,450 SHORT / 762 LONG; bull regime 1,764 SHORT / 8,622 LONG.
   - Funding gate (`carry = -side*rate >= 0.00005`) passes **8,444 SHORT vs
     1,138 LONG (88.1% SHORT)** for C2; accepted `c2_funding_tailwind`
     2,012 SHORT / 380 LONG (84.1% SHORT). VOL raw signals are 70.6% SHORT,
     gate-pass 92.8% SHORT, accepted `vol_funding_tailwind` 92.1% SHORT.
   - Adaptive's committed historical stream is balanced (161 SHORT / 157
     LONG, 50.6% SHORT); its small staging/forward subset is 11/11 SHORT but
     is testnet ops-only (D-V22-03, excluded from strategy evidence).
   - Current live mainnet books are 37/37 SHORT because the 2026 window was
     bearish/range with positive funding; all 37 entries have causal BTC
     trend `bear`. This is not an execution/parity defect: exact same-source
     parity passes C2 850/850 baseline, 321/321 funding, 290/290 short-only
     (and 850/850 shipped simulator), VOL 357/357 gate-first at 0 diffs
     >1e-8; forward 1m replay has 0 gap-through-stop.
2. **Does historical profitability depend on regimes?** Yes, statistically
   associated for 5/16 pre-registered primary tests (BH-FDR q=0.10):
   - `c2_funding_tailwind` × BTC trend (adj p=0.089): bull −0.052R,
     bear +0.110R, range +0.194R.
   - `c2_funding_tailwind` × BTC reversal (adj p=0.0496): reversal_up
     −0.172R, reversal_down +0.243R, stable +0.091R.
   - `vol_funding_tailwind` × BTC trend (adj p=0.0496): bull −0.016R,
     bear +0.335R, range +0.273R.
   - `vol_funding_tailwind` × BTC vol (adj p=0.0304): low +0.574R,
     mid +0.202R, high +0.164R.
   - `adaptive_committed` × BTC vol (adj p=0.0224): high +0.430R,
     mid −0.273R, low −0.624R.
   C2 baseline full-history overall is weak (+0.049R/trade, CI −0.030..0.124,
   PF 1.08, maxDD 132.6R); C2 funding +0.110R (CI −0.002..0.232, PF 1.18);
   VOL funding +0.243R (CI 0.113..0.379, PF 1.47); Adaptive +0.073R
   (CI −0.209..0.414, PF 1.10); Gold/Oil actual +0.319R (n=81, CI −0.038..
   0.688); legacy S&D V1 −0.193R (n=329), V2 −0.103R (n=143), unified
   −0.066R (n=144). Cost stress at 3× fees turns C2 baseline (−0.013R) and
   Adaptive (−0.010R) negative; C2 funding (+0.044R) and VOL (+0.171R)
   survive thinly. These associations are not causal proof and data were
   already used in prior research.
3. **Trade quality / giveback:** All streams give back substantial open
   profit. C2 baseline: 33.3% of trades reached ≥0.5R and closed ≤0; 15.7%
   reached ≥1R then ≤0; winners median giveback 0.604R vs losers 1.510R.
   VOL: 26.6% / 10.2%; Adaptive: 38.1% / 21.1%; forward 1m: 43.2% / 13.5%,
   median giveback 1.452R, 28/37 stop losses, 9 time exits, zero target
   exits. This confirms an exit/path-quality weakness but does **not** prove
   a tighter target/trailing rule improves net expectancy.
4. **Forward mainnet paper:** 37 closed trades (all SHORT), win 24.3%,
   expectancy −0.541R, total −20.02R, PF 0.303, max drawdown 27.73R, CI95
   −1.027..0.030 (includes 0); entry fill delay median 169 s (11–599 s),
   entry vs bar open median −1.8 bp, first touch STOP 28 / no-touch 9,
   0 gap-through-stop. Causal BTC context: bear 37/37; low ATR-vol 27 trades
   −1.027R vs high 8 +0.729R, mid 2 +0.936R. This is one directional/small-
   sample episode, not a proven structural decay.
5. **Data/integrity:** Unified verified 20-pair Binance USD-M 1h + settled
   funding panel 2019-09-08..2026-12-14 (per-pair listing start), 1,063,442
   bars, 133,082 funding events; 0 missing/duplicate/misaligned/OHLC/NaN/
   non-positive errors, 4 zero-volume flagged bars, funding 20/20 complete,
   20/20 boundary fetches validated (keyless public API; raw cache `/tmp/ve-p23`,
   manifest `data_manifest.json`, SHA-256 hashes). V22 descriptive study
   lookahead alignment defect found and corrected/superseded (see §7).
6. **Deliverable status:** investigation complete; **no correction
   implemented**. Correction plan (`P23_CORRECTION_PLAN.md`) recommends
   owner decisions only; T1–T4 unverified hypotheses; T5/T6/T7 continue
   paper/no change. P2-3 gate reached; owner approval required before any
   implementation.

---

## 2. Data, verification and parity

### 2.1 Panel

- 20 Binance USD-M perpetual pairs: core 8 (`BTC, ETH, SOL, XRP, DOGE, ADA,
  BNB, LTC`) + 12 (`AVAX, LINK, DOT, BCH, TRX, NEAR, APT, ARB, OP, SUI, INJ,
  ATOM`).
- Pre-2024 full listing history from verified `/tmp/ve-v19` (core 8) and
  `/tmp/ve-v21-unseen` (extra 12) caches with manifests and 0 funding-grid
  missing; recent 730 days from `/tmp/ve-qual`; exactly missing per-pair
  boundary bars fetched keyless from `https://fapi.binance.com/fapi/v1/klines`
  and validated (addendum 01). Common fixed cut `< 2026-12-15 00:00 UTC`.
- Funding includes dynamic intervals: SOL has 98 two-hour, 3 four-hour and
  6,825 eight-hour strides; all valid timestamps on 1h grid with ≤60 s
  settlement jitter; every 8h grid boundary present (addendum 02); all holds
  fail-closed if any settlement missing.
- Data manifest: `research/external_tech/evidence/p23/data_manifest.json` /
  `DATA_MANIFEST_P23.md`, PASS 20/20 pairs. Raw inputs stay in `/tmp`, not
  committed; only hashes/manifest/evidence committed.

### 2.2 Strategy streams and counts

| Stream | n | Scope |
|---|---:|---|
| `c2_baseline` | 5,902 | Frozen C2 trend_pullback, full-history 20-pair replay |
| `c2_funding_tailwind` | 2,392 | Frozen C2 + gate-first funding tailwind |
| `c2_funding_short_only` | 2,012 | Short-only variant (descriptive secondary) |
| `vol_funding_tailwind` | 1,324 | Frozen VOL_EXPANSION_4H + gate-first funding |
| `vol_unfiltered` | 3,352 | Unfiltered VOL description (secondary) |
| `adaptive_committed` | 318 | Existing committed Binance Adaptive 8-pair 12k-bar stream; no new replay |
| `gold_oil_actual` | 81 | Current TP6/SL3 funded actual XAU/CL (Gate+Binance), funding source known |
| `gold_oil_actual_estimated_funding` | 13 | Actual XAU/CL older Gate funding median fallback; secondary, excluded primary inference |
| `gold_oil_paxg` | 47 | PAXG spot token long-only supplementary; never substituted for XAU/CL |
| `legacy_supply_demand` | 329 | Rejected legacy V1 stream, descriptive context only |
| `legacy_supply_demand_v2` | 143 | Rejected legacy V2 |
| `legacy_supply_demand_unified` | 144 | Rejected legacy Unified |
| `forward_mainnet` | 37 | Live mainnet paper books at read-only cutoff; 1m replay metrics |
| staging ops-only | 11 closed / 2 open | Adaptive testnet 11 SHORT + Gold/Oil XAU open SHORT; D-V22-03 excluded from strategy evidence |

Per-trade CSV+JSON: `trades/trades_<stream>.csv.gz` + `trades_<stream>.json`;
columns include pair, side, entry/exit, risk0, R, reason, bars, entry gap,
entry-time fields, MFE/MAE/time-to-MFE/time-to-MAE, capture, giveback,
MFE≥0.5/1/2R, MFE>0-but-loss, winners-MAE, target/exit efficiency, causal
context (`btc_trend`, `btc_vol`, `btc_reversal`, `pair_trend`, funding
carry, trailing returns), ex-post pair/BTC hold returns (clearly separated),
year/quarter, source, book and flags.

### 2.3 Parity/verification

- C2 exact same-source parity (`parity_c2.json`): baseline 850/850,
  funding_tailwind 321/321, funding_short_only 290/290, shipped
  `regime_framework.simulate_pair` 850/850; 0 value diffs >1e-8 across 8/8
  pairs. Full-history unified replay differs from the shorter committed
  stream only by documented earlier-history trades/position-sequence and
  small ATR warm-up seed differences (addendum 04); no rule/execution-loop
  mismatch.
- VOL exact 730-day source parity (`parity_vol.json`): 357/357 trades,
  0 missing/extra/value diffs >1e-8.
- Causality: all regime features use closed 4h bars (`ctx_bar_ts + 4h <=
  entry_ms`); verify in tests (`tests/test_p23_investigation.py`).
- No data interpolation; no fallback venue; no fabricated marks; staging
  excluded from strategy statistics.

---

## 3. Q1 — Why predominantly SHORT?

**Confirmed mechanism (not a bug):**

- C2 rule `trend_pullback` is direction-symmetric in structure (LONG when
  EMA50>EMA200 and pullback near EMA20; SHORT on mirror). Raw counts follow
  market composition: 31,277 raw C2 signals, 18,070 SHORT (57.8%); bear
  regime 10,450 SHORT vs 762 LONG; bull 1,764 SHORT vs 8,622 LONG; range
  5,856 SHORT vs 3,823 LONG. Years 2020–2021 had LONG-majority raw signals
  (2021: 2,237 LONG / 1,752 SHORT); 2022–2026 had SHORT-majority (2022:
  3,074 SHORT / 1,259 LONG; 2026: 3,202 / 1,883).
- Funding gate adds a large directional tilt: C2 gate pass 8,444 SHORT vs
  1,138 LONG (88.1% SHORT); 2026 gate pass 917 SHORT / 274 LONG. VOL raw
  4,155 (2,934 SHORT / 1,221 LONG; 70.6% SHORT); gate pass 1,456/113
  (92.8% SHORT); accepted 1,219/105 (92.1% SHORT). Positive funding
  historically paid shorts, so a simple `carry = -side*rate >= +0.00005`
  filter selects SHORT when rates are positive.
- Current live books: 37/37 forward mainnet SHORT (2026), 11/11 staging
  Adaptive testnet SHORT, 2 open Gold/Oil XAU shorts (ops-only). All 37
  forward trades had causal BTC trend `bear` at entry; 27 had causal low
  ATR-vol, 8 high, 2 mid.
- Adaptive committed history is not structurally short (161 SHORT / 157
  LONG); its staging/starter sample is just a current-window subset.
- Rule condition audit + parity + 1m forward replay show no engine/execution
  reason for the SHORT dominance. The previous V22 explanation (broad rally
  against all-short exposure + small sample) is consistent with P23 causal
  context: forward losses are concentrated in the low-ATR-vol stable-bear
  bucket (27 trades −1.027R), while the 8 high-vol trades were +0.729R.

**Caution:** short-side full-history expectancy was positive in our sample
(C2 baseline SHORT +0.056R vs LONG +0.041R; C2 funding SHORT +0.144R vs LONG
−0.069R side-diff BH-significant; VOL SHORT +0.264R vs LONG +0.005R;
Adaptive SHORT +0.203R vs LONG −0.061R), but in bull/reversal_up buckets it
turned negative (C2 funding bull −0.052R, reversal_up −0.172R; VOL bull
−0.016R) and the live forward sample lost heavily. This is a regime-tail
asymmetry, not a permanent "shorts better" conclusion.

---

## 4. Q2 — Regime dependence

Primary pre-registered family: 4 streams × 4 dimensions = 16 permutation
tests (10,000 permutations, seed 20261221), BH-FDR q=0.10: **5 rejected**.
Detailed tables/CIs are in `statistics.json/.md` and `regime_summary.json/.md`.

| Stream | Overall n / win / exp / PF / maxDD / CI95 | Side split (LONG / SHORT exp) | Key regime buckets |
|---|---|---|---|
| c2_baseline | 5902 / 35.45% / +0.0492R / 1.078 / 132.6R / −0.030..0.124 | +0.0408 / +0.0565 | BTC trend adj p=0.113 (bear −0.019, bull +0.068, range +0.098); no primary-dim rejection |
| c2_funding_tailwind | 2392 / 37.08% / +0.110R / 1.180 / 70.5R / −0.002..0.232 | −0.0693 / +0.1438 (BH rejected) | BTC trend adj p=0.089 (bull −0.052, bear +0.110, range +0.194); BTC reversal adj p=0.0496 (up −0.172, down +0.243, stable +0.091); pair bull −0.057, bear +0.145 |
| vol_funding_tailwind | 1324 / 44.79% / +0.243R / 1.468 / 50.0R / 0.113..0.379 | +0.0051 / +0.2635 | BTC trend adj p=0.0496 (bull −0.016, bear +0.335, range +0.273); BTC vol adj p=0.0304 (low +0.574, mid +0.202, high +0.164); pair bear +0.352, range +0.159, bull +0.053 (n47) |
| adaptive_committed | 318 / 30.50% / +0.073R / 1.100 / 58.7R / −0.209..0.414 | −0.0605 / +0.2033 | BTC vol adj p=0.0224 (high +0.430, mid −0.273, low −0.624); trend/reversal/pair trend not rejected |

Other descriptive streams: `c2_funding_short_only` 2012 / +0.144R / PF1.24 /
CI 0.014..0.275; `vol_unfiltered` 3352 / +0.123R / PF1.21 /
CI 0.031..0.217; `gold_oil_actual` 81 / +0.319R / PF1.59 / CI −0.038..0.688
(pair trend bear +0.402 n35, bull +0.536 n33, range −0.452 n13); PAXG 47 /
+0.669R supplementary; legacy S&D all negative; `forward_mainnet` 37 /
−0.541R / PF0.30 / CI −1.027..0.030. Chronological halves: C2 baseline
+0.069/+0.036, C2 funding +0.068/+0.135, VOL +0.129/+0.322, Adaptive
−0.105/+0.216, Gold/Oil +0.314/+0.321, forward +0.729/−0.892. Calendar-year
tables are in `REGIME_SUMMARY_P23.md` (e.g., VOL 2021 −0.133R vs 2022 +0.499R,
2025 +0.430R, 2026 +0.488R; C2 baseline 2020 −0.024R, 2025 −0.027R,
2021 +0.128R; Adaptive 2023 −0.388R, 2025 −0.362R, 2026 +0.798R).

Secondary exploratory 32 bucket-vs-rest contrasts: 8 BH-rejected (see
§1.2/`STATISTICS_P23.md`); they are hypothesis-generating only and do not
authorize a filter (V21 breadth/correlation rejections remain binding).
DSR with conservative default trial variance 1.0 × 103 trials yields 0.0 for
all streams — report as uninformative conservative bound due trade-R units,
not as evidence of no edge; no new trial was run.

---

## 5. Q3 — Every-trade quality: entry, exit, MFE/MAE, giveback

Exact definitions and per-trade data are in `trades/` and
`TRADE_QUALITY_SUMMARY_P23.md` / `FORWARD_QUALITY_P23.md`. Historical MFE/MAE
use unified 1h OHLC bars during hold; Gold/Oil uses 4h bars; forward mainnet
uses committed 1m replay; OHLC extremes do not claim intrabar order.

| Stream | MFE med | MAE med | Giveback med | % MFE≥1R | % MFE≥0.5R then loss | % MFE≥1R then loss | Winners / losers giveback med |
|---|---:|---:|---:|---:|---:|---:|---|
| c2_baseline | 0.992R | −1.051R | 1.302R | 49.7% | 33.3% | 15.7% | 0.604 / 1.510 |
| c2_funding_tailwind | 1.047R | −1.045R | 1.284R | 51.3% | 32.4% | 15.7% | 0.605 / 1.498 |
| vol_funding_tailwind | 1.064R | −0.956R | 1.194R | 52.2% | 26.6% | 10.2% | 0.709 / 1.397 |
| adaptive_committed | 1.034R | −1.109R | 1.401R | 50.6% | 38.1% | 21.1% | 0.360 / 1.618 |
| gold_oil_actual | 1.295R | −1.007R | 1.088R | 58.0% | 29.6% | 14.8% | 0.197 / 1.516 |
| forward_mainnet (1m) | 0.761R | −1.208R | 1.452R | 32.4% | 43.2% | 13.5% | 0.502 / 1.626 |

- **Entry quality:** historical rules enter at next open by construction
  (parity checked); forward 1m entries filled median 169 s after bar open
  (range 11–599 s), entry vs bar open median −1.8 bp (mean −2.4 bp; for
  shorts this is slightly adverse, ~0.006R), first-touch STOP 28, no-touch
  9, gap-through-stop 0.
- **Exit mix:** C2 baseline TP 17.3% / SL 59.7% / Time 22.8%; C2 funding
  18.4% / 58.4% / 23.1% / End ~0.1%; VOL 16.7% / 48.4% / 34.9%;
  Adaptive 30.5% / 69.5%; Gold/Oil 43.2% / 51.9% / Time 4.9%; forward
  0 TP / 28 SL / 9 Time.
- **Directional exposure:** overall shorts vs longs: C2 baseline 3170/2732,
  C2 funding 2012/380, VOL 1219/105, Adaptive 161/157, Gold/Oil 44/37
  (PAXG only 47 LONG supplementary), forward 37/0. Side/regime detail in
  `regime_summary.json` (`by_regime_side` for primary streams).
- Interpretation: giveback is large and consistent with fixed 3R/6% targets,
  30/20-bar caps and stop-first exits; do not conclude a tighter target or
  trailing stop helps without a pre-registered OOS test (external R41/R49–R51/
  R62/R63 warn both ways).

---

## 6. Q4/Q5 — External research comparison and correction plan

See `EXTERNAL_RESEARCH_P23.md` (R33–R71; R1–R32 in V22) and
`COMPARISON_MATRIX_P23.md` for the full matrix. Key synthesis:

- External crypto momentum literature is consistent with **regime/tail
  fragility and short-leg jump risk** (R33–R35/R38/R44/R58), not a simple
  permanent short or long edge; our short-side full-history profits are
  regime-concentrated and fail in bull/reversal_up/forward-rally windows.
- Funding/carry is a real mechanism and cost (R42–R45/R61), not a free
  neutral filter; our gate-pass is 88–93% short and dynamic funding intervals
  were observed. Funding/carry extremes predict crashes externally (R44).
- Trend-following literature (R56–R59) supports modest long-horizon positive
  skew with reversal losses and correlation clustering; our C2/VOL results
  show modest expectation, thin 3× cost margins, reversal weakness and
  correlated all-short forward drawdown.
- Exit/giveback literature (R62/R63/R41/R49–R51) confirms giveback is worth
  monitoring but MFE is retrospective and exit changes require out-of-sample
  proof.
- Causal regime/multiple-testing/validation standards (R53–R55/R64–R67/R1–R32)
  reinforce: filtered/expanding-window regime inference, truncation lookahead
  tests, purged/embargoed CV with no claim that CPCV is strictly forward,
  DSR/PBO/BH-FDR accounting, and licence/security gates before any dependency
  (vectorbt Commons Clause and backtesting.py AGPL rejected for product;
  in-repo tools sufficient). No external code was copied/adopted.

**Correction plan:** `P23_CORRECTION_PLAN.md` — all items are recommendations
only, NOT IMPLEMENTED. Summary:
- **T0** fix/monitor evidence (causal context, per-trade MFE/MAE/side/regime/
  funding monitoring; low risk).
- **T1/T2** future pre-registered C2/VOL regime/side or funding-selection
  hypotheses only; fresh unseen/forward data; preserve V21/V19 rejections;
  require all validation gates.
- **T3** future pre-registered exit-policy trial for giveback; no parameter
  sweep; fresh data/costs/funding/MTM.
- **T4** Adaptive volatility/regime hypothesis only; preserve frozen strategy/
  disabled modes; new pre-registration.
- **T5/T6/T7** Gold/Oil continue paper/no correction; legacy S&D keep rejected;
  forward mainnet books continue unchanged, await 100 trades/sequential
  monitor, no risk/allocation change.

---

## 7. Confirmed weaknesses, uncertainty, unverified hypotheses

- **Confirmed:** short-bias mechanics (§3); 5/16 primary regime associations
  (§4); trade-quality giveback pattern (§5); current forward paper loss with
  clean execution parity; historical expectations modest/thin-to-costs; legacy
  S&D negative; V22 descriptive lookahead alignment defect.
- **Statistical uncertainty:** n=37 forward vs 100 floor and CI includes 0;
  historical data reused/in-sample; multiple correlated tests; wide bucket
  CIs; DSR default variance uninformative; 1h/4h path resolution vs 1m
  forward; survivorship/listing universe; dynamic funding intervals; no
  causal proof, no decay claim, no new edge claim.
- **Unverified hypotheses:** T1–T4 above; external ensemble/vol-scaling/
  alternative-data ideas; portfolio/risk changes; none implemented or
  promoted.
- **Correction of prior evidence:** V22 `tools/v22_market_condition_study.py`
  used `ts <= entry_ms` (includes entry-time 4h bar with future close) and a
  30d realized-vol median split; its high/low-vol labels are non-causal and
  superseded by P23 causal ATR buckets (forward low ATR-vol 27 trades
  −1.027R vs high 8 +0.729R). The original non-causal V22 artifact is preserved at
  `V22_market_condition_study_original_non_causal.*`; V22 script/evidence were corrected under owner T0 approval (2026-12-21)
  with causal closed-bar alignment and hold window; original preserved under
  `V22_market_condition_study_original_non_causal.*`; `RESEARCH_DEFECT_LEDGER.md`
  records the correction; no strategy impact. P23 causal ATR-rank buckets
  remain authoritative for P2-3.

---

## 8. Files, reproducibility, and status

**Evidence directory `research/external_tech/evidence/p23/`:**
`P23_PREREGISTRATION.md` + addenda 01–05; `data_manifest.json` /
`DATA_MANIFEST_P23.md`; `parity_c2.json`, `parity_vol.json`;
`streams_summary.json`; `trades/trades_<stream>.csv.gz` + `.json`;
`forward_snapshot_p23.json`, `staging_ops_only.json`;
`side_bias_summary.json/.md`; `regime_summary.json/.md`;
`trade_quality_summary.json/.md`; `forward_quality_summary.json` /
`FORWARD_QUALITY_P23.md`; `statistics.json/.md`; `raw_signals.csv.gz`;
`EXTERNAL_RESEARCH_P23.md` + `oss_metadata_p23.json`;
`COMPARISON_MATRIX_P23.md`; `CONFIRMED_WEAKNESSES_VS_UNCERTAINTY.md`;
`P23_CORRECTION_PLAN.md`; `evidence_manifest.json` (SHA-256 of every
P23 committed evidence file); this report.

**Tools:** `tools/p23_build_panel.py`, `tools/p23_common.py`,
`tools/p23_replay_streams.py`, `tools/p23_signal_analysis.py`,
`tools/p23_analysis.py`, `tools/p23_extra_tables.py`;
tests `tests/test_p23_investigation.py`.

**Reproduce (fresh checkout; caches are in `/tmp` and not committed):**
```bash
cd /home/ubuntu/edge-v22
/home/ubuntu/edge/.venv/bin/python tools/p23_build_panel.py
/home/ubuntu/edge/.venv/bin/python tools/p23_replay_streams.py
/home/ubuntu/edge/.venv/bin/python tools/p23_signal_analysis.py
/home/ubuntu/edge/.venv/bin/python tools/p23_analysis.py
/home/ubuntu/edge/.venv/bin/python tools/p23_extra_tables.py
/home/ubuntu/edge/.venv/bin/python tools/p23_evidence_manifest.py
/home/ubuntu/edge/.venv/bin/python -m pytest -q tests/test_p23_investigation.py
```

**Verification:** new P23 tests **8 passed**; targeted combined P23+V22
suites **22 passed**; full regression suite `/home/ubuntu/edge/.venv/bin/python
-m pytest -q` with the local gitignored runtime caches: **1867 passed, 16
skipped, 193 warnings, 31 subtests passed in 372.28s (0:06:12)**, exit 0
(1859 previous P0/P1 passes + 8 new P23 tests).

**Status: investigation complete, docs/evidence committed and pushed;
strategy corrections NOT IMPLEMENTED; STOP at owner approval.** Existing
paper monitoring continues; P2-1/P2-2/P2-4..P2-7 remain deferred. No
production/live/real-money order or service/config/risk/paper-state change.
