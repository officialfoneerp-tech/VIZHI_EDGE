# VIZHI MOMENTUM RESEARCH — M1 / M2 / M3 / H4 / H5

Date: 2026-12-04 · `tools/momentum_lab.py` · research only

## Frozen rules
- Signal from a CLOSED bar; entry at the next bar open.
- Risk = ATR at the **signal close** × stop multiple. The future entry candle
  cannot size the position.
- Stops are real OHLC stops: gap fills at the open, intrabar away from the
  stop, stop before target on the same bar.
- Costs: 0.07 %/side plus actual funding settlements. Missing funding
  invalidates the result.
- No parameter sweep. Exits are strategy-specific and were fixed before the
  independent run:
  - M1 time-series: 1.5 ATR initial / 3.0 ATR Chandelier trail / 168-bar cap.
  - M2 cross-sectional: 2.0 ATR initial / 168-bar rebalance exit.
  - M3 rank + own trend: 2.0 ATR initial / 2.5 ATR trail / 168-bar cap.
  - H4 range reversion: 1.5 ATR initial / exit at EMA20 / 72-bar cap.
  - H5 volatility expansion: 1.5 ATR initial / 2.0 ATR trail / 120-bar cap.
- Portfolio ownership: shared equity, 5 slots, per-pair ownership, same-side
  cap, stop-risk, margin, exposure, daily-loss and peak-drawdown guards.
- Strict completeness: missing/gapped candles make `validation_ok=False`.

## Results
See `EXIT_RESEARCH.md` for the full independent-venue table. Summary:

| Candidate | Gate result |
|---|---|
| M1 time-series | Positive raw on Gate but portfolio −17.10 %; negative raw on Binance; REJECT |
| M2 cross-sectional | Portfolio −15.58 % Gate / +14.42 % Binance; unstable; REJECT |
| M3 rank + trend | Portfolio −3.91 % Gate / +7.37 % Binance; unstable; REJECT |
| H4 range reversion | Portfolio negative on both; raw sign flips; REJECT |
| H5 volatility expansion | Portfolio negative on both; REJECT |
| Always-long benchmark | Portfolio +14.19 % Gate / −18.97 % Binance; benchmark only |
| Adaptive frozen baseline | +67.05 % Gate / −14.57 % Binance; PAPER_ONLY |

## Decision
**All five candidates are rejected.** No candidate beat a simple benchmark
consistently across venues. Nothing is registered, routed, paper-promoted or
live-approved. The next momentum step must be a new economic hypothesis, not a
parameter sweep of these rules.
