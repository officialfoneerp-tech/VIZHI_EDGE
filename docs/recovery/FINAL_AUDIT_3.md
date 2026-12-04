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
| 10 | Regression + audits | Done | **1127 passed / 0 failed / 0 skipped / 31 subtests** |

## Verdict
**Software release candidate: PASS with documented PARTIAL/BLOCKED layers.**
**Live strategy: NOT APPROVED** — Adaptive remains paper-only; V1/V2 rejected.
No merge/deploy/real-money action.
