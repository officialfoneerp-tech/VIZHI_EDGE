# STRATEGY TRIAL LEDGER

**Canonical trial register (V22 D-V22-01/D-V22-05/D-V22-06).** This file is the
one authoritative experiment register. Every hypothesis is registered before a
test using `docs/recovery/EXPERIMENT_PREREGISTRATION_TEMPLATE.md`; a trial may
only be adopted if its own pre-registered gates pass, and a positive
full-window result alone is not enough. No trial was tuned against the final
holdout.

**Freeze in force (2026-12-21):** new strategy/version/trial work is frozen
under D-V22-05. No new trial may run without owner approval and a committed
pre-registration record (trial ID, approval, pre-registration commit, data
manifest/hash, window, costs/funding, exact trials, gates, multiple-testing
correction, kill criteria, rollback). The V22 deduplicated snapshot is
`research/external_tech/evidence/v22/AUDIT_REGISTER_V22.md` / `.json`
(103 recorded rows, 13 families, 309 hashed source files); check it with
`python tools/v22_trial_register_check.py`. All binding rejections and
historical FAILs remain closed/history and are never relabelled.

| ID | Hypothesis | Data / costs | Result | Decision |
|---|---|---|---|---|
| SD-V1 | Supply & Demand zone entries | 20 pairs 3k & 8 pairs 5k/9k, 0.07 %/side + funding | 20p −0.212R; 5k −0.211R; 9k −0.180R; holdout +0.179R then −0.281R | REJECT |
| SD-V2 | Quality-scored zones | same | 20p −0.160R; 5k +0.025R unstable; 9k −0.181R; holdout −0.245R | REJECT |
| SD-U | V2 zones + BOS confirmation + near entry + structure TP | 8p 5k funded | +0.0483R/PF 1.078; 1st half −0.0346R; doubled costs −0.0866R/PF 0.877 | REJECT |
| ADP-0 | Adaptive / Adaptive Pro family baseline | 20p3k, 8p5k/9k + extended Binance/Gate | 20p +1.046R; 9k +0.718R; holdout +0.545R; post-R03 extended Binance production −16.94%/DD17.33%, Gate +89.45%/DD11.34%; forward 0 trades | PAPER_ONLY (venue-unstable) |
| ADP-MF | Adaptive market filter A/B | same | +0.845R/PF 2.69 vs all modes +0.555R/PF 1.93 | KEEP 35 |
| TREND | EMA-pullback trend continuation | 20p 3k + 8p 5k | −0.056R; 5k −0.191R | REJECT |
| M1 | Time-series momentum, 168h lookback, 3 ATR trail / 168h cap | Gate3k + Binance12k, funding, real OHLC stop | Raw +0.113R Gate / −0.022R Binance; portfolio −17.10% / −5.93% | REJECT |
| M2 | Cross-sectional long top/bottom 2, 168h rebalance | Gate3k + Binance12k | Raw −0.248R Gate / +0.004R Binance; portfolio −15.58% / +14.42% | REJECT |
| M3 | M2 ranking + own 7-day momentum, 2.5 ATR trail / 168h | Gate3k + Binance12k | Raw −0.035R Gate / +0.110R Binance; portfolio −3.91% / +7.37% | REJECT |
| H4 | Range-regime mean reversion, >2 ATR from EMA20, EMA20 exit/72h | Gate3k + Binance12k | Gate raw +0.005R / portfolio −3.06%; Binance raw −0.117R / portfolio −6.41% | REJECT |
| H5 | Volatility contraction then 24-bar breakout, 2 ATR trail/120h | Gate3k + Binance12k | Gate +0.0003R raw / −15.04% portfolio; Binance −0.146R / −5.91% | REJECT |
| GOLD-XAU | Donchian-20 4h breakout, TP 6 | Gate + Binance actual XAU perps | Gate +10.1R/PF2.07; Binance +8.8R/PF1.60 | PAPER_ONLY |
| OIL-CL | Same family | Gate + Binance actual CL perps | Gate +5.0R/PF1.40; Binance +4.0R/PF1.29 | PAPER_ONLY |
| GOLD-PAXG | Supplementary gold token | PAXG | +36.3R, PF 2.58 | PAPER_ONLY |
| SD-RJ | V2 zones + BOS + **confirmed rejection after zone tap** (tap, close back out, 35 % range wick) | independent Binance 8×3k + Gate 8×3k, funded, complete funding | Binance −0.355R/PF 0.345 (n=29), portfolio −13.65 %/DD15.16 %; Gate −0.317R/PF 0.409 (n=25), portfolio −14.95 %/DD14.95 % | REJECT |
| ADP-WF | Adaptive walk-forward, 4 contiguous non-overlapping windows on **12 pairs outside the design universe**, 250-bar warm-up only | Binance 12k unseen pairs | baseline −16.04/+17.24/+57.82/+77.77 %; conservative −10.45/+2.53/+10.84/+12.08 % (DD ≤ 10.76 %); production −15.18/+11.83/+66.60/+47.38 % | PAPER_ONLY (fold 1 negative in every profile) |
| H6 | Perp funding carry: -sign(funding) at settlement, hold one 8h interval, next-open entry, fee-net | 12 unseen pairs, Binance 12k + Gate, 0.07 %/side; \|rate\| >= 0.01 %/8h, pre-registered | Binance n=7,678 gross +0.108 %/trade, **net -0.032 %**, PF 0.963; Gate n=5,247 gross +0.055 %, **net -0.085 %**, PF 0.901 | REJECT (fee-dominated; carry real in gross, not tradeable at taker fees) |
| ADP-WF2 | Adaptive walk-forward re-run after calendar-aligned folds + reserved warm-up (correctness fix, all folds) | same unseen universe, `--folds 4` | fold 1 -16.04 %/-10.93 %/-15.18 % (baseline/conservative/production) - unchanged from ADP-WF | See `WALKFORWARD_ALIGNMENT_AUDIT.md`; status unchanged PAPER_ONLY |
| CARRY-8H | H6: one-settlement funding carry, direction −sign(funding), 8h hold | Binance + Gate, funded | Gross carry positive, net negative at both venues (fee 0.14 % RT > one settlement) | REJECT (fees) |
| CARRY-7D | H7: carry amortised over a week — 9-settlement trailing mean, ±0.01 % threshold, 2 ATR stop, 168h max hold | Binance 20 pairs × 12k, complete funding | n=769, exp **−0.0729 R**, PF 0.912, funding P&L −30 R (a credit), unseen-universe exp −0.0877 R; best neighbour PF 1.14 | REJECT |
| GOLD/OIL-R2 | Donchian-20 4h, EMA50/200 filter, SL 3 % / TP 10 % — extended halves + doubled cost | Gate + Binance XAU/CL + PAXG | All five positive (PF 1.57–2.88); doubled cost survives (PF 1.48–2.72); 4/5 both halves positive; n=9–23 | PAPER_ONLY (sample size) |
| DERISK | H8: progressive drawdown de-risk (8 %→×0.5, 12 %→×0.25) instead of a hard 15 % brake | Same 4 unseen-pair walk-forward folds, all 3 profiles, schedule fixed before the run | Fold 1 improves in every profile (−16.04→−15.11 etc., DD −1 pp) but folds 2–4 lose far more; mean return falls for 2 of 3 profiles; 1/4 folds improved | REJECT (not supported) |
| CORR-0.8 | H9: correlation guard — refuse a same-direction position with ≥0.8 recent return correlation (120 bars) | Same 4 folds, all 3 profiles, limit fixed before the run | baseline 34.20→28.44 % and DD 16.73→18.00; production 27.66→24.67 % and DD 16.61→19.05; **conservative 3.63→3.53 % and DD 11.24→8.59** (fold 1 −10.93→−8.21) | NOT ENABLED (helps only the 0.5 % book) |
| ADP-CONC | Adaptive edge concentration analysis (existing per-pair evidence) | 3 windows / 2 venues | Top-2 pairs = 80.9–102.7 % of the edge; removing BNB+ETH leaves +0.04 R on 12k; BTC negative in all three | Descriptive; PAPER_ONLY unchanged |
| XASSET | H10: one risk budget shared by Adaptive (crypto) + gold/oil (metals) | Common window only, both arms; production + conservative | conservative: combined +16.61 %/DD5.84 (R/DD 2.84) vs metals alone +12.45 %/DD4.11 (R/DD 3.03); production arm dominated by the drawdown brake | COMBINED_NOT_BETTER |
| V21-T1 | C2-BREADTH: frozen C2 trend_pullback + causal core-8 EMA50 breadth alignment (LONG >0.50, SHORT <0.50, equal rejects, ≥6 eligible, ≥100 bars) | 20 pairs 730d, dev 2024-12-15..2026-06-14, 0.07 %/side + settled funding; pre-registered before replay | dev cand n=1141 +0.0086 R PF 1.013 maxDD −88.64 R vs base n=1381 +0.0225 R PF 1.034 maxDD −112.49 R; expectancy/PF fail dev gate | REJECTED_AT_DEV (holdout/unseen not evaluated) |
| V21-T2 | VOL-FUND-BREADTH: V19 gate-first VOL+funding + same causal breadth alignment | same dev panel/rule | dev cand n=218 +0.4023 R PF 1.846 maxDD −16.83 R vs base n=284 +0.4620 R PF 2.021 maxDD −15.75 R; expectancy/PF/maxDD fail dev gate | REJECTED_AT_DEV (holdout/unseen not evaluated) |
| V21-T3 | PORTFOLIO-CORR: combined c2_ft + vol_funding, refuse same-side entry with ≥0.8 correlation over 30 closed 4h bars | 20 pairs dev panel, MTM portfolio 1000/0.5 %/max_open 5/bar 4h/complete data | base 433 trades +38.08 %/DD 17.37 %/R-ratio 2.19 vs cand 322 trades +21.34 %/DD 16.83 %/1.27; drawdown −0.54 pp but return −44 % (fails retention & ratio) | REJECTED_AT_DEV (holdout/unseen not evaluated) |
| V21-T4 | PORTFOLIO-SAMESIDE: same combined book with same-side cap 1 | same conventions | base 433 trades +38.08 %/DD 17.37 % vs cand 202 trades +12.96 %/DD 12.53 %/R-ratio 1.03; drawdown −4.84 pp but return −66 % (fails retention & ratio) | REJECTED_AT_DEV (holdout/unseen not evaluated) |

