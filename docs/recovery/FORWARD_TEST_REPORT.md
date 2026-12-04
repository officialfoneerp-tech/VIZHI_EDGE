# PERSISTENT PAPER FORWARD TEST

Date: 2026-12-04 · `tools/paper_forward.py` · no private client, no orders

## 1. Setup
- Book: throwaway SQLite `/tmp/ve-forward/forward.db`, separate strategy scope.
- Feeds: real public Binance USDT-M / Gate.io candles, 8 pairs, 1h cycle.
- Strategies: **S&D V1** and **Adaptive** (added 2026-12-04).
- Engine functions: real `manage_paper` + `run_paper`; `is_paper=True`.
- Persists across restarts; duplicate/stale signals skipped by the strategy's
  `_last_bar` and cooldowns.

## 2. Actual elapsed
- Latest checkpoint: **118 cycles**, elapsed 7,221 s (~2 h 0 m), scan 1.34 s.
- Open positions: **0**. Equity: **100.0** (S&D) and **100.0** (Adaptive).
- Opened: **0**. Closed: **0**.
- Adaptive is currently filtered by BTC 4h ADX **32.9 < 35**.
- The process is alive; the last cycle timestamp is in `status.json`.

## 3. What this does not prove
- Two hours and zero trades is **not** a forward record. It cannot validate
  expectancy, drawdown or PF.
- No funding was charged because no position was held.
- No real fills, partial fills, outages or latency were exercised.
- The replay figures in `STRATEGY_MATRIX.md` are historical simulation, **not**
  forward returns.

## 4. Verdict
**Forward infrastructure: PASS** (starts, persists, cycles, records state).
**Forward performance evidence: NONE YET.** Keep Adaptive paper-only. Do not
promote from this run.
