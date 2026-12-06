# VIZHI EDGE — V6 ACCEPTANCE MATRIX

Date: 2026-12-06 · Baseline `78543da` · V6 checkpoint `35d0937`
PASS = demonstrated; PARTIAL = implemented with named limit; BLOCKED = external.

| # | Requirement | Status | Evidence | Remaining |
|---:|---|---|---|---|
| 1 | Branch/workspace recovery | PASS | `git status`, `git log`, process/resource audit | none |
| 2 | Full regression | PASS | **1392 passed / 0 skipped / 0 failed / 31 subtests** | none |
| 3 | Independent audit cases | PASS | 40/40 with disposable MariaDB :43367 | environment-specific schema |
| 4 | Distributed login/reset rate limit | PASS | `rate_limit_counters` atomic UPSERT; 5 tests; fail-closed | DB outage also breaks auth |
| 5 | Session fixation/revocation | PASS | version-stamped sessions; existing tests | none |
| 6 | Brute force / account enumeration | PASS | login/reset throttle tests | distributed counters now shared |
| 7 | Password reset security | PASS | token/account binding + throttles | live delivery not tested |
| 8 | Admin authorization | PASS | 401/403 and page boundary tests | none |
| 9 | Cross-account isolation | PASS | security scope + API route tests | none |
| 10 | CSRF | PASS | Flask-WTF, probes | none |
| 11 | XSS / CSP | PARTIAL | headers/CSP tests | `unsafe-inline` + inline handlers remain |
| 12 | SQL injection | PASS | parameterised SQL, audit probes | none |
| 13 | SSRF / open redirect | PASS | no user-controlled server fetch; `safe_next` tests | none found |
| 14 | Credential encryption/isolation | PASS | credential tests + secret scan | key escrow owner-owned |
| 15 | Audit logging | PASS | account/lifecycle audit tests | retention not enforced |
| 16 | Dependency vulnerabilities | PASS | `pip check` clean; pip-audit 0 known | re-scan at deploy |
| 17 | Exchange native symbol metadata | PASS | `exchange_qualification_v6.json` | 3 pairs sampled |
| 18 | Independent exchange candles | PASS | Binance/Gate hashes differ for all 3 pairs | no full 20-pair run |
| 19 | Precision/contract/min-notional | PASS | qualification JSON + order-constraint tests | authenticated order check blocked |
| 20 | Exchange switching / provenance | PASS | venue-isolation/binding tests | testnet blocked |
| 21 | Credentialless paper mode | PASS | paper venue isolation tests; running paper runner | none |
| 22 | Authenticated execution qualification | BLOCKED | no testnet keys | owner must supply authorized keys |
| 23 | Partial fills/VWAP/recovery | PARTIAL | existing tests; v4 execution-journal branch not merged | integrate v4 under preserved assertions |
| 24 | H8 Crypto Trend | BLOCKED | `research/strategy-v4` not merged | separate qualification required |
| 25 | S&D Unified | REJECTED | rejection evidence in research docs | not promoted |
| 26 | Adaptive no-trade diagnostics | PASS | entry diagnostics + 11 tests | still 0 forward trades |
| 27 | VIZHI AUTO | PASS (shadow) | `AutoRouterShadow`, `executed=False` | live routing intentionally absent |
| 28 | Payment idempotency/duplicate | PASS | payment idempotency tests | real provider blocked |
| 29 | Subscription expiry/renewal | PASS | billing/middleware tests | none |
| 30 | Payment failure recovery | PASS | retry tests | none |
| 31 | Telegram/email notifications | PARTIAL | notifier/UI tests | live token/SMTP absent |
| 32 | Cross-account notifications | PASS | user-scoped notifier tests | none |
| 33 | Dashboard desktop/mobile | PARTIAL | 26 browser pages, 0 layout problems | human pixel review pending |
| 34 | Bot states/health | PASS | runtime status + V07 tests + `/health` | none |
| 35 | Financial values from backend | PASS | route/API tests; no client P&L fabrication | none |
| 36 | Emergency stop/close-all | PASS | control/safe-mode tests | live path emulator-only |
| 37 | Backup/restore | PASS | 11 restore/MariaDB tests | production drill blocked |
| 38 | Schema/migration | PASS | MariaDB staging tests | v4 migration unmerged |
| 39 | Restart/open-position recovery | PARTIAL | existing restart tests | v4 reservation recovery unmerged |
| 40 | Deployment/rollback runbook | PASS (documented) | `V6_DEPLOYMENT_RUNBOOK.md` | not executed on host |
| 41 | Observability/readiness | PASS | `/health` DB probe; runtime heartbeat/status | no external uptime monitor |
| 42 | Capacity 250 accounts | PASS (measured) | V5/V6 33 s at 250; 0 errors | live API ceiling unverified |
| 43 | E2E customer journey | PASS (simulated) | 129 launch/account tests | real payment/SMTP blocked |
| 44 | Fault injection | PARTIAL | DB/network/restart/timeouts covered in tests | exchange ambiguous-response live blocked |
| 45 | External penetration test | BLOCKED | not performed | independent tester required |
| 46 | Production deployment | BLOCKED | no owner authorization/host | owner decision |
| 47 | Live trading | BLOCKED | no approved strategy/testnet proof | owner + independent sign-off |
