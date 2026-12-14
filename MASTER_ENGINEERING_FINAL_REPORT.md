# VIZHI EDGE — Master Engineering Final Report

**Cycle:** V16.4 system-wide stabilization and final qualification
**Code base:** `7723ee7` (V16.3) + this cycle, branch
`fix/v16.4-system-reliability`
**Deployed at audit start:** `937f4b9` (V16.3 staging)
**Latest GitHub evidence at start:** `caacc897861d7770b117d0945f9b05c5677c3ed2`
**Report date:** 2026-12-13
**Verdict:** **PASS for owner-approved staging deployment of V16.4.** The
deployed V16.3 24-hour report is **FAIL** and remains so; this cycle fixes the
systemic causes behind it. Production and live trading remain off.

No production deployment, no strategy/risk change, no real-money trading, no
fabricated evidence. C2 was not interrupted by this cycle; the collector was
restored after the host reboot (it had been dead).

---

## 0. V16.5 independent-audit remediation (2026-12-13)

An independent auditor (Free Pi, `deepseek-v4-flash`, isolated worktree at
`8dfdbbb`) reviewed V16.4 and returned **REJECT** on the *claims*, not on the
fail-closed mechanics. Its report is `INDEPENDENT_MASTER_AUDIT.md`; every
finding is reproduced, fixed and tested in V16.5, and the repair trail is in
`AUDIT_REPAIR_HISTORY.md`. Corrections that change numbers in this document:

* **H1** — the engine built the funding worker with a literal `5.0` budget while
  this report said 15 s. `main.py` now uses `DEFAULT_BUDGET_S` (15 s); the
  report's number is now true by construction, with a regression test.
* **H2** — the statement that a 300 s retry was "longer than the monitor's
  boundary sample gap" was wrong: the monitor samples every 900 s. The real
  mechanism was repeated deferral at a 5 s budget; the wording below is fixed.
* **M2** — the 90,688 s recovery gap skipped **4** six-hour slots, not 3. The
  arithmetic is corrected here and in
  `research/external_tech/evidence/audit/v16_5_recovery_gap_correction.json`;
  the original evidence file is preserved, not overwritten.
* **M3/M4/M5/M6/M7/M8/L1/L3** — `status.ready`, the supervisor `restarts`
  counter, the funding-coverage freshness age, naive heartbeat parsing, the
  deploy gate for the recovery units, the unbounded restart policy, the
  default collector age and the post-push summary ordering are all fixed and
  covered by `tests/test_v16_5_audit_remediation.py`.
* **Round 2 of the same audit** rejected the first repair for claims the code
  did not support and one installer regression. Closed in round 3: a single
  unit renderer (`v14_deploy_check --render-dir`, so `install.sh` cannot write
  a dead interpreter), one canonical missed-slot definition shared by the
  checkpoint, the supervisor and the collector ledger (with jitter tolerance),
  `WORK_PROGRESS.md` corrected, the unreachable-config / `status.ready`
  overstatements removed, an explained green full-suite log beside the red one,
  and the report-timer next-elapse bound implemented. See
  `AUDIT_REPAIR_HISTORY.md` round 3.

The V16.4 evidence below is retained as recorded; this section states what the
audit changed.

### V16.6 — round-3 ACCEPT and its six follow-ups (2026-12-14)

The independent auditor (Free Pi, same account, isolated worktree) re-ran after
the free quota refilled and returned **ACCEPT with six follow-ups**. It
recomputed every strategy table from the committed trade lists and found them
exact; no look-ahead, no cost error, no hidden losing strategy, and the verdict
rule applied consistently. All six are closed:

| Follow-up | Closure |
|---|---|
| R3-1/R3-6 green suite log not committed | `tools/run_gated_suite.sh` writes tested SHA + gates + command; the gated log is committed |
| R3-2 "both halves" OOS prose | replaced with "in sample and out of sample" |
| R3-3 V15 test no longer pinned `config=` | the test now asserts `db=db` and `config=config` at every call site |
| R3-4 gold `validation_ok:false` / doubled-cost row | explained in the JSON and report; doubled-cost recomputed positive (exp +0.20…+0.44 R, PF 1.34–1.87) |
| R3-5 gold per-trade not committed | `gold_oil_trades_tp6.json` (175 trades) committed |
| (coverage) 3 no-lookahead skips, 16 env gates | committed real-market fixture + disposable MariaDB + UI toolchain; final run has **0 skips** |

