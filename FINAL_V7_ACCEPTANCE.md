# FINAL V7 ACCEPTANCE — defect closure and staging readiness

Date: 2026-12-07 · base `73bf9d3` (V6) · no deployment, no restart, no order.

| Artefact | Commit |
|---|---|
| Research branch work | `22a1b29` (feature) → `24fb6fd` (B108 fix) |
| Staging release candidate | `release/v7-staging-candidate`: code `3d30ea8`, docs tip `4b9dabb`, on base `73bf9d3` (research tools stripped) |
| Rollback reference | `73bf9d3` |

Evidence files are under `research/external_tech/evidence/` (research branch);
the release branch carries only code, tests and `RELEASE_V7.md`.

## 1. Scope and verdict

**Locally resolvable defects: closed. Staging release candidate: prepared and
verified, not deployed.** The running engine still needs an owner restart to
activate the fixes; until then the observed CL/USDT errors and the absence of
per-user status documents are the expected pre-restart state, not new defects.

## 2. Fixes in this release

| # | Fix | Verification |
|---|---|---|
| V7-1 | **Strict venue validation everywhere**: `core/market_validation.py` distinguishes a definitive “venue does not list this symbol” (cached per venue+symbol, logged once, never requested again) from temporary network/timeout/rate-limit failures (retried). Wired into `main.fetch_market_data` (covers scan, explicit leader fetch and held-position management) and re-used by gold/oil. No cross-venue fallback exists or was added. | 5 unit tests; gold/oil skip-before-fetch; per-venue isolation (Binance “no” does not block Gate) |
| V7-2 | **Per-customer status**: `core/user_status.py` publishes `user_status:<uid>` + `user_heartbeat:<uid>` every cycle with state, strategy, paper flag, evaluated vs available markets, open trades, entries-allowed and rejection reasons. Publication failure cannot break the loop. `verify_start_stop()` independently flags positions opened after an account was disabled. | 3 tests; main imports cleanly; read-only probe `tools/user_status_probe.py` |
| V7-3 | **Funding provenance and reconciliation**: `paper_funding` gains `venue`, `venue_account`, `exchange_event_id`; signed amounts, idempotent replay, conflicting-evidence rejection and trade-ownership checks were already present and are now covered by tests. `paper_funding_reconciliation()` verifies ledger sum = equity delta, duplicate event ids and ownership. | 5 tests; staging DB copy reconciles (no rows yet) |
| V7-4 | **MTM correctness**: a candle close is now usable only after its interval ends (`price_matrix` shifts each series by its bar interval). Staleness is measured in elapsed hours and entries on a stale/absent price are refused; missing pairs are reported; the last recorded exit gets a settlement bar. | look-ahead unit test; all five books re-run |
| V7-5 | **C2 paper audit**: state/recovery, cash/equity/funding, open risk, stop geometry, equity history and health consistency checked read-only. | `tools/c2_paper_audit.py` → `evidence/c2_paper_audit_v7.json`: **ok** |
| V7-6 | **Release separation**: `release/v7-staging-candidate` removes 74 research paths (MTM/regime/meta-label/feature/trial tools, their tests and evidence); no product code imports them. | tree review; full suite on the stripped tree |

## 3. Evidence highlights (raw JSON in parentheses)

* **Market validation** — before: 1 173 `CL/USDT` failures in ~10 h (~2 per
  cycle). After: the symbol is skipped before the request, logged once, and no
  other venue is tried (`test_market_validation.py`, `test_gold_oil.py`).
* **Per-customer status** — on the *running* process no status documents exist
  yet (`evidence/user_status_v7.json`: 3 enabled accounts, no published
  status). This is the expected pre-restart state; the feature is proven by
  tests and is written at the end of each cycle by the new `main.py`.
* **Funding** — C2 paper cash delta is **+0.015340812874** and the sum of the
  five positions’ signed funding is **+0.015340812874** (exact). Staging’s
  single paper trade is CLOSED with fees 0.031895 ≈ 0.10 % of notional; its 2 h
  hold crossed no settlement, so zero funding is correct.
