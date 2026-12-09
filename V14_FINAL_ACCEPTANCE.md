# V14 — final acceptance (staging release candidate)

| Item | Value |
|---|---|
| Branch | `release/v14-financial-integrity` |
| Parent release | `1d073705e89c7b401133c4ee1056832411530163` (V13, verified) |
| Release-candidate code commit | V15 tested code `dbea66e7411fe8c6d8a5071aabd09eca91844314` (supersedes RC1 `3ddaad6`, RC2 `5ae5f58`, RC3 `90199f0`) |
| Tested at | 2026-12-09 11:26–11:35 UTC (RC1), 12:20–13:25 UTC (RC2), 15:00–15:30 UTC (RC3), 16:00–17:05 UTC (RC4, V15 final) |
| Deployment | **PASS — staging `dbea66e`, 2026-12-09T21:56:42Z** |
| Live trading | **not enabled, not possible from this work** |

---

## 1. Test result (authoritative run)

```
cd /home/ubuntu/edge-v14
PYTHONPATH=.:tests \
STAGING_DATABASE_URL='mysql+pymysql://…@127.0.0.1:43367/vizhi_edge_staging' \
AUDIT_DEFECT_DB_URL='mysql+pymysql://…@127.0.0.1:43367/vizhi_defect_test' \
AUDIT_NATIVE_DB_URL='mysql+pymysql://…@127.0.0.1:43368/vizhi_native_test' \
.venv/bin/python -m pytest tests -q -rs
```

**1647 passed, 0 failed, 0 skipped, 31 subtests passed — 397.18 s.** (RC4,
after the V15 final engineering completion. RC3 was 1611.)

| Run | Result |
|---|---|
| V13 baseline (clean worktree at `1d07370`) | **1466 passed, 11 skipped** (716 s) |
| V14 without the optional schemas / node deps | 1550 passed, 3 skipped |
| V14 RC1 with MariaDB schemas + node/playwright | 1553 passed, 0 skipped |
| V14 RC2 after the first audit remediation | 1585 passed, 0 skipped |
| **V14 RC3 after the second audit remediation** | **1611 passed, 0 skipped** |
| **V14 RC4 after the V15 final remediation** | **1647 passed, 0 skipped** |
| New first-audit reproduction tests (`test_chatgpt_audit_v14.py`) | **+32** |
| New second-audit reproduction tests (`test_chatgpt_audit_v142.py`) | **+26** |
| New tests added (RC1) | **+76** (`test_funding_integrity_v14.py` 33, `test_v14_operations.py` 28, `test_collector_v14.py` 7, `test_db_readonly_v14.py` 5, `test_v14_mariadb.py` 4; 1 flaky measurement corrected) |

MariaDB coverage is real, on disposable instances only (`127.0.0.1:43367/43368`,
`--skip-grant-tables`, databases `vizhi_edge_staging`, `vizhi_defect_test`,
`vizhi_native_test`). The guards inside those tests refuse any other host/port.

Targeted suites re-run after the final edits:

| Suite | Result |
|---|---|
| `test_chatgpt_audit_v142.py` (second audit, B01–B05) | 26 passed |
| `test_funding_integrity_v14.py` + `test_funding_ledger.py` + `test_paper_funding.py` | 78 passed |
| `test_v14_operations.py` | 28 passed |
| `test_collector_v14.py` + `test_db_readonly_v14.py` | 12 passed |
| `test_v14_mariadb.py` | 4 passed |
| `test_mariadb_staging.py` + `test_settlement_concurrency.py` + `test_independent_audit_cases.py` + `test_acceptance_execution_evidence.py` | 64 passed |

---

## 2. Defects: every audit finding closed

