# V24-T2 — Independent Pre-registration Review (reviewer: GLM 5.3 Flash)

- Reviewer: GLM 5.3 Flash (independent pre-registration review, V24-T2,
  resumed review after the withdrawn runner cache-file auto-reject
  recorded in `AUTO_REJECT_CORRECTION.md` / `DECISION.md` — a process
  event, not a research result).
- Review UTC: 2026-12-21 (before any pre-registration commit, data fetch
  or analysis; `/tmp/data/fresh` not mounted).
- Objects reviewed: `research/external_tech/evidence/v24/T2/T2_PREREGISTRATION.md`
  (current revision, post first review round),
  `research/external_tech/evidence/v24/FRESH_DATA_SPEC.json`,
  `docs/recovery/EXPERIMENT_PREREGISTRATION_TEMPLATE.md`,
  `docs/recovery/STRATEGY_TRIAL_LEDGER.md`,
  `research/external_tech/evidence/v22/AUDIT_REGISTER_V22.md` / `audit_register.json`,
  `research/external_tech/evidence/p23/P23_CORRECTION_PLAN.md`,
  `P23_PREREGISTRATION.md`, `P23_FINAL_REPORT.md`, `COMPARISON_MATRIX_P23.md`,
  `side_bias_summary.md`, `CONFIRMED_WEAKNESSES_VS_UNCERTAINTY.md`,
  `research/external_tech/evidence/v24/T2/AUTO_REJECT_CORRECTION.md` / `DECISION.md`,
  frozen source read-only: `tools/c2_variants.py`, `tools/v18_mechanisms.py`,
  `tools/v19_vol_funding.py`, `tools/p23_common.py`, `tools/mc_robustness.py`,
  `tools/statistical_validation.py`, `tools/portfolio_bootstrap.py`,
  `tools/portfolio_mtm.py`, `tools/regime_mc.py`, `tools/edge_monitor.py`,
  `tools/v24_fetch_fresh_data.py`, `tools/data_quality_gate.py` and
  `/home/ubuntu/edge-research-v4/tools/research_v4/regime_framework.py`,
  `research_v4/replay.py`, `strategy_replay.py`.
- Method: read-only inspection of documents and frozen source plus static
  cross-checks of every cited interface, number, pair set, ledger count and
  gate. No repository or frozen module was imported or executed (no
  `__pycache__` created); no data file was read; no metric was computed.

## VERDICT: PASS

The pre-registration is complete, internally consistent, ready to commit and
fetch immediately with **no required changes**. Both required changes from the
first review round are correctly applied in the current revision (verified
independently below); everything else is unchanged in substance and stays
fixed.

## Verification of the first-round required changes (now applied)

1. **Drawdown comparison direction (was blocking) — FIXED.** §4.3 now defines
   the signed convention explicitly ("max_drawdown_R = min(run − running_max),
   ≤ 0") and all three return gates (`arm_c2_return`, `arm_vol_return`,
   `pooled_return`) require **signed candidate maxDD ≥ signed baseline maxDD,
   equivalently |candidate maxDD| ≤ |baseline maxDD|** (no worse). A deeper
   drawdown now fails and a shallower one passes, as the task minimum
   requires. The `portfolio_risk` bootstrap (P(DD ≥ 15 %) candidate ≤
   baseline) and the MTM comparison (candidate MTM max DD % ≤ baseline) are
   probability/percentage comparisons and are correctly directed as written.
2. **Profit-factor strictness (was blocking) — FIXED.** All three return
   gates now require **PF > baseline PF (strict)**, matching the task
   minimum ("improves vs frozen baseline on expectancy and PF") and the
   §1.1 hypothesis ("increases net expectancy and profit factor"). The
   absolute PF ≥ 1.10 floor is unchanged. Grep confirms no residual
   "≥ baseline PF" or inverted drawdown text remains.

Both changes tighten/repair gates only; the mechanism, data, costs, seeds,
pairs and all other gates are untouched, and no result exists to be affected.

## Checks performed and findings

