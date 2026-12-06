# V6 SECURITY AUDIT

Date: 2026-12-06 · internal adversarial review, **not** an external penetration test
Baseline `78543da` · V6 code `35d0937`

## 1. Confirmed defect and correction
### V6-S01 — process-local authentication throttles (High)
**Finding:** login and reset limits lived in module dictionaries. With more
than one web worker, each worker kept its own budget; a restart wiped it.
**Reproduction:** two `DBHandler` instances sharing one SQLite DB were counted
independently by the old in-memory path (the new test asserts a shared count).
**Fix:** `rate_limit_counters` table plus atomic dialect-specific UPSERT
(`INSERT ... ON DUPLICATE KEY UPDATE` / `ON CONFLICT DO UPDATE`). Login checks,
login-failure recording and password-reset requests use the DB when supplied.
Storage failure is fail-closed (lockout / reset refused).
**Evidence:** `tests/test_rate_limit_distributed.py` — 5 passed; full suite
includes login/reset tests.
**Residual:** a database outage blocks authentication entirely (fail-closed);
that is intentional.

## 2. Rechecked controls
| Control | Result | Evidence |
|---|---|---|
| Session fixation/revocation | PASS | version-stamped sessions, revoke tests |
| Password reset binding/throttle | PASS | account-bound token tests |
| Brute force / enumeration | PASS | per-account+IP limits, generic responses |
| Admin privilege escalation | PASS | 401/403 and role boundary tests |
| Cross-account object access | PASS | scoping tests + V5 route smoke |
| CSRF | PASS | Flask-WTF; API probes |
| XSS / CSP | **PARTIAL** | CSP still allows `unsafe-inline` and inline event handlers |
| SQL injection | PASS | SQLAlchemy parameterisation; constant SQL only |
| Open redirect | PASS | `security.safe_next` rejects scheme/netloc/backslash |
| SSRF | PASS | no user-supplied server-side URL fetch surface found |
| API credential encryption | PASS | credential-store tests; key never committed |
| Secret leakage | PASS | diff/secret scans; no `.env`/keys staged |
| Audit log | PASS | account/lifecycle action tests |
| Dependency advisories | PASS | `pip check` clean; pip-audit 0 known |
| Bandit | PASS on severity | 0 HIGH; 43 MEDIUM triaged as constant-SQL/dev-path classes |

## 3. Unresolved security/engineering blockers
1. **CSP `unsafe-inline` residual.** Templates use inline scripts and 32 inline
   event handlers. A nonce-only migration would break the UI; it needs a
   separate script-extraction change with full browser regression. Not claimed
   as fixed.
2. **Unmerged v4 execution-journal fixes.** `recovery/final-acceptance-v4`
   contains `core/execution_settlement.py`, `PositionReservation`,
   `ProtectionIntent` and a trust-manifest backup path. A trial merge caused
   four regressions in existing acceptance contracts (duplicate-payment
   semantics, F03/F05/F13 settlement). They were deliberately **not** merged
   and remain release blockers.
3. **No external penetration test.** Internal probes are not a substitute.
4. **No authenticated exchange test.** All execution tests use emulators or
   synthetic responses.

## 4. Verdict
**Internal security acceptance: PARTIAL.** Authentication, isolation, CSRF,
injection, credential handling and distributed throttling are verified. CSP
hardening and the unmerged v4 execution evidence prevent a full security PASS.
**External security acceptance: BLOCKED** until an independent tester runs.
