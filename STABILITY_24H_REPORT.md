# VIZHI EDGE — 24-hour stability and paper trading review

Generated `2026-12-08T05:53:46.935642+00:00` (read-only audit). Deployed commit `318ea4d2f3c984b4983581ae8ceaeaf192b9acc7`; monitoring began `2026-12-07T06:32:58Z`.

> The requested 24-hour window has **not fully completed** at audit time. Actual covered window: **23.28 h** (96 samples, last 2026-12-08T05:50:03.007073+00:00). No evidence is extrapolated to fill the gap.

## 1. Monitoring coverage

| Metric | Value |
|---|---|
| Duration | 23.28 h of 24 h |
| Samples | 96 (expected 94 at 15 min) |
| Successful | 39 |
| Failed | 57 |
| Alerts | 57 |
| Missing intervals (>22.5 min) | 0 |
| Critical distribution | {'dashboard': 1, 'fees': 56} |
| Latest sample ok | False |

Failure chronology: one dashboard-check failure at start (HTTP-only verifier URL), then from `2026-12-07T16:03:50.273775+00:00` onward every sample failed on `fees`. No monitoring interval was lost.

## 2. Service availability and recovery

| Service | State | Up since (UTC) | Restarts | RSS MB | Peak MB | CPU s |
|---|---|---|---|---|---|---|
| vizhi-staging-engine | active | Mon 2026-12-07 06:20:39 UTC | 0 | 317.8 | 331.5 | 12360.0 |
| vizhi-staging-web | active | Mon 2026-12-07 06:20:39 UTC | 0 | 122.2 | 170.5 | 31.6 |
| vizhi-c2-paper | active | Sun 2026-12-06 15:26:58 UTC | 0 | 111.8 | 116.9 | 1168.4 |

No crash, OOM kill or restart occurred. C2 has been up since 2026-12-06 15:26:58 and was never interrupted. Four normal runtime start/recovery lines appear in the log (account runtime rebuilds), and `NRestarts=0` for all three services.

## 3–4. Trading performance, initial vs 5 h vs current

| Book | Snapshot | Equity | Open | Closed | Win % | Realised | Unrealised | Fees | Funding | Profit factor | Max DD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Adaptive (user 1) | initial 06:28 | 998.9681 | 0 | 1 | 0.0 | -1.0319 | n/a | 0.0319 | 0.0 | n/a | 1.0319 |
| Adaptive (user 1) | 5 h 11:40 | 998.9681 | 0 | 1 | 0.0 | -1.0319 | n/a | 0.0319 | 0.0 | n/a | 1.0319 |
| Adaptive (user 1) | current 06:00 | 1001.4926 | 1 | 2 | 50.0 | 1.4926 | n/a for closed; +0.057 est. on WIF | 0.0806 | 0 | 2.446 | 1.0319 |
| Gold/Oil (2 accts) | initial 06:28 | 1000.0 | 0 | 0 | n/a | 0.0 | n/a | 0.0 | 0.0 | n/a | 0.0 |
| Gold/Oil (2 accts) | 5 h 11:40 | 1000.0 | 0 | 0 | n/a | 0.0 | n/a | 0.0 | 0.0 | n/a | 0.0 |
| Gold/Oil (2 accts) | current 06:00 | 1000.0 | 0 | 0 | n/a | 0.0 | n/a | 0.0 | 0.0 | n/a | 0.0 |
| C2 trend_pullback | initial 06:28 | 999.3109 | 5 | 0 | n/a | 0 | -0.7044 | n/a (0 closed) | 0.015340812874 cash drift | n/a | 0.299% |
| C2 trend_pullback | 5 h 11:40 | 995.6138 | 5 | 0 | n/a | 0 | -4.378 | n/a (0 closed) | n/a (not recorded at 5 h) cash drift | n/a | 0.668% |
| C2 trend_pullback | current 06:00 | 1007.2818 | 5 | 0 | n/a | 0 | 7.2949 | n/a (0 closed) | -0.0131 cash drift | n/a | 0.668% |

Supply & Demand: **no staging account selects it**, so no book exists at any snapshot (marked N/A, not zero).

Adaptive now has two closed trades: +2.5245 (AVAX) and −1.0319 (币安人生); profit factor 2.446, win rate 50.0 %, realised +1.4926 net of 0.0806 fees, max realised drawdown 1.0319. One WIF short is open (fees not yet recorded); public ticker mark 0.1241 vs entry 0.1243 implies about +0.057.

