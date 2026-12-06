# Exchange → database reconciliation: two real defects

Date: 2026-12-06 · Branch `recovery/production-v2` · Demo venue only.

Two defects in the live reconciler made a closed position book a **fabricated
loss** instead of the venue's actual result. Both were found by asserting the
database row against the Demo venue's fills, not by reading the code.

## Defect 1 — the fill query resolved to the wrong market

`core/supply_demand.py` and `core/supply_demand_pro.py` called

```python
exchange.exchange.fetch_my_trades(t.pair, limit=20)
```

On a futures account the bare pair `BTC/USDT` resolves to the **spot** market,
which holds no trades for this book. The query returned an unrelated (or
empty) page.

## Defect 2 — no `since`, so ccxt returned the OLDEST history page

With no `since` argument ccxt paginates from the beginning of the account's
history. Even after mapping the symbol, the 20 rows returned were hours old
(timestamps ~1796537xxxxxxxx) and the position's closing fill
(~1796547xxxxxxxx) was never in the window.

With no closing fill the reconciler fell back to

```python
exit_px, reason = t.stop_loss, 'Stop Loss'
```

which books the **stop price** as the exit even though the position left at a
completely different price.

### Observed impact (real Demo position, real SIGKILL restart)

| | database | venue fills |
|---|---|---|
| exit | 43 094.13 (= stop) | 43 929.10 |
| PnL | **−1.8460 USDT** | **−0.1603 USDT** |

A position that lost 0.16 USDT was recorded as a 1.85 USDT loss.

## Fix

* query the settled contract symbol: `exchange.get_exchange_symbol(t.pair)`;
* query from the position's own life: `fetch_my_trades(symbol, since=entry_ms-60s, 200)`;
* Binance conditional orders fire into a NEW child order, so the closing fill
  never carries the row's algo id. Exact-fee settlement now binds the child
  fill ids (deduplicated by event id, accumulated to the row's quantity), so
  the exact path is reachable and unrelated fills are not pulled in.

## Verification

`tools/binance_demo_restart_probe.py` now asserts the database equals the
venue fills (exit VWAP, fees, realised PnL net of fees):

```
KILLED <pid>
RESTART position=1 size=0.002 sl=open tp=open
  FILL buy  px=43974.1 qty=0.002 fee=0.03517928
  FILL sell px=43929.1 qty=0.002 fee=0.03514328
RECONCILED status=CLOSED exit=43929.1 pnl=-0.16032256 fees=0.07032256
VENUE_FILLS closes=1 gross=-0.090000 fees=0.070323 net=-0.160323
DB_EQUALS_VENUE
CLEAN positions=0
```

Regression tests added (both fail on the old code):

* `tests/test_acceptance_execution_evidence.py::test_protective_exit_bound_by_child_fill_not_algo_id`
* `tests/test_acceptance_execution_evidence.py::test_reconciler_queries_settled_symbol_since_entry`

Full suite: **1418 passed / 0 failed / 0 skipped / 31 subtests** (198.54 s).
