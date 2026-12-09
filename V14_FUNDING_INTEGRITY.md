# V14 — financial integrity and stability correction

Branch `release/v14-financial-integrity`, created from the verified V13 release
commit `1d073705e89c7b401133c4ee1056832411530163`. Work tree:
`/home/ubuntu/edge-v14`. The deployed checkout `/home/ubuntu/edge` was left
detached at `1d07370` with a clean tree; no staging service, no C2 process and
no live database was restarted, stopped or reconfigured.

Every defect below was **reproduced first**, then corrected, then pinned by a
regression test. Where a defect could not be reproduced in this environment it
is recorded as NOT REPRODUCED instead of being "fixed" speculatively.

---

## 0. Scope and method

| Item | Value |
|---|---|
| Parent release | `1d07370` (V13) |
| Audit input | `STABILITY_24H_V13_AUDIT.md`, `POST_DEPLOY_V13.md` (read-only audit, PARTIAL) |
| Baseline suite (V13, clean worktree) | **1466 passed, 11 skipped** in 716 s |
| Deployed services touched | **none** (verified: engine `718621`, web `718624`, C2 `682404` still `active`, `NRestarts` unchanged) |
| Live staging DB | **not used for any write**; all destructive work on copies (`sqlite3 .backup` of a `mode=ro` connection) |
| Live collection | not interrupted; the collector process was left running |

---

## 1. H1 — funding reconciliation was vacuous for perp books

**Reproduced.** On a read-only copy of the staging database, V13 code reported

```
coverage: "complete", missing_count: 0, reconciled: true
schedule: 币安人生/USDT spot · AVAX/USDT spot · WIF/USDT spot · BAS/USDT spot
```

while the same pairs resolve to swaps from the venue. `_is_spot_pair()` was
`':' not in pair`; staging stores perps without a settle suffix.

**Root cause (two, both corrected).**
1. Instrument type came from the symbol *spelling*.
2. The paper engine had **no funding step at all** — nothing called
   `record_paper_funding` in `main.py`, so even a correct grid would have had
   nothing to reconcile.

**Corrections.**

| Change | File |
|---|---|
| Instrument type from venue market metadata (cache → disk → venue), `unknown` fails closed | `core/instrument_metadata.py` |
| New settlement engine: venue settlements, causal venue mark, idempotent `settlement_id`, closed-position backfill, per-book isolation, explicit gaps | `core/paper_funding.py` |
| Engine books funding once per account per cycle (bounded, non-fatal, off-switch `paper.funding_settlement`) | `main.py` |
| Reconciliation classifies from metadata, consults the discovered schedule, matches the venue's own clock tolerance, and reports ambiguous exit-boundary settlements as neither charged nor missing | `database/db_handler.py` |
| Durable funding-**evidence** ledger per (book, venue, pair) | `database/models.py` (`funding_coverage`), `db_handler.upsert_funding_coverage` |

**Proof (on a copy of the live book, not the live book).**

```
before: rows 0, coverage complete, missing 0, ledger 0.0        (vacuous)
after:  booked 15 settlements, amount +0.08200753 USDT
        ledger 0.08200753 == equity_delta 0.08200753
        missing 0, unexpected 0, reconciled true, coverage complete
```

15 settlements across four perps (1 + 0 + 10 + 4). The V13 audit's hand
calculation for the same book was +0.0810; the difference is window growth, not
a disagreement about the method.

**Handled explicitly** (each has a test): open and closed positions, settlement
exactly at entry/exit, negative funding (a long receives), duplicate venue
reply, replayed cycle, restart recovery, delayed settlements, missing causal
mark (nothing is booked, the gap is reported), unreadable venue (UNRESOLVED,
never zero), spot instruments (never charged), cross-user/cross-strategy
isolation, and venue isolation (a Gate book never uses Binance evidence).

---

## 2. H2 — funding evidence was a stale static snapshot

**Reproduced.** `data/funding_schedules.json` had no `BASUSDT` entry, so
`BAS/USDT` was unresolved for 55 consecutive monitor samples (13.52 h) while
the venue published settlements every 4 h.

**Correction.** `core/funding_provider.py` (new) and
`core/funding_schedule.py` (rewritten as a service):

* one provider per venue, keyless, **no cross-venue fallback**; Binance's
  concatenated id and Gate's `BASE_QUOTE` id are produced by different code;
* bounded TTL cache (in memory + on disk, atomic replace), failure backoff
  with a cap, per-venue request gap, bounded retries with jitter, 429
  `Retry-After` honoured, 4xx treated as non-transient;
* cadence segments derived from the venue's own settlement timestamps, so a
  change of interval (8h→4h→1h) and a new listing are followed, not assumed;
* status is `fresh` / `stale` / `expired` / `unresolved` — staleness is
  reported as staleness, never as a missing instrument;
* fewer than four samples establishes **evidence but not a cadence**: booking
  may use the settlements, `resolve()` stays unresolved.

