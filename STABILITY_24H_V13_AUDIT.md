# VIZHI EDGE V13 — 24-hour stability audit (independent, read-only)

Audit performed `2026-12-09T09:27Z → 09:55Z`. Documentation only: no code,
service, strategy, account or database was changed. The deployed checkout
stayed at `1d073705e89c7b401133c4ee1056832411530163` with a clean working tree.

| Item | Value |
|---|---|
| Deployed commit | `1d073705e89c7b401133c4ee1056832411530163` (`fix(v13): funding evidence for active perps; integrity-based ledger check`) |
| Deployed at | `2026-12-08T08:30:45Z` (engine + dashboard) |
| Monitoring window | `2026-12-08T08:31:27.190287Z → 2026-12-09T08:33:36.191078Z` |
| Rollback target | `318ea4d2f3c984b4983581ae8ceaeaf192b9acc7` |
| Backup | `/home/ubuntu/edge-staging/backups/20261208T083034Z` |
| Evidence root | `research/external_tech/evidence/stability_v13/`, `…/reports7d/` |

## Verdict

**PARTIAL — the window cannot be called PASS.**

| Dimension | Verdict |
|---|---|
| Service uptime / availability | **PASS** |
| Error budget (tracebacks, API errors, restarts) | **PASS** |
| Monitoring continuity (no lost samples) | **PASS** |
| Monitoring green rate | **FAIL** — 40/97 samples (41.2 %), run exited `rc=1` |
| Strategy performance evidence | **INSUFFICIENT** — 2 closed staging trades, 0 closed C2 |
| Funding / financial reconciliation | **FAIL** — H1 + H2 |
| **Entire 24-hour window** | **PARTIAL** |

## 1. Monitoring duration and sample coverage

| Metric | Measured | Expected | Result |
|---|---|---|---|
| First sample | `2026-12-08T08:31:27.190287Z` | ≤15 min after deploy | +42 s |
| Last sample | `2026-12-09T08:33:36.191078Z` | — | — |
| Duration | **86,529 s = 24.0358 h** | 24.0 h | 100.1 % |
| Samples collected | **97** | **97** (`⌊86 529/900⌋+1`) | **0 missing** |
| Interval min / mean / max | 900.5 / 901.34 / **908.3 s** | 900 s | no loss |
| Gaps > 16 min | **0** | 0 | PASS |
| Sampling drift | +129 s over 96 intervals (1.34 s/sample) | — | negligible |
| Outcome | **40 ok / 57 not ok** | — | 41.2 % green |
| Process exit | **code 1** (last sample red), one-shot `--hours 24` | — | not a crash |
| Monitoring active at report time | **No** — silent since `08:33:36Z` | continuous | see M1 |

Failure chronology (exact timestamps, from `monitor.jsonl` + `ALERTS.log`):

```
2026-12-08T08:31:27Z  RED   errors_since_start  hb=91.2  (window held pre-deploy CL/USDT errors)
2026-12-08T08:46:28Z  RED   errors_since_start  hb=7.9   (window still held 08:31:47/49 lines)
2026-12-08T09:01:30Z  GREEN ── 40 consecutive clean samples (≈10.0 h) ──
2026-12-08T19:02:31Z  RED   funding_coverage    hb=6.5   (BAS/USDT opened 19:00:24)
2026-12-09T08:33:36Z  RED   funding_coverage              (final sample) → exit rc=1
```

Red streak: `19:02:31Z → 08:33:36Z` = **13.52 h, 55 consecutive samples**.
Cause: `BAS/USDT` has no entry in the captured funding-schedule evidence (H2).

## 2. Service uptime

| Service | State | MainPID | Up since | NRestarts | Result | Up in samples |
|---|---|---|---|---|---|---|
| `vizhi-staging-engine` | active/running | 718621 | `2026-12-08T08:30:45Z` | **0** | success | **97/97** |
| `vizhi-staging-web` | active/running | 718624 | `2026-12-08T08:30:45Z` | **0** | success | **97/97** |
| `vizhi-c2-paper` | active/running | 682404 | `2026-12-08T06:30:02Z` | **0** | success | **97/97** |