## V5 measurement and risk tools (2026-12-06)

These are not new strategies: no candidate below is wired into a strategy,
registry or service. They are recorded so a future session does not re-run
them and so the risk numbers they produce are auditable.

| ID | Hypothesis | Pre-registration | Result | Decision |
|---|---|---|---|---|
| V5-MTM | Mark-to-market replay (concurrent positions, margin, fees, funding, gaps, liquidation) gives a different risk picture than resampling realised R | risk/DD calibration vs the bootstrap on identical books | MTM DD 3–41 % above realised-only; historical path at the 26th–83rd bootstrap percentile; 22–31 % of trades exit worse than −1 R | **ADOPTED as the execution-aware risk engine** (`tools/portfolio_mtm.py`) |
| V5-REGIME | Regime-persistent resampling (2-state HMM) calibrates tail risk better than the stationary bootstrap | matched risk grid; HMM parameter recovery on simulated truth; fit on first 70 % of days, score the unseen 30 % | In-sample H8 |pct−0.5| 0.31→0.08, but **OOS percentile 0.94 (regime) vs 0.80 (bootstrap)** — the regime model understates the unseen tail | **NOT ADOPTED (diagnostic only)** |
| V5-BUDGET | Capping aggregate open risk at 1 % (vs 0.25 % per trade) reduces drawdown | fixed before the run | H8 0.25 %: 153/1 384 entries skipped, MTM DD 16.2 %→11.7 %, final equity 1.371 vs 1.289 | **INCONCLUSIVE for return, effective for DD capping**; needs walk-forward before any use |
| V5-META | Meta-label filter survives the imputation-leak fix | Addendum 3 (unchanged) | H8 0/418 at p≥0.5; C2 27 trades −0.334 R vs +0.0915 R, CI −0.80…−0.04 | **REJECT** |
| V5-GOLD | Gold/Oil edge is valid after removing non-executable spot shorts and incomplete funding | executability rule fixed before recompute | 67 trades, +0.6565 R, PF 2.038, P(DD≥10 %) at 0.5 % = 0.003 | **PAPER_ONLY (n=67)**; previous 114-trade numbers withdrawn |

