# VIZHI EDGE — PLATFORM V5 FINAL REPORT

Date: 2026-12-06 · Branch `recovery/production-v2`
Prior checkpoint: `f5fb718` · V5 implementation commit: `dcc26eb`

## 1. Executive verdict
**Paper platform: READY. Production deployment: HOLD. Live trading: NOT APPROVED.**

The platform is secure and testable for paper customers, but production
deployment, authenticated exchange execution and live-strategy approval remain
blocked by missing external access, missing testnet keys and the owner's
authorization. No real-money order, deployment, merge to `main`, strategy
promotion or risk-default change was made.

## 2. Module acceptance matrix (full matrix: `PLATFORM_ACCEPTANCE_MATRIX.md`)
| Area | Status | Evidence |
|---|---|---|
| Flask app, routes, health | PASS | route smoke (6), `/health` real DB probe |
| Registration/login/logout/session | PASS | accounts, launch, session-revocation tests |
| Password recovery | PASS | reset/throttle/account-binding tests |
| Admin authorization | PASS | 401/403 and admin isolation tests |
| Multi-user isolation | PASS | security-scoping + cross-account API test |
| Credential encryption/isolation | PASS | exchange-credential and secret-scan tests |
| CSRF | PASS | Flask-WTF + API probes |
| XSS/CSP/headers | PARTIAL | headers/CSP tests; inline scripts still allowed |
| SQL injection | PASS | parameterised SQLAlchemy; audit probes |
| Rate limiting | PARTIAL | in-memory login/reset throttles; single-process |
| Audit logging | PASS | account/lifecycle audit tests |
| Plans/activation/expiry | PASS | subscription middleware and billing tests |
| Payments/idempotency/recovery | PARTIAL | simulated/manual verification only |
| Telegram notifications | PARTIAL | notifier/UI tests; no live bot token |
| Paper engine / risk guards | PASS | paper parity, funding, settlement, risk tests |
| Live execution/reconciliation | PARTIAL/BLOCKED | emulator/read-only; no testnet keys |
| Market intelligence | PASS | `core/market_intelligence.py`, 10 tests |
| No-trade diagnostics | PASS | `entry_diagnostics`, 11 tests |
| AUTO router | PASS (shadow) | `AutoRouterShadow.executed=False` invariant |
| Conflict resolution + exposure | PASS | unit tests + engine risk tests |
| Customer dashboard/UI | PARTIAL | 26 browser pages desktop/mobile, 0 layout problems; pixel vision blocked |
| Database/migrations/backup/restore | PASS | MariaDB staging + 11 restore tests |
| Capacity 10–250 accounts | PASS (measured) | 250 accounts, 33.26 s, p95 3.31 s, 0 errors |
| E2E customer journey | PASS (simulated) | 129 launch/account tests |
| External penetration test | BLOCKED | not performed |
| Production deployment / live trading | BLOCKED | no host/keys/owner approval |

## 3. Bugs identified and corrected in V5
1. **Missing public health endpoint** — a load balancer had no real readiness
   probe. Added `/health` with an actual `SELECT 1`; 503 on DB failure; no
   account data or fabricated trading state.
2. **No shared market-intelligence layer** — regime, structure, signal quality,
   strategy degradation, conflict resolution and exposure were scattered or
   absent. Added a read-only module and shadow AUTO router; no live routing.
3. **No read-only degradation report** — added `tools/market_intel_report.py`
   over real closed trades.
4. **Route/auth regression surface** — added a full signed-in GET sweep,
   admin-boundary and cross-account trade-isolation tests; no 500s found.
5. **Visual/UI drift** — regenerated all 26 desktop/mobile screenshots on the
   current code; 0 layout problems.

No financial-settlement code was weakened; all earlier audit fixes remain.

## 4. Security audit
- Full security/API/credential/independent-case suite: **115 passed, 3 skipped,
  0 failed**.
- The 3 skips require a separate disposable MariaDB schema on port 43367
  (`AUDIT_DEFECT_DB_URL`); they are named in `tests/test_independent_audit_cases.py`
  and were not faked.
