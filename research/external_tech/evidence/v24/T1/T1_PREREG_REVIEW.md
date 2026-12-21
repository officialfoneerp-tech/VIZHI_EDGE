# V24-T1 pre-registration review — independent reviewer (stage: prereg_review, revision cycle 2)

**Reviewer model:** GLM 5.3 Flash (independent, per stage brief).
**Date (UTC):** 2026-12-21.
**Documents reviewed (read-only):**
`research/external_tech/evidence/v24/T1/T1_PREREGISTRATION.md` (current REVISED
revision),
`research/external_tech/evidence/v24/FRESH_DATA_SPEC.json`,
`docs/recovery/EXPERIMENT_PREREGISTRATION_TEMPLATE.md` (V22),
`docs/recovery/STRATEGY_TRIAL_LEDGER.md`,
`research/external_tech/evidence/v22/AUDIT_REGISTER_V22.md`,
`research/external_tech/evidence/p23/P23_CORRECTION_PLAN.md`,
`research/external_tech/evidence/p23/P23_PREREGISTRATION.md`,
`research/external_tech/evidence/p23/P23_FINAL_REPORT.md`,
`research/external_tech/evidence/p23/STATISTICS_P23.md`,
`research/external_tech/evidence/p23/parity_c2.json` / `parity_vol.json`,
`research/external_tech/evidence/v19/unseen_data_manifest.json`,
`research/external_tech/evidence/v21/unseen_extra_manifest.json`,
`research/external_tech/evidence/v18/vol_funding_overlay.json`,
`V20_CONSOLIDATED_REPORT.md`, plus repo tooling (`tools/mc_robustness.py`,
`tools/portfolio_bootstrap.py`, `tools/portfolio_mtm.py`) and the frozen code
paths (`/home/ubuntu/edge-research-v4/tools/research_v4/{regime_framework.py,
c2_paper_engine.py,c2_variant_parity.py}`, `/home/ubuntu/edge/.venv/bin/python`)
verified to exist.

This file replaces the revision-cycle-1 review. That review returned PASS with
five findings and the pre-registration has since been revised; this review
re-checks the **current revision** against every source, not the prior text.

## VERDICT: PASS

The revised pre-registration is ready to commit and fetch immediately with **no
required changes**. It is complete against the V22 template, fixes one single
guard rule and exactly two arms with gates never weaker than the task
minimums, specifies exactly the fresh unseen T1 pair group, contains no result
leakage and no duplicate of a binding-rejected approach, and all five
cycle-1 findings are verifiably incorporated without altering the rule or any
gate.

## Findings

1. **(Cycle-1 item — RESOLVED, verified.)** BTC/USDT:USDT 4h context data is
   now explicitly authorized as a **context-only** series (§2: same public
   keyless Binance USD-M `/fapi/v1/klines` endpoint, `interval=4h`, listing
   through the cutoff; never traded, no funding requirement, mandatory input;
   included in the data-quality gate and in `DATA_MANIFEST_T1.json` with its
   own row count/timestamps/SHA-256/data-quality counts; any BTC context data
   failure is fail-closed abort; synthetic substitution prohibited). This
   removes the cycle-1 contradiction with the "no other data source" clause,
   which now correctly reads "No other data source, **traded pair** or era".
2. **(Cycle-1 item — RESOLVED, verified.)** The header no longer carries
   placeholders. Owner approval records exactly the 2026-12-21 owner
   authorization (autonomous V23/V24 T1–T4 investigation; research-only; no
   promotion), Status is `APPROVED_TO_RUN (research-only, no promotion)`, and
   the pre-registration commit is handled correctly: the runner commits this
   document first, then writes the exact commit hash and SHA-256 into
   `research/external_tech/evidence/v24/T1/PREREGISTRATION_COMMIT.json`
   before any fetch/analysis, with a hard abort if the record is absent or
   the hash mismatches. No unresolved placeholder remains anywhere in the
   document (the only "PENDING" strings are the intentionally blank §7
   results fields). Note: this review sandbox is not a git repository and
   `/tmp/data/fresh` is not mounted here; the commit must be made in the
   canonical repository and the fetch uses the public keyless endpoints per
   the spec — neither gap affects the document content.
3. **(Cycle-1 item — RESOLVED, verified.)** §1 now states the distinction from
   V20-C2-E4 explicitly and accurately. I re-checked the committed V20
   evidence: E4 was a range-only *entry-condition* filter (unseen n=567,
   +0.0651R, PF 1.106, below the unseen baseline +0.0724R → `REJECTED_OOS`).
   Guard G changes no entry/exit rule, keeps all LONG entries and all
   bear/range/stable SHORTs, and rejects only SHORT entries while the causal
   BTC trend is bull/`reversal_up` plus a fail-closed condition. It is not a
   re-run of E4.