## V22 audit note (2026-12-21)

No new trial was run in V22 (investigation/audit only). `tools/v22_audit_register.py`
parsed 103 recorded experiment/trial rows from the committed ledgers into 13
deduplicated families and hashed 309 committed source files
(`research/external_tech/evidence/v22/AUDIT_REGISTER_V22.md/.json`). All
binding rejections remain closed: V21-T1/T2/T3/T4, V19-CORR1 post-hoc overlay
not promoted, V19 improvement trials (`carry_1bp`, `short_only`,
`atr_cross_80`), V20-C2-E4, DERISK, CORR-0.8, XASSET, momentum M1–M3/H4/H5,
funding carry H6/H7, S&D variants and V18 mechanism rejections. Root-cause
findings and the proposed master plan are in
`V22_ROOT_CAUSE_INVESTIGATION_REPORT.md`,
`V22_MASTER_IMPROVEMENT_PLAN.md` and
`research/external_tech/evidence/v22/ROOT_CAUSE_EVIDENCE_MATRIX_V22.md`.
No strategy is qualified (37 closed mainnet C2/VOL trades vs 100-trade floor).

## V22 P0-2/P0-6 governance adoption (2026-12-21)

- **P0-2 freeze:** new strategy/version development and unapproved trials are
  frozen. Existing paper books and monitoring continue unchanged; no new
  strategy was run in V22.
