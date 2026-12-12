# V16.3 — Strategy Evidence (Paper Trading)

**Snapshot:** 2026-12-12T13:58:50Z (engine heartbeat; marks fetched 13:56–13:58Z)
**Environment:** staging, paper only, simulated capital, real public market data.
**Strategies:** unchanged (`adaptive`, `gold_oil`, C2 frozen `trend_pullback`).
**No trade was forced.** Raw: `research/external_tech/evidence/v16_3/strategy_evidence.json`.

---

## 1. Books

| Book | Closed | W/L | Win rate | Realised | Fees | Funding | Equity (realised) | Unrealised | Equity (MTM) | Max DD |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 / adaptive | 6 | 3 / 3 | 50.0 % | +4.389099153 | 0.2621887822 | +0.0909309718 | 104.4800301248 | 0 | 104.4800301248 | 2.082 % |
| 2 / gold_oil | 0 | 0 / 0 | — | 0 | 0 | +0.0010071834 | 100.0010071834 | −0.2529296181 | 99.7480775653 | 0 % |
| 3 / gold_oil | 0 | 0 / 0 | — | 0 | 0 | +0.0010071834 | 100.0010071834 | −0.2529296181 | 99.7480775653 | 0 % |
| C2 / trend_pullback | 5 | 4 / 1 | 80.0 % | +9.9911 | 0.4123 | −0.0348 | 1013.6787 (equity) | +2.1675756876 | 1013.6787 | 2.2397 % |

Adaptive closed trades: AVAX, WIF, BAS (take profit); 币安人生, TUT, ZK (stop
loss). Gold/oil holds one XAU short per customer (entry 3703.27, mark 3731.16).
C2 closed ETH (stop), SOL, DOGE, ADA, BNB (time); open BTC, BNB, DOGE, XRP.

Drawdown is the realised-equity peak-to-trough (funding included in equity
but not in the realised curve); C2 uses its own persisted `max_dd_pct`.

---

## 2. Signals generated and rejected

| Window | Generated | Accepted | Rejected | Exact rejection reason |
|---|---|---|---|---|
| All time | 14 | 8 | 6 | `SAME_SIDE_CAP (2)` × 6 (adaptive) |
| Last 24 h | 0 | 0 | 0 | — |
| V16.3 window (since 13:54:53Z) | 0 | 0 | 0 | — |

Per book, all time: adaptive 12 generated (6 accepted, 6 rejected, all
`SAME_SIDE_CAP (2)`); gold/oil books 2 and 3 one accepted signal each (XAU
short, 2026-12-10 20:00Z).

The last signal was on 2026-12-10; no signal has reached the entry layer
since, so there are no new accept/reject events in the 24-hour or V16.3
windows. This is market pace, not a suppressed strategy.

---

## 3. Missed entry opportunities

| Category | Count | Meaning |
|---|---|---|
| Rejected signals | 6 | price setup existed; rejected by `SAME_SIDE_CAP (2)` (same-side position cap) |
| `account_cannot_enter` (adaptive, user 1) | 12 | pre-signal account/entitlement refusal |
| `account_cannot_enter` (user 2 supply_demand) | 2 | pre-signal account refusal |
| `account_cannot_enter` (user 3 gold_oil) | 1 | pre-signal account refusal |
| `pro_required` (user 4) | 1 | entitlement refusal |
| Adaptive `no_setup` | 500 (8 per baseline/conservative variant) | bars evaluated with no valid setup — not a missed trade |
| `bar_already_judged` | 2000 (96 per variant) | idempotent re-scan of the same bar |
| `shadow_signals` | 0 | no shadow-candidate rows recorded |

`SAME_SIDE_CAP (2)` is the only price-opportunity rejection reason in the
ledger; the account/entitlement counters are pre-signal and are shown
separately.

---

## 4. Market data freshness

| Item | Value |
|---|---|
| Last heartbeat / market update / cycle | 2026-12-12T13:58:50.724549Z |
| Heartbeat age at snapshot | 26.4 s |
| Pair universe | 500 eligible / 547 scanned (`pairs_meta`) |
| User heartbeats | users 1–3 current; user 4 stale since 2026-12-07 (disabled) |
| Monitor sample | 13:54:53Z, heartbeat age 67.1 s, funding observability failed on the deferred row; next sample 14:09:49Z green |

Marks used for unrealised P&L are public Binance USDⓈ-M tickers fetched at
13:56–13:58Z (XAU 3731.16, BTC 47815.0, BNB 450.45, DOGE 0.04777, XRP
0.7834); they are a snapshot, not a guaranteed executable price.

---

## 5. Notes and limitations

1. The V16.3 window is minutes old; this is a point-in-time strategy snapshot.
   The 24-hour report will add the windowed performance from DB timestamps.
2. Gold/oil unrealised P&L is one open XAU short per customer; no closed
   gold/oil trade exists yet, so no win rate is claimed.
3. Signal evidence is sparse by design: `signal_events` records signals that
   reached the entry layer. The `no_setup`/`bar_already_judged` counters
   explain the absence of signals without inventing trades.
4. C2 opened DOGE and XRP during the deployment because its frozen rule fired
   on live data; no parameter changed.
5. Paper only; no real-money order, no production deployment.
