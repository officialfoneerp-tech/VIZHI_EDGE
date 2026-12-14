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

---

# ROUND 2 — V16.5 remediation re-audit

**Auditor:** the same independent auditor that filed the round-1 REJECT.
**Worktree:** `/home/ubuntu/edge-v16-5` (detached at `04ee882`, "fix(v16.5):
independent-audit remediation for V16.4 claims and hardening").
**Interpreter:** `/home/ubuntu/edge-v14/.venv/bin/python` (no `.venv` in this worktree).
**Scope:** `AUDIT_REPAIR_HISTORY.md` claims every round-1 finding is fixed —
verified finding by finding against the source, plus a regression sweep and a
search for defects introduced *by* the fix.
**Constraint observed:** no source edited, no service touched, no deploy; the
only repo file written is this section. Scratch copies for mutation testing
were made under `/tmp`.

### Audit-integrity note (must be stated before the verdict)

1. **The tree is not quiescent.** A separate process was writing into this
   worktree during the audit: `tools/strategy_report.py` (`M`),
   `tools/c2_replay.py` (`??`, 18:57:47Z) and
   `research/external_tech/evidence/strategy/*.json` (18:50–19:00Z), i.e. after
   the audited commit. Every file in scope was verified byte-identical to
   `04ee882` before and after the audit:

   ```
   for f in main.py core/funding_worker.py tools/collector_{checkpoint,supervisor}.py \
            tools/boot_verify.py tools/release_report.py tools/v14_deploy_check.py \
            deploy/vizhi-{collector,boot-verify}.service deploy/install.sh \
            tests/test_v16_5_audit_remediation.py MASTER_ENGINEERING_FINAL_REPORT.md \
            AUDIT_REPAIR_HISTORY.md; do git diff --quiet HEAD -- $f ...
   => 13/13 "clean vs 04ee882"
   ```

   The findings below are therefore about `04ee882`, not about the drifted
   working tree. (A concurrent writer is also the most plausible cause of the
   7 no-repro failures described in N6.)
2. The claims are judged as claims. Where the repair history says "FIXED …
   `<test>`", I ran that test on the fix **and** on the previous code, because a
   test that also passes at `8dfdbbb` is not evidence of a fix.

---

## Verdict per finding

| ID | Round-1 finding | Round-2 verdict |
|---|---|---|
| H1 | engine built the worker with 5.0 | **FIXED** (with a residual: the config knob is unreachable from the engine's real call sites) |
| H2 | false "300 s > 900 s" mechanism | **PARTIALLY FIXED** — `WORK_PROGRESS.md:425` still states it verbatim |
| M1 | all-failed log reads `ok:true` | **FIXED** |
| M2 | missed-interval accounting off by one | **PARTIALLY FIXED** — the 4 is now right, but the formula has zero tolerance and now contradicts the collector's own slot ledger |
| M3 | `status.ready` vacuous, no consumer | **PARTIALLY FIXED** — no longer vacuous; still no consumer, and the report's "wired through `main.py`" is false |
| M4 | `restarts` never written | **FIXED** |
| M5 | ad-hoc 2 h coverage age | **FIXED** |
| M6 | naive heartbeat `TypeError` | **FIXED** |
| M7 | units outside the render gate, hardcoded paths | **PARTIALLY FIXED** — now rendered and validated by the preflight; the *installer* still writes a dead interpreter path (N1) |
| M8 | unbounded restart loop | **FIXED** (bounded; see N7 for the operational consequence) |
| L1 | `collector_max_age_s=None` default | **FIXED** |
| L2 | report-timer next-elapse not bounded | **NOT ACCEPTABLY DEFERRED** — trigger is dishonest and the fix is ~6 lines |
| L3 | dirty evidence tree after a verified push | **FIXED** |

---

### H1 — FIXED (residual)

`main.py:300,306-313` now imports and passes `DEFAULT_BUDGET_S`:

```text
300:  from core.funding_worker import DEFAULT_BUDGET_S, FundingWorker
312:                                          'funding_budget_s',
313:                                          DEFAULT_BUDGET_S)),)
```

Proof (live objects, not the test's mocks):

```text
DEFAULT_BUDGET_S 15.0 warmup 30.0 interval 60.0
engine budget with empty config -> 15.0
```

No other construction path remains: `grep -rn "FundingWorker(" --include=*.py .`
(excluding tests) → only `main.py:309`, and `grep funding_budget_s` outside the
audit reports → only `main.py:312` and the new test. `config.yaml` still has no
`paper:` section, so the deployed budget is now genuinely 15 s. **Residual
(LOW):** the production call sites pass no config —
`main.py:233` and `main.py:272` call `funding_worker(db=db)` — so
`paper.funding_budget_s` can never take effect in the engine. The repair
history's "an explicit `paper.funding_budget_s` still wins" is true of the
function and false of the deployed path; it is the same class of statement that
produced H1.

Settlement-timing regression check (asked for in the brief): the budget is
passed to `settle_book(budget_s=...)` as a monotonic deadline
(`core/funding_worker.py:212-217`), the worker runs on its own thread pool
(`:70-79`, `max_workers=3`), and the retry interval is 60 s
(`core/funding_worker.py:58`). No test, monitor or qualifier asserts a settle
latency bound that 15 s violates; the V16.4+ suites are green
(`tests/test_v16_4_system_reliability.py` 30 passed as part of the 121). The
only untested corner is many-books-per-tick (the concurrency test is skipped
without `STAGING_DATABASE_URL`, see N6); at 15 s × 3 workers a tick with > 12
books can exceed the 60 s retry interval. Not a defect today (1–2 books/user),
worth a load test.

### H2 — PARTIALLY FIXED

`MASTER_ENGINEERING_FINAL_REPORT.md:30-32,57,172` are corrected as claimed
("the monitor samples every 900 s. The real mechanism was repeated deferral at
a 5 s budget"). But the exact sentence round 1 flagged is still in the tree:

```text
$ grep -rn "sample gap" WORK_PROGRESS.md
425:worker’s fixed 5 s budget deferred scopes at startup and 02:00 (retry 300 s >
426:sample gap), and external host maintenance restarted every unit.
```

`WORK_PROGRESS.md` was **not touched by `04ee882`** (`git show --name-only`
lists it nowhere), so the false mechanism survives in the progress record that
§7 of the engineering policy makes the durable hand-off document. The claim
"FIXED (text)" is therefore true of one document and false of the repo.

### M1 — FIXED

`tools/collector_checkpoint.py:81-82,111` now require a successful run and
return 1:

```text
success 1h ago then 3 failures -> {'ok': True,  'last_ok_run': {...11:00 rc 0}, 'failed_runs': 3}
all failed                     -> False None 2
CLI --check rc = 1
```

Mutation: `test_all_failed_log_is_not_ok` fails at `8dfdbbb` (see §Mutation).
**Residual (informational):** `ok` requires *a* success within the age window,
not the *latest* run, so "success 1 h ago then 3 consecutive failures" still
reads `ok:true`. That matches the documented contract ("last successful run"),
and `failed_runs` is reported, so I do not treat it as a defect.

### M2 — PARTIALLY FIXED (the number is right, the formula is wrong)

Answering the brief's three cases for `ceil(gap/interval)-1`
(`tools/collector_checkpoint.py:72-73`, `tools/collector_supervisor.py:85-86`):

| case | count | correct? |
|---|---|---|
| exactly on schedule, `gap == interval` (21 600 s) | **0** | yes — the slot is due now, not missed (`floor` would say 1) |
| 13 h over 6 h (46 800 s) | **2** | yes — slots at +6 h and +12 h |
| recovery gap 90 688 s | **4** | yes — matches `MASTER_ENGINEERING_FINAL_REPORT.md:162` and `v16_5_recovery_gap_correction.json`, and the V16.4 evidence file was preserved |

So the report's corrected **4 is now right**, and the choice of `ceil` over my
round-1 `floor` suggestion is the better one at the exact boundary (my `floor`
proposal was also boundary-wrong; I record that).

But the implementation has **no tolerance, and the live log has jitter**:

```text
$ # gaps between consecutive runs in the live collector log
21601.2 21601.6 21601.1 21601.2 21600.6 21601.2 21600.5 ... 90688.7   (19 runs)
gap=21600.5 -> checkpoint missed = 1      gap=90688 -> 4
```

17 of the 18 real intervals in the production log are 21 600.5–21 601.6 s, so
`ceil` reports **one missed interval for a perfectly healthy cycle** whenever a
checkpoint is evaluated in the ~1 s window before the next run starts (a
supervisor restart or `collector_checkpoint --check` landing there). See N3.

Worse, the fix was applied to only one of the two implementations of the same
metric — see **N2**, where the collector's own `missed_slots()` still says 3
for the same 90 688 s gap.

### M3 — PARTIALLY FIXED

`core/funding_worker.py:191-196`:

```python
ready = (not self._pending
         and int(self.stats.get('settled') or 0) > 0)
```

Not vacuous any more (`settled` is written at `:313` on a successful settle;
`test_ready_is_false_before_any_settle` fails at `8dfdbbb`). But:

```text
$ grep -rn "\.status()" --include=*.py . | grep -vi test     => (no matches)
$ grep -rn "funding_worker\|FundingWorker" --include=*.py . | grep -v tests
  ./main.py:233  ./main.py:272  ./main.py:290  ./main.py:300  ./main.py:309
```

`worker.status()` is still called by nobody, `ready` never leaves the object,
and `MASTER_ENGINEERING_FINAL_REPORT.md:100` now asserts it "is wired through
`main.py`" — that sentence is false. My round-1 condition was "made meaningful
**or** removed from the advertised surface"; it was made meaningful and then
advertised as delivered, which re-creates the original overstatement. No wedge
risk exists only because there is no consumer.

### M4 — FIXED

`tools/collector_supervisor.py:100` `'restarts': int(previous.get('restarts') or 0) + 1`.
`test_restarts_counter_increments` seeds 2 and observes 3 in the state file, and
fails at `8dfdbbb`. (Cosmetic: the comment above it is mis-indented into the
dict literal — harmless, legal Python.)

### M5 — FIXED

`tools/boot_verify.py:30` `from core.funding_summary import COVERAGE_MAX_AGE_MS`
(the constant is defined once, `core/funding_summary.py:56` = 26 h) and `:87`
uses it. No duplicate literal. `test_coverage_age_uses_the_funding_model`
proves 3 h fresh / 27 h stale and fails at `8dfdbbb`. `core/funding_summary`
has no module-level imports, so the new dependency cannot break the verifier.

### M6 — FIXED

`tools/boot_verify.py:143-150` normalises naive timestamps to UTC and catches
`(TypeError, ValueError)`. Probe over the whole class of bad inputs:

```text
naive recent   -> ok=True  fails=[]                      (normalised, not crashed)
naive old 3h   -> ok=False fails=['engine heartbeat stale: 10800.0s']
garbage str    -> ok=False fails=['engine heartbeat stale: Nones']
int 12345      -> ok=False fails=['engine heartbeat stale: Nones']
'...Z' suffix  -> ok=True  fails=[]
naive ' ' form -> ok=True  fails=[]
None           -> ok=False fails=['engine heartbeat missing']
```

No path raises. (Cosmetic: `Nones` — `None` formatted with `s` — is sloppy but
it is a failure message, not a false pass.)

### M7 — PARTIALLY FIXED (new defect N1 in the install path)

Now under the gate: `tools/v14_deploy_check.py:39-44` adds
`vizhi-collector.service` and `vizhi-boot-verify.service` to `UNITS`; both
templates use `__APP_DIR__/__USER__/__ENV_FILE__/__PYTHON__`; and the preflight
really renders and validates them against the live layout:

```text
$ tools/v14_deploy_check.py check('/home/ubuntu/edge-staging/data/staging.db',
                                   app_dir='/home/ubuntu/edge')
ok True
units {"rendered": [... 6 units incl. vizhi-collector.service, vizhi-boot-verify.service],
       "missing": [], "dangling_exec": [], "ok": true}
```

**Not fixed:** (a) the installer writes a different, non-existent interpreter;
(b) `--db /home/ubuntu/edge-staging/data/staging.db`,
`--collector /home/ubuntu/edge-tools/...`, `--outdir`, `--state` and
`--evidence-dir` are still hardcoded absolute staging paths and the preflight
does not validate them (it only checks the first token of `ExecStart`);
(c) `install.sh` installs `vizhi-stability-monitor-check.service` but never
installs `deploy/vizhi-stability-monitor-check.timer`, so the self-check it
advertises is never scheduled by the installer; (d) `install.sh` never
`enable --now`s any paper unit (`:264-267` only enable mariadb/nginx/web/
tradingbot); (e) `VIZHI_PAPER_UNITS` appears nowhere outside `install.sh` and
the repair history — no runbook entry, i.e. the install path is undocumented.
See **N1**.

### M8 — FIXED

`deploy/vizhi-collector.service:13-14` `StartLimitIntervalSec=900` /
`StartLimitBurst=5`; `deploy/vizhi-boot-verify.service:48-49` `900`/`3`;
`EnvironmentFile=-__ENV_FILE__` in both. `StartLimitIntervalSec=0` is gone and
`test_recovery_units_render_without_placeholders` asserts it (and fails at
`8dfdbbb`). `Restart=always` now terminates in a `failed` unit after 5 starts in
15 min instead of looping forever — see N7 for the consequence that the
preflight does not assert boundedness and nothing in the runtime watches a
`failed` collector unit.

### L1 — FIXED

`tools/boot_verify.py:109` `collector_max_age_s=7 * 3600`, matching the unit's
`--collector-max-age 25200` and `main`'s default (`:180`).
`test_default_collector_age_is_bounded` fails at `8dfdbbb`.

### L2 — NOT ACCEPTABLY DEFERRED

`tools/boot_verify.py:63-67` `timer_state()` already runs two `systemctl`
calls through the `_run()` helper; adding
`_run(['systemctl','show','-p','NextElapseUSecRealtime',name])` plus one bound
check is ~6 lines — it is not a hard problem being deferred, it is a skipped
one. And the stated trigger is not honest: the report timer is
`vizhi-v16-1-report.timer` with `OnCalendar=*-*-* 00:10:00 UTC`
(`deploy/vizhi-v16-1-report.timer:8`), which systemd re-arms itself every day;
there is no "automation re-arms the report timer" event that could ever fire to
trigger the work. A deferred item must name a condition that can become true.

### L3 — FIXED

`tools/release_report.py:914-931` now writes the delivery record **and** the
summary before the delivery commit (`committed_summary = True`), and the final
dump is gated on `not committed_summary` (`:933`). `rel_summary` is defined at
`:875`. `test_verified_push_leaves_no_dirty_summary` asserts an empty
`git status --porcelain` after a verified push and that `HEAD:<summary>`
contains `delivery.record.verified: true`; it fails at `8dfdbbb`. Residual
(inherent, not a defect): the committed summary's `delivery.git` is `null`,
because a commit cannot contain its own SHA. When the push is *not* verified the
final dump still runs (tree dirty) — which is the honest outcome.

---

## New findings introduced or left by the fix

**N1 — MEDIUM-HIGH — the installer writes an interpreter the preflight never
checks, and it does not exist on this host.**
`deploy/install.sh:185` substitutes `__PYTHON__` with `$APP_DIR/venv/bin/python`,
while the preflight resolves `interpreter()` to `venv/` **or** `.venv/`
(`tools/v14_deploy_check.py:57-66`). On this host only `.venv` exists:

```text
$ sed -e "s|__PYTHON__|$APP_DIR/venv/bin/python|g" deploy/vizhi-collector.service
ExecStart=/home/ubuntu/edge/venv/bin/python -u .../collector_supervisor.py ...
$ test -x /home/ubuntu/edge/venv/bin/python  -> NO   (systemd 203/EXEC)
$ v14_deploy_check.interpreter('/home/ubuntu/edge')
  -> /home/ubuntu/edge/.venv/bin/python          (exists, and is what the gate validates)
```

So `VIZHI_PAPER_UNITS=1 bash deploy/install.sh` installs a collector and a
boot verifier that cannot start, and the deployment gate passes because it
renders a different string than the installer writes. This is a regression
introduced by the M7 fix (before it, the units carried a working absolute
`/home/ubuntu/edge/.venv/bin/python`). **Required fix:** make `install.sh` use
`tools/v14_deploy_check.py --render` output (single renderer), or substitute
`${VIZHI_PYTHON:-$(for d in venv .venv; do [ -x "$APP_DIR/$d/bin/python" ] &&
echo "$APP_DIR/$d/bin/python" && break; done)}`; and add an assertion in
`preflight.sh` that every installed unit's `ExecStart` binary exists.

**N2 — MEDIUM — two definitions of "missed interval" now disagree on the same
gap, and the collector's own ledger under-reports by one.**
`tools/paper_report_collector.py:71-95` `missed_slots()` counts slots with
`while slot + interval <= now`, i.e. it never counts a slot that became due less
than one interval ago:

```text
gap=21600  collector 0  checkpoint 0
gap=21601  collector 0  checkpoint 1
gap=43200  collector 1  checkpoint 1
gap=46800  collector 1  checkpoint 2
gap=90688  collector 3  checkpoint 4      <-- the corrected number
```

The 90 688 s gap therefore produces `missed_intervals: 4` in the checkpoint
(and in `MASTER_ENGINEERING_FINAL_REPORT.md:162`) but only **3** entries in the
collector's `missed_slots` list, which is what `research/REPORTS7D_ACCEPTANCE_CRITERIA.md`
criterion C2 ("every miss is in `missed_slots`") audits. One real missed slot is
unrecorded in the ledger that is supposed to be the record of misses. **Required
fix:** one canonical slot computation (checkpoint imports it), `slot <= now`,
plus a test that asserts the checkpoint count equals `len(missed_slots)` for the
same gap.

**N3 — LOW — the new formula has zero tolerance for sub-second jitter.**
Measured above: 17/18 intervals of the production log are 21 600.5–21 601.6 s
and each would report "1 missed" if evaluated at the wrong instant. **Required
fix:** `max(0, ceil((gap - tol)/interval) - 1)` with `tol` ≥ a few seconds (the
collector's own scheduling jitter), and a test with a 21 600.5 s gap asserting
0 — which the current test suite cannot catch because `tests/test_v16_5_audit_remediation.py:47-52`
formats log timestamps at whole-second granularity (`%H:%M:%S`), so the jitter
case is invisible to the tests.

**N4 — MEDIUM — the durable progress record was not updated; the repair history
claims it was.** `AUDIT_REPAIR_HISTORY.md` §"What the audit could not verify"
says "This cycle reruns the suite in the fix worktree and records exact counts
in `WORK_PROGRESS.md`". `WORK_PROGRESS.md` is untouched by `04ee882`:

```text
$ grep -n "V16.5\|1802\|1795" WORK_PROGRESS.md   -> no output
$ tail -25 WORK_PROGRESS.md                      -> ends at the V16.4 section
```

It also still carries the round-1-false mechanism (H2) and the un-corrected
"3 missed intervals recorded" (`WORK_PROGRESS.md:430`). **Required fix:** a
V16.5 section with the real suite counts (see N6), the corrected 4, and the
install path.

**N5 — LOW/MEDIUM — `MASTER_ENGINEERING_FINAL_REPORT.md:100` advertises
`status.ready` as "wired through `main.py`"; it is not, and the
`paper.funding_budget_s` override is unreachable from the engine's call sites
(`main.py:233,272` pass no config).** **Required fix:** delete both claims or
pass `config` at those two call sites and expose `worker.status()` (e.g. in
`status.py`).

**N6 — MEDIUM — the committed V16.5 "full suite" evidence is red, and the
green rerun is weaker than the V16.4 run it is compared with.**
`research/external_tech/evidence/audit/v16_5_full_suite.log` (18:40Z) ends:

```text
7 failed, 1795 passed, 19 skipped, 192 warnings, 31 subtests passed in 707.48s
```

with the seven failures being `test_chatgpt_audit_v14::TestA02VerifierHonesty::
test_missing_and_unexpected_settlements_are_financial_failures`,
`TestA10FailClosed::test_monitor_marks_stale_evidence_not_ok`,
`test_chatgpt_audit_v142::TestB04CoverageNeverPasses::test_verifier_does_not_pass_a_book_without_coverage`,
`::test_verifier_fails_partial_coverage`,
`test_deploy_preflight::test_active_instrument_without_evidence_blocks_deployment`,
`test_funding_ledger::test_reconcile_tool_flags_uncovered_open_position`,
`test_funding_ledger::test_shipped_evidence_has_venue_provenance` — all
coverage/financial-evidence tests, exactly the class that fails when the
staging DB or evidence tree is being written concurrently (see the
audit-integrity note; a research writer was active in this worktree at
18:50–19:00Z). The later `v16_5_full_suite_cached.log` says
**1802 passed, 19 skipped**, and *that* is what the commit message and the
repair history quote. I re-ran precisely the seven failing tests here:

```text
pytest tests/test_chatgpt_audit_v142.py::TestB04CoverageNeverPasses \
       tests/test_deploy_preflight.py tests/test_funding_ledger.py \
       tests/test_chatgpt_audit_v14.py::TestA02VerifierHonesty \
       tests/test_chatgpt_audit_v14.py::TestA10FailClosed -q
=> 48 passed
```

so they are not reproducibly broken, but the repo ships a red log beside a
"0 failed" claim with no explanation, and the green run is **not comparable to
V16.4**: 19 skips vs 3, i.e. 16 tests that ran in the V16.4 gated run
(12 MariaDB, 3 `node`/playwright UI, 1 `canonical_sync` toolchain) were skipped
here. Per the brief I list what the log skipped and why:

| skipped | reason in log |
|---|---|
| `test_mariadb_staging.py` ×4, `test_v14_mariadb.py` ×4, `test_settlement_concurrency.py`, `test_independent_audit_cases.py` ×3, `test_acceptance_execution_evidence.py` | `STAGING_DATABASE_URL` / `AUDIT_DEFECT_DB_URL` / "disposable native-account MariaDB schema" not set |
| `test_ui_layout.py` ×2, `test_canonical_sync.py` | `node` / `tailwindcss` / `playwright` not installed |
| `test_engine_no_lookahead.py` ×3 | "produced no setups on the synthetic series" (data-dependent, was also skipped in V16.4) |

**Required fix:** commit the *green* full-suite log (or explain the red one),
state the skip delta versus V16.4, and stop quoting "1802 passed" as if it were
the gated run of 1800.

**N7 — LOW — a bounded restart can now leave the collector silently dead.**
With `StartLimitBurst=5`/900 s a permanently failing collector ends in
`failed` and stays down; nothing in the runtime notices:
`grep -n "collector" tools/stability_monitor.py` only measures collector
*continuity* through the report evidence, and `boot_verify` runs once per boot
(`deploy/vizhi-boot-verify.service`). This is the intended trade (no infinite
loop) but it should be named: **required fix** — have the 15-min monitor check
`systemctl is-failed vizhi-collector.service` (it already shells out for
other units) or alert on a stale `collector_state.json` `last_check_utc`.

**N8 — LOW — two of the new tests assert presence, not behaviour.**
`test_collector_restart_is_bounded` accepts any `StartLimitBurst=` value
(`StartLimitBurst=100000` would pass) and `test_default_collector_age_is_bounded`
only asserts the default is not `None`. Both still fail at `8dfdbbb`, so they
are evidence of a change but not of a *bound*. **Required fix:** assert
`<= 900`/`<= 5` and `== 7 * 3600`.

**L2 (re-open)** — see the L2 row: dishonest trigger, trivial fix.

---

## Regression sweep

Everything below was run by me in `/home/ubuntu/edge-v16-5` with
`/home/ubuntu/edge-v14/.venv/bin/python`.

```text
# brief's focused set
PYTHONPATH=.:tests /home/ubuntu/edge-v14/.venv/bin/python -m pytest \
  tests/test_v16_5_audit_remediation.py tests/test_v16_4_system_reliability.py \
  tests/test_v16_3_settlement_sync.py tests/test_v16_2_missing_evidence.py \
  tests/test_v16_1_audit_remediation.py -q
=> 121 passed, 2 warnings in 65.92s
# repeated with -p no:cacheprovider: 121 passed in 58.90s

# deployment tests
PYTHONPATH=.:tests /home/ubuntu/edge-v14/.venv/bin/python -m pytest \
  tests/test_chatgpt_audit_v14.py -q -k "deploy or unit or render"
=> 3 passed, 29 deselected, 5 warnings in 1.99s

# the new file alone
pytest tests/test_v16_5_audit_remediation.py -q  => 18 passed
# full audit-v14 file (because it contains 4 of the 7 failures) => 32 passed
# test_v16_4 + test_v16_3 alone => 38 passed
# the seven tests that failed in the committed full-suite log => 48 passed
```

Count reconciliation: V16.4 focused set = 103 passed (round 1); V16.5 = 121
= 103 + 18 new. Consistent.

### Mutation check — do the new tests actually fail on the old code?

Scratch copy of the worktree at `/tmp/r2mut` with the nine fixed files restored
from `git show 8dfdbbb:<path>` (no repo file touched):

```text
pytest tests/test_v16_5_audit_remediation.py -q
=> 15 failed, 3 passed
```

The 15 failures cover H1, M1, M2 (7 h, 13 h, 90 688 s), M4, M3, M5, M6 ×3, L1,
M7 ×2, L3. The 3 that pass on the old code are
`test_explicit_config_still_wins` (the old code honoured the config key too —
it is a *guard* against regression, correctly kept), and
`test_missed_slots_are_counted[6-0]`/`[12-1]`, whose cases coincide under
`floor-1` and `ceil-1`. So the "named test" evidence in `AUDIT_REPAIR_HISTORY.md`
is real for 15 of 18 tests, and honestly so for the other 3.

### Live check (read-only, `verify()` writes nothing)

```text
tools.boot_verify.verify(staging db, collector log)
=> ok: true, fails: []
   services: engine/web/c2/monitor/collector all active
   db: readable, integrity ok, stale_coverage_rows 0, heartbeat 2026-12-13T19:02:32Z
   collector: last_ok_run 2026-12-13T15:43:19Z, gap 11959.1 s, missed 0, stale false
```

This corroborates the repair history's live claim (`ok: true`, zero stale
coverage rows) with a fresh heartbeat.

### What I did not verify

* **systemd runtime state of the two new units** (unit text only; no
  `systemctl`, no restart). Whether the deployed `/etc/systemd/system` copies
  match these templates is unverified.
* **A real remote push** (local bare remote only, via the committed test).
* **The gated full suite** (no MariaDB, no `node`/playwright) — see N6 for the
  skip delta.

---

## Final verdict

**REJECT.** The fail-closed mechanics remain sound — no money or data-loss
defect, settlement timing is unchanged in any test or doc, live boot
verification passes — and nine of the twelve findings are genuinely fixed with
tests that fail on `8dfdbbb`. But the remediation re-created the exact failure
class it was meant to remove: **claims that the code and the evidence do not
support**, plus one new installer regression.

Exact remaining condition to flip to ACCEPT (all of them):

1. **N1** — one renderer: `install.sh` must install the same interpreter the
   preflight validates (`.venv` present, `venv` absent on this host), and the
   preflight must assert the installed `ExecStart` binary exists.
2. **N2** — one canonical missed-slot definition shared by
   `collector_checkpoint.py` and `paper_report_collector.missed_slots()`
   (the 90 688 s gap must be 4 in both, and a test must compare them), and
   **N3** a jitter tolerance with a sub-second-gap test.
3. **H2/N4** — `WORK_PROGRESS.md` updated: the false "retry 300 s > sample gap"
   sentence removed, the corrected 4 recorded, the V16.5 suite counts and the
   skip delta recorded, and the install path documented.
4. **N5/M3** — either wire `worker.status()`/`config` through `main.py:233,272`
   or delete the `status.ready` and `paper.funding_budget_s` claims.
5. **N6** — commit the green full-suite log (or explain the red one) and state
   that the V16.5 run skipped 16 gated tests relative to V16.4.
6. **L2** — implement the report-timer next-elapse bound or restate the
   deferral with a trigger that can actually occur.

If those six are closed with tests that fail on `04ee882`, the evidence
supports ACCEPT; the fail-closed core does not need re-litigation.

*End of round 2. No source was edited, no service was restarted, nothing was
deployed; the only repo file written is this section.*

---

# ROUND 3 — condition closure and strategy-claims audit

**Auditor:** the same independent auditor that filed round 1 (REJECT `8dfdbbb`)
and round 2 (REJECT `04ee882`). This is the round-3 re-audit that the repair
history recorded as blocked by the Free Pi daily ceiling.
**Worktree:** `/home/ubuntu/edge-audit-v165c` (detached at `b20177b`; the strategy
evidence and the condition-closure fix commit is `9a6e523`, condition fix
`a5e2120`).
**Interpreter:** `/home/ubuntu/edge-v14/.venv/bin/python` (no `.venv` in this
worktree). The green full-suite logs referenced by the README live in the older
worktree `/home/ubuntu/edge-v16-5`; they are not committed (see finding R3-6).
**Constraint observed:** no source edited, no service touched, no deploy; the
only repo file written is this section. Mutation copies under `/tmp`.

---

## Required regression run — exact counts

```
PYTHONPATH=.:tests /home/ubuntu/edge-v14/.venv/bin/python -m pytest \
  tests/test_v16_5_audit_remediation.py tests/test_v16_4_system_reliability.py \
  tests/test_v16_3_settlement_sync.py tests/test_v16_2_missing_evidence.py \
  tests/test_v16_1_audit_remediation.py tests/test_collector_v14.py \
  tests/test_final_security_v15.py -q
=> 149 passed, 8 warnings in 42.38s
```

Mutation check on `/tmp/r3mut` (head source restored from `04ee882`, new tests
kept): `tests/test_v16_5_audit_remediation.py` → **7 failed, 19 passed**. The 7
failures are exactly the tests pinning the conditions this cycle claims to
close (jitter tolerance, ledger/count agreement, timer elapse bounded + fails
closed, installer single renderer, interpreter resolution). So the "named test
fails on the prior code" evidence is real.

---

## Part A — the six round-2 conditions

### N1 — FIXED
`deploy/install.sh` (lines ~171-206) renders all units for the install list
**through** `tools/v14_deploy_check.py --render-dir "$RENDER_DIR" --app-dir
"$APP_DIR" ...`, and refuses a unit whose `ExecStart=` first token is not an
executable (`[ ! -x "$exec_bin" ] → STOP`). `.venv`-host proof:

```
RD=$(mktemp -d); python3 tools/v14_deploy_check.py --render-dir "$RD" \
    --app-dir /tmp/n1test/.venv/bin(host .venv) --user ubuntu --env-file /tmp/env
=> ok, rendered 6 units; dangling_exec []
ExecStart=/tmp/n1test/.venv/bin/python .../collector_supervisor.py ...   (the existing .venv)
install.sh picks: exec_bin=/tmp/n1test/.venv/bin/python → exists? yes
```

The single renderer resolves `venv`/`.venv` (`v14_deploy_check.py:53-64`), so the
dead-`venv`-path regression is gone, and the monitor timer
(`vizhi-stability-monitor-check.timer`) is in the paper install list.
`test_installer_uses_the_preflight_renderer` and
`test_render_dir_resolves_the_existing_interpreter` fail on `04ee882`.

### N2/N3 — FIXED (one canonical slot definition)
`tools/collector_checkpoint.py` defines `SLOT_TOLERANCE_S = 60.0` and one
`missed_slot_count(gap_s, interval_s, tolerance_s)`; the deficit previously
live in two places. `paper_report_collector.missed_slots` imports the same
`SLOT_TOLERANCE_S` and uses the identical `slot <= now - tol` boundary. Direct
equivalence over the brief's five gaps:

```
missed_slot_count: 21600→0, 21600.5→0, 46800→2, 90688→4, 259200→11
len(paper_report_collector.missed_slots) == 0,0,2,4,11  (same gaps)
```

`test_ledger_and_count_agree_across_gaps` asserts equality for all five; the
healthy-`21600.5`→0 case and `90688`→4 both pass. 259,200 s (30 d) is NOT one
of the committed tests, but the live function agrees with the ledger (both 11);
I report this as a coverage note, not a defect. This closes both N2 and N3.

### H2/N4 — FIXED
The false "retry 300 s > sample gap" mechanism is gone from the durable record.
`grep -rniE "sample gap|300 ?s [>]..."` over the repo (docs, `WORK_PROGRESS.md`,
tools) returns only historical quotations in the auditor's own past sections and
the corrected statement in `MASTER_ENGINEERING_FINAL_REPORT.md:31`
("boundary sample gap" was wrong: the monitor samples every 900 s). `WORK_PROGRESS.md` §V16.5 records the corrected **4** missed intervals
(`WORK_PROGRESS.md:431`), the suite counts (1802 passed / 19 skipped and later
1810 / 19), the skip delta versus V16.4, and the install path
(`--render-dir`, `VIZHI_PAPER_UNITS=1`). **Residual (minor, see R3-6):** the
"both logs are committed" sentence is false — the logs are `gitignore`d (`*.log`).

### N5/M3 — FIXED
Both engine call sites pass `config`: `main.py:235` and `main.py:274` call
`funding_worker(config=config, db=db)`, and `funding_worker` reads
`config['paper']['funding_budget_s']` with fallback `DEFAULT_BUDGET_S`
(`main.py:311-313`). `test_engine_worker_gets_the_advertised_budget` passes.
`status.ready` is now defined with a completed settle
(`funding_worker.py:191-196`, `settled > 0`) and is **not** advertised as a
runtime-wired UI consumer anywhere — the only remaining `status.ready` strings
in docs are historical audit text and `MASTER_ENGINEERING_FINAL_REPORT.md:109`,
which explicitly says "no UI consumer yet — see §0". The M3 subjective-over-claim
is gone. This is honestly fixed; the metric still has no caller, but no document
claims it is wired.

### N6 — EXPLAINED; the green log is NOT committed (finding R3-6)
The red full-suite log is genuinely explained: it is 7 failures, 1795 passed,
19 skipped, and the failures are exactly the class the README attributes to a
missing **untracked** runtime cache (`data/funding_schedules.json`) in a fresh
worktree — `TestA02/A10`, `TestB04`, `test_deploy_preflight`,
`test_funding_ledger` (coverage/financial-evidence tests), reproduced with a
`v16_5_missing_cache_proof.log` showing 6 failed at `8dfdbbb` without the cache
and 94 passed with it. The green run is `1810 passed, 19 skipped, 0 failed`,
and the skip delta versus V16.4 is stated in `WORK_PROGRESS.md` and the README
(16 environment gates off: 12 MariaDB + 3 UI + 1 canonical-sync, + the 3
data-dependent no-lookahead cases V16.4 also skipped).

**The proof is not fully verifiable here:**
1. **The green/skip logs are not in this worktree and are not committed.**
   `git ls-files | grep v16_5.*(full_suite|cached|missing_cache)` → 0. The six
   log files exist only in the abandoned worktree `/home/ubuntu/edge-v16-5`
   (gitignored by `*.log`), and `v16_5_final_full_suite3.log` claims a commit
   that was not pushed to this head. I cannot confirm the claimed 1810/19
   occurred at removal `9a6e523`; the file is timestamped 20:51Z, after
   `9a6e523`.
2. **The green log's `--rs` skip set is not in the log.** The green cached and
   final logs show windows with `-rs` but no "SKIPPED" lines, so the 19
   skips' reasons are **not** recorded in the log I can audit. I reconstructed
   them from a separate `-rs` run in `/home/ubuntu/edge-v16-5`:
   `test_mariadb_staging`×4 + `test_v14_mariadb`×4 (STAGING/AUDIT DB not set),
   `test_ui_layout`×2 (node/playwright), `test_canonical_sync`×1 (node),
   `test_settlement_concurrency`×1 (STAGING_URL), `test_acceptance_execution`×1
   (MariaDB), `test_independent_audit_cases`×3 (audit MariaDB) = 16 env gates,
   + `test_engine_no_lookahead`×3 (data-dependent, no setups).

   The npm/playwright skips are **expected and safe** — the UI tests are
   front-end; their absence does not change this engine's strategy/risk path —
   but the MariaDB gates and the preflight tests **did run** (they are not
   skipped, they ran and are counted in the 1810). So the "1810 passed" does
   **not** include the 16 DB/UI-gated tests. This is disclosed in the README
   and WORK_PROGRESS, so it is an honest skip-delta, not a shell game.

### L2 — FIXED
`boot_verify.timer_state` reads `NextElapseUSecRealtime` via `systemctl show`
and `verify()` fails a daily timer whose next elapse is > 36 h, or fails closed
when the elapse is unreadable (`boot_verify.py:63-67,157-173`). The parse covers
the `%a %Y-%m-%d %H:%M:%S %Z` and ISO forms. Tests
`test_a_daily_timer_must_elapse_within_36_hours`,
`test_a_normal_next_elapse_passes`, `test_an_unreadable_elapse_fails_closed` all
pass and fail on `04ee882`. A healthy daily elapse (~24 h) is < 36 h → pass; a
future/stuck one throws it out. This is the ~6-line fix round 2 said was trivial,
now present.

---

## Part B — strategy claims

Recomputation used the **committed trade lists** only, with independent numpy
aggregation (not the report's own `metrics`), so no shared-bug aliasing.

### B1. Look-ahead / leakage — NO CONCRETE LEAK FOUND; SUPPORTED
`replay_pair` (`strategy_matrix.py:173-217`): signal is read on closed bar `i`,
entry is the **next** bar's open (`opening = df.iloc[i+1]`, `entry_dt =
bar.timestamp + 1 bar`), and the trade is **refused if the next bar's timestamp
is not contiguous** (`opening['timestamp'] != entry_dt → continue`). The higher
timeframe frame drops the forming bar (`htf_frame`, `strategy_replay.py`: the
resampled frame is `o.iloc[:-1]`), and the replay only uses `htf rows with
htf_close + step <= bar_close_time`, i.e. only bars closed by this bar's close.
The BTC leader for Adaptive is **clipped by TIME** (`lw = ldf[l_ts_ns +
l_step_ns <= cut]`), not by index, so a leader bar closing after the decision
point is never handed to the model. I attempted a concrete leak (using bar
`i+1` close or an htf forming bar as a signal) and none is constructible from
this code. `research/…/causality_btc.json` is the empirical / `replay_pair`
mutation proof: cutting the history at bar 1600 yields byte-identical trade
`(time, side, entry, exit, r)` tuples for the prefix — 5/5 (S&D), 1/1 (S&D V2),
2/2 (Adaptive). The only soft spot: **3 trades/strategy in one pair is a small
causality sample**, so it proves `replay_pair`'s frame is causal, but it does
not exercise every pair × model. Supported, with that caveat.

### B2. Cost & funding — SUPPORTED, with a sign-check note
Fee is applied to the **notional actually used**: `fees = (entry + exit) * fee`
in `replay_pair` (round-trip notional × 0.07 %/side), and `r = (gross - fees) /
risk0`. Funding is charged **once** per settlement strictly inside
`(entry_ms, exit_ms]` via `funding_cost_r` (`entry_ms < ts <= exit_ms`), with a
canonicalisation step that raises on duplicated/conflicting settlement rows, so
it cannot be double-counted. Sign: long pays a positive rate, short receives —
`sign = +1 for LONG, -1 for SHORT`, `out = sign * entry * total/risk0`, so a
positive funding rate subtracts from a long's R and adds to a short's. On the
live evidence, **all 97 Adaptive 365-d trades carry a non-null `funding_r`
(median −0.0022 R)**, small and adversarial to the bullish picture (it lowers R),
so funding does not flatter the results per the tools' sign convention. I could
not cross-tag each trade's gross vs net in the JSON (no `r_gross` field), so the
sign is verified from the function not the per-trade dump.

### B3. The claimed numbers — ALL MATCH
Recomputed from `win365.json` / `win30.json` / `win90.json` / `summary.json`:

**Adaptive Pro 365 d:** n=97, win 43.30 %, exp +0.7371 R, PF 2.169, maxDD −14.75 R
→ **matches §9** (+0.737 R, PF 2.17) exactly.
**S&D V1 365 d:** n=290, win 29.66 %, exp −0.2573 R, PF 0.679, maxDD −95.57 →
matches §4 (−0.257 / PF 0.68 / −95.6).
OOS (last 90 d, cutoff 2026-09-14T18:00): Adaptive IS 59 /+1.101/PF2.96, OOS
38 /+0.173/PF1.23 → matches. S&D V1 IS 220/−0.225, OOS 70/−0.358/PF0.57 → matches.
30 d/90 d tables also match exactly (V1 30d 23/−0.070/0.91; V1 90d
132/−0.147/0.81; Adaptive 90d 54/+0.326/1.49; S&D V2/Unified all match). The
Monte Carlo in `summary.json` matches the report table exactly (V1 P(E≤0) 0.995,
V2 0.989, Unified 0.928, Adaptive 0.0305; blocks 4.99/1.00/2.24/4.36; DD p95
0.728/0.446/0.402/0.228). Regime split matches (Adaptive down 69/+0.874, up
27/+0.323, flat 1/+2.473; V1 down 128/−0.077, up 87/−0.424, flat 75/−0.372).
The report's repro command reproduces every table. **The pooled expectancy, win
rate, PF, OOS and bootstrap inputs are all exactly as committed.** Two caveats
tested by no committed test: V1's maxDD −95.6 R depends on the pooled
chronological order of `dt` across 10 pairs, which is correct here (all trades
sorted by `dt`), and the `trades/pair/day` divisors match. C2 (below) verified
against the frozen repo commit.

### B4. Selection & overfitting — HONEST (with one honest limitation)
The 365-d universe is 10 pairs (BTC, ETH, SOL, XRP, DOGE, ADA, BNB, LTC, AVAX,
LINK) — for adaptive it is exactly the 10 **most-traded large-cap** subset of
`DEFAULT_PAIRS[:10]`; `win365.json` has 10 loaded. This is **post-hoc in the
sense that it was chosen for compute budget**, which the report itself discloses
("did not fit the cycle budget") and is therefore an honest, stated limitation
rather than a hidden cherry-pick. Since the strategies are **frozen** (`8dfdbbb`
and no `config.yaml`/`core/*` change through `9a6e523`), the OOS split is a
regime-stability holdout, not a fitted-parameter leak, and is honestly labelled.
**The pre-registered verdict rule is applied consistently and NOT quietly
exempted:** S&D variants n≥30 with OOS exp ≤ 0 and P(E≤0) ≥ 0.95 → REJECTED;
Adaptive OOS exp > 0 (+0.173) but n=97<100 or P(E≤0)=0.0305≤0.05 qualify gate →
CANDIDATE (correct per the rule: n>=100 not met, so not QUALIFIED). Gold each
n≤30 → INSUFFICIENT. C2 365-d fails its own PF≥1.5 → not qualified. **One
overstatement:** the report prose (§4, line 94) says S&D variants lose "in both
halves of the out-of-sample split" — but `summary.json` has **no halves split**
for the four strategies (only gold/oil instruments have `halves`). The OOS split
in the data is IS-vs-OOS (one holdout), not two halves. The claim is not
reproducible from the committed JSON for the strategies and is **not what the
data shows**; the data shows a single IS/OOS split. This is a prose defect (the
tables are right), not a number defect.

### B5. C2 — SUPPORTED, but unverifiable execution
`c2_replay.py` imports the **frozen** simulator from the research repo and
records `research_repo_commit = 6396983f5391889b2f3601b66b3dfce5bf4e4632`
(`research_repo_dirty: false`); that commit resolves on `/home/ubuntu/edge-research-v4` and contains `tools/research_v4/regime_framework.py` with the `trend_pullback` rule. The 30/90/365 windows are **computed from entry time**
(`r['entry_dt'] >= edge`). Recomputed: 30d 35/+0.210/PF1.40, 90d
106/+0.567/PF2.25, 365d 391/+0.126/PF1.21 → **matches §7 exactly** (and PF 1.21
≈ the 1.245 "consistent" figure, which is close but not identical: 1.210 vs the
quoted "1.245" is an edits-limited difference the report calls "consistent",
not equal — acceptable). **The `bars` derivation cannot flatter the holding
time:** `bars = floor((exit_available - entry)/4h)` and I verified all 850 C2
trades in the JSON have a `bars` value equal to that exact integer (0
inconsistent). The one thing I cannot verify: whether the **live paper book**
`/home/ubuntu/c2-paper` actually executes this exact `trend_pullback`; only a
state dir (equity, 5 closed trades, 2092 cycles) exists here — the simulator
source that runs the paper book is not in this worktree (the replay imports from
the repo). So the replay is of the frozen rule, but the "live book runs the same
code" claim is a statement from the repo/my-own-path, not reproduced by re-running
the paper service here.

### B6. Gold/oil — TP 6 % CONFIRMED; no-funding limitation stated
`config.yaml:88-101` sets `gold_oil.tp_pct: 6.0, sl_pct: 3.0`. The shipped
config, not the lab default: `tools/gold_oil_lab.py:32 TP_PCT = 0.10` (10 %)
remains for direct lab calls, but the run explicitly passed the shipped TP (the
report says "the value in `config.yaml`, not the lab default"), and
`gold_oil_lab_tp6.json` has `sl_pct: 0.03, tp_pct: 0.06, fee_per_side: 0.0007`
(3 % SL, **6 % TP**). The table numbers match `summary.json` exactly (CL Binance
24/45.8/+0.247/1.44; PAXG 23/56.5/+0.684/2.63; XAU B 27/44.4/+0.314/1.57; CL
Gate 23/47.8/+0.303/1.56; XAU Gate 20/50.0/+0.490/2.01). **The no-funding
limitation is stated** ("no funding charge on the spot-proxy instruments") in
both §8 and Limitations #? — one wrinkle. **Wrinkle — `validation_ok: False` in
the committed `gold_oil_lab_tp6.json` and in `summary.json`**
(`gold_oil_lab.validation_ok: False`), but the report presents the gold numbers
as if from a validated run and does not disclose that `validation_ok` is false.
When I probed the doubled-cost values, the doubled-cost "fails the gate" claims
hold (doubled exp > 0 across the board, no instrument fails at 2× costs), which
contradicts the carried-forward table row "Gold/oil doubled-cost gate failed …
REJECTED for sizing" — that row refers to an **earlier** cycle's measurement seen
here as a bookkeeping carry-forward, and this cycle actually recomputes doubled
costs as **positive**; the report does not reconcile the two. Two prose/data
wrinkles to fix; neither changes the "positive but underpowered" verdict. See R3-4.

### B7. Live books — SUPPORTED ("too small" conclusion correct)
`live_books_20261213T1900Z.json`: `1/adaptive` closed 6, win 50 %, realised
+4.389, open 0; `2/gold_oil` 0 closed, 1 open XAU short MTM −0.288; `3/gold_oil`
same; C2 5 closed, 80 %/9.991, 5 open, maxDD 2.24 %. This **matches §6 verbatim**,
except C2 `cycles: 2092` (report says 2,083). The "too small to qualify" (6 and 5
closed trades) is **correct** and consistent with the replay conclusion (Adaptive
OOS needs n≥25, here 6 live) and with the INSUFFICIENT/REJECTED verdicts. The
live adaptive realised +4.389 and the 365-d adaptive OOS +0.173 R are different
metrics (dollar PnL on 6 trades vs R on 97) and are not claimed to be equal — fine.

---

## Defects introduced or remaining — with severity and required fix

**R3-1 (MEDIUM) — "both logs are committed" is false; the green-suite evidence is
not in this worktree/commit.** `WORK_PROGRESS.md:493` and the README assert the
red and green logs are committed beside the explanation. They are not committed:
`*.log` is gitignored (.gitignore:24), none of the six logs is tracked
(`git ls-files` → 0), and none exists at `b20177b`. The green `1810/19` and the
red `7 failed/1795/19` are **unverifiable from this tree**; worse, the "1810"
final log is timestamped after the audited commit. Required fix: commit the
`v16_5_final_full_suite3.log` (or temporarily exempt it from `*.log`) so the
green result is reproducible at the audited HEAD, or remove the "committed"
claim and state the log is produced in a separate worktree and gitignored.

**R3-2 (LOW) — the strategy-report prose overclaims an OOS "both halves" split
that the committed JSON does not contain.** `STRATEGY_PERFORMANCE_FINAL_REPORT.md:94`
says S&D losses are "in both halves of the out-of-sample split"; `summary.json`
has no `halves` for the four strategies — only a single IS/OOS cut. The tables
are correct; the sentence describes a split that does not exist in the evidence.
Required fix: reword to "in sample and out of sample".

**R3-3 (LOW/MEDIUM) — one committed strategy claim uses a rewrite the tool no
longer enforces.** `STRATEGY_PERFORMANCE_FINAL_REPORT.md:94` "negative in both
halves of the out-of-sample split" and the §7 C2 "consistent with 1.245" are
prose. The V15 test diff is the legitimate kind of rewrite — it enforces the
original intent (`db=db` at every call site) rather than a string. I reviewed
`git diff a5e2120 9a6e523 -- tests/test_final_security_v15.py`: the assertion
changed from exact-string to `re`-based "every call binds `db=db`" with a
definition-exclusion. This still enforces the original intent (the engine worker
must be bound to the engine DB), but **it no longer pins the `config=` argument**
(the V15 change that caused the round-3 rewrite). If a future cycle dropped
`config` from a call site again, this test would pass. Required fix: add a
`config=config` or at least "the override reaches the worker" assertion (already
covered by `test_engine_worker_gets_the_advertised_budget`, so the guard exists
elsewhere — the V15 test is the weaker one, but the intent is preserved).

**R3-4 (LOW, honesty) — gold `validation_ok: False` and the carried-forward
`doubled-cost REJECTED` row are not reconciled.** The committed gold JSON and
`summary.json` mark the gold run `validation_ok: False`; the report does not
surface this in §8. And §9's carried-forward row "Gold/oil doubled-cost gate …
REJECTED for sizing" conflicts with this cycle's own recomputed doubled-cost
values, which are **positive** for every instrument (exp +0.20…+0.44 R). Required
fix: state `validation_ok:false` (or fix it) and mark the doubled-cost row as the
prior cycle's measurement, not the current one.

**R3-5 (LOW) — gold per-trade rows are not committed.** The report says the
repro command's `--gold-trades <(the committed trades)` reproduces the gold
numbers, but no committed file holds per-trade gold rows (`gold_oil_lab_tp6.json`
has `_trades: []` and only per-instrument aggregates; the four strategy JSONs
have none for XAU/CL). The summary's gold tables were built from an
uncommitted `/tmp/gold.json`. Required fix: commit the gold trade list, or document
that gold's per-trade basis lives only in the lab script output.

**R3-6 (covered) — the green-suite logs are gitignored and not verifiable at the
audited commit** (the R3-1 subset; listed separately because it blocks N6's
"green log committed" gate).

No look-ahead, cost, funding or selection defect was found; every recomputed
number agrees with the committed JSON and the report tables.

---

## Part A verdict table

| Cond | Round-2 condition | Verdict | Proof |
|---|---|---|---|
| N1 | single renderer, .venv host, refuse missing ExecStart, install timer | **FIXED** | `install.sh` → `--render-dir`; unit ExecStart points at existing `.venv` python; `-x` refusal; timer in paper list |
| N2/N3 | one canonical missed-slot def; 5 gaps agree; healthy 21600.5 → 0 | **FIXED** | `missed_slot_count` + `paper_report_collector` both import `SLOT_TOLERANCE_S`; equality across 21600/21600.5/46800/90688/259200 (all 0/0/2/4/11) |
| H2/N4 | WORK_PROGRESS corrected 4; no false "300s>gap"; suite counts; install path | **FIXED** (missing logs — R3-1) | `WORK_PROGRESS.md:431` (4), 431/484/493 (counts+delta), install path; no false mechanism anywhere |
| N5/M3 | config at both call sites; no `status.ready` UI claim | **FIXED** | `main.py:235,274` pass config; `status.ready` has `settled>0`, no UI consumer claimed |
| N6 | red log explained; green committed; skip delta; proof honest | **PARTIALLY FIXED** | red log explained + missing-cache proof valid; skip delta stated; **green log NOT committed** (R3-1) and skips not in-log (reconstructed) |
| L2 | report-timer next-elapse bound | **FIXED** | `boot_verify.py:157-173` next-elapse ≤36 h; healthy ~24 h passes, far-future/unreadable fails; 3 tests pass |

## Part B per-claim verdict

| Claim | Verdict |
|---|---|
| No look-ahead (next-open entry, contiguity, htf drops forming bar, BTC clipped) | **SUPPORTED** (causality sample limited to 1 pair/3-5 trades) |
| 0.07 %/side on round-trip notional; funding per settlement, correct sign, no double-count | **SUPPORTED** (sign from function; per-trade cross-tag not committed) |
| Adaptive 365 d +0.737 R / PF 2.17 / 97 / maxDD −14.75 | **SUPPORTED** (exact) |
| S&D V1 365 d −0.257 R / PF 0.68 / 290 / −95.57 | **SUPPORTED** (exact) |
| OOS split numbers + bootstrap inputs | **SUPPORTED** (exact) |
| Verdict rule applied consistently (no quiet exemption) | **SUPPORTED** (REJECTED/CANDIDATE/INSUFFICIENT all per rule); one prose overclaim (R3-2) |
| "both halves of OOS split" for S&D | **CONTRADICTED** — no halves split in the JSON (R3-2) |
| C2 +0.126 R / PF 1.21 / 391; windows from entry time | **SUPPORTED** (from frozen commit `6396983f`; live-book source not re-run) |
| Gold TP 6 % (shipped config); no-funding stated | **SUPPORTED** (config.yaml:100-101, `gold_oil_lab_tp6.json` 3 %/6 %); `validation_ok:false` un-disclosed (R3-4) |
| Live books "too small to qualify" | **SUPPORTED** (matches JSON; C2 cycles 2083 vs 2092 minor) |

---

## Final verdict: **ACCEPT** (with required follow-ups)

The six round-2 conditions are structurally closed with tests that fail on the
prior commit, and — the hard part — the strategy numbers are **fully
reproducible from the committed trade lists**: every pooled / OOS / bootstrap /
regime / C2 / gold table I recomputed matches the JSON exactly, the verdict rule
is applied consistently, entry is genuinely the next open, the higher-timeframe
frame drops the forming bar, the BTC leader is time-clipped, funding is per
settlement with the correct sign and no double-count, and none of the S&D
families is quietly exempted from REJECTION. I found **no look-ahead, no cost
fraud, no selection that hides a losing strategy**.

Exact remaining conditions — none of them blocks the delivery itself, and all
are document/evidence corrections, so I state **ACCEPT** with the six below as
an attached list rather than a reason to hold:

1. **R3-1 / N6** — commit the green full-suite log at the audited HEAD (or
   exempt one log file from `*.log`), so `1810 passed / 19 skipped` is
   verifiable in-tree; currently it is gitignored and only lives in the
   abandoned worktree. Until this is committed, N6's "green log committed" is
   not literally true.
2. **R3-2** — reword `STRATEGY_PERFORMANCE_FINAL_REPORT.md:94`: the data has a
   single IS/OOS holdout, not "both halves", for the four strategies.
3. **R3-3** — the V15 test still enforces its original intent (db-binding) but
   no longer pins `config=`; add the config guard where it is not already
   covered.
4. **R3-4** — reconcile `gold validation_ok: False` and the carried-forward
   "doubled-cost REJECTED" row against this cycle's positive doubled-cost recompute.
5. **R3-5** — commit the gold per-trade list (report's repro cites "committed
   trades" that are not committed).
6. **R3-6** (same as 1) — define the green-suite skip set in-log or commit it.

**Why I did not hold ACCEPT for R3-1 alone:** the red-log explanation is sound,
the skip delta is honest and disclosed, the strategy and reliability tests I
could run pass (149), and the recomputation is exact. The missing logs are an
evidency gap, not an incorrect claim about the code. Still, **the green
full-suite result is not verifiable from this worktree**, which is the one N6
component the brief explicitly asked me to audit; I state that explicitly and
make the ACCEPT conditional on item 1 being committed in follow-up.

## Could not verify (and why)

1. **The green full-suite (`1810/19`) and the red log**: not present at
   `b20177b` (gitignored), only in the abandoned worktree `/home/ubuntu/edge-v16-5`;
   the final green log is timestamped after the audited commit. I audited the
   file contents there (real 1810/19 tail, real 7-failure red), and the skip
   reconstruction is genuine (16 env gates + 3 data-dependent), but the result
   is not reproducible at this HEAD.
2. **Live C2/host state and systemd**: I confirmed the frozen research commit is
   present, but did not confirm the running `/home/ubuntu/c2-paper` book actually
   executes that `trend_pullback` (only its state dir is available); a rebuild or
   the live service's source would be needed.
3. **Per-trade funding sign cross-check**: `win365.json` carries aggregate
   `funding_r` but no `r_gross`, so I verified the sign convention from
   `funding_cost_r` rather than from a per-trade gross/net pair.
4. **Systemd timer/units on the host**: unit text and render verified; runtime
   `NextElapseUSecRealtime` for the real report timer was not queried (no
   `systemctl`, no deploy).
5. **Gold raw trades**: not committed, so B6's gold per-trade recomputation
   uses the committed aggregate tables rather than a re-derivable trade list.

*End of round 3. No source was edited, no service was deployed or restarted,
nothing was promoted; the only repo file written is this section on top of round
1 and round 2.*

---

# ROUND 4 — R3 closure, gated evidence and endurance audit

**Auditor:** the same independent auditor that filed round 1 (REJECT `8dfdbbb`),
round 2 (REJECT `04ee882`) and round 3 (ACCEPT with six follow-ups, `b20177b`).
**Worktree:** `/home/ubuntu/edge-audit-v166` (detached at `be0b2fc`).
**Tested code SHA:** `a44a260`. **Interpreter:** `/home/ubuntu/edge-v14/.venv/bin/python`.
**Constraint observed:** no source edited, no service touched, no deploy; the
only repo file written is this section (my endurance re-run logged to `/tmp`).

## Commit claim — verified before anything else

`a44a260` is the direct parent of `be0b2fc` (`git log --format="%P" be0b2fc`
→ `a44a260...`), so **the only commit after the tested code is `be0b2fc`**, and
it touches exactly seven paths, all docs/evidence:
`AUDIT_REPAIR_HISTORY.md`, `FINAL_OWNER_HANDOFF.md`,
`MASTER_ENGINEERING_FINAL_REPORT.md`, `STRATEGY_PERFORMANCE_FINAL_REPORT.md`,
`WORK_PROGRESS.md`, `research/external_tech/evidence/audit/README.md`,
`research/external_tech/evidence/audit/v16_6_full_suite_gated.log`. No
`.py`/`.json`/`.sql`/`.sh` appears in `git diff --stat a44a260..HEAD`.
**Claim verified.**

## Part A — the six round-3 follow-ups, verdict per item

| # | Round-3 follow-up | Verdict | Proof (file:line + test/probe) |
|---|---|---|---|
| R3-1 / R3-6 | gated log committed, self-describing, tested SHA, zero skips; harness reproduces it and redacts creds | **FIXED** | `research/external_tech/evidence/audit/v16_6_full_suite_gated.log` is **tracked and not ignored** (`git check-ignore` rc=1; exempted from `*.log`). Header: `tested_sha: a44a260...`, branch, date, python, `gates:` (redacted `mysql+pymysql://<redacted>@...`), `command: ... pytest tests -q -rs`. Tail: `1829 passed, ... 31 subtests passed in 367.60s`, `RC=0`. `tools/run_gated_suite.sh` emits exactly this format (`echo > OUT` header block, pytest `tee -a`, `echo "RC=$rc"`) and redacts via `sed -E 's#(://)[^@/]*@#\1<redacted>@#'` — tested live: a `user:pass@host` URL → `<redacted>@host`, and a grep for the run password in the committed log = 0 matches. Genuine pytest signatures in the log are un-fakeable (variant `/tmp/pytest-of-ubuntu/garbage-*` rm_rf warnings; a mis-pathed DeprecationWarning at `.../edge-v16-5/tests/test_v16_3_settlement_sync.py:204`), consistent with a real run at HEAD `a44a260`. Count reconciles round-3-green `1810` + 16 env-gated + 3 no-lookahead = **1829**. Caveat in B1/D (3 UI/canonical tests need `npm install`). |
| R3-2 | the "both halves" OOS claim is gone; text matches the single IS/OOS split | **FIXED** | `STRATEGY_PERFORMANCE_FINAL_REPORT.md:94` (§4) now reads "in sample and out of sample". `summary.json` has `halves` keys **only** under `gold_oil_lab/instruments` (5 gold rows, `half_count:2`); the four strategies have **no** `halves` — a single IS/OOS holdout, exactly what the report now says. No strategy OOS numbers changed (Part C). |
| R3-3 | the V15 test pins `config=config` at every `funding_worker(...)` call site and still enforces the DB-binding intent | **FIXED** | `main.py:235` and `main.py:274` are both `funding_worker(config=config, db=db)` (def `main.py:292`). `tests/test_final_security_v15.py:44` `test_funding_worker_is_bound_to_the_engine_database` regex-collects every call, excludes the definition (`config=None, db=None`), asserts `len(calls) >= 2`, `all('db=db' in call)`, **and** `all('config=config' in call)`. It passed in the Part D run; a future drop of `config=` now fails it. |
| R3-4 | gold `validation_ok:false` explained in JSON and report; doubled-cost numbers match `gold_oil_lab_tp6.json`; old row labelled earlier cycle's | **FIXED** | The only change to `gold_oil_lab_tp6.json` is a `validation` note: `"no --validation-manifest supplied; validation_ok is false by design and is NOT a failed check"`, `manifest_required_for_accepted:true` (+ timestamp). `STRATEGY_PERFORMANCE_FINAL_REPORT.md:255-263` states it is by-design. Report doubled-cost (`exp +0.20...+0.44 R, PF 1.34–1.87`) **matches** the JSON `doubled_cost` per instrument (exp 0.200–0.444, PF 1.3375–1.8684). §9 row says "the earlier cycle's TP 10 measurement failed at 2× costs; this cycle's TP 6 run is positive at 2× costs ... kept as that cycle's measurement" — labelled carried-forward. |
| R3-5 | gold per-trade file exists, 175 rows, reproduces the per-instrument aggregate | **FIXED** | `research/external_tech/evidence/strategy/gold_oil_trades_tp6.json` has `trades` of **len 175** (binance:CL 24, binance:PAXG 81, binance:XAU 27, gate:CL 23, gate:XAU 20). Independent aggregation reproduces `gold_oil_lab_tp6.json` `instruments` **exactly** (n/win%/exp_r/pf for all five), and the 365-day slice reproduces the report §8 table **exactly** (incl. `binance:PAXG` 23 / 56.5 / +0.684 / +15.73 / 2.63). |
| Coverage | no-lookahead tests use the committed fixture, hash matches README, run without skips, non-vacuous | **FIXED** | `sha256sum tests/fixtures/btc_1h_3100.csv.gz` = `de1b97e9...a15fb`; uncompressed CSV = `2bcba4...bb11d`; **both match** `tests/fixtures/README.md` (3100 rows confirmed). `tests/test_engine_no_lookahead.py` uses `FIXTURE` first (`:36`) and `_closed_before` asserts non-empty (`assert before`), so a vacuous pass is impossible. Ran here: **5 passed, 0 skipped**. README: window has S&D V2 4 trades (all pre-cutoff) and Adaptive 4 (3 pre-cutoff), so the poisoned-future comparison has real trades. |

## Part B — new evidence not seen in round 3

**B1. Gated environment — `tools/test_env_mariadb.sh`.** Safe by construction:
it creates **throwaway** schemas `vizhi_edge_staging`/`vizhi_defect_test`/
`vizhi_native_test` and user `v16test` on the **local** MariaDB (`sudo mysql`),
plus `socat` forwarders 43367/43368→3306; it never touches the live SQLite
staging DB (the endurance tool copies it read-only). The `v16test` password is
generated per run into `/tmp/ve-test-db.pass` (0600, not committed), consumed
silently by `run_gated_suite.sh`'s `eval "$(… urls)" >/dev/null` and redacted
in the log header; nothing is committed. On this host the environment was **already up**
(schemas + forwarders present, pass file present), so I did **not** run
`start`/`stop`; I verified the v16test login and ran the **previously-skipped
MariaDB-gated tests** with the URLs sourced: `test_mariadb_staging.py`,
`test_v14_mariadb.py`, `test_settlement_concurrency.py`,
`test_independent_audit_cases.py`, `test_acceptance_execution_evidence.py` →
**69 passed, 0 skipped** (round-3 N6 said these MariaDB gates were skipped in
V16.5). The 3 no-lookahead data-skips also now run (5 passed). **The 3
UI/canonical tests** (`test_ui_layout.py` ×2, `test_canonical_sync.py` ×1)
**skipped in my window** only because `node_modules/playwright` and
`node_modules/tailwindcss/lib/cli.js` are not installed in this read-only
worktree (node v24.24.0 and the `~/.cache/ms-playwright` browsers are present).
This is a **documented prerequisite** (`npm install` per the audit README), not
a repo artifact: the gated log header's gate line is a directory-existence
check and the run had those dirs present at 04:03Z. So 69 mariadb + 5
no-lookahead are verified to run 0-skips; the 3 node_modules-dependent tests I
could not independently re-run (disclosed, not a fabrication finding).

**B2. Endurance/recovery — `tools/v16_6_endurance_recovery.py`.** Real and
**re-run by me** (JSON to `/tmp`, rounds=2 accounts=5) against the disposable
MariaDB staging schema + a read-only copy of the live DB:
`E1 PASS 16.4s, E2 PASS 4.6s, E3 PASS 10.2s, E4 PASS 0.6s, E5 PASS 7.8s`,
`ok:true, live_db_untouched:true` — matching the committed JSON's structure.
**E3** fails closed on a corrupted DB, a `BEGIN EXCLUSIVE`-locked DB and a
`chmod 000` DB, then passes only after restoring the backup
(`corrupt/locked/unreadable_ok all false, restored_ok true`) — cannot pass
vacuously. **E4** proves a genuine retry: `attempts=2`, `retried=1`,
`settled=2` inside a 10 s deadline at retry_interval 0.5 s (elapsed 0.55 s) —
two `settle()` calls with the first returning deferred, not one attempt.
**E5** actually runs the paper path (`load_test.one_cycle` against the MariaDB
schema, `db_probe=1`, `error_count=0`) and would fail on any exception
(`errors` non-empty → `ok false`). No vacuous-pass path found.

**B3. Dependency exception — four orjson advisories.** Independently queried
OSV/GHSA: `PYSEC-2026-4403/-4405/-4406` list `last_affected: 3.13.0` with **no
`fixed` event**, and `PYSEC-2026-4404` (heap overflow in `orjson.dumps`) affects
**only** `3.12.0–3.13.0` (n=2). OSV version queries confirm `3.11.9` → {4403,
4405, 4406}, `3.12.0`/`3.13.0` → all four; **no published orjson release
resolves all four** (the crux of the exception). The exception in
`tools/staging_drill.py` (`static_checks`) is scoped to **exactly those four
IDs** (4-tuple, one `--ignore-vuln` each), is visible in the drill evidence
(`pip-audit known vulnerabilities … 4 ignored`), and `requirements.txt`
(`orjson>=3.13,<4` with a comment block) explains the pin and names a review
trigger above 3.13.0. Valid, honest exception.

**B4. Drill — `docs/recovery/staging_drill.json`.** Spot-checked: 20/20 PASS is
internally consistent with `tools/staging_drill.py`'s append order (exported,
2× current+rollback health/security/admin/login/monitoring/runtime suites,
rollback-serves, roll-forward, bandit, pip check, pip-audit), `head=302b32e` /
`previous=62aab10` are the real parent/child, the security/admin/monitoring
values are plausible, and pip-audit documents `4 ignored` tying to B3. **I did
NOT re-run `tools/staging_drill.py`:** it hard-writes the committed
`docs/recovery/staging_drill.json` (a repo write my constraint forbids) and
spends up to ~12 min on bandit (300 s) + pip-audit (420 s). Reported as
spot-checked only.

## Part C — strategy claims

`git diff --name-only b20177b..HEAD -- research/external_tech/evidence/strategy/`
→ only `gold_oil_lab_tp6.json` (7-line metadata change: `generated` timestamp +
the new `validation` note for R3-4) and the **new** `gold_oil_trades_tp6.json`.
**`summary.json`, `win365.json`, `win30.json`, `win90.json` are byte-identical
to `b20177b`** — no number changed. Every headline number, OOS split and
verdict is unchanged from what round 3 recomputed as exact. The only strategy
`prose` changes are §11 (rewrite describing the R3 closure and the committed
fixture / 5-case no-lookahead), §9 gold row (doubled-cost stated, carried
-forward row labelled), §8 (`validation_ok` explained, per-trade file cited).
**The new prose is supported by the JSON:** the doubled-cost sentence matches
`gold_oil_lab_tp6.json` `doubled_cost`; the §8 365-day table reproduces from the
175 per-trade rows; §11's "exact match" figures (Adaptive +0.7371 / PF 2.169 /
97 / −14.75; S&D V1 −0.2573 / PF 0.679 / 290 / −95.57) confirm round-3's
recomputation. **No verdict was softened** — verdicts (REJECTED / PAPER_ONLY /
CANDIDATE / INSUFFICIENT) are unchanged in the JSON and §9 prose.

## Part D — regression and quota (exact counts)

```
PYTHONPATH=.:tests /home/ubuntu/edge-v14/.venv/bin/python -m pytest \
  tests/test_v16_5_audit_remediation.py tests/test_v16_4_system_reliability.py \
  tests/test_v16_3_settlement_sync.py tests/test_v16_2_missing_evidence.py \
  tests/test_v16_1_audit_remediation.py tests/test_collector_v14.py \
  tests/test_final_security_v15.py tests/test_engine_no_lookahead.py -q
  => 154 passed, 13 warnings, 0 failed, 0 skipped (3:51)
pytest tests/test_engine_no_lookahead.py -q -rs       => 5 passed, 0 skipped
pytest test_mariadb_staging test_v14_mariadb test_settlement_concurrency \
       test_independent_audit_cases test_acceptance_execution_evidence (URLs \
       sourced from test_env_mariadb.sh) -q -rs        => 69 passed, 0 skipped
pytest test_ui_layout test_canonical_sync -q -rs       => 24 passed, 3 skipped
tools/v16_6_endurance_recovery.py (json → /tmp) E1–E5 => all PASS, ok:true
```
**What I did NOT verify / run:** the full 6-minute gated suite (`1829` count),
the 3 `node_modules`-dependent UI/canonical tests, and `tools/staging_drill.py`
(repo-write + quota) — the committed log plus the focused re-runs above is the
basis for each, per the brief. `git status --short` ran clean before and after;
I left the already-running MariaDB test environment as found (did not
start/stop it).

## Bottom line

All six round-3 follow-ups are **closed with evidence and tests** that now pin
the intended behaviour; the endurance, dependency and gated-environment evidence
is real and (for E1–E5 and the two skip-classes I could run) independently
reproduced; and the strategy provisions are unchanged and still exact. I found
no fabrication in the gated log and no vacuous pass in any endurance check.

**Verdict: ACCEPT** (round-3's ACCEPT-with-follow-ups is now closed).

Exact remaining condition — none blocks delivery; it is the one item I could not
physically re-run in this read-only window: **the 3 UI/canonical tests
(`test_ui_layout.py` ×2, `test_canonical_sync.py` ×1) require `npm install` of
`node_modules/playwright` + `tailwindcss` (a documented prerequisite) to
reproduce the committed gated log's `1829 passed / 0 skipped`; they skipped in
my window purely for want of that install.** A future re-audit with
`node_modules` installed should run them to close that one item fully. The
MariaDB gates (69 passed) and no-lookahead (5 passed) are already independently
re-run with 0 skips.

*End of round 4. No source was edited, no service was deployed or restarted,
nothing was promoted; the only repo file written is this section on top of
rounds 1 and 2.*

---

# ROUND 5 — post-round-4 delta audit

**Auditor:** the same independent auditor that filed rounds 1–4
(REJECT, REJECT, ACCEPT-with-follow-ups, ACCEPT).
**Worktree:** `/home/ubuntu/edge-audit-v167` (detached at `ac29a2b`).
**Scope:** exactly the delta after round 4's accepted `be0b2fc`, plus closure of
round 4's one non-blocking item (the 3 UI/canonical tests).
**Constraint observed:** no source edited, no service deployed or restarted;
the only repo file written is this section (endurance JSON and probe logs to
`/tmp`; MariaDB test env started and stopped by me, left stopped).

## Part A — the delta, verdict with proof

**Range.** The brief says `7acb5e0..HEAD`, but the three hardening changes are
themselves commits `d7b9d05` + `7acb5e0`, so the true post-round-4 delta is
`be0b2fc..HEAD` (5 commits: `d7b9d05`, `7acb5e0`, `db3122c`, `d94200e`,
`2715ff3`, `ac29a2b`). I audited both ranges.

**File list (`git diff --name-status be0b2fc..HEAD`)** — exactly the expected
set and **nothing outside it**:
the three hardening files (`tools/run_gated_suite.sh`,
`tools/v16_6_endurance_recovery.py`, `tools/strategy_report.py`), the
auditor-integration rewrite (`tools/freepi_audit.py`,
`tools/freepi_provider.mjs`, new `tests/test_freepi_audit_policy.py`, new
`AUDITOR_MODELS.md`), regenerated evidence
(`v16_6_full_suite_gated.log`, `v16_6_endurance_recovery.json`, new
`v16_6_soak.json`, `strategy/summary.json`, `gold_oil_lab_tp6.json`,
`gold_oil_trades_tp6.json`) and docs (`AUDIT_REPAIR_HISTORY.md`,
`FINAL_OWNER_HANDOFF.md`, `MASTER_ENGINEERING_FINAL_REPORT.md`,
`STRATEGY_PERFORMANCE_FINAL_REPORT.md`, `WORK_PROGRESS.md`,
`research/external_tech/evidence/audit/README.md`, the round-4 evidence
archive). `git diff --name-only be0b2fc..HEAD | grep -E 'core/|config.yaml|main.py|risk'`
→ no matches: **no frozen strategy, config, risk limit or qualification
threshold was touched.**

**A1. Interpreter probe — VERIFIED.** `tools/run_gated_suite.sh` now resolves
`PYTHON_BIN` via `usable_python()` (`[ -x "$1" ] && "$1" -c 'import pandas,
sqlalchemy'`), trying `PYTHON=`, then `.venv`/`venv`/two host venvs, then
`python3`; if the chosen interpreter fails the probe it prints
`STOP: ... cannot import pandas/sqlalchemy; set PYTHON=...` and `exit 2`
**before** writing the log file. Tested live:
`GATED_LOG=/tmp/... PYTHON=/usr/bin/python3 bash tools/run_gated_suite.sh` →
`SCRIPT_RC=2`, STOP message, no log file created — and `/usr/bin/python3`
genuinely cannot import pandas (`ModuleNotFoundError`), so the stop is real,
not cosmetic. The 86-collection-error failure mode can no longer half-run.

**A2. E1 checkpoint assertion — VERIFIED, and proven non-vacuous.**
`e1_collector_real_runs` now calls `tools.collector_checkpoint.checkpoint(log,
5, max_age_s=600)` and requires `readable is True`, `runs == 2`,
`failed_runs == 0`, `last_ok_run is not None`, plus
`no_fabrication = len(lines) == len(ok_lines) == 2`. I probed the assertion
directly (offline): a **fabricated log** whose two lines contain `rc=0` but in
a wrong format passes the **old** line-count check (`old-style ok=True`) and
**fails** the new checkpoint condition (`checkpoint ok=False`, `runs=0`,
`last_ok_run=None`); a **missing log** gives `readable=False, runs=0` → E1
would fail; a well-formed 2-run log gives `readable=True, runs=2, failed=0,
stale=False` → passes. The assertion has teeth in exactly the direction the
commit claims.

**A3. Gold `by_year` from the 365-day slice — VERIFIED.**
`tools/strategy_report.py` now computes `by_year` over `subset365`
(`edge365 = end_365 - 365d`), which is **the identical subset rule** used for
the 365d window metrics (`edge = end_365 - timedelta(days=days)`, days=365, same
`>=` comparison), so the year buckets cannot disagree with the table row; the
all-time series moved to a new `all_time_by_year` key. In the regenerated
`summary.json`: PAXG `by_year = {2025: n1 tot 1.95, 2026: n22 tot 13.78}`
(sum 15.73 = the 365d `tot`), matching the report §8 row "2025 +2.0R (1),
2026 +13.8R (22)" exactly. 2021–2024 appear **only** in the all-time sentence
(report:253-254), which matches `all_time_by_year` exactly (2021 +5.58→"+5.6",
2022 +0.48→"+0.5", 2023 +0.48→"+0.5", 2024 +6.62→"+6.6", 2025 +9.06→"+9.1",
2026 +13.78→"+13.8"; n=81, total +36.0R ✓). Note the delta also **corrected**
the old all-time sentence, which had carried the slice values (2021 +3.6,
2024 +9.6, 2025 +6.1, 2026 +15.7) — a real mislabel fixed, not numbers quietly
changed (Part D).

**A4. Committed gated log — VERIFIED.**
`research/external_tech/evidence/audit/v16_6_full_suite_gated.log`: header
`tested_sha: 7acb5e048290...`, branch, `date_utc 2026-12-14T04:43:25Z`, python
3.12.3 venv path, three `gates:` DB URLs all `://<redacted>@`, node/playwright/
tailwindcss/fixture gates present, `command:` line. Tail: `1829 passed, 192
warnings, 31 subtests passed in 364.06s`, `RC=0`. Grep for `[1-9]* skipped` → 0
matches (0 skipped); "failed" → 0 matches; the only credential pattern in the
file is `<redacted>`; no `v16test`/password leak (0 matches against the live
pass file).

## Part B — round 4's remaining UI item: CLOSED

`PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm ci` succeeded in this worktree
(`node_modules/playwright` and `node_modules/tailwindcss/lib/cli.js` present;
browsers already in `~/.cache/ms-playwright`). Then:

```
PYTHONPATH=.:tests /home/ubuntu/edge-v14/.venv/bin/python -m pytest \
  tests/test_ui_layout.py tests/test_canonical_sync.py -q -rs
  => 27 passed in 27.14s   (round 4 saw 24 passed, 3 skipped)
```

**The 3 previously-skipped tests now run and pass (0 skipped).** Round 4's one
remaining condition is closed.

## Part C — core evidence, exact counts

```
8 core files (v16_5/v16_4/v16_3/v16_2/v16_1/collector_v14/security_v15/
no_lookahead) -q  =>  153 passed, 1 failed, 8 warnings (380.55s)
    FAILED tests/test_v16_5_audit_remediation.py::TestBootVerifyFindings::
           test_coverage_age_uses_the_funding_model   (see Part F, F1)
5 MariaDB-gated files (staging/v14/settlement_concurrency/independent_audit_
  cases/acceptance_execution_evidence), URLs sourced, env started+stopped
                  =>  69 passed, 0 skipped, 0 failed (63.40s)
tools/v16_6_endurance_recovery.py --json /tmp/r5_endurance.json
                  =>  E1 PASS 20.6s, E2 PASS 4.2s, E3 PASS 10.1s,
                      E4 PASS 0.6s, E5 PASS 4.2s, ok:true,
                      live_db_untouched:true
tests/test_freepi_audit_policy.py -q  =>  13 passed, 0 skipped
```

Endurance detail from `/tmp/r5_endurance.json`: E1 `checkpoint_runs=2,
checkpoint_failed_runs=0, checkpoint_missed=0, no_fabrication=true`; E4
`attempts=2, retried=1, settled=2`; E5 `error_count=0, db_probe=1`; **E3 fails
closed** — `corrupt_ok:false, locked_ok:false, unreadable_ok:false,
restored_ok:true` (it reports the three failure modes as failures and passes
only after restoring the backup). The committed
`v16_6_endurance_recovery.json` carries the same new checkpoint fields
(`checkpoint_runs:2`, `checkpoint_failed_runs:0`) and `ok:true`.

(The first endurance attempt without `STAGING_DATABASE_URL` exported refused
with "STAGING_DATABASE_URL is required (never production)" — the tool also
fails closed on a missing gate, which is correct behaviour, observed.)

## Part D — strategy claims: consistent, no number changed

`git diff --stat b20177b..HEAD -- research/external_tech/evidence/strategy/`
→ exactly `gold_oil_lab_tp6.json` (+7: the by-design `validation` note),
`gold_oil_trades_tp6.json` (the 175-trade per-trade file, first committed in
this cycle) and `summary.json` (41 lines). I scrubbed `generated_utc`,
`by_year`/`all_time_by_year` and the lab `validation` note from both revisions
and compared the remainder: **value-identical** — every pooled, OOS and
bootstrap number, every verdict, is unchanged since round 3's recomputation
(PAXG 365d n=23 / exp 0.683936 / tot 15.730524 / pf 2.627238 in both).

Report support: §8's five gold rows match `summary.json` to the printed
precision; the year column now matches the 365-day slice (A3); the all-time
sentence matches `all_time_by_year`; the doubled-cost sentence
("exp +0.20…+0.44 R, PF 1.34–1.87") matches
`gold_oil_lab_tp6.json` `doubled_cost` per instrument (exp_r 0.2004–0.4435,
pf 1.3375–1.8684). The only other report change in the delta is the C2
cycle-count caveat ("2,083 cycles at the 18:58Z snapshot … the auditor saw
2,092 minutes later") — a precision improvement, not a claim change.

## Part E — auditor integration (`tools/freepi_audit.py`, `tools/freepi_provider.mjs`, `tests/test_freepi_audit_policy.py`)

1. **Fail-closed selection — YES, verified offline.** The runner filters
   `access == 'free_unlimited' && !unavailable && id` from the server catalog;
   on an unreachable catalog (`fetch_catalog` returns
   `{'error':…, 'models':[]}`), a paid-only catalog, or `None`,
   `free_unlimited_models` → `[]`, `candidates` → `[]`, and `main` writes the
   meta with `error: "no free_unlimited model … refusing to select a credit or
   premium model"` and returns 5 — no fallback, no guess. Even a caller asking
   for paid ids (`--models deepseek-v4-pro,hy4-flash`) yields `[]`. The Node
   provider independently re-fetches the catalog (2 attempts, then `null`) and
   **throws** when `pickModels` is empty or when the requested `FREEPI_MODEL`
   is not in the free-unlimited set — a paid or unknown model can never be
   registered. Empirically: `pickModels(null)`, `pickModels(paid-only)` and
   `pickModels(..., 'pro')` all → `[]` (throw path).
2. **Preferred order and server classification — YES.** Order is
   `PREFERRED = ('glm-5.3-flash', 'deepseek-v4.1-flash', 'particle')` used as a
   rank key in the runner and as insertion order in the provider; access comes
   from the server's `access` field, never a hard-coded free-id list (the only
   hard-coded maps are context windows, not access). Pinned by
   `test_preferred_order_is_glm_deepseek_particle` and
   `test_only_free_unlimited_models`; verified live via node: order →
   `["glm-5.3-flash","deepseek-v4.1-flash","particle"]`.
3. **Stable session, no reset, no purchase — YES.** Both the runner and the
   provider resolve the same id from `~/.free-pi/agent/vizhi-audit-session`
   (0600, created once; `randomUUID()` appears exactly once in the provider,
   asserted by test) and the runner exports `FREEPI_SESSION_ID` for every
   attempt, so all attempts share one server slot. `grep '/session/reset'` →
   no matches in either file; `PAID_CODES` (`premium_allowance`,
   `upgrade_required`, `model_requires_credits`) set `refused_paid_model` and
   abort; there is no purchase code path at all. (The per-attempt
   `audit-<round>-<hex>` id is the *local* pi session label; the server slot is
   the stable `x-session-id` header.)
4. **Retry-After / wait codes — YES with one caveat (E-1, LOW).**
   `WAIT_CODES` covers `hourly_ceiling`, `global_cap`, `queue_wait`,
   `rolling_cap`, `daily_cap`, `concurrent`, `concurrent_session`,
   `guest_allowance`; on such a code the runner waits `_sleep_for(...)`
   (hint honoured, default 60 s, floor 5 s, **cap 300 s**) then moves to the
   next free-unlimited model; `model_at_capacity`/`upstream_error` switch
   immediately. Caveat: in the main loop the hint comes from the **body's**
   `retry_after` field parsed out of the log tail; the HTTP `Retry-After`
   **header** is captured only in the `--verify` probe path (`_chat`). If the
   CLI logs only the body, a header-only hint degrades to the bounded default
   — still bounded, still switching, policy intent preserved.
5. **Meta attribution — YES.** `<round>.meta.json` records the catalog
   (`error` + `free_unlimited` list), `candidates`, and **every attempt**
   (`model`, `access`, `session_id`, `rc`, `elapsed_s`, log path,
   `report_bytes`, `produced_report`, `error_code`, `stdout_tail`), plus
   `model_used` on success — a report is attributable to the exact model and
   attempt, and any fallback is visible in `attempts`. (The pre-rewrite
   `round4.meta.json` committed in this delta lacks `catalog`/`model_used` —
   it is the old format, superseded by this code.)
6. **Privacy — PASS, one note (E-2, INFO).** The runner reads the token only
   into the `authorization` header (and `--verify` output contains no token);
   the provider reads it from the local credentials file and passes it as the
   provider `apiKey`; neither prints it, and no code path reads `.env`,
   database rows, or builds any prompt other than the audit prompt file.
   Note: `meta.attempts[].stdout_tail` stores raw CLI stdout unredacted — no
   leak observed (round-4's committed meta shows only report text), but a CLI
   that ever echoed the token would land it in the meta; redacting or dropping
   `stdout_tail` would close that channel.

Policy tests: **13 passed, 0 skipped** in my run. `AUDITOR_MODELS.md` matches
the code (policy items 1–7 each map to a mechanism verified above).

## Part F — new defects

**F1 (MEDIUM — pre-existing, NOT introduced by the delta, but it breaks
evidence reproducibility today): time-bomb in
`test_v16_5_audit_remediation.py::TestBootVerifyFindings::
test_coverage_age_uses_the_funding_model`.** The fixture pins
`NOW = 2026-12-13T12:00Z` and inserts a coverage row at `NOW − 3 h`, but
`tools/boot_verify.db_state` compares `checked_ms` against **real**
`time.time()` (`COVERAGE_MAX_AGE_MS = 26 h`, `core/funding_summary.py:56`).
The row reads stale once the host clock passes `NOW − 3 h + 26 h =
2026-12-14T11:00Z`. Proof: the committed gated run at 04:43Z was inside the
window and passed; my rerun at 12:39Z failed with `assert 1 == 0`; and a
clock-shift experiment (freezing `bv.time` at the round-4 clock, no source
change) returns `stale_coverage_rows = 0` — the assertion is correct exactly
inside the window and wrong after it. Both files are untouched in the delta
(`boot_verify.py` last changed at `a5e2120`, the test at the `04ee882` era), so
rounds 3–4 simply ran inside the window. Impact: **product behaviour is
correct** (production compares real time correctly; the 26 h funding-model age
is the intended rule) — this is a test-fixture defect, but it makes the
committed `1829 passed` gated log non-reproducible after 2026-12-14T11:00Z,
which is exactly the kind of evidence-fragility rounds 1–2 rejected. Fix
direction: freeze the clock in the fixture (`monkeypatch` `bv.time` /
`db_state`'s time source) or compute the row relative to real now — then
regenerate the gated log at the fixed HEAD.

**F2 (LOW): `run_gated_suite.sh` starts the disposable MariaDB environment
before the interpreter probe and exits 2 without stopping it.** Observed: my
`PYTHON=/usr/bin/python3` probe run brought the test schemas/forwarders up and
left them running (I stopped them afterwards). A failed gate should not leave
disposable infrastructure up. Also the import probe has no timeout — it cannot
hang under normal conditions (imports complete in seconds) but nothing bounds
a pathological interpreter.

**F3 (LOW, = E-1):** header-level `Retry-After` is honoured only in the probe
path; the main loop relies on the body's `retry_after` field. Bounded wait and
model switching are unaffected.

Checked and **not** defects: the checkpoint assertion cannot pass on a missing
or wrongly-formatted log (A2); the 365-day year bucket cannot silently drop
trades relative to the table row (identical subset rule; each instrument's
`by_year` sums to its 365d `tot`, PAXG 1.95+13.78 = 15.73); no report row
disagrees with the JSON (A3, D); E3 fails closed (C); the endurance tool
refuses without `STAGING_DATABASE_URL` (C).

## Bottom line

The delta is exactly what it claims: the three hardening changes work and are
proven non-vacuous, the auditor-integration rewrite fails closed on every
path I could exercise offline and keeps the locked model policy, the strategy
numbers are value-identical to what rounds 3–4 verified, and round 4's one
remaining item (3 UI/canonical tests) is **closed: 27 passed, 0 skipped** in
this worktree.

One real defect surfaced: a **pre-existing time-bomb test** (F1) that today
turns the 8-file core run into 153 passed + 1 failed and makes the committed
gated log's `1829/0-skip` unreproducible until the fixture is fixed. It is not
a product regression and not delta-introduced, but it is an evidence-
reproducibility defect of the kind this audit has always treated as blocking-
quality.

**Verdict: ACCEPT** — with one exact remaining condition:

> **Remaining condition:** fix F1 — pin the time source in
> `test_coverage_age_uses_the_funding_model` (or make the fixture row relative
> to the real clock) so the test passes at any wall-clock time — and
> regenerate the committed gated log at that fixed HEAD, restoring an exact
> `1829 passed, 0 skipped` reproduction independent of the date. Until then,
> any fresh full-suite evidence must disclose the F1 failure rather than
> claim the committed log reproduces.

Non-blocking notes for the engineer: F2 (stop the MariaDB env on the harness's
failure path; bound the import probe) and F3/E-2 (honour the header hint in
the main loop; redact or drop `stdout_tail` in the audit meta).

**What I could not verify:** (1) I did not re-run the full ~6-minute gated
suite myself — and today an exact `1829` reproduction is impossible anyway
until F1 is fixed; the committed log's authenticity was verified by header,
signature and redaction checks as in round 4. (2) `tools/staging_drill.py`
remains spot-checked only (it hard-writes a repo evidence file and spends up
to ~12 min on bandit/pip-audit; same disclosure as round 4). (3) The Free Pi
runner's live network behaviour (real catalog fetch, real `Retry-After`
headers, real model probing) — verified offline via the policy tests, direct
`pickModels`/`free_unlimited_models` probes and code reading, not against the
live server; no credentials were used by me. (4) `E5`'s paper-path cycle was
re-run successfully but only at the small scale the tool's flags allow.

*End of round 5. No source was edited, no service was deployed or restarted,
nothing was promoted; the only repo file written is this section; the MariaDB
test environment was started and stopped by me and left stopped;
`git status --short` is clean.*

---

# ROUND 6 — F1-F3 closure and final evidence audit

**Auditor:** the same independent auditor that filed rounds 1–5
(REJECT, REJECT, ACCEPT-with-follow-ups, ACCEPT, ACCEPT-with-one-condition).
**Worktree:** `/home/ubuntu/edge-audit-v168` (detached at `70249fe`).
**Scope:** closure of round 5's one condition (F1) and two non-blocking notes
(F2, F3), all fixed at `6ff7fd8`, plus the final evidence audit.
**Constraint observed:** no source edited, no service deployed or restarted;
the only repo file written is this section (`/tmp` scratch and probe logs
elsewhere); MariaDB test env started and stopped by me, left stopped;
`git status --short` clean before and after.

**Delta check first.** `git diff --stat 6ff7fd8..HEAD` → exactly
`WORK_PROGRESS.md` (+47) and `v16_6_full_suite_gated.log` (23 lines) —
documentation/evidence only, as briefed. The F1–F3 code delta
(`git show --stat 6ff7fd8`) touches exactly
`tests/test_v16_5_audit_remediation.py` (+8/−1), `tools/freepi_audit.py`
(+13/−1), `tools/run_gated_suite.sh` (+14/−5) — nothing else, and
`ac29a2b..HEAD` touches no `core/`, `config.yaml`, risk or strategy file.

## A. F1 — the time-bomb test: **FIXED**

1. **Ran now (2026-12-14T13:00Z, already past the old 2026-12-14T11:00Z bomb
   deadline where round 5's rerun failed):**
   `PYTHONPATH=.:tests /home/ubuntu/edge-v14/.venv/bin/python -m pytest
   tests/test_v16_5_audit_remediation.py::TestBootVerifyFindings::
   test_coverage_age_uses_the_funding_model -q -rs` → **1 passed in 2.80s**.
2. **Not date-dependent — clock-shifted runs.** No `libfaketime` on this host,
   so I used a pytest plugin (`/tmp/r6f1/r6shift.py`) that globally replaces
   `time.time` (the same module object the fixture and `tools.boot_verify`
   both call), then ran the real test unmodified:
   shift −7 776 000 s (→ 2026-09-15T13:01Z): **1 passed**; shift +7 776 000 s
   (→ 2027-03-14T13:01Z): **1 passed**; shift +1 h (→ 2026-12-14T14:01Z):
   **1 passed**; shift 0: **1 passed**. The fix seeds rows from the clock that
   `db_state` measures with, so row age is 3 h/27 h at every wall-clock time.
   The assertions also keep their discrimination against the real clock
   (direct probe): row at `now − 3 h` → `stale_coverage_rows = 0` (fresh);
   row at `now − 27 h` → `stale_coverage_rows = 1` (stale) — the test still
   proves the 26 h funding-model rule in both directions, not vacuously.
3. **The old fixture would still fail today.** `/tmp/r6f1/old_fixture.py`
   restores the `NOW`-based rows (`NOW = 2026-12-13T12:00Z`, row at
   `NOW − 3 h`) verbatim and calls the real `bv.db_state`:
   `stale_coverage_rows=1` → the old `assert ... == 0` **fails today**, i.e.
   the bomb is real and the fix, not the calendar, closed it.

## B. F2 — harness hygiene: **FIXED**

- **Bad interpreter exits 2 before MariaDB.** Baseline: `ss -lnt` shows
  nothing on 43367/43368 and `SHOW DATABASES` lists none of the three schemas.
  `GATED_LOG=/tmp/r6_bad.log PYTHON=/usr/bin/python3 bash
  tools/run_gated_suite.sh` → `STOP: /usr/bin/python3 cannot import
  pandas/sqlalchemy; set PYTHON=...`, **SCRIPT_RC=2**, no log file created,
  and after the run: still no 43367/43368 listener, still no
  `vizhi_edge_staging`/`vizhi_defect_test`/`vizhi_native_test` schema. The
  probe now runs before `test_env_mariadb.sh start` and is bounded
  (`timeout 20`), closing both halves of F2.
- **Trap on success (RC=0).** `GATED_LOG=/tmp/r6_collect.log bash
  tools/run_gated_suite.sh --collect-only -q`: mid-run both forwarders
  listening (`127.0.0.1:43367`, `127.0.0.1:43368`); exit **RC=0**; after exit
  both ports down and all three schemas dropped by the EXIT trap.
- **Trap on failure (RC=1).** A full gated run in this worktree ended
  RC=1 (see D-2 discussion); after exit the ports were down and the schemas
  dropped. The disposable environment never outlives the script on either
  path.

## C. F3 — audit meta privacy and retry hint: **FIXED**

1. **Meta on a failed attempt carries `server_message` only.** The attempt
   record is now `{attempt, model, access, session_id, rc, elapsed_s, report,
   report_bytes, log, produced_report, error_code, server_message}` with
   `server_message = (message or '')[:240]` — the server's own error message.
   `grep stdout_tail tools/` → 0 matches; the agent transcript tail is no
   longer read into the meta anywhere, and no token field exists. (The
   committed round-5 meta still has the old `stdout_tail`; I checked its
   content — 900 chars of the round-5 report text only, no token pattern, no
   `mysql://` — historical evidence, and the channel that produced it is now
   closed.)
2. **Header-level `Retry-After`.** On a failed attempt (`not produced`) the
   runner now calls `_chat(model)`; `_chat` returns
   `exc.headers.get('Retry-After')` (HTTPError) or
   `resp_headers.get('Retry-After')` (success) — the HTTP **header**, exactly
   as round 5 required — and the probe's code/message/retry override the
   body-parsed values before `_sleep_for` (bounded floor 5 s / cap 300 s) and
   the model switch. Minor caveat (INFO): if the probe itself *succeeds*, the
   code/message stay whatever the body parse yielded (possibly `None`) and the
   runner switches model without a wait — bounded and policy-preserving, only
   the hint is lost.
3. **No credential or `.env` content can reach a model prompt here.**
   `_token()` reads only the Free Pi credentials file and its value is used
   exclusively in `authorization` headers (never printed or logged); the
   runner's env manipulation touches only `HOME` and `FREEPI_*` vars; nothing
   in `tools/freepi_audit.py` or `tools/freepi_provider.mjs` reads `.env`,
   database rows, or builds any prompt other than the auditor's own prompt
   file. Note (LOW, new): **no test pins the new meta format** —
   `server_message` appears in no test; the 13 policy tests are unchanged.

## D. Final evidence

1. **Committed gated log** (`research/external_tech/evidence/audit/
   v16_6_full_suite_gated.log`): header `tested_sha:
   6ff7fd8f8bf4c2191a1108bfa024afbf84590093`, branch, `date_utc
   2026-12-14T12:53:15Z` (6 s after the 6ff7fd8 commit; run took 389 s,
   consistent with the docs commit that carries it), python 3.12.3 venv, all
   three gate URLs `://<redacted>@` (the only credential-like pattern in the
   file; `v16test`/password: 0 matches), node/playwright/tailwindcss/fixture
   gates present. Tail: **`1842 passed, 192 warnings, 31 subtests passed in
   389.21s (0:06:29)`, `RC=0`**; `SKIPPED` lines: 0; "failed": 0 matches.
   The 1829→1842 delta vs round 5's log is the +13 policy tests fixed earlier
   plus the F1 test now passing.
2. **Focused set re-run** (MariaDB gates via `tools/test_env_mariadb.sh
   start` + `urls`, stopped afterwards; ports/schemas verified down):
   `tests/test_v16_5_audit_remediation.py tests/test_v16_4_system_reliability.py
   tests/test_v16_3_settlement_sync.py tests/test_v16_2_missing_evidence.py
   tests/test_v16_1_audit_remediation.py tests/test_collector_v14.py
   tests/test_final_security_v15.py tests/test_engine_no_lookahead.py
   tests/test_freepi_audit_policy.py -q -rs`
   → **167 passed, 0 skipped, 0 failed, 8 warnings in 230.87s**
   (154 in the 8 core files incl. no-lookahead, + 13 policy tests; includes
   the F1 test passing).
3. **Strategy JSONs:** `git diff --name-only ac29a2b..HEAD --
   research/external_tech/evidence/strategy/` → empty (no strategy evidence
   changed since round 5); vs `b20177b` the diff is exactly the three files
   round 5 already verified value-identical apart from the documented gold
   metadata/regeneration (`gold_oil_lab_tp6.json` +7 validation note,
   `gold_oil_trades_tp6.json` first-committed trade file, `summary.json` 41
   lines). Verdicts unchanged.

## E. Auditor integration — round 5 really ran on it

`research/external_tech/evidence/audit/round5/round5.meta.json`:
`model_used: "glm-5.3-flash"`, `ok: true`, **exactly one attempt**
(`rc=0`, `produced_report=true`, `access: "free_unlimited"`, elapsed ~13 min
overall 12:31:28Z→12:44:52Z), `candidates: ["glm-5.3-flash",
"deepseek-v4.1-flash", "particle"]`, full catalog snapshot with the
`free_unlimited` list, stable `session_id`, `worktree:
/home/ubuntu/edge-audit-v167` (round 5's stated worktree, detached at
`ac29a2b`). The archived `round5/INDEPENDENT_MASTER_AUDIT_round5.md` contains
the current master audit as of `8accea9`; its ROUND 5 section is
**byte-identical** to the section in this file. **Consistent:** the recorded
model is the model that produced the round-5 audit text; the audit result
(ACCEPT-with-one-condition, F1) is what `6ff7fd8` then closed; the evidence
chain ac29a2b → 6ff7fd8 (fix + regenerated log) → 70249fe (docs) is coherent.

## New findings (none blocking)

- **R6-1 (INFO, known class, disclosed since round 2/3):** my full-suite run
  in this **fresh detached worktree** gave `7 failed, 1832 passed, 3 skipped,
  RC=1` — not a regression. All 7 failures
  (`test_chatgpt_audit_v14.py:259/:634`, `test_chatgpt_audit_v142.py:368/:391`,
  `test_deploy_preflight.py:159`, `test_funding_ledger.py:131`,
  `test_shipped_evidence_has_venue_provenance`) are the documented N6 class:
  the suite runs offline (`VIZHI_FUNDING_OFFLINE=1`, `tests/conftest.py`) and
  BTC resolution then needs the **untracked, gitignored** runtime cache
  `data/funding_schedules.json` (`.gitignore:60`), which exists only in the
  live deployment here. Proof: pointing the legacy store at the deployment's
  capture via a test plugin (`/tmp/r6f1/r6funding.py`, no repo writes) → the
  same four files give **94 passed, 0 failed**. The 3 skips are the missing
  `node_modules` (no `npm ci` in this worktree; round 5 had to run it too).
  The audit README documents both dependencies; the committed log is genuine
  but reproduces only in a checkout that has them — unchanged, accepted
  disclosure, not a new defect.
- **R6-2 (LOW):** the F3 meta-privacy change (`server_message`, no
  `stdout_tail`) is not pinned by any test (see C-3).
- **R6-3 (TRIVIAL):** `tools/run_gated_suite.sh:21` comment has a botched
  merge artifact — "(round-5 audit F2).: PYTHON=... wins, then the checkout's
  own" — cosmetic only.

## Verdict

**ACCEPT.** Round 5's condition and both notes are closed with direct proof:

> F1 **FIXED** — the test passes now (after the old deadline), under ±90-day
> clock shifts, keeps both the fresh-3 h and stale-27 h assertions, and the
> restored old fixture demonstrably still fails today; the committed log at
> `tested_sha 6ff7fd8` (`1842 passed, 0 skipped, 31 subtests, RC=0`) is the
> regenerated reproduction round 5 demanded.
> F2 **FIXED** — exit 2 before any disposable infrastructure; bounded probe;
> EXIT trap verified on RC=0 and RC=1.
> F3 **FIXED** — `server_message`-only meta, header-level `Retry-After` via
> probe, no credential/`.env` path to any prompt.

No remaining condition. Non-blocking for the engineer: R6-2 (pin the meta
format with a test) and R6-3 (comment typo); the standing N6 reproduction
disclosure is unchanged.

**What I could not verify:** (1) I did not reproduce the full green `1842`
myself — doing so in this worktree would require writing the gitignored
runtime caches and `node_modules` into the tree, which my constraint forbids;
instead I verified the committed log's header/redaction/skip integrity and
proved the 7-failure delta of a cache-less checkout is exactly the documented
environment class (94/94 pass with the cache present via a plugin). The
success-path trap was verified on a real RC=0 harness exit (`--collect-only`),
not on a full green suite. (2) The F3 probe's behaviour against the **live**
Free Pi server (real `Retry-After` headers on a failed attempt) is verified
by code reading only; I ran no live audit attempt and used no credentials.
(3) The round-5 meta's `provider` path points at
`/home/ubuntu/edge-v16-5/tools/freepi_provider.mjs` (the runner's constant),
not into the v167 worktree — I could not confirm that file's exact content at
run time, only that the run succeeded and the meta format matches the
pre-F3 code. (4) `tools/staging_drill.py` remains spot-checked only (same
disclosure as rounds 4–5).

*End of round 6. No source was edited, no service was deployed or restarted,
nothing was promoted; the only repo file written is this section; the MariaDB
test environment was started and stopped by me and left stopped;
`git status --short` is clean.*

---

# ROUND 7 — R6-2/R6-3 closure

**Auditor:** the same independent auditor that filed rounds 1–6
(REJECT, REJECT, ACCEPT-with-follow-ups, ACCEPT, ACCEPT-with-condition, ACCEPT).
**Worktree:** `/home/ubuntu/edge-audit-v169` (detached at `b01bbfd`).
**Constraint observed:** no source edited, no service deployed or restarted;
the only repo file written is this section. The disposable MariaDB environment
was exercised only through `tools/run_gated_suite.sh`'s own lifecycle
(resolved interpreter → start → EXIT trap) plus one confirming
`test_env_mariadb.sh stop`; schemas dropped and forwarders 43367/43368 down
afterwards. `git status --short` is clean.

**Register disclosure first:** the round-6 section was never committed to this
file — it ends at round 5 (ACCEPT-with-condition F1, notes F2/F3, closed at
`6ff7fd8`). The round-6 scope is nonetheless unambiguous: the fix commit
`b01bbfd` cites `R6-2`/`R6-3` explicitly and the new test docstring names
"(R6-2)". I verified against that scope. The register must be brought up to
date (see condition).

## Part A — delta scope (`6ff7fd8..HEAD`): PASS

```
 WORK_PROGRESS.md                                | 47 +++++++++++++++
 research/.../audit/v16_6_full_suite_gated.log   | 23 +++++-----
 tests/test_freepi_audit_policy.py               | 44 +++++++++++++++
 tools/run_gated_suite.sh                        |  8 ++++----
 4 files changed, 107 insertions(+), 15 deletions(-)
```

Exactly the two fixes plus documentation/evidence, nothing outside it. The
`run_gated_suite.sh` change is **comment-only** (the removed lines carry the
merge artifact `...F2).: PYTHON=... wins, then the checkout's own`); no
executable line differs. `WORK_PROGRESS.md` + the log belong to the docs
commit `70249fe`; the two code-side fixes are only the test and the comment.
No frozen strategy, config, risk or qualification file is touched.

## Part B — R6-2 (meta-privacy contract pinned): VERIFIED, with teeth

`tests/test_freepi_audit_policy.py::TestMetaPrivacy::
test_failed_attempt_meta_has_no_transcript` (file lines 120–161):

1. **Drives the real `main()` through a failed attempt — YES.** It
   monkeypatches only the boundaries (`PI_CLI`, `NODE`, `fetch_catalog`,
   `_chat`, `_run`) and calls `fa.main([... --max-attempts 1 --sleep 0])`
   with a fake CLI run that writes `agent transcript with repository content`
   to the attempt log and returns rc=1; it asserts `rc == 4` (the real
   all-attempts-failed exit) and then reads the real `t.meta.json` that
   `main()` wrote.
2. **Asserts the privacy contract:** `'stdout_tail' not in attempt`,
   `attempt['server_message'] == 'spare capacity busy'` (only the server's own
   message, truncated field), `error_code == 'hourly_ceiling'`, plus the
   attribution fields (`model`, `access`, `catalog.free_unlimited[0].id`,
   `'model_used' not in meta` on failure).
3. **Mutation proof (I built a /tmp copy, not the audited tree):**
   `/tmp/r7mut` = copy of `tests/test_freepi_audit_policy.py` +
   `tools/freepi_audit.py` + `tools/freepi_provider.mjs`, with the meta
   append re-adding `'stdout_tail': tail[-900:]` (parses, runs). Result:
   **`TestMetaPrivacy::test_failed_attempt_meta_has_no_transcript` FAILED**
   (1 failed, 13 passed) — the failure is exactly the re-added key. The
   un-mutated control in the audited tree: **14 passed**. The test fails if
   `stdout_tail` comes back; it is not vacuous.

Policy file count: **14 passed, 0 skipped** (`-q -rs`, 0.10 s) — round 5 saw
13; the +1 is this test.

## Part C — R6-3 (harness comment typo): VERIFIED, F2 intact

`tools/run_gated_suite.sh` header comment is now coherent: "Resolve a project
interpreter BEFORE starting anything disposable, so a bad PYTHON cannot leave
schemas and forwarders running (round-5 audit F2). PYTHON=... wins, then the
checkout's own venv/.venv, then the host venvs, then python3..." — the
`...F2).: PYTHON=...` merge artifact is gone. Order of operations unchanged
and correct: `usable_python()` (now `timeout 20`-bounded — also closes round
5's unbounded-probe note) probes candidates and `exit 2`s with the STOP
message **before** `tools/test_env_mariadb.sh start`; the `trap ... stop`
on EXIT stops the disposable env on every path including failure. The
interpreter-before-MariaDB ordering (F2) is intact; I confirmed the trap
empirically in Part E (forwarders down after my gated run, then a confirming
`stop` reported "schemas dropped and forwarders stopped").

## Part D — final-evidence integrity: **FAIL** (the reason for the verdict)

The committed `research/external_tech/evidence/audit/v16_6_full_suite_gated.log`
is **not** the run the brief requires:

```
tested_sha: 6ff7fd8f8bf4c2191a1108bfa024afbf84590093      <- expected b01bbfd...
1842 passed, 192 warnings, 31 subtests passed in 389.21s  <- expected 1843
RC=0
```

It is the pre-fix run recorded in `70249fe` (genuine, self-describing, all
three DB gates redacted `://<redacted>@`, node/playwright/tailwind/fixture
gates present, 0 "skipped"/0 "failed"/0 `SKIPPED` matches, no credential
pattern outside `<redacted>`) — but it predates `b01bbfd`. The fix commit
added the 14th policy test and **did not regenerate the gated log**, so at
HEAD the register's headline evidence is stale by exactly the +1 test. This
is the same evidence-staleness class round 5 made a condition (F1 →
"regenerate the committed gated log at that fixed HEAD"); it was honoured for
`6ff7fd8` and then broken by the next commit.

**My own gated rerun at `b01bbfd`** (`GATED_LOG=/tmp/r7_gated_b01bbfd.log`,
never overwriting the committed log; 594.81 s):

```
gates: STAGING/AUDIT_DEFECT/AUDIT_NATIVE all redacted; node=v24.24.0
       playwright=absent tailwindcss=absent; fixture=present
=>  7 failed, 1833 passed, 3 skipped, 192 warnings, 31 subtests (RC=1)
```

Failure/skip triage — **no code regression**:
- 7 failed, all the **documented fresh-worktree runtime-cache class** (round
  2's N6): this worktree lacks the untracked `data/funding_schedules.json` /
  `data/instrument_metadata.json`, so the funding-ledger evidence tests fail
  (`test_shipped_evidence_has_venue_provenance`: `store.resolve(...) is None`
  because the shipped-evidence file is absent; reconcile/monitor/coverage
  tests fail on "no authoritative settlement evidence"). The cache exists
  (3288 bytes, identical) in the older checkouts the committed logs were run
  from.
- 3 skipped: `node_modules` (playwright + tailwindcss) was never installed in
  this fresh worktree (round 5 installed it in `edge-audit-v167`).
- Collected total 1833+7+3 = **1843**, exactly the expected count at
  `b01bbfd` (1842 + the new policy test). So the suite is consistent with
  `1843 passed, 0 skipped` **once the documented cache and node gates are
  present** — but I did not achieve that exact reproduction here, because
  adding the untracked cache / running `npm ci` would mean writing files into
  the audited tree, which this round's constraint forbids. I report the
  1843/0/0/31 gate as **NOT VERIFIED by me** and make it the condition.

## Part E — focused set and gates

```
9 files (round-5 core 8 incl. test_engine_no_lookahead.py
         + test_freepi_audit_policy.py), -q -rs
  =>  168 passed, 0 skipped, 0 failed   (235.64 s)
tests/test_freepi_audit_policy.py -q -rs  =>  14 passed, 0 skipped
full gated suite (see Part D)  =>  1833 passed, 7 failed (cache-class),
                                   3 skipped (node-class), 31 subtests
```

MariaDB gates were exercised only via the harness's own lifecycle; the
environment is stopped (verified after the run).

## Part F — strategy claims

`git diff 6ff7fd8..HEAD -- research/external_tech/evidence/strategy/` is
**empty** — every JSON and verdict is byte-identical to what rounds 3–5
recomputed (PAXG 365d n=23 / exp 0.683936 / tot 15.730524 / pf 2.627238; no
new strategy claim, no number touched).

## New findings

**F4 (MEDIUM, evidence-integrity — the blocking one):** a fix commit that
adds a test to the gated suite without regenerating the committed gated log
leaves HEAD's headline evidence stale (`1842@6ff7fd8` at a HEAD of `b01bbfd`
whose suite is 1843). Round 5's F1 condition established the rule: the
committed log must state the tested SHA it certifies. Second, minor: the
audited worktree itself lacks the untracked runtime cache and node gates, so
the engineer's own "reproduce at HEAD" from a fresh checkout would fail until
those documented environment prerequisites are met — worth a line in the
audit README's "running it yourself" section naming the cache files.

**Not defects:** the R6-2 test has teeth (Part B mutation); the R6-3 comment
change is comment-only and F2's ordering/trap/timeout are intact (Part C);
the 7 failures + 3 skips in my rerun are fully attributable to documented
environment prerequisites, not to `b01bbfd` (the only code change there is a
test and a comment, and the focused set including both touched files is
168/0/0).

## Bottom line

R6-2 is closed with a behavioural test that drives the real `main()` and
provably fails if `stdout_tail` returns; R6-3 is closed and F2's
interpreter-before-MariaDB ordering (plus the EXIT trap and the bounded
probe) is intact; the delta is exactly the two fixes plus docs; strategy
evidence untouched. The only failure is the one the brief anticipated:
**the committed gated log still certifies `6ff7fd8`/1842, not
`b01bbfd`/1843.**

**Verdict: REJECT** — with one exact remaining condition:

> **Remaining condition:** regenerate and commit
> `research/external_tech/evidence/audit/v16_6_full_suite_gated.log` from a
> run at `tested_sha` ≥ `b01bbfd` showing exactly
> `1843 passed, 0 skipped, 0 failed, 31 subtests`, `RC=0`, with the gates in
> the header, credentials redacted and no `SKIPPED` lines — executed in an
> environment with the documented untracked runtime cache
> (`data/funding_schedules.json`, `data/instrument_metadata.json`) and node
> gates present, i.e. the same prerequisites under which the committed
> 1842 log was produced. Additionally, bring this register up to date by
> committing the round-6 section (it was never added). Until then the
> committed evidence certifies a SHA one commit behind HEAD and the audit
> cannot accept.

Non-blocking: name the two runtime-cache files in the audit README's
reproduction section (F4 second half).

**What I could not verify:** the exact `1843/0/0/31` reproduction at
`b01bbfd` (Part D — cache/node gates absent here, and adding them would have
written into the audited tree); the round-6 report text itself (not in the
register — scope reconstructed from the `R6-2`/`R6-3` labels in `b01bbfd`).

*End of round 7. No source was edited, no service was deployed or restarted,
nothing was promoted; the only repo file written is this section; the
disposable MariaDB environment was left stopped; `git status --short` is
clean.*

---

# ROUND 8 — evidence register and log certification

**Auditor:** the same independent auditor that filed rounds 1–7 (REJECT,
REJECT, ACCEPT-with-follow-ups, ACCEPT, ACCEPT-with-one-condition, ACCEPT,
REJECT-on-evidence).
**Worktree:** `/home/ubuntu/edge-audit-v170` (detached at `df46607`).
**Constraint observed:** no source edited, no service deployed or restarted;
the only repo file written is this section (`/tmp` scratch only); the
disposable MariaDB environment was started and stopped by me via
`tools/test_env_mariadb.sh` and left stopped; `git status --short` is clean
afterwards.

## 1. Condition — regenerated gated log: **PASS**

`research/external_tech/evidence/audit/v16_6_full_suite_gated.log`:

- **Tracked, not merely present:** `git ls-files` lists it; it is committed in
  `df46607` (`git log --oneline -1 -- <file>` → `df46607 docs(audit): register
  rounds 6-7 and certify the gated log at b01bbfd`).
- **Header:** `tested_sha: b01bbfd02f1223a9acc127396bfeef1e16929ce3` — the
  exact SHA round 7's condition named. `date_utc: 2026-12-14T13:25:53Z`, run
  duration `652.81s`, i.e. executed after `b01bbfd` (committed 13:21:13Z) and
  before the docs commit `df46607` (13:57:46Z) — the chain is coherent.
- **Tail:** `1843 passed, 192 warnings, 31 subtests passed in 652.81s
  (0:10:52)` and `RC=0`. Exact counts: **1843 passed, 0 failed, 0 skipped,
  31 subtests** — round 7's required gate to the digit (1842 + the new
  R6-2 policy test).
- **Gates in the header:** all three DB URLs `mysql+pymysql://<redacted>@…`
  (staging 3306, defect 43367, native 43368), `node=v24.24.0`,
  `playwright=present`, `tailwindcss=present`, `committed no-lookahead
  fixture=present`.
- **Redaction/skip integrity:** 0 matches for `SKIPPED`, 0 matches for
  `skipped`, 0 matches for `password|api_key|token|secret`; the only
  credential-shaped text is the three `<redacted>` gate URLs.
- **Diff vs the stale 1842 log** (`git diff b01bbfd..HEAD -- <file>`): exactly
  the header swap (`6ff7fd8…`→`b01bbfd…`, timestamp), one extra test-progress
  dot at 95–100 %, and the count/duration line. Nothing else — a clean
  regeneration, not a rewrite.

## 2. Register — round 6 and round 7 committed: **PASS**

- `INDEPENDENT_MASTER_AUDIT.md` now contains both `# ROUND 6 — F1-F3 closure
  and final evidence audit` (line 1781) and `# ROUND 7 — R6-2/R6-3 closure`
  (line 1990), closing round 7's second condition (the round-6 section had
  never been registered).
- **Verbatim preservation:** `research/external_tech/evidence/audit/round6/
  INDEPENDENT_MASTER_AUDIT_round6.md` and `.../round7/
  INDEPENDENT_MASTER_AUDIT_round7.md` are snapshots of this file. I extracted
  the `# ROUND 6` and `# ROUND 7` sections from the master and from each copy
  and diffed them: **byte-identical** (the only delta is the trailing
  `---` inter-section separator that belongs between sections, not inside
  them). Round 6's ACCEPT verdict text and round 7's REJECT verdict text
  (with the exact remaining condition) are both preserved unaltered.

## 3. Code identity — log certifies exactly this tree: **PASS**

`git diff --stat b01bbfd..HEAD` (documentation and evidence only, 13 files):

```
 AUDIT_REPAIR_HISTORY.md                            |   45 +
 FINAL_OWNER_HANDOFF.md                             |   14 +-
 INDEPENDENT_MASTER_AUDIT.md                        |  418 +++++
 MASTER_ENGINEERING_FINAL_REPORT.md                 |   15 +-
 WORK_PROGRESS.md                                   |   7 +-
 research/external_tech/evidence/audit/README.md    |   8 +
 .../audit/round6/INDEPENDENT_MASTER_AUDIT_round6.md| 1984 +
 .../audit/round6/round6.meta.json                  |   55 +
 .../audit/round6/sessions/…audit-round6-cd7697.jsonl| 103 +
 .../audit/round7/INDEPENDENT_MASTER_AUDIT_round7.md| 1984 +
 .../audit/round7/round7.meta.json                  |   55 +
 .../audit/round7/sessions/…audit-round7-5e643b.jsonl|  88 +
 .../audit/v16_6_full_suite_gated.log               |   10 +-
 13 files changed, 4768 insertions(+), 18 deletions(-)
```

`git diff b01bbfd..HEAD -- '*.py' '*.mjs' '*.sh' 'deploy/*'` → **empty (0
bytes)**. The code the log certifies (`b01bbfd`) is byte-identical to the
code at this HEAD; no frozen strategy, config, risk or qualification file is
touched by the delta.

## 4. Cache disclosure — README names both caches: **PASS**

`research/external_tech/evidence/audit/README.md` (added in `df46607`, lines
40–46) names both untracked runtime caches — `data/funding_schedules.json`
(funding-cadence evidence for the coverage tests) and
`data/instrument_metadata.json` (instrument metadata) — states a fresh
worktree must copy or regenerate them, names the seven documented
coverage/finance tests that fail without them, and points at
`v16_5_missing_cache_proof.log` as the demonstration of exactly that
difference. That log is present and listed in the README's evidence table
("the seven tests that failed in the fresh worktree, passing with the cache
present"). Round 7's non-blocking follow-up (F4 second half) is closed.

## 5. Focused set re-run: **168 passed, 0 skipped, 0 failed**

Environment: disposable MariaDB gates started via
`bash tools/test_env_mariadb.sh start` (forwarders 43367/43368 listening,
three throwaway schemas created, password kept in `/tmp/ve-test-db.pass`,
0600), URLs exported, `VIZHI_FUNDING_OFFLINE=1`, then:

```
PYTHONPATH=.:tests python -m pytest \
  tests/test_freepi_audit_policy.py tests/test_v16_5_audit_remediation.py \
  tests/test_v16_4_system_reliability.py tests/test_v16_3_settlement_sync.py \
  tests/test_v16_2_missing_evidence.py tests/test_v16_1_audit_remediation.py \
  tests/test_collector_v14.py tests/test_engine_no_lookahead.py \
  tests/test_final_security_v15.py -q -rs
=>  168 passed, 8 warnings in 169.43s (0:02:49)
```

Identical to round 7's focused-set result (168/0/0, which included the new
R6-2 policy test). Afterwards: `test_env_mariadb.sh stop` reported "schemas
dropped and forwarders stopped"; `ss -lnt` shows no 43367/43368 listener and
`SHOW DATABASES` confirms all three disposable schemas absent (only
pre-existing unrelated schemas remain). Password file still 0600, in `/tmp`.

## 6. Strategy evidence — unchanged since `b20177b`: **PASS**

`git diff --stat b20177b..HEAD -- research/external_tech/evidence/strategy/`
shows exactly the three files already documented in round 6 (D-3):
`gold_oil_lab_tp6.json` (+7, regeneration timestamp and the validation-note
object), `gold_oil_trades_tp6.json` (first-committed trade file),
`summary.json` (41 lines). I diffed this delta against the same delta at
`b01bbfd`: **byte-identical** — no strategy JSON or verdict has changed since
round 7's certification, and the delta itself is the round-5-verified
metadata/regeneration set, not a strategy change.

## New findings

None blocking. Two INFO notes, both already-disclosed classes:

- **R8-1 (INFO):** the regenerated log's wall time is 652.81 s vs 389.21 s
  for the 1842 run — a ~1.7× slowdown on the same host with +1 test. Machine
  load, not a code change (the only code delta at `b01bbfd` is one test file
  plus a comment, and the focused set is green). Recorded so the duration
  change is not mistaken for a regression.
- **R8-2 (INFO):** the `round7/` evidence snapshot correctly does **not**
  contain the round-6 section (it froze the master as round 7 found it,
  before the register was repaired); the round-6 text is preserved in
  `round6/` and now in the master itself. Chain is coherent, no action.

## Verdict

**ACCEPT.** Round 7's exact remaining condition and both follow-ups are
closed with direct proof:

> The committed gated log is regenerated at `tested_sha b01bbfd…` showing
> exactly `1843 passed, 0 skipped, 0 failed, 31 subtests`, `RC=0`, gates and
> redaction intact, no `SKIPPED` lines, and it is git-tracked; the register
> carries both round 6 and round 7 verbatim and preserves them under
> `evidence/audit/round6|round7/`; the certified code is byte-identical to
> this HEAD; the README names both runtime caches; the focused set is
> 168/0/0; strategy evidence is unchanged since `b20177b`.

No remaining condition. The evidence chain b01bbfd (fix) → gated log at
b01bbfd → df46607 (docs/register/evidence) is coherent and complete.

**What I could not verify:** the full 1843 green suite was not re-executed by
me at this HEAD (this worktree lacks the untracked runtime caches and
`node_modules`, and creating them would have written into the audited tree);
the log's internal consistency (count, gates, redaction, SHA, timing chain)
and the 168/0/0 focused set are my direct evidence. The `v16_5_missing_cache_proof.log`
content is taken as previously verified in rounds 2–6 rather than re-executed.

*End of round 8. No source was edited, no service was deployed or restarted,
nothing was promoted; the only repo file written is this section; the
disposable MariaDB environment was started and stopped by me and left
stopped; `git status --short` is clean.*