| ID | Severity | Status | Correction |
|---|---|---|---|
| H1 | HIGH | **FIXED** | Instrument type from venue metadata; funding settlement engine wired into the engine; proven on a book copy: 15 settlements, +0.08200753 USDT, ledger == equity delta, 0 missing / 0 unexpected |
| H2 | HIGH | **FIXED** | Per-venue discovery with TTL cache, bounded retry/backoff, rate limit, interval change points, fail-closed; Binance + Gate validated independently (7/7, isolation true); BAS/USDT resolved by discovery |
| M1 | MEDIUM | **FIXED (units prepared, not enabled)** | Continuous unit + 15-min self-check timer + heartbeat + gap accounting + bounded rotation |
| M2 | MEDIUM | **FIXED** | `ops/service_guard.py` refuses C2 and every non-staging unit |
| M3 | MEDIUM | **FIXED** | Realised vs MTM equity, fees, funding, unrealised published; unknown price ⇒ `null`; per-strategy stake (100/100/1000) instead of a single 1000 |
| M4 | MEDIUM | **FIXED** | Per-venue availability report; description no longer promises oil on a venue that does not list it; strategy pairs unchanged |
| M5 | MEDIUM | **FIXED** | Durable funding-evidence ledger exposed in monitor, verifier, API and report |
| L1 | LOW | **FIXED** | No more `requires "apiKey"` ERROR in paper mode (the deployed V13 logged it again at 11:17:46 today — reproduced) |
| L2 | LOW | **FIXED** | A cache hit counts as an evaluation |
| L3 | LOW | **JUSTIFIED** | 4 MB is SQLite's auto-checkpoint threshold; sizes now recorded every sample |
| L4 | LOW | **CORRECTED DOC** | Subscription row is expected; closure document amended |
| L5 | LOW | **JUSTIFIED** | `vizhi-demo-funding.timer` is a one-shot pinned to 2026-12-06; it fired and completed |
| V1–V10 | — | **FIXED** | Root-cause variants (8 h grid, venue clock jitter, pre-listing entry, Gate close-path funding drop, post-close settlement, two stake-base errors, MariaDB column overflow, writable reporting handler, flaky size witness) |
| B01–B05 | HIGH | **FIXED** | Second audit: deferred books retried, per-book/per-venue breakers, venue-scoped marks, coverage classified per obligation, monotonic settlement deadlines — `CHATGPT_AUDIT_REMEDIATION.md` §13 |
| V15 F/S | HIGH | **FIXED** | Final engineering/security closure: worker concurrency, evidence cache, obligations, lifecycle, marked equity, account risk, paper/live separation, money API, TLS/key/guard/preflight/monitor — `FINAL_ENGINEERING_ACCEPTANCE.md` |

---

## 2.1 Independent audit (A01–A12) — all closed

An independent ChatGPT source-code audit of `238f44a` raised 12 release
blockers. Every one reproduced before it was fixed; the reproduction tests live
in `tests/test_chatgpt_audit_v14.py` (32 tests, currently all passing) and the
full record — reproduction, fix, evidence, variants, and the two corrected
*test* expectations — is `CHATGPT_AUDIT_REMEDIATION.md`.

| ID | Finding | Status |
|---|---|---|
| A01 | Settlement grouping ignored user/strategy/venue/account | **FIXED** — scope `(venue, pair, venue_account)`; cross-venue rows refused on write and flagged on read |
| A02 | Verifier reported PASS on reconciliation errors | **FIXED** — `funding_migration` (schema) split from `funding_financial` (money); an error/missing/unexpected is never a pass |
| A03 | Static schedules beat venue evidence | **FIXED** — dynamic-first in reconciliation, preflight and `funding_reconcile`, labelled source |
| A04 | Summary ignored coverage gaps; tautological check | **FIXED** — authoritative row sum checked against two independent readings; coverage gaps fail the book |
| A05 | Synchronous venue I/O in the trading loop | **FIXED** — `core/funding_worker.py` (enqueue p95 0.014 ms); settle bounded by a monotonic budget |
| A06 | Runbook/units not executable | **FIXED** — no placeholder paths, `tools/v14_deploy_check.py` renders and validates units, venv, backup, restore, rollback |
| A07 | Stale metadata, unknown kind, no refresh | **FIXED** — age-bounded cache, market re-read, unknown ⇒ error/`None` |
| A08 | Silent omission from caps/truncation | **FIXED** — `omitted`/`deferred`/`truncated` reported and fail coverage |
| A09 | Candle close presented as exact settlement mark | **FIXED** — `venue_mark` vs `venue_close`, `exact_marks`/`estimated_marks`, `mark_exact` |
| A10 | Missing/expired evidence could pass | **FIXED** — empty evidence ⇒ unresolved; monitor `funding_evidence` (status + age) wired to the real service |
| A11 | MTM was a bracket-exit simulation | **FIXED** — `equity_mtm`/`unrealised_pnl` (mark) vs `equity_bracket`/`unrealised_bracket` (clamped) + `valuation` |
| A12 | Closed-only / inactive books had no summary | **FIXED** — books enumerated from the data (`trades ∪ paper_funding ∪ funding_coverage`) |

