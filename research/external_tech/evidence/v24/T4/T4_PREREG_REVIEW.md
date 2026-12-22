# V24-T4 — Independent pre-registration review (revision 2)

**Reviewer:** GLM 5.3 Flash (independent pre-registration review stage)
**Date (UTC):** 2026-12-22
**Object under review:** `research/external_tech/evidence/v24/T4/T4_PREREGISTRATION.md`
(revised draft after the first-round review; §6 unpopulated, no commit yet)
**Review history:** the first-round review (same file, earlier revision) returned
`VERDICT: REJECT` with one required change — a missing binding
independent-reproduction clause — plus three advisories. This review verifies
that revision. All four items are addressed in the current text: the
independent-reproduction requirement is now a fixed gate (§4.4 G15), a binding
paragraph in §4.4, kill criterion K7, and a §6 row that blocks the Decision
field until reproduction succeeds; the §2.6(3) wording now correctly says
"P23 definition with a stricter fail-closed warmup floor"; §2.5 states the
80-bar figure is only a lower bound beneath the §2.3 maturity requirement; and
§2.3 now states no exit executes after the last usable closed bar
(2026-12-14 23:00 UTC) with the `End` close as a truncation convention applied
identically to both streams and covered by the truncation-parity test.

**References checked (read-only):** `FRESH_DATA_SPEC.json`,
`docs/recovery/EXPERIMENT_PREREGISTRATION_TEMPLATE.md`,
`docs/recovery/STRATEGY_TRIAL_LEDGER.md`, P23 correction plan and evidence
(`P23_CORRECTION_PLAN.md`, `P23_FINAL_REPORT.md`, `STATISTICS_P23.md`,
`DATA_MANIFEST_P23.md`), `core/adaptive_strategy.py`, `config.yaml` (read-only),
frozen research replay (`/home/ubuntu/edge-research-v4/tools/research_v4/replay.py`),
`tools/p23_common.py`, `tools/data_quality_gate.py`, `tools/mc_robustness.py`,
`tools/statistical_validation.py`, `tools/portfolio_bootstrap.py`,
`tools/portfolio_mtm.py`.

## VERDICT: PASS

The revised pre-registration is ready to commit and fetch immediately, with no
required changes. Verification detail:

1. **Template completeness.** All required header fields (Trial ID, Date,
   Owner approval, Pre-registration commit, Status, Parent/family, Cumulative
   trial count) and all template sections 1–6 are present. The Owner approval
   field records exactly the 2026-12-21 authorization (research-only; no
   promotion) as the task brief requires; Status is `APPROVED_TO_RUN`
   (research-only, no promotion) — permitted for an authorized research trial.
   The commit record is correctly externalised to
   `PREREGISTRATION_COMMIT.json` (runner-written after commit; the header
   references it without an unresolved placeholder — I confirmed no
   placeholder text remains and the JSON does not exist yet, as expected).
2. **Pre-registration exists before any results.** The T4 evidence directory
   contains only this pre-registration and the review file — no
   `DATA_MANIFEST_T4.json`, no evidence JSON, no per-trade file. §6 is
   unpopulated ("no result exists yet"). No fresh data was read and
   `/tmp/data/fresh` was not accessed during this review.
3. **No duplicate of a rejected approach; no result leakage.** §1.3 excludes
   every binding rejection by ID (V21-T1..T4, V19-IMP-1..3, V20-C2-E4, DERISK,
   CORR-0.8, XASSET, M1–M3, H4–H6, CARRY-8H/7D, SD-V1/V2/U/RJ — all confirmed
   present as binding rejections in `STRATEGY_TRIAL_LEDGER.md`) and correctly
   distinguishes the BTC-leader volatility-rank entry gate from V17-ADP1/ADP2
   (trend/structure), F-3 (pair-local atr_pct/volume z-score with in-sample
   FDR selection), the V18-730/V18-ADP-CONC baseline runs and the V24 T1/T2/T3
   mechanisms. The hypothesis traces to the P23 correction plan T4 row and the
   P23 statistics, which I verified verbatim in `STATISTICS_P23.md`:
   `adaptive_committed::btc_vol` n=318, BH-adjusted p=0.0224, high +0.4303R
   (n=179), low −0.6244R (n=45), overall CI −0.209..0.414, 30.5%/69.5%
   TP/SL exit mix. No V24-T4 ledger row exists yet (no duplicate trial).
4. **Exact fresh data groups and disjointness.** The T4 pair group (RSR, BEL,
   ZEN, SFP, COTI, CHR, ALICE, GTC), cutoff 2026-12-15T00:00:00Z and entry
   window 2024-12-15..2026-12-14 match `FRESH_DATA_SPEC.json` `tasks.T4`
   exactly. I grepped the whole committed evidence tree: none of the eight
   symbols appears in any prior trial evidence, the P23 20-pair panel, the
   committed Adaptive 8-pair stream, or the T1/T2/T3 groups — the group is
   genuinely fresh and disjoint. The BTC 4h context-only series follows the
   spec's `context_only` block exactly (never traded, no funding requirement,
   in the gate and manifest, fail-closed). Venue-native symbol validation with
   skip-and-log (no silent fallback) is pre-registered per AGENTS.md §2c.
