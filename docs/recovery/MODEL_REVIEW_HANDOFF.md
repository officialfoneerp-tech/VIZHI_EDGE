# MODEL REVIEW HANDOFF — VIZHI EDGE V3

Date: 2026-12-04 · branch `recovery/production-v2` · commit at handoff below
Primary implementation model: DeepSeek V4.1 Flash. Independent reviewer: GLM
5.3 Flash (owner-run; no other model performed an audit).

## 1. What to inspect first
1. `core/strategy_lifecycle.py` — owner-only promotion, version-bound
   artifact-backed evidence, CAS concurrency, approval invalidation on code or
   config change.
2. `core/runtime_status.py` — heartbeat missing/invalid/future/stale blocked;
   engine risk-state freshness; `BLOCKED_RISK`; no false RUNNING.
3. `core/supply_demand.py` — open-time candle alignment, completeness
   validation, suspension cancellation, existing-position management.
4. `tools/portfolio_sim.py` — MTM marks at open+bar, shared margin, per-
   observation drawdown, guards, data completeness.
5. `core/supply_demand_unified.py`, `tools/momentum_lab.py`,
   `tools/extended_dataset.py` — failed research candidates and independent
   datasets, deliberately not registered.
6. `tests/test_strategy_lifecycle.py`, `test_runtime_status.py`,
   `test_portfolio_sim.py`, `test_strategy_suspension.py`,
   `test_momentum_lab.py`.
7. `.agents/skills/` — reusable research, release-verification and
   paper-forward procedures.
8. `tools/momentum_lab.py` + `tests/test_momentum_lab.py` — real OHLC stop
   execution, signal-time ATR, strategy-specific exits, funding audit.
9. `docs/recovery/EXIT_RESEARCH.md`, `ADAPTIVE_EXTENDED_VALIDATION.md`,
   `GOLD_OIL_RESEARCH.md`, `SD_UNIFIED_FAILURE_ANALYSIS.md`.

## 2. Reproduce
```
cd ~/edge
PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q -p no:cacheprovider -rs
STAGING_DATABASE_URL='mysql+pymysql://vizhi_stage:***@127.0.0.1:3306/vizhi_edge_staging' \
  PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_mariadb_staging.py -q
PYTHONPATH=.venv/lib/python3.12/site-packages .venv/bin/python tools/portfolio_sim.py \
  --strategies adaptive --json /tmp/ve/portfolio_adaptive_review.json
```
Expected current: **1147 passed / 0 skipped / 0 failed / 31 subtests**.
Current evidence: all momentum/H4/H5 rejected; Adaptive/Pro paper-only;
Gold/Oil actual instruments positive but paper-only; Unified redesign rejected.

## 3. Questions for the independent reviewer
- Does `live_entries_allowed(..., verify_code=True)` truly fail closed on any
  source/config change, including partial registry writes?
- Can an attacker or bug submit evidence whose artifacts pass hashes but whose
  gate content is unrelated to the strategy?
- Does the MTM timeline ever use a candle at or after the observation time?
- Does momentum sizing use only ATR known at the signal close, and do
  overlapping signals consume shared capital/ownership?
- Can unavailable funding ever be counted as zero-cost validated evidence?
- Does an incomplete pair always make `validation_ok` false and the CLI exit 2?
- Can suspended strategies open new real money or leave a pending order?
- Are risk-state staleness and heartbeat staleness both enforced before every
  healthy label?
- Any financial-accounting identity or cross-user leak that remains.
- Does every stop execute against OHLC with gap-at-open semantics, and is the
  stop always checked before target?
- Does any missing funding interval or incomplete candle still validate?
- Are the exit policies genuinely strategy-specific rather than a universal
  hold?

## 4. Extended research
`EXTENDED_RESEARCH.md` is the current evidence: Binance 20p × 12,005 and Gate
20p × 9,005 1h bars, 0 gaps/duplicates. Gate funding only covers 180 days, so
its 9,000-bar result is inspection-only. Corrected M1/M2/M3, H4 and H5 are all
rejected. The hardcoded staging DB password was removed and the staging
credential rotated.

## 5. Known external blockers (not fixes)
Authenticated testnet keys, production VPS/SSH, production fills, external
penetration test and human pixel-level UI review. No live promotion, deploy,
merge or real-money order is authorized or performed.

## 6. V3.1 delta for this independent review (2026-12-04)

Scope of what changed since the last handoff. Review these specifically; the
older sections remain valid.