**Final gated regression** at `a44a260` (log includes the SHA in its header):
**1829 passed, 0 skipped, 0 failed, 31 subtests**.

**Integrated endurance and recovery** (`tools/v16_6_endurance_recovery.py`):
E1 real collector double-run (no fabrication), E2 supervisor restart/SIGTERM,
E3 corrupt/locked/unreadable DB fail-closed then restore, E4 funding deferral
retry, E5 repeated paper cycles (0 errors, RSS +0.4 MB) — all PASS. The staging
deployment drill is **20/20 PASS** including rollback/roll-forward; the only
prior failure, `pip-audit`, is now an explicit documented exception for four
orjson advisories that have **no patched release** (orjson is a hard ccxt
dependency), with `orjson>=3.13,<4` pinned as the least-exposed release.

**Round 4 verdict: ACCEPT** on `be0b2fc` (tested code `a44a260`). The auditor
confirmed the delivered diff was docs/evidence only, the gated log genuine and
not hand-written, the strategy numbers byte-identical to round 3, and re-ran
154 focused + 5 no-lookahead + 69 MariaDB-gated tests plus the E1–E5 harness
with zero skips. Its only non-blocking item was that its own worktree had no
`node_modules`, so the 3 UI tests skipped there.

**Round 5: ACCEPT with one condition** (F1, a time-bomb test that broke the
reproducibility of the committed suite log), plus two non-blocking notes (F2
harness cleanup, F3 audit-meta privacy). F1–F3 are fixed at `6ff7fd8` and the
log regenerated; **round 6 verified them and returned ACCEPT with no remaining
condition**. Rounds 5 and 6 ran on **GLM 5.3 Flash** (`glm-5.3-flash`,
`free_unlimited`, zero credit balance) through the corrected Free Pi
integration: catalog-driven selection, one stable session, no paid fallback.

**Final gated regression** at `b01bbfd` (after the R6-2/R6-3 follow-ups):
**1843 passed, 0 skipped, 0 failed, 31 subtests**, and the log is committed with
that SHA in its header. **Round 7 rejected on evidence hygiene** (the log was
not yet committed and the round-6 section was missing from the register — no
code finding); both were fixed, and **round 8 returned ACCEPT with no remaining
condition** at `df46607`.

The independent audit chain is therefore complete: rounds 1–2 REJECT (fixed),
round 3 ACCEPT-with-follow-ups (closed), round 4 ACCEPT, round 5 ACCEPT-with-
condition F1 (fixed), round 6 ACCEPT, round 7 REJECT-on-evidence (fixed), round
8 ACCEPT. Models: `deepseek/deepseek-v4-flash` (legacy id) in rounds 1–4, then
**GLM 5.3 Flash** (`glm-5.3-flash`, `free_unlimited`) in rounds 5–8 through the
corrected integration.

## 1. Executive summary

The V16.3 24-hour report failed for five samples and one continuity check.
The audit traced them to **three systemic causes**, not five independent bugs:

1. the **seven-day collector was not service-managed** (started with `nohup`),
   so the 2026-12-12 host reboot killed it and nothing restarted it
   (`current pids []`, 1 of 4 expected runs);
2. the **funding worker's fixed 5 s budget** deferred scopes during the first
   pass after restart and at the 02:00 boundary; each retry hit the same 5 s
   budget and re-deferred, so the scope was still deferred across the monitor's
   900 s boundary sample;
3. an **external host maintenance reboot** (kernel 7.0.0-1020 boot at 18:30,
   manual `apt-get upgrade` at 18:33, reboot at 18:34) restarted every unit;
   systemd recovered engine/web/C2/monitor, but the unmanaged collector never
   came back.

