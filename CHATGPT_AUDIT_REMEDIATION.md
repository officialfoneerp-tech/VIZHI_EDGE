# ChatGPT independent audit — V14 remediation (A01–A12, B01–B05)

Base commit audited: `238f44a86ce9964a35208cc5ea365beab28e5204`
(V14 release candidate). Audited by an independent ChatGPT source-code review,
which raised 12 release blockers and blocked deployment.

A second review against `5ae5f58c` raised five more (B01–B05). They are recorded
in §13, with reproductions in `tests/test_chatgpt_audit_v142.py` and raw
evidence in
`research/external_tech/evidence/funding_v14/audit_v142_b01_b05.json`.

This document records, for **every** finding:

1. the **reproduction test** written *before* the fix and observed failing on
   `238f44a` (all of them live in `tests/test_chatgpt_audit_v14.py`);
2. the **fix** and where it lives;
3. the **evidence** that the defect is gone;
4. any finding that was **not** confirmed, with counter-evidence.

Deployment remains **not authorized** and was not performed. No live service
was started, stopped or restarted for this work; the running staging database
was only ever opened read-only (SQLite `mode=ro`) and copied with SQLite's
backup API into `/tmp`.

---

## 0. Reproduction first

`tests/test_chatgpt_audit_v14.py` was written against the audited commit and
run before any production code changed. 32 tests, one or more per finding.

```
cd /home/ubuntu/edge-v14
PYTHONPATH=.:tests VIZHI_FUNDING_OFFLINE=1 VIZHI_METADATA_OFFLINE=1 \
  .venv/bin/python -m pytest tests/test_chatgpt_audit_v14.py -q
# on 238f44a (before any production change): every finding failed
# after remediation: 32 passed
```

Every fix below is guarded by at least one of those tests, and the full suite
(§9) was re-run afterwards.

---

## A01 — Funding grouped by pair only (cross-account contamination)

**Verdict: CONFIRMED and FIXED.**

`settle_book()` grouped trades by `pair` alone, so two accounts (or two venues)
holding the same pair shared one settlement grid, and a settlement fetched for
one venue's instrument could be booked against another's position. The
reconciler had the same defect; it also accepted any row whose `venue` string
differed from the trade's venue.

*Fix* (`core/paper_funding.py`, `database/db_handler.py`):
settlement and reconciliation scope is now `(venue, pair, venue_account)`;
`venue_for_exchange()` canonicalises `binance`/`binance-usdm` and
`gate`/`gateio`/`gate-usdt` so a canonical and a legacy spelling match while a
genuinely different venue does not; `record_paper_funding()` **refuses** a
settlement whose venue or account is not the trade's own (it raises instead of
writing a contaminated row); `paper_funding_reconciliation()` reports
`venue_mismatches` for legacy rows and lists them in `violations`, so
`isolated`/`ok`/`reconciled` are all false.

*Tests*: `TestA01OwnershipIsolation` (5): two users on the same pair book
independently; two venues on the same pair book independently; a Gate
settlement is never charged to a Binance position; reconciliation flags a
legacy cross-venue row; settlement amounts use the trade's own notional.

---

## A02 — Verifier reported financial PASS with unresolved evidence

**Verdict: CONFIRMED and FIXED.**

`tools/staging_verify.py` computed `funding_ledger.ok` from a dictionary that
every branch filled with absent fields, so a reconciliation **exception** (or a
returned `{'error': ...}`) produced `ok: True`. Missing and unexpected
settlements were never consulted; the check could not fail on them.

*Fix*: the verifier now answers two separate questions.
`funding_migration` (schema readiness: tables and columns present) gates a
deployment; `funding_financial` (money reconciled: integrity, `missing`,
`unexpected`, `unresolved`, `coverage == complete`, `reconciled`) is the
financial verdict and is reported as critical when false. An exception, an
`error` field, or an incomplete book is never a pass. `funding_ledger` keeps
its integrity-only meaning (no foreign/orphan/duplicate/provenance rows).