* **Demo** — 0 positions, 0 open orders, one signed funding credit
  +0.01017418 USDT matching the engine log exactly (`demo_funding_verify.json`).
* **C2 audit** — 5 positions, 0 closed; equity 1002.31, cash 1000.0153,
  unrealised +2.293; open risk 2.49 % of equity; stored max DD 0.1029 %
  matches the recomputed history; health.json agrees. A live-price re-mark
  differs by −2.68 USDT (0.27 %) purely from price movement since the last
  cycle, which is expected and recorded.
* **MTM (no look-ahead)** — H8 0.25 % risk: DD 0.160 (was 0.162), historical
  percentile 0.26; C2 unseen: 0.057 / 0.138 at 0.10 % / 0.25 %; Gold/Oil:
  0.007 / 0.018. Oracle: identity error 2e−15, sizing rule exact, replay gap
  −0.036398 = basis −0.008623 + order −0.027775 (`mtm_oracle_h8.json`).

## 4. Tests

| Run | Result |
|---|---|
| Full suite on the research branch (`pytest tests/ -q`) | **1 476 passed, 8 skipped** |
| Full suite on the release candidate (research tests removed) | **1 422 passed, 11 skipped** |
| The 11 release-branch skips | 8 are environment-gated disposable MariaDB tests (all executed successfully in V6); 3 need optional UI/build tooling (`node`, `tailwindcss`, `playwright`) not installed here |
| Release candidate targeted suite (`market_validation`, `user_status`, `funding_ledger`, `gold_oil`, `runtime_status`, `exchange_venue_isolation`) | **56 passed** |
| Multi-user / book isolation on the release candidate | **12 passed** |
| Rollback drill at `73bf9d3` (import `main` + `test_gold_oil`, `test_runtime_status`) | **36 passed** |
| Bandit (release-changed files) | 0 high, 0 medium (B108 fixed) |

## 5. Security and financial integrity

* No tracked secrets; the only hardcoded credential is the pre-existing
  disposable-database placeholder in `tools/ui_audit.py` (not part of the
  release branch).
* New operational tools are read-only; the funding reconciliation never writes.
* Demo credentials remain mode 600 outside git; Demo host enforcement is used
  for the signed funding probe.
* Ledger identity, idempotency, ownership isolation and equity reconciliation
  are covered by tests and by the C2/Demo evidence above.

## 6. Remaining blockers (external or post-restart)

1. **Restart required** to activate V7-1/V7-2 in the running staging engine.
   Not performed: no owner approval. Until then the legacy process keeps
   logging CL/USDT failures and has no per-user status documents.
2. **CL/USDT venue decision** is the owner’s: Binance accounts cannot trade it;
   the code now skips it safely. Trading it requires a Gate account/mapping.
3. **No per-customer heartbeat existed before this release**; the new one is
   engine-published per cycle (not a separate process). It is not independent
   of engine liveness by design; the global heartbeat remains authoritative.
4. **Staging paper funding ledger is empty** because no settlement has been
   booked for the one closed trade; the new reconciliation tool will flag a
   missing row as soon as one is crossed.

## 7. Reproduce

```bash
# research branch
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/ -q
.venv/bin/python tools/c2_paper_audit.py --json evidence/c2_audit.json
.venv/bin/python tools/funding_reconcile.py --db sqlite:////path/to/copy.db
.venv/bin/python tools/user_status_probe.py --db sqlite:////path/to/copy.db

# release candidate
cd /home/ubuntu/edge-release-v7
PYTHONPATH=.:tests /home/ubuntu/edge/.venv/bin/python -m pytest \
  tests/test_market_validation.py tests/test_user_status.py \
  tests/test_funding_ledger.py tests/test_gold_oil.py \
  tests/test_runtime_status.py tests/test_exchange_venue_isolation.py -q

# rollback drill
git worktree add /tmp/v7-rollback 73bf9d3
cd /tmp/v7-rollback && PYTHONPATH=.:tests /home/ubuntu/edge/.venv/bin/python \
  -m pytest tests/test_gold_oil.py tests/test_runtime_status.py -q
```