The monitor and report were **correct** to fail those samples. The durable
corrections are service management, checkpointed recovery, boot verification,
adaptive worker budgets and faster deferred retries, plus reporting/storage
hardening. V16.3's first sample (deferred coverage) is preserved as history;
the window was not reset.

---

## 2. Root-cause register (common causes, V13 → V16.3)

| ID | Common cause | Historical symptoms | Durable correction in V16.4 |
|---|---|---|---|
| RC-1 | **Unmanaged long-lived processes** | monitor one-shot died silently (V14); collector died at the 2026-12-12 reboot (V16.3); report one-shot had no retry | systemd units with `Restart=always`; collector supervisor + checkpoint; boot verification |
| RC-2 | **Fixed budgets under variable external latency** | 5 s worker budget deferred a scope at startup and 02:00 (V16.3); settlement booked at boundary +30 s (V16.2) | 15 s normal / 30 s warm-up budget; 60 s deferred retry; pending/deadline settlement synchronization |
| RC-3 | **External host maintenance** | glibc postinst restarted all units at 06:27 (V15); kernel/manual upgrade reboot at 18:34 (V16.3); Dec 4 disk-full | auto-start units, boot verification, reboot/gap evidence; prevention is an owner infrastructure policy |
| RC-4 | **Ephemeral/runtime state in tracked or volatile paths** | tracked metadata cache blocked rollback (V15); monitor evidence rotation; /tmp worktrees | runtime caches untracked; persistent monitor/collector state; unique release evidence dirs |
| RC-5 | **Fail-closed semantics conflating unknown / not-yet / missing** | empty settlement window failed (V15); settled-without-cadence passed (V16.1); pending boundary failed (V16.2) | verified-zero, independent `complete`, explicit 120 s deadline, bounded retry, fail-closed unknown |
| RC-6 | **Missing durable identity across restarts** | `sample_no` reset, `NRestarts` reset, collector gap invisible | monitor state (run id, cumulative samples, boot id), InvocationID, collector checkpoint |
| RC-7 | **Reporting automation environment drift** | datetime JSON crash (V15); rotated evidence missed; `gh` missing from service PATH (V16.2); `git:null` summary | safe serialization, all rotations, PATH/HOME, remote SHA/content verification, committed `delivery.json` |
| RC-8 | **Verification/observability attribution gaps** | `ok:false, critical:[]`; mark-quality dict mislabelled; false PASS on missing evidence | named criticals, quality-record parsing, missing-evidence gates (V16.1/V16.2) |
| RC-9 | **Deployment/rollback coupling to a mutable tree** | rollback blocked by dirty tracked cache (V15); service started on unverified tree (V16.1) | prepared checkout, foreign-change refusal, exact-SHA verification, financial fingerprint |
| RC-10 | **Storage growth without a governed plan** | Dec 4 “No space left on device”; +9.1 GB during the V16.3 window (mostly other projects/caches) | retention plan (dry-run), protected-data rules, monitor disk evidence; deletion requires approval |

Historical mapping: V13 funding vacuity → RC-5; V14 static evidence/worker DB
path/one-shot monitor → RC-1/RC-4/RC-5; V15 boundary false positives, 06:27
glibc restart, report serialization, rollback block → RC-2/RC-3/RC-4/RC-7/RC-9;
V16.1–V16.3 false PASS, rollback order, report identity, pending settlements →
RC-5/RC-6/RC-7/RC-9.

---

## 3. Corrections implemented in V16.4

