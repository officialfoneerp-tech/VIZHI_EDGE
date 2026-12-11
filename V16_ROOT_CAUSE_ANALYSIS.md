# V16 — Root Cause Analysis

**Subject:** the five defects behind the V15 24-hour `FAIL`
**Audited base commit:** `945580c77518d31acad9c74d109e9d5d79174e49`
**Branch:** `fix/v16-stability-correction`
**Analysis date:** 2026-12-11
**Evidence:** `research/external_tech/evidence/v16/v16_correction_evidence.json`,
`research/external_tech/evidence/funding_v14/v15_monitor_24h.jsonl`,
`V15_24H_FINAL_REPORT.md`, the systemd journal, `/var/log/apt/history.log`,
`/var/log/dpkg.log`, `/var/lib/dpkg/info/libc6:arm64.postinst`.

No service was restarted, no staging deployment was performed and no live
database row was written during this analysis. Every database read used
`mode=ro`; every venue call was public and keyless.

---

## Summary

| ID | Defect | Class | Evidence |
|---|---|---|---|
| RC-1 | An empty settlement reply was treated as missing evidence, so a position held between two funding boundaries was recorded as an unresolved funding gap | Correctness / reporting | 16 failed samples, all `expected_settlements: 0`, all in 8-sample bursts |
| RC-2 | A host-level glibc upgrade restarted every systemd unit at 06:27Z, including staging, C2 and the monitor | Operations / environment | `apt-daily-upgrade`, libc6 `2.39-0ubuntu8.12 → .13`, 30 unit stops, two `daemon-reexec`, no reboot, no OOM |
| RC-3 | The automatic report job died on a datetime JSON write, read only the un-rotated evidence file, and mixed windowed with lifetime performance | Tooling | `vizhi-v15-final-report.service` exit 1 at 22:00:15Z; `monitor.jsonl.1` held samples 1–71 |
| RC-4 | Automatic rollback could not check out the running commit because a runtime cache was a tracked file | Deployment safety | V15 first attempt at `77a664d`; `data/instrument_metadata.json` dirty |
| RC-5 | Monitor identity and failure attribution did not survive a restart: numbering reset to 1 and a service-down sample carried `critical: []` | Observability | sample `35 → 1` at 06:27:46Z; `ok=false, critical=[]` |

---

## RC-1 — Funding evidence: empty ≠ missing

### What happened

Sixteen of the 17 failed samples were `funding_observability`. In every one,
the stored coverage row said the same thing:

```
status: unresolved
reason: "venue published no settlements in the window"
expected_settlements: 0
```

The bursts are exact (`research/external_tech/evidence/funding_v14/
v15_monitor_24h.jsonl`):

| Burst | Samples | Pair | Position |
|---|---|---|---|
| 2026-12-09T22:12Z – 23:57Z | 8 | `TUT/USDT`, `ZK/USDT` | entry 22:00:55Z |
| 2026-12-10T20:12Z – 21:57Z | 8 | `XAU/USDT` (books 2 and 3) | entry 20:00:07Z |

The database shows the settlements those positions actually owed, both booked
correctly:

| Trade | Entry | Settlement | Rate | Amount |
|---|---|---|---|---|
| 5 `TUT/USDT` | 2026-12-09 22:00:55 | 2026-12-10 00:00 | 0.00005 | +0.00257464 |
| 5 `TUT/USDT` | 2026-12-09 22:00:55 | 2026-12-10 04:00 | 0.00005 | +0.00259985 |
| 6 `ZK/USDT` | 2026-12-09 22:00:55 | 2026-12-10 00:00 | 0.00003583 | +0.00123060 |
| 6 `ZK/USDT` | 2026-12-09 22:00:55 | 2026-12-10 04:00 | 0.00001122 | +0.00037867 |
| 7/8 `XAU/USDT` | 2026-12-10 20:00:07 | 2026-12-11 00:00 | 0.00003049 | +0.00100718 each |

The venue settles these instruments every **4 hours**, on 00/04/08/12/16/20
UTC:

* Binance `fundingInfo` declares `fundingIntervalHours: 4` for `TUTUSDT`
  (last changed 2025-03-20), `ZKUSDT` (2026-02-03) and `XAUUSDT`
  (2026-01-30) — all before the observation window, so the cadence was in
  force for the whole window.
* Binance `fundingRate` history returns the same 4-hour grid.
* Gate publishes `funding_interval` directly in its contract detail.

So a position opened at 22:00:55 and sampled at 22:12 had **no funding
boundary inside its holding interval**. Nothing was owed yet. The venue
answered the in-window query successfully with an empty list — the correct
answer to "settlements in (22:00, 22:12]".

### Why the code treated it as a failure

`core/paper_funding.py` asked only for the narrow window and then applied:

```python
if not settlements:
    info.update(status='unresolved',
                reason='venue published no settlements in the window')
```

An empty, *successful* answer was therefore indistinguishable from "the venue
could not be asked". The code also never asked the venue where its boundaries
are, so it could not prove that none fell inside the window. `core/
funding_schedule.py::coverage()` had the mirror problem: a new listing with
fewer than four observed settlements could not establish a cadence, so its
evidence freshness was `unresolved` even when the venue had declared the
cadence.

