# INDEPENDENT MASTER AUDIT — VIZHI EDGE V16.4 system-reliability closure

**Auditor:** independent (not the author of the code)
**Worktree:** `/home/ubuntu/edge-audit-v164` (detached at `8dfdbbb`)
**Interpreter:** `/home/ubuntu/edge-v14/.venv/bin/python` (no `.venv` in this worktree)
**Scope:** V16.4 claims vs. actual source (collector checkpoint/supervisor/unit,
boot verification, funding-worker warm-up, report delivery, retention,
regression suite, docs).
**Constraint observed:** no source edited, no service touched, no deploy; this
report is the only file written.

---

## Verdict

**REJECT (as a “PASS for staging deployment” claim).** The *fail-closed
mechanics* are real and behave correctly in the production path, but **four
headline claims are factually wrong or unsupported** and there are **two latent
false-pass / crash defects** plus a **deployment-pipeline gap** that must be
corrected before the report’s PASS statement can be accepted.

Exact condition to flip to **ACCEPT**:

1. `main.py` must build the engine funding worker with the budgets the report
   advertises, **or** the report must stop claiming “15 s normal / 30 s
   warm-up” (currently the engine uses `budget_s=5.0`, `main.py:309`).
2. The “retry 300 s **>** monitor sample gap” rationale must be corrected (the
   monitor interval is **900 s**, so 300 < 900).
3. `collector_checkpoint` missed-interval accounting must not under-report by 1
   (`collector_checkpoint.py:68`).
4. `status.ready` and the supervisor `restarts` counter must either be made
   meaningful or removed from the advertised surface
   (`funding_worker.py:191`, `collector_supervisor.py:96`).
5. `collector_checkpoint --check` must not return `ok:true` when every run
   failed (`collector_checkpoint.py:63,75`).
6. `boot_verify` funding-coverage freshness (hard 2 h) must be reconciled with
   the funding model’s 26 h evidence age, and the heartbeat parse must not
   `TypeError` on a naive ISO timestamp (`boot_verify.py:138,143`).
7. The two new units must be brought under the standard render/validation
   pipeline and must not carry `StartLimitIntervalSec=0` + `Restart=always`
   with no start limit (`deploy/vizhi-collector.service`,
   `deploy/vizhi-boot-verify.service`).

The **CRITICAL** checks (fail-closed boot verification on each missing fact,
protected-data retention, verified-push delivery record, no strategy/risk/config
change, no fabricated collector runs, no evidence overwrite) **pass**.

---

## What was verified PASS (evidence)

| Area | Result | Evidence |
|---|---|---|
| No strategy/risk/config change in `8dfdbbb` | PASS | `git show --stat HEAD --name-only \| grep -iE "config.yaml|risk|supply_demand|adaptive_strategy|qualification"` → empty |
| No historical evidence overwrite/deletion | PASS | same command with `evidence/v16-[23]|DELETE` → empty |
| No secrets printed by new tools | PASS | grep `secret|api_key|token|password` in the four new tools → empty |
| Retention never proposes protected data for deletion; `--apply` disabled | PASS | probe: `backups_db/evidence_dir/collector_state/reports7d` → `protected`; `rp.main(['--apply'])` → `{"ok": false, …}` rc `2` |
| Delivery record committed only after verified push; CLI requires verification | PASS | `release_report.py:885-921,1009-1014`; `release_git.py:200-210` (`verified = pushed and verification.verified`, content hash equality). CLI `delivery_ok = not delivery or delivery.git.verified`; return 0 requires `git_ok and delivery_ok`; when `git` verified the delivery block always runs |
| Collector checkpoint/supervisor never fabricate a run | PASS | `parse_log` only reads; supervisor writes state, appends nothing to the log |
| Boot verification fails closed on inactive unit / stale collector / corrupt-or-locked DB / stale heartbeat / disabled timer | PASS | `boot_verify.py:113-147`; parametrised tests in `tests/test_v16_4_system_reliability.py::TestBootVerify`; missing heartbeat, unreadable DB, corrupt integrity, disabled timer, inactive service all append to `fails` |
| Boot verification passes the correct interval to the checkpoint | PASS | `verify()` default `collector_interval_s=6*3600` (`boot_verify.py:104`) matches collector `--interval 21600`; `main` passes `--collector-max-age 25200` fresh boundary (`boot_verify.py:172`) |
| Evidence SHA-256 table in `MASTER_ENGINEERING_FINAL_REPORT.md` §9 | PASS | `sha256sum research/external_tech/evidence/v16_4/*` reproduces every hash exactly |
| Committed focused tests | PASS | 103 passed (see §Tests) |

---

## Findings

### HIGH

