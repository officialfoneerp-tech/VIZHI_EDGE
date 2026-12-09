# VIZHI EDGE — FINAL ENGINEERING ACCEPTANCE (V15)

| Item | Value |
|---|---|
| Branch | `release/v14-financial-integrity` |
| Tested code commit | `dbea66e7411fe8c6d8a5071aabd09eca91844314` |
| Tested tree | `/home/ubuntu/edge-v14` |
| Deployed staging commit | `dbea66e7411fe8c6d8a5071aabd09eca91844314` (V15) |
| Deployment | **PASS — deployed to staging 2026-12-09T21:56:10–21:56:42Z** |
| Real-money trading | **not enabled** |
| Fresh 24-hour monitoring | **RUNNING from 2026-12-09T21:57:24Z; completes 2026-12-10T21:57:24Z** |

This document is the release-candidate acceptance record. It is deliberately
separate from strategy performance: **system stability acceptance** and
**strategy profitability acceptance** are different questions.

---

## 1. Executive verdict

| Gate | Verdict |
|---|---|
| Engineering defect closure (H/M/L/V/A/B + V15 F/S) | **PASS** |
| Financial accounting and funding integrity | **PASS on copies and full suite** |
| Account / exchange isolation | **PASS (tests + read-only inspection)** |
| Full regression suite (SQLite + disposable MariaDB + browser) | **PASS — 1647 / 0 failed / 0 skipped / 31 subtests** |
| Deployment rehearsal (backup, migration, restore, rollback) on copies | **PASS** |
| Staging deployment | **PASS — deployed and runtime-accepted** |
| Live 24-hour monitoring acceptance | **IN PROGRESS — not complete until 2026-12-10T21:57:24Z** |
| Strategy profitability / win-rate qualification | **INSUFFICIENT EVIDENCE** |

---

## 2. V15 work completed