**Live validation** (`research/external_tech/evidence/funding_v14/venue_validation.json`):

| Venue | Symbol | Interval | Coverage | Result |
|---|---|---|---|---|
| binance-usdm | BTC/USDT | 8 h | fresh | PASS |
| binance-usdm | ETH/USDT | 8 h | fresh | PASS |
| binance-usdm | WIF/USDT | 4 h | fresh | PASS |
| binance-usdm | BAS/USDT (new listing) | 4 h | fresh | PASS |
| gate-usdt | BTC/USDT | 8 h | fresh | PASS |
| gate-usdt | ETH/USDT | 8 h | fresh | PASS |
| gate-usdt | SOL/USDT | 8 h | fresh | PASS |

`isolation.ok = true`: two distinct endpoints, no fallback in either provider.

Deployment preflight on a copy now reports `funding_coverage.unresolved: []`
with `BAS/USDT` marked `discovered_by: venue discovery`.

---

## 3. M1–M5

| ID | Correction | Evidence |
|---|---|---|
| M1 | `deploy/vizhi-stability-monitor.service` (continuous, `Restart=always`), `…-check.service` + `…-check.timer` (15 min self-check, `monitor_stale` alert), heartbeat file, gap/missed-sample accounting, size-bounded evidence rotation, WAL/sidecar sizes in every sample | `tests/test_v14_operations.py::TestMonitorContinuity` (7 tests) |
| M2 | `ops/service_guard.py`: mutating `systemctl` actions are refused for protected units (C2, demo probes, nginx, DB) and for anything outside the staging allow-list; `tools/staging_deploy.py` routes every stop/start through it and returns a non-zero REFUSED result | `TestC2Protection` (6 tests) |
| M3 | `core/funding_summary.py` publishes start, realised P&L, fees, funding, unrealised, realised equity and **mark-to-market** equity; unknown price ⇒ `null`, never `0`; dashboard KPI + summary strip + `/api/lab` + `daily_paper_report` use the engine's own stake (the 1000-vs-100 base error is fixed) | `TestFinancialPublishing`, `TestDashboardMoneySurfaces`, browser measurement |
| M4 | `GoldOil.instrument_report()` reports each configured pair's availability on **this account's venue**; customer description no longer promises oil everywhere; the strategy's pairs are unchanged | `TestGoldOilAvailability` (2 tests) |
| M5 | Durable funding-evidence ledger (`funding_coverage`), exposed in `staging_verify.funding_observability`, the monitor sample, the paper API (`funding_coverage`, `funding_coverage_gaps`) and the report | `test_coverage_ledger_upserts_one_row_per_scope`, `TestFundingBooking::test_venue_unreadable_never_books_zero_labeled_complete` |

---

## 4. L1–L5 — resolved or formally justified

| ID | Verdict | Evidence |
|---|---|---|
| L1 (`requires "apiKey"` ERROR every start) | **FIXED** | With `allow_env_fallback=True` a missing environment key left `public_only=False` and the constructor called `check_required_credentials()`. A client without both halves of a credential pair is now public-only by definition; a genuinely half-configured key pair logs one WARNING. `TestPaperModeLogging` |
| L2 (`evaluated_markets: 0` for gold/oil) | **FIXED** | `GoldOil.candles()` counted only a cache MISS, so a 4 h strategy with a 120 s cache reported 0 evaluations on most cycles. A hit is now an evaluation. `TestEvaluationCounting` |
| L3 (WAL parked at ~4 MB) | **JUSTIFIED, not a defect** | 4 MB is SQLite's default auto-checkpoint threshold (1000 pages); the engine's writes keep renewing it. The monitor now records `db.db`, `-wal`, `-shm` sizes every sample so a real growth trend is visible. Main file size and page count unchanged across the V13 window (`278,528 B`, 68 pages). |
| L4 (closure doc said no subscription) | **DOCUMENTED CORRECTION** | `STABILITY_DEFECT_CLOSURE.md` §V14 correction: the S&D activation tool does insert a trial subscription; the account remains inert. Documentation drift, no trading effect. |
| L5 (`vizhi-demo-funding.timer` inactive) | **JUSTIFIED** | It is a **one-shot** timer pinned to `2026-12-06 15:55 UTC` (`OnCalendar`, `RemainAfterElapse=false`). It fired, ran 7 h 04 min and deactivated itself. Nothing is broken; re-arming it would be a new probe, not a repair. |

---

## 5. Root-cause audit — variants of the same defects

The audit asked for the *family*, not the two instances. Found and corrected:

| # | Variant | Where | Test |
|---|---|---|---|
| V1 | Reconciliation judged every open position on a hardcoded **8 h grid**, so a genuine 4 h pair looked covered when it was not | `tools/funding_reconcile.py` | `test_reconcile_tool_flags_uncovered_open_position` (interval_resolver) |
| V2 | Real venue settlements arrive **milliseconds after the boundary** (measured: +743 ms); an `==` grid comparison reported every real settlement as *both* missing and unexpected | `database/db_handler.py` | `test_venue_clock_jitter_is_not_a_missing_settlement` |
| V3 | The earliest observed settlement is not the start of the cadence; a trade entered minutes before it could not resolve its grid | `core/funding_schedule.py` | `test_a_trade_entered_before_the_first_settlement_still_resolves` |
| V4 | The live close path called `fetch_funding_history()` with **no arguments**; the Gate adapter requires `(symbol, since, limit)`, so every Gate close silently dropped its funding | `core/supply_demand.py` | `TestLiveCloseFundingVariant` (2 tests) |
| V5 | The live close path charged settlements **after** the position closed | `core/supply_demand.py` | `test_settlement_after_the_close_is_not_charged` |
| V6 | The daily report used **one start stake for every book** (1000) while the engine uses each strategy's own; this is where the V13 audit's `1001.4926` came from — the book is a 100 stake (`101.4926`) | `tools/daily_paper_report.py` | `test_daily_report_uses_per_strategy_stakes` |
| V7 | `/api/lab` hardcoded a 100 stake and published realised-only equity with no funding | `dashboard/app.py` | `test_lab_report_uses_the_engine_stake_not_a_constant` |
| V8 | `mark_source` values longer than the 16-char column: SQLite truncates silently, **MariaDB rejects the insert** and the settlement vanishes | `core/paper_funding.py` | `tests/test_v14_mariadb.py::test_booking_conserves_money_on_mariadb` |
| V9 | A reporting probe could **create schema** in a live database: `DBHandler` always ran `create_all`. Now `read_only=True` (and `VIZHI_DB_READONLY=1`) skips migration and sets `PRAGMA query_only` | `database/db_handler.py`, 9 read-path tools | `tests/test_db_readonly_v14.py` (5 tests) |
| V10 | `tests/test_stability_report.py` used **file size** as the witness for "the monitor did not write". SQLite checkpoints the WAL on the last close, so the file grew by 250 kB in V13 too (measured) — a flaky measurement, not a write. Replaced by a content fingerprint (schema + every row count + every row's bytes), which is strictly stronger | `tests/test_stability_report.py` | same |

---

## 6. Seven-day collector

* Report history is untouched: no existing file was rewritten or deleted.
* New `tools/paper_report_collector.py`: durable state (`collector_state.json`)
  next to the evidence, per-run `rc`, `slot_key` idempotency, `missed_slots`
  recorded on restart (never back-filled with fabricated point-in-time
  reports), financial-validity verdict per run, deployment boundary (commit +
  branch) per run.
* `tools/daily_paper_report.py` now writes a **per-slot** file
  (`paper_report_<UTC timestamp>.json/.md`) *and* the existing per-day file, so
  a 6-hourly series keeps its history while old tooling keeps working.
* Acceptance criteria were **pre-registered before any result was read**:
  `research/REPORTS7D_ACCEPTANCE_CRITERIA.md` and
  `research/reports7d_acceptance_criteria.json`. They state explicitly that
  this window cannot support a performance claim and that pre/post-V14 equity
  is not comparable (funding is now booked).

---

## 7. Cost

`tools/v14_perf_bench.py` on a copy of the real book, 200 warm cycles:

| Metric | Value |
|---|---|
| Cold pass (first cycle after restart, real HTTP) | 0.216 s |
| Warm pass p50 / p95 / max | 48.6 / 66.4 / 85.8 ms |
| Cycle budget | 60 s → **>99.8 % headroom** |
| RSS growth over 200 cycles | 0.0–0.1 MB |
| Provider calls (after cache fix) | 8 over 201 passes |
| Cache entries / cache file | 4 / bounded (2048 max, atomic replace) |

---

## 8. Disclosure — one unintended write, fully characterised

While reproducing H1, a probe opened the **live staging database through the
default `DBHandler`** instead of a copy. `Base.metadata.create_all` then created
the new, empty `funding_coverage` table there (2026-12-09 10:44Z).

* No existing table, row or column was created, altered or deleted: `users 5`,
  `user_settings 5`, `trades 4`, `paper_funding 0`, `bot_state 47`,
  `subscriptions 7`, `signal_events 5` — identical to the V13 audit; `PRAGMA
  integrity_check ok`, `foreign_key_check []`.
* The running V13 engine is unaffected (it does not know the table); it will
  use the table the first time V14 code runs.
* The table was **not** dropped: that would be a second write for cosmetic
  reasons.
* Prevention is code, not a promise: `DBHandler(read_only=True)` /
  `VIZHI_DB_READONLY=1` skip migrations and set `PRAGMA query_only`, all
  report/monitor/analysis tools now use it, and `tests/test_db_readonly_v14.py`
  proves a read-only open adds no table and that a raw INSERT is refused by
  SQLite itself.