**H1 — Advertised “15 s normal budget” is not what the engine runs.**
`core/funding_worker.py:52` changes `DEFAULT_BUDGET_S` to `15.0`, and the report
(world-readable in `MASTER_ENGINEERING_FINAL_REPORT.md:48,72,92` and
`FINAL_OWNER_HANDOFF.md:97`) says “15 s normal / 30 s warm-up”. But the engine’s
worker is constructed in `main.py:306-309` with
`budget_s=float((config).get('paper',{}).get('funding_budget_s', 5.0))`, and
`config.yaml` has **no** `paper:` section, so the runtime `budget_s` is **5.0**.
The constant only affects direct `FundingWorker()` calls (i.e. tests).
*Proof:* `FundingWorker(db, service=None, budget_s=5.0)` →
`budget_s=5.0 warmup=30.0 retry=60.0`; `grep '^paper:' config.yaml` → none;
`grep funding_budget_s config.yaml` → none. The deferral fix still *works* in
practice because every fresh `enqueue()` creates a state without `warmed`
(`funding_worker.py:106-110`) so the first attempt is 30 s — but the report’s
“normal 15 s” number is false for the deployed path.
*Fix:* pass the intended budgets from `main.py`/config, or delete the “15 s”
claim and state that the effective first-attempt budget is 30 s with a 5 s
normal remainder.

**H2 — “retry 300 s > sample gap” is arithmetically false.**
`MASTER_ENGINEERING_FINAL_REPORT.md:28,142`, `WORK_PROGRESS.md:425` and the
commit message state the old 300 s retry was “longer than the monitor’s
boundary sample gap”. The monitor interval is **900 s**
(`deploy/vizhi-stability-monitor.service`: `--interval 900`, and
`tools/stability_monitor.py:509` default `900`). 300 < 900, so the stated
mechanism is wrong. The real mechanism (a 5 s budget that re-deferred on every
retry so the row was still deferred across the 900 s sample) is corrected, but
the written justification is unsupported.
*Fix:* restate the root cause as “repeated deferral at a 5 s budget”, not “retry
longer than the sample gap”.

### MEDIUM

**M1 — `collector_checkpoint --check` reports `ok:true` when every run failed.**
`collector_checkpoint.py:63` sets `last = last_ok_run or last_run`, and
`ok = readable and last is not None and not stale` (`:75`) never requires
`last_ok_run`. A log whose only runs have `rc=1` therefore yields `ok:true` and
`--check` exits 0.
*Proof:* probe → `checkpoint(max_age_s=7h)` on a log with two `rc=1` lines:
`ok: True last_ok_run: None gap_s: 3600.0 stale: False`.
*Mitigation:* `boot_verify.verify` *does* fail closed here
(`boot_verify.py:120` “collector has no successful run”), and `--check` is not
wired to any unit today, so this is latent — but it contradicts the tool’s
documented contract (“exit 1 when the last successful run is older than …”).
*Fix:* require `last_ok_run is not None` for `ok` / `--check`.

**M2 — Missed-interval accounting under-reports by one.**
`collector_checkpoint.py:68`: `missed = int(gap // interval_s) - 1`. For the
recorded recovery gap this gives 3 while the true number of skipped 6 h slots is
4 (`floor(90688/21600)=4`). The committed evidence and the report repeat “3
missed intervals” (`collector_state_after_recovery.json`,
`MASTER_ENGINEERING_FINAL_REPORT.md:118`).
*Proof:* probe → `gap=90688s -> missed_intervals: 3 (floor=4)`.
*Fix:* `missed = max(0, int(gap // interval_s))` (drop the `-1`), or document the
convention explicitly and correct the reported number.

**M3 — `status.ready` is not meaningful and has no consumer.**
`funding_worker.py:191` defines `ready = not self._pending`, which is `True`
before any book is enqueued (vacuously “ready”), and `worker.status()` is never
called anywhere (grep for `.status()` on the funding worker and for `ready`
in `main.py` / `tools/stability_monitor.py` → no consumer). The report lists
`status.ready` as a delivered capability (`MASTER_ENGINEERING_FINAL_REPORT.md:72`).
*Fix:* either expose it and gate on “at least one settle has completed since
start” (e.g. `ready = not self._pending and stats['settled'] > 0`), or remove
the claim.

**M4 — Supervisor `restarts` counter never increments.**
`collector_supervisor.py:96` copies `restarts` from the previous state, but the
process exits with the child’s code and systemd restarts it fresh; nothing ever
writes `restarts + 1`. The field is therefore permanently stuck at its initial
value (the committed recovery state shows `restarts: 0`).
*Proof:* `grep -n restarts tools/collector_supervisor.py` → only line 96 (read),
no increment.
*Fix:* increment on start (`restarts = previous.restarts + 1`) or drop the
field so evidence does not imply tracking it does not do.