| # | Finding | Correction | Evidence |
|---|---|---|---|
| F01 | Funding worker was single-threaded; one slow venue call delayed every book | Bounded worker pool (default 3), fair queue, runnable-scope cursor | `TestF01`, `TestF03` |
| F02 | Venue breakers were observability only | `skip_venues` is enforced on settlement; breakers clear after success | `TestF02` |
| F03 | Budget-limited pass restarted at the first scope | Per-book `scope_cursor`; oldest unattempted scope resumes next pass | `TestF03` |
| F04 | Persisted evidence reload lost settlements and served an empty window | `evidence_loaded` + requested-window bounds; refresh on reload | `TestF04` |
| F05 | On-disk schedule cache was unbounded | Disk cache pruned to `max_entries`; memory eviction on reload | `TestF04` |
| F06 | A venue listing a pair with no settlements re-fetched every call | Empty answers cached for the TTL | `TestF04` |
| F07 | Narrow cache warm lent its current cadence to historic timestamps | `resolve()` requests history covering the instant or returns `None` | `TestF04` |
| F08 | One provider call could page/retry for minutes | Per-call provider budget plus bounded pool | `TestF04b` |
| F09 | Deferred scope persisted as `complete` | Deferred group is written as `deferred`, not complete | `TestF06b` |
| F10 | Estimated marks could be read as exact | `mark_quality` from the ledger; estimated rows never claim exact | `TestF05`/settlement tests |
| F11 | Shared venue event id across two trades was a false duplicate | Duplicate is per `(venue, event, trade)`; cross-trade reuse allowed | `TestF05` |
| F12 | Closed-only / disabled / switched books stopped being settled | Runtime-independent sweep over open and recent-closed paper books | `TestF06` |
| F13 | Unknown exchange silently became Binance | Unknown provenance is `unknown` and fails closed; no evidence request | `TestF06c` |
| F14 | `CLOSED` with no `exit_time` accrued funding forever | Row is excluded and reported as malformed | `TestF06c` |
| F15 | Missing coverage table looked like “nothing to check” | Strict reader; `unreadable` is a real state | `TestF06d` |
| S01 | Trading loop rebound `registry` to the lifecycle dict | `lifecycle_registry` local; loop keeps `RuntimeRegistry` | `test_the_trading_loop_does_not_rebind_the_runtime_registry` + market loop tests |
| S02 | Drawdown brake received `NaN` marked equity | `marked_equity` populated (wallet + unrealised) or `None`, never NaN | `test_drawdown_calls_never_pass_nan_as_equity` |
| S03 | Account caps were enforced per strategy | `UserRuntime.account_entry_budget` narrows slots, side cap and total stop risk by other strategies | `test_account_entry_budget_counts_other_strategies` |
| S04 | Paper runtime called a signed position-mode change | Paper runtimes never call `ensure_one_way_position_mode` | `test_a_paper_runtime_never_sets_real_position_mode` |
| S05 | Position gone + empty successful fill read fabricated a stop exit | Row stays OPEN and is retried; no guessed P&L | code change + full suite |
| S06 | SQLite text/datetime mix made the paper drawdown curve unreadable | Normalised timestamp sort | `test_realized_curve_handles_sqlite_text_and_datetime` |
| S07 | Duplicate close notification/bracket work on a lost race | `already_closed` suppresses the duplicate notification; cleanup remains idempotent | code change + full suite |
| S08 | `promote_pending` could re-bracket a row another caller already promoted | Ownership/rowcount check; duplicate caller gets the open row marked `already_open` | `test_a_second_promotion_never_rewrites_an_open_position` |
| S09 | Read-only preflight truncated the live WAL | Preflight is read-only; only the quiesced deploy may checkpoint | `test_wal_safe_backup_and_restore_preserve_state` |
| S10 | Monitor did not actually run the funding-evidence freshness check | Monitor passes the real service and publishes both evidence/observability | `TestF07` |
| S11 | `/api/my_paper` used a 200-row display limit for drawdown/win rate | Full closed book for risk; `recent` only for display | `test_my_paper_drawdown_uses_the_whole_closed_book` |
| S12 | `/api/closed_paper` subtracted fees twice | `net_pnl` is the already-net stored P&L | `test_closed_paper_api_does_not_subtract_fees_twice` |
| S13 | Lapsed plan removed Stop / emergency Close-All | Both are login-gated, not subscription-gated; other actions still gated | browser/API tests + full suite |
| S14 | Admin payment decision bypassed owner/other-admin protection | Payment owner resolved; `_manage_refusal` applied | code change + full suite |
| S15 | SMTP STARTTLS did not verify the certificate | `ssl.create_default_context()` for STARTTLS/SMTPS | `test_smtp_starttls_verifies_the_server_certificate` |
| S16 | Encryption key was created umask-readable / install did not create one | Dev key 0600 atomic; install creates `/etc/tradingbot/encryption.key` 0600 | `test_generated_encryption_key_is_private` |
| S17 | Service guard skipped reload/kill/disable/mask | Every `systemctl` verb goes through `guard_argv` | `test_service_guard_covers_every_mutating_verb` |
| S18 | Health gate did not call `/health` | `deploy/health.sh` requires HTTP 200 from `/health` | deployment check |
| S19 | `pytest tests` needed an undocumented `PYTHONPATH` | `pytest.ini` declares `.` and `tests` | full suite command |
| S20 | Login lockout could expire one second after tripping | Counter sums current + previous bucket | `test_rate_limit_count_sums_the_boundary_bucket` |
| S21 | Pending/rejected payment marked email as verified | Only active, paid, non-trial plans qualify | `test_email_verification_is_not_granted_by_a_pending_payment` |
| S22 | Reading settings created rows | Read returns defaults without insert | `test_reading_settings_does_not_create_a_row` |

---

## 3. Cross-check of earlier findings

| Prior finding set | Status | Evidence |
|---|---|---|
| H1 — vacuous perp funding | **PASS** | `test_funding_integrity_v14.py`, live-copy cold pass booked 17 settlements |
| H2 — stale funding evidence | **PASS** | venue discovery + `funding_coverage.unresolved == []` on copy |
| M1 — monitor lifecycle | **READY, NOT ENABLED** | units/self-check/rotation tests; units inactive on host |
| M2 — C2 protection | **PASS** | service guard tests, including every mutating verb |
| M3 — money components | **PASS** | `test_v14_operations.py` |
| M4 — Gold/Oil availability | **PASS** | `test_gold_oil.py` |
| M5 — funding evidence ledger | **PASS** | coverage tests + preflight |
| L1–L5 | **PASS / justified** | V14 record, full suite |
| V1–V10 | **PASS** | V14 record, full suite |
| A01–A12 | **PASS** | `test_chatgpt_audit_v14.py` 32 |
| B01–B05 | **PASS** | `test_chatgpt_audit_v142.py` 26 |
| V15 F01–F15 / S01–S22 | **PASS** | `test_final_engineering_v15.py` 19, `test_final_security_v15.py` 14 |