### 6.1 New code to audit
| File | Claim to verify |
|---|---|
| `core/risk_profiles.py` | `production` is derived from live config; research profiles are immutable copies; unknown names fail closed; `validate_profile` rejects impossible budgets |
| `core/order_constraints.py` | notional/margin/min-order maths, Gate contract sizes, `affordable_risk_pct` never overstates what is executable |
| `core/supply_demand_rejection.py` | rejection geometry cannot look ahead (entry is the *signal bar's* close, filled next bar); inheritance from Unified does not bypass the zone/score filter |
| `tools/adaptive_walkforward.py` | entries are kept only inside `[lo, hi)`; warm-up bars are never traded; folds are contiguous and non-overlapping; funding audited per pair |
| `tools/min_order_audit.py` | public metadata only, no keys, no orders |
| `tools/paper_forward.py` | three books are truly isolated (separate `strategy` scope, separate equity, no cross-book open counts) |

### 6.2 The defect worth re-checking
`tools/adaptive_root_cause.py` previously ran its **production** scenario with
no config, so it used the 2 % research default and reported it as "live
defaults". It is fixed and regression-tested, and the numbers in
`ADAPTIVE_ROOT_CAUSE.md` were corrected (production 12k is **−16.94 % / DD
17.33 %**, not −14.57 % / 15.71 %). Please confirm no other tool labels a run
with a profile it did not actually use — that class of bug is the one to hunt.

### 6.3 Claims that are deliberately NOT made
- Walk-forward is **not** a pass: fold 1 is negative for all three profiles.
- Adaptive is **not** promoted; it remains PAPER_ONLY with 0 forward trades.
- The 0.5 % / 3-slot candidate is **not** small-account executable on a $10
  Binance book (5/32 combinations fill).
- Confirmed-rejection S&D is **rejected** on both venues, not "promising".
- The 15 % drawdown hold does **not** cap marked-to-market drawdown.

### 6.4 Evidence
`adaptive_root_*.json`, `adaptive_walkforward_unseen.json`,
`sd_rejection_*.json`, `min_order_audit.json`, `gold_oil_independent.json`;
SHA-256 in `research_artifact_hashes.txt`. Full suite **1166 passed /
0 skipped / 0 failed / 31 subtests** on real MariaDB 10.11 staging.

## V3.1 handoff addendum (2026-12-04)

Reviewed state (commit on `recovery/production-v2`):

- **Risk parity**: per-book brakes (`core/paper_risk.py`), profile-driven limits,
  no silent production defaults (`core/risk_profiles.production_profile` raises).
- **Execution parity**: paper uses the live leverage figure and per-pair venue
  rules (step/min amount/min cost/contract size); unknown rules refuse the entry.
- **Walk-forward**: calendar-aligned folds on the common window, reserved
  warm-up, timestamp-joined BTC leader, `folds_disjoint` in the JSON. Audit:
  `WALKFORWARD_ALIGNMENT_AUDIT.md`; fold-1 explanation:
  `ADAPTIVE_FOLD1_ANALYSIS.md`.
- **New research**: H6 funding carry ran and was REJECTED (fee-dominated in net
  terms); H7-H9 are recorded as blocked/unrun in `STRATEGY_HYPOTHESES_V3.md`.
- **Test evidence**: full suite result is recorded in `WORK_PROGRESS.md` for this
  commit; targeted parity tests are listed in `FORWARD_TEST_REPORT.md`.

Reviewer questions worth asking:
1. Are the brake limits applied to the *profile* (not config) in every paper
   path, including future ones?
2. Does any caller still construct `production` without a config?
3. Does the walk-forward report fold 1 and the fold-level universe honestly?
4. Is the H6 rejection reported as fee-dominance rather than "no edge"?

## 7. Overnight pass — scope for the GLM Flash independent audit

Baseline commit `76141eb` → `19713e3` (4 commits). Review these, and prefer
"not proven" over "probably fine" if a claim is not demonstrated by a test.

### 7.1 Code to audit (highest value first)
| File | What must hold |
|---|---|
| `core/order_constraints.py::stop_vs_liquidation` | the isolated-margin formula `entry*(1/L - mmr)`, the 80 % buffer convention, "skipped at ≤1x or buffer 0", and **fail-closed** on unusable input. It is now used by `run_live` **and** `run_paper`; check the two callers pass the same leverage and margin-rate values. |
| `core/paper_risk.py` | each book's brakes use **the profile's** limits (not `config.yaml`) and **that book's** curve; unknown/unreadable input fails closed; one book's loss cannot block another. |
| `core/risk_profiles.py::production_profile` | no numeric fallback remains; `0` still means "brake off"; junk types are refused rather than coerced. |
| `db_handler.paper_daily_loss` | scoped to `is_paper=1` **and** the strategy; legacy SQL `NULL` strategy maps to `mean_reversion`; real-money rows can never count. |
| `core/supply_demand.py::run_paper` | `market_rules` floors (never rounds up) and refuses rather than bumps; the margin re-check after rounding; the new liquidation block cannot be bypassed by the resting-entry path. |
| `tools/adaptive_walkforward.py` | calendar folds on the **common** window, reserved warm-up, BTC leader joined by **timestamp**, `folds_disjoint`, and that `--warmup` is actually honoured. |
| `tools/portfolio_sim.py` | `derisk_schedule` and `correlation_limit` are **off by default** and provably do not change results when unset; the correlation series is keyed by candle availability. |

### 7.2 Claims to attack
- "Paper and live cannot disagree about the liquidation rule." (shared helper — verify the callers' inputs.)
- "No engine can read a future bar." (`test_engine_no_lookahead.py` poisons future bars; try to find a leak it would miss, e.g. through the leader, htf, or regime series.)
- "A walk-forward fold is measured under the same conditions as the others." (warm-up, boundaries, disjointness.)
- "`production` is never substituted." (grep for any remaining numeric default in the risk path.)

### 7.3 Verdicts that must NOT be softened
- Funding carry: **REJECTED** in both designs. Do not re-open on a neighbour cell.
- Progressive de-risking: **NOT SUPPORTED** (helped 1 of 4 folds).
- Correlation guard: **not enabled** (helped only the 0.5 % book).
- Adaptive and Gold/Oil: **PAPER_ONLY**, with no forward record / tiny sample respectively.

### 7.4 Evidence
`FINANCIAL_INTEGRITY_AUDIT.md`, `OVERNIGHT_REPORT.md`, `FUNDING_CARRY_RESEARCH.md`,
`DRAWDOWN_CONTROL_RESEARCH.md`, `CORRELATION_CONTROL_RESEARCH.md`,
`GOLD_OIL_EXTENDED_VALIDATION.md`, `research_artifact_hashes.txt` (26 artifacts,
verified 0 mismatches), suite **1243 passed / 0 skipped / 31 subtests** on real
MariaDB 10.11 staging.