- Engine: **1,500 completed cycles** in 24.97 h (59.9 s/cycle); largest gap
  between log lines **91 s**; heartbeat fresh at audit time (age 1.8–42 s).
- Heartbeat age across samples: min **0.1 s**, median **28.1 s**, max **91.2 s**
  (limit 180 s) → **0 stale-heartbeat samples**.
- Authenticated dashboard probe (login + `/api/runtime_status`): **97/97 ok**.
- Paper-only check: **97/97 true**; DB writers exactly 2 (engine + web) 97/97.
- **Restarts inside the window: 0.** No crash, no OOM kill, no core dump, no
  restart loop. (C2's `ExecMainStartTimestamp` 06:30:02 is *before* the window;
  see §6.)

## 3. All errors, warnings and interruptions

| Class | Count | Detail |
|---|---|---|
| `[ERROR]` engine log | **2** | `CL/USDT BadSymbol` at `08:31:47.685Z` and `08:31:49.248Z` only |
| `BadSymbol` after 08:31:49 | **0** | none for the remaining 24.9 h / 753,500 validation checks |
| Tracebacks (engine) | **0** | — |
| Tracebacks (dashboard) | **0** | — |
| Dashboard 5xx | **0** | 300×200, 103×302, 1×404 |
| C2 errors | **0** | `error: null`, 831 cycles |
| `[WARNING]` engine | **2** | cycle 60.2 s @ `08:31:49Z`; cycle 60.3 s @ `13:18:49Z` |
| Startup `apiKey` ERROR (dashboard/engine) | 1 per start | expected in paper/public-data mode (L1) |
| Service interruptions | **0** | — |
| Monitoring interruptions | **0 inside the window** | monitor inactive *after* the window (M1) |

Baseline effect (V12 → V13): CL/USDT errors **2,828 → 2 (−99.93 %)**; the
`fees` false positive that reddened 56/96 V12 samples is **gone (0)**.
Root cause closed: `fetch_ohlcv(..., raise_errors=True)` now surfaces the
exception so the market guard learns the symbol once and skips it.

## 4. Per-account / per-strategy performance

### Adaptive — user 1 (`staging@vizhi.me`) — only active staging book

| Metric | Value |
|---|---|
| Closed trades | **2** |
| #1 `币安人生/USDT` SHORT | entry 0.4377 `2026-12-06 22:00:19` → SL 0.451642 `2026-12-07 00:00:29` · **−1.0319** · fees 0.031895 |
| #2 `AVAX/USDT` SHORT | entry 5.613 `2026-12-07 16:01:24` → TP 5.323907 `2026-12-07 17:01:07` · **+2.5245** · fees 0.048674 |
| Gross / fees / **realised net** | +1.5732 / **0.080569** / **+1.4926** |
| Win rate | **50.0 % (1/2)** |
| Profit factor | **2.446** |
| Max realised drawdown | **1.0319 (0.103 %)** |
| Open trades | **2** |
| #3 `WIF/USDT` SHORT | entry 0.1243, qty 283.5487, SL 0.12779, TP 0.115225 |
| #4 `BAS/USDT` SHORT | entry 0.011332, qty 5562.0897, SL 0.011514, TP 0.010858 |
| Unrealised @ `09:55Z` (public marks) | WIF 0.1162 → **+2.2967**; BAS 0.011021 → **+1.7298** = **+4.0266** |
| Equity as reported (realised-only) | **1001.4926** |
| Equity incl. unrealised | **1005.5192** |
| Funding booked | **0.0000** (should be **+0.0810**; H1) |
| Signals | **5**: 4 ACCEPTED, **1 REJECTED** `SAME_SIDE_CAP (2)` — `FET/USDT` `2026-12-09 09:01:21Z`, score 97 |
| Stage counts | `no_setup 12,944` · `market_filter 15` · `bar_already_judged 738,154` |
| Scanning | 500/500 markets fetched and evaluated every cycle |
| Account-level rejections | 12 `account_cannot_enter` (10 during the 08:05–08:16 start/stop tests) |