No finding was closed by weakening a test or changing an acceptance threshold.

---

## 4. Test result (authoritative run)

```
cd /home/ubuntu/edge-v14
STAGING_DATABASE_URL='mysql+pymysql://root:@127.0.0.1:43367/vizhi_edge_staging' \
AUDIT_DEFECT_DB_URL='mysql+pymysql://root:@127.0.0.1:43367/vizhi_defect_test' \
AUDIT_NATIVE_DB_URL='mysql+pymysql://root:@127.0.0.1:43368/vizhi_native_test' \
PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q
```

**1647 passed, 0 failed, 0 skipped, 31 subtests passed — 397.18 s.**

| Area | Result |
|---|---|
| Unit + integration + financial/concurrency tests | PASS |
| SQLite | PASS |
| Disposable MariaDB `127.0.0.1:43367/43368` | PASS (no skipped mandatory tests) |
| Browser layout (Playwright, 390 px) | PASS |
| Node dashboard JS test | PASS |
| New V15 engineering regressions | 19 PASS |
| New V15 security/operational regressions | 14 PASS |

Desktop 1440 px was visually verified in the V14 acceptance evidence; V15
changed API payloads, not the dashboard layout. The desktop CSS/markup tests
and JS tests remain green. A fresh desktop screenshot was not re-generated in
this session — recorded as **NOT RE-VERIFIED** rather than claimed.

---

## 5. Performance (read-only staging copy)

`tools/v14_perf_bench.py` on `/tmp/v15_accept/staging.db` (user 1 / adaptive):

| Metric | Value |
|---|---|
| Cold pass | 0.1236 s, 17 settlements |
| Warm pass p50 / p95 / max | 27.374 / 29.121 / 40.567 ms |
| Cycle budget | 60 s → **99.95 % headroom** |
| RSS over 200 cycles | 50.6 → 50.6 MB (0.0 growth) |
| Provider calls / cache entries | 808 / 4 |

---

## 6. Security and isolation

* SMTP STARTTLS/SMTPS verifies the server certificate and hostname.
* Encryption key is 0600 and created outside the web root by `install.sh`.
* The service guard now intercepts every mutating `systemctl` verb.
* Paper runtimes never make a signed exchange account-state change.
* Unknown exchange provenance no longer borrows Binance funding/market data.
* Cross-account and cross-venue isolation tests pass; funding evidence is
  scoped by `(venue, pair, venue_account, trade)`.
* Dashboard money endpoints are caller-scoped; admin-only endpoints check
  owner/other-admin protection for payments as well as live/trial decisions.
* A lapsed plan still permits Stop and emergency Close-All; it blocks entries.

---

## 7. Database, backup and rollback rehearsal (copies only)

| Check | Result |
|---|---|
| Source copy | SQLite backup API from `mode=ro` live DB |
| Integrity / foreign keys | `ok` / 0 |
| Preflight | `ok: true` |
| Writers before rehearsal | 0 on the copy |
| Backup checksum/integrity | PASS |
| Counts live vs backup | equal |
| Migration on copy | complete |
| Restore | PASS, counts equal |
| Rollback snapshot | PASS (additive schema; code rollback needs no data rollback) |
| Funding coverage on copy | `unresolved: []`, `spot: []` |
| Runbook missing steps | none |
| Monitor units render + bounded rotation | PASS |

Evidence: `research/external_tech/evidence/funding_v14/audit_v15_final.json`.

---

## 8. Existing staging runtime — read-only inspection

