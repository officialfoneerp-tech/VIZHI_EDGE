# V22 Staging Adaptive Testnet vs Mainnet Audit

Generated: 2026-12-21T05:46:33.411767+00:00

## Finding

Staging `/home/ubuntu/edge-staging/config.yaml` sets `use_testnet: true` and does not set
`demo_api_url`, so `ExchangeHandler` calls CCXT `set_sandbox_mode(True)`. The engine logs
`Enabled binance Sandbox / Testnet mode.` Market data for staging adaptive paper trades
therefore comes from **Binance Futures testnet**, not mainnet. Testnet prices can diverge
sharply from mainnet on thin alt pairs, producing wicks/targets that never existed on mainnet.

## Summary

- Closed staging adaptive trades audited: 11
- Recorded exit reason matched by testnet 1m replay: 11/11
- Recorded exit reason matched by mainnet 1m replay: 10/11
- Testnet-only matches: [2]
- Both match: [1, 3, 4, 5, 6, 9, 10, 11, 12, 13]
- Neither match: []
- Staging exits: {'Take Profit': 3, 'Stop Loss': 8}; net P&L -0.9903 USD, fees 0.5046 USD

## Per-trade replay

| id | pair | side | entry time (UTC) | fill bar | recorded exit | expected touch | testnet first | mainnet first | testnet match | mainnet match |
|---:|---|---|---|---|---|---|---|---|---|---|
| 1 | 币安人生/USDT | SHORT | 2026-12-06 22:00:19.062871 | 2026-12-06T21:00:00+00:00 | Stop Loss | STOP | STOP | STOP | True | True |
| 2 | AVAX/USDT | SHORT | 2026-12-07 16:01:24.225377 | 2026-12-07T15:00:00+00:00 | Take Profit | TARGET | TARGET | STOP | True | False |
| 3 | WIF/USDT | SHORT | 2026-12-07 16:01:24.246261 | 2026-12-07T15:00:00+00:00 | Take Profit | TARGET | TARGET | TARGET | True | True |
| 4 | BAS/USDT | SHORT | 2026-12-08 19:00:24.458519 | 2026-12-08T18:00:00+00:00 | Take Profit | TARGET | TARGET | TARGET | True | True |
| 5 | TUT/USDT | SHORT | 2026-12-09 22:00:55.332012 | 2026-12-09T21:00:00+00:00 | Stop Loss | STOP | STOP | STOP | True | True |
| 6 | ZK/USDT | SHORT | 2026-12-09 22:00:55.360740 | 2026-12-09T21:00:00+00:00 | Stop Loss | STOP | STOP | STOP | True | True |
| 9 | KAS/USDT | SHORT | 2026-12-16 17:01:01.680292 | 2026-12-16T16:00:00+00:00 | Stop Loss | STOP | STOP | STOP | True | True |
| 10 | JUP/USDT | SHORT | 2026-12-16 17:01:01.707407 | 2026-12-16T16:00:00+00:00 | Stop Loss | STOP | STOP | STOP | True | True |
| 11 | LUNA2/USDT | SHORT | 2026-12-16 19:01:01.836171 | 2026-12-16T18:00:00+00:00 | Stop Loss | STOP | STOP | STOP | True | True |
| 12 | NIGHT/USDT | SHORT | 2026-12-17 01:01:02.572845 | 2026-12-17T00:00:00+00:00 | Stop Loss | STOP | STOP | STOP | True | True |
| 13 | SWARMS/USDT | SHORT | 2026-12-17 09:01:01.595901 | 2026-12-17T08:00:00+00:00 | Stop Loss | STOP | STOP | STOP | True | True |

## Exit-bar testnet vs mainnet extremes

| id | pair | testnet high | mainnet high | testnet low | mainnet low |
|---:|---|---:|---:|---:|---:|
| 1 | 币安人生/USDT | 0.453 | 0.4555 | 0.44469 | 0.4445 |
| 2 | AVAX/USDT | 5.717 | 5.688 | 5.1 | 5.604 |
| 3 | WIF/USDT | 0.116 | 0.1161 | 0.115 | 0.1149 |
| 4 | BAS/USDT | 0.011021 | 0.011022 | 0.010842 | 0.010829 |
| 5 | TUT/USDT | 0.01029 | 0.01029 | 0.01016 | 0.01015 |
| 6 | ZK/USDT | 0.006 | 0.006002 | 0.00591 | 0.005911 |
| 9 | KAS/USDT | 0.02163 | 0.02164 | 0.021 | 0.02098 |
| 10 | JUP/USDT | 0.1831 | 0.1833 | 0.181 | 0.181 |
| 11 | LUNA2/USDT | 0.02607 | 0.02608 | 0.02577 | 0.02577 |
| 12 | NIGHT/USDT | 0.0341 | 0.03418 | 0.03289 | 0.03283 |
| 13 | SWARMS/USDT | 0.00626 | 0.006272 | 0.00513 | 0.005088 |

## Key case: AVAX staging trade #2

- Recorded: SHORT @ 5.613, TP 5.323907, exit 2026-12-07 17:01:07 UTC, +$2.5245 (+2.55R).
- Testnet 15:00 UTC fill-bar high = 5.7170 (< stop 5.72419); testnet 16:00 UTC judged-bar low =
  5.1000 (1m wick at 16:28 UTC), so TP 5.323907 prints on testnet and staging books +2.55R.
- Mainnet Binance Futures 15:00 UTC fill-bar high = 5.7280 >= stop 5.72419, so on mainnet the
  trade is stopped out on its fill bar (-1R), not a take profit. Mainnet 16:00 UTC judged-bar
  low = 5.6040 (spot 5.6100) never reaches TP. The trade flips from TP on testnet to SL on mainnet.
- The testnet-only flash wick is 1m-visible only on testnet and is not a mainnet executable price.

## Implications

- Staging paper P&L is an operations/smoke-test signal only; it is **not** strategy evidence
  and must not be compared with mainnet C2/VOL paper books or used for promotion.
- Any future staging run intended as strategy evidence must use mainnet public market data
  (or a documented demo endpoint whose market data is validated against mainnet), not the
  Binance testnet sandbox price feed.
- The same finding applies to all staging strategies (adaptive, supply_demand, gold_oil):
  entry/exit prices come from the sandbox feed while `dry_run: true` only disables orders.