### Impact

* 16 legitimate samples were marked failed, forcing the 24-hour gate to
  `FAIL` independently of the real restart.
* Any position opened between boundaries would repeat the failure forever —
  including the gold/oil books, which open at 20:00Z by design.
* `booked_settlements` recorded only the settlements booked *in that pass*;
  the TUT row read `expected 2 / booked 0` even with both rows in the ledger,
  so a reader could not tell "booked already" from "not booked".

### Correction (Phase 1)

`FundingScheduleService.verify_window()` now returns `settled`,
`no_settlement` or `unresolved`, and `no_settlement` requires **all** of:

1. the venue answered the in-window query successfully;
2. the venue declared its cadence and next boundary (Binance
   `premiumIndex` + `fundingInfo`, Gate contract detail);
3. the first declared boundary after entry falls after the window end;
4. the declared cadence agrees with settlements actually observed.

Anything else stays `unresolved`. The coverage row stores the provenance
(`verified_zero`, `interval_ms`, `next_boundary_ms`, window bounds, schedule
source, listing time, `booked_total`). A boundary the venue should have settled
but did not publish now makes coverage `partial`, even when earlier settlements
were booked. Positions that predate the venue's listing timestamp are reported
as data defects.

---

## RC-2 — The 06:27Z interruption

### What happened (all times UTC, 2026-12-10)

| Time | Event |
|---|---|
| 06:26:55 | `apt-daily-upgrade.service` starts (unattended-upgrades timer) |
| 06:27:18–06:27:22 | glibc upgrade: `libc6`/`libc-bin`/`locales` `2.39-0ubuntu8.12 → 2.39-0ubuntu8.13` |
| 06:27:22 | `systemd[1]: Reexecuting requested from client PID 1599754 ('systemctl') (unit apt-daily-upgrade.service)` |
| 06:27:26 | second `Reexecuting` from PID 1600442 (same unit) |
| 06:27:36–06:27:40 | **30 units stopped and restarted**: caddy, cron, fwupd, iscsid, mariadb, multipathd, nginx, postgresql, rpcbind, rsyslog, snapd, sshd, systemd-journald, systemd-networkd, systemd-resolved, systemd-timesyncd, udisks2, `vizhi-staging-engine`, `vizhi-staging-web`, `vizhi-c2-paper`, `vizhi-stability-monitor`, and others |
| 06:27:36 | MariaDB: `Normal shutdown` |
| 06:27:42 | MariaDB: `ready for connections` |
| 06:27:45 | staging engine: `Hydrating zone fills from DB...`, `Adaptive cooldowns rebuilt from 6 pair exit(s)`, three runtimes started |
| 06:27:56 | C2 status: equity 1000.1827, cash 994.8884, 5 positions, cycles 1078 |

### Root cause

The glibc maintainer script. `/var/lib/dpkg/info/libc6:arm64.postinst`
contains, after upgrading a pre-2.39 system:

* `invoke-rc.d ${service} restart` for every service that was running when
  the package was unpacked (`echo "Restarting services possibly affected by
  the upgrade:"`), and
* a `systemctl daemon-reexec` path.

Because every daemon links glibc, "every service" is exactly what happened.
This is a stock Ubuntu behaviour for a glibc security update, not a VIZHI
deployment, crash or operator action.

### Ruled out, with evidence

| Hypothesis | Verdict | Evidence |
|---|---|---|
| Host reboot | **No** | `boot_id` unchanged; boot time 2026-12-04T14:47:42Z; `rebooted: false` |
| OOM kill | **No** | journal kernel log for 06:00–06:40 has zero OOM/kill lines |
| VIZHI deployment | **No** | no deploy unit ran; `vizhi-staging-engine` was stopped by systemd, not by `staging_deploy.py` |
| Database crash/corruption | **No** | MariaDB logged a normal shutdown and clean start; `integrity_check ok`, foreign keys 0 |
| Disk exhaustion | **No** | samples around the incident report `disk.used_pct` 71% |
| C2 state loss | **No** | equity 1000.1827, cash 994.8884 and 5 open positions identical before/after; cycles 1077 → 1078 |

### Impact

* One monitoring sample (`2026-12-10T06:27:46Z`) saw the services down.
* Every staging/C2 PID and systemd invocation changed.
* `NRestarts` read **0** after the restart, because the counter belongs to the
  unit's accounting, not to the process identity — so a counter-only check
  would have called this "no restart".
* Financial continuity held: the funding/trade ledger fingerprint is unchanged
  across the incident, and C2 restored its positions from state.

### Correction (Phase 2/5)

The interruption is now detected from `InvocationID` +
`ExecMainStartTimestampMonotonic` + `MainPID`, and from the host `boot_id`,
not from `NRestarts`. The monitor records the previous PID, previous run id
and boot id, so the next sample after any restart carries
`critical: ["monitor_restart", "service_restart"]` and a `service_restarts`
list naming each unit. The 24-hour acceptance fails on those records instead
of silently renumbering.