C2: equity 1007.2818, cash 999.9868799999327, five shorts open, zero closed, unrealised +7.2949, cash drift -0.0131 (funding/fees), historical max drawdown 0.6679479035460876 %; health `ok`, cycles 495.

## 5. Evaluations, signals and rejection evidence

- Adaptive: 500/500 markets evaluated per cycle; 3 accepted signal events (2026-12-06, AVAX 2026-12-07 16:01, WIF 2026-12-07 16:01), **0 recorded signal rejections**.
- Gold/Oil: 1 evaluated per closed 4 h bar, 14 judgements; all say “no breakout”: {"no breakout, trend DOWN: needs close < 3638.57": 10, "no breakout, trend DOWN: needs close < 3640.4": 2, "no breakout, trend DOWN: needs close < 3668.26": 2}
- Account-level entry diagnostics: {"entry_diag:1:adaptive": {"days": {"2026-12-06": {"account_cannot_enter": 2}}, "last": {"at": "2026-12-06T09:19:27+00:00", "reason": "account_cannot_enter"}, "total": 2}, "entry_diag:2:supply_demand": {"days": {"2026-12-06": {"account_cannot_enter": 2}}, "last": {"at": "2026-12-06T09:39:15+00:00", "reason": "account_cannot_enter"}, "total": 2}, "entry_diag:3:gold_oil": {"days": {"2026-12-06": {"account_cannot_enter": 1}}, "last": {"at": "2026-12-06T09:19:27+00:00", "reason": "account_cannot_enter"}, "total": 1}, "entry_diag:4:adaptive": {"days": {"2026-12-07": {"pro_required": 1}}, "last": {"at": "2026-12-07T06:23:07+00:00", "reason": "pro_required"}, "total": 1}}
- No strategy has a hidden failure: adaptive is finding and taking setups; gold/oil price is above its breakdown trigger; S&D is simply not selected on staging.

## 6. CL/USDT BadSymbol errors

**2828** `CL/USDT` BadSymbol errors since deployment (2026-12-07 06:21:35 → 2026-12-08 05:54:02); all 2828 ERROR lines in the window are this one issue. Other signals: 0 tracebacks, 0 timeouts, 0 network failures, 4 recovery/runtime-start events.

**Root cause:** `core/exchange_handler.fetch_ohlcv()` catches every exception, logs `Error fetching OHLCV …`, and returns `None`. `core/gold_oil.py::candles()` expects the exception so it can call `MarketValidation.note_error()`, which is what would mark the symbol unsupported. Because `None` is returned normally, `note_error` never runs and the guard never learns; the same unsupported symbol is requested every cycle. The market-scan guard in `main.py` is unaffected (hence `unsupported: 0` in its stats).

**Proposed permanent fix (not applied, read-only):** make `fetch_ohlcv` raise a typed `UnsupportedSymbol`/re-raise after logging (or pass its `MarketValidation` instance into `gold_oil`), and log a known-unsupported symbol once at INFO instead of every cycle. Regression: a stub venue raising `BadSymbol` must produce exactly one INFO line and zero further requests per cycle.

## 7. Monitor audit — why PASS despite repeated API errors

1. `staging_verify.errors_since_start` sets `ok = (tracebacks == 0)`; `BadSymbol`/ERROR counts are collected but never affect `ok` or `critical`. With zero tracebacks, every sample is “ok” while 2 828 API errors occur.
2. The sample window search uses a literal start timestamp; if the log does not contain that exact second, it silently falls back to the last 100–300 kB, so error counts can understate (observed: 0 in one manual run).
3. `staging_verify.fees` counts `fees IS NULL` for **all** paper trades, including OPEN ones. The WIF trade opened at 16:01 with fees still unrecorded, so every sample since 16:03 flagged `fees` — a false positive, not a data-integrity failure. This is the only reason samples show FAIL and is why `latest_ok` is false.
4. Consequence: the monitor is noisy about the wrong signal (open-trade fees) and blind to the real recurring API error; 39/96 samples report ok while 2 828 CL errors occur.

## 8. Isolation, heartbeat, dashboard, scanning