1. **Template completeness — PASS.** All template sections present and
   filled: required header (trial ID, date, owner approval, pre-registration
   commit record reference, status, parent/family, cumulative trial/family
   counts), hypothesis/mechanism/new-vs-rejections (§1), data/manifest with
   data-quality gate, causality and no-fallback (§2), costs/funding/execution
   (§3), fixed trials, full gate table, statistical conventions, decision
   rule and kill criteria (§4), multiple-testing summary (§5), rollback and
   safety (§6), and an empty results section (§7). The Owner-approval field
   records exactly the 2026-12-21 owner authorization (autonomous V23/V24
   T1–T4 investigation; research-only; no promotion) and Status is
   `APPROVED_TO_RUN (research-only, no promotion)` — matching the task
   instruction; no promotion approval is claimed anywhere.

2. **Pre-registration exists before any result — CONFIRMED.** No
   `PREREGISTRATION_COMMIT.json`, no `DATA_MANIFEST_T2.json`, no
   `result.json`/`T2_RESULT.md`/`REPRODUCE.md`/`trades/` exist in the task
   directory; `/tmp/data/fresh` does not exist. §7 is empty as required and
   every results field is a to-be-filled placeholder. The header's
   pre-registration commit field resolves via the canonical
   `PREREGISTRATION_COMMIT.json` reference (`pre_registration_commit`,
   `pre_registration_sha256`, `recorded_utc`) exactly as the task flow
   specifies (runner records hash + SHA-256 immediately after commit, before
   any fetch/analysis); no other unresolved placeholder exists in the
   document. The withdrawn auto-reject (`DECISION.md` 2026-12-21T16:47Z,
   corrected in `AUTO_REJECT_CORRECTION.md`, runner defect, ledger-noted)
   occurred before any commit/fetch/result and preserved all rules; it does
   not contaminate the trial.

3. **No result leakage / no duplicate rejected approach — CONFIRMED.** The
   single candidate `COFG` (pair-centred, self-referenced, direction-neutral
   deviation of the last settled rate from the pair's trailing 90-settlement
   median, `dev = rate_cur − median(k*−90..k*−1)`, strict-inequality
   admission by side, fail-closed warm-up/tie/missing-funding) is a genuinely
   new mechanism, not a threshold tweak of V19-IMP-1 (absolute constant
   re-threshold 5→10 bp), V19-IMP-2 (side restriction), V19-IMP-3 (VOL rank
   cross), V20-C2-E4 (BTC regime condition), V21-T1/T2 (cross-sectional
   breadth), V21-T3/T4 (portfolio overlays), H6/CARRY-8H/CARRY-7D
   (funding-as-direction carry) or V24-T1 (regime/side guard, rejected
   2026-12-21) — §1.3 states each distinction and it checks out against the
   register. No prior median-deviation/relative-carry trial exists in the
   ledger or register. Exactly one mechanism is tested; no sweep (no
   alternative K, statistic, tie rule, gate placement or pair set); the
   single changed element is the gate predicate, everything else frozen and
   identical across arms. M1 (accepted-stream SHORT share lower in both arms
   and by ≥ 5 pp pooled) is a falsifiable mechanism prediction wired into the
   decision rule (§4.5), so a performance-only pass cannot claim the
   mechanism.

4. **Fresh data groups and disjointness — CONFIRMED.** T2 pairs (AXS, CHZ,
   ENJ, 1INCH, ANKR, ICP, APE, WOO — all `/USDT:USDT`), cutoff
   2026-12-15T00:00:00Z and evaluation window (listing → cutoff) match the
   task brief and `FRESH_DATA_SPEC.json` task block `T2` exactly. Verified
   disjoint from the P23/V21 20-pair panel (`p23_common.PAIRS`), the V24-T1
   group (NEO/DASH/ZRX/BAT/ONT/QTUM/KAVA/SUSHI) and the T3/T4 groups.
   Context-only BTC 4h is correctly scoped: reporting-only causal regime
   labels, never a gate/trade input, no funding requirement, included in the
   data-quality gate and manifest, fail-closed. Pairs are never replaced;
   any exclusion aborts. No dev/holdout partition is defensible because the
   rule and every gate are fixed before data access and the panel is
   evaluated exactly once, with stability assessed by pre-registered
   chronological halves, calendar-year buckets and causal BTC regime buckets.

