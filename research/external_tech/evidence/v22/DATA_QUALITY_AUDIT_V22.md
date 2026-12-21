# V22 Dataset Manifest & Data-Quality Audit

Generated 2026-12-21T05:48:00.079454+00:00. Sources: public keyless Binance USD-M and Gate USDT-futures klines/funding (URLs in `data/dataset_manifest.json`). Raw cache in `/tmp/ve-v22`; committed evidence is the manifest with sha256 hashes + this audit.

## Coverage totals

| Metric | Value |
|---|---|
| pairs_requested | 19 |
| binance_1m_pairs | 19 |
| binance_4h_pairs | 19 |
| gate_1m_pairs | 12 |
| gate_4h_pairs | 17 |
| binance_funding_pairs | 19 |
| gate_funding_pairs | 18 |
| binance_1m_bars | 146408 |
| binance_4h_bars | 9739 |
| gate_1m_bars | 62087 |
| gate_4h_bars | 5029 |
| binance_1m_missing | 0 |
| binance_4h_missing | 0 |
| gate_1m_missing | 0 |
| gate_4h_missing | 0 |
| binance_1m_zero_volume | 307 |
| gate_1m_zero_volume | 4167 |
| binance_4h_zero_volume | 0 |
| gate_4h_zero_volume | 8 |
| binance_1m_ohlc_violations | 0 |
| gate_1m_ohlc_violations | 0 |
| binance_4h_ohlc_violations | 0 |
| gate_4h_ohlc_violations | 0 |
| binance_1m_duplicates | 0 |
| gate_1m_duplicates | 0 |
| binance_4h_duplicates | 0 |
| gate_4h_duplicates | 0 |
| binance_1m_misaligned | 0 |
| gate_1m_misaligned | 0 |
| binance_4h_misaligned | 0 |
| gate_4h_misaligned | 0 |

## Per-pair Binance data

| Pair | Binance 1m bars | 1m missing | 1m zero-vol | Binance 4h bars | 4h missing | Gate 1m bars (recent cap) | Gate 1m zero-vol | Gate 4h bars | Binance funding events | Cross 4h median dev bp |
|---|---|---|---|---|---|---|---|---|---|---|
| ADA/USDT:USDT | 17041 | 0 | 0 | 552 | 0 | 5244 | 153 | 332 | 126 | 4.853 |
| AVAX/USDT:USDT | 1500 | 0 | 0 | 486 | 0 | 0 |  | 267 | 93 | 1.493 |
| BAS/USDT:USDT | 2460 | 0 | 137 | 491 | 0 | 0 |  | 0 | 191 |  |
| BNB/USDT:USDT | 19201 | 0 | 0 | 561 | 0 | 7644 | 13 | 341 | 131 | 9.786 |
| BTC/USDT:USDT | 14881 | 0 | 0 | 543 | 0 | 7644 | 6 | 323 | 122 | 0.561 |
| DOGE/USDT:USDT | 18961 | 0 | 0 | 560 | 0 | 7163 | 6 | 340 | 130 | 1.433 |
| ETH/USDT:USDT | 18721 | 0 | 0 | 559 | 0 | 7163 | 6 | 339 | 130 | 0.569 |
| JUP/USDT:USDT | 1920 | 0 | 0 | 488 | 0 | 1921 | 1223 | 269 | 188 | 8.061 |
| KAS/USDT:USDT | 1560 | 0 | 2 | 486 | 0 | 1561 | 722 | 267 | 186 | 7.731 |
| LTC/USDT:USDT | 5521 | 0 | 0 | 504 | 0 | 5521 | 12 | 284 | 102 | 2.282 |
| LUNA2/USDT:USDT | 1800 | 0 | 98 | 488 | 0 | 0 |  | 0 | 188 |  |
| NIGHT/USDT:USDT | 1500 | 0 | 0 | 486 | 0 | 1501 | 1025 | 267 | 186 | 11.646 |
| SOL/USDT:USDT | 19441 | 0 | 0 | 562 | 0 | 7642 | 6 | 342 | 131 | 1.228 |
| SWARMS/USDT:USDT | 1440 | 0 | 1 | 486 | 0 | 1441 | 989 | 267 | 186 | 12.937 |
| TUT/USDT:USDT | 1860 | 0 | 69 | 488 | 0 | 0 |  | 269 | 188 | 18.818 |
| WIF/USDT:USDT | 4080 | 0 | 0 | 497 | 0 | 0 |  | 278 | 197 | 5.817 |
| XRP/USDT:USDT | 11041 | 0 | 0 | 527 | 0 | 7642 | 6 | 307 | 114 | 1.094 |
| ZK/USDT:USDT | 1920 | 0 | 0 | 488 | 0 | 0 |  | 269 | 188 | 11.345 |
| 币安人生/USDT:USDT | 1560 | 0 | 0 | 487 | 0 | 0 |  | 268 | 187 | 15.851 |

