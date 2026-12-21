# V22 Live Paper vs Frozen Simulator Parity

Generated 2026-12-21T05:42:33.721401+00:00. Fresh public Binance USD-M 4h/funding data; exact frozen indicator/signal functions from `regime_framework` and `vol_funding_paper_engine`.

## c2_original (18 closed trades)

| Metric | Count |
|---|---|
| Indicator values match live record | 18/18 |
| Frozen signal generated at same signal bar and side | 18/18 |
| Signal ATR distance matches live risk0 | 18/18 |
| Funding gate allows at entry | 18/18 |
| Frozen next-open simulator exit reason matches live | 18/18 |
| Frozen next-open simulator exit bar within 4h | 18/18 |
| Frozen exit matches when using live entry price/levels | 18/18 |

## c2_ft (8 closed trades)

| Metric | Count |
|---|---|
| Indicator values match live record | 8/8 |
| Frozen signal generated at same signal bar and side | 8/8 |
| Signal ATR distance matches live risk0 | 8/8 |
| Funding gate allows at entry | 8/8 |
| Frozen next-open simulator exit reason matches live | 8/8 |
| Frozen next-open simulator exit bar within 4h | 8/8 |
| Frozen exit matches when using live entry price/levels | 8/8 |

Filtered events: 11; funding rate recomputation matches 11/11; all rejected by gate 11/11.

## c2_short (8 closed trades)

| Metric | Count |
|---|---|
| Indicator values match live record | 8/8 |
| Frozen signal generated at same signal bar and side | 8/8 |
| Signal ATR distance matches live risk0 | 8/8 |
| Funding gate allows at entry | 8/8 |
| Frozen next-open simulator exit reason matches live | 8/8 |
| Frozen next-open simulator exit bar within 4h | 8/8 |
| Frozen exit matches when using live entry price/levels | 8/8 |

Filtered events: 11; funding rate recomputation matches 11/11; all rejected by gate 11/11.

## vol_funding

| Trade | Signal side match | Dist match | Frozen sim reason/exit | Frozen live-entry reason/exit | Funding gate |
|---|---|---|---|---|---|
| BTC/USDT:USDT:2026-12-16 16:00:00+00:00 | True | True | Stop Loss 1797480000000 (match True/True) | Stop Loss 1797480000000 (match True/True) | True |
| ETH/USDT:USDT:2026-12-18 00:00:00+00:00 | True | True | Stop Loss 1797624000000 (match True/True) | Stop Loss 1797624000000 (match True/True) | True |
| LTC/USDT:USDT:2026-12-16 12:00:00+00:00 | True | True | Stop Loss 1797667200000 (match True/True) | Stop Loss 1797667200000 (match True/True) | True |
