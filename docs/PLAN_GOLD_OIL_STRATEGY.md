# Gold & Oil — Strategy Plan (SL 3% / TP 10%)

> Owner ask (2026-11-26): a bot for **Gold and Oil only**, with a good indicator,
> **stop loss 3%**, **profit target 10%**. Gate only. Crypto stays separate.
> Status: **plan + measured evidence**. No engine, no live change yet.

---

## 1. The first finding: 3% / 10% does not belong on 1h

Measured median ATR(14) on the actual Gate contracts:

| Instrument | 1h ATR | 4h ATR | 1d ATR | 3% stop is |
|---|---|---|---|---|
| Gold `XAU/USDT` | ~0.25% | **0.67%** | 1.89% | 4.5× 4h ATR |
| Oil `CL/USDT` | ~0.5% | **1.47%** | 3.98% | 2.0× 4h ATR |

On 1h a 3% stop is 10–12× ATR: the trade sits for days, the 10% target is
rare, and every entry family tested was flat-to-negative. On **4h** the stop
is 2–4.5× ATR, which is how a swing trade is normally sized. All results below
are 4h.

---

## 2. The rule (one page, no black box)

**Indicators** (all standard, no fitting):

- EMA 50 and EMA 200 on 4h → trend direction.
- Donchian channel 20 on 4h → breakout level (highest high / lowest low of the
  previous 20 closed bars). This is the Turtle system-1 breakout.
- ATR(14) is used only for research/diagnostics, not for the stop: the owner
  fixed 3%.

**Long** (mirror for short):

1. 4h bar **closes above** the previous 20-bar high.
2. `EMA50 > EMA200` (only trade with the trend).
3. Enter at the **next 4h bar open**.
4. Stop = entry − 3%. Target = entry + 10%.
5. One position per symbol; no averaging, no re-entry while open.
6. If a bar touches both stop and target, the **stop is assumed first**
   (conservative backtest).

**Short**: close below the previous 20-bar low, `EMA50 < EMA200`, stop +3%,
target −10%.

**Costs modelled**: 0.05% taker + 0.02% slippage per side (Gate fee verified).

---

## 3. Measured results (this rule, exactly)

`tools/gold_oil_lab.py` — reproducible, read-only, no orders.

| Data | Bars | Trades | Win rate | Expectancy | Total | Profit factor | Max DD |
|---|---|---|---|---|---|---|---|
| Gold `XAU` Gate perp (Jan–Nov 2026) | 1,898 | 9 | **44.4%** | +0.879R | **+7.9R** | 2.51 | −3.1R |
| Oil `CL` Gate perp (May–Nov 2026) | 1,263 | 15 | **40.0%** | +0.687R | **+10.3R** | 2.09 | −3.1R |
| Gold `PAXG` 5.9 years (regime check) | 12,934 | 54 | **37.0%** | +0.558R | **+30.1R** | 1.85 | −6.9R |

Gold by year (PAXG, 5.9y):

| Year | Trades | Win | Total |
|---|---|---|---|
| 2021 | 5 | 0% | −5.2R |
| 2022 | 9 | 33% | +3.6R |
| 2023 | 7 | 14% | −3.0R |
| 2024 | 6 | 33% | +2.4R |
| 2025 | 12 | 58% | +17.8R |
| 2026 | 15 | 47% | +14.6R |

Cross-market check (same rule, 4h, 2023–2026): BTC +18.5R (28.4% win, 116
trades), ETH +9.2R (25.5% win, 161 trades). The edge is real but thin on
crypto; gold/oil were the stronger trends in 2026.

**Break-even win rate at 3:1 reward is ~26.7% after costs.** Gold and oil sit
well above it; crypto sits just above it. That is why this is a
trend-following plan, not a high-win-rate scalping plan.

### Honest caveats

- Gate's gold perp only exists since **Jan 2026**, oil since **Apr 2026**.
  The 5.9-year PAXG series is the only multi-regime evidence.
- 2023 (chop) was a losing year. Trend systems lose in ranges; the 3% stop
  caps each loss at 1R, but a cluster of losses is normal.
- The edge is concentrated in 2025–2026 (strong gold trend). Do not assume the
  same win rate in a sideways year.
- Backtest ≠ forward. Paper first is mandatory.

---

## 4. What gets built (separate from crypto)

New engine `core/gold_oil.py`, new strategy name `gold_oil`. Crypto
`supply_demand` is not touched: routing is by pair.

```yaml
gold_oil:
  enabled: true
  pairs: [XAU/USDT, CL/USDT]     # Gate USDT perps only
  timeframe: 4h
  breakout_bars: 20
  trend_ema_fast: 50
  trend_ema_slow: 200
  sl_pct: 3.0
  tp_pct: 10.0
  risk_per_trade_percent: 1.0    # first month
  max_open_trades: 2             # gold + oil, one each
  paper_only: true               # flip only after the paper phase
```

Engine behaviour:

- Signals on the **closed** 4h bar, entry at the next open (no lookahead).
- Native 3% / 10% levels stored on the trade row; the existing stop/target
  management closes them.
- Reuses the existing order path (`GateioHandler` contract conversion,
  reduce-only exits, restart-safe management) — no new order code.
- Trades are tagged `strategy='gold_oil'` so paper/live stats stay separate.
- Dashboard: class badge **GOLD / OIL**, separate PnL row.

## 5. Rollout

| Phase | What | Gate |
|---|---|---|
| P1 | Engine + tests, `paper_only: true`, 1% risk | full suite green, no crypto change |
| P2 | Paper 4–6 weeks on the admin account | ≥ 10 closed trades, no missed stop, fill quality OK |
| P3 | Live, **one symbol first (Gold)**, 1% risk | paper expectancy > 0 after costs |
| P4 | Add Oil live | Gold live stable for 2 weeks |

Kill switches: `gold_oil.enabled: false` (no new entries, open trades still
managed) and `paper_only: true` (immediate return to paper).

## 6. Approval needed before coding

1. **4h timeframe** — the data says 3%/10% fits 4h, not 1h. OK?
2. **Paper 4–6 weeks first**, then live Gold, then Oil — OK?
3. **Risk 1% per trade** for the first month (not 2–3%) — OK?

Once approved: build → tests → deploy with the engine in paper mode → report.
