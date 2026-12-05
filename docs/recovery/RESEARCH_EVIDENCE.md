# RESEARCH EVIDENCE

Date: 2026-12-04 · Branch `recovery/production-v2`

## 1. Method
- Hypotheses are stated before a run.
- Signals come from the **real** strategy code on independent Gate.io and
  Binance USDT-perp 1h candles with real funding settlements.
- Momentum exits are strategy-specific and real OHLC stops execute against
  high/low (gap at open); signal-time ATR sets size. No universal 24h hold.
- Costs: **0.07 %/side** (0.05 % taker + 0.02 % slippage) plus funding.
- Fills: close-through only, next decisions from the following bar, stop
  checked before target, chronological break-even, one position per pair.
- Windows: 20 pairs × 3,000 bars (2026-08-14 → 2026-12-02) and an 8-pair ×
  5,000-bar extension.
- No rule is promoted on a full-window result alone: it must also hold in both
  chronological halves and in more than one regime.
- Multiple trials are recorded in `STRATEGY_ENGINEERING.md` and the raw JSON.

## 2. Tested hypotheses and findings
| Hypothesis | Evidence | Decision |
|---|---|---|
| Supply & Demand zones produce positive expectancy on liquid perps | 20 pairs: 177 trades, **−0.212 R**, PF 0.73, DD −42.9 R; both halves negative; 15 consecutive losses | **REJECT** |
| Entry at the near edge, wider/narrower stops, TP 1.5/3.0, ADX/zone/EMA filters repair V1 | 12 variants; the only positive full-window variants reverse in the second half | **REJECT** |
| A quality-scored S&D (V2) has a durable edge | 20 pairs: 59 trades, −0.160 R, PF 0.77; 5,000 bars +0.025 R but halves −0.280/+0.329 | **REJECT / PAPER_ONLY** |
| Regime + liquidity + structure (Adaptive) has a causal edge | 20 pairs: 68 trades, **+1.040 R**, PF 3.35, DD −5.38 R; 5,000 bars +0.983 R; post-R03 extended Binance production −16.94 %/DD17.33 % vs Gate +89.45 %/DD11.34 % | **PAPER_ONLY / venue-unstable** |
| Lowering Adaptive's leader ADX raises net edge | ADX 35: +0.845 R / PF 2.69; 30: +0.668 / 2.20; 25: +0.640 / 2.12 | **KEEP 35** |
| EMA-pullback trend continuation is a separate edge | 20 pairs: 551 trades, **−0.056 R**, PF 0.92; 5,000 bars −0.191 R, both halves negative | **REJECT** |
| H4 range reversion / H5 vol expansion | Independent 8p3k: H4 Gate +0.005R, Binance −0.117R; H5 Gate +0.0003R, Binance −0.146R; portfolios negative | **REJECT** |
| Gold/oil Donchian-20 breakout with TP 6 | Gate + Binance actual XAU/CL: XAU +10.1/+8.8R, CL +5.0/+4.0R; small samples | **PAPER_ONLY** |

## 3. Why the S&D failure is structural, not a parameter choice
At a 30.5 % win rate and 1.53:1 average R:R, the break-even win rate is
≈ 39.5 %. No stop/target geometry tested closes a 9-point gap without also
cutting the winners that pay for it. The ADX-filtered variants that reached
positive expectancy did so on one phase and reversed out of sample.

## 4. Reference sources
- Bailey, Borwein, López de Prado, Zhu, *The Probability of Backtest
  Overfitting*: https://escholarship.org/uc/item/4w1110bb
- Bailey & López de Prado, *The Deflated Sharpe Ratio*:
  https://doi.org/10.2139/ssrn.2460551
- Binance USD-M Futures API:
  https://developers.binance.com/docs/derivatives/usds-margined-futures
- Gate.io futures API: https://www.gate.io/docs/developers/futures/ws/en/
- Moskowitz, Ooi, Pedersen, *Time Series Momentum* (2012).
- Hurst, Ooi, Pedersen, *A Century of Evidence on Trend-Following* (2017).
- Wilder, *New Concepts in Technical Trading Systems* (ADX/ATR, 1978).

## 5. Uncertainty
- Datasets: 3,000 bars ≈ 3.5 months; 5,000 bars ≈ 7 months; Binance 12,000
  bars ≈ 16 months. V1/V2, Unified, trend, momentum and H4/H5 are rejected.
  Adaptive's earlier holdout survived, but extended Binance breaks the
  drawdown limit; 0 forward entries is not enough to certify it for real money.
- Funding is now charged, but borrow/liquidation/partial-fill paths are not
  fully modelled in the replay.
- The forward book has no completed trades. Replay is not a forward record.
- Holdout is the oldest window, not a recent regime; there is no second
  independent recent holdout.
