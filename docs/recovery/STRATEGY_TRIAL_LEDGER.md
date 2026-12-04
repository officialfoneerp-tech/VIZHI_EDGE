# STRATEGY TRIAL LEDGER

Every hypothesis is registered before a test. A trial may only be adopted if
its own pre-registered gates pass; a positive full-window result alone is not
enough. No trial was tuned against the final holdout.

| ID | Hypothesis | Data / costs | Result | Decision |
|---|---|---|---|---|
| SD-V1 | Supply & Demand zone entries | 20 pairs 3k & 8 pairs 5k/9k, 0.07 %/side + funding | 20p −0.212R; 5k −0.211R; 9k −0.180R; holdout +0.179R then −0.281R | REJECT |
| SD-V2 | Quality-scored zones | same | 20p −0.160R; 5k +0.025R unstable; 9k −0.181R; holdout −0.245R | REJECT |
| SD-U | V2 zones + BOS confirmation + near entry + structure TP | 8p 5k funded | +0.0483R/PF 1.078; 1st half −0.0346R; doubled costs −0.0866R/PF 0.877 | REJECT |
| ADP-0 | Adaptive / Adaptive Pro family baseline | 20p3k, 8p5k/9k + extended Binance/Gate | 20p +1.046R; 9k +0.718R; holdout +0.545R; extended Binance −14.57%/DD15.70%, Gate +67.05%/DD11.13%; forward 0 trades | PAPER_ONLY (venue-unstable) |
| ADP-MF | Adaptive market filter A/B | same | +0.845R/PF 2.69 vs all modes +0.555R/PF 1.93 | KEEP 35 |
| TREND | EMA-pullback trend continuation | 20p 3k + 8p 5k | −0.056R; 5k −0.191R | REJECT |
| M1 | Time-series momentum, 168h lookback, 3 ATR trail / 168h cap | Gate3k + Binance12k, funding, real OHLC stop | Raw +0.113R Gate / −0.022R Binance; portfolio −17.10% / −5.93% | REJECT |
| M2 | Cross-sectional long top/bottom 2, 168h rebalance | Gate3k + Binance12k | Raw −0.248R Gate / +0.004R Binance; portfolio −15.58% / +14.42% | REJECT |
| M3 | M2 ranking + own 7-day momentum, 2.5 ATR trail / 168h | Gate3k + Binance12k | Raw −0.035R Gate / +0.110R Binance; portfolio −3.91% / +7.37% | REJECT |
| H4 | Range-regime mean reversion, >2 ATR from EMA20, EMA20 exit/72h | Gate3k + Binance12k | Gate raw +0.005R / portfolio −3.06%; Binance raw −0.117R / portfolio −6.41% | REJECT |
| H5 | Volatility contraction then 24-bar breakout, 2 ATR trail/120h | Gate3k + Binance12k | Gate +0.0003R raw / −15.04% portfolio; Binance −0.146R / −5.91% | REJECT |
| GOLD-XAU | Donchian-20 4h breakout, TP 6 | Gate + Binance actual XAU perps | Gate +10.1R/PF2.07; Binance +8.8R/PF1.60 | PAPER_ONLY |
| OIL-CL | Same family | Gate + Binance actual CL perps | Gate +5.0R/PF1.40; Binance +4.0R/PF1.29 | PAPER_ONLY |
| GOLD-PAXG | Supplementary gold token | PAXG | +36.3R, PF 2.58 | PAPER_ONLY |
