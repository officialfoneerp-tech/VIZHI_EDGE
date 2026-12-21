# P23-REGIME Side Bias / Signal Attrition / Market-Time Summary

Generated: 2026-12-21T07:29:53.608044+00:00

- Pre-registration: `2665185` (plus addenda 01–05)
- C2 raw signals: 31277 {'SHORT': 18070, 'LONG': 13207}; gate-pass: {'SHORT': 8444, 'LONG': 1138}
- VOL raw signals: 4155 {'SHORT': 2934, 'LONG': 1221}; gate-pass: {'SHORT': 1456, 'LONG': 113}

## Accepted streams (side counts)

| Stream | n | Side counts |
|---|---:|---|
| c2_baseline | 5902 | {'SHORT': 3170, 'LONG': 2732} |
| c2_funding_tailwind | 2392 | {'SHORT': 2012, 'LONG': 380} |
| c2_funding_short_only | 2012 | {'SHORT': 2012} |
| vol_funding_tailwind | 1324 | {'SHORT': 1219, 'LONG': 105} |
| vol_unfiltered | 3352 | {'SHORT': 2292, 'LONG': 1060} |
| adaptive_committed | 318 | {'SHORT': 161, 'LONG': 157} |
| gold_oil_actual | 81 | {'LONG': 37, 'SHORT': 44} |
| gold_oil_actual_estimated_funding | 13 | {'LONG': 3, 'SHORT': 10} |
| gold_oil_paxg | 47 | {'LONG': 47} |
| legacy_supply_demand | 329 | {'SHORT': 204, 'LONG': 125} |
| legacy_supply_demand_v2 | 143 | {'SHORT': 81, 'LONG': 62} |
| legacy_supply_demand_unified | 144 | {'SHORT': 86, 'LONG': 58} |
| forward_mainnet | 37 | {'SHORT': 37} |

## C2 raw signals by year

| Year | raw | SHORT | LONG | gate pass | gate SHORT | gate LONG |
|---|---:|---:|---:|---:|---:|---:|
| 2019 | 29 | 14 | 15 | 6 | 6 | 0 |
| 2020 | 2335 | 1047 | 1288 | 841 | 775 | 66 |
| 2021 | 3989 | 1752 | 2237 | 1333 | 1275 | 58 |
| 2022 | 4333 | 3074 | 1259 | 1238 | 1025 | 213 |
| 2023 | 4990 | 2657 | 2333 | 1399 | 1159 | 240 |
| 2024 | 5411 | 2985 | 2426 | 2025 | 1922 | 103 |
| 2025 | 5105 | 3339 | 1766 | 1549 | 1365 | 184 |
| 2026 | 5085 | 3202 | 1883 | 1191 | 917 | 274 |

## VOL raw signals by year

| Year | raw | SHORT | LONG | gate pass | gate SHORT | gate LONG |
|---|---:|---:|---:|---:|---:|---:|
| 2019 | 6 | 6 | 0 | 5 | 5 | 0 |
| 2020 | 295 | 153 | 142 | 126 | 117 | 9 |
| 2021 | 421 | 287 | 134 | 225 | 222 | 3 |
| 2022 | 565 | 439 | 126 | 206 | 187 | 19 |
| 2023 | 663 | 436 | 227 | 257 | 216 | 41 |
| 2024 | 670 | 464 | 206 | 319 | 306 | 13 |
| 2025 | 814 | 641 | 173 | 263 | 255 | 8 |
| 2026 | 721 | 508 | 213 | 168 | 148 | 20 |

## Causal BTC market-time share (4h bars)

- **btc_trend**: {'n': 15918, 'bear': {'n': 4719, 'pct': 29.65}, 'bull': {'n': 5316, 'pct': 33.4}, 'range': {'n': 5883, 'pct': 36.96}}
- **btc_vol**: {'n': 15905, 'high': {'n': 4581, 'pct': 28.8}, 'low': {'n': 5624, 'pct': 35.36}, 'mid': {'n': 5700, 'pct': 35.84}}
- **btc_reversal**: {'n': 15888, 'other': {'n': 3529, 'pct': 22.21}, 'reversal_down': {'n': 2013, 'pct': 12.67}, 'reversal_up': {'n': 1980, 'pct': 12.46}, 'stable': {'n': 8366, 'pct': 52.66}}

## C2 raw signals by BTC trend

- bear: raw 11212 (SHORT 10450, LONG 762), gate 4379
- bull: raw 10386 (SHORT 1764, LONG 8622), gate 1831
- range: raw 9679 (SHORT 5856, LONG 3823), gate 3372

## VOL raw signals by BTC trend

- bear: raw 1508 (SHORT 1438, LONG 70), gate 615
- bull: raw 1097 (SHORT 320, LONG 777), gate 289
- range: raw 1550 (SHORT 1176, LONG 374), gate 665

Staging trades are operations-only/testnet evidence (D-V22-03) and are excluded from all strategy/regime evidence.