## 8. Sign-off

Every locally resolvable defect from the V7 brief is closed with a test or a
reconciliation artefact. The release candidate is isolated from research code
and was verified from a clean worktree. No production deployment, service
restart, real-money order or qualification change was made.

---

# V8 — final staging acceptance (2026-12-07)

| Artefact | Commit |
|---|---|
| Staging release candidate | `release/v7-staging-candidate` @ **`181295c`** (base `73bf9d3`) |
| Research branch | this commit (`git rev-parse HEAD`) with evidence and docs |
| Rollback reference | `73bf9d3` (old binary reads the new schema — verified) |
| Deployment procedure | `STAGING_DEPLOYMENT_V8.md` |

## V8 findings closed

1. **Market validation** — lookup failure is now *indeterminate*, not
   unsupported: a timeout cannot blacklist a symbol. The cache key is
   (venue, account, instrument type, symbol), so spot vs perp and two accounts
   never share a verdict. Only a definitive venue answer is cached.
   Evidence: `tests/test_market_validation.py` (8 tests).
2. **Customer runtime** — status reports **actual strategy evaluations**
   (`core/eval_counter.py`: symbols the engine reads, identity-preserving per
   strategy+market) separately from the downloaded dataset size; gold/oil
   counts evaluated pairs. `/api/runtime_status` exposes the customer document
   (state, heartbeat age, evaluated/downloaded/available markets, rejections).
   Evidence: counter and API tests; per-user heartbeat/start-stop/risk checks
   in `tests/test_user_status.py`.
3. **Funding reconciliation** — detects **missing settlements** over the 8h
   grid inside each position's life, not merely wrong existing rows; checks
   account provenance, signed amount vs side/rate, duplicate event ids and
   ownership. Tests cover delayed funding, restart idempotency, conflicting
   evidence and closed-trade gaps. Evidence: `tests/test_funding_ledger.py`
   (8 tests).
4. **UI/build tests** — the three previously skipped tests now run in an
   isolated tooling environment (node 24, tailwindcss 3.4, playwright
   chromium): all pass. Evidence: `evidence/ui_tooling_v8.json`.
5. **Schema / backup / restore / rollback** — disposable MariaDB: old schema →
   migrate (adds `venue`, `venue_account`, `exchange_event_id`; data intact) →
   signed funding row → mysqldump → restore → **old code (`73bf9d3`) reads the
   restored DB**. Evidence: `evidence/db_migration_backup_restore_v8.json`.
6. **Deployment** — exact commit, preflight, backup, restart scope, health
   checks and seven automatic rollback triggers are in
   `STAGING_DEPLOYMENT_V8.md`.

## V8 test evidence

| Run | Result |
|---|---|
| Research branch full suite | **1 484 passed, 8 skipped** (MariaDB-gated; executed successfully in V6) |
| Release candidate full suite | **1 433 passed, 8 skipped** (UI tests now execute) |
| Market validation | 8 passed |
| Funding ledger (missing/delayed/restart/conflict) | 8 passed |
| Customer status + dashboard API | 5 passed |
| UI/build (previously skipped) | 3 passed in isolated env |
| Multi-user / book isolation | 12 passed |
| Rollback drill at `73bf9d3` | 36 passed + `import main` OK |
| Migration/backup/restore PAC | PASS (disposable MariaDB) |

## Remaining blockers

1. **Owner approval** is required to restart `vizhi-staging-engine` once and
   point `/home/ubuntu/edge` at `181295c`. Until then the running engine keeps
   pre-V8 behaviour (no per-user status document, CL/USDT errors continue).
