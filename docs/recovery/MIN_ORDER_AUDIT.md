# EXCHANGE MINIMUM-ORDER AUDIT — SMALL ACCOUNTS

Date: 2026-12-04 · public `ccxt` market metadata · no keys, no orders
Tool: `tools/min_order_audit.py` · evidence `/tmp/ve/min_order_audit.json`

## 1. Method
- 8 default Binance / Gate.io USDT-perp markets.
- Risk-sized notional = `equity × risk% / stop%`; orders are checked against
  the venue's minimum amount and minimum cost, with Gate contract sizes
  applied (one BTC contract is 0.0001 BTC).
- Margin check uses 10× leverage and the production 30 % per-trade margin cap.
- Combinations: equity $10 / $25 / $100, risk 0.5 / 1 / 2 / 3 %, stop
  1 / 2 / 3 / 5 %. A pass requires **both** minimum size and margin cap.

## 2. Pass counts (all stop sizes, 8 pairs × 4 stops = 32)

| Venue | Equity | 0.5 % | 1 % | 2 % | 3 % |
|---|---:|---:|---:|---:|---:|
| Binance | $10 | **5/32** | 10/32 | 17/32 | 22/32 |
| Binance | $25 | 10/32 | 22/32 | 24/32 | 27/32 |
| Binance | $100 | 24/32 | 29/32 | 31/32 | 32/32 |
| Gate.io | $10 | **24/32** | 27/32 | 31/32 | 32/32 |
| Gate.io | $25 | 29/32 | 31/32 | 32/32 | 32/32 |
| Gate.io | $100 | 32/32 | 32/32 | 32/32 | 32/32 |

## 3. Binding constraints
- Binance minimum cost: BTC **$50**, ETH **$20**, LTC **$20**, most alts
  **$5**. Amount minimums: BTC/ETH 0.001, SOL 0.01, XRP 0.1.
- Gate.io minimum amount is in contracts: BTC 1 contract (≈$5.10),
  LTC 0.1 contract (≈$3.86), ADA 10 contracts (≈$1.36). Gate ETH/SOL/XRP
  report no binding cost floor in the public metadata.
- On a **$10 Binance account at 0.5 % risk**, BTC/ETH/LTC and several alts
  cannot meet the minimum on a 1–2 % stop. A 3 % stop still leaves 10/32
  failures. This is a venue/account constraint, not a strategy return result.

## 4. Consequence
- The research candidate is 0.5 % risk / 3 slots on a **$100 paper book**.
  It is not directly executable on a $10 Binance account for most markets.
- The production profile (3 % risk, 5 slots) passes more small-account size
  checks but still fails BTC/ETH/LTC at tight stops; that is why the engine
  takes a smaller size or refuses the order rather than silently over-risking.
- No exchange minimum was relaxed and no order was placed.

## 5. Verdict
**Minimum-order verification: PASS** for the intended $100 paper book.
**BLOCKED** for claiming a $10 Binance live deployment without per-pair
minimum filtering. The engine's existing refusal path is the correct
behaviour; adding pairs on Gate.io is safer for small accounts because its
minimums are lower.
