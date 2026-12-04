# BACKTEST RESULTS — reproducible, actual strategy code

All results are **in R** (R = |entry − original stop| × size), after
**0.07 % per side** (0.05 % taker + 0.02 % slippage). Nothing was fitted on
the final holdout; the rules are the shipped rules.

Reproduce:
```
.venv/bin/python tools/strategy_replay.py --pairs 8 --bars 3000            # crypto
.venv/bin/python tools/gold_oil_lab.py --cached --sweep                   # gold/oil
```

## 1. Supply & Demand V1 — crypto, real Gate.io candles

- Engine: the real `SupplyDemand.check_entry()` on a rolling 250-bar window.
- Data: 8 liquid Gate USDT perps, 3,000 × 1h bars each.
- Window: **2026-08-14 → 2026-12-02**.
- Fill rule: shipped fill-or-cancel (only a close at/through the level enters,
  at that close; a bar that already ran the stop is skipped).
- Exit rule: stop first, then target, conservative.
- Costs: 0.07 %/side **plus Gate.io settled funding** (added after the first
  report; see `STRATEGY_ENGINEERING.md`).

| Metric | All | First half | Second half |
|---|---|---|---|
| Trades | 83 | 47 | 36 |
| Win rate | **30.1 %** | 29.8 % | 30.6 % |
| Expectancy | **−0.272 R** | −0.249 R | −0.303 R |
| Net | **−22.6 R** | −11.7 R | −10.9 R |
| Profit factor | **0.66** | 0.69 | 0.62 |
| Max DD | **−21.5 R** | −16.0 R | −11.3 R |

Average win **+1.754 R**, average loss **−1.146 R** (R:R 1.53). At that R:R the
break-even win rate is **≈ 39.5 %**; the strategy wins 30.1 %.

By pair:

| Pair | n | Win | Expectancy | Net |
|---|---|---|---|---|
| BTC | 9 | 33.3 % | −0.323 R | −2.9 R |
| ETH | 10 | 30.0 % | −0.223 R | −2.2 R |
| SOL | 13 | 38.5 % | −0.014 R | −0.2 R |
| XRP | 7 | 28.6 % | −0.346 R | −2.4 R |
| DOGE | 10 | 20.0 % | −0.560 R | −5.6 R |
| ADA | 12 | 50.0 % | +0.439 R | +5.3 R |
| BNB | 10 | 30.0 % | −0.366 R | −3.7 R |
| LTC | 12 | 8.3 % | −0.904 R | −10.9 R |

By regime (causal 200-EMA + 50-bar slope):
up −3.6 R (34.5 % win), down −10.2 R (30.3 %), flat −8.7 R (23.8 %).

**Conclusion:** negative in both halves, every regime, 7 of 8 pairs. The edge
is not there; the recent market did not create a one-off bad patch.

Full machine-readable output: `docs/recovery/backtest_crypto_8pairs.json`.
The funded 20-pair run and the 8-pair 5,000-bar extension are
`backtest_crypto_20pairs_funding.json` and
`backtest_crypto_8pairs_5000_funding.json`; the V1/V2 sweeps and Adaptive
frequency analysis are in `STRATEGY_ENGINEERING.md`.

## 2. Gold & Oil — 4h Donchian-20 breakout, SL 3 %

Rule exactly what `tools/gold_oil_lab.py` / `core/gold_oil.py` runs: long when
close > previous 20-bar high AND EMA50 > EMA200; short mirror; next 4h open;
stop 3 %; target as swept; stop wins when both print in one bar.

### Shipped target 6 % (2026-11-27 tuning)

| Instrument | Bars | Trades | Win | Expectancy | Net | PF | Max DD |
|---|---|---|---|---|---|---|---|
| XAU/USDT (Gate) | 1,943 | 19 | 52.6 % | +0.532 R | +10.1 R | 2.07 | −2.2 R |
| CL/USDT (Gate) | 1,308 | 21 | 42.9 % | +0.239 R | +5.0 R | 1.40 | −3.1 R |
| PAXG/USDT (Binance, 5.9 y) | 12,979 | 80 | 50.0 % | +0.453 R | +36.3 R | 1.87 | −5.7 R |

### Target sweep (same cached bars)

```
XAU:  TP2 +7.1R  TP4 +7.8R  TP6 +10.1R  TP8 +3.0R  TP10 +7.9R  TP12 +8.3R  TP15 +4.6R
CL :  TP2 -2.1R  TP4 +5.5R  TP6  +5.0R  TP8 +1.6R  TP10 +9.3R  TP12 +3.0R  TP15 +6.0R
PAXG: TP2 +18.9R TP4 +29.0R TP6 +36.3R  TP8 +28.2R TP10 +30.1R TP12 +29.7R TP15 +23.1R
```

TP 6 is the best total on gold and PAXG, second-best on oil, with a shallower
drawdown than 10–15 %. The sample is small on the new perps (19–21 trades).
Gold by year (PAXG): 2021 −5.2 R, 2022 +3.6 R, 2023 −3.0 R, 2024 +2.4 R,
2025 +17.8 R, 2026 +14.6 R — profitable in 4 of 6 years, but not every year.

Full sweep output: `docs/recovery/backtest_gold_oil_sweep.txt`.

## 3. Honest limitations
- No production trade exports → no before/after on the owner’s actual fills.
- Crypto history available on Gate starts in 2026 for these contracts; the
  crypto sample is ~4 months, not years.
- Funding is not modelled in the crypto replay; at 0.01 %/8 h it is small
  against a 3–5 % stop, but it is not zero and is a known conservative gap.
- Gold/oil uses spot PAXG for the long regime check, not the perp.
- These numbers are a **comparison of settings and a go/no-go screen**, not a
  forecast. No strategy here is validated for real money by this report.
