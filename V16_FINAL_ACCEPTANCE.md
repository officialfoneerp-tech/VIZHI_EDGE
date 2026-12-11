# V16 — Final Acceptance

**Branch:** `fix/v16-stability-correction`
**Base:** `945580c77518d31acad9c74d109e9d5d79174e49`
**Acceptance date:** 2026-12-11
**Verdict:** **PASS — READY FOR OWNER-APPROVED STAGING DEPLOYMENT (not deployed)**
**Strategy / risk parameters:** unchanged
**Services touched:** none (no start, stop or restart)
**Live database writes:** none (all reads `mode=ro`; drills on copies)

---

## 1. What was accepted

| Criterion | Result | Evidence |
|---|---|---|
| RC-1 fixed: verified zero-settlement windows distinguished from missing evidence | **PASS** | 3 V15 failing windows re-classified `no_settlement`, settled control `settled`; 23 tests |
| RC-2 fixed: restart root-caused and attributed | **PASS** | glibc postinst restart of 30 units; no reboot/OOM/deploy; C2 and ledger continuity; detection tests |
| RC-3 fixed: report cannot die, lose rotations or conflate windows | **PASS** | 10 tests + packaged `--self-test` + real-evidence dry run (98/97/17) |
| RC-4 fixed: rollback survives runtime caches; foreign changes never lost | **PASS** | 8 tests; rollback drill and DB recovery drill both green |
| RC-5 fixed: monitor identity survives restarts; failures are named | **PASS** | 10 tests; cumulative numbering 41→42 across a simulated restart |
| No frozen strategy, risk limit, qualification threshold or `config.yaml` change | **PASS** | `git diff --stat` touches no strategy/risk/config file |
| No deployment, service restart, C2/collector interruption, live DB write or real-money order | **PASS** | see §7 attestation |

---

## 2. Regression suite

Full suite (repository default configuration, local SQLite databases):

```
PYTHONPATH=.:tests /home/ubuntu/edge-v14/.venv/bin/python -m pytest tests -q
1683 passed, 16 skipped, 0 failed, 31 subtests passed in 391.48s
```

The 16 skips are environment-gated (the MariaDB URL, optional external
tooling); the MariaDB suite was run separately against the disposable database
below.

MariaDB, on a **disposable** database (`v16_disposable`, created and dropped
for this run; the live `vizhi_edge_staging` database was never opened
read-write):

```
STAGING_DATABASE_URL=mysql+pymysql://v16_test:***@127.0.0.1:3306/v16_disposable \
  PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_mariadb_staging.py -q
4 passed
```

The MariaDB run covers: full schema round trip, dump → restore with verified
table fingerprints, atomic rate-limit counters, and the additive V16
`funding_coverage` migration (all eight provenance columns added to an existing
MariaDB, then the migration re-run to prove idempotence).

Focused V16 suites (re-run after the final guard was added):

```
pytest tests/test_v16_funding_evidence.py tests/test_v16_monitor_identity.py \
       tests/test_v16_report_automation.py tests/test_v16_deploy_safety.py -q
51 passed
```

| Suite | Tests | Focus |
|---|---|---|
| `test_v16_funding_evidence.py` | 23 | verified zero, schedule/observed consistency, interval-change guard, boundary-without-rate, listing, Binance + Gate parsing, booking provenance |
| `test_v16_monitor_identity.py` | 10 | identity persistence, `InvocationID` restart detection, cumulative numbering, day-file durability, sample content |
| `test_v16_report_automation.py` | 10 | serialization, rotations/duplicates, window vs cumulative, push/remote verification, self-test |
| `test_v16_deploy_safety.py` | 8 | dirty-cache checkout, foreign refusal, rollback SHA + counts, DB recovery, rollback drill |
| `test_mariadb_staging.py` | 4 | real dialect, restore, atomic counter, additive migration |

---

## 3. Correction evidence (live, read-only)

`tools/v16_verify_corrections.py` (public keyless venue endpoints; staging DB
backed up read-only for the drills) produced
`research/external_tech/evidence/v16/v16_correction_evidence.json`:

### 3.1 Funding classification

| V15 failing window | Old result | V16 result | Venue proof |
|---|---|---|---|
| `TUT/USDT` 22:00:55 → 22:12:23 (12-09) | `unresolved` | **`no_settlement`** | Binance 4 h interval (since 2025-03-20), next boundary 00:00 |
| `ZK/USDT` 22:00:55 → 22:12:23 (12-09) | `unresolved` | **`no_settlement`** | Binance 4 h interval (since 2026-02-03), next boundary 00:00 |
| `XAU/USDT` 20:00:07 → 20:12:39 (12-10) | `unresolved` | **`no_settlement`** | Binance 4 h interval (since 2026-01-30), next boundary 00:00 |
| `TUT/USDT` 22:00:55 → 00:12:23 (control) | — | **`settled`** | published 00:00 settlement |

Both venues were queried independently (Binance `premiumIndex`/`fundingInfo`,
Gate contract detail). There is no cross-venue fallback in the code path; a
Gate schedule failure cannot borrow Binance evidence.

### 3.2 The 06:27Z interruption

| Fact | Value |
|---|---|
| Host reboot | **No** — boot id unchanged, boot time 2026-12-04T14:47:42Z |
| OOM kills | **0** |
| Trigger | `apt-daily-upgrade.service` → glibc `2.39-0ubuntu8.12 → .13` at 06:27:18–22 |
| systemd re-exec | 2 requests (PIDs 1599754, 1600442) |
| Units stopped/restarted | **30**, including staging engine/web, C2 and the monitor, 06:27:36–40 |
| MariaDB | normal shutdown → ready for connections 06:27:42 |
| C2 continuity | equity 1000.1827, cash 994.8884, 5 positions identical; cycles 1077 → 1078 |
| Staging recovery | zone fills hydrated, cooldowns rebuilt from 6 exits, 3 runtimes started |
| Monitor numbering at restart | sample 35 (PID 1466143) → sample **1** (PID 1600705), `critical: []` |

