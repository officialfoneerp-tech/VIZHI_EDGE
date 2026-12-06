# VIZHI EDGE — FINAL PRODUCTION READINESS

Date: 2026-12-06 · Branch `recovery/production-v2`
Start checkpoint: `cee480e` · Final implementation: `11e84df`
Final documentation commit: see `git log -1`.

## 1. Completed work
1. **Distributed rate limiting** — login, failure recording and password-reset
   requests now use atomic database counters, not process memory. Storage
   failure fails closed.
2. **MariaDB parity defect fixed** — the counter's reserved `key` column broke
   real MariaDB; corrected and pinned by a staging test.
3. **Disposable audit schema** — the 3 previously skipped independent audit
   cases now run and pass: **40/40** cases.
4. **Exchange public qualification** — Binance/Gate native symbols, precision,
   contract size, minimums and 1h candles were obtained independently. All
   sampled pairs have different candle hashes per venue.
5. **Capacity re-measured** — 100 accounts 11.93 s; 250 accounts **28.18 s**,
   p95 2.82 s, **0** scan/write errors.
6. **Adaptive no-trade root cause obtained from the running paper book** —
   per-profile stage counters now publish; both Adaptive books show
   `no_setup=8` per cycle: `SIGNAL_STARVATION`, not an execution gate.
7. **Exact execution evidence module** — `core/execution_settlement.py`
   normalizes assigned fills, rejects missing identity/side/time/fee,
   reconciles open/close quantity, applies actual fees and funding, and
   refuses incomplete settlement. Six regression tests added.
8. **Backup/restore/MariaDB** — 11 staging/restore tests pass.
9. **Security scans** — bandit 0 HIGH; `pip check` clean; pip-audit 0 known
   vulnerabilities.
10. **CSP hardening** — per-response nonce is injected into every inline
    `<script>` and `script-src` no longer allows `unsafe-inline`. Inline
    `on*` attributes are confined to `script-src-attr` because the frozen
    templates still use them.
11. **Backup/restore drill** — staging dump (18 tables, 838 users, 824 trades)
    restored into a disposable MariaDB target and verified by manifest
    fingerprints.
12. **Public exchange qualification refreshed** — Binance/Gate BTC/ETH/SOL
    metadata and 300 1h candles; 0 errors; authenticated orders remain
    external.
13. **Full regression** — see §4.

## 2. V4 execution integration — accepted
`recovery/final-acceptance-v4` is now integrated. All 67 initial regression
failures were resolved without weakening or deleting a test:

- Execution evidence is normalized and required for assigned fills.
- Entry/exit VWAP, actual fees and signed funding now drive live settlement.
- A missing fee or an unverified scheduled funding posting leaves the row
  OPEN and `UNSETTLED` instead of guessing a P&L.
- Protective-order identity is journaled before the target is sent; a journal
  failure requests `PROTECTION_UNVERIFIED` safe mode and is adopted by its
  persisted id next cycle instead of placing a duplicate.
- Bracket cleanup is queued, retried, and treats an already-consumed trigger
  as gone only after the venue confirms it.
- Native-account position reservations are atomic across users; the MariaDB
  concurrency test passes on a disposable server.
- Payment confirmation recovers after a process interruption without granting
  a second period, while a repeated ordinary confirmation is still refused.
- Backup manifests tolerate synthetic/partial dumps and restore verification
  remains the completeness gate.

Side-by-side compatibility kept the frozen contracts intact: the original
bracket, Gate lifecycle, incident-lag and independent-audit suites all pass.

## 3. Strategy qualification — final
| Strategy | Status | Evidence |
|---|---|---|
| Supply & Demand V1/V2 | **REJECTED / PAPER_ONLY** | negative expectancy after costs; no variant positive both halves |
| S&D Unified | **REJECTED** | Binance −0.355R/PF 0.345; Gate −0.317R/PF 0.409 |
| Adaptive / Adaptive Pro | **PAPER_ONLY** | Binance production −16.94%/DD 17.33%; fold 1 negative; venue-unstable |
| H8 Crypto Trend | **REJECTED** | DEV PF 1.111 / VALIDATION PF 1.170 vs pre-registered ≥1.5 |
| Gold & Oil | **PAPER_ONLY** | positive both venues, n=19–31; funding/slippage not modeled for 2 |
| VIZHI AUTO | **SHADOW ONLY** | `executed=False` invariant |
| Any live strategy | **NONE APPROVED** | no approved-for-live lifecycle entry |

