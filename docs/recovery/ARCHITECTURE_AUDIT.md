# ARCHITECTURE AUDIT — VIZHI EDGE

Audited tree: `recovery/production-v2` at `2f95934` plus this release’s fixes.
Method: full manual read of the engine, strategies, adapters, DB handler,
dashboard routes and deploy scripts, plus `pyflakes`, `bandit`, the full test
suite and browser rendering.

## 1. Process map

```
              ┌──────────────────────────── main.py (trading engine) ───────────────────────────┐
              │ one loop every 60 s, one Shared market-data fetch, then per-user runtimes       │
              │                                                                                │
  config.yaml │  PairManager ──► universe (platform ranked, Gate-native, owner include list)    │
  .env        │       │                                                                        │
              │       ▼                                                                        │
              │  ExchangeHandler / GateioHandler ──► public OHLCV + private account state     │
              │       │                                                                        │
              │       ▼                                                                        │
              │  SupplyDemand / AdaptiveStrategy / GoldOil ──► signal (zone, stop, target)    │
              │       │                                                                        │
              │       ▼                                                                        │
              │  risk gates: slots, same-side cap, total stop risk, daily loss, losing streak│
              │       │                                                                        │
              │       ▼                                                                        │
              │  run_live()  ──► limit entry + exchange-side SL/TP + reconciliation           │
              │  run_paper() ──► same rules, simulated fills, same fees/caps                  │
              │       │                                                                        │
              │       ▼                                                                        │
              │  DBHandler (SQLAlchemy) ──► trades, signals, bot_state, audit_log, daily stats │
              └────────────────────────────────────────────────────────────────────────────────┘
                        ▲                                              ▲
                        │ same DB                                      │ same age keys
              ┌─────────┴──────────────┐                     ┌─────────┴──────────────────┐
              │ wsgi.py / gunicorn     │                     │ TelegramPoller (thread)    │
              │ dashboard/app.py       │                     │ core/notifier.py           │
              │ Flask + Flask-WTF CSRF │                     │ commands, alerts, linking  │
              │ dashboard/auth.py      │                     └────────────────────────────┘
              │ dashboard/accounts.py  │
              └────────────────────────┘
```

## 2. Module inventory (LOC and responsibility)

| Path | LOC | Responsibility |
|---|---|---|
| `main.py` | 909 | Engine loop, universe, per-user runtime orchestration, strategy dispatch, SAFE-mode latch. |
| `core/supply_demand.py` | 2982 | Supply & Demand V1: zone building, trend filter, entry checks, live bracket lifecycle, paper fill/exit accounting. |
| `core/adaptive_strategy.py` | 853 | Adaptive: regime/liquidity/structure, leader-trend market filter, its own live/paper path. |
| `core/supply_demand_pro.py` | 1417 | Shared base for Adaptive (execution, management). |
| `core/supply_demand_v2.py` | 920 | Retired V2 scorer; registered only to manage rows it already opened. |
| `core/gold_oil.py` | 400 | Gold & Oil 4h Donchian breakout, fixed 3%/6%, paper only. |
| `core/exchange_handler.py` | 1050 | Binance USDT-M via ccxt: sizing, orders, stops, positions, market data, retirement/panic paths. |
| `core/gateio_handler.py` | 1095 | Gate.io USDT perps: contract multipliers, Gate rules, public fallback, trigger orders. |
| `core/exchange_rules.py`, `core/exchange_factory.py`, `core/exchange_credentials.py` | 500 | Precision/notional validation, per-user venue selection, encrypted connection registry. |
| `core/user_runtime.py` | 595 | Per-account runtime, startup/cycle reconciliation, daily-loss and losing-streak holds, balance refresh. |
| `core/pair_manager.py`, `core/market_snapshot.py`, `core/indicators.py` | 900 | Ranked universe, public snapshot publication, TA indicators. |
| `core/strategy_access.py`, `core/quality_gate.py` | 300 | Pro entitlement, shadow-mode signal quality. |
| `core/notifier.py`, `core/alerts.py` | 1386 | Telegram commands, buttons, per-trade cards, owner alerts. |
| `database/db_handler.py` | 1829 | All persistence and reporting SQL, migrations, auth hashing, reset tokens, audit log. |
| `database/models.py` | 265 | User, Subscription, UserSettings, Trade, BotState, Coupon, AuditLog, DailyStats, SignalEvent, ShadowSignal. |
| `dashboard/app.py` | 3193 | Flask app, auth/legal gates, status/trading APIs, admin panel, charts. |
| `dashboard/account_routes.py` | 312 | Registration verification, payment proof, Live requests, admin decisions. |
| `dashboard/accounts.py` | 998 | Account state machine: trial, paid, Live approval, coupons, isolated user CRUD. |
| `dashboard/auth.py` | 227 | Sessions, role/subscription decorators, login throttling. |
| `dashboard/security.py` | 191 | CSP/headers, static allowlist, Cloudflare-aware client IP, safe error text. |
| `deploy/*.sh` | 1200 | Install, update, preflight, health, HTTPS, server-IP, retire-old, systemd/nginx. |
| `tools/*.py` | 4000 | Owner/admin diagnostics, backup, restore, lab, canaries. |
| `tests/` | 61 files | Unit + integration + browser/UI; fake exchanges, SQLite. |