Additional evidence for this round, all produced on `/tmp` copies:

| Check | Result |
|---|---|
| `v14_deploy_check.py` on a staging-DB copy (release checkout) | `ok: true` — units, venv, backup, restore, rollback, runbook, monitor lifecycle |
| `deploy_preflight.py` on the same copy | `ok: true`, `funding_coverage.unresolved == []` |
| `staging_verify.py` on the same copy | `funding_migration.ok`, `funding_evidence.ok` (4/4 pairs `fresh`, incl. BAS/USDT); `funding_financial.ok` **false** with 17 missing settlements — correct, because the copy runs V13 data that never booked funding |
| `audit_a05_latency.json` | enqueue p50 0.0105 ms / p95 0.0141 ms; slow-venue settle bounded at 0.561 s with a 0.25 s budget |

---

## 3. Evidence

| Evidence | Path |
|---|---|
| Venue validation (Binance + Gate, isolation) | `research/external_tech/evidence/funding_v14/venue_validation.json` |
| Migration / backup / restore / rollback on copies | `…/funding_v14/migration_restore.json` |
| Cost (p50/p95/RSS/provider calls) | `…/funding_v14/perf_bench.json` |
| Deployment preflight on a copy (`ok: true`) | `…/funding_v14/preflight.json` |
| Funding reconciliation before/after on a book copy | `…/funding_v14/h1_reconciliation.json` |
| Browser screenshots (390 px / 1440 px) | `…/funding_v14/screens/` |
| A05 latency / isolation measurement | `…/funding_v14/audit_a05_latency.json` |
| Audit remediation record (A01–A12) | `CHATGPT_AUDIT_REMEDIATION.md` |
| Pre-registered 7-day criteria | `research/REPORTS7D_ACCEPTANCE_CRITERIA.md`, `research/reports7d_acceptance_criteria.json` |
| Defect register and method | `V14_FUNDING_INTEGRITY.md` |
| Runbook | `V14_DEPLOYMENT_RUNBOOK.md` |

Measured preflight (`ok: true`): writers 0, backup integrity ok, counts match,
migration complete, restore ok, funding coverage resolved (incl. BAS/USDT via
venue discovery), runbook complete.

Measured cost on a book copy, 200 warm cycles: cold 0.216 s, warm p50 48.6 ms /
p95 66.4 ms / max 85.8 ms, RSS +0.0–0.1 MB, 8 provider calls over 201 passes,
4 cache entries, evidence file bounded.

Browser check (headless Chromium, logged in as the staging paper account):
no horizontal overflow (`scrollWidth == clientWidth` at 390 and 1440 px), no
overlapping KPI cards, **no clipped label** after the sub-line fix, zero console
errors. The first measurement *did* find a clipped label
(`Realised $101.49 · fees $0…` at 390 px) introduced by the new breakdown; it
was fixed by moving the breakdown into the wrapping summary strip and the
tooltip.

---

## 4. Discipline: what was not done

* No deployment, no production change, no live trading.
* No strategy parameter, risk limit or qualification threshold changed.
* `vizhi-c2-paper`: **untouched** — `NRestarts=0`, `MainPID=682404`, started
  2026-12-08 06:30:02 UTC, 848 cycles, equity 1005.4171, state `created`
  unchanged.
* `vizhi-staging-engine`: **untouched** — `NRestarts=0`, `MainPID=718621`,
  heartbeat 32 s old at 11:20 UTC.