**n = 2 closed trades — this is not evidence of edge.** Paper-only status is
unchanged; the deflated Sharpe for this book remains 0.036 at 25 trials.

### Gold & Oil — users 2 (`cust1@staging.test`), 3 (`cust2@staging.test`)

| Metric | Value |
|---|---|
| Evaluations in 24.7 h | **14** (7 `XAU/USDT` 4 h bars × 2 accounts) |
| Latest evaluated bar | `2026-12-09 04:00` close **3775.11** |
| Rejection (all 14) | `no trade - no breakout, trend DOWN: needs close < 3668.26` (2.9 % above trigger) |
| `CL/USDT` evaluations | **0** — unsupported on the configured venue, learned and skipped |
| Trades / realised / fees / funding | **0 / 0.0 / 0 / 0** |
| Equity | 1000.00 (both accounts) |

**Zero trades here is a legitimate “no setup”, not a success** — and the oil leg
can never produce one (M4).

### Supply & Demand — user 5 (`sd-paper@staging.test`)

`bot_enabled=0`, `paper_mode=1`, `strategy_mode=supply_demand`, no
`legal_accepted:5`, 0 stored keys → **0 evaluations, 0 signals, 0 trades,
equity 1000.00. N/A — inert by design, not exercised.**

### C2 trend-pullback — isolated paper engine (`/home/ubuntu/c2-paper`, JSON state)

| Metric | Value |
|---|---|
| Open / closed | **5 open / 0 closed** → win rate, profit factor, realised P&L **N/A** |
| Positions | SOL, DOGE, ADA (entered `2026-12-06 16:02`), ETH, BNB (`20:02`) |
| Equity / cash | **1005.4171** / **999.96960** |
| Unrealised | **+5.4475** |
| Peak / max drawdown | 1012.1201 / **0.6679 % (6.76)** |
| Funding applied | **−0.030396**; `cash = 1000 + Σposition.funding` **exactly** |
| Funding coverage | all five `covered_until 2026-12-09T08:00Z`, `missing=false`, `unresolved=0` |
| Signals skipped | **38** (`max_open = 5`) |
| Cycles / errors | **831 / 0** |

## 5. Funding accuracy

**C2 is accurate and internally reconciled** (see §4). **Staging is not (H1).**

| Trade | Hold window | Settlements crossed | Funding due | Booked |
|---|---|---|---|---|
| #1 `币安人生/USDT` | 12-06 22:00:19 → 12-07 00:00:29 | 1 (`2026-12-07T00:00Z`, rate 0.00166852 × 31.395) | **+0.052383** | **0** |
| #3 `WIF/USDT` (open) | since 12-07 16:01:24 | 10 (4 h grid) | **+0.001180** | **0** |
| #4 `BAS/USDT` (open) | since 12-08 19:00:24 | 4 (4 h grid) | **+0.027400** | **0** |
| **Total omission** | | | **+0.0810 USDT** (≈0.8 bp of equity) | — |

`paper_funding` row count: **0** (unchanged since deployment).

## 6. Restart investigation (context, outside the window)

`vizhi-c2-paper` was stopped and restarted at **`2026-12-08T06:30:02Z`**
(`Stopping… → Deactivated successfully → Started`, 3 s, 19 min 46 s CPU
consumed) as part of an undocumented stack restart (engine 06:30:00, C2
06:30:02, web 06:30:14). It was a graceful `systemctl restart`, **not** a crash:
no OOM, exit status 0. State survived intact — `created 2026-12-06T13:21:11`,
equity/cash identical across the restart (1007.2818 / 999.9869), cycles 502→503,
`equity_history` continuous (828 points, no duplicate timestamps), same 5
positions, no duplicated signal. **== M2 (MEDIUM, process).** It is outside the
24 h window and did not affect any measurement in this report.

## 7. Defects

### H1 — Funding reconciliation is vacuous for perp books — **HIGH**

