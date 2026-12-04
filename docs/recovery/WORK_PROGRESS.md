# WORK PROGRESS — VIZHI EDGE production recovery

Updated: 2026-12-04 (session 1, final)
Branch: `recovery/production-v2`
Base commit: `2f95934` (clean tree at start)
Latest verified commit: `5ecad9b` (code commit `45bf499`, then two docs commits)

## Current work
- Baseline inventory and full test suite (3 pre-existing failures found).
- Fixing confirmed defects; building independent replay + real-client verification.

## Completed
- Workspace verified: `~/edge`, origin `VIZHI_EDGE.git`, branch `recovery/production-v2`, clean.
- Environment: Python 3.12 venv at `.venv` with `requirements.txt` + `pytest`.
- Baseline: `PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q`
  → **1037 passed, 3 failed, 18 skipped** before fixes.
- Final: **1052 passed, 0 failed, 17 skipped, 31 subtests passed** after all fixes.
- **D1 (fixed):** shipped `gold_oil.tp_pct` was tuned 10 → 6 in `config.yaml`
  (commit `2f95934`) but `config.example.yaml` and the shipped-config test were
  left at 10.0. Example synced, test updated, geometry test helper kept at 10.0
  so the 3%/10% formula is still verified independently of tuning.
- **D2 (fixed):** paper break-even was applied only AFTER scanning the whole
  price history, so a later bar was judged against the ORIGINAL stop. A trade
  that reached +1R, returned through entry and then hit target was booked as a
  full win; live (exchange stop already at entry) would have stopped at ~0R.
  `core/supply_demand.py:manage_paper` now applies break-even chronologically,
  from the bar after the trigger. New regression test
  `test_short_protected_at_break_even_is_stopped_when_price_crosses_entry`.
- **D3 (fixed):** duplicate `ExchangeHandler.place_take_profit_order`
  definition (the first was dead code shadowed by the second, with different
  Binance order semantics). Dead copy removed, live implementation unchanged.
- Added `tools/strategy_replay.py`: drives the REAL `SupplyDemand.check_entry`
  over historical Gate.io candles with the shipped fill/cost rules.
- Added `tools/live_client_verify.py`: real Binance + Gate.io public-client
  verification (OHLCV, clock skew, metadata, precision, min size, rate limit).
  Result: **17 PASS, 0 FAIL public; 8 BLOCKED authenticated/testnet checks**
  (no testnet keys — reported, never faked).

## Remaining work
- Owner decision: take Supply & Demand V1 off real money.
- Blocked: testnet keys (8 client checks), staging MariaDB (restore drill),
  VPS (install/update), production fills (exact loss reconstruction),
  pixel-level UI review.
- Do not merge `main` or deploy to production without owner approval.

## Confirmed defects
| ID | Severity | Status | Evidence |
|---|---|---|---|
| D1 | High (config drift) | fixed | `config.example.yaml`, `tests/test_gold_oil.py` |
| D2 | Critical (paper P&L overstates live) | fixed | `core/supply_demand.py`, new test |
| D3 | Medium (two order-path implementations) | fixed | `core/exchange_handler.py` |

## Modified files
- `core/supply_demand.py`
- `core/exchange_handler.py`
- `config.example.yaml`
- `tests/test_gold_oil.py`
- `tests/test_review_fixes.py`
- `tools/strategy_replay.py` (new)
- `tools/live_client_verify.py` (new)
- `tools/gold_oil_lab.py` (parameter sweep)

## Test results
- Targeted: `tests/test_review_fixes.py tests/test_paper_upgrades.py tests/test_gold_oil.py` → 44 passed.
- Full suite before fixes: 1037 passed / 3 failed / 18 skipped.
- Full suite after fixes: see `docs/recovery/MASTER_PLAN.md` (run pending).

## Blockers
- No real historical trade exports in the workspace → live-loss root cause
  cannot be reconstructed from actual fills; independent replay is used and
  the historical diagnosis is marked **incomplete**.
- No exchange testnet credentials → authenticated order/stop/partial-fill
  verification **BLOCKED**.

## Latest verified commit
- `5ecad9b` on `recovery/production-v2` (code in `45bf499`), full suite green:
  1052 passed / 17 skipped / 0 failed.

## Exact next action
1. Owner reviews `FINAL_REPORT.md` and decides on V1 real money.
2. Supply testnet keys + staging server to clear the BLOCKED checks.
3. Approve merge/deploy separately.