| Item | Observed |
|---|---|
| Deployed checkout | `dbea66e` (V15), deployed 2026-12-09T21:56:42Z |
| `vizhi-staging-engine` | active, main PID 1465649, NRestarts 0 |
| `vizhi-staging-web` | active, main PID 1465652, NRestarts 0 |
| `vizhi-c2-paper` | active, main PID 682404, NRestarts 0 (unchanged) |
| Staging DB after deploy | integrity `ok`, FK 0, users 5, trades 4, paper_funding 17, funding_coverage 4 complete, open trades **0** |
| Stability monitor | **active** (service + 15-min self-check timer) |
| Seven-day collector | running (PID 719666, unchanged), last report 20:31:42Z rc=0 |
| C2 state | 913 cycles, equity 989.4521, cash 994.8843, 4 open positions, `error: null` |
| Host | disk 68 % used (32 GB free), RAM 4.4/11.9 GB used, swap 4.3/10.2 GB used |
| Existing backups | latest deployment backup `/home/ubuntu/edge-staging/backups/20261209T215610Z` |

All inspection was read-only. No service was started, stopped or restarted;
no staging database row or schema was changed; the collector and C2 were not
interrupted.

---

## 9. Seven-day paper history

* Existing report files were not rewritten or deleted.
* The collector's six runs on 2026-12-08/09 all returned `rc=0`; the last
  report is 2026-12-09T14:31:41Z.
* No strategy profitability or win-rate claim is made from this window. The
  books have no open staging positions at inspection time and C2 has no closed
  trades.

---

## 10. Remaining risks and limitations

| Risk | Status |
|---|---|
| V15 is deployed to staging; the 24-hour window is still running | Do not claim 24-hour acceptance before 2026-12-10T21:57:24Z |
| Persistent monitor units are installed nowhere yet | Part of deployment step 8; prepared and validated |
| Desktop 1440 px was not re-screenshotted this session | API-only V15 changes; layout tests green |
| Funding provider call budget is time-bounded between HTTP attempts; an in-flight socket can still consume its own 8 s timeout | Bounded concurrency (3) prevents whole-worker starvation |
| `funding_coverage` in live staging is empty because V13 never writes it | First V14/V15 settlement pass creates it; preflight on the copy is clean |
| Strategy edge evidence | `INSUFFICIENT` — do not claim profitability |
| Live C2/staging positions | Preserved; no reset or rewrite performed |

---

## 11. Fresh 24-hour acceptance plan (running)

Start only after explicit deployment approval. Use a new evidence directory;
never reuse or restart the previous window.

| Requirement | Acceptance |
|---|---|
| Window | Full 24 h from first post-deploy sample |
| Sampling | Every 15 min; startup catch-up within 15 min |
| Missing samples | 0 unexplained (`missed_slots` must be empty or accounted) |
| Service crashes/restarts | 0 unexpected (NRestarts unchanged) |
| Critical exceptions | 0 unhandled engine/web tracebacks |
| Cross-account/exchange contamination | 0 |
| Duplicate funding settlements | 0 |
| Financial reconciliation | `funding_financial.ok == true`, 0 missing/unexpected/unresolved |
| Funding evidence | fresh/stale within max age; no unresolved perpetual |
| Strategy evaluations | real, non-negative, ≤ downloaded markets; no forced trades |
| Heartbeat / dashboard | fresh ≤ 180 s; authenticated probe 200 |
| Resource stability | RSS/disk/swap trend bounded; no restart loop |
| Existing positions | preserved across deployment |
| C2 / collector | unaffected; collector rc=0 each slot |
| Paper-only | maintained; no real-money order |
| Monitoring clock | no reset to erase a failed sample |

The window is **stability acceptance**, not profitability acceptance.

---

## 12. Gate verdicts

| Gate | Verdict |
|---|---|
| Code + tests complete | **PASS** |
| Financial integrity evidence | **PASS (copies/tests)** |
| Security/isolation review | **PASS** |
| Deployment rehearsal | **PASS (copies)** |
| Release candidate prepared | **PASS** |
| Staging deployment | **PASS — dbea66e deployed** |
| Fresh 24 h acceptance | **IN PROGRESS — completes 2026-12-10T21:57:24Z** |
| Strategy profitability | **INSUFFICIENT EVIDENCE** |

---

## 13. Discipline

No deployment, no staging database write, no service restart, no C2
interruption, no collector restart, no strategy parameter or risk-limit change,
and no real-money order. All destructive work was on `/tmp` copies; all tests
used temporary SQLite or disposable MariaDB instances.

**Next action:** owner-side review of this record, explicit staging deployment
approval, then a fresh 24-hour observation window.
