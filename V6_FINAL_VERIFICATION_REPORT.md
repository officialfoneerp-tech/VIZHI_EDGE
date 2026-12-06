# VIZHI EDGE — V6 FINAL VERIFICATION REPORT

Date: 2026-12-06 · Branch `recovery/production-v2`
Start: `78543da` · V6 code checkpoint: `35d0937`
Final documentation commit: see `git log -1`.

## 1. Executive verdicts
| Verdict | Result |
|---|---|
| SOFTWARE QUALITY | **PASS for paper/internal scope**; 1392 tests green, MariaDB staging, 0 skips |
| PAPER PLATFORM | **PASS**, with 0 forced forward trades |
| STRATEGY PROFITABILITY | **NOT PROVEN**; all candidates PAPER_ONLY/rejected |
| AUTHENTICATED EXCHANGE EXECUTION | **BLOCKED** — no authorized testnet keys |
| SECURITY ACCEPTANCE | **PARTIAL** — internal controls pass; CSP residual; external pen test BLOCKED |
| PRODUCTION DEPLOYMENT | **HOLD** — no owner authorization/host drill |
| LIVE TRADING | **NOT APPROVED** — no strategy/testnet/independent sign-off |

## 2. Confirmed defects and corrections
1. **V6-S01 process-local login/reset throttle (High).** A multi-worker
   deployment could be brute-forced separately in each worker, and a restart
   reset the budget. Fixed with `rate_limit_counters` and atomic UPSERT; storage
   failure fails closed.
2. **V6-S02 MariaDB rate-limit SQL syntax (Critical regression in the fix).**
   `key` is reserved in MariaDB and the SELECT/DELETE lacked quoting. Found by
   running the new counter against real MariaDB staging; fixed with backticks
   for both dialects and pinned by a MariaDB test.
3. **V5-01 missing readiness probe.** `/health` now performs a real `SELECT 1`,
   returns 200/503 and never exposes account data.
4. **V5-02 absent shared market intelligence.** Added regime/trend/volatility/
   liquidity/structure, signal quality, degradation monitoring, conflict
   resolution, exposure control and shadow-only AUTO routing.
5. **Unmerged v4 execution defects remain.** See §6.

No existing assertion was weakened. Earlier financial/settlement fixes remain.

## 3. Reproducible regression evidence
```
STAGING_DATABASE_URL=... AUDIT_DEFECT_DB_URL=... pytest tests -q
1392 passed, 0 skipped, 0 failed, 31 subtests passed in 260.87s
```
- Independent audit cases: **40/40 passed** using a disposable MariaDB on
  127.0.0.1:43367; the previous 3 skips are eliminated.
- MariaDB staging: **3 passed** (schema round-trip, dump/restore, rate-limit).
- Backup/restore suite: **11 passed**.
- Launch/account E2E: **129 passed**.
- Security/API/credential/audit: **115 passed**.
- `pip check`: clean. `pip-audit`: **0 known vulnerabilities**.
- `bandit`: **0 HIGH severity**; 44 MEDIUM (B108 test/dev temp paths, B608
  constant SQL fragments, one B113 false positive with an explicit timeout).

## 4. Exchange isolation evidence
`docs/recovery/exchange_qualification_v6.json`:
- Binance and Gate.io native 1h candles fetched for BTC, ETH, SOL.
- All three pairs have **different hashes per venue** — no silent substitution.
- Venue-native contract sizes: Gate BTC `0.0001`, Gate ETH `0.01`, Binance
  linear `1`; precision and limits recorded.
- Shared regime classifier: same qualitative regime on both feeds, independent
  prices.
- Authenticated order/SL/TP/partial-fill/recovery: **BLOCKED**.

## 5. Performance and recovery
- 100 accounts: 11.93 s wall, p95 3.08 s, 0 errors.
- 250 accounts: **28.18 s wall, p95 2.82 s, 0 errors**.
- This is paper-cycle capacity over cached candles, not authenticated live
  capacity.
- Restore drill passes against disposable MariaDB; production drill BLOCKED.
- Paper forward: 606 cycles / 10.3 h, 0 open, 0 closed, equity 100.0 in all
  three profiles. Zero trades is an honest observation, not a performance claim.

## 6. Branch review — missing fixes from `recovery/final-acceptance-v4`
The branch contains important unmerged work:
`core/execution_settlement.py`, `PositionReservation`, `ProtectionIntent`,
`PaymentEntitlement`, execution journaling, trust-manifest backup and a serial
loop probe. A trial merge was performed in an isolated worktree. It produced
four regressions against existing acceptance contracts:
`test_a_second_sequential_confirmation_is_refused`,
`test_F03_split_close_uses_fill_quantities_and_actual_fees`,
`test_F05_partial_reduction_preserves_lifecycle_pnl`,
`test_F13_live_ledger_includes_signed_funding_cashflow`.
It was **not blindly merged**. Those v4 invariants remain release blockers and
must be integrated under preserved assertions in the next session.

`research/strategy-v4` contains the H8 Crypto Trend harness. It is not merged;
**H8 is NOT qualified**. Adaptive remains PAPER_ONLY; S&D Unified remains
REJECTED; AUTO remains shadow-only.

## 7. Security status
Verified: session revocation, reset binding, brute-force throttling (now
distributed), admin isolation, cross-account isolation, CSRF, parameterised SQL,
open-redirect guard, credential encryption, secret scans, audit logs,
dependencies.
Residual: CSP still needs `unsafe-inline` for current inline scripts/handlers;
no external penetration test.

## 8. Remaining external blockers
1. Authorized Binance/Gate testnet keys + execution qualification.
2. External penetration test.
3. Production staging host + restore/deploy drill.
4. Live payment processor sandbox and SMTP/Telegram credentials.
5. Human pixel-level UI review; screenshot evidence exists.
6. Integration of the v4 execution-journal/reservation branch under current
   acceptance assertions.
7. Independent reviewer sign-off on the final commit.

## 9. Exact next-session instructions
1. `git fetch && git status -sb`; confirm `recovery/production-v2`.
2. Re-run:
   `PYTHONPATH=.:tests pytest tests -q` with MariaDB staging and the disposable
   audit schema.
3. Integrate v4 `execution_settlement`/reservations under the four failing
   contracts; do not weaken them.
4. Supply authorized testnet keys and a staging host; run the exchange harness
   and restore drill.
5. Commission the external penetration test.
6. Only then ask the owner for paper→live/deploy approval. Do not enable AUTO
   routing or promote any PAPER_ONLY strategy.