**Root cause.** `DBHandler._is_spot_pair()` is `':' not in str(pair)`. Staging
stores perp pairs as `WIF/USDT` (no `:USDT` suffix), so every staging position
is classified **spot → “no funding”** before the schedule is ever consulted.

**Evidence (read-only, DB snapshot at `/tmp/audit_snap/staging.db`).**
`paper_funding_reconciliation(1, 'adaptive', since_ms=0)` returns
`coverage: "complete"`, `missing_count: 0`, `reconciled: true`, with

```json
"schedule": [
 {"pair": "币安人生/USDT", "instrument": "spot", "source": "spot (no funding)"},
 {"pair": "AVAX/USDT",     "instrument": "spot", "source": "spot (no funding)"},
 {"pair": "WIF/USDT",      "instrument": "spot", "source": "spot (no funding)"},
 {"pair": "BAS/USDT",      "instrument": "spot", "source": "spot (no funding)"}
]
```

while `funding_coverage()` on the same DB resolves them as **swaps**:

```json
{"active_pairs": ["AVAX/USDT","BAS/USDT","WIF/USDT","币安人生/USDT"],
 "resolved": [{"pair":"AVAX/USDT","venue":"binance-usdm","interval_h":8.0,
               "source":"…/fundingRate fundingTime history"},
              {"pair":"WIF/USDT","interval_h":4.0},
              {"pair":"币安人生/USDT","interval_h":4.0}],
 "unresolved": [{"pair":"BAS/USDT","instrument":"swap",
                 "reason":"no authoritative settlement evidence"}],
 "ok": false}
```

**Impact.** No missing settlement can ever be detected for the staging perp
book; `funding_ledger.ok` is trivially true with `rows: 0`; the omission in §5
is invisible to every check.

**Reproduce (read-only).**

```bash
cd /home/ubuntu/edge
.venv/bin/python - <<'PY'
import sqlite3, json
src = sqlite3.connect('file:/home/ubuntu/edge-staging/data/staging.db?mode=ro', uri=True)
dst = sqlite3.connect('/tmp/audit_snap/staging.db'); src.backup(dst); dst.close(); src.close()
import sys; sys.path.insert(0, '.')
from database.db_handler import DBHandler
dh = DBHandler('sqlite:////tmp/audit_snap/staging.db')
r = dh.paper_funding_reconciliation(1, 'adaptive', since_ms=0)
print(json.dumps(r['schedule'], indent=1)); print(r['coverage'], r['missing_count'])
PY
```

### H2 — Funding-coverage evidence is a stale static snapshot — **HIGH**

**Root cause.** `core/funding_schedule.py` reads
`data/funding_schedules.json` only; there is no refresh path. The file has no
`BASUSDT` entry, so `BAS/USDT` (a swap) is reported unresolved forever.

**Evidence.** `funding_coverage()` → `unresolved: [{pair: "BAS/USDT", symbol:
"BAS/USDT:USDT", instrument: "swap", reason: "no authoritative settlement
evidence"}]`; 55 of 97 samples red over 13.52 h; run exited `rc=1`.
Authoritative public evidence **does** exist at audit time:

```
GET https://fapi.binance.com/fapi/v1/fundingRate?symbol=BASUSDT
2026-12-08 20:00Z  rate 0.005000%
2026-12-09 00:00Z  rate 0.005000%
2026-12-09 04:00Z  rate 0.005000%
2026-12-09 08:00Z  rate 0.028470%
```

The check itself behaved honestly — it never silently PASSed; the *evidence
source* is stale. Impact: the stability gate cannot go green; every new listing
self-inflicts a permanent alert; genuine coverage failures become
indistinguishable from staleness.

**Reproduce (read-only).**

```bash
cd /home/ubuntu/edge
.venv/bin/python -c "from tools.deploy_preflight import funding_coverage as f; \
import json; print(json.dumps(f('/home/ubuntu/edge-staging/data/staging.db'), indent=1))"
grep -c BAS data/funding_schedules.json   # → 0
```

### Other open items