---

## RC-3 — Automatic report reliability

Three independent defects in `tools/v15_final_report.py`:

1. **Serialization.** `vizhi-v15-final-report.service` exited 1 at
   `2026-12-10T22:00:15Z` with
   `TypeError: Object of type datetime is not JSON serializable` while writing
   raw evidence. The sample loader attached `_ts` datetimes and one write path
   did not strip or serialize them.
2. **Rotation.** The monitor rotated the first 71 samples into
   `monitor.jsonl.1`; the job only read `monitor.jsonl`, so a report generated
   without manual intervention would have seen 25 of the 98 in-window
   records and reported most of the window missing.
3. **Performance scope.** The report read the book's lifetime totals at report
   time and presented them beside the 24-hour window, so a lifetime
   `+4.389` was indistinguishable from a windowed result.

### Correction (Phase 3)

* every payload goes through one `json_default` that handles `datetime`,
  `date`, `Path`, `set`, `Decimal`, `bytes`;
* all `monitor*.jsonl*` files and the date-partitioned `samples/` directory
  are read; exact duplicates collapse, distinct records in the same slot are
  counted (`duplicate_records`) and preserved;
* `window_performance()` computes only in-window closed trades and funding
  settlements, with equity at window open/close and window drawdown;
  `post_window_snapshot()` is a clearly labelled cumulative block;
* push is bounded-retried (3 attempts, 2–6 s backoff), then the job verifies
  the remote SHA equals `HEAD` **and** that the report file is present on the
  remote branch. A push exit code alone is not accepted as success;
* `--self-test` runs the workflow against a synthetic rotated evidence set in
  an isolated temp directory.

---

## RC-4 — Automatic rollback blocked by a runtime cache

The V15 first deployment attempt targeted `77a664d`. Runtime acceptance failed
because the funding worker was bound to the default DB path. The automatic
rollback then stopped and restarted both staging services **but could not move
the code back**:

> the code checkout could not move back because the running engine had updated
> the tracked `data/instrument_metadata.json` cache.
> — `V15_POST_DEPLOYMENT_ACCEPTANCE.md` §4

`git checkout <running-commit>` refuses when a tracked file differs from both
commits. The cache is generated from the venues at runtime and had no business
being a release artifact.

### Correction (Phase 4)

* `data/instrument_metadata.json` and `data/funding_schedules.json` are no
  longer tracked; they are gitignored runtime caches. `FundingScheduleStore`
  tolerates a missing capture (unresolved, never a crash).
* `tools/staging_deploy.py` prepares a checkout: it preserves a copy of any
  dirty runtime cache under the deployment backup, restores the committed
  blob, then checks out. A dirty file **outside** the allow-list is refused and
  named, so owner work is never discarded.
* `rollback()` verifies it actually reached the running SHA and compares
  financial row counts before/after, reporting
  `financial_records_unchanged`.
* `tools/deploy_rehearsal.py` now rehearses, on a disposable worktree:
  rollback with a dirty cache, refusal to discard a foreign change, and
  database recovery from a corrupted copy of the verified backup.

The `_migrate()` path is additive; the rehearsal asserts the new
`funding_coverage` columns are actually added and that old code still reads the
table.

---

## RC-5 — Monitoring identity and attribution

* The monitor's `sample_no` was process-local. At 06:27:46Z the replacement
  process wrote `sample_no: 1`; a reader could mistake it for the start of the
  window. (Evidence: samples 35 then 1, same incident.)
* `tools/staging_verify.py` built `critical` only from checks that are dicts
  with `ok is False`. A service-down sample has `services: {unit: false}`, so
  the sample read `ok: false, critical: []` — a failure that names no cause.
* Only `monitor.jsonl` was rotated but it was also the only acceptance file.
* Samples carried funding totals but not per-sample financial reconciliation,
  mark quality, account isolation or collector continuity.

### Correction (Phase 5)

* `monitor_state.json` persists `run_id`, cumulative `samples`, `last_ts`,
  `boot_id`, previous `pid` and the per-unit identity map. Sample numbering is
  cumulative across restarts and the restart is a first-class critical.
* `critical` now names `services` and `checks_not_asserted`.
* Each sample records `financial` (funding reconciliation, mark quality,
  position recovery, account isolation, fees), `collector`, `resources`,
  `service_identity` and `boot_id`.
* Samples are appended to `samples/monitor-YYYY-MM-DD.jsonl`, which is never
  rotated; `monitor.jsonl` keeps its size bound for operators. Rotation can no
  longer remove an acceptance record.

---

## What this analysis does not claim

* It does not claim the 06:27Z restart can be prevented. Stock Ubuntu glibc
  upgrades restart services; the correction is to **detect and attribute**
  them, and to make the acceptance record say exactly what happened.
* It does not re-run the 24-hour window. The V15 verdict remains `FAIL` as a
  historical fact; V16 shows the funding component of that verdict was a false
  positive and that the restart was an environment event, then prevents both
  from recurring silently.
* It does not change any strategy, risk limit, qualification threshold or
  financial record.
