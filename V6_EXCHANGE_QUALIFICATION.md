# V6 EXCHANGE QUALIFICATION

Date: 2026-12-06 · public read-only qualification
Tool: `tools/exchange_qualification.py` · artifact `docs/recovery/exchange_qualification_v6.json`

## 1. Scope
No API keys and no orders. The tool loads native market metadata and 300 1h
candles directly from each venue, then computes the shared market-intelligence
regime, contract size, precision, minimum-order viability and candle hashes.

## 2. Results
| Venue | Pair | Last price | Contract size | Regime | Native hash |
|---|---|---:|---:|---|---|
| Binance | BTC/USDT:USDT | 44,298.0 | 1 | TREND_DOWN | distinct |
| Binance | ETH/USDT:USDT | 1,395.51 | 1 | TREND_DOWN | distinct |
| Binance | SOL/USDT:USDT | 59.35 | 1 | TRANSITION | distinct |
| Gate.io | BTC/USDT:USDT | 44,285.1 | 0.0001 | TREND_DOWN | distinct |
| Gate.io | ETH/USDT:USDT | 1,395.84 | 0.01 | TREND_DOWN | distinct |
| Gate.io | SOL/USDT:USDT | 59.30 | 1 | TRANSITION | distinct |

- Every pair's Binance and Gate candle hashes differ: no silent substitution
  of one exchange's market data for the other.
- Contract sizes are correctly venue-native (Gate BTC 0.0001 BTC, Gate ETH
  0.01 ETH; Binance linear contracts 1 unit as reported by ccxt).
- Native symbols and precision are present; no proxy symbol is used.
- The shared regime classifier produces the same qualitative state on both
  feeds for these pairs, while prices and hashes remain independent.

## 3. Minimum-order observation
At the raw minimum amount, Binance BTC/ETH/SOL fail the *cost* minimum unless
the order is lifted to the venue's minimum notional. That is expected and is
handled by `core/order_constraints.py`; it is not a qualification failure.
Gate's smaller BTC contract makes small accounts viable there.

## 4. Not performed — BLOCKED
- Authenticated testnet order, SL/TP, partial fill, cancellation and
  reconciliation. No authorized testnet credentials exist in this workspace.
- Exchange outage/rate-limit/ambiguous-response live tests. The emulator and
  synthetic suites cover the code paths, but this is not testnet evidence.
- Full 20-pair × venue production dataset qualification (3 pairs sampled).

**Authenticated exchange qualification: BLOCKED.** Do not mark live execution
ready from this public-only evidence.