| ID | Severity | Finding |
|---|---|---|
| M1 | MEDIUM | Monitor is a one-shot process (`--hours 24`), no systemd unit/timer; **inactive since 08:33:36Z** (≈87 min at 10:00Z). |
| M2 | MEDIUM | Undocumented coordinated restart touched C2 at 06:30:02Z, contrary to runbook §0 (harmless, outside window). |
| M3 | MEDIUM | Reported equity is realised-only: 1001.4926 reported vs 1005.5192 true (+4.0266 unrealised). |
| M4 | MEDIUM | “Gold & Oil” is effectively gold-only: `CL/USDT` unsupported, 0 evaluations, oil leg dead. |
| M5 | MEDIUM | Ledger is empty, so funding observability rests solely on `funding_coverage`. |
| L1 | LOW | `Failed to authenticate: requires "apiKey"` logged at ERROR every start in paper mode. |
| L2 | LOW | `user_status` shows `evaluated_markets: 0` for users 2/3 despite 1 XAU bar per 4 h. |
| L3 | LOW | WAL parked at 4.12 MB (auto-checkpoint threshold); main page count stable. |
| L4 | LOW | Closure doc says S24-5 inserted no subscription; DB has `subscriptions#7` (user 5, trial, `2026-12-08 06:35:24Z`). Documentation drift; account still inert. |
| L5 | LOW | `vizhi-demo-funding.timer` inactive since 2026-12-06. |

### Seven stability defects (S24-1…S24-7)

All **RESOLVED** in the running environment: no BadSymbol storm (S24-1), strict
error window (S24-2/4), fees check CLOSED-only (S24-3), isolated disabled S&D
account (S24-5), C2 report fields null with explicit note (S24-6), `stage_counts`
published (S24-7). `tests/test_stability_defects.py` → **6 passed**.

## 8. Seven-day paper data collection — status

| Item | Value |
|---|---|
| Started | `2026-12-08T08:31:36Z` (`rc=0`) |
| Cadence | every 6 h |
| Runs completed | **5 / 29** — `08:31`, `14:31`, `20:31`, `02:31`, `08:31` (all `rc=0`) |
| Elapsed | **25.49 h / 168 h = 15.2 %** |
| Next run / end | `2026-12-09T14:31:41Z` / **`2026-12-15T08:31Z`** |
| Collector process | **alive** — PID 719666, uptime 1 d 01:29 |
| Gaps | **0 missed runs** |
| Contents | 5 staging books + C2, 24 h window; funding/MTM still incomplete (H1, M3) |

## 9. Infrastructure

| Resource | Value |
|---|---|
| Engine RSS | 344.8–361.6 MB (median 351.1); CPU 13,463 s / 25 h ≈ 15 % of one core |
| Web RSS | 11.5 MB (median 11.9) |
| C2 RSS | 140.6–150.9 MB (median 144.0); CPU ≈ 0.8 % |
| Host RAM / swap | 5.1 / 11.9 GB used; swap 4.4 / 10.2 GB |
| Load average | 5.71 / 4.82 / 4.91 (shared host) |
| Disk | 66.3 % (69.6 / 105.0 GB, 35.3 GB free); 83.3 % peak during monitoring |
| `staging.db` main | 266,240 B → **278,528 B (+12,288 B, +4.6 %)**, 68 pages, freelist 0 |
| `staging.db-wal` | **4,120,032 B**; `-shm` 32,768 B |
| Integrity | `integrity_check ok`, `quick_check ok`, `foreign_key_check []` |
| Row counts | users 5→5 · settings 5→5 · trades 3→**4** · paper_funding 0→0 · bot_state 47→47 |

## 10. Baseline comparison (V12 `318ea4d` → V13 `1d07370`)

| Metric | V12 | V13 | Change |
|---|---|---|---|
| Monitoring covered | 23.28 h / 96 samples | **24.04 h / 97 samples** | full window, 0 gaps |
| Green samples | 39 (40.6 %) | 40 (41.2 %) | ≈flat |
| Failure causes | 56 × `fees`, 1 × dashboard | 55 × `funding_coverage`, 2 × startup | root cause replaced |
| CL/USDT BadSymbol | **2,828** | **2** | −99.93 % |
| Tracebacks / restarts | 0 / 0 | 0 / 0 | — |
| Adaptive realised | +1.4926 | +1.4926 | unchanged |
| C2 equity / unrealised | 1007.2818 / +7.2949 | 1005.4171 / +5.4475 | −1.85 in 24 h |
| New in V13 | — | BAS coverage red 13.52 h | evidence staleness |