- **P0-6 canonical register:** `docs/recovery/STRATEGY_TRIAL_LEDGER.md` is the
  canonical register, with the generated snapshot
  `research/external_tech/evidence/v22/AUDIT_REGISTER_V22.md/.json` and the
  pre-registration template
  `docs/recovery/EXPERIMENT_PREREGISTRATION_TEMPLATE.md`.
- **P1-4 pre-registration:** every future trial must commit the completed
  template before results exist and add its row here. `tools/v22_trial_register_check.py`
  verifies template sections, canonical/freeze declarations, unique IDs and
  that all binding rejections remain present.

## P23-REGIME investigation (2026-12-21, NOT a strategy trial)

P2-3 owner-approved investigation only; no new strategy, rule, parameter or
risk change was implemented. Pre-registered at `2665185` (addenda 01–05:
`f583490`, `851159e`, `8f4489e`, `ccf0c9c`, `797f20d`) before analysis;
20 Binance USD-M pairs 2019–2026 unified verified panel (1,063,442 1h bars,
133,082 funding events, 20/20 boundary fetched/validated) plus existing C2,
VOL, Adaptive, Gold/Oil, legacy S&D, forward mainnet streams. Outcome:
short bias explained by trend rules + funding gate (C2 gate 88.1% SHORT, VOL
gate 92.8% SHORT; Adaptive committed balanced); 5/16 pre-registered primary
causal regime permutation tests BH-significant; giveback/exit quality
quantified; forward 37 all-SHORT mainnet trades −0.541R; correction plan
recommendations only, **NOT IMPLEMENTED**. Evidence:
`research/external_tech/evidence/p23/P23_FINAL_REPORT.md`,
`P23_CORRECTION_PLAN.md`, `CONFIRMED_WEAKNESSES_VS_UNCERTAINTY.md`,
`EXTERNAL_RESEARCH_P23.md`; V22 descriptive-study lookahead correction
recorded in `RESEARCH_DEFECT_LEDGER.md` (P23-CD1). All binding rejections
remain closed; P2-1/P2-2/P2-4..P2-7 deferred; existing paper books continue.


