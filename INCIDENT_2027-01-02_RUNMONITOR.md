# Incident Report — VIZHI EDGE RunMonitor CRITICAL alerts (2027-01-02)

Status: **CLOSED — 60-minute continuous-health verification PASSED (GO for continued paper observation; NO-GO for live promotion)**
Scope: direct VPS investigation; paper trading only; no strategy/risk edits; no live orders; no alert suppression.
Evidence directory: `research/external_tech/evidence/incidents/2027-01-02-runmonitor/`

## 1. Executive summary

At **15:10–15:15 UTC** the 2-core VPS ran out of usable memory and swap while
co-tenant workloads (Gradle/Flutter/TypeScript builds, Docker apps, and leaked
orphaned `vite preview` servers) consumed nearly all 12 GiB RAM and all 10 GiB
swap. Systemd/D-Bus, journald, DNS/network and SQLite I/O stalled. That caused:

* `systemctl is-active` to exceed its 10 s timeout inside the autonomous
  paper-monitor runner (`error:TimeoutExpired`);
* the runner to misread that timeout as a dead service and queue restarts,
  which later killed/restarted healthy `vizhi-staging-web` and
  `vizhi-c2-paper`;
* transient `NetworkError` / `database is locked` errors that marked
  `c2_original`, `c2_short` and `vol_funding` degraded for ~1–2 minutes;
* one stability-monitor sample (1693, 15:14:55 UTC) to fail five checks:
  `funding_observability`, `dashboard`, `errors_since_start`, `services`,
  `checks_not_asserted`.

No trading strategy rule, risk parameter, config, or paper history was changed.
All four paper books and the staging engine resumed healthy; no duplicate paper
orders, orphan positions, lost bars or reconciliation discrepancies were found.
A 65.5-minute continuous-health window (samples 1696–1700) passed after
remediation; see section 8.
The host memory leak was reduced by terminating only 35 orphaned (PPID=1)
`vite preview` processes (3.46 GiB RSS+swap), and code fixes prevent a systemd
timeout from triggering a restart or hanging a monitor sample.

## 2. Host conditions and OOM evidence

Observed at start of investigation (15:24 UTC, before remediation):

| Resource | Observation |
|---|---|
| CPU / load | 2 vCPU; 1-min load **19.69** (5-min 65.11, 15-min 70.39); `sar -q` at 15:13 showed 1-min load **214.66** and **207 blocked** tasks; iowait ~20% |
| RAM | 11,925 MiB total, 8,918 MiB used, **3,007 MiB available**; later 1.2 GiB available |
| Swap | **10,239 / 10,240 MiB used (100%)** |
| Disk | `/` 87 GiB / 98 GiB used (**89%**, 12 GiB free); agent-storage 88.8% used |
| PSI | memory some avg300 32.2%, full avg300 15.7% at 15:27; CPU some avg10 ~94–99% |
| OOM kills | postgres-wrappers at 10:31, 10:34, 14:01, 14:41; Android `d.process.acore` at 15:15 (global OOM, `oom_score_adj=975`) |
| systemd / D-Bus | `systemctl[844952]: Failed to retrieve unit state: Connection timed out` (15:10:42); `systemd-journald: Watchdog timeout (limit 3min)` and journald killed/restarted (15:13:13–15:15:09); cloudflared DNS/QUIC timeouts 15:13–15:14; rclone-onedrive-health start timeouts |
| SQLite / network | `upsert_funding_coverage failed: database is locked` at 15:09:40 and 15:11:42; XAU/USDT OHLCV `NetworkError` at 15:12:36; funding evidence `exceeded its time budget` at 15:11:45 |

Memory accounting showed the VIZHI services themselves were small (~1.1–1.2 GiB
total). Largest consumers were co-tenant workloads: Gradle daemon ~2.2 GiB,
35 orphaned `fone-hardening` `vite preview` servers (666.8 MiB RSS + 2,791.2 MiB
swap), active Flutter/TypeScript/Vitest builds, OSRM (~2.1 GiB swap), Skyvern
and Docker Supabase stacks, and multiple opencode sessions.

## 3. Exact root cause of `TimeoutExpired`

The exact exception came from the autonomous runner's service probe:

`components/autonomous/tools/vizhi_autonomous_runner.py::_unit_active_state()`

```python
subprocess.run(['systemctl', 'is-active', unit],
               capture_output=True, text=True, timeout=10)
```