## Cross-venue 1m close deviation (where Gate recent-cap overlap exists)

| Pair | Overlap bars | Median abs dev bp | p95 abs dev bp | Max abs dev bp | Gate zero-vol in overlap |
|---|---|---|---|---|---|
| ADA/USDT:USDT | 5244 | 7.692 | 8.525 | 25.168 | 153 |
| BNB/USDT:USDT | 7644 | 8.819 | 12.826 | 37.297 | 13 |
| BTC/USDT:USDT | 7644 | 0.575 | 1.668 | 11.725 | 6 |
| DOGE/USDT:USDT | 7163 | 2.172 | 4.521 | 12.458 | 6 |
| ETH/USDT:USDT | 7163 | 0.628 | 1.817 | 14.624 | 6 |
| JUP/USDT:USDT | 1920 | 10.953 | 36.555 | 94.813 | 1222 |
| KAS/USDT:USDT | 1560 | 9.103 | 23.421 | 45.167 | 722 |
| LTC/USDT:USDT | 5521 | 2.397 | 6.895 | 18.323 | 12 |
| NIGHT/USDT:USDT | 1500 | 14.857 | 45.051 | 105.964 | 1025 |
| SOL/USDT:USDT | 7642 | 1.738 | 3.598 | 9.037 | 6 |
| SWARMS/USDT:USDT | 1440 | 20.389 | 57.949 | 119.004 | 989 |
| XRP/USDT:USDT | 7642 | 1.314 | 3.85 | 15.9 | 6 |

## Funding reconciliation (recorded snapshot vs fresh settled Binance rates)

Trades checked: 37; max abs diff: 4.7e-05; mismatches > 1e-4 USD: 0.

## Replay aggregates

| Slice | n | first STOP | first TARGET | target touched pre-exit | stop touched pre-exit | gap-through-stop | median entry delay s | median entry vs 1m open R | median MFE R | median MAE R |
|---|---|---|---|---|---|---|---|---|---|---|
| all | 48 | 35 | 2 | 2 | 35 | 0 | 128.5 | 0.006 | 0.6797 | -1.1966 |
| c2_original | 18 | 9 | 0 | 0 | 9 | 0 | 162.0 | 0.00335 | 0.8457 | -0.99375 |
| c2_ft | 8 | 8 | 0 | 0 | 8 | 0 | 183.0 | 0.00065 | 0.63995 | -1.3502999999999998 |
| c2_short | 8 | 8 | 0 | 0 | 8 | 0 | 135.0 | 0.00955 | 0.6416 | -1.357 |
| vol_funding | 3 | 3 | 0 | 0 | 3 | 0 | 265.0 | 0.0073 | 0.3866 | -1.32 |
| staging_adaptive | 11 | 7 | 2 | 2 | 7 | 0 | 0.0 | 0.1857 | 0.25465 | -1.08115 |
| stop_losses | 36 | 35 | 0 | 0 | 35 | 0 | 141.5 | 0.006 | 0.5306 | -1.2489 |
| time_exits | 9 | 0 | 0 | 0 | 0 | 0 | 128.0 | 0.0053 | 1.773 | -0.517 |

## Manifest fetch errors (Gate partial coverage; no silent venue fallback)

Binance USD-M coverage is complete for all 19 requested pairs. Gate coverage is partial because
Gate does not list every symbol and its recent-candlestick cap rejects older 1m windows; these
errors are recorded rather than back-filled from Binance:

| Key | Error |
|---|---|
| `gate_1m:AVAX/USDT:USDT` | empty or older than Gate 10k-point cap |
| `gate_1m:BAS/USDT:USDT` | empty or older than Gate 10k-point cap |
| `gate_4h:BAS/USDT:USDT` | empty |
| `gate_1m:LUNA2/USDT:USDT` | https://api.gateio.ws/api/v4/futures/usdt/candlesticks?contract=LUNA2_USDT&interval=1m&from=1797404461&to=1797512461: HTTP Error 400: Bad Request |
| `gate_4h:LUNA2/USDT:USDT` | https://api.gateio.ws/api/v4/futures/usdt/candlesticks?contract=LUNA2_USDT&interval=4h&from=1793660461&to=1797512461: HTTP Error 400: Bad Request |
| `gate_funding:LUNA2/USDT:USDT` | https://api.gateio.ws/api/v4/futures/usdt/funding_rate?contract=LUNA2_USDT&from=1796540461&to=1797512461&limit=1000: HTTP Error 400: Bad Request |
| `gate_1m:TUT/USDT:USDT` | empty or older than Gate 10k-point cap |
| `gate_1m:WIF/USDT:USDT` | empty or older than Gate 10k-point cap |
| `gate_1m:ZK/USDT:USDT` | empty or older than Gate 10k-point cap |
| `gate_1m:币安人生/USDT:USDT` | empty or older than Gate 10k-point cap |
