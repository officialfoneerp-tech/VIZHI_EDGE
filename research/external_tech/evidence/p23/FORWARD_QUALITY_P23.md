# P23-REGIME Forward / Exit-Quality Detail

Generated: 2026-12-21T08:01:06.959527+00:00

| Stream | n | Winners | Losers | MFE>=0.5R then loss | MFE>=1R then loss | Giveback med W / L |
|---|---:|---:|---:|---:|---:|---|
| c2_baseline | 5902 | 2092 | 3810 | 1963 (33.26%) | 925 (15.67%) | 0.6041 / 1.51 |
| c2_funding_tailwind | 2392 | 887 | 1505 | 776 (32.44%) | 375 (15.68%) | 0.605 / 1.4976 |
| vol_funding_tailwind | 1324 | 593 | 731 | 352 (26.59%) | 135 (10.2%) | 0.7092 / 1.3967 |
| adaptive_committed | 318 | 97 | 221 | 121 (38.05%) | 67 (21.07%) | 0.3596 / 1.618 |
| gold_oil_actual | 81 | 36 | 45 | 24 (29.63%) | 12 (14.81%) | 0.1971 / 1.5155 |
| forward_mainnet | 37 | 9 | 28 | 16 (43.24%) | 5 (13.51%) | 0.5015 / 1.6256 |

## Forward mainnet entry/exit detail (n=37, all SHORT)
- Entry fill delay (s): {'median': 169.0, 'mean': 192.3, 'min': 11.0, 'max': 599.0}
- Entry vs bar open (bp): {'median': -1.825, 'mean': -2.413}
- Entry vs bar open (R): {'median': 0.0055, 'mean': 0.0061}
- First touch: {'NA': 9, 'STOP': 28}
- Gap-through-stop count: 0
- Exit reasons: {'Time': 9, 'Stop Loss': 28}
- Books: {'c2_original': 18, 'c2_ft': 8, 'c2_short': 8, 'vol_funding': 3}
- BTC causal context: {'btc_trend': {'bear': 37}, 'btc_vol': {'high': 8, 'mid': 2, 'low': 27}, 'btc_reversal': {'reversal_down': 5, 'stable': 32}}
- MFE/MAE/giveback percentiles (p10,p50,p90): {'mfe_r_p10_p50_p90': [0.2111, 0.7613, 1.8778], 'mae_r_p10_p50_p90': [-1.7791, -1.2081, -0.4684], 'giveback_r_p10_p50_p90': [0.4631, 1.4516, 2.2921]}

Forward MFE/MAE come from the committed 1m replay; historical stream MFE/MAE use unified 1h bars during hold; Gold/Oil uses 4h bars. OHLC extremes do not claim intrabar order.
