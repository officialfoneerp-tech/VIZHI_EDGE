# V22 Audit Register — V1–V21 (deduplicated)

Generated 2026-12-21. Parsed 103 experiment/trial rows and rolled them into 13 deduplicated families. Source index hashes 309 committed files.

## Deduplicated families

| Family | Versions | IDs | Conclusion | Source |
|---|---|---|---|---|
| Supply & Demand (V1/V2/Unified/Rejection-confirmed) | V1-V17 | SD-V1, SD-V2, SD-U, SD-RJ | REJECTED/RETIRED; repeated filters (structure, BOS, quality, rejection) all negative after costs/funding | docs/recovery/STRATEGY_TRIAL_LEDGER.md; STRATEGY_EXPERIMENT_LEDGER.md V17-SD |
| Adaptive Pro / Adaptive market filter | V1-V19 | ADP-0, ADP-MF, ADP-WF, ADP-WF2, ADP-CONC, V17-ADP/ADP1/ADP2/ADP3, V18-730, V18-ADP-LOCK | PAPER_ONLY / downgraded INSUFFICIENT_EVIDENCE: 730d +0.094R PF1.12, fold1 negative, edge concentrated in June 2026 short crash; variants not material | STRATEGY_EXPERIMENT_LEDGER.md V17/V18; V18_STRATEGY_MASTER_REPORT.md |
| Trend continuation / EMA pullback (TREND) | V1-V17 | TREND | REJECTED | STRATEGY_TRIAL_LEDGER.md |
| Crypto momentum & mean reversion (M1-M3, H4, H5) | V1-V17 | M1, M2, M3, H4, H5 | REJECTED across Gate and Binance; no portfolio-level edge | STRATEGY_TRIAL_LEDGER.md; MOMENTUM_RESEARCH.md |
| Perp funding carry (H6, CARRY-8H, CARRY-7D, H7) | V1-V17 | H6, CARRY-8H, CARRY-7D | REJECTED: gross carry real but negative net at taker fees; 7d amortisation negative expectancy | STRATEGY_TRIAL_LEDGER.md; FUNDING_CARRY_RESEARCH.md |
| Gold/Oil/PAXG Donchian breakout | V1-V17 | GOLD-XAU, OIL-CL, GOLD-PAXG, GOLD/OIL-R2, V5-GOLD, V17-GOLD | PAPER_ONLY/INSUFFICIENT_EVIDENCE (n small); PAXG spot shorts and incomplete funding withdrawn then corrected | STRATEGY_TRIAL_LEDGER.md; GOLD_OIL_RESEARCH.md; STRATEGY_EXPERIMENT_LEDGER.md V17-GOLD |
| Portfolio risk controls (DERISK, CORR-0.8, XASSET, V5-BUDGET) | V1-V18 | DERISK, CORR-0.8, XASSET, V5-BUDGET | REJECTED/NOT ENABLED/INCONCLUSIVE: no rule improves matched-risk portfolio across folds | STRATEGY_TRIAL_LEDGER.md; DRAWDOWN_CONTROL_RESEARCH.md; CORRELATION_CONTROL_RESEARCH.md |
| C2 trend_pullback frozen baseline | V4-V20 | B-C2, V20-C2-E1 | RESEARCH BASELINE: 730d +0.061R, 365d +0.126R; unseen pre-2024 PASS n=1833 +0.0724R PF1.118; paper book running | STRATEGY_EXPERIMENT_LEDGER.md V17-B; V20_CONSOLIDATED_REPORT.md |
| C2 funding tailwind / short-only / E4 | V17-V20 | V17-C2F, V17-C2T, V18-BOOKS, V18-C2-REGIME, V20-C2-E2, V20-C2-E3, V20-C2-E4 | RESEARCH CANDIDATES (E2/E3 unseen PASS; E4 REJECTED_OOS); forward books c2_ft/c2_short running, not qualified | STRATEGY_EXPERIMENT_LEDGER.md; V20_CONSOLIDATED_REPORT.md |
| V18 mechanism family (MOM/TREND/VOL/RSI2/FUNDING_DIV) | V18 | V18-MECH-1, V18-MECH-2, V18-MECH-3, V18-MECH-4, V18-MECH-5, V18-CONT-1, V18-OI | MECH1/2/4 REJECTED; MECH5 INSUFFICIENT; MECH3 PROMISING then VOL+funding (V19-CORR1) research candidate; OI pilot rejected | STRATEGY_EXPERIMENT_LEDGER.md V18; V18_STRATEGY_MASTER_REPORT.md |
| VOL expansion + funding tailwind | V18-V21 | V19-CORR1, V19-E1, V19-E2, V19-IMP-1, V19-IMP-2, V19-IMP-3, V19-VOL-IMPL | CORR1 corrected gate-first n=357 +0.4483R PF1.978; E1 unseen PASS n=436 +0.1408R PF1.254; improvement variants REJECTED_OOS; paper book running | STRATEGY_EXPERIMENT_LEDGER.md V19; V19_CONSOLIDATED_REPORT.md |
| V21 breadth/portfolio trials | V21 | V21-T1, V21-T2, V21-T3, V21-T4 | ALL REJECTED_AT_DEV (expectancy/PF/return-retention gates); holdout/unseen not evaluated | STRATEGY_TRIAL_LEDGER.md; V21_CONSOLIDATED_REPORT.md |
| Risk/measurement tools & monitor fixes | V5-V20 | V5-MTM, V5-REGIME, V5-META, V16.7 windows, V20-MON-FIX, V20-VOL-GLITCH | V5-MTM ADOPTED as risk engine; V5-REGIME diagnostic only; V5-META rejected; V16.7 windows PASS except historical FAIL kept; monitor fix verified not deployed | STRATEGY_TRIAL_LEDGER.md; V20_CONSOLIDATED_REPORT.md; V21_CONSOLIDATED_REPORT.md |

