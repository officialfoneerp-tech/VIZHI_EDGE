# STRATEGY TRIAL LEDGER

Every hypothesis is registered before a test. A trial may only be adopted if
its own pre-registered gates pass; a positive full-window result alone is not
enough. No trial was tuned against the final holdout.

| ID | Hypothesis | Data / costs | Result | Decision |
|---|---|---|---|---|
| SD-V1 | Supply & Demand zone entries | 20 pairs 3k & 8 pairs 5k/9k, 0.07 %/side + funding | 20p −0.212R; 5k −0.211R; 9k −0.180R; holdout +0.179R then −0.281R | REJECT |
| SD-V2 | Quality-scored zones | same | 20p −0.160R; 5k +0.025R unstable; 9k −0.181R; holdout −0.245R | REJECT |
| SD-U | V2 zones + BOS confirmation + near entry + structure TP | 8p 5k funded | +0.0483R/PF 1.078; 1st half −0.0346R; doubled costs −0.0866R/PF 0.877 | REJECT |
| ADP-0 | Adaptive baseline | 20p 3k, 8p 5k/9k | +1.046R, +0.983R, +0.718R; holdout +0.545R; forward 0 trades | PAPER_TEST |
| ADP-MF | Adaptive market filter A/B | same | +0.845R/PF 2.69 vs all modes +0.555R/PF 1.93 | KEEP 35 |
| TREND | EMA-pullback trend continuation | 20p 3k + 8p 5k | −0.056R; 5k −0.191R | REJECT |
| M1 | Time-series momentum, 168h lookback, 24h hold | Gate 3k + Binance 12k, funding, signal-time ATR | Raw −0.030R Gate / −0.089R Binance; portfolio mixed by venue | REJECT |
| M2 | Cross-sectional long top/bottom 2, 24h rebalance | Gate 3k + Binance 12k | Raw −0.130R Gate / −0.091R Binance; portfolio negative on Binance | REJECT |
| M3 | M2 ranking + own 7-day momentum confirmation | Gate 3k + Binance 12k | Raw −0.156R Gate / −0.030R Binance; portfolio −0.259R on Binance | REJECT |
| H4 | Range-regime mean reversion, >2 ATR from EMA20 | Gate 3k + Binance 12k | Gate raw +0.345R / portfolio −5.158R; Binance raw −0.205R / portfolio +0.270R | REJECT (sign unstable) |
| H5 | Volatility contraction then 24-bar breakout | Gate 3k + Binance 12k | Gate −0.374R raw / −0.222R portfolio; Binance −0.169R / −0.504R | REJECT |
| GOLD-XAU | Donchian-20 4h breakout, TP 6 | XAU perp | +10.1R, PF 2.07, 19 trades | PAPER_ONLY |
| OIL-CL | Same family, separate settings | CL perp | +5.0R, PF 1.40, 21 trades | PAPER_ONLY |
| GOLD-PAXG | Gold proxy/perp validation | PAXG | +36.3R, PF 1.87 | PAPER_ONLY |
