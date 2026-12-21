# V24-T3 — Independent Pre-Registration Review (reviewer model GLM 5.3 Flash)

- **Reviewed file:** `research/external_tech/evidence/v24/T3/T3_PREREGISTRATION.md`
  (revised revision; supersedes this reviewer's earlier REJECT round, whose two
  required changes are re-checked below)
- **Reviewed against:** `docs/recovery/EXPERIMENT_PREREGISTRATION_TEMPLATE.md`,
  `research/external_tech/evidence/v24/FRESH_DATA_SPEC.json` (T3 section),
  P23 correction plan and trade-quality evidence
  (`research/external_tech/evidence/p23/P23_CORRECTION_PLAN.md`,
  `TRADE_QUALITY_SUMMARY_P23.md`, `FORWARD_QUALITY_P23.md`),
  `docs/recovery/STRATEGY_TRIAL_LEDGER.md` (V24-T1/V24-T2 rows, V22 snapshot),
  `docs/recovery/STRATEGY_EXPERIMENT_LEDGER.md` (`trail_1.5` rejection row),
  `AGENTS.md` policy.
- **Review UTC:** 2026-12-21
- **Scope:** independent pre-registration review only. The pre-registration,
  code and data were **not modified** by this review; the only file written is
  this review.

## VERDICT: PASS

The revised pre-registration is ready to commit and fetch immediately, with no
required changes. Both required changes from the previous review round are
resolved:

1. *(previous round, resolved)* **DSR decision rule.** Gate 15 and §4.4 now
   register exactly one DSR pass condition — `DSR > 0.50` at `n_trials = 106`
   (harness check name `dsr_gt_0p50`, the executed V24 family convention,
   verified against the V24-T2 result gates dict in the ledger) — and state
   explicitly that the 0.10 skill-floor figure is a reporting diagnostic only,
   never a gate. The overall-decision paragraph references the same 0.50
   threshold. There is no remaining threshold conflict between the
   pre-registration and the harness.
2. *(previous round, resolved)* **Broken cross-reference.** Gate 15 now cites
   §4.4 (where DSR/PBO methodology lives); no dangling "(see §5)" reference
   remains.

## Re-verification performed on this revision

1. **Template completeness:** all required header fields present (trial ID,
   date, owner approval, commit flow, status, family, cumulative count) and
   all six template sections present with the required content.
2. **Owner approval field:** records exactly the 2026-12-21 owner
   authorization (autonomous V23/V24 T1–T4, research-only, no promotion);
   status `APPROVED_TO_RUN` (research-only); promotion is correctly not
   claimed anywhere.
3. **Pre-registration exists before any results:** §6 is entirely
   `TO BE COMPLETED AFTER THE RUN`; no fresh T3 data exist in this sandbox
   (`/tmp/data/fresh` absent); `DATA_MANIFEST_T3.json` has not been produced;
   the T3 directory contains only the pre-registration and this review. The
   header's commit flow (`PENDING_RUNNER_RECORD` → runner commits → hash +
   SHA-256 recorded in `PREREGISTRATION_COMMIT.json` before any fetch) matches
   the authorized runner pattern used for V24-T1/T2 and is referenced, not an
   unresolved placeholder.
4. **No result leakage / duplicate rejected approach:** the candidate (fixed
   50%-of-position resting limit at +1.0R, stop never moved, frozen 3R target
   and 30-bar cap on the residual) is distinct from the rejected
   `trail_1.5` ATR trail (`STRATEGY_EXPERIMENT_LEDGER.md`: REJECTED, +0.039R
   vs +0.126R baseline, worse drawdown), `funding_trail`, and the frozen
   `be_1r` breakeven switch (verified present in
   `edge-research-v4/tools/research_v4/regime_framework.py` as a different
   variant). All binding rejections (V21-T1..T4, V19-IMP-1..3, V20-C2-E4,
   DERISK, CORR-0.8, XASSET, M1–M3, H4–H6, CARRY-8H/7D, SD-*) are listed in
   §1.3 and none is re-run; no sweep is registered.
5. **Fresh unseen groups and disjointness:** verified programmatically — the
   8 T3 pairs (1000SHIB, MASK, FLOW, GMT, ROSE, API3, AR, PEOPLE) are
   disjoint from the T1, T2 and T4 pair groups in `FRESH_DATA_SPEC.json`;
   cutoff `2026-12-15T00:00:00Z` and evaluation window match the spec;
   context-only BTC/USDT:USDT 4h is fail-closed and included in the
   data-quality gate and manifest.
