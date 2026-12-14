# STRATEGY AUDIT AND REPAIR HISTORY — V17

Every independent research-audit round, its findings and what was actually
changed. An item is only `FIXED` when a test or a regenerated evidence file
proves it.

Auditor: Free Pi headless `pi` CLI, model **GLM 5.3 Flash**
(`glm-5.3-flash`, `free_unlimited`) through the corrected catalog-driven
integration (`tools/freepi_audit.py`); fallbacks DeepSeek V4.1 Flash and
Particle-1. No credits purchased, no paid model selected.

| Round | Base | Verdict | Report |
|---|---|---|---|
| 1 | (this cycle) | pending | `INDEPENDENT_STRATEGY_AUDIT.md` |

## Methodology defects found by the author before the first audit

| ID | Defect | Effect | Fix |
|---|---|---|---|
| V17-M01 | funding cache written by a 30-day run reused by 365-day runs (BTC/ETH/SOL: 90 events instead of 1,095); `validation_ok` ignored coverage | the 365-day baseline under-charged funding for 3 of 10 pairs; the V16.5 "complete funding" claim was false for those pairs | `funding_coverage()` requires ≥ 98 %; short caches are refetched; `validation_ok` requires coverage per pair; all windows regenerated |
| V17-F01 | feature resampler used the higher-timeframe bucket containing the entry bar, including bars after the decision | a phantom "mixed regime" edge (−0.599 R) in S&D | resampled buckets carry a `closed` timestamp; only buckets closed ≤ decision time are used; every feature number in the reports is from the corrected run |
| V17-A01 | Adaptive funding-tailwind variant keyed funding by the real pair while `replay_pair` passes the literal label `PAIR` | variant returned n=0 (silently "no edge") | bind the series per pair; re-run; the first result is discarded and recorded here |

## Audit round 1 (pending)

The auditor was asked to: break the funding-coverage guard; try to construct a
look-ahead in the feature study; re-validate the C2 harness against the frozen
simulator; reproduce every headline number from the JSON; check claims against
data; and confirm no frozen strategy, config or service changed.

Its verdict and findings will be appended here, with the same
`FOUND / FIXED / DEFERRED` discipline as the engineering audit history.

---

## Round 1 — independent research audit (2026-12-14)

Auditor: GLM 5.3 Flash (`glm-5.3-flash`, `free_unlimited`), worktree at
`b6e71a4`. Verdict: **ACCEPT WITH CONDITIONS** (8 conditions). It reproduced
every headline number from the committed JSONs, re-ran the C2 baseline
validation (850/850), probed the feature path for leaks (0/97 violations on
4h/1d/funding/BTC joins), re-derived the BH implementation (200/200 random
families) and confirmed the frozen code/config was untouched.