*Tests*: `TestA02VerifierHonesty` (3): a reconciliation error is critical; a
missing settlement is not a pass; migration readiness is independent of the
financial verdict.

---

## A03 — Static funding schedules took precedence over venue evidence

**Verdict: CONFIRMED and FIXED.**

Three paths preferred the shipped static capture over the venue's own current
cadence: `paper_funding_reconciliation().interval_at`, the deploy preflight's
coverage resolver, and `tools/funding_reconcile.py`'s interval resolver. That
is how a stale 8 h snapshot hides a 4 h instrument (BAS/USDT) indefinitely.

*Fix*: all three now consult the dynamic evidence first (labeled
`dynamic: <source>`) and fall back to the static file only when the venue
cannot be reached (labeled `static: <source>` / `shipped evidence (venue
unreachable)`). Interval change points, freshness and missing-event detection
continue to come from `FundingScheduleService`, which fails closed with
`([], err)` when the retained history does not cover the requested window.

*Tests*: `TestA03DynamicEvidenceWins` (2): a dynamic 1 h cadence beats a static
8 h file; the source is labeled so an operator can see which was used.

---

## A04 — `funding_summary` ignored coverage gaps and used a tautology

**Verdict: CONFIRMED and FIXED.**

The old verdict compared `equity_realised - (start + realised + funding)` with
itself, so it could never fail; funding coverage gaps were listed but did not
affect `ok`.

*Fix* (`core/funding_summary.py`): funding is now the **independent sum of the
ledger rows** (`SUM(amount)` read directly), and that sum must agree with two
independent readings:

* `paper_funding_total()` (the helper other surfaces use), and
* the difference between `paper_momentum_equity(include_funding=True/False)`.

A disagreement is a `conservation:` problem and makes `ok` false. Any
coverage row whose status is not `complete`/`not_applicable` adds a
`coverage:` problem and also fails the book. The published `funding` value is
the row sum, never the possibly-broken helper.

*Tests*: `TestA04LedgerConservation` (2): a corrupted helper total is caught
against the independent sum; an unresolved coverage row fails the book.

---

## A05 — Synchronous venue I/O could block the trading loop

**Verdict: CONFIRMED and FIXED.**

Settlement ran inline with an 8 s HTTP timeout and up to 3 retries per symbol,
so a slow venue could stall the 60 s trading cycle (and with it exit
management).

*Fix*: new `core/funding_worker.py` (`FundingWorker`) — a daemon thread with an
unbounded-but-deduplicated queue. `enqueue()` is O(1);
`settle_book(..., budget_s=...)` enforces a wall-clock deadline measured on a
**monotonic** clock (a system clock jump cannot extend it), defers the rest of
the scope, and reports every deferral; the worker re-queues deferred books and
opens a circuit breaker with bounded exponential backoff (60 s → 1 h) after
repeated failures. `main.py` now only enqueues.

*Tests*: `TestA05LatencyBudget` (2) + `TestA05FaultInjection` (5): enqueue does
not block; the deadline is respected; cold cache is one bounded pass; a network
outage fails closed quickly; a 429 is retried a bounded number of times; four
customers settle on isolated scopes.

*Measured* (`research/external_tech/evidence/funding_v14/audit_a05_latency.json`):

| Metric | Value |
|---|---|
| `enqueue()` p50 / p95 / max | 0.0105 / 0.0141 / 0.0151 ms |
| slow venue (500 ms/call), budget 250 ms | p50 0.533 s, max 0.561 s, coverage `partial`, 3 scopes deferred |
| healthy venue, 3 books | 0.062 s, 3 booked, `complete` |

The settle figure is bounded by *budget + the single call already in flight*,
which is the documented contract; nothing is silently dropped (deferred scopes
are named).

---

## A06 — Runbook and units were not executable

**Verdict: CONFIRMED and FIXED.**