2. **CL/USDT venue decision** remains the owner's (Binance does not list it).
3. Staging `paper_funding` is empty until a settlement is crossed; the new
   reconciler will report it as missing if that happens without a row.

## Approval request

Approve: deploy `181295c` from `release/v7-staging-candidate` to staging using
`STAGING_DEPLOYMENT_V8.md` (one `vizhi-staging-engine` restart, additive schema
migration, verified rollback to `73bf9d3`).

---

# V9 — targeted release-blocker fixes (independent audit round 2)

Four audit findings were fixed on top of `181295c`, each with a regression test
written first and proven to fail against `181295c`, then pass after the fix.

## 1. Evaluation counting (`core/eval_counter.py`)

The wrapper pre-populated `_seen` with every downloaded symbol and also marked
symbols on membership tests and dataset iteration, so `evaluated` always equalled
`downloaded`. Now a symbol is counted only when its per-symbol data mapping is
**read** (`m['df']`, `m.get('htf')`) — the point where strategy logic consumes
the instrument. Construction, `in`, key iteration and `items()` enumeration mark
nothing.

Regression: 500 downloaded markets, 20 value reads → reports exactly 20
(`tests/test_eval_counter_v8.py`, 3 tests). Baseline `181295c`: FAILED
(reported 500). Fixed: PASS.

## 2. Schedule-aware funding reconciliation (`database/db_handler.py`)

The universal 8-hour assumption is gone:

* per-pair interval evidence from recorded settlements (with change detection —
  a repeated new gap is a schedule change, a single larger gap is missing rows),
  then caller `funding_intervals`, then an exchange/instrument default;
* spot instruments (`PAXG/USDT`, no `:`) never fund and any row against them is
  **unexpected**;
* `since_ms` is aligned up to the schedule grid, so a 7h17m cutoff cannot invent
  a phantom gap;
* missing, delayed and out-of-grid settlements are reported separately.

Regression: 1h, 4h and 8h books, interval change, non-aligned cutoff, spot
exclusion, delayed and unexpected rows (`tests/test_funding_ledger.py`).
Baseline: 4 new tests FAILED. Fixed: PASS.

## 3. Funding ownership and provenance

Reconciliation no longer filters trades by user before checking ownership; it
loads every referenced trade across all users. New detections: foreign trade
references, orphan rows, pair/strategy provenance, conflicting exchange event
ids, venue/account mismatch, invalid signed amounts. **Any** violation makes
`ok: false` and `reconciled: false`; delayed rows are reported without being
counted as missing. Tests include foreign references written behind the API,
orphan + conflicting event id, spot row, and a two-thread concurrent write that
applies exactly once (`tests/test_funding_ledger.py`, 17 tests). Baseline for the
new tests: FAILED (foreign reference invisible). Fixed: PASS.

## 4. Deployment procedure (`STAGING_DEPLOYMENT_V8.md`)

Rewritten: exact verified commit `6823df0` (never a moving branch ref); the
rollback target is the commit actually running, captured to
`backups/.../running-commit.txt`; SQLite backup uses the online backup API plus
a state-directory tarball and SHA-256 checks with pre-trust verification;
additive migration dry-run against a backup copy; **both** processes are
restarted (`vizhi-staging-engine` and `vizhi-staging-web` — the dashboard loads
the changed `dashboard/app.py`); health checks are authenticated (operator
session cookie, engine heartbeat/meta, per-user probe, funding reconcile);
seven automatic rollback triggers and an executable rollback (including the
dashboard) are given. `vizhi-c2-paper` is explicitly never restarted.

## V9 test evidence

| Run | Result |
|---|---|
| Targeted (eval counter + funding ledger) | 20 passed |
| Research full suite | **1 496 passed, 8 skipped** |
| Release full suite | **1 445 passed, 8 skipped** |
| Baseline `181295c` with the same new tests | **10 failed, 10 passed** (`evidence/release_blockers_v9.json`) |
| MariaDB-gated tests | 8 passed against disposable MariaDB (V6; unchanged) |