Under the host stall, `systemctl`/D-Bus did not answer within **10 seconds**,
raising `subprocess.TimeoutExpired`, which the runner recorded as
`error:TimeoutExpired`. The runner's recovery path treated any non-`active`
string — including this unverified error — as a service failure and ran
`sudo -n systemctl restart <unit>` (45 s timeout). Those restart commands also
timed out, but systemd processed them later:

* `vizhi-staging-web`: stop requested 15:13:13, stop-sigterm timed out,
  SIGKILLed, new gunicorn listening 15:15:13 (~2 min interruption);
* `vizhi-c2-paper`: restarted at 15:14:45/15:15:04 (state/cycles preserved;
  resumed at cycle 7692 after 7690 before the stall);
* `vizhi-staging-engine`: restart attempted/timed out but the original process
  (PID 2474450, started 2026-12-31 06:24:36 UTC) never stopped and remained
  healthy throughout.

The stability monitor's `systemctl`/`ps` probes had no timeout at all, so the
same host stall delayed its 15:14:55 sample by ~19 minutes (`gap_s=1141.6`) and
contributed to the heartbeat-failure window.

## 4. Affected services and degraded health

| Service / book | Effect | Downtime / state |
|---|---|---|
| `vizhi-staging-web` | Runner-triggered restart, SIGKILL after stop timeout | ~2 min (15:13:13–15:15:13); active now |
| `vizhi-c2-paper` (`c2_original`) | Runner observed `health='degraded'` at 15:15:04; unit restarted | ~1–2 min; state/cycles preserved; active/ok now |
| `vizhi-c2-short-paper` (`c2_short`) | `health='degraded'` at 15:14:45: `XRP/USDT:USDT: funding NetworkError; DOGE/USDT:USDT: funding NetworkError` | Recovered 15:15:02, cycles 5209→5210; ok now |
| `vizhi-vol-fund-paper` (`vol_funding`) | `health='degraded'` at 15:14:01: `DOGE/USDT:USDT: fetch NetworkError; LTC/USDT:USDT: fetch NetworkError` | Recovered 15:15:10, cycles 4886→4887; ok now |
| `vizhi-c2-ft-paper` (`c2_ft`) | Remained `ok`; cycle stretched to 87 s | No restart; ok now |
| `vizhi-staging-engine` | Slow cycles (up to 335 s), `database is locked` and XAU `NetworkError` logged | Process never stopped; catching up normally |
| `vizhi-stability-monitor` | Sample 1693 failed 5 checks; heartbeat delayed | Restarted at 15:34:08 to deploy fix; expected `monitor_restart` sample 1695 |

## 5. Monitor heartbeat failures — causes and resolution

Sample 1693 (`2027-01-02T15:14:55Z`) critical list:
`['funding_observability', 'dashboard', 'errors_since_start', 'services', 'checks_not_asserted']`

| Check | Cause | Current status |
|---|---|---|
| `funding_observability` | `2/gold_oil` `XAU/USDT` row `unresolved`: `FundingEvidenceError: binance-usdm evidence call exceeded its time budget` (checked 15:11:45) | DB row updated `complete` at 15:27:39; 17/17 coverage rows are `complete` (13) or `no_settlement` (4); check passes |
| `dashboard` | `vizhi-staging-web` down/restarting during the 15:14:55 sample | Dashboard active, login/API check passes (`post_staging_verify.json`: ok=true) |
| `errors_since_start` | 3 `[ERROR]` lines in sliding window: `database is locked` ×2 (15:09:40, 15:11:42) and XAU OHLCV `NetworkError` (15:12:36) | 0 errors since 15:12:36; 15:20–15:38 window `errors=0`, log readable/complete; check passes |
| `services` | `vizhi-staging-web` and `vizhi-c2-paper` false during the runner-triggered restart; staging-engine true | All 8 services active; check passes |
| `checks_not_asserted` | Derived from `dashboard.ok` false and `funding_evidence.ok` true | `checks_asserted=true` now |

Sample 1694 (15:24:45) reported only `service_restart` (expected detection of the
15:14 restarts). Sample 1695 (15:34:29) reported only `monitor_restart` because
the monitor was deliberately restarted at 15:34:08 to load the bounded-probe
fix; this alert was **not suppressed**. Next sample 1696 is expected `ok=true`;
continuous-health verification is tracked below.

## 6. Code fixes (committed and pushed)

