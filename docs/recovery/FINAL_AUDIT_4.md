# FINAL AUDIT 4 — independent execution/risk audit

Date: 2026-12-04 · branch `recovery/production-v2`

## Checks performed
1. Ran the full suite with real MariaDB 10.11 staging:
   `STAGING_DATABASE_URL=... pytest tests -q` → **1136 passed, 0 skipped,
   0 failed, 31 subtests**.
2. Re-ran the live-entry, fill-or-cancel, emulator and suspension subsets:
   **87 passed**.
3. Re-ran portfolio simulations with real Gate candles/costs/funding,
   mark-to-market and guards. Every result JSON's `max_drawdown_pct` equals
   the maximum per-observation drawdown in `equity_curve`.
4. Confirmed the lifecycle API is admin-gated and a promotion without owner,
   version-bound evidence or all eight gates returns 400.
5. Confirmed pending cancellation is confirmed-gone before `CANCELLED`; a
   failed/unconfirmed cancel keeps PENDING; an already-filled order is
   promoted and protected; an open position is still bracketed when entries
   are suspended.
6. Confirmed missing/future/stale heartbeat and unpublished risk state cannot
   return `RUNNING`/`PAPER_RUNNING`.

## Residual risks (unchanged, honest)
- Adaptive: 20 holdout trades, zero completed forward trades; **paper only**.
- No authenticated testnet keys, no production VPS, no production fills, no
  external pen test, no pixel-level vision review.
- Portfolio simulator uses generated trade streams, not live fills; funding is
  historical, not a future stress.

## Verdict
**Execution/risk controls: PASS for release candidate.**
**Live promotion: FAIL / NOT APPROVED.**

## V3 execution/risk addendum
- Verified approval invalidation on code/config change and version-bound,
  artifact-backed evidence with all gates `PASS`.
- Verified risk state freshness and heartbeat freshness fail closed.
- Verified portfolio marks shift candle open time by one bar and incomplete
  data cannot validate a result.
- Re-ran UI audit (26 pages, 0 layout problems), MariaDB staging (2 passed) and
  the full suite (**1136 passed / 0 failed / 0 skipped / 31 subtests**).
- Momentum M3's apparent +0.079R does not survive doubled costs; rejected.
- No live promotion, merge or production action.
