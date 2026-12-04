# THIRTEEN-LAYER PRODUCTION AUDIT

Evidence-backed status. PASS means exercised here; PARTIAL means partly
exercised or a named residual risk; BLOCKED means it could not be exercised
without infrastructure/credentials the workspace does not have. FAIL means a
confirmed release-blocking defect — none remained at the end of this cycle.

| # | Layer | Verdict | Evidence |
|---|---|---|---|
| 1 | **UI & UX** | **PARTIAL** | 26 rendered pages desktop/mobile, 0 horizontal overflow, 0 placeholder leakage, real DB figures on the dashboard; 2 expected 503s only for the quote feed without an exchange; vision API 403 blocked a pixel-level pass. See `UI_TEST_REPORT.md`. |
| 2 | **Backend & API** | **PASS** | Full suite **1147 passed / 0 skipped / 0 failed** with `STAGING_DATABASE_URL` (2 conditional skips without it) after fixes; every route auth-scoped; status/trading/report/admin APIs covered by tests. |
| 3 | **Database & financial integrity** | **PASS** | Trade close + `DailyStats` in one transaction; `REAL_ONLY` on every real-money query; measured R from the entry stop; SQLite/MariaDB datetime handling fixed and tested; restore integrity gate. |
| 4 | **Authentication & account isolation** | **PASS** | Hashed passwords, session versions, step-up Live gate, CSRF; cross-user/admin tests pass (`test_security_scoping`, `test_accounts_integration`). |
| 5 | **Hosting & deployment** | **PARTIAL** | Install/update/preflight/health/HTTPS/retire/rollback scripts reviewed and `bash -n` clean; nginx simulation tests pass; no VPS/SSH in this workspace, so no real install. |
| 6 | **Background jobs & trading engine** | **PARTIAL** | Reconciliation, restart recovery, SAFE latch, daily/streak/drawdown holds and bracket lifecycle pass; S&D V1/V2 negative in the 20-pair replay, Adaptive positive but forward-unproven; live fills unavailable. |
| 7 | **CI/CD & testing** | **PASS** | GitHub `Server` workflow present; documented reproducible commands; full suite executed here. |
| 8 | **Security & privacy** | **PASS/PARTIAL** | CSRF + headers + static allowlist + Fernet secrets + redaction; 0 HIGH bandit; 3 dependency advisories fixed; inline-script CSP residual; no external pen test. See `SECURITY_AUDIT.md`. |
| 9 | **Rate limiting & exchange reliability** | **PASS** | Login reset throttle; OHLCV 429 pause + single network retry; client-order identity; adoption/ambiguity rules; failure-injection tests. |
| 10 | **Caching & market-data integrity** | **PASS** | 55 s OHLCV cache, stale/forming bar dropped, canonical snapshot tests, cross-venue market sourcing tests. |
| 11 | **Scaling & performance** | **PASS up to measured limit** | Real 250 accounts × 20 pairs against MariaDB staging: 34 s wall, p95 account cycle 6.9 s, 0 errors, 0 failed writes. Practical ceiling **250 accounts/process**; shard beyond. See `LOAD_TEST_REPORT.md`. |
| 12 | **Monitoring & logging** | **PASS** | Heartbeat, stale-engine banner, watchdog (5-min cron), Telegram SAFE/close/error alerts, audit log, user-safe error refs. |
| 13 | **Backup, DR & rollback** | **PASS/PARTIAL** | Backup/restore tools tested (9 tests) plus a real MariaDB 10.11 staging dump/restore round trip (2 tests); update rollback path inspected; production drill and key escrow remain owner actions. See `BACKUP_RESTORE.md`. |

## Release-blocking findings raised and closed
| Layer | Defect | Fix |
|---|---|---|
| 3 / 6 | Paper break-even applied after a full scan, overstating live results | chronological BE + regression test |
| 3 | SQLite raw DATETIME `.isoformat()` crash hid Lab tracks | `_iso()` on both dialects + tests |
| 3 | Gold TP config drift 6 vs 10 in example/test | synced + test |
| 8 | Flask / python-dotenv / cryptography advisories | pins bumped, OSV re-audited 0 |
| 2/6 | Duplicate take-profit implementation (dead shadow) | removed |