**M5 — Boot-verify funding-coverage threshold can fail a healthy stack.**
`boot_verify.py:143` fails when `stale_coverage_rows > 0`, where a row is
“stale” if `checked_ms < now − 2 h` (`boot_verify.py:80-82`). The funding model
treats coverage evidence up to **26 h** as valid
(`core/funding_summary.py:COVERAGE_MAX_AGE_MS = 26*3600*1000`). Any book whose
coverage was last refreshed 2–26 h ago (e.g. no settlement work this cycle) will
flip the boot unit to failed on an otherwise healthy system.
*Proof:* probe → healthy stack with `stale_coverage_rows:5` →
`ok: False, fails: ['stale funding coverage rows: 5']`. It passed the
2026-12-13 run only because rows happened to be fresh in that instant.
*Fix:* use the same 26 h model, or check “no row older than the funding
evidence age”, not an ad-hoc 2 h.

**M6 — Boot-verify heartbeat parse crashes on a naive timestamp.**
`boot_verify.py:138` does `(now − datetime.fromisoformat(heartbeat)).total_seconds()`
inside a handler that only catches `ValueError`. A timezone-naive heartbeat
(e.g. any writer using `…isoformat(timespec='seconds')` without tz) raises
`TypeError`, which propagates out of `verify()` and out of `main()`.
*Proof:* probe with `last_heartbeat` naive → `TypeError: can't subtract
offset-naive and offset-aware datetimes`. Current writers use aware UTC
(`main.py:1353`, `tools/paper_forward.py:426`), so this fails **closed** (crash →
non-zero exit) rather than open, but it masks the intended “heartbeat stale”
message and writes no evidence file.
*Fix:* normalise `fromisoformat` to UTC and catch `TypeError`/`ValueError` → add
a `heartbeat` fail.

**M7 — New systemd units bypass the project’s render/validate deployment gate.**
`tools/v14_deploy_check.py:37-39` validates only
`UNITS = (stability-monitor.service, -check.service, -check.timer)` +
`logrotate-stability`; `deploy/install.sh:171` installs only `tradingbot` and
`vizhi-edge-web`. The new `deploy/vizhi-collector.service` and
`deploy/vizhi-boot-verify.service` use **no** `__APP_DIR__/__USER__/__ENV_FILE__/__PYTHON__`
placeholders — they hardcode `/home/ubuntu/edge`, `/home/ubuntu/edge-staging`
and `/home/ubuntu/edge/.venv/bin/python`. They were “installed from
edge-staging/recovery”, i.e. outside the reproducible pipeline, and will not be
re-rendered/validated on the next deploy.
*Fix:* add both units to `UNITS` (convert to placeholders) so the preflight
renders and validates them; otherwise the deployment gate the report leans on
does not cover the recovery mechanism.

**M8 — `Restart=always` with `StartLimitIntervalSec=0` is an unbounded restart
loop.**
`deploy/vizhi-collector.service` sets `StartLimitIntervalSec=0` and
`Restart=always`/`RestartSec=30`. The supervisor exits with the child’s code
(`collector_supervisor.py:118-120`), so a permanently failing collector (bad DB,
bad `--db`, unreadable log path) restarts forever every 30 s with no limit,
flooding the journal and masking the failure. This is exactly the “restart-loop
at boot” risk in the brief.
*Fix:* keep `Restart=always` but set a finite `StartLimitBurst`/
`StartLimitIntervalSec`, or make the supervisor distinguish transient vs
permanent failure. Also note `EnvironmentFile=` has no `-` prefix, so if
`/home/ubuntu/edge-staging/staging.env` is absent the unit fails to start at all
(visible, but brittle).

### LOW

**L1 — `verify()` default `collector_max_age_s=None` skips the staleness check.**
`boot_verify.py:104`. A caller that omits it would pass a 100 h-old collector.
*Proof:* probe with `collector.last_ok_run` 100 h old and default `max_age=None`
→ `ok: True`. The unit always passes `--collector-max-age 25200`
(`boot_verify.py:172`), so production is safe; harden the default.

**L2 — Boot-verify does not check the report timer’s next elapse**, only
`is-enabled`∈{enabled,static} and `is-active`∈{active,waiting}
(`boot_verify.py:147-150`). An enabled+active timer stuck far in the future
passes. Acceptable but worth a next-elapse bound.

**L3 — `release_report.generate` leaves an uncommitted summary.** The final
`dump_json(paths['summary'], summary)` (`release_report.py:921`) runs *after*
the delivery commit and now includes `delivery`, so the working tree is dirty
after a “clean” run; the committed summary still carries `git: null` (the very
ordering the commit claims to fix). The new `delivery.json` is the real proof, so
this is cosmetic, but it re-introduces a dirty evidence tree.

**L4 — Memory/`_completed` cap uses 200 via `while`, fine; no unbounded queue**
found. Retry uses `if key not in self._queue` (`funding_worker.py:369,407`) so
the 300 s→60 s change does not duplicate queue entries. No concurrency
regression observed.