### V24-T1 — AUTO-REJECT WITHDRAWN (runner parser defect) → PREREGISTERED

- Title: C2/VOL causal regime/side guard
- Original erroneous auto-reject (2026-12-21T15:48:18Z, commit `16bd8a4`):
  **WITHDRAWN** — caused by runner `_parse_verdict` not reading markdown
  `## VERDICT: PASS`; GLM 5.3 Flash review actually returned PASS with no
  required changes. No data were fetched and no result existed. Parser fixed
  at `cce910c`, regression test added, correction recorded at
  `research/external_tech/evidence/v24/T1/AUTO_REJECT_CORRECTION.md`.
- Pre-registration commit: `871954f` (branch `research/v24-t1`), committed
  and hash-recorded (`e27070b` / `PREREGISTRATION_COMMIT.json`) **before**
  any fresh data fetch or analysis. Status: research-only, no promotion.
- Evidence: `research/external_tech/evidence/v24/T1/`.
- No strategy/config/risk/paper-state change; owner approval required before promotion.


### V24-T1 — REJECTED (autonomous V24, 2026-12-21T16:26:30.290037+00:00)

- Title: C2/VOL causal regime/side guard
- Pre-registration commit: `871954fdcf8a106bf5be2c95ac8343fa4395e010`
- Decision: **REJECTED** — pre-registered gates failed honestly (verdict=REJECT): overall gates net_expectancy, profit_factor, drawdown_no_worse, year_bucket_stability, chronological_halves, cost_stress, mtm_cross_check, multiple_testing failed. C2 arm failed all return/risk gates (cand exp -0.0062R PF 0.990 vs base -0.0050R PF 0.992, maxDD 102.98 vs 95.12R); VOL arm passed return/risk/cost/halves/stability gates (cand exp +0.0838R PF 1.155 vs base +0.0406R PF 1.073, maxDD 32.59 vs 47.98R, 2x/3x positive) but failed pre-registered multiple_testing (BH adj p 0.3188, DSR 0.0151). No re-tuning or retry; auto-rejected.
- Evidence: `research/external_tech/evidence/v24/T1/`.
- No strategy/config/risk/paper-state change; owner approval required before promotion.


### V24-T2 — AUTO-REJECT WITHDRAWN (runner cache-file defect) → PRE-REGISTRATION REVIEW RESUMED

- Title: C2/VOL funding-gate selection rework
- Original erroneous auto-reject (2026-12-21T16:47:15Z, commit `7475fd7`):
  **WITHDRAWN** — reviewer Python imports created `__pycache__/*.pyc` files
  under `core/`/`tools/`, which the runner misclassified as forbidden source
  changes. No pre-registration commit, data fetch or result existed; review
  file was lost with sandbox cleanup. Change detector fixed at `47c7c8c`
  (ignore bytecode caches), regression test added; correction recorded at
  `research/external_tech/evidence/v24/T2/AUTO_REJECT_CORRECTION.md`.
- Status: pre-registration draft `T2_PREREGISTRATION.md` awaiting fresh GLM
  independent review before pre-registration commit/fetch; research-only, no
  promotion; no strategy/config/risk/paper-state/service change.
- Evidence: `research/external_tech/evidence/v24/T2/`.