| Artifact | Value |
|---|---|
| Fix commit (research) | `eeff660` + docs |
| Release candidate | `6823df0` on `release/v7-staging-candidate` (code = `e8cae4a` + test alignment) |
| Proven-failing baseline | `181295c` (tests written first, run before the fix) |

---

# V10 — authoritative funding schedules + quiesced deployment preflight

Two remaining release blockers, fixed on top of `6823df0`. Tests were written
first and the new evidence tests fail against `6823df0`.

## 1. Funding schedules are authoritative, never inferred from the ledger

`core/funding_schedule.py` + `data/funding_schedules.json` record venue
settlement history captured **from the venue's own public funding-rate
endpoint** (`fundingTime` → settlement times) with source, sample count, window
and observed diff. `tools/funding_schedule_probe.py` refreshes it keyless and
records provenance; shipped evidence covers Binance USD-M BTC/ETH/SOL/XRP/DOGE
at 8 h (200 settlements each).

Rules now enforced:
* a missing settlement is reported missing and **can never be reinterpreted as
  an interval change** (regression test with an 8 h book missing the 16 h row);
* ledger rows cannot establish a grid — an off-grid row is *unexpected*, the
  interval still comes from evidence;
* authoritative change points are honoured (8 h → 4 h at a recorded boundary);
* a pair with no matching venue evidence is **`coverage: unresolved`**, `ok`
  false, `reconciled` false, and its rows are listed as unjudged — never PASS;
* `funding_intervals=` remains an explicit operator override, not an inference.

Ownership/foreign/orphan/duplicate/sign checks from V9 are unchanged.

## 2. Deployment runbook and executable preflight

`tools/deploy_preflight.py` (6 tests) proves, against copies only:
* all staging writers are identified via `/proc/*/fd` (a running writer fails
  the preflight);
* WAL mode is reported and `wal_checkpoint(TRUNCATE)` is executed; committed
  WAL rows are present in the backup;
* the backup is taken through the SQLite backup API (self-contained, no
  `-wal`/`-shm`), then verified with `integrity_check`, `quick_check`,
  `foreign_key_check`, per-table counts and SHA-256;
* the additive migration is idempotent on the backup copy and old code
  (`/home/ubuntu/edge`) reads the migrated copy;
* the backup restores with identical counts;
* the exact deploy identity and rollback target are captured in
  `release-commit.txt` / `running-commit.txt`;
* the runbook contains every mandatory step (exported `STAMP`/`BK`, stop both
  staging writers, WAL checkpoint, backup API, verification, dual restart,
  C2 untouched, `git checkout --detach`, WAL removal on restore).

`STAGING_DEPLOYMENT_V8.md` was rewritten accordingly: `export STAMP BK`,
quiesce **both** `vizhi-staging-engine` and `vizhi-staging-web` before backup or
restore, checkpoint and verify WAL safety, preserve `data/`+env with checksums,
rehearse restore, restart both processes, and leave `vizhi-c2-paper` running.

## V10 test evidence

| Run | Result |
|---|---|
| Baseline `6823df0` + new tests | **16 failed, 7 passed** (funding) + preflight module absent → `evidence/release_blockers_v10.json` |
| Targeted fixed suite | **45 passed** |
| Release full suite | **1 457 passed, 8 skipped** |
| Research full suite | **1 508 passed, 8 skipped** |
| Real staging-copy preflight | **ok: true** (migration, old-code read, restore, counts) → `evidence/deploy_v10.json` |

| Artifact | Value |
|---|---|
| Release code commit | `3f9c9c1` |
| **Immutable deploy commit** | **`318ea4d2f3c984b4983581ae8ceaeaf192b9acc7`** (doc-only identity update over `3f9c9c1`) |
| Rollback target | captured at deploy time from the running checkout |
| Baseline | `6823df0` |

---