1. **Root repo branch `fix/incident-runmonitor-timeout`, commit `958acda`**
   * `tools/staging_verify.py`: `svc()` uses 10 s timeout and catches
     `SubprocessError/OSError` (fail closed, no hang); read-only SQLite
     connect timeout explicit.
   * `tools/stability_monitor.py`: bounded 10 s timeouts for `systemctl`/`ps`
     probes; probe failures return explicit error fields instead of raising or
     hanging; `merge_service_identities()` preserves last known identity on
     probe error; `restart_findings()` ignores errored identities so a D-Bus
     timeout cannot fabricate a `service_restart`.
   * `tests/test_runmonitor_timeout_resilience.py` (7 regression tests).
2. **Autonomous component worktree branch `research/v23-autonomous`, commit `70ac183`**
   * `tools/vizhi_autonomous_runner.py`: `_unit_active_state` returns
     `error:TimeoutExpired` explicitly; new `_confirmed_service_failure()` and
     `_probe_unit_state()`; automatic restart is only permitted for confirmed
     `inactive`/`failed` states (never `active`, `unknown`, or `error:*`).
     Unverifiable probes emit a `skipped` recovery event and alert without
     restarting. `_attempt_service_recovery` refuses unverified states.
   * `tests/test_paper_observation.py`: 3 regression tests (timeout never
     restarts, direct recovery guard, transient reprobe).
3. **Host resource remediation**: terminated only 35 orphaned (`PPID=1`)
   `fone-hardening` `vite preview` processes after preserving PIDs/ports/RSS/swap
   in evidence. Freed 666.8 MiB RSS + 2,791.2 MiB swap (swap free went from
   0.14 MiB to ~2.8 GiB). No VIZHI process, source file, database, active build
   or unrelated service was stopped.

Tests executed:

* Root: `test_stability_report.py`, `test_stability_defects.py`,
  `test_v16_monitor_identity.py`, `test_v20_monitor_heartbeat_zero.py`,
  `test_runmonitor_timeout_resilience.py`, `test_v16_2_missing_evidence.py`,
  `test_v14_operations.py` — **90 passed** (plus earlier targeted run 28 passed).
* Component: `tests/test_paper_observation.py` — **9 passed**.
* Post-fix `tools/staging_verify.py --since '2027-01-02 15:20:00'`:
  **ok=true, critical=[], checks_asserted=true**, errors 0.

## 7. Verification of exchange, data, database and paper execution

* **Exchange connectivity** (15:35 UTC): Binance USD-M mainnet `time`, `klines`,
  `premiumIndex`, `fundingRate` all HTTP 200 (~0.2–0.9 s); testnet
  `XAUUSDT` 4h klines HTTP 200. Latest closed 4h bar is 08:00–11:59:59 UTC
  (close age ~3.59 h, expected before 16:00 UTC close). BTC latest settled
  funding rate available (`1798876800002`).
* **Candle freshness / missed bars**: all pairs without open positions have
  `last_bar = 2027-01-02 08:00 UTC`; all open positions have processed the
  same latest closed 4h bar
  (`open_position_bar_lag_ms = 0`). `processed` keys are unique. Only recent
  `missed` event is `vol_funding` INJ at 2027-01-02 00:03:02 for `max_open`
  (strategy cap, before the incident; not an incident loss).
* **Funding data**: staging `funding_coverage` 17 rows — 13 `complete`,
  4 `no_settlement`; 0 unresolved; `paper_funding` 303 rows, total `0.250602`,
  no duplicate settlement IDs. `funding_observability` and
  `funding_financial` both pass.
* **Database**: `staging.db` `PRAGMA integrity_check = ok`; staging heartbeat
  fresh (~4 s at 15:35); WAL readable; dashboard login/API pass; all users
  `paper_mode=1`, no stored API keys; no live writers beyond paper engine.
* **Paper books**: all four `health.status=ok`, `funding_unresolved=0`,
  `error=null`; no duplicate open pair, no duplicate open/close event IDs, no
  unmatched open events, no orphan live positions; `closed` funding complete;
  state/equity persisted across the c2_original restart:
  * c2_original: equity 998.9347, 24 closed, 3 open, cycles 7694
  * c2_ft: equity 976.7836, 11 closed, 3 open, cycles 5217
  * c2_short: equity 976.8058, 11 closed, 3 open, cycles 5214
  * vol_funding: equity 952.5773, 18 closed, 5 open, cycles 4891
* **Staging reconciliation**: 17 paper trades (15 CLOSED, 2 OPEN), 0 duplicate
  open pairs, 0 orphan open trades (unknown user or strategy mismatch), 0
  closed trades missing fees. Open trades are users 2/3 XAU/USDT SHORT from
  2026-12-10 (pre-existing). `trades_last_2h=0`, `signal_events` last entry
  2026-12-28; no missed execution during the incident.