## Open, not closed
| Layer | Item | Why |
|---|---|---|
| 6 | Supply & Demand V1 real-money edge | replay −22.6 R / 83 trades; needs paper-only or a forward record |
| 6 | Adaptive edge | positive replay (+1.046 R / 68 trades) but only a short forward run, 0 trades; paper only |
| 5/13 | Production install/restore | no VPS or production DB access; staging MariaDB + 250-account load drill passed |
| 1 | Pixel-level UI review | vision API 403 |

## Overall
**Software release candidate: PASS with documented PARTIAL/BLOCKED layers.**
**Live-strategy release: FAIL / NOT VALIDATED** — do not enable real money for
Supply & Demand V1/V2; Adaptive is paper-only until forward-proven. See
`STRATEGY_MATRIX.md`.

## Overnight re-verification (2026-12-05)

Re-run against the reconciled tree, after the dual-session merge.

| # | Layer | Verdict now | Fresh evidence |
|---|---|---|---|
| 1 | UI & UX | **PARTIAL** | `tools/ui_audit.py` re-run: **26 pages, 0 layout problems**, 2 expected 503s (quote feed without an exchange). Pixel-level vision review remains blocked: the image-reading tool only accepts files inside a different workspace root, so `docs/recovery/screenshots/*.png` cannot be inspected here. DOM overflow/alignment checks did run. |
| 2 | Backend & API | **PASS** | Full suite **1233 passed / 2 skipped / 0 failed / 31 subtests**; with a real MariaDB 10.11 staging URL **1226 passed / 0 skipped / 0 failed** (throwaway DB credential created and dropped). |
| 3 | Database & financial integrity | **PASS** | `FINANCIAL_INTEGRITY_AUDIT.md` — 15 checks with the test that proves each; 4 defects found and fixed this cycle. |
| 4 | Auth & isolation | **PASS** | Unchanged and green in the same suite; paper books additionally proven isolated per strategy (`test_paper_book_isolation.py`). |
| 5 | Hosting & deployment | **PARTIAL** | Unchanged: no VPS/SSH in this workspace. No deployment attempted. |
| 6 | Engine & background jobs | **PARTIAL** | Paper runner restarted on the fixed code and verified live: 3 isolated books, 10x leverage, venue rules 8/8, per-profile brakes armed, 0 trades (not forced). Strategy edge still unproven forward. |
| 7 | CI/CD & testing | **PASS** | Suite reproducible; new no-lookahead, parity and isolation tests added (58 net new tests since the last audit). |
| 8 | Security & privacy | **PASS/PARTIAL** | No new secret in any changed file (scanned); staging credential handled without recording it. External pen test still unavailable. |
| 9 | Rate limiting & exchange reliability | **PASS** | Unchanged; liquidation-distance rule now shared by live and paper so the two cannot disagree. |
| 10 | Caching & market-data integrity | **PASS** | Plus a new proof that the 4h frame never contains a forming bucket. |
| 11 | Scaling & performance | **PASS up to measured limit** | Unchanged (250 accounts/process from the earlier load drill); not re-run tonight. |
| 12 | Monitoring & logging | **PASS** | Paper `status.json` now carries per-profile equity, open, pending, leverage, venue-rule count and brake state with a fresh heartbeat. |
| 13 | Backup, DR & rollback | **PASS/PARTIAL** | Staging dump/restore round trip re-ran green in the 0-skip suite. |

### Release-blocking findings raised and closed tonight
| Layer | Defect | Fix |
|---|---|---|
| 3 / 6 | Paper path never enforced `LIQ_TOO_CLOSE` while live did | one shared `stop_vs_liquidation()` used by both paths |
| 6 | Paper books enforced neither daily-loss nor drawdown, and read one shared config | `PaperRiskBook` per book with its own profile limits |
| 3 | `production_profile` substituted 2 %/15 %/10 % when config was missing | `RiskConfigError`, fail closed |
| 7 | `--warmup` parsed then ignored in the walk-forward | `warm = int(args.warmup)` |
