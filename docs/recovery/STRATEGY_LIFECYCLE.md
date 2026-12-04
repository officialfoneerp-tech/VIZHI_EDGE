# STRATEGY LIFECYCLE REGISTRY

Date: 2026-12-04 · persistent in DB `meta.strategy_lifecycle_v1`

## 1. States
`RESEARCH → VALIDATION → PAPER_TEST → REVIEW_REQUIRED → APPROVED_FOR_LIVE`,
plus `SUSPENDED`, `REJECTED`, `LEGACY`.

The registry stores `state`, `version`, `evidence`, `reason`, `updated_at`,
`updated_by` and the last 20 transitions for every strategy.

## 2. Fail-closed rules
- Unreadable/invalid registry → built-in conservative defaults.
- Strategy missing from registry → `PAPER_TEST`, never live.
- **Only `APPROVED_FOR_LIVE` allows new real-money entries.**
- Promotion requires **the platform owner** (not any admin), a non-empty
  reason, `confirm == strategy name`, and **version-bound evidence** whose
  `strategy` and `version` match the registry row and whose gates contain all
  of: `backtest_positive`, `costs_and_funding`, `doubled_costs`,
  `walk_forward`, `holdout`, `forward_record`, `risk_limits`, `security` — each
  exactly `true`.
- Illegal transitions are refused.
- Registry writes use compare-and-set on the raw JSON; a concurrent writer
  gets a retry, never a blind overwrite.
- Blocking entries never closes or strands an existing position: management
  runs before the entry gate and is unaffected. A resting entry is cancelled
  and confirmed gone; a fill that landed first is promoted and protected.

## 3. Current registry
| Strategy | State | Why |
|---|---|---|
| `supply_demand` | **REJECTED** | negative 20-pair and 5,000-bar replay after funding |
| `supply_demand_v2` | **REJECTED** | negative/unstable across halves |
| `adaptive` | **PAPER_TEST** | positive replay, no completed forward record |
| `gold_oil` | **PAPER_TEST** | short perp sample, `paper_only: true` |
| anything unknown | **PAPER_TEST** | ungoverned names never get live money |

## 4. Controls
- `GET /api/strategy_lifecycle` (admin) — registry + legal states.
- `POST /api/strategy_lifecycle` (admin) — `{strategy, state, reason,
  evidence?, confirm?}`; promotion needs `confirm == strategy`.
- Engine reads the registry every cycle before a real entry and records a
  once-per-cycle `[lifecycle]` warning when it blocks.
- The runtime-status API reports `BLOCKED_LIFECYCLE` and the state in its
  blockers, rather than claiming RUNNING.

## 5. Tests
- `tests/test_strategy_lifecycle.py` — persistence, illegal transitions,
  admin/reason/confirm requirements, owner-only authorization, version-bound
  evidence, all mandatory gates, evidence-as-JSON, CAS concurrency, invalid JSON
  fallback, unknown strategy, API permission and engine gate source.
- `tests/test_strategy_suspension.py` — pending cancel, cancel failure keeps
  PENDING, open position still bracketed, no new entries while suspended.
- **11 lifecycle + 4 suspension passed.**

## 6. Limitation
There is no dashboard form for transitions yet; the admin API is the control
surface. The owner's saved strategy and existing positions are preserved.
