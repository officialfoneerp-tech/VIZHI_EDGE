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

## 2. V4 execution integration — accepted
`recovery/final-acceptance-v4` is now integrated. All 67 initial regression
failures were resolved without weakening or deleting a test:

- Execution evidence is normalized and required for assigned fills.
- Entry/exit VWAP, actual fees and signed funding now drive live settlement.
- A missing fee or an unverified scheduled funding posting leaves the row
  OPEN and `UNSETTLED` instead of guessing a P&L.
- Protective-order identity is journaled before the target is sent; a journal
  failure requests `PROTECTION_UNVERIFIED` safe mode and is adopted by its
  persisted id next cycle instead of placing a duplicate.
- Bracket cleanup is queued, retried, and treats an already-consumed trigger
  as gone only after the venue confirms it.
- Native-account position reservations are atomic across users; the MariaDB
  concurrency test passes on a disposable server.
- Payment confirmation recovers after a process interruption without granting
  a second period, while a repeated ordinary confirmation is still refused.
- Backup manifests tolerate synthetic/partial dumps and restore verification
  remains the completeness gate.

Side-by-side compatibility kept the frozen contracts intact: the original
bracket, Gate lifecycle, incident-lag and independent-audit suites all pass.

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
Final full run with MariaDB staging, the disposable audit schema and the
disposable native-account schema: **1409 passed / 0 skipped / 0 failed /
31 subtests** in 213.13 s. The 1392-test baseline is fully preserved and
extended by 17 integration tests. No assertion was weakened or removed.

## 5. Remaining blockers (not software-internal)
1. **Authenticated Binance/Gate testnet** entry/SL/TP/partial-fill/funding/
   recovery qualification — authorized keys required.
3. **External penetration test** — independent tester required.
4. **Production deploy/restore drill** — staging host and owner approval.
5. **Live payment processor/SMTP/Telegram** — credentials and sandbox required.
6. **Human pixel UI review** — screenshot evidence exists; vision review blocked.
7. **H8 qualification** — completed as reject: PF 1.111/1.170 fails the pre-registered ≥1.5 gate. It remains unmerged because it did not qualify.
8. **Forward paper trade record** — currently 0 trades; signal starvation is
   observed honestly, not forced.

## 6. Owner actions required
1. Provide authorized testnet keys and a staging host for authenticated
   execution and restore drills.
2. Commission the external penetration test.
3. Provide payment/SMTP/Telegram sandbox credentials if live delivery is to be
   verified.
4. Explicitly approve or reject production deployment and live trading.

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
2. Re-run the full suite with MariaDB staging and both disposable schemas.
3. Supply testnet keys, staging host and external test authorization.
5. Only after all external gates pass, ask for paper→live/deploy approval.