5. **Fixed candidate and gates not weaker than the minimums.** G1 (>0 R),
   G2 (PF ≥ 1.10), G3 (candidate beats baseline on expectancy AND PF), G4
   (max DD R no worse), G5 (n ≥ 40, plus ≥ 60% of baseline n for a "broad"
   comparison claim), G6 (≥ 60% of n ≥ 5 calendar-year buckets positive when
   ≥ 2 such buckets), G7 (chronological halves), G8 (2×/3× cost stress),
   G9 (separate long/short), G10 (fail-closed settled funding), G11
   (concentration, stricter), G12 (calendar-bucket portfolio bootstrap,
   P(DD ≥ 15%) ≤ 0.10 and ≤ baseline, P(DD ≥ 10%) reported, Politis–White
   block length via `mc_robustness.optimal_block_length`, seed 20261221,
   5,000 resamples), G13 (MTM cross-check with exits-worse-than-−1R count),
   G14 (baseline parity, candidate ⊆ baseline audit, all four causality
   proofs) and G15 (binding independent reproduction) cover every minimum
   acceptance item, several strictly. Single fixed rule (§4.2), no sweep,
   closed trials list (§4.3), no gate may change after results (§4.5, K6).
   DSR/PBO/BH-FDR with trial count 107 (103 ledger rows — verified in the
   ledger and V22 audit note — + V24 T1–T4).
6. **Costs, funding, causality, rollback, reproduction.** 7.0 bps/side matches
   the spec; 2×/3× re-costing on identical trades; funding strictly
   after entry through exit with dynamic 1h/4h/8h intervals and fail-closed
   missing-settlement handling match the spec wording. §2.6 causality rules
   (bar-open timestamps, next-contiguous-open entry, BTC 4h close ≤ decision
   join, fail-closed undefined label) and the four required proofs are
   testable. Rollback/safety conform to the research-only scope and AGENTS.md
   hard constraints (no frozen strategy/config/risk/paper-state change, no
   orders, no credentials, no new dependency). G15/K7 now make reviewer
   reproduction a blocking precondition for the §6 decision.
7. **Feasibility.** All referenced tools exist and their CLIs match the
   pre-registered commands (`data_quality_gate.py --manifest/--json`;
   `mc_robustness.py` stationary bootstrap with 5,000-run default and
   `optimal_block_length`; `statistical_validation.py` DSR/PBO/BH-FDR;
   `portfolio_bootstrap.py` `--family adaptive`; `portfolio_mtm.py`). §4.1
   parameters verified against `core/adaptive_strategy.py` defaults and
   `config.yaml` (`tp_r_multiple: 2.6` from shipped config, code default 2.2;
   `DEFAULT_DISABLED_MODES` keeps both reversal modes disabled). §2.6(3)'s
   `btc_vol` description verified against `tools/p23_common.py` (trailing
   200-bar window including the current bar, ties-included rank, high ≥ 0.70 /
   low ≤ 0.30; the code's ≥20-finite `unknown` fallback is correctly disclosed
   and strictly overridden by the pre-registered 200-bar veto). The frozen
   replay engine's `assert_leader_causality` exists
   (`/home/ubuntu/edge-research-v4/tools/research_v4/replay.py:341`). Data
   volume (8 pairs × ~17.5k 1h bars + BTC 4h context) is well within the
   proven P23 pipeline.

## Findings

1. None requiring change. The single first-round required change (missing
   independent-reproduction clause) is resolved by G15/K7/§6; the three
   advisories are resolved in the revised text.

Advisory note (non-blocking, no change requested): the template's header
convention is "add row to ledger first"; consistent with V24-T1/T2/T3, the
runner should add the V24-T4 ledger row at commit/decision time — this is a
runner bookkeeping step, not a pre-registration defect, and does not block
commit or fetch.

## Confirmation

- **No data and no result were used in this review.** No fresh data was
  fetched or read (`/tmp/data/fresh` not accessed), no manifest, evidence JSON
  or per-trade file exists for T4, §6 of the pre-registration is unpopulated,
  and no backtest, replay or statistic was computed. The review is based
  solely on committed repository documents and read-only source inspection
  listed above.
- The pre-registration fixes one candidate, one evaluation, all gates, seeds,
  costs, funding handling and kill criteria before any run, preserves all
  binding rejections, both disabled Adaptive reversal modes and every frozen
  rule, and is research-only with no promotion approval claimed.
