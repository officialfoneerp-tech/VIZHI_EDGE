# Plan — Gold, Oil, Stocks (new futures classes)

> Owner ask (2026-11-26): add **Gold** and **Oil**, and **stocks** from the exchange.
> Verified against the live exchanges on 2026-11-26 (ccxt, Gate.io + Binance).

---

## 1. What actually exists (verified, not assumed)

### Gate.io — USDT-margined perpetual swaps

| Class | Symbol | 24h quote volume | Taker | Max lev | 1h candles |
|---|---|---|---|---|---|
| Gold (spot) | `XAU/USDT` | **$293.5 M** | 0.05 % | 150× | ✅ |
| Gold (Tether) | `XAUT/USDT` | $25.7 M | 0.05 % | 150× | ✅ |
| Silver | `XAG/USDT` | — | 0.05 % | 150× | ✅ |
| Platinum | `XPT/USDT` | — | 0.05 % | 150× | ✅ |
| Palladium | `XPD/USDT` | — | 0.05 % | 150× | ✅ |
| **Oil (WTI)** | `CL/USDT` | $11.1 M | 0.05 % | 150× | ✅ |

### Gate.io — tokenized stock swaps (15)

| Symbol | 24h quote vol | | Symbol | 24h quote vol |
|---|---|---|---|---|
| `NVDA/USDT` | $133 M | | `TSLA/USDT` | $4.2 M |
| `QQQ/USDT` | $118 M | | `AAPL/USDT` | $3.6 M |
| `SPY/USDT` | $76.6 M | | `AMD`, `AMZN`, `BABA`, `COIN`, `GOOGL`, `INTC`, `META`, `MSFT`, `MSTR`, `NFLX` | varies |

### Binance

- Has `XAU`, `XAG`, `XPT` swaps.
- **No oil. No stocks.**
- → the full ask is a **Gate-only** feature.

### Market behaviour (measured)

- 200 × 1h candles on `AAPL`, `XAU`, `CL`: **0 gaps**, including the weekend 21–22 Nov → these swaps trade **24/7** like crypto, they do not follow NYSE hours.
- Funding currently `0.0`; next funding 16:00 UTC.
- Contract size 0.01–0.0001, min amount 1 contract, precision 1 → sizing must use `contractSize`.
- Fees are the same as crypto (0.05 % taker / 0.02 % maker), so the existing fee model (`TAKER_FEE`) is already correct.

---

## 2. Why this is not just "add 3 symbols to the list"

| Area | Today (crypto only) | Needed |
|---|---|---|
| **Universe** | `PairManager` ranks by 24h crypto volume, caps at 500 / 150 | an explicit include list + instrument class, so a stock is never dropped by a crypto-volume ranking |
| **Strategy** | S&D zones on 1h, 4h EMA50 trend | works unchanged — but stocks/indices are **highly correlated**, so the same-side cap must treat them as one cluster |
| **Risk** | 10× isolated, 30 % margin/trade, 10 % total stop risk | same, but per-class minimum notional and a stock-cluster cap |
| **Data** | 250 × 1h + 200 × 4h per pair | same; Gate serves it for all of the above |
| **Dashboard** | one pair list | class badge (Crypto / Commodity / Stock) + per-class PnL |
| **Alerts** | symbol only | symbol + class, so a stock fill is not read as a crypto fill |
| **Live gating** | `live_enabled_exchanges` | per-class switch: `live_enabled_classes: [commodity]` then `[commodity, stock]` |
| **Tests** | fake crypto markets | fake commodity/stock markets (contractSize ≠ 1, high price, 24/7) |

---

## 3. Phased plan

### P0 — Universe + data (no trading), ~1 day

1. `config.yaml`:
   ```yaml
   instruments:
     commodity: [XAU/USDT, CL/USDT]
     stock: [NVDA/USDT, SPY/USDT, QQQ/USDT]      # owner picks the rest
   pair_filter:
     include: []            # filled from instruments at load
   ```
2. `PairManager`: merge the ranked crypto universe with the include list; tag each pair with `class`.
3. `trading_pairs` discovery: never drop an included pair for low volume.
4. Dashboard `/admin/terminal` or a small `tools/pair_check.py` run: prove data + fees + min notional for each new symbol.
5. Tests: universe includes the class; a stock is not filtered by `min_rvol`.

**Deploy = no trading change** (include list empty in production until approved).

### P1 — Paper, 2 weeks

- Same S&D V1 rules, paper only, new classes enabled for **one** account (the admin).
- Track separately: fills, R, win rate, max adverse excursion, by class.
- Success = no safe-mode events, no missed stops, fill rate comparable to crypto, and R not clearly worse.

### P2 — Live, one class at a time

Order: **Gold → Oil → Stocks**.

- Gold first: deepest book ($293 M), closest behaviour to crypto.
- Oil second: thinner ($11 M), wider stops expected.
- Stocks last: correlation cluster + lowest liquidity on some tickers.
- Start at 1 % risk per trade and `max_open_trades: 1` for the new class, raise only on evidence.

### P3 — Options (separate, later)

Gate lists `XAUT` options (`XAUT/USDT:USDT-261127-3300-C` …). Different instrument model (expiry, Greeks, settlement) — **not** part of this plan. Needs its own spec.

---

## 4. Risks (honest)

| Risk | Effect | Mitigation |
|---|---|---|
| Synthetic exposure | The stock/commodity perp is Gate's product, not a real share or future | small size, Gate-only, monitor delisting notices |
| Correlation | NVDA/QQQ/SPY move together | treat all stocks as one cluster for the same-side cap |
| Weekend/holiday gaps in the underlying | real market closed while the perp trades → price can gap at Monday open | paper first; consider a Friday-reduce rule |
| Thin books (AAPL, TSLA) | slippage on stops | per-class max notional |
| Funding changes | stock perps can carry cost | track funding in the trade card |
| Regulatory | tokenized stocks are restricted in some jurisdictions | confirm before enabling live |
| Exchange risk | one venue holds all of it | existing margin caps still apply |

---

## 5. Open questions (owner)

1. Which stocks exactly? (all 15, or a short list: NVDA, SPY, QQQ, TSLA, AAPL?)
2. Gold as `XAU/USDT` (spot-priced) or `XAUT/USDT` (Tether gold)? Recommend `XAU`.
3. Oil: only WTI `CL` exists on Gate. Brent illa.
4. Per-class risk: same 2–3 % or lower (1 %) for the first month?
5. Do you want a Friday-flatten rule for stocks (avoid weekend gap), or trade 24/7 like crypto?

---

## 6. Definition of done (P0)

- [ ] `instruments` config parsed and validated (unknown symbol → refuse at startup, not silently)
- [ ] PairManager includes the class and tags it
- [ ] `pair_check` output for every new symbol: candles, fees, min notional, contract size
- [ ] Tests: universe, class tag, no-volume-drop, contract-size sizing
- [ ] Full suite green (except the 5 known nginx-sim failures)
- [ ] Deploy with the include list **empty** → `UNINTENDED CHANGES = 0`