* **Known pre-existing limitation (not incident-caused)**: `bot.log` still warns
  `no mark for XAU/USDT` for users 2/3 open staging positions; staging DB
  stores no live mark, so unrealised P&L stays explicitly unavailable (CD-03).

## 8. 60-minute post-remediation verification — PASS

**Monitor heartbeat samples (15 min interval, all `ok=true`, `critical=[]`, no missed samples):**

| Sample | UTC timestamp | heartbeat_age_s | gap_s | ok | critical |
|---:|---|---:|---:|---|---|
| 1696 | 2027-01-02T15:49:20Z | 57.5 | 880.7 | true | [] |
| 1697 | 2027-01-02T16:04:11Z | 29.2 | 889.1 | true | [] |
| 1698 | 2027-01-02T16:19:12Z | 16.3 | 898.3 | true | [] |
| 1699 | 2027-01-02T16:34:11Z | 7.1 | 897.3 | true | [] |
| 1700 | 2027-01-02T16:49:14Z | 35.7 | 898.3 | true | [] |

**Independent 30 s health verifier** (`post_remediation_checks.jsonl`,
summary `post_remediation_summary.json`):

* 154 ticks total; 132 healthy; the 22 unhealthy ticks were all before
  `15:49:24Z` (waiting for the first post-`monitor_restart` sample); last
  unhealthy `15:48:54Z`.
* **Longest healthy streak: 3,930.3 s (65.5 min), `15:49:24.312Z` →
  `16:54:54.629Z` — `healthy_60m=true`.**
* Throughout the streak: all 8 system services active + autonomous runner
  active; all 4 paper books `health.status=ok`, `funding_unresolved=0`,
  `error=null`; max book health age 307.4 s; max staging DB heartbeat age
  **73.9 s**; max monitor heartbeat age 883.4 s; max `systemctl is-active`
  latency **0.149 s**; DB read query 0.001 s.
* Post-incident `bot.log` `[ERROR]` count since 15:12:36: **0**.
* Staging DB at 16:55 UTC: `integrity_check=ok`, 15 CLOSED / 2 OPEN paper
  trades, 0 duplicate open pairs, 0 coverage gaps.
* Paper books continued accumulating cycles through the window: c2_original
  7694→7710, c2_ft 5217→5233, c2_short 5214→5230, vol_funding 4891→4907;
  no new runner recovery events or service restarts after 15:21 UTC.
* Host at 16:55 UTC: load 5.47, MemAvailable 5,038 MiB, swap 7,339/10,239 MiB
  used, disk 89% — stable but still shared/constrained.

## 9. Remaining risks and recommendations

* Host is shared and still CPU-starved by active co-tenant builds
  (Gradle/Flutter/tsc/Vitest) and swap remains heavily used (~7.4 GiB at
  15:36). Without owner capacity isolation (dedicated VPS/VM or hard cgroup
  memory/CPU limits for non-VIZHI workloads), a future build/leak can repeat
  the latency/OOM event. This report does not claim the shared-host root cause
  is permanently eliminated.
* Disk is 88.8% used (below the 90% heavy-job block threshold but close).
* SQLite `database is locked` errors occurred under host I/O starvation; no
  database schema or strategy/risk code was modified. If host I/O is isolated,
  no recurrence is expected; monitor `errors_since_start` will still fail on new
  `[ERROR]` lines by design.
* Staging XAU/USDT mark availability remains a known reporting limitation
  (CD-03) and must not be treated as zero/unavailable risk data.
* Historical alerts and failed samples 1693–1695 remain in evidence; none were
  deleted, edited or suppressed.

## 10. GO / NO-GO

**GO for continued paper-only operation** of VIZHI EDGE staging, C2 books,
vol_funding book, stability monitor, collector and autonomous paper runner.

**NO-GO for live trading / live promotion.** This incident was paper-only; no
live trading was enabled, no real order was placed, and the shared-host
co-tenancy risk (swap still 72% used, disk 89%, unrelated active builds) has
not been permanently removed. Do not promote to live or merge release branches
to `main` without explicit owner approval and host capacity isolation.

Code fix branches pushed to GitHub (awaiting review/merge):
`fix/incident-runmonitor-timeout` (`958acda`) and `research/v23-autonomous`
(`70ac183`). Running services already load these fixes from the deployed
worktrees; no strategy/config/risk/paper-history changes were made.
