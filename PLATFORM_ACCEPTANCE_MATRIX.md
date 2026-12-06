# VIZHI EDGE — PLATFORM ACCEPTANCE MATRIX V5

Date: 2026-12-06 · Baseline `f5fb718` + V5 work
Legend: **PASS** demonstrated; **PARTIAL** implemented but evidence/scope
limited; **FAIL** reproducible defect; **NOT_STARTED** no implementation;
**BLOCKED** cannot be proven without external access.

| # | Module / requirement | Status | Evidence | Remaining gap |
|---:|---|---|---|---|
| 1 | Flask app boot and route map | PASS | `tests/test_dashboard.py`, `test_shell.py`, app factory tests | none |
| 2 | Registration + login + logout | PASS | `test_accounts_integration.py`, `test_launch_day*` | email delivery depends on SMTP/Telegram config |
| 3 | Session fixation/revocation | PASS | `test_security_scoping.py`, `auth.py` version stamp | none |
| 4 | Password recovery | PASS | reset routes + rate-limit tests | live SMTP/Telegram delivery not exercised |
| 5 | Admin authorization | PASS | admin 401/403 API tests | none |
| 6 | Multi-user isolation | PASS | `test_security_scoping.py`, provenance tests | none |
| 7 | API credential encryption | PASS | `test_exchange_credentials.py`, config-secret scan | key custody remains owner's |
| 8 | CSRF protection | PASS | Flask-WTF CSRF, API probes | none |
| 9 | XSS / CSP / headers | PARTIAL | `dashboard/security.py`, UI tests | CSP allows `unsafe-inline`; nonce migration open |
| 10 | SQL injection resistance | PASS | SQLAlchemy parameterised queries + audit tests | constant SQL fragments only |
| 11 | Rate limiting | PARTIAL | login/reset in-memory throttles | process-local; multi-worker needs Redis |
| 12 | Secret leakage | PASS | `test_config_secrets.py`, commit scans | none found |
| 13 | Audit logging | PASS | account audit tests, lifecycle audit | retention policy not enforced |
| 14 | Plan configuration | PASS | `accounts.payment_options`, plans tests | none |
| 15 | Payment verification / idempotent grant | PARTIAL | `test_payment_idempotency.py`, payment tests | simulated/manual verification only |
| 16 | Duplicate payment prevention | PASS | idempotency tests | none |
| 17 | Renewal / expiry / access restriction | PASS | subscription middleware tests | none |
| 18 | Payment failure recovery | PASS | F16 retry test | none |
| 19 | Customer payment history | PASS | billing routes/tests | none |
| 20 | Trade open/close notifications | PARTIAL | `test_telegram_ui.py`, notifier tests | no live Telegram bot token exercised |
| 21 | Daily/health/risk notifications | PARTIAL | `notifier.maybe_send_daily_reports`, tests | no live delivery log from production |
| 22 | Duplicate notification prevention | PASS | notification ledger tests | none |
| 23 | Cross-account notification leakage | PASS | user-scoped notifier tests | none |
| 24 | Trading engine paper path | PASS | 1367+ suite, paper parity tests | forward record still 0 trades |
| 25 | Live execution / protection / reconciliation | PARTIAL | emulator + real client read-only tests | authenticated testnet keys absent |
| 26 | Risk guards and exposure | PASS | `test_risk_guards.py`, `test_paper_risk.py` | live venue verification blocked |
| 27 | Exchange minimums / small accounts | PASS | `MIN_ORDER_AUDIT.md`, `test_order_constraints.py` | $10 Binance partial by venue reality |
| 28 | Market regime / trend / volatility / liquidity / structure | PASS | `core/market_intelligence.py`, `tests/test_market_intelligence.py` (10 tests) | read-only; routing is shadow-only by design |
| 29 | Signal quality evaluation | PASS | `score_signal`, tests | shadow scoring, not a live gate |
| 30 | Strategy performance monitoring / degradation | PASS | `strategy_performance`, `tools/market_intel_report.py`, tests | requires closed-trade history |
| 31 | No-trade diagnostics | PASS | `core/entry_diagnostics.py`, `tools/no_trade_diagnostics.py`, 11 tests | none |
| 32 | AUTO strategy router | PASS (shadow) | `AutoRouterShadow`, tests; `executed=False` invariant | live routing intentionally NOT implemented |
| 33 | Conflicting signal resolution | PASS | `resolve_conflicts`, tests | engine integration remains manual |
| 34 | Shared portfolio exposure | PASS | `PortfolioExposure`, tests + engine risk tests | engine keeps authoritative risk limits |
| 35 | Responsive/mobile-first UI | PARTIAL | `test_ui_layout.py`; browser audit 26 pages desktop+mobile, 0 layout problems | 2 expected 503 console errors when candles unavailable; pixel vision review blocked |
| 36 | Bot running/stopped/blocked/unhealthy states | PASS | `test_runtime_status.py`, V07 enabled-vs-alive tests | none |
| 37 | Binance/Gate connection management | PASS | `test_exchange_venue_isolation.py`, venue binding | authenticated connect blocked |
| 38 | Strategy selection/config, manual preserved | PASS | strategy access/UI tests | none |
| 39 | Paper vs live separation | PASS | `test_paper_book_isolation.py`, provenance | none |
| 40 | Positions/history/P&L/fees/funding | PASS | financial invariants + paper funding tests | live exchange fee statements blocked |
| 41 | Entry and rejection explanations | PASS | entry diagnostics, reasons module, tests | none |
| 42 | Emergency stop / close-all / recovery | PASS | control tests, safe-mode tests | live emergency path emulator-only |
| 43 | Database schema and migrations | PASS | MariaDB staging tests, schema parity | none |
| 44 | Backup / restore / restart recovery | PASS | `test_backup_db.py`, `test_restore_db.py`, restore drill docs | production drill blocked (no host) |
| 45 | Rollback procedure | PARTIAL | release docs/tools | not exercised on production host |
| 46 | E2E customer journey | PASS (simulated) | 129 launch/account integration tests | live payment/SMTP/Telegram not exercised |
| 47 | Capacity 10–250 accounts | PASS (measured) | `docs/recovery/PLATFORM_CAPACITY_V5.md`; 250 accounts 33.3 s, p95 3.31 s, 0 errors | not measured above 250; live API ceiling unverified |
| 48 | External penetration test | BLOCKED | none | requires external tester |
| 49 | Deployment to production | BLOCKED | no VPS access / owner authorization | owner decision |
| 50 | Live trading readiness | BLOCKED | no authenticated testnet keys; no approved strategy | owner + independent audit |
