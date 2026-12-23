# V25 Research Reset — Historical Strategy Failure Audit

Generated: 2026-12-23T10:37:18.404346+00:00

Scope: audit all recorded VIZHI strategy/experiment failures V1–V24 and resolve V24-T4 evidence-integrity/reporting inconsistencies. Research-only; no strategy/config/risk/paper-state/service/production change.

## 1. Source register

- Canonical V22 audit register: 103 rows, 13 deduplicated families, 309 hashed source files (generated 2026-12-21).
- V24 adds four registered trials (T1–T4), all REJECT. Cumulative trial count before V25 = 107; V25 adds 3 = 110.
- V22 status counts: {"CORRECTED_FIXED": 4, "NOT_ADOPTED": 6, "OTHER": 48, "PAPER_OR_RESEARCH_ONLY": 12, "REJECTED": 33}.
- Full 103-row register + family conclusions: `HISTORICAL_FAILURE_AUDIT_V25.json` (embeds every row, ID, family, result, decision, source hash).

## 2. Deduplicated failed families (V1–V21)

| Family | Versions | IDs | Conclusion |
|---|---|---|---|
| Supply & Demand (V1/V2/Unified/Rejection-confirmed) | V1-V17 | SD-V1, SD-V2, SD-U, SD-RJ | REJECTED/RETIRED; repeated filters (structure, BOS, quality, rejection) all negative after costs/funding |
| Adaptive Pro / Adaptive market filter | V1-V19 | ADP-0, ADP-MF, ADP-WF, ADP-WF2, ADP-CONC, V17-ADP/ADP1/ADP2/ADP3, V18-730, V18-ADP-LOCK | PAPER_ONLY / downgraded INSUFFICIENT_EVIDENCE: 730d +0.094R PF1.12, fold1 negative, edge concentrated in June 2026 short crash; variants not material |
| Trend continuation / EMA pullback (TREND) | V1-V17 | TREND | REJECTED |
| Crypto momentum & mean reversion (M1-M3, H4, H5) | V1-V17 | M1, M2, M3, H4, H5 | REJECTED across Gate and Binance; no portfolio-level edge |
| Perp funding carry (H6, CARRY-8H, CARRY-7D, H7) | V1-V17 | H6, CARRY-8H, CARRY-7D | REJECTED: gross carry real but negative net at taker fees; 7d amortisation negative expectancy |
| Gold/Oil/PAXG Donchian breakout | V1-V17 | GOLD-XAU, OIL-CL, GOLD-PAXG, GOLD/OIL-R2, V5-GOLD, V17-GOLD | PAPER_ONLY/INSUFFICIENT_EVIDENCE (n small); PAXG spot shorts and incomplete funding withdrawn then corrected |
| Portfolio risk controls (DERISK, CORR-0.8, XASSET, V5-BUDGET) | V1-V18 | DERISK, CORR-0.8, XASSET, V5-BUDGET | REJECTED/NOT ENABLED/INCONCLUSIVE: no rule improves matched-risk portfolio across folds |
| C2 trend_pullback frozen baseline | V4-V20 | B-C2, V20-C2-E1 | RESEARCH BASELINE: 730d +0.061R, 365d +0.126R; unseen pre-2024 PASS n=1833 +0.0724R PF1.118; paper book running |
| C2 funding tailwind / short-only / E4 | V17-V20 | V17-C2F, V17-C2T, V18-BOOKS, V18-C2-REGIME, V20-C2-E2, V20-C2-E3, V20-C2-E4 | RESEARCH CANDIDATES (E2/E3 unseen PASS; E4 REJECTED_OOS); forward books c2_ft/c2_short running, not qualified |
| V18 mechanism family (MOM/TREND/VOL/RSI2/FUNDING_DIV) | V18 | V18-MECH-1, V18-MECH-2, V18-MECH-3, V18-MECH-4, V18-MECH-5, V18-CONT-1, V18-OI | MECH1/2/4 REJECTED; MECH5 INSUFFICIENT; MECH3 PROMISING then VOL+funding (V19-CORR1) research candidate; OI pilot rejected |
| VOL expansion + funding tailwind | V18-V21 | V19-CORR1, V19-E1, V19-E2, V19-IMP-1, V19-IMP-2, V19-IMP-3, V19-VOL-IMPL | CORR1 corrected gate-first n=357 +0.4483R PF1.978; E1 unseen PASS n=436 +0.1408R PF1.254; improvement variants REJECTED_OOS; paper book running |
| V21 breadth/portfolio trials | V21 | V21-T1, V21-T2, V21-T3, V21-T4 | ALL REJECTED_AT_DEV (expectancy/PF/return-retention gates); holdout/unseen not evaluated |
| Risk/measurement tools & monitor fixes | V5-V20 | V5-MTM, V5-REGIME, V5-META, V16.7 windows, V20-MON-FIX, V20-VOL-GLITCH | V5-MTM ADOPTED as risk engine; V5-REGIME diagnostic only; V5-META rejected; V16.7 windows PASS except historical FAIL kept; monitor fix verified not deployed |