### Unsupported / overstated claims in the reports

- `MASTER_ENGINEERING_FINAL_REPORT.md:118` “90,688 s gap and **3** missed 6-hour
  intervals” — arithmetic is 4 (M2).
- `MASTER_ENGINEERING_FINAL_REPORT.md:72` “`status.ready`” — no consumer,
  vacuous (M3).
- `FINAL_OWNER_HANDOFF.md:97` / `MASTER_ENGINEERING_FINAL_REPORT.md:48` “15 s
  normal” — engine runs 5 s (H1).
- `MASTER_ENGINEERING_FINAL_REPORT.md:28,142` “300 s retry longer than the
  sample gap” — false; gap is 900 s (H2).
- `V16_3_POST_DEPLOYMENT_ACCEPTANCE.md` “C2 and the collector were not touched” —
  true at deploy time, but the doc does not flag that the collector then died at
  the 18:34 reboot; the later V16.4 report contradicts the “no interruption”
  framing only by the sequence of events, not by a false statement. Noted for
  completeness.
- `MASTER_ENGINEERING_FINAL_REPORT.md` §4 “1800 passed … 31 subtests” — this
  matches the committed `full_suite_gated.log` (reproduced verbatim), **but it
  was produced in `/home/ubuntu/edge-v16-4/`, not here, and required MariaDB +
  the UI toolchain** that are not available in this audit window (§Could not
  verify). The focused suites I *could* run pass (below).

---

## Could not verify (and why)

- **Full gated suite (`1800 passed / 3 skipped / 31 subtests`).** Needs
  `STAGING_DATABASE_URL`, `AUDIT_DEFECT_DB_URL`, `AUDIT_NATIVE_DB_URL` (MariaDB)
  and the UI toolchain; none available in this read-only window. I confirmed the
  committed log content and reproduced its exact numbers, but did not
  independently execute it. The log’s paths (`/home/ubuntu/edge-v16-4/…`) differ
  from this worktree.
- **Live systemd state.** Unit files and `vizhi-*` enablement were not
  inspected on the host (no `systemctl`, no service restart permitted). The
  committed `boot_verify.json` and `collector_state_after_recovery.json` are
  self-consistent and their SHAs match the report, but their claims about the
  running host are taken as recorded evidence, not re-measured.
- **Network/push verification.** `verify_remote` was exercised only through the
  local bare-remote test; no real remote was contacted.
- **Deployment path substitution** (`/home/ubuntu/edge` vs this worktree) could
  not be executed; only inspected in the unit text (M7).

---

## Tests run (exact commands and counts)

```text
# Focused regression the brief required
PYTHONPATH=.:tests /home/ubuntu/edge-v14/.venv/bin/python -m pytest \
  tests/test_v16_4_system_reliability.py \
  tests/test_v16_3_settlement_sync.py \
  tests/test_v16_2_missing_evidence.py \
  tests/test_v16_1_audit_remediation.py -q
=> 103 passed, 2 warnings in 34.80s

# V16.4 reliability simulations alone
PYTHONPATH=.:tests /home/ubuntu/edge-v14/.venv/bin/python -m pytest \
  tests/test_v16_4_system_reliability.py -q
=> 18 passed, 5 warnings in 4.18s
```

Adversarial probes (read-only, `/tmp`-style, no repo writes):
- `checkpoint(max_age_s=7h)` on an all-`rc=1` log → `ok: True`, `last_ok_run:
  None` (M1).
- `gap=90688s → missed_intervals: 3` vs `floor=4` (M2).
- boot-verify naive heartbeat → `TypeError` (M6).
- boot-verify `stale_coverage_rows:5` on healthy stack → `ok: False` (M5).
- boot-verify 100 h collector with default `max_age=None` → `ok: True` (L1).
- retention `classify` on backups/evidence/collector/reports7d → `protected`;
  `--apply` → rc `2` (PASS).

`git status --short` after all work: **clean** (no source modified).

---

## Bottom line

The durable recovery *mechanisms* are real: a supervised systemd collector with
a non-fabricating checkpoint, a boot verifier that fails closed on every missing
fact in the production path, a retention plan that cannot delete protected data,
and a delivery record written only after a content-verified push. The regression
tests I could run pass (103 / 103).

But the audit must judge the **claims**, and four of them are wrong
(H1, H2, M2, M3) plus latent false-pass/crash and deployment-pipeline defects
(M1, M6, M7, M8). None is a money- or data-loss bug, and the fail-closed
guarantees hold, so this is not a safety emergency — it is a **truthfulness and
hardening** failure. **REJECT** until conditions 1–7 in the Verdict are met; at
that point the evidence supports ACCEPT.

*End of report. No source was edited; no service was deployed or restarted.*