The runbook contained `/path/to/...` placeholders, and the systemd templates
were never rendered or validated; they also hard-coded `venv/` and an
`../edge-tools` evidence path that does not exist in the staging layout.

*Fix*:

* `V14_DEPLOYMENT_RUNBOOK.md` now defines every path as a variable in step 0.1
  and contains no placeholder (a test enforces it).
* `tools/v14_deploy_check.py` renders the units (`__APP_DIR__`, `__USER__`,
  `__ENV_FILE__`, `__PYTHON__`), refuses to render if a placeholder survives,
  resolves the actual interpreter (`venv/` **or** `.venv/`), and checks for a
  dangling `ExecStart`; `check()` additionally validates the backup checksum
  and integrity, restore-equality on a copy, code-rollback viability and the
  monitor lifecycle policy (`Restart=always`, continuous `--hours 0`,
  persistent timer).
* `deploy/vizhi-stability-monitor*.service` and `logrotate-stability` use the
  templates and an evidence directory inside the release checkout.

*Tests*: `TestA06ExecutableDeployment` (3): no runbook placeholder; units
render with real values and no surviving placeholder; the checks run
end-to-end on a database copy.

*Executed evidence* (on a `/tmp` copy of the staging database, release
checkout): `v14_deploy_check.py` → `ok: true` for units, venv, backup,
restore, rollback, runbook, monitor lifecycle; `deploy_preflight.py` →
`ok: true` with `funding_coverage.unresolved == []`.

---

## A07 — Stale metadata cache, unknown classification, no refresh

**Verdict: CONFIRMED and FIXED.**

`lookup()` served any persisted entry with `source: disk-stale` regardless of
age, so a delisted/relisted instrument kept its old market type forever; the
ccxt market list was cached for the process lifetime; and an entry that was
neither spot nor derivative (kind `unknown`) was returned as if it were a
classification.

*Fix* (`core/instrument_metadata.py`): persisted evidence has a maximum usable
age (`MAX_DISK_AGE_S`, default 7 d) and beyond it the lookup returns an error
so the caller fails closed; the live market list is re-read after
`_MARKET_REFRESH_S` and `refresh()` clears the captured market object so the
next lookup re-reads the venue; `_store()` returns `None` for an unrecognised
kind and every caller turns that into `{'error': ...}`; `is_derivative()`
returns `None` (not `False`) when the instrument is unknown.

*Tests*: `TestA07MetadataFreshness` (2): a 400-day-old persisted entry is not
served; an unknown instrument is not classified.

---

## A08 — Silent omission from limits and truncation

**Verdict: CONFIRMED and FIXED.**

The per-cycle trade cap changed the book being settled without saying so, and
the evidence store silently evicted old settlements, so a window that reached
before the retained history looked "complete".

*Fix*: `settle_book()` reports `trades_total`, `trades_processed`, `omitted`
and `deferred`; any omission or deferral forces `coverage != complete` and adds
an error. `FundingScheduleService` bounds per-symbol history
(`max_settlements_per_symbol`, default 2000) and sets `truncated` on eviction;
`evidence()` fails closed `([], 'truncated...')` when the requested window
starts before the retained history, and `coverage()` reports `truncated`.

*Tests*: `TestA08NoSilentOmission` (2): the trade cap reports what it omitted;
truncated history is an error, not a short answer.

---

## A09 — Candle closes presented as exact settlement marks

**Verdict: CONFIRMED and FIXED.**

A settlement whose mark was not published by the venue was charged using an
ordinary candle close and stored indistinguishably from an exact settlement
mark.

*Fix*: `settle_book()` distinguishes `venue_mark` (the venue's own settlement
price) from `venue_close` (candle-close estimate), counts both, and reports
`exact_marks`, `estimated_marks` and `mark_exact`. The persisted
`mark_source` carries the distinction, so a report can never present an
estimate as exact.

*Tests*: `TestA09SettlementMarks` (2): the exact/estimate counts and
`mark_exact` reflect the evidence; a row's `mark_source` matches its origin.

---

