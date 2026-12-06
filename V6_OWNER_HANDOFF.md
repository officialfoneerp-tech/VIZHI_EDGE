# V6 OWNER HANDOFF

Date: 2026-12-06 · Branch `recovery/production-v2`

## What is ready
- Paper platform: **READY** for continued paper operation. The full internal
  suite is green (1392 passed, 0 skipped, 0 failed, 31 subtests) with MariaDB
  staging and a disposable audit schema.
- Distributed login/password-reset throttling is now database-backed and shared
  across workers; a storage failure fails closed.
- Public `/health` checks the real database and returns 503 on failure.
- Binance/Gate public exchange metadata and candles are independently qualified;
  contract sizes/precision/minimums are recorded.
- Capacity measured at 250 synthetic paper accounts: 28.2 s cycle, 0 errors.
- Backup/restore and independent audit cases pass on disposable MariaDB.

## What is not ready
- **Live execution:** no authorized testnet keys were available.
- **Production deployment:** no host access or owner authorization.
- **Security acceptance:** CSP still uses `unsafe-inline`; no external pen test.
- **v4 execution journal:** `recovery/final-acceptance-v4` contains unmerged
  reservation/execution-settlement fixes. A trial merge regressed four existing
  acceptance contracts, so it was not merged. This is a release blocker.
- **H8 Crypto Trend:** `research/strategy-v4` is not merged; H8 is NOT qualified.
- **Strategy profitability:** no strategy is promoted. Adaptive and Gold/Oil are
  PAPER_ONLY; S&D V1/V2/Unified and momentum candidates are rejected.
- **Forward record:** 606 cycles / 10.3 h, 0 trades. No trades were forced.

## What only the owner can do
1. Supply authorized Binance/Gate testnet keys and a staging host.
2. Authorize an external penetration test.
3. Decide whether to fund integration of the v4 execution-journal branch.
4. Give explicit written approval before any production deploy or live trading.

## Do not do
Do not deploy, merge to `main`, enable live trading, enable AUTO routing,
promote a PAPER_ONLY strategy, or change live risk defaults based on this report.
This is an internal audit, not an independent external certification.
