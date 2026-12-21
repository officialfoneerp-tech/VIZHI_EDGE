# P23-REGIME Trade-Quality Summary

Generated: 2026-12-21T07:59:20.221305+00:00

MFE/MAE in R; giveback = max(0, MFE - realised R); capture = realised R / MFE. Historical replays use unified 1h bars during hold; forward mainnet uses committed 1m replay; Gold/Oil uses 4h instrument bars. OHLC extremes do not claim intrabar order.

| Stream | n | MFE med | MAE med | Giveback med | Capture med | %MFE>=1R | %MFE>0 but loss | %winner MAE<=-1R |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| c2_baseline | 5902 | 0.9923 | -1.0509 | 1.3022 | -0.8915 | 49.7 | 64.08 | 0.0 |
| c2_funding_tailwind | 2392 | 1.0465 | -1.0452 | 1.2837 | -0.8244 | 51.25 | 62.33 | 0.0 |
| vol_funding_tailwind | 1324 | 1.0643 | -0.9556 | 1.194 | -0.4301 | 52.19 | 55.14 | 0.0 |
| adaptive_committed | 318 | 1.0344 | -1.1087 | 1.4007 | -1.008 | 50.63 | 69.18 | 0.0 |
| c2_funding_short_only | 2012 | 1.0654 | -1.0377 | 1.2706 | -0.7791 | 52.09 | 61.18 | 0.0 |
| vol_unfiltered | 3352 | 1.0424 | -1.0195 | 1.2628 | -0.7107 | 51.25 | 59.9 | 0.0 |
| gold_oil_actual | 81 | 1.295 | -1.0069 | 1.0884 | -0.6296 | 58.02 | 55.56 | 0.0 |
| gold_oil_actual_estimated_funding | 13 | 2.0108 | -0.9871 | 1.0901 | 0.5606 | 61.54 | 46.15 | 0.0 |
| gold_oil_paxg | 47 | 2.0738 | -0.842 | 0.9088 | 0.7542 | 65.96 | 38.3 | 0.0 |
| legacy_supply_demand | 329 | 0.8142 | -1.1562 | 1.3845 | -1.3522 | 45.59 | 67.78 | 0.0 |
| legacy_supply_demand_v2 | 143 | 0.7516 | -1.0705 | 1.2721 | -0.6251 | 40.56 | 58.74 | 0.0 |
| legacy_supply_demand_unified | 144 | 0.6296 | -1.0635 | 1.2295 | -0.8065 | 36.11 | 56.25 | 0.0 |
| forward_mainnet | 37 | 0.7613 | -1.2081 | 1.4516 | -1.3523 | 32.43 | 75.68 | 0.0 |

## By side

| Stream | Side | n | MFE med | MAE med | Giveback med | Capture med | %MFE>=1R | %MFE>0 but loss |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| c2_baseline | LONG | 2732 | 0.9859 | -1.0606 | 1.3358 | -0.9385 | 49.52 | 65.3 |
| c2_baseline | SHORT | 3170 | 0.9988 | -1.0427 | 1.279 | -0.8488 | 49.84 | 63.03 |
| c2_funding_tailwind | LONG | 380 | 0.9187 | -1.0834 | 1.335 | -1.0391 | 46.84 | 68.42 |
| c2_funding_tailwind | SHORT | 2012 | 1.0654 | -1.0377 | 1.2706 | -0.7791 | 52.09 | 61.18 |
| vol_funding_tailwind | LONG | 105 | 0.9454 | -1.0302 | 1.2612 | -0.7728 | 48.57 | 63.81 |
| vol_funding_tailwind | SHORT | 1219 | 1.0691 | -0.9214 | 1.185 | -0.3774 | 52.5 | 54.39 |
| adaptive_committed | LONG | 157 | 0.9771 | -1.1441 | 1.505 | -1.0931 | 49.04 | 69.43 |
| adaptive_committed | SHORT | 161 | 1.1081 | -1.0764 | 1.2973 | -0.9405 | 52.17 | 68.94 |
| c2_funding_short_only | SHORT | 2012 | 1.0654 | -1.0377 | 1.2706 | -0.7791 | 52.09 | 61.18 |
| vol_unfiltered | LONG | 1060 | 1.0065 | -1.0652 | 1.3421 | -0.9013 | 50.09 | 64.34 |
| vol_unfiltered | SHORT | 2292 | 1.0541 | -1.0026 | 1.226 | -0.5908 | 51.79 | 57.85 |
| gold_oil_actual | LONG | 37 | 1.6772 | -1.0069 | 1.0884 | -0.5815 | 56.76 | 54.05 |
| gold_oil_actual | SHORT | 44 | 1.2195 | -0.9959 | 1.0775 | -0.6771 | 59.09 | 56.82 |
| gold_oil_actual_estimated_funding | LONG | 3 | 0.0577 | -1.0741 | 1.0901 | -18.1615 | 33.33 | 66.67 |
| gold_oil_actual_estimated_funding | SHORT | 10 | 2.0823 | -0.9852 | 1.1037 | 0.5813 | 70.0 | 40.0 |
| gold_oil_paxg | LONG | 47 | 2.0738 | -0.842 | 0.9088 | 0.7542 | 65.96 | 38.3 |
| legacy_supply_demand | LONG | 125 | 0.7192 | -1.2304 | 1.4192 | -1.5099 | 42.4 | 75.2 |
| legacy_supply_demand | SHORT | 204 | 0.9052 | -1.1314 | 1.3189 | -1.1504 | 47.55 | 63.24 |
| legacy_supply_demand_v2 | LONG | 62 | 0.7621 | -1.0937 | 1.2991 | -0.873 | 41.94 | 62.9 |
| legacy_supply_demand_v2 | SHORT | 81 | 0.7516 | -1.0577 | 1.2091 | -0.485 | 39.51 | 55.56 |
| legacy_supply_demand_unified | LONG | 58 | 0.4868 | -1.088 | 1.2568 | -1.7143 | 34.48 | 63.79 |
| legacy_supply_demand_unified | SHORT | 86 | 0.7253 | -1.0111 | 1.1865 | -0.2711 | 37.21 | 51.16 |
| forward_mainnet | SHORT | 37 | 0.7613 | -1.2081 | 1.4516 | -1.3523 | 32.43 | 75.68 |