- Heartbeat False s; per-account status documents fresh: [[1, 38.9], [2, 38.9], [3, 38.9]].
- Paper-only: {"accounts": 4, "live_mode_accounts": [], "stored_api_keys": [], "ok": true}.
- Market validation: {"checks": 706500, "unsupported": 0, "temporary": 0, "indeterminate": 0, "skipped_requests": 0}.
- Dashboard authenticated: {"ok": true, "status": "running", "paper_mode": true, "runtime_state": "PAPER_RUNNING", "heartbeat_present": true, "all_paper_in_db": true, "matches_db": true}.
- Account isolation: {"ok": true, "users_with_open": [1]}; funding books: {"books": {"1/adaptive": {"rows": 0, "coverage": "complete", "ok": true, "missing": 0, "unexpected": 0}}, "ok": true}.

## 9. Resources

Load 1/5/15: **3.31 / 2.81 / 3.76** on 2 vCPU. Memory: 11.9 GB total, 6.1 GB used, 5.8 GB available. Swap: 10.2 GB total, 3.2 GB used. Disk: 98 GB total, 77 GB used (79 %).

| Service | RSS MB | Systemd peak MB | Monitor peak MB | CPU s |
|---|---|---|---|---|
| vizhi-staging-engine | 317.8 | 331.5 | 362.3 | 12360.0 |
| vizhi-staging-web | 122.2 | 170.5 | 22.8 | 31.6 |
| vizhi-c2-paper | 111.8 | 116.9 | 134.9 | 1168.4 |

Monitor-sampled peak disk: 78.4 %. CPU seconds are cumulative since each service start.

## 10. Paper-only confirmation

4/4 staging accounts paper, 0 stored API keys, 0 live trades, 0 live execution events, 0 real-money orders. C2 is a paper simulation (`/home/ubuntu/c2-paper`). Audit actions contain only logins/settings; no live order path was used.

## Acceptance verdicts

| Criterion | Verdict | Evidence |
|---|---|---|
| 24 h monitoring window complete | **PARTIAL** | 23.28 h collected; window not finished at audit time. |
| Sample cadence complete | **PASS** | 96 samples, 0 gaps > 22.5 min (94 expected). |
| Services up, no crashes/restarts | **PASS** | All active; NRestarts=0; C2 never restarted. |
| Strategy performance measured | **PARTIAL** | C2 has 0 closed trades and no per-trade fees; open WIF fees unrecorded. |
| Trade generation explained with evidence | **PARTIAL** | Gold/Oil logged; adaptive per-pair rejections not persisted. |
| CL/USDT errors counted and root-caused | **PASS** | 2 828 errors, exact code path identified. |
| No recurring API errors | **FAIL** | 2 828 BadSymbol errors since deployment. |
| Monitor alerting correctness | **FAIL** | Fees false positives; API errors never fail a sample. |
| Heartbeat / isolation / dashboard / scanning | **PASS** | Fresh docs, isolated books, authenticated API, 706 500 checks. |
| Resource headroom | **PARTIAL** | Disk 79 %, swap 3.2 GB used; no configured thresholds. |
| Paper-only guarantee | **PASS** | 0 live trades, keys or execution events. |

**Overall: PARTIAL.**

## Remaining defects

| ID | Severity | Defect |
|---|---|---|
| S24-1 | High | CL/USDT fetched every cycle because `fetch_ohlcv` swallows BadSymbol; 2 828 errors. |
| S24-2 | High | Monitor treats API errors as non-failing (only tracebacks fail a sample). |
| S24-3 | Medium | Monitor flags unrecorded fees on OPEN trades as critical (56 false alerts). |
| S24-4 | Medium | Monitor log-window fallback can undercount errors. |
| S24-5 | Low | Staging has no Supply & Demand account, so S&D has no forward evidence. |
| S24-6 | Low | C2 per-trade fees/funding not separately exposed; only cash drift available. |
| S24-7 | Low | Adaptive per-pair rejection reasons are not persisted. |

## Recommended next actions (not executed)

1. Fix S24-1 at the source: raise/re-raise unsupported-symbol errors in `fetch_ohlcv` and log once; verify zero CL requests after the first learned rejection.
2. Harden the monitor: fail on new `BadSymbol`/ERROR rate, exclude OPEN trades from the fees check, and index the log window by parsed timestamps rather than a literal string.
3. Re-run the remaining ~35 min of monitoring after fixes; do not claim 24 h until complete.
4. Add a Supply & Demand staging account if S&D forward evidence is required.
5. Persist per-pair rejection reasons so “no trade” is explainable without logs.
6. Track C2 fees/funding separately so profit factor and net P&L are exact.

