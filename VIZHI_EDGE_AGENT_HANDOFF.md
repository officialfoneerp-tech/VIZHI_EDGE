# VIZHI EDGE — AGENT HANDOFF

> **Timestamp:** 2026-09-28 17:30 UTC

**IMPORTANT FOR NEXT AGENT:** READ THIS ENTIRE FILE BEFORE TAKING ANY ACTION. THIS IS THE SINGLE SOURCE OF TRUTH. 
DO NOT ASSUME OLD CHAT CONTEXT EXISTS. INSPECT DEPLOYED CODE BEFORE EDITING. NEVER EXPOSE CREDENTIALS. NEVER FORCE LIVE ORDERS FOR TESTING. PRESERVE PAPER/LIVE ISOLATION. PRESERVE HISTORICAL DATA COHORTS.

---

## 1. Project Identity
- **Project Name:** VIZHI EDGE
- **Historical Aliases:** SignalDeck / trading-bot
- **VPS Path:** `/home/ubuntu/trading-bot/`
- **Important Services:** `tradingbot.service`, `signaldeck-web.service`
- **Repository/Remote Information:** Standard Git repository tracking project source.
- **Current Branch:** Maintained on VPS.
- **Deployment Structure:** 
  - `gunicorn` serving Flask application (`dashboard/app.py` via `wsgi.py`)
  - `systemd` daemon managing background trading engine (`main.py`)
  - Python 3.10 virtual environment (`venv/`)
  - MariaDB (`tradingbot.db`)

## 2. Current Objective
The overall goal of the project is to build and maintain a **production crypto trading bot** operating on **Binance Futures**. 
- Focus is on **quality over quantity** of trades.
- Operates on a **dynamic USDT perpetual universe**.
- Maintains strict separation between **paper** and **live** environments.
- Enforces a secure, **safe production live execution** environment.
- The **AI Analyst** operates strictly in a read-only capacity with boundaries, visible only to the admin.

## 3. Current Users / Strategies
Current active user base:
- **User 1 (Admin)** -> `supply_demand` (V1)
- **User 21 (sk)** -> `supply_demand_v2` (V2)
- **User 23 (thasa)** -> `supply_demand_pro` (Pro)

All other historical users have been suspended/archived to preserve historical data intent without executing new trades.

## 4. Trading Architecture
- **PairManager:** Responsible for dynamic market discovery on Binance Futures. It maintains a 500-pair cap, rigorously filtering by minimum volume to establish the trading universe. Shared market data is cached.
- **CCXT Exchange Rules:** Strict compliance with Binance rules (min-notional, price precision, quantity precision, reduceOnly limits).
- **Paper vs. Live Mode:** Paper trades execute synthetically using current ticker prices. Live trades hit the Binance API. The two must never cross-contaminate.
- **Signal Generation:** Evaluated iteratively over the filtered universe. 
- **signal_events Table:** Telemetry logging. Signals proceed from `DETECTED` to either `ACCEPTED` or `REJECTED`. 
- **Trade Lifecycle:** `PENDING` -> `OPEN` -> `CLOSED` / `CANCELLED`.
- **Reconciliation:** The `reconcile_startup()` routine maps DB state to Exchange state to catch desynchronization.
- **SAFE_MODE:** A fail-safe state (e.g., `ORPHAN_POSITION`) triggered during reconciliation. Halts the user's bot. Requires explicit clearance (via DB or Telegram `/resume`).
- **Telegram Notifications:** Dispatched via `core/notifier.py` for significant events (entries, exits, errors, daily summaries).
- **AI Analyst Boundaries:** The AI parses data and provides market context on the dashboard. It cannot generate signals, change parameters, or execute trades.

## 5. Major Historical Bugs and Fixes
1. **Duplicate `check_entry()` Live Bug**
   - *Symptom:* Live signals failed to execute because the codebase evaluated entry criteria twice, failing the second time due to missing transient DataFrame rows.
   - *Fix:* Removed the duplicate loop in `run_live()` (`core/supply_demand.py`).
2. **`_last_bar` Interaction**
   - *Symptom:* `_last_bar` cache caused identical candles to be suppressed or improperly evaluated.
   - *Fix:* Aligned candle time-hashing logic.
3. **source_candle_time `249` Bug**
   - *Symptom:* Signals recorded the DataFrame index (`249`) instead of the true Unix timestamp.
   - *Fix:* Switched telemetry logging to extract `candle.name` (timestamp).
4. **Paper Look-Ahead / stopped_on_entry_bar**
   - *Symptom:* Paper trades instantly hit Stop Loss because they evaluated the same candle that triggered the entry.
   - *Fix:* Enforced a strict bar index progression.