| Finding | Severity | Disposition |
|---|---|---|
| **B1-F1** C2 "four calendar folds" were full-history exit-month quarters; the 365-day window's Jun–Sep 2026 quarter is **−0.426 R (PF 0.42)** and was undisclosed | MEDIUM→HIGH reporting | **FIXED** — `tools/c2_robustness.py` and `c2_robustness.json` publish both cuts; master §5.3, ledger, comparison and paper plan state the negative quarter and the convention |
| **B1-F2** composition numbers not traceable (153 shorts/+0.379; 19 longs/−0.239) | MEDIUM | **FIXED** — replaced with evidence values: 141 shorts/+0.415, 19 longs/−0.270 (365 d) |
| **A1-F1** funding coverage was endpoint-span only; an endpoint-only 4/541 cache passed | MEDIUM | **FIXED** — `funding_coverage()` now also requires `events/expected ≥ 0.98 − 2`; endpoint-only cache returns `ok=False` (verified) |
| **A1-F2** `validation_ok` ignored pairs that failed to load | LOW | **FIXED** — gates on `loaded_pairs == requested_pairs`; recorded in the JSON |
| **A2-F1** feature p-values/FDR computed on the pooled stream (docstring said IS only) | MEDIUM | **FIXED** — p-value and BH family now computed on the in-sample half only; all feature JSONs regenerated; after the correction **no bucket survives FDR** (C2 funding uncorrected p=0.035, q=0.61) and the reports now say so |
| **A2-F2** `x not in group` used dict equality | LOW | **FIXED** — identity-based membership |
| **A3-F1** `--runs` parsed but ignored | LOW | **FIXED** — passed through to the bootstrap |
| **A4-F1** `strict_trend` (ADP1) had no committed evidence | MEDIUM | **FIXED** — dedicated run committed (`adaptive_strict_trend_365.json`) |
| **A4-F2** stale docstring numbers | LOW | **FIXED** — docstrings cite the corrected study (−0.525 R / 20 trades −0.379 R) |
| **A5-F1** Gate pre-floor trades were charged zero funding although a median fallback was documented | MEDIUM | **FIXED** — median-rate fallback implemented (0.0 for CL, 2 bp for XAU); effect quantified (XAU +0.524→+0.529 R) and the fully observed Gate XAU subset (n=11, +0.172 R) disclosed |
| **A5-F2/F3** `executable` duplicated `funding_adjusted`; `--fee-double` unused | LOW | **FIXED** — `funding_adjusted_median` and `funding_excluded_only` blocks added; unused flag removed from the story |
| **B6-F1/F2** monthly miscount (9/12 75 % → 8/11 73 %) and attributed-sum mismatch | LOW | **FIXED** — monthly report regenerated with the exit-month convention and corrected counts |
| **C9/B-F3** "all baseline windows regenerated" was false for 30 d and 90 d | MEDIUM | **FIXED** — 30 d and 90 d regenerated under the fixed contract; ledger and master updated |
| **C13** paper plan cited a "fold 1 negative" from an earlier cycle as if current | LOW | **FIXED** — plan now separates the earlier-cycle walk-forward from this cycle's folds |
| **C14** portfolio correlation 0.066 unverifiable | NOT VERIFIED | **FIXED** — `c2_robustness.json` publishes both conventions: 0.066 by exit day (126 active days), −0.018 by entry day (136), 0.077/−0.005 over all 366 calendar days |

## Round 2 (pending)

The auditor is re-invoked on the corrected commit to verify each closure and
re-run the affected numbers.

---

## Round 2 — condition closure (2026-12-14)

Auditor: GLM 5.3 Flash (`glm-5.3-flash`, `free_unlimited`), worktree at
`12d1dd4`. Verdict: **ACCEPT** — all eight round-1 conditions closed with
reproduced numbers. The auditor re-ran `c2_robustness.py`,
`coverage_audit.py`, `feature_conditioning.py` (bit-identical p-values),
the endpoint-only cache probe (rejected), the stubbed missing-pair run
(`validation_ok False`, exit 2), and the `--runs` pass-through. Frozen code
and config untouched (`git diff cbf4dee..HEAD -- core config.yaml` empty);
staging still on `cbf4dee`, paper-only.

Two LOW residual items were raised, neither affecting a number or verdict:

| Finding | Disposition |
|---|---|
| **N1** `BtcStrict` docstring still carried the pre-fix numbers | **FIXED** at `3bdb186` — cites 20 trades −0.379 R / 77 aligned +1.027 R |
| **N2** "no bucket survives FDR" was literally false: Adaptive low-ATR is an FDR survivor (n=16, −0.880 R, q=0.0019) | **FIXED** at `3bdb186` — reports say no bucket that would *improve* a strategy survives FDR and name the negative survivor |

## Round 3 — N1/N2 closure (2026-12-14)

Auditor: GLM 5.3 Flash (`glm-5.3-flash`, `free_unlimited`), worktree at
`3bdb186`. Verdict: **ACCEPT, no remaining conditions.** It verified both
docstring and report wording against the committed feature JSONs (exactly one
q<0.10 bucket across five strategy files, negative), confirmed the commit is
documentation/docstring only, and that no report figure, frozen strategy,
config or deployed service changed.

**The V17 strategy-research audit chain is closed at `3bdb186`.**