## 3. V24 trials (all REJECT)

- **V24-T1 — C2/VOL causal regime/side guard:** REJECT / REJECTED_AT_DEV; passed 8 gates; failed: net_expectancy, profit_factor, drawdown_no_worse, year_bucket_stability, chronological_halves, cost_stress, mtm_cross_check, multiple_testing. C2 arm failed return/risk; VOL arm positive return/risk/cost/halves/stability but failed pre-registered multiplicity BH adj p=0.3188 DSR=0.0151; no retry/tuning.
- **V24-T2 — C2/VOL pair-centred funding-gate selection rework (COFG):** REJECT / REJECTED_AT_DEV; passed 7 gates; failed: arm_c2_return, arm_vol_return, pooled_return, year_stability, chronological_halves, regime_context, side_metrics, ci_positive, multiple_testing, pbo_diagnostic. Mechanism confirmed pooled SHORT share 88.98%->68.18% (-20.80pp) but return/PF/baseline/halves/sides/multiplicity failed (pooled cand +0.1042R PF1.176 vs base +0.1451R PF1.257); no retry/tuning.
- **V24-T3 — Exit-policy giveback candidate (+1R 50% scale-out):** REJECT / REJECTED_AT_DEV; passed 13 gates; failed: vs_baseline_return, chronological_halves, regime_context, multiple_testing, portfolio_risk. Candidate +0.0865R PF1.1881 maxDD-37.38R vs baseline +0.1110R PF1.1844 maxDD-51.39R; drawdown better but expectancy/baseline/robustness/multiplicity/risk gates failed; deterministic rerun equal; no retry/tuning.
- **V24-T4 — Adaptive volatility/regime context (high BTC-vol gate):** REJECT / REJECTED_AT_DEV; passed 6 gates; failed: G2_profit_factor, G5_sample_adequacy, G6_calendar_year_buckets, G7_chronological_halves, G8_cost_stress, G9_sides, G11_concentration, G12_portfolio_bootstrap, G14_parity_causality. Verdict REJECT unchanged after evidence-integrity reporting correction af0f426; candidate n=49 +0.0375R PF1.050 vs baseline n=107 -0.0714R PF0.907; failed PF<1.10, sample<60% baseline, 2025 negative, early half negative, 2x/3x negative, SHORT negative, pair concentration CHR 185%, bootstrap P(DD>=15%) 0.4342, K4 BEL subset mismatch; no retry/tuning.

## 4. Binding rejections (must never be relabelled or re-run)

V21-T1, V21-T2, V21-T3, V21-T4, V19-IMP-1, V19-IMP-2, V19-IMP-3, V20-C2-E4, DERISK, CORR-0.8, XASSET, M1, M2, M3, H4, H5, H6, CARRY-8H, CARRY-7D, SD-V1, SD-V2, SD-U, SD-RJ, V24-T1, V24-T2, V24-T3, V24-T4

## 5. Cross-cutting failure modes and lessons applied to V25