5. **REST OHLCV Rate-Limit & Caching**
   - *Symptom:* Binance 429 IP bans.
   - *Fix:* Implemented sleep logic, request batching, and intelligent OHLCV caching.
6. **Live Signal Telemetry Gap**
   - *Symptom:* Accepted live signals were not logged to the `signal_events` table, preventing analysis.
   - *Fix:* Inserted `db.log_signal_event` inside the `executable_candidates` loop in `run_live()`.
7. **Dashboard API Connect/Disconnect 500 Bug**
   - *Symptom:* Clicking Connect/Disconnect Exchange yielded an HTTP 500.
   - *Root Cause:* Call to a nonexistent `_invalidate_exchange_cache()` function.
   - *Fix:* Deleted the manual invalidation calls in `dashboard/app.py`. The native cache pool handles invalidation cleanly.
8. **dry_run Synthetic-Live DB Pollution**
   - *Symptom:* `dry_run=True` + `paper_mode=False` caused mock trade IDs (`{'id': 'dryrun'}`) to be written to the live trades table, instantly failing reconciliation on the next cycle, and continuously polluting the DB with fake `CANCELLED` live trades.
   - *Fix:* Added an early-exit guard in `run_live()` (V3.3.6).
9. **SAFE_MODE Stale ORPHAN_POSITION**
   - *Symptom:* Bot refused to trade even after Binance positions were cleared.
   - *Root Cause:* `reconcile_startup()` intentionally persists `SAFE_MODE` and does not auto-recover.
   - *Fix:* Manually updated DB `health_status` to `'READY'`.

## 6. Current Production Safety Architecture
- **dry_run:** A global configuration flag (`config.yaml`). When `True`, completely skips live candidate execution. Bypasses all live API order placements.
- **User 1 paper_mode:** User-level flag. Currently `False` (intended for live trading).
- **bot_enabled:** User-level DB flag. If `False`, the bot daemon completely unloads the user's `RuntimeRegistry` and ignores them.
- **SAFE_MODE:** Triggered on severe faults (API desync, manual UI intervention). Stops trading. Must be cleared manually.
- **Orphan-position detection:** Compares live Binance positions against the DB's `OPEN` trades. If Binance has an unknown position, triggers `SAFE_MODE (ORPHAN_POSITION)`.
- **reduceOnly exits:** All exit limit/market orders enforce the `reduceOnly=True` flag to prevent accidental reverse positions.
- **Duplicate order protection:** In-memory tracking and DB queries prevent opening multiple trades on the same symbol.
- **Max-open protection:** Caps concurrent trades to prevent overexposure.
- **Exchange Precision:** Strict truncation logic aligns order sizes and prices with Binance `stepSize` and `tickSize`.
- *Note:* Safety mechanisms like SAFE_MODE are automatic, but *recovering* from SAFE_MODE requires operator action.

## 7. Database / Data Model
Important tables:
- **users:** Identity, roles, billing.
- **user_settings:** API keys (encrypted), strategy selection, paper mode flags, bot enablement, health status.
- **trades:** Core ledger. Tracks `user_id`, `symbol`, `status`, `entry_price`, `exit_price`, `pnl`, `is_paper`.
- **signal_events:** Quality gate telemetry. Logs every `DETECTED`, `ACCEPTED`, or `REJECTED` signal.
- **shadow_signals:** Advanced quality analysis shadow table.

**Signal Event Lifecycle:**
`DETECTED` -> Quality Gate Evaluation -> `ACCEPTED` (proceeds to trade) or `REJECTED` (logs reason).

**Deduplication Key:**
A signal is uniquely identified by: `user_id + symbol + strategy + side + source_candle_time`.

**Cohort 220–239:**
`signal_events` IDs 220–239 represent a critical historical validation cohort. **They must not be deleted.** The cohort contains exactly 20 resolved signals.

## 8. Historical 20-Signal Shadow Cohort
*(Immutable Record - Do Not Alter)*
- ID 220 | WIF/USDT | ACCEPTED | trade_id: 11 | CLOSED
- ID 221 | NEIRO/USDT | REJECTED
- ID 222 | TURBO/USDT | REJECTED
- ID 223 | LPT/USDT | REJECTED
- ID 224 | FIDA/USDT | REJECTED
- ID 225 | PEPE/USDT | ACCEPTED | trade_id: 12 | CLOSED
- ID 226 | LPT/USDT | REJECTED
- ID 227 | POL/USDT | REJECTED
- ID 228 | SUI/USDT | REJECTED
- ID 229 | OMNI/USDT | REJECTED
- ID 230 | TIA/USDT | REJECTED
- ID 231 | CKB/USDT | REJECTED
- ID 232 | AAVE/USDT | REJECTED
- ID 233 | CKB/USDT | REJECTED
- ID 234 | 1000PEPE/USDT | ACCEPTED | trade_id: 13 | CLOSED
- ID 235 | ORDI/USDT | REJECTED
- ID 236 | BNB/USDT | REJECTED
- ID 237 | BOME/USDT | REJECTED
- ID 238 | WIF/USDT | ACCEPTED | trade_id: 14 | CLOSED
- ID 239 | FLOKI/USDT | ACCEPTED | trade_id: 15 | CLOSED

