# REAL-CLIENT TEST REPORT — Binance and Gate.io

Tool: `tools/live_client_verify.py`. It builds the project’s **own adapters**
(`core.exchange_handler.ExchangeHandler` for Binance USDT-M futures,
`core.gateio_handler.GateioHandler` for Gate.io USDT perps) with
`allow_env_fallback=False`. That flag makes them PUBLIC DATA ONLY: even if the
workspace `.env` held live keys, these clients cannot see them. No order is
placed and no position is read.

Run:
```
.venv/bin/python tools/live_client_verify.py --json docs/recovery/real_client_verify.json
```
Executed 2026-12-04. Machine-readable output: `docs/recovery/real_client_verify.json`.

## 1. Public-endpoint result — 17 PASS, 0 FAIL

| Venue | Check | Result |
|---|---|---|
| Binance | public-only client (no key used) | PASS |
| Binance | markets load + BTC/USDT futures symbol | PASS (`BTC/USDT`) |
| Binance | real 1h OHLCV, closed bars only | PASS (210 bars, 2026-11-25 10:00 → 2026-12-04 03:00) |
| Binance | exchange clock skew < 5 s | PASS (57 ms) |
| Binance | contract size metadata | PASS (1.0) |
| Binance | price precision | PASS (61234.6) |
| Binance | amount precision / step | PASS (0.001) |
| Binance | minimum notional rules read | PASS (min cost 50.0 USDT) |
| Binance | rate-limit configured | PASS (50 ms) |
| Gate.io | real 1h OHLCV BTC/USDT | PASS (210 bars) |
| Gate.io | market metadata BTC/USDT | PASS |
| Gate.io | min size BTC/USDT | PASS (0.0001) |
| Gate.io | real 1h OHLCV XAU/USDT | PASS (210 bars) |
| Gate.io | market metadata XAU/USDT | PASS |
| Gate.io | min size XAU/USDT | PASS (0.0001) |
| Gate.io | exchange clock skew < 5 s | PASS (63 ms) |
| Gate.io | one-way position mode is never written by the adapter | PASS |

This verifies what a bot actually depends on before it can trade: live
candles, closed-bar discipline, venue metadata, symbol normalisation, price
and quantity precision, minimum size/notional, clock skew and rate limits.

## 2. Authenticated / testnet checks — 8 BLOCKED

No exchange testnet API key exists in this workspace, so these were **not
executed** and are reported BLOCKED rather than faked:

| Venue | Check | Status |
|---|---|---|
| Binance | testnet order placement | BLOCKED |
| Binance | testnet stop-loss / take-profit | BLOCKED |
| Binance | testnet partial fill + cancel | BLOCKED |
| Binance | authenticated position reconciliation | BLOCKED |
| Gate.io | testnet order placement | BLOCKED |
| Gate.io | testnet stop-loss / take-profit | BLOCKED |
| Gate.io | testnet partial fill + cancel | BLOCKED |
| Gate.io | authenticated position reconciliation | BLOCKED |

What would unblock them: a testnet/demo key for each venue, IP-whitelisted to
this workspace, supplied through `.env` or the dashboard, with Futures
enabled. Those checks must place and cancel **testnet** orders only. Do not
use a production key for this.

## 3. Honest scope
- The public checks prove the adapters read the real venues correctly. They do
  **not** prove an order can be placed, filled, stopped or cancelled on a real
  account.
- Authenticated behaviour is covered only by the emulator (336 scenarios) and
  the unit tests; that is not a substitute for the blocked testnet run.
- No production credentials, customer keys or real-money orders were used.

## 4. Verdict
Public real-client verification: **PASS**. Authenticated real-client
verification: **BLOCKED**, named above. Release readiness cannot claim the
authenticated path is proven.