| Area | Change | Tests |
|---|---|---|
| Collector recovery | `tools/collector_checkpoint.py`, `tools/collector_supervisor.py`, `deploy/vizhi-collector.service`; checkpoint records last run, gap and missed intervals; no fabricated runs | checkpoint, supervisor restart/gap, child failure |
| Boot recovery | `tools/boot_verify.py`, `deploy/vizhi-boot-verify.service`; verifies services, collector freshness, DB integrity/FK, heartbeat, funding coverage freshness, report timer; writes per-boot evidence | healthy + 6 failure modes |
| Funding worker | `DEFAULT_BUDGET_S 15`, warm-up `30`, deferred retry `60`; first pass per book uses warm-up; the engine now passes `config` at both call sites, so `paper.funding_budget_s` is reachable; `status.ready` requires a completed settle (no UI consumer yet — see §0) | warm-up budget, retry interval, ready semantics, budget wiring |
| Reporting | verified push now commits `delivery.json` (remote SHA + report hash) after the report commit; CLI requires delivery verification | local bare-remote generate/push |
| Retention | `tools/retention_plan.py` dry-run; protected data never proposed; `--apply` refused | protected/cache classification, apply refusal |
| Operational recovery | collector unit installed and running; boot-verify unit installed and PASS; report timer re-armed daily 14:05 | live evidence |

Previously delivered durable work still in force: settlement pending/deadline,
rollback safety, report rotations/PATH, monitoring identity, financial
fingerprint, deploy rehearsals.

---

## 4. Failure simulations and regression

### New V16.4 simulations (`tests/test_v16_4_system_reliability.py`, 18)

| Scenario | Result |
|---|---|
| Collector log missing / unreadable / stale | fail closed; no fabricated runs |
| Supervisor with previous boot id | reboot detected, startup gap and missed intervals recorded; child restart returns non-zero |
| Boot verification: service down, collector stale, DB corrupt/locked, heartbeat stale, timer disabled | each fails; healthy stack passes |
| Funding warm-up budget then normal budget | 30 s then 15 s; retry ≤60 s |
| Report delivery after verified push | `delivery.json` committed on the remote, SHA/content verified |
| Retention plan | protected DB/backups/evidence never proposed; cache candidate flagged; `--apply` refused |

Existing simulations retained: host/reboot and monitor identity, DB
backup/restore/recovery, exchange timeouts/429/partial pages, delayed /
duplicate / missing / zero-rate settlements, network failures, worker backlog,
storage pressure plan, concurrent customer books, failed deployment and
rollback, report authentication failure.

### Full regression, every environment gate enabled

```
STAGING_DATABASE_URL=…/v16_disposable  AUDIT_DEFECT_DB_URL=…:43367/…
AUDIT_NATIVE_DB_URL=…:43368/…          PYTHONPATH=.:tests
.venv/bin/python -m pytest tests -q -rs
```

```
1800 passed, 3 skipped, 0 failed, 31 subtests passed in 351.68s (0:05:51)
```

The three skips are `test_engine_no_lookahead.py` cases whose real-bar fixture
produced no setups (`sd_v2`/`adaptive`); they are data-dependent, not
environment gates, and are disclosed rather than forced. No-lookahead is still
covered by the funding-carry test and the causal-join tests.

The disposable MariaDB schemas and UI toolchain were enabled for the run and
removed afterwards; the worktree carried the host's untracked runtime caches.

---

## 5. Recovery and financial-integrity evidence

### 2026-12-12 reboot

* boot 7.0.0-1020 at 18:30:27, second boot at 18:34:36 (systemd-reboot);
* `apt-get upgrade -y` at 18:33:15 (`Requested-By: ubuntu`), kernel already
  7.0.0-1020; **no OOM/panic**;
* engine/web/C2/monitor auto-started at 18:34:51 (PIDs 994/998/993/995), C2
  state recovered, no financial loss;
* collector did **not** recover (nohup); restarted at 15:43:19Z under the new
  unit, with **90,688 s gap and 4 missed 6-hour intervals** (3 in the
  supervisor state as recorded; corrected by the V16.5 arithmetic fix), then a
  successful run; no missed observation was invented.

### V16.3 report (`caacc89`)

Verdict **FAIL**, correctly: 5 failed samples (startup deferred coverage,
three reboot samples, 02:04 deferred gold coverage), 3 monitor restarts, host
reboot, service identity changes, collector 1/4 expected runs. The 02:04
failure was the 5 s budget deferring one XAU scope and re-deferring it on
every retry until it was caught by the 900 s monitor sample. Both causes are
corrected in V16.4 (budgets) and V16.5 (the engine wiring that made the
advertised 15 s budget real).

