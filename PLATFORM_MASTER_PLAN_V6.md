# VIZHI EDGE — PLATFORM MASTER PLAN V6

Date: 2026-12-06 · Branch `recovery/production-v2`
Start point: `78543da` · V6 code checkpoint: `35d0937`

## 1. Objective
Complete the remaining internal engineering work and produce a release-qualified
**paper** platform without pretending that externally blocked live-exchange and
independent-penetration work is done. No production deploy, no real-money order,
no strategy promotion, no live-risk change.

## 2. Baseline recovery
- `78543da` verified; worktree clean except a pre-existing untracked
  `OVERNIGHT_PROGRESS.md` (preserved, not committed).
- Paper-forward process alive on 3 isolated profiles; no forced trades.
- 2 vCPU, 11.9 GB RAM, 37 GB free.
- Final V6 baseline: **1392 passed / 0 skipped / 0 failed / 31 subtests**. The 3 skips were
  the disposable-audit-schema cases, not pass-by-assumption.

## 3. V6 workstreams and status
| Phase | Work | Status |
|---|---|---|
| 1 | Recover/read current plans, evidence, ledger, branch state | DONE |
| 2 | Adversarial audit of money paths, concurrency, recovery | PARTIAL — existing suites + branch review |
| 3 | Distributed rate limiting, security gaps, CSP | Rate limiting DONE; CSP residual unsafe-inline |
| 4 | Exchange isolation / native market qualification | Public metadata+candles DONE; authenticated BLOCKED |
| 5 | Strategy qualification (H8, S&D Unified, Adaptive, AUTO) | Review DONE; H8 not merged/qualified; AUTO shadow |
| 6 | Payment/subscription | Existing idempotency/failure tests pass; real provider BLOCKED |
| 7 | Telegram/email | Tested with fixtures; live delivery BLOCKED |
| 8 | Dashboard/mobile | 26 pages browser-audited; human pixel review pending |
| 9 | Performance/reliability | V5 capacity + V6 re-run; live ceiling unverified |
| 10 | Backup/restore/deploy safety | Staging drill passes; production drill BLOCKED |
| 11 | Observability | `/health` real DB probe; runtime/honest state existing |
| 12 | Full E2E/fault injection | 1392-test suite + launch/account suites |
| 13 | Three-pass final audit | Internal only; independent reviewer pending |

## 4. Critical findings and decisions
1. **Distributed rate limiting was process-local.** Replaced with an atomic
   database counter (`rate_limit_counters`) used by login, failure recording
   and password-reset requests. Storage failure fails closed. 5 tests.
2. **CSP still needs `unsafe-inline`.** The templates contain inline scripts and
   inline event handlers. A nonce-only change would break the dashboard. This
   remains a documented security residual, not a PASS.
3. **`recovery/final-acceptance-v4` contains unmerged execution fixes**
   (`execution_settlement.py`, `PositionReservation`, `ProtectionIntent`,
   `PaymentEntitlement`, trust-manifest backup). A trial merge produced four
   regressions in the existing acceptance contracts (duplicate payment,
   F03/F05/F13 settlement). It was **not** blindly merged. These remain
   release blockers and are listed in `V6_SECURITY_AUDIT.md` / final report.
4. **`research/strategy-v4` is not merged.** H8 Crypto Trend is therefore
   **NOT qualified**. No strategy was promoted.
5. **The 3 skipped audit cases pass** against a disposable MariaDB instance on
   127.0.0.1:43367: 40/40 independent audit cases passed.

## 5. Safety invariants
- No real-money order, production deploy, main merge, strategy promotion,
  risk-default change or destructive production DB operation.
- Paper-forward databases/logs preserved.
- Unverified payment never grants entitlement.
- AUTO stays shadow-only and cannot submit orders.
- External or authenticated requirements stay BLOCKED, never marked PASS.

## 6. Definition of done
Every matrix row has evidence; every feasible defect has a test; full suite is
green with MariaDB; external gaps are named with exact next actions.
