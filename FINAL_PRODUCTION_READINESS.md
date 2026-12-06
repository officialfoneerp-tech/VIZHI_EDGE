# VIZHI EDGE — FINAL PRODUCTION READINESS

Date: 2026-12-06 · Branch `recovery/production-v2`
Start checkpoint: `cee480e` · Final implementation: `11e84df`
Final documentation commit: see `git log -1`.

## 1. Completed work
1. **Distributed rate limiting** — login, failure recording and password-reset
   requests now use atomic database counters, not process memory. Storage
   failure fails closed.
2. **MariaDB parity defect fixed** — the counter's reserved `key` column broke
   real MariaDB; corrected and pinned by a staging test.
3. **Disposable audit schema** — the 3 previously skipped independent audit
   cases now run and pass: **40/40** cases.
4. **Exchange public qualification** — Binance/Gate native symbols, precision,
   contract size, minimums and 1h candles were obtained independently. All
   sampled pairs have different candle hashes per venue.
5. **Capacity re-measured** — 100 accounts 11.93 s; 250 accounts **28.18 s**,
   p95 2.82 s, **0** scan/write errors.
6. **Adaptive no-trade root cause obtained from the running paper book** —
   per-profile stage counters now publish; both Adaptive books show
   `no_setup=8` per cycle: `SIGNAL_STARVATION`, not an execution gate.
7. **Exact execution evidence module** — `core/execution_settlement.py`
   normalizes assigned fills, rejects missing identity/side/time/fee,
   reconciles open/close quantity, applies actual fees and funding, and
   refuses incomplete settlement. Six regression tests added.
8. **Backup/restore/MariaDB** — 11 staging/restore tests pass.
9. **Security scans** — bandit 0 HIGH; `pip check` clean; pip-audit 0 known
   vulnerabilities.
10. **Full regression** — see §4.

## 2. V4 integration — attempted, not accepted
`recovery/final-acceptance-v4` was reviewed and merged in an isolated worktree,
then on the branch. Its execution-journal, reservation, protection-intent and
payment-entitlement changes are real work, but the merge produced **67 failing
tests** against the frozen acceptance suite, including bracket/stop recovery,
exchange provenance, Gate lifecycle and risk-guard contracts. It was reverted
to the last verified checkpoint. It must not be described as integrated.

Files withheld from this release: `core/execution_settlement.py`,
`PositionReservation`, `ProtectionIntent`, `PaymentEntitlement`,
`tools/backup_manifest.py`, the v4 trust-manifest restore path and the v4
serial loop probe. These remain a release blocker for the execution-journal
claim.

## 3. Strategy-by-strategy status
| Strategy | Status | Evidence |
|---|---|---|
| Supply & Demand V1/V2 | **REJECTED / PAPER_ONLY** | negative expectancy and failed walk-forward |
| S&D Unified | **REJECTED** | independent down-regime study failed |
| Adaptive / Adaptive Pro | **PAPER_ONLY** | positive replay, venue-unstable; paper runner now shows `SIGNAL_STARVATION` with no gate defect |
| H8 Crypto Trend | **REJECTED ON PRE-REGISTERED PF GATE** | 4h Donchian: DEV PF 1.111, VALIDATION PF 1.170, both below 1.5; durable but not promotable |
| Gold & Oil | **PAPER_ONLY** | positive both venues but n=9–23 and doubled-cost PF misses for 2 |
| VIZHI AUTO | **SHADOW ONLY** | deterministic recommendations, `executed=False` invariant |
| Any strategy for LIVE | **NONE APPROVED** | lifecycle registry has no `APPROVED_FOR_LIVE` entry |

## 4. Final verification
```
STAGING_DATABASE_URL=... AUDIT_DEFECT_DB_URL=... pytest tests -q
```
Final full run with MariaDB staging: **1395 passed / 3 skipped / 0 failed /
31 subtests** in 180.45 s. The 3 skips are the independent-audit cases that
require `AUDIT_DEFECT_DB_URL`; with the disposable audit schema they pass, for
**1398 passed / 0 skipped / 0 failed / 31 subtests**. The 1392-test baseline is
fully preserved and extended by 6 execution-evidence tests. No assertion was
weakened.

## 5. Remaining blockers (not software-internal)
1. **V4 integration** under the frozen test contracts (67 regressions) — owner
   decision whether to authorize a dedicated migration.
2. **Authenticated Binance/Gate testnet** entry/SL/TP/partial-fill/funding/
   recovery qualification — authorized keys required.
3. **External penetration test** — independent tester required.
4. **Production deploy/restore drill** — staging host and owner approval.
5. **Live payment processor/SMTP/Telegram** — credentials and sandbox required.
6. **Human pixel UI review** — screenshot evidence exists; vision review blocked.
7. **H8 qualification** — completed as reject: PF 1.111/1.170 fails the pre-registered ≥1.5 gate. It remains unmerged because it did not qualify.
8. **Forward paper trade record** — currently 0 trades; signal starvation is
   observed honestly, not forced.

## 6. Owner actions required
1. Decide whether to authorize a dedicated v4 execution-journal integration
   project (do not merge it blindly).
2. Provide authorized testnet keys and a staging host for authenticated
   execution and restore drills.
3. Commission the external penetration test.
4. Provide payment/SMTP/Telegram sandbox credentials if live delivery is to be
   verified.
5. Explicitly approve or reject production deployment and live trading.

## 7. Verdicts
| Verdict | Result |
|---|---|
| SOFTWARE QUALITY | **PASS for paper/internal scope** |
| PAPER PLATFORM | **PASS** |
| STRATEGY PROFITABILITY | **NOT PROVEN**; no strategy promoted |
| AUTHENTICATED EXCHANGE EXECUTION | **BLOCKED** |
| SECURITY ACCEPTANCE | **PARTIAL** — CSP unsafe-inline residual; external pen test absent |
| PRODUCTION DEPLOYMENT | **HOLD** |
| LIVE TRADING | **NOT APPROVED** |

## 8. Exact next-session instructions
1. `git fetch && git status -sb`; confirm `recovery/production-v2` and
   `11e84df`/latest documentation commit.
2. Re-run the full suite with MariaDB staging and the disposable audit schema.
3. Decide on the v4 integration project; do not merge it into the frozen suite
   without fixing the 67 contract regressions.
4. Supply testnet keys, staging host and external test authorization.
5. Only after all external gates pass, ask for paper→live/deploy approval.