- `bandit -r core database dashboard main.py tools`: **0 HIGH severity**
  (115 LOW, 43 MEDIUM; established triage).
- `pip check`: clean. `pip-audit`: **0 known vulnerabilities**.
- No secrets found in the V5 diff; `.runtime/`, `.env`, keys and credentials
  were not staged.

## 5. UI and API verification
- Browser audit: **26 pages** at desktop and mobile widths, signed in through
  the real login form; **0 layout problems**.
- Two console 503s on `/mybot` are `/api/ohlc` when the audit fixture has no
  exchange client. The page displays “Candles unavailable”; it is an expected
  no-market-data state, not a fake running indicator.
- API route sweep: every signed-in GET route returns < 500; admin pages are
  403/redirect for normal users; cross-account trade rows do not leak.
- Financial values are rendered from backend payloads; no client-side
  profitability calculations were added.

## 6. Subscription and payment
- Plan, expiry, renewal, access restriction, duplicate-payment prevention,
  idempotent grant and failure recovery are covered by the account/billing
  suites (all passing).
- **Payment verification remains manual/simulated.** No subscription is granted
  from an unverified payment. Real payment-processor sandbox and live SMTP are
  not available here.

## 7. Server capacity (measured)
2 vCPU, 11.9 GB RAM, MariaDB 10.11 staging, 20 pairs, 20 workers:

| Accounts | Wall | p95 cycle | Errors |
|---:|---:|---:|---:|
| 10 | 1.18 s | 1.15 s | 0 |
| 25 | 2.87 s | 2.51 s | 0 |
| 50 | 5.89 s | 2.81 s | 0 |
| 100 | 10.82 s | 2.77 s | 0 |
| 250 | 33.26 s | 3.31 s | 0 |

This is paper-cycle capacity over preloaded candles, not authenticated live
execution. No claim is made above 250 accounts.

## 8. Database and disaster recovery
- MariaDB staging + backup/restore suite: **11 passed**.
- Real `mysqldump`/restore path, integrity gate, truncated-dump refusal,
  row-count verification and restart behavior are test-pinned.
- Production restore drill remains BLOCKED: no production host access.
- Encryption-key escrow is still the owner's responsibility.

## 9. End-to-end customer testing
- Launch/account journey suites: **129 passed** (registration, login, billing,
  exchange selection, paper controls, monitoring, reports, shutdown).
- Invalid inputs, expired subscription, unavailable market data and restart
  paths are covered by the same suites.
- No real payment, SMTP, Telegram token or exchange key was exercised.

## 10. Full regression
```
1383 passed, 3 skipped, 0 failed, 31 subtests passed
```
with MariaDB staging. Skips are the 3 disposable-audit-schema cases described
in §4. Compileall clean; new code pyflakes clean.

## 11. Commit hashes
- Previous checkpoint: `f5fb718`
- V5 implementation + docs: `dcc26eb`
- Final report commit: see `git log -1` after this file.

## 12. Remaining release blockers
1. Owner deployment authorization and VPS/SSH access.
2. Authenticated Binance and Gate.io testnet keys; full order/stop/partial-fill/
   cancellation/reconciliation checks.
3. External penetration test.
4. Production backup/restore drill on an isolated staging host.
5. Live payment-processor sandbox and live SMTP/Telegram delivery.
6. Pixel-level human/vision UI review (vision API cannot read this workspace).
7. Forward paper record with real elapsed trades; currently 0 entries.
8. Independent audit sign-off on the final V5 commit (this report is self-review,
   not an external audit).

## 13. Exact next-session instructions
1. `git fetch && git status -sb`; confirm branch `recovery/production-v2`.
2. Run `PYTHONPATH=.:tests pytest tests -q` and the MariaDB staging restore
   suite with `STAGING_DATABASE_URL`.
3. Provide testnet keys + VPS host to unblock authenticated execution and the
   production restore drill.
4. Commission the external penetration test.
5. Only after those pass, ask the owner for explicit paper→live and deploy
   approval. Do not enable AUTO routing or promote any PAPER_ONLY strategy.