### 3.3 Deployment / recovery drills (disposable copies)

| Drill | Result |
|---|---|
| Rollback with a dirty runtime cache | checkout reached the target SHA; cache preserved |
| Foreign dirty file | refused and left intact (not discarded) |
| Corrupted DB copy recovered from verified backup | identical row counts, funding total and realised P&L; `integrity_check ok` |
| Financial fingerprint of the live DB snapshot | trades 8, `paper_funding` 25, coverage 8, funding total 0.092945338575, realised P&L 4.389099153029 |

---

## 4. Real-evidence report dry run

`tools/v15_final_report.py --no-push --wait-min 0` against the preserved V15
evidence:

```
98 collected · 97 matched · 17 failed · 0 missing · 1 duplicate-slot record
verdict FAIL   (unchanged historical verdict)
```

The regenerated report adds the fixed-window section:

* adaptive: `equity_at_window_open 106.6930587398`,
  `closed_trades_in_window 2`, `realised_pnl_in_window -2.2198123748`,
  window drawdown 2.081 %, `equity_at_window_close 104.4800301248`;
* C2: window equity 996.1801 → 1008.7165 (`+12.5364`), drawdown 0.379 %;
* the cumulative snapshot is a separate, labelled block (6 closed trades,
  +4.389099153 realised).

This is the distinction the V15 report lacked: lifetime performance is no
longer presented as 24-hour performance. The dry run's machine-readable
summary and rendered report are committed at
`research/external_tech/evidence/v16/v15_report_dry_run_summary.json` and
`v15_report_dry_run.md` (no git commit or push was attempted by the dry run).

---

## 5. Behaviour changes an operator must know

1. **Additive DB migration.** Eight nullable columns on `funding_coverage`.
   Applied automatically on the next engine start; rehearsed on SQLite and
   MariaDB; not applied to the live staging DB by this work.
2. **New status `no_settlement`.** Accepted as healthy only with venue proof;
   `unresolved` remains a failure.
3. **Runtime caches untracked.** `data/instrument_metadata.json` and
   `data/funding_schedules.json` are generated; a fresh checkout starts
   without them.
4. **Report timer unchanged.** The unit still invokes
   `tools/v15_final_report.py`; the tool now reads all rotations and verifies
   the push.
5. **Monitoring evidence layout.** `samples/monitor-YYYY-MM-DD.jsonl` is the
   durable acceptance copy; `monitor.jsonl` remains the bounded live view.
6. **Historical coverage rows keep their old `booked_settlements` meaning**
   ("booked in that pass") until the next funding pass after deployment, when
   `booked_total` and the verification columns are populated. The dry-run
   report shows the old rows as-is rather than reinterpreting them.

---

## 6. Residual limitations (honest)

1. **The 24-hour window was not re-run.** V16 corrects and verifies the
   machinery; a fresh multi-hour window is required after deployment before a
   new PASS is claimed. This is the next action, not a completed result.
2. **Host-level package upgrades still restart services.** V16 detects,
   attributes and reports them; it does not prevent Ubuntu from restarting
   units during a glibc security update. A future 24-hour window that overlaps
   an unattended upgrade will still be `FAIL` — correctly, with a named cause.
3. **Funding-cadence changes after a window fail closed.** If a venue changes
   an instrument's interval after the holding window, a zero cannot be
   verified from today's cadence (the window stays `unresolved`). Gate does
   not publish an interval-change timestamp, so Gate relies on observed
   settlements for that cross-check.
4. **`no_settlement` depends on the venue's schedule endpoint.** If the
   endpoint is unavailable, the window fails closed. This is deliberate.
5. **MariaDB migration is rehearsed, not applied.** The live staging schema
   still lacks the V16 columns until the owner approves a deployment.
6. **No production deployment and no real-money trading** were performed or
   evaluated.

---

## 7. Evidence artifacts (committed)

| File | SHA-256 |
|---|---|
| `research/external_tech/evidence/v16/v16_correction_evidence.json` | `8263e07a674837a230ebfee19b484e3a5fde353c35909d2750d421ba29ec22ee` |
| `research/external_tech/evidence/v16/v15_report_dry_run_summary.json` | `96cc87811ada7af03239d9fa3b8a0f39b747e0ca0110d7a604f7a3d324bd29a9` |
| `research/external_tech/evidence/v16/v15_report_dry_run.md` | `a3b9369c205fb97a5a5aec20292ca139d65372fb94b94562131f4a7c7a0bf43d` |

Reproduce the first with
`tools/v16_verify_corrections.py` (add `--skip-network` to omit the public
venue queries, `--skip-drills` to omit the disposable-copy drills).

---

## 8. Attestation

* No staging or production deployment was performed.
* No service was started, stopped or restarted; C2, the staging engine/web,
  the monitor and the seven-day collector were not interrupted.
* The monitoring clock was not reset; the original evidence files were left
  untouched (read-only) and the 24-hour window was not re-run.
* No live database row was inserted, updated or deleted. Drills ran on
  disposable copies; the disposable MariaDB schema was created for the test run
  and dropped afterwards.
* No strategy, risk limit, qualification threshold or `config.yaml` value was
  changed.
* No real-money order was placed.
* All evidence in this document is reproducible with the commands in §2 and
  §3; the raw JSON is committed under
  `research/external_tech/evidence/v16/`.