4. **(Cycle-1 item — RESOLVED, verified.)** §5 now fixes all statistics
   before the run: seed `20261221`, 2,000 stationary-bootstrap resamples, and
   the block-length estimator named explicitly (Politis–White 2004 with the
   Patton–Politis–White 2009 correction, via `mc_robustness.optimal_block_length`,
   applied to the 24h calendar-bucket realised-R series). I verified
   `optimal_block_length` exists in `tools/mc_robustness.py` (line 46),
   `bucket_hours=24` is the default in `tools/portfolio_bootstrap.py`, and the
   pre-registration correctly overrides the tools' default `seed=7`
   (`mc_robustness.py` line 207, `portfolio_bootstrap.py` line 200,
   `portfolio_mtm.py` line 456) with `seed=20261221` for baseline and
   candidate identically, committed in the evidence JSON. These match the P23
   convention (seed 20261221, 10,000 permutations; the trial uses 2,000
   resamples for bootstrap statistics, pre-stated and identical on both
   sides).
5. **(Cycle-1 item — RESOLVED, verified.)** Gate 10 makes the MTM cross-check
   mandatory for this trial: `tools/portfolio_mtm.py` (verified present, with
   `bootstrap_dd_samples(..., seed=7)` default that the pre-registration
   overrides) must be applied to both streams under the stated fixed
   conventions (start equity 1000, 0.5% risk/trade, `max_open=5`, leverage
   10, 4h mark `bar_seconds=14400`, complete-data requirement); if it cannot
   be applied the run must record the concrete technical reason and counts —
   a silent skip fails the gate. Portfolio bootstrap `P(DD >= 15%)` is
   required from `tools/portfolio_bootstrap.py` (calendar buckets, not
   trade-level resampling), consistent with AGENTS.md §2b.
6. **(Non-blocking — no action required.)** Under the P23 definition,
   `reversal_up` requires current `btc_trend == bull`, so the guard's "bull OR
   reversal_up" union is exactly "reject SHORT while trend is bull" plus the
   fail-closed condition. The pre-registration states this equivalence itself
   (§4.1); no ambiguity and no hidden parameter.
7. **(Feasibility — assessed feasible.)** P23 full-window accepted streams:
   C2 funding-tailwind n=2,392 and VOL funding-tailwind n=1,324 over the 20
   -pair ~6.3-year panel; the T1 pairs are all long-history USD-M perpetuals,
   so ~700–1,000 baseline trades per stream is a reasonable expectation
   before the guard, and the guard removes only the SHORT-in-bull subset
   (P23 gate-pass shorts in adverse buckets are roughly a fifth of accepted
   trades), leaving candidate n >= 40 and >= 2 calendar-year buckets with
   n >= 5 realistically attainable. If not, the pre-registered
   `INSUFFICIENT` verdict applies with no rescue — acceptable by design.

## Checks performed and confirmed

1. **Template completeness:** every V22 template section is present and
   filled — header (Trial ID, date, owner approval, commit mechanism, status,
   parent/family, cumulative trial count), hypothesis/mechanism/new-vs-
   rejections, data/manifest/quality gate/causality, costs/funding/execution
   model, exact fixed trials + numeric gates, statistical correction,
   holdout/unseen rule, kill criteria, rollback/safety, results table
   intentionally blank. A binding safety declaration is included.
2. **Pre-registration exists before any result:** §7 states no result exists;
   `evidence/v24/T1/` contains only this pre-registration and the review file
   — no manifest, trades, parity or results JSON exists for V24-T1;
   `V24-T1` appears in neither `STRATEGY_TRIAL_LEDGER.md` nor
   `AUDIT_REGISTER_V22.md` (correct for a proposed trial; the ledger count is
   to be recorded at run time, not fabricated). The reviewer fetched no data
   and ran no backtest.
3. **No result leakage / no duplicate rejected approach:** exactly one fixed
   guard and two arms; no grid, threshold, lookback or side variation; the
   rejected mechanisms are cited and mechanically distinct — V21-T1/T2
   (EMA50 breadth alignment), V21-T3/T4 (5-day correlation >= 0.8 /
   same-side cap), V19-IMP-1/2/3 (carry threshold, short-only, ATR rank),
   V20-C2-E4 (range-only filter), DERISK, CORR-0.8, XASSET, M1–M3, H4–H6,
   CARRY-8H/7D, SD-V1/V2/U/RJ — the full binding list from the task brief is
   present verbatim. P23 associations motivating G are labelled as measured
   on already-used data, with the fresh panel as the only test.
4. **Exact fresh unseen groups and disjointness:** the 8 T1 pairs match
   `FRESH_DATA_SPEC.json` exactly (`NEO`, `DASH`, `ZRX`, `BAT`, `ONT`,
   `QTUM`, `KAVA`, `SUSHI`, all `/USDT:USDT`), cutoff
   `2026-12-15T00:00:00Z`, window listing→cutoff, entries through the cutoff
   with fail-closed truncation of anything at/after it. I machine-checked
   disjointness: no T1 symbol appears in `p23/data_manifest.json`,
   `v19/unseen_data_manifest.json` (core 8: BTC/ETH/SOL/BNB/ADA/XRP/DOGE/LTC),
   `v21/unseen_extra_manifest.json` (extra 12: AVAX/LINK/DOT/BCH/TRX/NEAR/
   APT/ARB/OP/SUI/INJ/ATOM) or `v18/vol_funding_overlay.json`; T1 is also
   disjoint from the T2/T3/T4 groups in the same spec. The prior review's
   "ONT substring false positive" caution was re-verified — no real T1
   symbol in any prior manifest.