6. **Gates vs task minimums:** every minimum is present and none weakened —
   candidate expectancy > 0 (gate 5), PF ≥ 1.10 (gate 6), beats baseline on
   expectancy and PF (gate 7), max DD R no worse (gate 8), ≥60% of n≥5 year
   buckets positive with the ≥2-bucket condition (gates 4/9), n ≥ 40 (gate 4),
   DSR/BH-FDR/PBO accounting (gate 15, §4.4), 1×/2×/3× cost stress (gate 11),
   settled funding fail-closed (§3), chronological halves (gate 10), regime
   buckets (gate 13), per-side metrics (gate 12), six no-look-ahead/
   truncation-parity/next-open/funding-causality tests (§2.3, gate 3),
   portfolio bootstrap `P(DD ≥ limit)` (gate 16) + MTM cross-check (gate 17),
   independent reproduction with `reproduction_command` in `result.json`
   (gate 18). Stricter additions are permitted (absolute
   `P(DD ≥ 15%) ≤ 0.15` in gate 16; DSR > 0.50 instead of the 0.10 floor;
   regime buckets no worse than baseline by >0.05R in gate 13).
7. **Costs/funding/causality soundness:** 7 bps/side charged per leg
   (entry full notional + each exit leg's notional); funding strictly
   `entry_ms < ts <= exit_ms` with dynamic 1h/4h/8h intervals, never
   rescaled, fail-closed on any missing hold settlement; entry at next 4h
   open; stop checked before target; ambiguous bars resolved conservatively;
   gap-through exits fill at the open and are counted. The §4.2 leg
   accounting was re-derived by this reviewer: the gross break-even
   condition `0.5*(1 − R_full)` is algebraically correct, and the leg
   fee/funding formulas reduce exactly to the baseline formulas when the
   partial does not fill — so both arms share identical entries, risk unit
   and cost conventions and the paired-difference inference is valid.
8. **Determinism:** seeds fixed at 20261221 everywhere (CI bootstrap 2,000;
   portfolio bootstrap 5,000; permutation 10,000); block-length estimator
   stated explicitly (Politis–White 2004 / Patton–Politis–White 2009
   stationary, via `tools/mc_robustness.optimal_block_length`).
9. **Trial-count arithmetic:** 103 V22 snapshot rows + V24-T1 + V24-T2 +
   V24-T3 = 106, consistent with the V24-T2 run's `dsr_n_trials = 105`.
10. **Feasibility:** all referenced frozen/importable components exist and
    are read-only: `edge-research-v4/tools/research_v4/regime_framework.py`
    (`_state`, `classify`, `_signal('trend_pullback', ...)`),
    `tools/strategy_replay.py::funding_cost_r`,
    `tools/mc_robustness.py::optimal_block_length`,
    `tools/statistical_validation.py::deflated_sharpe_ratio` /
    `probability_of_backtest_overfitting`, `tools/portfolio_bootstrap.py`,
    `tools/portfolio_mtm.py`, `tools/c2_variants.py::simulate_pair_variant`,
    `tools/v24_fetch_fresh_data.py --spec --task`, and
    `/home/ubuntu/edge/.venv/bin/python`. Expected trade counts on 8
    long-history USD-M pairs comfortably exceed the n ≥ 40 adequacy gate
    (T1/T2 panels of the same design produced 1,000+ candidate trades).
11. **P23 motivation citations verified** against committed evidence:
    C2 baseline 49.7% MFE ≥ 1R and 15.7% ≥1R→≤0; winners' giveback median
    0.604R vs losers 1.510R; funding-tailwind 51.25% MFE ≥ 1R / 62.33%
    MFE>0-but-loss; forward book 37 trades, 43.24% ≥0.5R-then-loss and 0/37
    target exits (exit reasons Time 9 / Stop Loss 28). MFE is correctly
    framed as retrospective motivation, not an entry feature or proof.
12. **PBO limitation honestly stated:** with two arms CSCV PBO is degenerate;
    it is registered as a diagnostic with the limitation stated in the result,
    and multiplicity control is carried by the BH-FDR + DSR gates.

## Data/result confirmation

- **No data were used:** no fresh T3 data exist in this sandbox
  (`/tmp/data/fresh` is absent; `DATA_MANIFEST_T3.json` has not been
  produced); this review read only the pre-registration, the spec, the
  template, the ledger history (prior-trial rows only) and committed P23
  evidence.
- **No result was used or produced:** no replay, backtest, bootstrap,
  permutation or metric computation was run for V24-T3; no file other than
  this review (`T3_PREREG_REVIEW.md`) was created or modified; the
  pre-registration, code and data were not touched.
- Ledger history (V24-T1/T2 rejections on their own pair groups) was read for
  context and trial counting only; it contains no T3 result and no T3 data.