## A10 — Missing/empty/expired evidence could pass

**Verdict: CONFIRMED and FIXED.**

An empty evidence list and an expired cache both fell through to "nothing to
settle", and the monitor's freshness check was never evaluated (`verify()`
accepted `funding_kwargs` that no caller passed, and no monitor check consumed
them).

*Fix*: `settle_book()` treats an empty/error/unreadable evidence reply as
`unresolved` (it is not "zero funding"); `staging_verify.verify()` gains
`funding_kwargs`, forwards the service and lookup, and publishes
`funding_evidence` (per pair: instrument, interval, evidence source, status and
age, with `ok` only when every pair is `fresh`/`stale` and has an interval);
`funding_financial` fails on any unresolved book. The CLI wires the real
default service, so the monitor checks the venue too.

*Tests*: `TestA10FailClosedEvidence` (3): empty evidence is unresolved;
`funding_kwargs` are honoured; the monitor reports `funding_evidence` and does
not claim a verdict it did not check.

*Observed on the staging copy*: `funding_evidence.ok: true`, all four active
pairs `fresh` (age 0.0–0.8 s), including BAS/USDT.

---

## A11 — MTM equity was a bracket-exit simulation

**Verdict: CONFIRMED and FIXED.**

`book_financials()` and the dashboard clamped the price to the stop/target and
published the result as `equity_mtm` / `unrealised`. That is what the
simulation will book, not what the position is worth now.

*Fix*: both surfaces publish two named numbers — `equity_mtm` /
`unrealised_pnl` (raw mark) and `equity_bracket` / `unrealised_bracket`
(clamped), plus `valuation: mark_to_market | bracket_pending | unavailable`
and a per-position `pnl_bracket`/`valuation`. The dashboard's KPI sub-line
names the bracket figure only when a bracket is actually pending; the paper
report carries both fields.

*Tests*: `TestA11MarkToMarket` (2): the fixture where mark and bracket differ
(1100 vs 1020) is reproduced exactly, in the summary API and in the dashboard
payload.

---

## A12 — Closed-only books and inactive strategies had no summary

**Verdict: CONFIRMED and FIXED.**

Financials were published only for the strategies the running engine held, so a
book that had just closed its last position — or whose account had switched
strategy — lost its summary while still holding realised P&L and funding
obligations.

*Fix*: `books_needing_financials(db, user_id)` (and
`DBHandler.books_needing_financials`) derives the book list from the data:
`trades ∪ paper_funding ∪ funding_coverage`, regardless of the current
selection. `main.py` publishes every such book (falling back to the 100 stake
default when the book has no live engine), `tools/daily_paper_report.books()`
uses the same union (queried per source, so an older copy without
`funding_coverage` still reports), and `funding_reconcile` audits books with
trades but no funding rows.

*Tests*: `TestA12InactiveAndClosedBooks` (2): a closed-only book gets a summary
with correct realised equity; a book with no funding rows and no engine is
still enumerated.

---

## 9. Regression and full-suite result

```
cd /home/ubuntu/edge-v14
PYTHONPATH=.:tests \
STAGING_DATABASE_URL='mysql+pymysql://…@127.0.0.1:43367/vizhi_edge_staging' \
AUDIT_DEFECT_DB_URL='mysql+pymysql://…@127.0.0.1:43367/vizhi_defect_test' \
AUDIT_NATIVE_DB_URL='mysql+pymysql://…@127.0.0.1:43368/vizhi_native_test' \
.venv/bin/python -m pytest tests -q
```

**1585 passed, 0 failed, 0 skipped, 31 subtests passed (325 s).**

| Suite | Result |
|---|---|
| `tests/test_chatgpt_audit_v14.py` (new) | 32 passed |
| Full suite incl. MariaDB (`43367`/`43368`) + node/playwright | 1585 passed, 0 skipped |
| V14 release candidate before this remediation | 1553 passed |

MariaDB tests run only against disposable instances on `127.0.0.1:43367/43368`;
the tests assert the host/port/database before use.

