# VIZHI MOMENTUM RESEARCH — M1 / M2 / M3 / H4 / H5

Date: 2026-12-04 · `tools/momentum_lab.py` · research only

> **Superseded evidence note.** Earlier M1/M2/M3 numbers in this file came from
> a version that sized positions with ATR from the **future entry candle** and
> ignored shared-capital ownership. Those numbers are invalid. The corrected,
> independent-dataset run is `EXTENDED_RESEARCH.md`; this file records the
> frozen rules and the final disposition.

## Rules (pre-registered, not tuned after results)
- Signal at a CLOSED bar; entry at the NEXT bar open; fixed 24-bar hold.
- Position risk uses **ATR known at the signal close**, never the entry candle.
- Costs: 0.07 % per side plus actual funding settlements.
- M1: long if close > EMA200 and 168-bar return > 0; short if below and < 0.
- M2: every 24 bars, long top 2 and short bottom 2 by 168-bar return.
- M3: M2 picks only when the instrument's own price/EMA and 168-bar momentum
  agree with the chosen direction.
- H4: in a range (price within 1 ATR of EMA200), fade a >2 ATR stretch from
  EMA20; 24-bar hold.
- H5: after volatility contraction (ATR percentile <= 0.35), trade a 24-bar
  breakout; 24-bar hold.
- Raw signals are then filtered through shared equity, max open positions,
  per-pair ownership, stop-risk, margin, exposure and drawdown guards.
- No parameter sweep; no long-only/short-only variants were adopted.

## Results
See `EXTENDED_RESEARCH.md` for the full independent-venue table. Summary:

| Candidate | Gate outcome |
|---|---|
| M1 time-series | Negative raw on both venues; REJECTED |
| M2 cross-sectional | Negative raw on both venues; REJECTED |
| M3 rank + trend | Negative raw on both venues; REJECTED |
| H4 range reversion | Sign flips by venue and by raw/portfolio; REJECTED |
| H5 volatility expansion | Negative on both venues; REJECTED |

## Decision
**All five candidates are rejected.** None is registered, routed, paper
promoted or live-approved. The next momentum step must be a new economic
hypothesis with a new pre-registered trial — not a parameter sweep of these
rules.