* Seven-day collector: **untouched and running** (PID 719666, up 1 d 03 h);
  existing reports preserved (no file rewritten by this work).

### 4.1 Disclosures (both are in the defect ledger)

1. **One unintended schema write to the live staging database.**
   A H1 reproduction probe opened the live database through the default
   `DBHandler`, so `create_all` created the new empty `funding_coverage` table
   (2026-12-09 10:44Z). No existing data changed: `users 5`, `user_settings 5`,
   `trades 4`, `paper_funding 0`, `bot_state 47`, `subscriptions 7`,
   `signal_events 5` — identical to the V13 audit; `integrity_check ok`,
   `foreign_key_check []`. The table was not dropped (a second write for
   cosmetic reasons). Prevention is code: `DBHandler(read_only=True)` /
   `VIZHI_DB_READONLY=1` skip migrations and set `PRAGMA query_only`, all
   read-path tools use it, and 5 tests pin it.

2. **One unintended restart of `vizhi-staging-web` at 11:17:45Z.**
   While stopping a throwaway dashboard used for the browser check I used a
   broad `pkill -f gunicorn`, which also matched the staging dashboard. systemd
   restarted it immediately (`NRestarts 0 → 1`); it is `active` and answering
   HTTP 200. No data was touched (the web process holds no trading state), the
   engine and C2 did not restart, and paper trading never stopped. The restart
   did reproduce L1 (the V13 `requires "apiKey"` ERROR appears in
   `journalctl` at 11:17:46), which is fixed in V14 but not deployed.

---

## 5. Remaining risks / not verified

| # | Risk | Why it remains |
|---|---|---|
| R1 | Deployment status | **RESOLVED** — V15 `dbea66e` deployed to staging; funding booked, monitor active, 24-hour window running. |
| R2 | Funding booking is unproven over a live 24 h window | The engine path ran on book copies only; the first deployed cycle is the real test (the runbook §6 lists exactly what to look at). |
| R3 | Gate close-path funding (V4) has no live book | Fixed and unit-tested against the adapter's real signature; there is no Gate paper book in staging to observe. |
| R4 | Venue endpoints are public and can change shape | Fail-closed by design (UNRESOLVED + evidence error), and the error is now visible in `funding_coverage`; not a silent failure mode. |
| R5 | Mark-to-market equity depends on public ticker availability | When unavailable the API returns `null` with a problem list — never 0. |
| R6 | The 7-day window still cannot support a performance claim | Pre-registered: `INSUFFICIENT EVIDENCE` is the expected verdict unless `n ≥ 20`, DSR ≥ 0.95 and `P(DD≥10 %) ≤ 5 %`. |
| R7 | The live `funding_coverage` table predates the deployment | Harmless: empty, additive, unused by V13. |
| R8 | Old reports were produced with the 1000-stake base | They are preserved unchanged (required); any comparison must use the corrected stake. Recorded in the acceptance criteria §5. |

---

## 6. Deployment readiness

**DEPLOYED to staging — V15 `dbea66e`; 24-hour window running.**

| Gate | Result |
|---|---|
| Full suite incl. MariaDB | PASS (1647 / 0 failed / 0 skipped) |
| Migration on a copy from the V13 schema | PASS (counts unchanged) |
| Backup / restore on copies | PASS (integrity ok, counts equal) |
| Rollback path | PASS (code rollback needs no data rollback; additive schema) |
| Preflight on a copy | PASS (`ok: true`) |
| Runbook completeness (preflight keyword check) | PASS |
| Runbook/units executable (`v14_deploy_check.py`) | PASS (no placeholder, venv, backup, restore, rollback, lifecycle) |
| C2 protection | PASS (guard refuses; unit list excludes it) |
| Cost inside the 60 s cycle | PASS (p95 ≤ 91 ms; funding I/O now off-loop: enqueue p95 0.014 ms) |
| Monitoring units | Prepared, **not enabled** (enabling is part of the deployment) |

Deploying requires a separate owner approval and the procedure in
`V14_DEPLOYMENT_RUNBOOK.md`. Nothing in this work authorises it.
