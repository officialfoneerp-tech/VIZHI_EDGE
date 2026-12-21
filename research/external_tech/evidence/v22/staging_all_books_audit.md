# V22 Staging All-Books Testnet/Mainnet Audit (P0-7)

Generated: 2026-12-21T06:30:54.253894+00:00

**Policy:** staging_ops_testnet_only: staging uses Binance Futures testnet market data (use_testnet: true) and is excluded from strategy evidence (V22 D-V22-03 Option A)

## Summary

- Staging books audited: 5 (adaptive, gold_oil, supply_demand)
- Closed staging trades: 11 (classified testnet/mainnet: 11, unclassified: 0)
- Open staging positions: 2

## Books

| Account | Strategy | Evidence class | Closed | Open | Closed P&L | Fees | Signals |
|---:|---|---|---:|---:|---:|---:|---|
| 1 | adaptive | staging_ops_testnet_only | 11 | 0 | -0.990325 | 0.504566 | ACCEPTED:11, REJECTED:31(SAME_SIDE_CAP (2)) |
| 2 | gold_oil | staging_ops_testnet_only | 0 | 1 | 0 | 0 | ACCEPTED:1 |
| 3 | gold_oil | staging_ops_testnet_only | 0 | 1 | 0 | 0 | ACCEPTED:1 |
| 4 | adaptive | staging_ops_testnet_only | 0 | 0 | 0 | 0 | - |
| 5 | supply_demand | staging_ops_testnet_only | 0 | 0 | 0 | 0 | - |

## Closed trade classification

| Trade | Account | Strategy | Pair | Exit | Testnet match | Mainnet match | Classification |
|---:|---:|---|---|---|---|---|---|
| 1 | 1 | adaptive | 币安人生/USDT | Stop Loss | True | True | both_match |
| 2 | 1 | adaptive | AVAX/USDT | Take Profit | True | False | testnet_only |
| 3 | 1 | adaptive | WIF/USDT | Take Profit | True | True | both_match |
| 4 | 1 | adaptive | BAS/USDT | Take Profit | True | True | both_match |
| 5 | 1 | adaptive | TUT/USDT | Stop Loss | True | True | both_match |
| 6 | 1 | adaptive | ZK/USDT | Stop Loss | True | True | both_match |
| 9 | 1 | adaptive | KAS/USDT | Stop Loss | True | True | both_match |
| 10 | 1 | adaptive | JUP/USDT | Stop Loss | True | True | both_match |
| 11 | 1 | adaptive | LUNA2/USDT | Stop Loss | True | True | both_match |
| 12 | 1 | adaptive | NIGHT/USDT | Stop Loss | True | True | both_match |
| 13 | 1 | adaptive | SWARMS/USDT | Stop Loss | True | True | both_match |

## Open positions and mark availability

| Trade | Account | Strategy | Pair | Side | Entry | Stored mark | Testnet ticker | Mainnet ticker | Unrealised |
|---:|---:|---|---|---|---:|---|---|---|---|
| 7 | 2 | gold_oil | XAU/USDT | SHORT | 3703.27 | None | 3663.74 | 3663.93 | unavailable: no live mark stored in staging DB; reports must label unrealised P&L unavailable rather than zero |
| 8 | 3 | gold_oil | XAU/USDT | SHORT | 3703.27 | None | 3663.67 | 3663.93 | unavailable: no live mark stored in staging DB; reports must label unrealised P&L unavailable rather than zero |

## Findings

- Every closed staging trade is the 11-trade adaptive book already
  replayed on testnet vs mainnet 1m candles; 11/11 match testnet,
  10/11 match mainnet, trade #2 (AVAX) flips TP->SL on mainnet.
- `supply_demand` (user 5, bot disabled) has 0 trades, 0 signals and
  0 funding rows. `gold_oil` (users 2/3) has 0 closed trades and two
  open XAU/USDT shorts with no stored live mark.
- Staging books are testnet operations/smoke-test evidence only and
  are excluded from strategy evidence. Unrealised P&L is unavailable,
  never fabricated or treated as zero.
