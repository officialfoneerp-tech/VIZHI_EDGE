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