5. **Gates not weaker than the task minimums** (each equal or stricter):
   fixed rule pre-registered ✓; fresh unseen only ✓; candidate net expectancy
   > 0 and > baseline ✓; PF >= 1.10 and > baseline ✓; max DD R no worse with
   "no worse" explicitly defined ✓; >= 60% of n>=5 calendar-year buckets
   positive when >= 2 exist, stricter by making < 2 buckets `INSUFFICIENT`
   ✓; n >= 40 mandatory else `INSUFFICIENT` with no rescue ✓; DSR >= 0.95,
   16-block CSCV PBO reported (`NA` with reason if n < 32, not a pass),
   BH-FDR q < 0.10 across the 2 pre-registered primary arm tests with
   calendar-bucket/non-overlapping inference ✓; 2x/3x cost stress (2x must
   still beat baseline; 3x expectancy > 0) ✓; fees 7 bps/side + all settled
   funding strictly after entry through exit with dynamic 1h/4h/8h intervals
   and fail-closed missing settlements (matches `FRESH_DATA_SPEC.json`
   verbatim) ✓; fixed chronological halves at `2023-06-15T00:00:00Z` and
   calendar-year/regime/side cuts pre-registered as descriptive ✓; separate
   LONG/SHORT metrics with a failed-side disclosure rule that cannot be used
   for post-hoc selection ✓; causality/truncation/parity proofs before any
   candidate number, including the synthetic contemporaneous-signal IC ~ 0
   test, multi-timestamp truncation parity, BTC join `bar_ts + 4h <= decision`,
   and trade-for-trade baseline parity with the committed 730-day references
   (C2 850/850, funding 321/321, VOL 357/357 — verified present in
   `parity_c2.json`/`parity_vol.json`) ✓; portfolio bootstrap `P(DD >= 15%)`
   + mandatory MTM cross-check ✓; independent reviewer reproduction as a
   pass condition ✓; explicit "no gate may be added, removed or weakened
   after results" ✓.
6. **Costs/funding/causality fidelity:** regime definitions were compared
   token-by-token against `P23_PREREGISTRATION.md` — `btc_trend`
   (`close > EMA50 > EMA200` + 6-bar EMA50 slope for bull; mirrored for bear;
   else `range`), `btc_reversal` vs `btc_trend(i-30)` (30 × 4h = 5 days),
   `btc_vol` trailing 200-bar `ATR14/close` rank (high >= 0.70 / low <= 0.30,
   descriptive only, not in the guard), pair-local `pair_trend` same formula,
   funding context last settlement <= decision, entry next 4h open,
   stop-before-target, gap-through at bar open, indicators EMA20/50/200
   (`span`, `adjust=False`)/RSI14/ADX14/ATR14/Donchian. All match. Every P23
   number quoted in the pre-registration was re-checked against the committed
   evidence and is correct: C2 gate-pass 88.1% SHORT; accepted C2 funding
   2,012 SHORT / 380 LONG (84.1% SHORT); VOL gate-pass 92.8% SHORT; C2
   funding `btc_trend` adj p=0.089 (bull −0.052R), `btc_reversal` adj
   p=0.0496 (reversal_up −0.172R); VOL funding `btc_trend` adj p=0.0496
   (bull −0.016R, bear +0.335R, range +0.273R); forward 37/37 SHORT
   −0.541R/trade, PF 0.303.
7. **Rollback/safety:** research-only file scope (`research/external_tech/
   evidence/v24/T1/`), no frozen strategy (`core/supply_demand*.py`,
   `core/adaptive_strategy.py`, `tools/research_v4/*`), no `config.yaml`, no
   risk limit, qualification threshold, paper state, service, deployment or
   real-money order; no credentials, no paid API/model/credit; raw cache in
   `/tmp/v24-t1` never committed, only hashes/manifest/evidence JSON;
   rollback = revert research commits. Consistent with AGENTS.md §4 hard
   constraints and the kill criteria (abort on data-quality, BTC context,
   funding-coverage, parity, causality/truncation, symbol-validation or
   baseline-reproduction failure; stop at first failed gate; no rescue).

## Data/result confirmation

No data were fetched, no backtest was run and no result was computed or
consulted for this review. `/tmp/data/fresh` is not mounted in this review
sandbox and was not accessed. The only file written by this review is
`research/external_tech/evidence/v24/T1/T1_PREREG_REVIEW.md` (this file,
replacing the cycle-1 review). The pre-registration, spec, template, ledger,
P23/V18–V22 evidence, tools and frozen code were read read-only and were not
modified. The reviewer confirms the pre-registration can be committed and the
fetch started immediately after the commit record is written.