## 9. Synthetic Test Data Cleanup History
The database experienced synthetic pollution when `dry_run=True` clashed with `paper_mode=False`. 
- **First Cleanup:** Wiped older testing artifacts.
- **Second Cleanup:** Identified a continuous loop generating fake `is_paper=0` `CANCELLED` trades with ID `{'id': 'dryrun'}`.
- **Backup Path:** Data backed up to `/home/ubuntu/trading-bot/backups/live_backup_before_cleanup.json` prior to execution.
- **Execution:** Used exact SQL predicates (`is_paper=0 AND entry_order_id='dryrun'`) inside a strict transaction.
- **Deleted Counts:** Exactly 218 trades, 218 signal events, and 194 shadow signals were removed.
- **Verification:** Post-cleanup queries confirmed exactly 0 synthetic leakage.
- **Prevention:** The V3.3.6 DRY_RUN guard now cleanly intercepts `run_live()` when `dry_run=True`, preventing future DB pollution.

## 10. Latest Verified System State
*(Timestamp: 2026-09-28 17:30 UTC)*
- **User 1 API:** DISCONNECTED (Credentials wiped)
- **User 1 bot_enabled:** FALSE
- **User 1 paper_mode:** FALSE
- **dry_run:** TRUE
- **Binance positions:** 0
- **Binance open orders:** 0
- **Synthetic Leakage:** 0
- **Users 21 & 23:** PAPER
- **State:** DORMANT & SAFE

*Do NOT call the system live-ready yet. Do not connect the API until explicit live-readiness approval.*

## 11. Dashboard API Fix
- **Endpoints:** `/api/connect_exchange`, `/api/disconnect_exchange`
- **Bug:** Successful database mutations (wiping keys) were followed by a call to an undefined function `_invalidate_exchange_cache()`. Because the DB operation was not atomic, it committed, but the endpoint returned HTTP 500, causing a silent frontend failure.
- **Fix:** Redundant invalidation calls were deleted. Native caching logic (`_user_exchange`) natively invalidates stale hashes automatically.
- **Testing:** Integration tested with a mock Flask `wire()` application context using mock credentials (`MOCK_API_KEY_123`).
- **Result:** Connect correctly returns HTTP 400 (Binance rejection for mock keys). Disconnect correctly returns HTTP 200 `{'success': True}`.

## 12. Live Readiness Status
**CURRENT STATUS:** NOT YET APPROVED FOR LIVE API CONNECTION.

**Reason:** 
User 1 credentials intentionally remain disconnected. A final read-only production readiness audit is still the primary gate.

**IMPORTANT OPERATOR RULE:** 
"The Binance API must NOT be connected until the project owner explicitly says LIVE READY."

## 13. Next Required Steps
1. Final read-only production readiness audit.
2. Review PASS/WARN/FAIL result.
3. Explicitly declare LIVE READY **only** if all required checks pass.
4. Connect User 1 Binance API through dashboard.
5. Verify account/API state.
6. Enable User 1 bot.
7. Final pre-live preflight.
8. Set `dry_run=False`.
9. Restart tradingbot.
10. Observe first genuine live cycles.
11. Perform live forensic smoke audit.

**NO FORCED TEST TRADE. NO MANUAL ORDER. NO STRATEGY/RISK CHANGE DURING ENABLEMENT.**

## 14. Exact Files That Matter
| File Path | Importance |
| :--- | :--- |
| `config.yaml` | Global configurations, including the critical `dry_run` flag. |
| `main.py` | Daemon entry point. |
| `core/supply_demand.py` | Core signal generation logic, quality gate, and the V3.3.6 DRY_RUN guard (`run_live()`). |
| `core/exchange_handler.py` | CCXT wrapper; handles safe API communication and precision truncation. |
| `core/user_runtime.py` | Manages state, reconciliation (`reconcile_startup()`), and SAFE_MODE orchestration. |
| `core/notifier.py` | Telegram alerts formatting and dispatch. |
| `database/db_handler.py` | ORM queries, DB mutations, and user_settings management. |
| `dashboard/app.py` | Flask application, endpoints, and frontend exchange caching logic. |
| `dashboard/auth.py` | Session and authentication management. |
| `dashboard/templates/mybot.html` | Frontend UI for bot management and API key lifecycle. |