---

## 10. Findings not confirmed

None. All 12 findings reproduced on `238f44a`. Two test expectations were
corrected because the *test* was wrong about arithmetic or scope, not the
product (both recorded in the test docstrings/commits):

* A01's Gate example used the wrong notional (Gate SHORT on notional 100 at
  mark 2.0 is +0.40, not +0.20);
* A06's unit test required every rendered unit to contain the app path, which
  is not true for a timer unit that has no path.

Neither change weakens a finding: the underlying defect in each case is still
reproduced and still fails against `238f44a`.

---

## 11. Related code paths reviewed for variants

| Path | Variant found | Action |
|---|---|---|
| `tools/deploy_preflight.funding_coverage` | static-first resolution (A03) | dynamic-first, labelled fallback |
| `tools/funding_reconcile.default_interval_resolver` | static-first resolution (A03) | dynamic-first |
| `tools/funding_reconcile.audit` | books derived from funding rows only (A12) | trades ∪ funding |
| `tools/funding_reconcile.audit` | `venue_mismatches` never reported (A01) | reported as a problem |
| `tools/daily_paper_report.books` | no `funding_coverage`, no bracket fields (A12/A11) | union + bracket fields |
| `dashboard /api` paper payload | clamped `unrealised` named `unrealised` (A11) | mark + bracket, both named |
| `core/instrument_metadata.lookup` | `disk-stale` served regardless of age (A07) | age-bounded, error beyond |
| `database/db_handler.record_paper_funding` | venue/account accepted unchecked (A01) | refused |
| `database/db_handler.paper_funding_reconciliation` | `rows_by_pair` crash on the spot path | fixed (`pair_rows`) |

---

## 12. Discipline

* No live service was started, stopped or restarted; `vizhi-c2-paper` and the
  seven-day collector were not touched.
* The running staging database was opened read-only (`mode=ro`) and copied; all
  verification, backup/restore and rollback rehearsals ran on `/tmp` copies.
* No strategy parameter, risk limit or qualification threshold changed.
* No deployment, no live trading, no merge to `main`.
* Deployment remains **not authorized**; §A06 makes the procedure executable
  when it is.

---

## 13. V14.2 — second independent audit (B01–B05)

A second independent source-code review, run against
`5ae5f589e6af0e03523bf6b6c7ae35441d043bc1`, raised five more release blockers.
The same contract applies: a reproduction was written first in
`tests/test_chatgpt_audit_v142.py` (26 tests) and observed to fail against
`5ae5f58c`; the fix follows; the evidence is
`research/external_tech/evidence/funding_v14/audit_v142_b01_b05.json`.

### B01 — A deferred funding book was never retried

**Verdict: CONFIRMED and FIXED.**

`_requeue()` refused to re-queue a key that was still in `_pending`, and
`_pending` was only discarded in `_work()`'s `finally`. A book deferred by the
settlement budget therefore left the queue permanently unless an unrelated
caller happened to enqueue it again. A failed book had the same problem.

*Fix* (`core/funding_worker.py`): pending state is now held in `_pending`
itself as a per-book dict with `next_at`; a deferral or failure schedules its
own retry on that state and re-appends the key. `enqueue()` still refuses a
duplicate while a book is scheduled.

*Tests*: `TestB01DeferredRetry` (2): a deferral is retried and completes with
no second `enqueue()`; an exception is retried the same way.

---

### B02 — One circuit breaker for the whole process

**Verdict: CONFIRMED and FIXED.**

V14.1 kept a single `_next_attempt`. When one Binance book failed, every book
in the process — including healthy Gate.io books and other customers' books —
was skipped until that book's backoff expired. A single FIFO queue also let a
frequently retried book delay every book behind it.

*Fix* (`core/funding_worker.py`, `core/paper_funding.py`): breakers are per
book, and per failing venue when `settle_book()` reports one
(`failing_venues`); the queue is round-robin. `status()` exposes per-book
attempts/failures/deferrals, breaker state and retry time. A dead venue now
costs its own book one attempt per backoff period and no other book anything.