- **Cost/funding floor:** H6/CARRY-8H gross carry real but net negative at fees; CARRY-7D -0.0729R PF0.912; V24-T1/T2/T3/T4 fail net hurdles; S&D variants -0.13..-0.25R. *Lesson:* Require net expectancy after 7bps/side + all settled funding and 2x/3x stress on identical trades; no zero-funding fallback.
- **Out-of-sample / holdout collapse:** V19-IMP-1/2/3 strong dev then rejected OOS; V21-T1/T2 dev fail; V24-T1 VOL arm fails multiplicity; V24-T4 K4 parity subset mismatch. *Lesson:* Fresh unseen pairs/time window; pre-registration commit before fetch; causality/truncation/parity tests; no parameter grids.
- **Weak robustness/halves/concentration:** V24-T3 halves/regime fail; V24-T4 early-half negative/2025 negative/CHR 185% of candidate R; Adaptive edge concentrated in June 2026 crash/top-2 pairs. *Lesson:* Require both halves, quarter breadth, side/leg positivity, <=35% single-pair concentration, cost stress, bootstrap risk.
- **Multiplicity/data snooping:** V24 T1/T2/T3/T4 multiple_testing fail; DSR/PBO/BH; RSI/F-3 negative FDR survivor; V18/V22 corrections. *Lesson:* Pre-register max 3 new hypotheses and correct BH-FDR q=0.10 across them; DSR n_trials=110; CSCV PBO<=0.20.
- **Look-ahead / reporting defects:** V22 T0 causal study fix; V24 parser/cache/pycache false reject bug; T4 gate key/manifest hash alias; T4 wrong decision reason. *Lesson:* Fix validators/reporting with regression tests; preserve original verdicts/evidence; no silent relabel; verify hashes both file and canonical self-hash.
- **Risk/measurement mismatch:** V5-MTM adopted; V5-REGIME diagnostic only; V5-META rejected; V5-BUDGET inconclusive; DERISK/CORR/XASSET rejected; V24 T4 bootstrap P(DD>=15%) huge despite PF>1. *Lesson:* Use 1x gross fixed rules + calendar-day stationary bootstrap P(DD>=15%)<=0.10, MTM/realized report, no leverage, no weakening.

## 6. V24-T4 evidence-integrity/reporting correction

- Verified pre-registration file SHA `5d9985de…` matches `PREREGISTRATION_COMMIT.json` and result; raw manifest file SHA `54cfa4dd…` and canonical self-hash `9e1cfdc1…` both hash the committed manifest (different subjects, no tampering); original result file SHA `37583177…` unchanged; raw cache retained; `tests/test_v24_t4.py` 9 passed.
- Root causes: (1) T4 gate records use key `"pass"` while runner validation checked only `"passed"`/`"ok"`, marking all gates not passed; (2) T4 result recorded the manifest *file* hash under `fresh_manifest_sha256` while runner expected the canonical *self-hash*. Resulting auto-reject reason `invalid result integrity/validation` and `DECISION.md`/ledger listing every gate failed were wrong.
- Actual T4 gates: passed G1_net_expectancy, G3_improvement_vs_baseline, G4_drawdown, G10_funding_integrity, G13_mtm_cross_check, G15_independent_reproduction (local self-reproduction only); failed G2_profit_factor, G5_sample_adequacy, G6_calendar_year_buckets, G7_chronological_halves, G8_cost_stress, G9_sides, G11_concentration, G12_portfolio_bootstrap, G14_parity_causality; K4 subset mismatch; K7 independent reviewer pending. Verdict **REJECT unchanged**.
- Resolved by runner validator fix on `research/v23-autonomous` (accepts `pass` key + manifest file-hash alias with regression tests; T4 revalidation yields exactly the 9 genuine failed gates) and T4 correction commits `af0f426`/`54ddf1d` and runner validator fix `e5e9815`; base ledger updated; original evidence preserved unchanged.

## 7. V25 application

V25 audit selected three genuinely different mechanisms (intraday session momentum, cross-sectional funding carry, volume-shock reversal), pre-registered all three before fetching new unseen 12-pair data, and rejected all three honestly after fixed evaluation; no historical rejected hypothesis was repeated or re-tuned.

