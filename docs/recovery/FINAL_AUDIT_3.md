# FINAL AUDIT 3 — release-candidate re-audit after source review

Date: 2026-12-04 · agent-run, not an external firm · branch `recovery/production-v2`

## Scope
Re-audited the ten independent-review items against the actual code and a full
regression run. Checked source, tests and generated evidence; did not touch
production, keys, real orders or `main`.

## Findings and fixes
| # | Review item | Finding | Fix / evidence |
|---|---|---|---|
| 1 | Drawdown % used final peak | **Confirmed defect** | `max((peak_t−eq_t)/peak_t)` per observation; test `test_max_drawdown_uses_the_peak_at_each_observation_not_the_final_peak` |
| 2 | Simultaneous/overlapping closes | **Confirmed ordering risk** | all exits at a timestamp settle before entries; `test_simultaneous_exits_are_settled_before_the_next_entry` |
| 3 | MTM, unrealized, shared margin, guards | Missing | candle marks, floating equity, mark-notional margin, sticky daily + peak guards; `test_mark_to_market_equity_includes_unrealized_pnl` |
| 4 | Missing/invalid/stale heartbeat healthy | **Confirmed defect** | `HEARTBEAT_MISSING`/`INVALID`/`STALE`, entries blocked; 13 runtime tests |
| 4b | Risk restrictions absent | **Confirmed gap** | engine publishes `entry_risk:*`; `BLOCKED_RISK`; values in payload |
| 5 | Lifecycle evidence/owner/concurrency | **Confirmed weak** | owner-only, version-bound evidence, 8 mandatory gates, CAS writes; 11 tests |
| 6 | Suspension routing/cancel/management | Unverified | 4 suspension tests + alias tests; open positions still bracketed |
| 7 | Results recalculated | Done | new JSON and reports; old pre-fix aggressive numbers marked superseded |
| 8 | Adaptive forward/research | Continued | 218 cycles / 3 h 43 m, 0 entries; 9k holdout retained |
| 9 | Inconsistent reports | Fixed | current counts and portfolio figures synced; old audits marked historical |
| 10 | Regression + audits | Done | **1136 passed / 0 failed / 0 skipped / 31 subtests** |

## Verdict
**Software release candidate: PASS with documented PARTIAL/BLOCKED layers.**
**Live strategy: NOT APPROVED** — Adaptive remains paper-only; V1/V2 rejected.
No merge/deploy/real-money action.

## Addendum — V3 research and hardening
- Added `core/supply_demand_unified.py` candidate (V2 zone/structure + BOS +
  near entry + structure TP). 8p × 5k: +0.048R/PF 1.078, first half −0.035R,
  doubled cost −0.087R/PF 0.877 → **REJECTED**, not registered/routed.
- Added `tools/momentum_lab.py` and M1/M2/M3 trials. M1 −0.046R/PF 0.95,
  M2 −0.085R/PF 0.91, M3 +0.079R/PF 1.095 but doubled cost −0.046R/PF 0.95 →
  **all REJECTED**. `MOMENTUM_RESEARCH.md`, `STRATEGY_TRIAL_LEDGER.md`.
- Approval is now invalidated when live strategy source or effective config
  changes (`code_sha256`/`config_sha256` stored in the approval row; engine and
  status verify them). Tests added.
- FRESH risk state: `published_at` required, ≤180 s, fails closed.
- MTM is open-time + bar; incomplete candles make `validation_ok=False`.
- **1136 passed / 0 skipped / 0 failed / 31 subtests.**