## 11. Recommended corrective actions (not implemented)

1. **H1 (priority):** make instrument classification authoritative —
   `_is_spot_pair` should consult `instrument_metadata.market_for()` instead of
   the `':'` heuristic, so perp books get a real funding grid.
2. **H1:** book staging paper funding (accrue at settlement or at close) and
   assert `equity delta = ledger total`; verify `paper_funding` > 0.
3. **H2:** refresh `data/funding_schedules.json` for all active pairs (BAS
   first) and add a scheduled re-capture; surface capture age in
   `funding_coverage` so staleness ≠ absence.
4. **M1:** run `stability_monitor` as a systemd unit with its own
   “monitor-stale” alarm.
5. **M3:** publish mark-to-market equity beside realised equity in the
   dashboard and `paper_report`.
6. **M2:** record C2 explicitly in deployment records, or exclude it from stack
   restarts with a preflight assertion.
7. **M4:** rename or retire the `CL/USDT` leg; document gold-only behaviour.
8. **L1:** downgrade the expected `apiKey` message to INFO/WARNING in paper mode.
9. **7-day gate:** pre-register acceptance criteria before 2026-12-15, given
   coverage stays red until #3 lands.
10. Re-run this audit after #1–#3; until then the funding claim is **UNVERIFIED**.

## 12. Raw evidence (verbatim extracts)

Monitor aggregate computed from `evidence/stability_v13/monitor.jsonl`:

```json
{"samples": 97, "span_s": 86529.0, "span_h": 24.0358,
 "expected_at_900s": 97, "missing": 0,
 "interval_s": {"min": 900.5, "mean": 901.34, "max": 908.3},
 "first": "2026-12-08T08:31:27.190287+00:00",
 "last":  "2026-12-09T08:33:36.191078+00:00",
 "ok": 40, "not_ok": 57,
 "critical": {"funding_coverage": 55, "errors_since_start": 2},
 "heartbeat_age_s": {"min": 0.1, "max": 91.2}}
```

`ALERTS.log` boundaries:

```
2026-12-08T08:31:27.190287+00:00 ALERT critical=['errors_since_start'] heartbeat=91.2
2026-12-08T19:02:31.327487+00:00 ALERT critical=['funding_coverage'] heartbeat=6.5
2026-12-09T08:33:36.191078+00:00 ALERT critical=['funding_coverage'] heartbeat=4.4
```

C2 reconciliation (state file):

```json
{"cash": 999.9696037688016, "sum_position_funding": -0.030396231198,
 "delta": 0.0, "closed_trades": 0, "open_positions": 5,
 "max_dd_pct": 0.6679479035460876, "cycles": 831, "errors": 0}
```

Service state at audit close:

```
vizhi-staging-engine  NRestarts=0 ExecMainStartTimestamp=Tue 2026-12-08 08:30:45 UTC Result=success
vizhi-staging-web     NRestarts=0 ExecMainStartTimestamp=Tue 2026-12-08 08:30:45 UTC Result=success
vizhi-c2-paper        NRestarts=0 ExecMainStartTimestamp=Tue 2026-12-08 06:30:02 UTC Result=success
```

## 13. Scope statement

Read-only audit. No code, strategy parameter, database, account or service was
modified; no service was restarted; nothing was deployed; no real order was
placed. Commands used: `read`/`grep`, `systemctl show`, `journalctl`, SQLite
opened with `mode=ro`, one DB copy at `/tmp/audit_snap/staging.db` for the
reconciliation probe, and `pytest` with `PYTHONDONTWRITEBYTECODE=1 -p
no:cacheprovider` (no repo writes). Documentation and Git push only.