## 3. Trading path (verified against the code)

1. `main.trading_loop` reads `bot_state`, syncs `RuntimeRegistry` from
   `db.list_trading_roster()`, fetches market data once per venue.
2. Per user: `reconcile_startup` → `refresh_balances` → `reconcile_cycle`.
   Reconciliation failures hold **entries only**; positions are still managed.
3. Daily-loss and losing-streak checks clear `can_enter`, never management.
4. The active strategy is resolved through aliases; the strategy is also run
   for any open/pending row it owns, even if it is no longer selected.
5. Live: `run_live` settles closes, adopts/settles resting orders, re-brackets
   any unprotected position, drops dead zones, places new limit entries with
   a database row written **before** the exchange call.
6. Paper: `manage_paper` settles resting paper entries, judges stops/targets
   from closed candles, then `run_paper` scans. Fill-or-cancel and honest
   fill-through are modelled.
7. Every close goes through `db.close_trade`, which updates `DailyStats` for
   real money only, in one transaction with the trade row.

## 4. Contracts and invariants
- **Row before order**: a trade row is written before any exchange call; every
  order carries `entry_client_id(trade_id)` where the venue supports it.
- **Never unprotected**: a stop is verified live before the old one is
  cancelled; if verification is impossible, both stops are kept and SAFE is
  raised; if placement fails, the position is flattened.
- **Paper ≠ real everywhere**: all reporting SQL for real money carries
  `REAL_ONLY` (`is_paper = 0 OR is_paper IS NULL`); paper equity is per
  strategy.
- **Account isolation**: every user-facing query is scoped by `g.user['id']`;
  admins may use `?user_id=` only through `admin_required`.
- **Secrets**: API keys are Fernet-encrypted at rest; `bot_state` stores only a
  SHA-256 fingerprint; error text is redacted; `.env` is 0600.

## 5. Layer verdicts (summary; evidence in the named reports)

| # | Layer | Verdict | Evidence |
|---|---|---|---|
| 1 | UI & UX | PARTIAL | 28 rendered pages, desktop/mobile, no overflow; content loads async; no manual visual pass possible (vision API 403) — DOM checks only. |
| 2 | Backend & API | PASS | 1043 tests pass; route scoping and status APIs covered. |
| 3 | Database & financial integrity | PASS | One-transaction closes, REAL_ONLY, measured R, SQLite/MySQL datetime fix, restore tests. |
| 4 | Auth & account isolation | PASS | Role/subscription decorators, session versioning, cross-user tests. |
| 5 | Hosting & deployment | PARTIAL | Scripts syntax-checked and written; no VPS/SSH in this workspace → live install not exercised. |
| 6 | Background jobs & trading engine | PARTIAL | Reconciliation/restart/risk tests pass; live historical fills unavailable; replay is negative. |
| 7 | CI/CD & testing | PASS | Full suite green, GitHub workflow present, commands documented. |
| 8 | Security & privacy | PASS/PARTIAL | CSRF, headers, encryption, redaction, 0 high bandit, advisory pins bumped; no independent pen test. |
| 9 | Rate limiting & exchange reliability | PASS | 429 pause/retry, login throttling, idempotent orders; tested. |
| 10 | Caching & market-data integrity | PASS | Cached OHLCV, stale-bar protection, canonical sync tests. |
| 11 | Scaling & performance | PARTIAL | No load test; single-worker design and 60 s cycle are documented limits. |
| 12 | Monitoring & logging | PASS | Heartbeat, watchdog, SAFE alerts, error log, structured audit. |
| 13 | Backup, DR & rollback | PARTIAL | Backup/restore tools + tests; no real MariaDB dump/restore here (MariaDB absent). |

## 6. Architecture risks that remain
- The engine is a single process/single loop; a slow venue pass lengthens a
  cycle. The 60 s cadence is a target, not a guarantee.
- In-memory login-throttle counters reset on restart (documented deliberate
  trade-off: no external store).
- The report queries are dialect-aware by hand (`_date_trunc_sql`,
  `_duration_minutes_sql`); new SQL must keep both MariaDB and SQLite working.
- Real-money strategy evidence is incomplete without exchange trade exports.