### Financial integrity

The ledger, funding rows, C2 state and trade records are unchanged by this
cycle; the V16.3 report's final `staging_verify` was green (exact marks, 0
missing/unexpected/unresolved). Settlement synchronization is verified with
the six real boundaries: pending at +16 s, booked at +30 s, retry resolves at
0.65 s, overdue fails. No settlement was reclassified as healthy.

### Boot verification

`/home/ubuntu/edge-staging/evidence/boot/a416e46c….json`: `ok: true` — engine,
web, C2, monitor and collector active; DB integrity ok; heartbeat fresh;
funding coverage fresh; report timer enabled/active.

---

## 6. Storage

Measured V16.3-window growth: **76.1 → 85.2 GB (+9.1 GB, 72.5 → 81.2 %)**.
In-window writes: `/home/ubuntu` 5.18 GiB (IDB 2.92, `.gradle` 1.19,
`.codex` 0.57), `/tmp` 1.66 GiB, `/var` 0.29 GiB; plus **2.08 GiB
deleted-but-open** codex files. VIZHI-owned growth: monitor evidence 1.3 MB,
backups 20.7 MB, collector 48 KB, journal 139 MB. Disk is 64 % after the
owner's cleanup.

The retention plan is dry-run only; protected databases, backups, monitoring
and collector evidence are never proposed. Cache candidates ≈0.7 GB; review
items ≈4.3 GB belong to other projects. Nothing was deleted.

---

## 7. Remaining blockers and limitations

1. **Host maintenance reboots cannot be prevented from inside VIZHI.** The
   stack now auto-recovers and verifies itself at boot; preventing a
   kernel/upgrade reboot requires an owner infrastructure/maintenance-window
   policy (and a decision on unattended upgrades). Not changed here.
2. **V16.4 is not deployed.** The recovery bridge (collector unit, boot
   verification) is installed from `/home/ubuntu/edge-staging/recovery/`; the
   repository contains the same tools and units for the next approved
   deployment. The current staging code remains V16.3.
3. **Three data-dependent no-lookahead tests skip** when the real-bar fixture
   produces no setups; disclosed, not forced.
4. **Storage cleanup is a plan**, not an action; other-project data dominates
   the growth and requires owner approval.
5. **The V16.3 24-hour verdict is FAIL** and remains historical evidence. The
   next window will be reported by the re-armed timer (next
   2026-12-14 14:05Z) and should not repeat the budget/collector causes.
6. **Production and live trading remain off.**

---

## 8. Verdict

**Staging deployment readiness for V16.4: PASS**, subject to owner approval.
All achievable engineering gates pass; the only unresolved items are external
infrastructure policy and disclosed data-dependent test skips. The deployed
V16.3 system is stable, C2 and the restored collector are running, and the
next automatic report is scheduled.

---

## 9. Evidence

| File | SHA-256 |
|---|---|
| `root_cause_evidence.json` | `6e07b67770935fc14ff1d6ab5329b5e2ffbc6fdfc7034063b7d2f32f48d1f934` |
| `full_suite_gated.log` | `34cd48b3801fbd57641b5d5cca57b22b2e9b6f6b2498aa2c2c639a926b4ad16b` |
| `reliability_tests.log` | `a228b3f1833eb837947082e38a94fe51f0e7477979301290e1ad38ec45c646e1` |
| `collector_state_after_recovery.json` | `63465f942ecd4fca7b96feaac4ae92aaf8f21cf89a1c328f04ab02b69d208bac` |
| `boot_verify.json` | `7ac07bde970af0dda903d08278069c0023b73e711b8abd42e843f6ebcc5b1747` |
| `retention_plan.json` | `5e0d340f9052a5484ddb1946420e14330a5921893e0d736ec17e7504f29c9ba2` |

The V16.3 report remains at `ops/release-evidence`:
`caacc897861d7770b117d0945f9b05c5677c3ed2`.