*Tests*: `TestB02IsolationAndFairness` (3): a healthy book settles while a sick
book is in backoff; breakers are scoped to the sick book; a slow book does not
monopolise the worker. Evidence: healthy book settled in 0.012 s while the
sick book was in a 30 s backoff; one breaker key `1/sick@*`.

---

### B03 — Marks were not scoped to an instrument

**Verdict: CONFIRMED and FIXED.**

`book_financials()` applied one price per pair to every position holding that
pair, whatever venue it was opened on; the dashboard valued every open position
with the account's *current* venue quote (a historical Gate.io position in an
account now routed through Binance got a Binance price); the daily report
fetched plain pair prices from Binance only. The same pair can differ by double
digits in the tail between venues.

*Fix*: `core/funding_summary.resolve_mark()` resolves a mark by trade identity
first, then `(venue, pair)`, and uses a bare pair price only when no competing
venue has been declared for that pair. Refusals and used sources are reported
(`marks_refused`, `marks_used`, `unpriced_pairs`). The dashboard adds
`position_mark_scope()` and reports `unpriced` positions; a partial sum is
published as `unrealised: null`, never as a sum over the priceable subset.
`tools/daily_paper_report.public_marks()` fetches `(venue, pair)` prices on that
venue's own public ticker. `main.py` supplies venue-tagged marks and never
borrows the platform price for another venue.

*Tests*: `TestB03MarkScope` (5) and `TestB03DashboardPayload` (2): two venues on
the same pair are valued separately; another venue's mark is refused; a trade-id
mark wins; a bare pair mark is ambiguous once venues are declared; the
dashboard returns `unrealised`/`equity_mtm` as `null` and lists the unpriced
position; a same-venue position is still priced.

---

### B04 — Missing funding evidence passed as "nothing to check"

**Verdict: CONFIRMED and FIXED.**

The verdict only inspected coverage rows that happened to exist. An empty
`funding_coverage` table therefore read as complete, and an unreadable table
(the reader returns `[]` on error) read as "no gaps". Freshness was judged from
the newest row, so one fresh row could excuse a stale obligation.

*Fix*: `DBHandler.funding_coverage_state()` returns rows **and** an explicit
error. `core/funding_summary._coverage_state()` classifies the book as
`present`, `missing`, `stale`, `unreadable` or `not_applicable` (spot only) and
judges coverage per `(venue, pair)` obligation from `funding_obligation_scopes()`:
a missing row, another venue's row, or an old row fails the book, and freshness
is the oldest relevant row. An unknown instrument is an obligation (fail
closed). `tools/staging_verify.py` and the dashboard publish the same state,
and `funding_financial.ok` requires `present`/`not_applicable`.

*Tests*: `TestB04CoverageNeverPasses` (9): an empty perp book is not ok; a spot
book is genuinely not applicable; a stale row is not ok; an unreadable reader
is not ok; one fresh row does not cover a second obligation; a fresh obligation
does not excuse a stale one; another venue's row is not evidence; the verifier
fails a book with no coverage and a book with partial coverage.

---

### B05 — Deadlines were measured on the wall clock

**Verdict: CONFIRMED and FIXED.**

`settle_book()` gained a `monotonic` parameter in V14.1, but `FundingWorker`
handed it `self._clock`, which defaulted to `time.time`, and `main.py` builds
the worker without a clock. Every real settlement budget was therefore
wall-clock based: an NTP step forwards expired the budget instantly; a step
backwards suspended it for as long as the step and made `join()` spin.

*Fix* (`core/funding_worker.py`): the worker's clock is always
`time.monotonic`; the `clock` parameter is gone because a parameter that can
break the guarantee is not worth keeping. `_settle_one()` passes
`monotonic=time.monotonic` explicitly; the wall clock is used only to stamp
history entries.

