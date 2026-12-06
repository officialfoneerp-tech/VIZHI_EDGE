# VIZHI EDGE — PLATFORM MASTER PLAN V5

Date: 2026-12-06 · Branch `recovery/production-v2` · baseline checkpoint `f5fb718`
Status: implementation + audit in progress; no deployment, no live trading

## 1. Scope
This plan covers the whole platform, not only strategy research: web
application, authentication, account and payment lifecycle, exchange
connectivity, trading engine integration, notifications, customer dashboard,
database/disaster recovery, and measured server capacity. Trading strategy
selection remains manual; every unvalidated strategy stays PAPER_ONLY.

## 2. Current architecture map
| Layer | Main modules | Responsibility |
|---|---|---|
| Web entry | `wsgi.py`, `dashboard/app.py`, `gunicorn.conf.py` | Flask application, routes, sessions, CSRF |
| Auth/accounts | `dashboard/auth.py`, `dashboard/accounts.py`, `dashboard/account_routes.py` | login, roles, subscription gates, payments, audit |
| Security | `dashboard/security.py`, `core/exchange_credentials.py` | headers, CSP, public errors, credential encryption |
| Trading engine | `main.py`, `core/user_runtime.py` | per-account runtime, cycles, reconciliation |
| Execution | `core/exchange_handler.py`, `core/gateio_handler.py`, `core/exchange_factory.py` | Binance/Gate adapters, order/protection paths |
| Risk | `core/paper_risk.py`, `core/risk_profiles.py`, `core/order_constraints.py` | slots, exposure, drawdown, venue minimums |
| Strategies | `core/supply_demand*.py`, `core/adaptive_strategy.py`, `core/gold_oil.py` | frozen strategy families |
| Intelligence | `core/market_intelligence.py`, `core/entry_diagnostics.py`, `core/quality_gate.py`, `core/market_snapshot.py` | regime/structure/quality, no-trade reasons, shadow AUTO |
| Data/DR | `database/`, `tools/backup_db.py`, `tools/restore_db.py` | schema, migrations, backup/restore |
| Notifications | `core/notifier.py`, `dashboard/mailer.py` | Telegram/email delivery |
| Ops tools | `tools/load_test.py`, `tools/restore_db.py`, `tools/no_trade_diagnostics.py`, `tools/market_intel_report.py` | measured evidence |

## 3. Workstreams
### Phase 1 — Full platform audit
- Read architecture, V3 research, independent audit, work ledger and current code.
- Produce this plan and `PLATFORM_ACCEPTANCE_MATRIX.md`.
- Classify each module PASS / PARTIAL / FAIL / NOT_STARTED with a reproducible
  command or artifact; never mark a live-trading requirement PASS without
  authenticated exchange evidence.

### Phase 2 — Trading intelligence
Required: exchange-native regime, trend/volatility/liquidity/structure,
signal quality, performance monitoring, degradation detection, no-trade
diagnostics, shadow AUTO router, conflict resolution, shared exposure.
Implemented in `core/market_intelligence.py`; no-trade diagnostics already
exists in `core/entry_diagnostics.py`. AUTO is **shadow only**. Manual strategy
selection remains authoritative; no strategy baseline changed.

### Phase 3 — Customer dashboard
Audit every page and action, verify that every financial number comes from the
backend, that paper/live are visibly separated, and that stopped/blocked/
unhealthy states are truthful. Use Flask test client + browser screenshots
where available. Vision pixel review remains blocked by the vision API.

### Phase 4 — Accounts and security
Verify registration, login, recovery, permissions, credential encryption,
multi-user isolation, admin auth, CSRF/XSS/SQLi defences, rate limits, secret
handling, headers, audit logs. Include negative tests for cross-account access.

### Phase 5 — Subscription and payment
Verify plans, activation/expiry, duplicate-payment prevention, idempotent
grants, renewal, admin approval, failure recovery and customer history. Only
simulated payment flows; never activate from an unverified payment.

### Phase 6 — Telegram and notifications
Verify entry/exit/SL/TP, daily reports, health and connection errors, risk and
subscription notices, duplicate suppression, retries and delivery logs.
Cross-account leakage is a critical failure.

### Phase 7 — Performance and scalability
Measure real cycle latency, concurrent accounts, DB connections, query cost,
memory/CPU, rate limits, cache, background jobs and disk/log growth at 10–250
synthetic customers. Only state measured capacity.

### Phase 8 — Database and disaster recovery
Verify schema integrity, safe migrations, financial consistency, backup
automation/integrity, full restore, restart recovery, rollback and pending/open
position recovery. Use disposable MariaDB schemas only.

### Phase 9 — End-to-end customer journey
Automate registration → login → subscription → exchange selection → API
connection → strategy → paper start → monitoring → reporting → shutdown, plus
invalid input, network failure, expired subscription and restart cases.

### Phase 10 — Repeated audit and fix
For every defect: audit → reproduce → root cause → fix → regression test →
re-audit → document → commit/push. Preserve existing acceptance assertions.
Self-review is not an independent external audit.

## 4. Safety invariants
- No real-money order. No production deployment. No merge to `main`.
- No strategy promotion; frozen baselines unchanged; no live risk-default change.
- No destructive operation against a production database.
- Secrets and customer data never printed or committed.
- Unverified payment never grants entitlement.
- AUTO router is shadow-only; it cannot place orders.
- Live-trading readiness stays BLOCKED until independent findings and testnet
  requirements are closed.

## 5. Definition of done for V5
1. Every matrix row has evidence (test, artifact or measured command).
2. All newly found defects have a regression test.
3. Full suite green with MariaDB staging; skips named and justified.
4. Load, backup/restore and E2E reports exist and are honest.
5. `PLATFORM_V5_FINAL_REPORT.md` contains the verdict and exact next-session
   instructions.