Adaptive paper-forward: 49 cycles, 0 trades, `no_setup=16`,
`bar_already_judged=376`. This is genuine signal starvation; no threshold was
changed and no trade was forced.

Full detail: `docs/recovery/STRATEGY_QUALIFICATION_FINAL.md`.

## 3a. Confirmed launch scope
- Binance Futures **Demo** qualification only; Gate.io authenticated work and
  live activation deferred.
- Existing payment system preserved.
- Admin receives Telegram + admin-only email for payment requests, payment
  decisions and LIVE access requests. Customer email verification is optional.
- Secure account recovery retained.
- Demo credentials live only in `~/.config/vizhi-edge/binance-demo.env`
  (mode 600) and use `https://demo-fapi.binance.com`; production credentials
  are never read by the demo tools.
- **Authenticated Demo execution: PASS (41/41 checks).** Through the real
  `ExchangeHandler`: LONG and SHORT entry; SL and TP placement, visibility and
  **actual market trigger with exact venue child-order identity, closing fill
  quantity, exit VWAP, fees and venue realized PNL**; partial close;
  cancellation; flatten; position reconciliation; open-position crash
  recovery; duplicate client-id refusal while resting; client-id recovery and
  restart recovery. All test positions/orders were cleaned up.
- **Process termination/restart: PASS.** A child process opened a real Demo
  position and persisted the trade row, then was killed with SIGKILL. A fresh
  process recovered the open position and both protective orders from the
  database and exchange, closed it and reconciled the database row to CLOSED
  with fees/PnL. Evidence: `docs/recovery/binance_demo_restart.log`.
- **Exchange-to-database reconciliation: PASS.** The real `run_live` reconciler
  booked the closing fills, scoped them to the trade's entry time and wrote
  CLOSED/PnL/fees into SQLite. A timestamp-filter defect that could mix prior
  fills into a new close was fixed and regression-tested.
- **Funding settlement across a timestamp: NOT VERIFIED.** The funding-history
  endpoint is readable and returns 0 events during short holds. The Demo
  position did not span a funding instant. `tools/binance_demo_funding_probe.py`
  is ready to run across the next 00/08/16 UTC settlement; it is a blocker, not
  a PASS.
- **Demo defects fixed:** futures symbol selection preferred spot over the
  settled perpetual; order lookup/cancel/client-id recovery used the spot
  symbol; Binance SL used the obsolete `stopLossPrice`/algo form; closing-fill
  reconciliation could include fills from before the trade. Now the engine uses
  `BTC/USDT:USDT`, `STOP_MARKET` + `stopPrice`, the mapped symbol for every
  fetch/cancel and entry-time-scoped closing fills.

## 4. Final verification
```
STAGING_DATABASE_URL=... AUDIT_DEFECT_DB_URL=... pytest tests -q
```
Final full run with MariaDB staging, the disposable audit schema and the
disposable native-account schema: **1418 passed / 0 skipped / 0 failed /
31 subtests** in 198.54 s. The 1392-test baseline is fully preserved and
extended by 26 tests. No assertion was weakened or removed.

Reconciliation is asserted against the venue, not assumed: the Demo restart
probe now requires the database row to equal the actual fills
(`DB_EQUALS_VENUE`). Two defects that booked the stop price as the exit — a
spot-symbol fill query and a missing `since` window — are fixed and pinned by
regression tests; see `docs/recovery/RECONCILIATION_FIX.md`.

## 4a. Persistent staging deployment (current VPS)
- HTTPS: https://staging-edge.140-245-240-222.sslip.io/login
- Admin: `staging@vizhi.me`; password only in
  `/home/ubuntu/edge-staging/ADMIN_LOGIN.txt` (mode 600).
- Isolated SQLite DB `/home/ubuntu/edge-staging/data/staging.db` (mode 600).
- `vizhi-staging-web.service` (gunicorn :8500) and
  `vizhi-staging-paper.service` are enabled and running.