## 15. Important Audit / Report Files
These artifacts reside in the AI Agent's workspace/brain directory but reflect crucial VPS operations:
- `prod_readiness_audit.md`: Verifies double-call logic, signal telemetry, and execution safety.
- `guard_and_cleanup_report.md`: Documents the V3.3.6 DRY_RUN guard implementation and exact synthetic cleanup transaction.
- `safe_mode_audit.md`: Traces `ORPHAN_POSITION` logic and proves `reconcile_startup` requires manual clearance.
- `disablement_investigation.md`: Proves the dashboard 500 error wiped keys and halted the bot cleanly.
- `dashboard_api_fix_report.md`: Verifies the 500 bug was resolved using mock endpoints.

## 16. Operational Commands
*(For read-only inspection and verification)*
- **Check Bot Status:** `systemctl status tradingbot.service`
- **Check Dashboard Status:** `systemctl status signaldeck-web.service`
- **View Bot Logs:** `journalctl -u tradingbot -n 100 --no-pager`
- **View Dashboard Logs:** `journalctl -u signaldeck-web -n 100 --no-pager`
- **Verify Safe State:** `venv/bin/python verify_protect.py`
- **Check DB Synthetic Leakage:** `venv/bin/python identify_post_cleanup_mocks.py`
- **Check Git Status:** `git status && git log -5 --oneline`

## 17. Security Findings
- **EXPOSED PASSWORD WARNING:** A database password was previously exposed in plaintext within a shell command history. 
- **Recommendation:** Perform immediate credential rotation for the database.
- **Rules:** 
  - Avoid inline `-p<PASSWORD>` MySQL commands. 
  - Never print `.env` to output. 
  - Never place credentials in handoff documentation.

*(Credentials: `<REDACTED>`. See `/home/ubuntu/trading-bot/.env` and `config.yaml` for active secure variables).*

## 18. UI / Product Redesign Context
The planned **VIZHI EDGE V2** UI direction entails:
- Dark-first desktop trading terminal aesthetic with a mobile app-like feel.
- Strict adherence to real data only (no fake numbers; use `—` or "Waiting for data" when unavailable).
- Admin-only AI analyst zone. The AI holds zero execution authority.
- Tech Stack: Flask/Jinja2, Tailwind CSS 3.4.x, vanilla JS, Chart.js 4.4.1, TradingView Lightweight Charts, Material Symbols, Inter / Space Grotesk / JetBrains Mono fonts.
- Figma MCP integration has been discussed; design discovery is completed.

## 19. AI Analyst Rules
- The AI acts strictly as an **analyst**.
- It possesses **NO** trade approval or rejection authority.
- It cannot change risk thresholds or configuration parameters.
- It cannot alter core code or restart services.
- It cannot execute orders.
- It operates with admin-only visibility.

## 20. Agent Operating Rules
1. **READ THIS FILE FIRST.**
2. Do not assume old chat context exists.
3. Inspect current deployed code before editing.
4. Prefer read-only audits before mutations.
5. Never expose credentials.
6. Never force live orders for testing.
7. Preserve historical cohorts (220-239).
8. Preserve paper/live isolation.
9. Before destructive DB operations: backup + exact predicate + count verification + transaction + post-verification.
10. Before live execution: explicit owner approval is strictly required.
11. Do not declare the system "LIVE READY" until required audits actually pass.

## 21. Current Pending Work (OPEN ITEMS)
- Final read-only live readiness audit.
- Credential rotation/security cleanup for the previously exposed DB password.
- Eventual User 1 API reconnect (ONLY after explicit LIVE READY approval).
- Eventual controlled live enablement.
- First natural live-cycle forensic verification.
- UI redesign implementation.

## 22. Decision Log
- **Migration to 3-Strategy Architecture:** Segregated strategies to individual users to isolate risk per account.
- **Quality Gate Pipeline:** Inserted to filter noisy signals using RVOL and structural checks.
- **Paper vs. Live Absolute Segregation:** Enforced via DB constraints and memory states to prevent cross-contamination.
- **V3.3.6 DRY_RUN Guard:** Guard rail installed inside `run_live()` to immediately intercept execution without DB pollution when `config.yaml` is set to test mode.

## 23. Handoff Summary
**CURRENT STATE:**
- Clean database
- No synthetic leakage
- No Binance positions
- No open orders
- User 1 API disconnected
- User 1 disabled
- `dry_run=True`
- Safe / Dormant
- **NOT LIVE READY YET**

**NEXT AGENT:**
Read this file completely before taking any action.