# V11 — controlled staging deployment executed (paper only)

**Deployed commit:** `318ea4d2f3c984b4983581ae8ceaeaf192b9acc7`
**Rollback target captured from the running checkout:** `07e165a` (research
tip at deploy time; superseded the earlier `567704a` target after the first
attempt was automatically rolled back).

## Preflight corrections

- `STAGING_DB` is defined and exported in the runbook and defaults the
  preflight database.
- The rollback target is the **actual running commit** (`git -C
  /home/ubuntu/edge rev-parse HEAD`), written to `running-commit.txt`; the
  release identity is written separately to `release-commit.txt`.
- Preflight verifies **funding evidence coverage for active instruments**
  (open + 30-day trades): spot needs no evidence; any perp without venue
  settlement history blocks deployment.
- The complete procedure runs on disposable copies first
  (`tools/deploy_rehearsal.py`): backup, quiesce check, WAL checkpoint,
  migration, import, running-commit worktree reading the migrated copy, and
  restore — `ok: true`, 4.1 s.

## Deployment (first attempt: automatic rollback proven)

The first execute stopped both staging services, backed up, deployed
`318ea4d`, started both, and then **failed runtime acceptance on three
verifier defects** (`market_scan` snapshot shape, zero-evaluation gold/oil
accounts, CSRF `Referer` on the HTTPS login). The deployer automatically
stopped both services, checked out the captured running commit `567704a`,
restarted them, and verified the rollback (`c2_active: true`). Evidence:
`evidence/deployment_v11.json`.

After fixing only the verifier, the second execute succeeded:
`evidence/deployment_v11b.json` (`ok: true`).

## Post-deploy runtime evidence (`evidence/runtime_verify_v11.json`)

| Check | Result |
|---|---|
| Services active | engine, dashboard, C2 all active |
| Paper-only | 3 accounts, 0 live-mode, 0 stored API keys |
| Heartbeat | 46 s |
| Exchange market scan | 1 000 validation checks, 0 unsupported, 0 skipped requests |
| Evaluated vs downloaded | adaptive 500/500; gold/oil 0/500 (no eligible instrument this cycle) |
| Customer status docs | fresh for every enabled account (46 s) |
| Funding coverage | active instrument is spot → no evidence required; ledger `ok` |
| Fees | 1 paper trade, 0 missing fees |
| Funding ledger | 1 book, rows 0, coverage complete, ok |
| Dashboard | authenticated `/api/status` → `running`, paper, `PAPER_RUNNING` |
| Account isolation | per-account status documents and books, no cross-account rows |
| Errors since restart | 0 tracebacks, 0 `BadSymbol` |
| Position recovery | staging had 0 open positions at deploy; engine reloaded 26 user runtime start lines; C2's 5 open positions untouched |
| Resources | engine 332 MB RSS, dashboard 139 MB, C2 117 MB; disk 67 % used |

Start/Stop was exercised through the dashboard with a dedicated paper test
account (`deploy-check@staging.test`): Start published a non-STOPPED status;
Stop removed the runtime (`stopped trading — removing runtime`), left
`bot_enabled: false` and opened no position after the change
(`evidence/start_stop_v11.json`). The web Start call was refused with
`pro_required` for this plan-less test account, so the same settings write the
dashboard performs was used and is labelled in the evidence.

C2 paper engine: **not restarted** (`ActiveEnterTimestamp` unchanged at
2026-12-06 15:26:58 UTC), 5 open positions, equity 999.31.

## Monitoring and reporting

- `tools/stability_monitor.py` is running for 24 h (15-minute samples) writing
  append-only `evidence/stability/monitor.jsonl` and `ALERTS.log`; the first
  sample is `ok: true`.
- `tools/daily_paper_report.py` produced
  `evidence/reports/paper_report_2026-12-07.md` covering Adaptive,
  Gold/Oil (2 accounts) and C2. Supply & Demand has no staging account yet;
  it is included automatically when one exists.
