# EMULATOR TEST REPORT

## 1. What the emulator is
`tests/gate_sim.py` — a simulated Gate.io APIv4 futures REST server. It
replaces only the HTTP layer (`client.fetch`) of a **real `ccxt.gateio`
instance**, so everything above it is the installed ccxt: request building,
signing headers, response parsing and error mapping. Nothing here talks to the
network and no real credentials are used.

It models:
- market and limit orders, long/short, reduce-only, trigger (stop/target) orders
- partial fills (`fill_mode`: rest / fill / partial), cancellation, rejection
- contract multipliers, tick/step precision, min size, min notional
- maker/taker fees and funding fields (funding is not charged in the paper book)
- limit fill both by price touch and by trade-through (`match_by_price`)
- alarms: injected faults (`inject`), timeouts, rate-limit errors, duplicate and
  out-of-order replies, price-order propagation lag (`price_order_lag`),
  misbehaving reduce-only, string sizes vs ints, hedge/dual mode detection
- position and balance changes from fills
- exchange-side stop verification (`fetch_order_status` for both regular and
  algo/trigger orders)

`tests/gate_sim.py` is the only fake in these tests; the trading engine under
test is the **actual** `core.supply_demand.run_live`, not a copy.

## 2. Scenario coverage (executed in this workspace)

Command:
```
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_gateio_adapter.py \
  tests/test_gateio_lifecycle.py tests/test_live_entry_safety.py \
  tests/test_live_safety.py tests/test_incident_bracket_lag.py \
  tests/test_sd_fill_or_cancel.py tests/test_bracket_verification.py -q
```
Result: **336 passed, 31 subtests passed, 0 failed, 0 skipped** in 3.97 s.

| Scenario | Behaviour verified |
|---|---|
| Entry limit rests then fills | Row promoted, stop and target placed, verified `open`. |
| Partial fill then remainder cancelled | Filled amount recorded and protected now; remainder retried until confirmed over. |
| Stop placement fails after fill | Position flattened reduce-only, SAFE_MODE latched, alert sent. |
| Stop cancel during break-even fails | New stop verified first; both stops kept, retried next cycle, never unprotected. |
| Old stop already gone | Row moved to the new stop in one transaction, no duplicate. |
| Order not visible yet (algo propagation) | `unknown` keeps the id, no replacement, no flatten; re-checked next cycle. |
| Unmatched same-side resting limit | Never cancelled on a guess; SAFE_MODE; row preserved. |
| Two candidate lost orders | Ambiguous → SAFE_MODE, nothing adopted. |
| Position size grew beyond the row | SAFE_MODE; no silent add; stop resized only after confirmed cancel. |
| Position closed on the exchange | Row closed from the real closing fill; opposite bracket cancelled. |
| Restart between DB row and order | Row still PENDING/adopted by client id; recovery finishes. |
| Rate limit / timeout / dropped connection | Pause and single retry; nothing double-placed. |
| Hedge/dual mode account | Detected and fails closed; no position-mode write with open positions. |
| Fee/slippage accounting | Taker fee per side and slippage included in the close PnL and R. |

## 3. What the emulator cannot prove
- Real exchange behaviour on a live account: actual fills, actual trigger
  semantics under exchange load, real partial-fill sequences, real funding.
  Those are **BLOCKED** without testnet keys (see
  `REAL_CLIENT_TEST_REPORT.md`).
- Real network partitions or process kills were simulated at the client layer,
  not at the OS level. Restart recovery is covered by unit tests that rebuild
  state from the database, not by killing a production process.

## 4. Fault-injection and determinism
Every injected fault is deterministic (`inject(method, pattern, spec, times)`),
so a failing scenario is reproducible. The simulator does not sleep or depend
on wall-clock time; test runs are stable (the same suite passed repeatedly).

## 5. Verdict
Emulator layer: **PASS** for the behaviours listed. It exercises the real
engine through the real ccxt request/parse path. It does not replace the
exchange-client verification, which is reported separately and partially
BLOCKED.