*Tests*: `TestB05MonotonicDeadline` (5): the default clock is monotonic; the
settlement receives a monotonic deadline and no wall-clock `clock`; a backward
wall step cannot suspend the budget; a forward jump cannot shorten it; a
deferred scope is actually booked on the retry (B01 + budget together).

---

### V14.2 regression result

```
cd /home/ubuntu/edge-v14
STAGING_DATABASE_URL='mysql+pymysql://root:@127.0.0.1:43367/vizhi_edge_staging' \
AUDIT_DEFECT_DB_URL='mysql+pymysql://root:@127.0.0.1:43367/vizhi_defect_test' \
AUDIT_NATIVE_DB_URL='mysql+pymysql://root:@127.0.0.1:43368/vizhi_native_test' \
PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q
```

**1611 passed, 0 failed, 0 skipped, 31 subtests passed (282.65 s).**

| Suite | Result |
|---|---|
| `tests/test_chatgpt_audit_v142.py` (new) | 26 passed |
| Full suite incl. disposable MariaDB (`43367`/`43368`) + node/playwright | 1611 passed, 0 skipped |
| V14.1 release candidate before this remediation | 1585 passed |

MariaDB tests ran only against disposable instances on `127.0.0.1:43367/43368`;
the fixtures assert the host/port/database before use. The live staging
database was not opened for this work.

---

### V14.2 discipline

* No live service was started, stopped or restarted; `vizhi-c2-paper`, the
  staging engine/web pair and the seven-day collector were untouched.
* No staging database was modified; all tests used throwaway SQLite files or
  the disposable MariaDB instances on `43367`/`43368`.
* No strategy, risk limit or qualification threshold changed.
* No deployment, no live trading, no merge to `main`.
* Deployment remains **not authorized**.

---

## 14. V15 — final engineering completion

The final phase reviewed the whole release candidate and closed the remaining
operational, financial and security defects. The full register, reproduction
tests and evidence live in `FINAL_ENGINEERING_ACCEPTANCE.md` §2 and
`research/external_tech/evidence/funding_v14/audit_v15_final.json`.

| Area | Correction | Regression |
|---|---|---|
| Funding worker | bounded concurrency (3), fair queue, resumable scope cursor, enforced venue breakers, provider call budget | `TestF01`–`F04b`, `F09` |
| Funding evidence | reload reloads settlements, on-disk cache bounded, empty answers cached, narrow cache cannot lend cadence to history | `TestF04` |
| Marks | estimated vs exact surfaced from the ledger; bare pair price refused without venue provenance | settlement tests, `TestF05` |
| Obligations | runtime-independent sweep of open/recent-closed books; inactive, disabled and exchange-switched books included | `TestF06` |
| Event IDs | one venue event shared by two trades is not a false duplicate; same event reused with contradictory time/rate is flagged | `TestF05` |
| Trading loop | no `RuntimeRegistry` rebind; finite marked-equity drawdown; account-wide slots/side/stop-risk budget | `test_final_security_v15.py`, market loop tests |
| Paper/live | paper runtime never sets real position mode; no fabricated stop exit without a closing fill | `test_final_security_v15.py`, full suite |
| Money API | full closed-book drawdown/win rate; no double fee subtraction; lapsed plan can still Stop/Close-All | `test_final_security_v15.py` |
| Ops/security | verified TLS, 0600 encryption key, guarded reload/kill/mask, read-only preflight, `/health` gate, monitor evidence check, bounded rotation | `test_final_security_v15.py`, deploy tests |

**V15 result:** 1647 passed, 0 failed, 0 skipped, 31 subtests (397.18 s) on
tested code commit `dbea66e7411fe8c6d8a5071aabd09eca91844314`.

Staging deployment `dbea66e` completed at 2026-12-09T21:56:42Z with PASS
runtime acceptance; the persistent monitor started at 2026-12-09T21:57:24Z.
The 24-hour window is still running and no final report exists. Production,
C2 and the collector were not touched.