## All recorded rows

| ID | Status | Decision | Result (truncated) | Source |
|---|---|---|---|---|
| SD-V1 | REJECTED | REJECT | 20p −0.212R; 5k −0.211R; 9k −0.180R; holdout +0.179R then −0.281R | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| SD-V2 | REJECTED | REJECT | 20p −0.160R; 5k +0.025R unstable; 9k −0.181R; holdout −0.245R | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| SD-U | REJECTED | REJECT | +0.0483R/PF 1.078; 1st half −0.0346R; doubled costs −0.0866R/PF 0.877 | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| ADP-0 | PAPER_OR_RESEARCH_ONLY | PAPER_ONLY (venue-unstable) | 20p +1.046R; 9k +0.718R; holdout +0.545R; post-R03 extended Binance production −16.94%/DD17.33%, Gate +89.45%/DD11.34%; forward 0 trades | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| ADP-MF | OTHER | KEEP 35 | +0.845R/PF 2.69 vs all modes +0.555R/PF 1.93 | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| TREND | REJECTED | REJECT | −0.056R; 5k −0.191R | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| M1 | REJECTED | REJECT | Raw +0.113R Gate / −0.022R Binance; portfolio −17.10% / −5.93% | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| M2 | REJECTED | REJECT | Raw −0.248R Gate / +0.004R Binance; portfolio −15.58% / +14.42% | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| M3 | REJECTED | REJECT | Raw −0.035R Gate / +0.110R Binance; portfolio −3.91% / +7.37% | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| H4 | REJECTED | REJECT | Gate raw +0.005R / portfolio −3.06%; Binance raw −0.117R / portfolio −6.41% | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| H5 | REJECTED | REJECT | Gate +0.0003R raw / −15.04% portfolio; Binance −0.146R / −5.91% | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| GOLD-XAU | PAPER_OR_RESEARCH_ONLY | PAPER_ONLY | Gate +10.1R/PF2.07; Binance +8.8R/PF1.60 | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| OIL-CL | PAPER_OR_RESEARCH_ONLY | PAPER_ONLY | Gate +5.0R/PF1.40; Binance +4.0R/PF1.29 | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| GOLD-PAXG | PAPER_OR_RESEARCH_ONLY | PAPER_ONLY | +36.3R, PF 2.58 | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| SD-RJ | REJECTED | REJECT | Binance −0.355R/PF 0.345 (n=29), portfolio −13.65 %/DD15.16 %; Gate −0.317R/PF 0.409 (n=25), portfolio −14.95 %/DD14.95 % | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| ADP-WF | PAPER_OR_RESEARCH_ONLY | PAPER_ONLY (fold 1 negative in every profile) | baseline −16.04/+17.24/+57.82/+77.77 %; conservative −10.45/+2.53/+10.84/+12.08 % (DD ≤ 10.76 %); production −15.18/+11.83/+66.60/+47.38 % | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| ADP-WF2 | PAPER_OR_RESEARCH_ONLY | See `WALKFORWARD_ALIGNMENT_AUDIT.md`; status unchanged PAPER_ONLY | fold 1 -16.04 %/-10.93 %/-15.18 % (baseline/conservative/production) - unchanged from ADP-WF | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| CARRY-8H | REJECTED | REJECT (fees) | Gross carry positive, net negative at both venues (fee 0.14 % RT > one settlement) | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| CARRY-7D | REJECTED | REJECT | n=769, exp **−0.0729 R**, PF 0.912, funding P&L −30 R (a credit), unseen-universe exp −0.0877 R; best neighbour PF 1.14 | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| GOLD/OIL-R2 | PAPER_OR_RESEARCH_ONLY | PAPER_ONLY (sample size) | All five positive (PF 1.57–2.88); doubled cost survives (PF 1.48–2.72); 4/5 both halves positive; n=9–23 | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| DERISK | REJECTED | REJECT (not supported) | Fold 1 improves in every profile (−16.04→−15.11 etc., DD −1 pp) but folds 2–4 lose far more; mean return falls for 2 of 3 profiles; 1/4 folds improved | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| CORR-0.8 | NOT_ADOPTED | NOT ENABLED (helps only the 0.5 % book) | baseline 34.20→28.44 % and DD 16.73→18.00; production 27.66→24.67 % and DD 16.61→19.05; **conservative 3.63→3.53 % and DD 11.24→8.59** (fold 1 −10.93→−8.21) | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| ADP-CONC | PAPER_OR_RESEARCH_ONLY | Descriptive; PAPER_ONLY unchanged | Top-2 pairs = 80.9–102.7 % of the edge; removing BNB+ETH leaves +0.04 R on 12k; BTC negative in all three | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| XASSET | OTHER | COMBINED_NOT_BETTER | conservative: combined +16.61 %/DD5.84 (R/DD 2.84) vs metals alone +12.45 %/DD4.11 (R/DD 3.03); production arm dominated by the drawdown brake | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| V21-T1 | REJECTED | REJECTED_AT_DEV (holdout/unseen not evaluated) | dev cand n=1141 +0.0086 R PF 1.013 maxDD −88.64 R vs base n=1381 +0.0225 R PF 1.034 maxDD −112.49 R; expectancy/PF fail dev gate | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| V21-T2 | REJECTED | REJECTED_AT_DEV (holdout/unseen not evaluated) | dev cand n=218 +0.4023 R PF 1.846 maxDD −16.83 R vs base n=284 +0.4620 R PF 2.021 maxDD −15.75 R; expectancy/PF/maxDD fail dev gate | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| V21-T3 | REJECTED | REJECTED_AT_DEV (holdout/unseen not evaluated) | base 433 trades +38.08 %/DD 17.37 %/R-ratio 2.19 vs cand 322 trades +21.34 %/DD 16.83 %/1.27; drawdown −0.54 pp but return −44 % (fails retention & ratio) | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| V21-T4 | REJECTED | REJECTED_AT_DEV (holdout/unseen not evaluated) | base 433 trades +38.08 %/DD 17.37 % vs cand 202 trades +12.96 %/DD 12.53 %/R-ratio 1.03; drawdown −4.84 pp but return −66 % (fails retention & ratio) | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| V5-MTM | OTHER | **ADOPTED as the execution-aware risk engine** (`tools/portfolio_mtm.py`) | MTM DD 3–41 % above realised-only; historical path at the 26th–83rd bootstrap percentile; 22–31 % of trades exit worse than −1 R | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| V5-BUDGET | OTHER | **INCONCLUSIVE for return, effective for DD capping**; needs walk-forward before any use | H8 0.25 %: 153/1 384 entries skipped, MTM DD 16.2 %→11.7 %, final equity 1.371 vs 1.289 | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| V5-META | REJECTED | **REJECT** | H8 0/418 at p≥0.5; C2 27 trades −0.334 R vs +0.0915 R, CI −0.80…−0.04 | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| V5-GOLD | PAPER_OR_RESEARCH_ONLY | **PAPER_ONLY (n=67)**; previous 114-trade numbers withdrawn | 67 trades, +0.6565 R, PF 2.038, P(DD≥10 %) at 0.5 % = 0.003 | docs/recovery/STRATEGY_TRIAL_LEDGER.md |
| Hypothesis | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| Finding | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| Fix | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| Decision | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| B-SD1 | OTHER | BASELINE (negative) | 90 d −0.147 R (PF 0.81); 180 d −0.150 R (n=293); 365 d −0.257 R (PF 0.68, n=290) | STRATEGY_EXPERIMENT_LEDGER.md |
| B-SD2 | OTHER | BASELINE (negative) | 90 d −0.352 R; 365 d −0.298 R (PF 0.57) | STRATEGY_EXPERIMENT_LEDGER.md |
| B-SDU | OTHER | BASELINE (negative) | 90 d −0.549 R; 365 d −0.196 R (PF 0.70) | STRATEGY_EXPERIMENT_LEDGER.md |
| B-ADP | OTHER | BASELINE (positive) | 90 d +0.326 R (PF 1.49); 180 d +0.542 R (PF 1.91, n=89); 365 d +0.737 R (PF 2.17, n=97) | STRATEGY_EXPERIMENT_LEDGER.md |
| B-C2 | OTHER | BASELINE | 365 d +0.126 R (PF 1.21, n=391); 730 d +0.061 R | STRATEGY_EXPERIMENT_LEDGER.md |
| B-GOLD | OTHER | BASELINE (small n) | positive every instrument (see V17-GOLD); n=20–27 per instrument per year | STRATEGY_EXPERIMENT_LEDGER.md |
| F-1 | OTHER | **No incremental value for S&D; redundant for Adaptive** | S&D: no material improvement (−0.257 → −0.242 R); Adaptive: 0.737 → 0.917 R but the filter is already enforced by the shipped trend gate | STRATEGY_EXPERIMENT_LEDGER.md |
| F-2 | OTHER | **Candidate for Adaptive only** (tested as V17-ADP2; not material) | Adaptive 0.737 → 1.028 R (n=77); C2 +0.120 → +0.075 R (no help) | STRATEGY_EXPERIMENT_LEDGER.md |
| F-3 | REJECTED | REJECTED as filters (the negative bucket is noted, not turned into a rule) | no *positive* bucket passed FDR; the family's single FDR survivor is negative (Adaptive atr_pct 0.4–0.8 %: n=16, −0.880 R, q=0.0019, holdout −1.20 R) | STRATEGY_EXPERIMENT_LEDGER.md |
| F-4 | OTHER | **Not an FDR discovery**; carried to a direct variant test (V17-C2F) | C2 positive-carry bucket: IS +0.292 R vs −0.165 R, uncorrected p=0.035, **BH q=0.61** on the in-sample half (the first run tested the pooled stream and overstated it; corrected per audit A2-F1) | STRATEGY_EXPERIMENT_LEDGER.md |
| F-5 | REJECTED | REJECTED | no bucket passed FDR | STRATEGY_EXPERIMENT_LEDGER.md |
| F-6 | REJECTED | REJECTED | no bucket passed FDR | STRATEGY_EXPERIMENT_LEDGER.md |
| Diagnosis | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| Hypothesis tested | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| Prior art | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| ADP1/`strict_trend` (pair 4h EMA50>EMA200 + slope) | REJECTED | **REJECTED as not material**: +0.15 R in-sample but only +0.04 R out of sample (n=46) — same conclusion as ADP2 | committed 10-pair 365 d run (`adaptive_strict_trend_365.json`): n=87, +0.887 R, PF 2.49, holdout +0.428 (vs baseline n=97, +0.737, PF 2.17, +0.388). The 5-pair/90-day probe had shown no effect; over a year it drops 10 tr | STRATEGY_EXPERIMENT_LEDGER.md |
| ADP2/`btc_strict` (BTC 4h EMA50/200 structure) | REJECTED | **REJECTED as not material** (+0.09 R from 9 trades) | n=88, +0.829 R, PF 2.38, holdout +0.411 (vs +0.737 / 2.17 / +0.388 baseline) | STRATEGY_EXPERIMENT_LEDGER.md |
| ADP3/`funding_tailwind` (side-adjusted settled funding ≥ 5 bp before entry) | REJECTED | **REJECTED (too few trades, holdout negative)** | after fixing a pair-label bug (V17-A01): n=13 of 97, +1.173 R, PF 2.68, holdout −1.161 R on 4 trades | STRATEGY_EXPERIMENT_LEDGER.md |
| Implementation | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| Data | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| Result | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| Fold disclosure | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| Composition (365 d) | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| Sensitivity | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| Instrument check | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| Correction | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| Result (executable, funding-adjusted, median fallback for pre-floor trades) | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-BOOKS | PAPER_OR_RESEARCH_ONLY | **RUNNING** — forward evidence accrues naturally, no fabricated trades | Engine gate inside the frozen loop reproduces the V17 lists exactly: original 850/850, tailwind 321/321, short-only 290/290; accounting/constants/indicator checks pass; Free Pi implementation audit **ACCEPT**; runtime sa | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-ADP-CONC | OTHER | Descriptive; live-like portfolio rules cut June to 57 % of R | June = +54.2 of +71.5 R (75.8 %); 16 SHORT trades, 3 gap-through-target shorts = 70.5 % of June; unconstrained replay overstates crash capture | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-ADP-LOCK | OTHER | **NOT SUPPORTED** — no threshold passes; no lock enabled | no lock 53.92 R / June 57.3 % / DD −8.65 / OOS 25.65; T=5: 37.87 / 51.6 % / −7.60 / 22.88 (fails OOS); T=10: 58.63 / 56.5 % / −7.60 / 26.54 (share −0.8 pp, not material); T=15: 56.69 / 58.5 % / −8.65 / 25.65 (share rises | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-C2-REGIME | OTHER | **SUPPORTED**; negative quarter disclosed as common whipsaw | baseline Q3 −0.169 (81); tailwind Q3 −0.401 (24); short Q3 −0.341 (21); tailwind better in 7/8 cuts (LONG side loses); short-only better in **7/7** (bear/bull/range, high/mid/low vol, SHORT) | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-MECH-1 | REJECTED | **REJECTED** | n=1926 +0.010 R PF 1.01; dev +0.037; holdout −0.062 (528) | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-MECH-2 | REJECTED | **REJECTED** (inconsistent) | n=1714 −0.027 R PF 0.96; dev −0.069; holdout +0.091 (453) | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-MECH-3 | PAPER_OR_RESEARCH_ONLY | **PROMISING_RESEARCH_CANDIDATE (weakening)** — no forward book yet | n=1203 **+0.197 R PF 1.36**; dev +0.248; holdout +0.048 (303); 20/20 pairs positive; 4/4 folds (+0.331/+0.073/+0.358/+0.048); doubled cost +0.156/PF 1.27 (3× +0.115); MC P(E≤0)=0.5 %; Gate cross-check 180 d n=126 +0.134  | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-MECH-4 | REJECTED | **REJECTED** | n=777 −0.073 R PF 0.70; holdout −0.104 (221) | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-MECH-5 | OTHER | **INSUFFICIENT** (holdout negative, too few) | n=31 +0.060 R PF 1.10; dev +0.124; holdout −0.546 (3) | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-CORR2 | CORRECTED_FIXED | **CORRECTED**; prior mechanism numbers withdrawn, complete-funding evidence committed | 10/20 caches had only 365 d, so 324 early trades were charged zero funding. Fetched full 2-year public history for all 20 pairs (2,196 events/pair, 2024-12-14→2026-12-15), added fail-closed coverage validation, reran mec | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-CONT-1 | PAPER_OR_RESEARCH_ONLY | **PROMISING_RESEARCH_CANDIDATE** — post-hoc overlay after seeing V18 results; no forward book, no live change | Full n=328 +0.479 R PF 2.07 maxDD −16.8R; dev +0.496 (261), holdout +0.412 (67, PF 1.89); 20/20 pairs positive; 4/4 folds (+0.612/+0.280/+0.686/+0.412); doubled cost +0.440/PF 1.95; MC P(E≤0)=0.0%, DD95 19.3% at 1% risk; | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-OI | REJECTED | **REJECTED / INSUFFICIENT lead** (post-hoc control, short history) | FLOW_REVERSAL n=272 −0.054 PF 0.91 (4/8 pairs) → REJECTED; OI_BUILD_CONTROL n=268 +0.160 PF 1.27 but last 90 d +0.017 and 6/8 pairs | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-PORT | OTHER | Two-book crypto portfolio has the best return/drawdown balance; its DD is slightly above either book alone | Adaptive+C2-short +62.8 % DD 6.6 % (vs 31.8/25.2 alone); Adaptive+C2-tailwind +60.2 % DD 7.8 %; Vol Expansion +22.4 % DD 11.7 % alone (corr 0.11–0.29 with crypto books), adding it gives 50.6 %/12.5 % and all-five 33.6 %/ | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-CORR | CORRECTED_FIXED | **CORRECTED**; earlier draft numbers withdrawn, corrected evidence committed | Funding changes mechanism expectancy by a few 0.001 R (VOL +0.2026→+0.1995; PF 1.371→1.365; Gate +0.136→+0.134; OI control +0.164→+0.160); all verdicts unchanged. Portfolio VOL rows changed materially once exit dates wer | STRATEGY_EXPERIMENT_LEDGER.md |
| V18-730 | REJECTED | **Adaptive downgraded to INSUFFICIENT_EVIDENCE** (365 d +0.737 was the last fold, concentrated in June); S&D confirmed R | S&D V1/V2/Unified −0.179/−0.202/−0.139 R (PF 0.76/0.69/0.78; P(E≤0) 99.7/98.9/93.9 %; 10/12 span folds negative); Adaptive +0.094 R (PF 1.12; P(E≤0) 39.8 %; folds −0.533/−0.460/+0.256/+1.047; 6/22 months positive) | STRATEGY_EXPERIMENT_LEDGER.md |
| V19-CORR1 | CORRECTED_FIXED | **CORRECTED STREAM / PROMISING_RESEARCH_CANDIDATE**; V18-CONT-1 remains labelled post-hoc overlay; no live change | Gate-first **n=357** (V18 overlay n=328; 327 overlap, 30 gate-first-only, 1 overlay-only; no same-pair overlaps). 730d: **+0.4483 R PF 1.978**; dev n284 +0.4620/PF2.021; holdout n73 +0.3950/1.820; folds +0.558/+0.297/+0. | STRATEGY_EXPERIMENT_LEDGER.md |
| V19-E1 | OTHER | **PASS** (preregistered gate all true); caveats: smaller edge, 2021 negative, active-month positive share 41%; no qualif | Unseen gate-first **n=436 +0.1408 R PF 1.254** (win 40.6%, maxDD −28.6R); baseline unfiltered n=1005 +0.0635/PF1.104; years 2020 +0.1637, 2021 −0.1472, 2022 +0.4795, 2023 +0.1043, 2024 +0.1261 (4/5 positive); trend bear  | STRATEGY_EXPERIMENT_LEDGER.md |
| V19-E2 | OTHER | Descriptive; weakness disclosed, no filter change | Trend bear 149 +0.464, bull 63 +0.223, range 145 +0.530; vol high 163 +0.496, mid 147 +0.347, low 47 +0.598; months 14/24 positive (58.3%), holdout 50%; LONG negative; ATOM negative pair | STRATEGY_EXPERIMENT_LEDGER.md |
| V19-IMP-1 | REJECTED | **REJECTED_OUT_OF_SAMPLE** | Dev n150 +0.6458/2.632; holdout n37 +0.6608/2.605; unseen n352 +0.1468/1.262; unseen positive-year share 0.60 < core 0.80 | STRATEGY_EXPERIMENT_LEDGER.md |
| V19-IMP-2 | REJECTED | **REJECTED_OUT_OF_SAMPLE** | Dev n262 +0.4956/2.111; holdout n67 +0.4881/2.093; unseen n412 +0.1407/1.253 (not better than core unseen exp/PF) | STRATEGY_EXPERIMENT_LEDGER.md |
| V19-IMP-3 | REJECTED | **REJECTED_OUT_OF_SAMPLE** | Dev n237 +0.4701/2.070; holdout n64 +0.3784/1.870 (< core 0.395); unseen n357 +0.2087/1.393 | STRATEGY_EXPERIMENT_LEDGER.md |
| V19-PORT | NOT_ADOPTED | **NO ALLOCATION/RISK INCREASE** — keep isolated research book | vol alone 119 trades +16.63% DD4.86%; adaptive+c2_short +62.82/DD6.57%; adaptive+c2_short+vol +49.69/9.06%; all existing 312 +53.59/DD10.72%; +vol 360 +42.69/DD12.77%; daily-R corr with adaptive 0.286, c2_ft 0.224, c2_sh | STRATEGY_EXPERIMENT_LEDGER.md |
| V19-C2-DIAG | NOT_ADOPTED | **NO DEFECT**; no filter loosened | 64 processed pair-bars; 2 raw ADA SHORT signals; first carry 3.869e-5 (0.3869 bp) vs +5e-5 (0.5 bp), short 0.1131 bp → filtered; second accepted at 04:00Z in both books; historical raw 2261/17520 pair-bars, pass 21.3% ta | STRATEGY_EXPERIMENT_LEDGER.md |
| V19-VOL-IMPL | OTHER | **ACCEPT / STARTED** (isolated research paper book only) | Engine/parity/tests/docs in `edge-vol-funding` 13fe839 (36 vol tests, 127 paper suite passed); parity 357/357 max error 5e-9, 20/20 funding coverage; audit impl_r2 **ACCEPT conditional**, fixes M1/M2/M4/L4; closure_r1 ** | STRATEGY_EXPERIMENT_LEDGER.md |
| V19-QA | OTHER | **QA PASS after fixes**; no production deploy | Final run **48 page records, 0 problems, 0 overflow, 0 non-2xx APIs**, 0 unexpected console errors; 45 screenshots + short trace; 3 confirmed defects fixed in separate worktree: paper Since-start return mismatch, admin e | STRATEGY_EXPERIMENT_LEDGER.md |
| V19-FWD | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| V19-V16.7-RPT | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| V19-V16.7-FIX | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| V19-HOST-MAINT | OTHER |  |  | STRATEGY_EXPERIMENT_LEDGER.md |
| V20-V16.7-W1 | OTHER | **PASS** | 97/97 samples, 0 missing/failed/gaps/restarts/duplicates, identity unchanged, reboot false, verify ok, integrity ok; C2 1035.7966→1021.2522 (−14.5444, maxDD 2.187%); commit `8591454` | STRATEGY_EXPERIMENT_LEDGER.md |
| V20-V16.7-W2 | OTHER | **PASS** | 97/97 samples, 0 missing/failed/gaps/restarts/duplicates, identity unchanged, reboot false, verify ok, integrity ok; C2 1021.2522→996.2974 (−24.9548, maxDD 2.505%); commit `bfbe9e1` | STRATEGY_EXPERIMENT_LEDGER.md |
| V20-C2-DD | NOT_ADOPTED | **NO DEFECT / NO RULE CHANGE** — within historical distribution; descriptive only | Peak 1070.6499 (2026-12-16T16:01Z) → trough 996.2974 (2026-12-19T04:03Z), −$74.3525 / −6.945%, 2.50 days; 12 closed since peak (8 Stop Loss, 4 Time), all SHORT, realised −$19.9841 / −3.7882 R; balance is mark-to-market g | STRATEGY_EXPERIMENT_LEDGER.md |
| V20-C2-E1 | OTHER | **PASS** | Adapter 850/850, 0 mismatches; unseen n=1833, win 36.7%, **+0.0724 R**, PF 1.118, maxDD −39.59 R, 5/6 year buckets positive (2019 n6 negative; 2020–2024 positive); LONG +0.1388 / SHORT +0.0027; BTC/ETH negative | STRATEGY_EXPERIMENT_LEDGER.md |
| V20-C2-E2 | NOT_ADOPTED | **PASS** (research only; no rule change) | n=657, win 37.6%, **+0.1137 R**, PF 1.192, maxDD −22.91 R, 4/5 year buckets positive (2020 negative); beats E1 exp; LONG n68 +0.4617 / SHORT n589 +0.0736; high-vol −0.1493; ETH/LTC negative | STRATEGY_EXPERIMENT_LEDGER.md |
| V20-C2-E3 | NOT_ADOPTED | **PASS** (research only; no rule change) | n=589, win 36.8%, **+0.0736 R**, PF 1.122, maxDD −32.89 R, 4/5 year buckets positive (2020 negative); beats E1 exp; high-vol −0.2137; ETH/LTC negative | STRATEGY_EXPERIMENT_LEDGER.md |
| V20-C2-E4 | REJECTED | **REJECTED_OOS** — in-sample artefact; no rescue tuning | n=567, win 36.0%, +0.0651 R, PF 1.106, maxDD −26.50 R; in-sample 730d range +0.1935 R but unseen 0.0651 < baseline 0.0724 | STRATEGY_EXPERIMENT_LEDGER.md |
| V20-MON-FIX | CORRECTED_FIXED | **FIXED (branch only)** | `(age_s or 1e9)` treated valid 0.0 s as missing; next sample ok/no restarts. Fix `age_within()` on branch `fix/v20-monitor-heartbeat-zero` @ `217609c` (pushed, not deployed); targeted tests 57 passed | STRATEGY_EXPERIMENT_LEDGER.md |
| V20-VOL-GLITCH | OTHER | **TRANSIENT / DISCLOSED** — no code change | `ATOM/USDT:USDT: invalid OHLCV`; next cycle 20:05:11Z ok; same PID, state persisted, cycles 1248→1250, 0 open/3 closed, `funding_unresolved=0`, error retained | STRATEGY_EXPERIMENT_LEDGER.md |
| V20-FWD | OTHER | **OBSERVED** — 100-trade floor unmet for every book; no qualification | All 8 services active; monitor heartbeat ok 468 samples 0 critical/missed no restart; C2 original 4053 cycles/996.2974/18 closed/PF 0.922; C2 FT 1569/959.2511/8; C2 short 1568/959.2575/8; VOL 1250/984.5757/3; staging Ada | STRATEGY_EXPERIMENT_LEDGER.md |
| V20-TESTS | OTHER | **PASS** | `tests/test_v20_research.py` + V19 QA/policy targeted suite **25 passed** | STRATEGY_EXPERIMENT_LEDGER.md |