- `/health` = 200, admin login works, `/api/status` reports `paper_mode=true`.
- CSP/HSTS/nosniff/X-Frame-Options present; public `.env`/DB probes return 404.
- SQLite backup/restore matched users/trades.
- Funding probe timer scheduled for the next settlement; not yet verified.
- Telegram, SMTP and Gate.io remain disabled on staging.
- **Mobile frontend integration fixed:** runtime status now loads before and
  independently of chart initialization; strategy cards show lifecycle
  qualification labels (REJECTED / PAPER ONLY — TESTING) instead of
  "PAPER OR REAL"; runtime shows real heartbeat, blockers, market filter,
  risk state and eligibility.
- **Production multi-user engine on staging:** the research runner is
  disabled. `vizhi-staging-engine.service` runs `main.py` with an isolated
  staged config (`dry_run: true`, `use_testnet: true`) against the dashboard's
  SQLite database. It builds each runtime from that customer's own strategy,
  paper mode, risk %, max-open, daily-loss and start/stop settings.
- **Settings consumed:** cust1 changed risk from 1.0→1.6, max-open 2 and
  strategy supply_demand→gold_oil through the UI; the next cycle published
  `entry_risk:2` with 1.6/2 and ran gold_oil. Cust2 independently runs 3.0/4.
  Admin runs adaptive at 2.0/3.
- **Per-account scans:** each runtime publishes `last_scan:<uid>` with its
  strategy and 500-market scan; no hardcoded user 1 or shared risk values.
- **Multi-account mobile audit:** admin, cust1 and cust2 logged in separately
  on a 390×844 browser with 0 JS errors; runtime cards show their own
  qualification, risk and scan state. Screenshots:
  `docs/recovery/screenshots/staging-mobile/{admin,cust1,cust2}-mybot.png`.
- **Same database verified:** dashboard and engine both use
  `/home/ubuntu/edge-staging/data/staging.db`; heartbeat and risk state are
  visible immediately in `/api/runtime_status`.
- **Mobile Playwright audit:** 390×844 viewport, actual login, seven pages
  (`/`, `/mybot`, `/billing`, `/reports`, `/admin`, `/settings`, `/lab`), all
  200, **0 console errors, 0 page errors, 0 failed API responses**. Screenshots:
  `docs/recovery/screenshots/staging-mobile/`.
- Evidence: `docs/recovery/STAGING_DEPLOYMENT.md`.

## 5. Remaining blockers / deferred scope
1. **Gate.io authenticated execution** — deferred by owner; Binance Demo is complete.
2. **External penetration test** — independent tester required.
3. **Production deploy/restore drill** — staging host and owner approval.
4. **Live payment processor/SMTP/Telegram delivery** — deferred by owner; admin notification code paths are implemented.
5. **Human pixel UI review** — screenshot evidence exists; vision review blocked.
6. **Live funding settlement** — funding history is readable, but the Demo holds have not yet crossed a funding timestamp. A holder was opened at 08:58Z for the 16:00Z settlement; the result is pending and is NOT marked PASS. Replay/paper funding accounting and unit tests pass.
7. **Forward paper trade record** — 0 trades at the last check; Adaptive reports
   signal starvation honestly, not forced.

## 6. Owner actions required
1. Provide a staging host for the production deploy/restore drill.
2. Commission the external penetration test.
3. If live notifications are wanted later, provide payment/SMTP/Telegram
   sandbox credentials (currently deferred).
4. Explicitly approve or reject production deployment and live trading.

## 7. Verdicts
| Verdict | Result |
|---|---|
| SOFTWARE QUALITY | **PASS for paper/internal scope** |
| PAPER PLATFORM | **PASS** |
| STRATEGY PROFITABILITY | **NOT PROVEN**; no strategy promoted |
| AUTHENTICATED EXCHANGE EXECUTION | **PASS — Binance Futures Demo (funding-across-timestamp NOT VERIFIED); Gate.io deferred** |
| SECURITY ACCEPTANCE | **PARTIAL** — inline `on*` attribute residual; external pen test absent |
| RECONCILIATION | **PASS** — DB row equals venue fills on a killed/restarted Demo position |
| PRODUCTION DEPLOYMENT | **HOLD** |
| LIVE TRADING | **NOT APPROVED** |

## 8. Exact next-session instructions
1. `git fetch && git status -sb`; confirm `recovery/production-v2` and the
   latest pushed commit.
2. Re-run the full suite with MariaDB staging and both disposable schemas.
3. Supply the staging host and external-test authorization.
4. Only after external gates pass, ask for paper→live/deploy approval.