5. **Gates vs the task minimum — not weaker anywhere; stricter in several
   places.** Verified present, correctly directed and no weaker than the
   minimum: candidate net expectancy > 0 and PF ≥ 1.10 absolute (pooled and
   per arm); candidate improves baseline on expectancy and PF (strict) with
   maxDD no worse (signed ≥ / magnitude ≤); adequacy n ≥ 40 pooled **and per
   arm** with no exception path (stricter than the "or justified" minimum);
   ≥ 60 % positive calendar-year buckets with n ≥ 5 when ≥ 2 such buckets
   (else recorded `not_applicable` with note); chronological halves
   (candidate positive in both halves and ≥ baseline); causal BTC regime
   gates; separate LONG/SHORT metrics with a per-side expectancy gate at
   n ≥ 20; cost stress ×2 (14 bps) and ×3 (21 bps) on identical trade lists
   with the baseline re-costed identically; BH-FDR q = 0.10 over a
   pre-registered 3-test one-sided permutation family (10,000 permutations,
   seed 20261221) with pooled adjusted p ≤ 0.10; DSR with N = 105 ledger
   trials and pre-registered trial_sharpes; PBO diagnostic ≤ 0.50 with an
   honest weak-estimator caveat; calendar-bucket portfolio bootstrap
   (5,000 resamples, seed 20261221, Politis–White block length, 0.5 % risk,
   risk grid) with P(DD ≥ 15 %) candidate ≤ baseline as headline and
   P(DD ≥ 10 %) reported; MTM cross-check with MTM/realised ratio and
   worse-than−1R count; truncation parity at fixed T\* = 2025-12-15T00:00:00Z
   (before every T2 pair's listing, so it is informative for all 8 pairs)
   with 1e-8 tolerance and cross-T\* holds counted; baseline parity 0
   mismatches; independent reproduction gate. Decision rule (§4.5) and kill
   criteria (§4.6) are fail-closed with no rescue path; no gate may be
   added, removed or weakened after results.

6. **Costs, funding, multiple testing, causality — SOUND.** 7.0 bps/side
   matches `FRESH_DATA_SPEC.json costs.fee_per_side_bps`; verified ≥ the
   frozen C2 convention for these tier-3 pairs (taker 5 bps + 1.25 bps
   half-spread + small-account impact at 1,000 USD equity / 0.5 % risk ≤
   7 bps/side, `research_v4/replay.py` constants checked) and identical to
   the frozen VOL `FEE = 0.0007`; parity is checked on selection fields plus
   recomputed `r = r_gross − fee_7bps − funding_r`, so the comparison is
   cost-consistent in both arms. Funding: all settled settlements strictly
   after entry through exit charged, dynamic 1h/4h/8h intervals allowed and
   histogrammed, per-hold 8h-grid coverage fail-closed (the frozen
   `_holding_has_all_settlements` check remains valid under denser
   intervals), no zero-fallback; per-decision availability and warm-up
   rejections counted. Seeds (20261221) fixed for every bootstrap/permutation
   and the block-length estimator (Politis–White via
   `mc_robustness.optimal_block_length`, `stationary`) is stated and exists.
   Causality: closed-bars-only signals, `D_i = ts_i + 4h` next-open entry
   (verified against the frozen loops' `entry_ms` conventions), gate inputs
   strictly at/before `D_i` with the median reference excluding the current
   settlement, causal BTC context via the P23-corrected
   `ctx_bar_ts + 4h ≤ entry_ms` convention (`p23_common._at_closed_bar`,
   not the defective V22 alignment), six specified unit tests including
   bit-identity perturbation tests, the strict-exclusion searchsorted check,
   synthetic decision fixtures and the contemporaneous-signal future-return
   IC ≈ 0 check. Non-overlapping per-pair targets by construction
   (`i = exit_i + 1` in both frozen loops); drawdown inference uses the
   calendar-bucket portfolio bootstrap per AGENTS.md §2b.1, regime MC is
   diagnostic-only per §2b.6, and no decay/sequential claim is made (§2b.3).

7. **Frozen-interface feasibility — VERIFIED.** All cited entry points exist
   with the stated signatures and semantics:
   `tools/c2_variants.py::simulate_pair_variant(pair, variant='funding_tailwind',
   threshold=0.00005)` with gate-first admission `carry = −side·rate ≥
   threshold` inclusive and a rejected signal consuming only its own bar;
   `tools/v19_vol_funding.py::replay_pair_gate_first(pair, d, funding,
   threshold=0.00005)` (rank_threshold 0.70, 20-bar cap);
   `research_v4/regime_framework.py::classify` / `_signal('trend_pullback', …)`;
   `tools/v18_mechanisms.py::signals_vol_expansion` (ATR% rank cross 0.70,
   EMA200, bar direction) and `_funding_cost_r`;
   `tools/mc_robustness.py::optimal_block_length`;
   `tools/statistical_validation.py::benjamini_hochberg` /
   `probability_of_backtest_overfitting` (CSCV);
   `tools/portfolio_bootstrap.py`, `tools/portfolio_mtm.py`,
   `tools/regime_mc.py`, `tools/edge_monitor.py`;
   `tools/v24_fetch_fresh_data.py` with the expected raw-cache layout
   (`TAG_1h.csv.gz`, `TAG_4h.csv.gz`, `TAG_funding.csv`,
   `CONTEXT_BTC_USDT-USDT_4h.csv.gz`, TAG = pair with `/`→`_`, `:`→`-`).
   Quoted P23 evidence matches the committed P23 files: C2 gate-pass 8,444
   SHORT / 1,138 LONG = 88.1 % SHORT; VOL gate-pass 92.8 %; accepted
   `c2_funding_tailwind` 84.1 % and `vol_funding_tailwind` 92.1 % vs 57.8 %
   raw SHORT (18,070/31,277); C2 funding bull −0.052R / reversal_up −0.172R,
   VOL bull −0.016R; forward book 37/37 SHORT −0.541R/trade;
   `btc_trend` (bull/bear/range), `btc_vol` (ATR14/close, trailing-200 rank
   ≥ 0.70 high / ≤ 0.30 low) and `btc_reversal` definitions match
   `P23_PREREGISTRATION.md`. Ledger arithmetic verified: 103 rows in
   `audit_register.json` + V24-T1 + V24-T2 = 105; funding-gate family 14
   prior members listed in the header + V24-T2 = 15. The implementation
   deliverables (`tools/v24_t2_funding_gate.py`, `tests/test_v24_t2.py`,
   Appendix A CLI interface with frozen flags/paths and no extra parameters)
   are specified and feasible with the read-only binds.

8. **Minor, non-blocking observations (no change required).**
   (a) `tools/v24_fetch_fresh_data.py` does not pre-check the venue's
   exchangeInfo market list; an unlisted symbol fails closed on the empty
   klines response and aborts, which satisfies AGENTS.md §2c (no silent
   fallback); an explicit pre-check would be cleaner but is not required.
   (b) `chronological_halves` splits each stream on its own median entry_ms
   with a common pooled median additionally reported and the pooled
   comparison gated — fixed and pre-registered, acceptable.
   (c) The candidate's stricter per-arm n ≥ 40 adequacy could end the trial
   as INSUFFICIENT on a genuinely sparse gate; that is a legitimate
   pre-registered, stricter-than-minimum risk, not a defect.
   (d) The implementation stage must honour Appendix A exactly (frozen CLI,
   evidence paths, `result.json` schema) with no added parameters.

## Confirmation

**No data or result was used in this review.** `/tmp/data/fresh` does not
exist and no fresh-data file was read; no `PREREGISTRATION_COMMIT.json`, no
`DATA_MANIFEST_T2.json`, no trade list, result JSON or statistic for V24-T2
exists or was inspected; no repository or frozen module was imported or
executed and no `__pycache__`/bytecode artifact was created (verified by
filesystem check after the review); every check above was a static
document/source read or a count/hash-level cross-check of committed
pre-existing evidence. The verdict is based solely on the pre-registration
text, the frozen repository state and the committed P23/V22/V24-T1 evidence.

**Summary:** the current revision resolves both first-round required changes
exactly (signed drawdown direction; strict PF improvement) and is otherwise
complete, causally sound, fail-closed, and ready for the pre-registration
commit and fresh-data fetch immediately. `VERDICT: PASS` with no required
changes.
