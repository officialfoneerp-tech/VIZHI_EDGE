# VIZHI MOMENTUM RESEARCH — M1 / M2 / M3

Date: 2026-12-04 · `tools/momentum_lab.py` · research only

## Rules (pre-registered, not tuned after results)
- Data: 8 cached Gate.io USDT perpetual 1h pairs, 5,000 bars.
- Costs: 0.07 % per side + actual Gate funding settlements.
- Signal at a CLOSED bar; entry at the NEXT bar open; fixed 24-bar hold.
- M1: long if close > EMA200 and 168-bar return > 0; short if below and < 0.
- M2: every 24 bars, long top 2 and short bottom 2 by 168-bar return.
- M3: M2 picks only when the instrument's own price/EMA and 168-bar momentum
  agree with the chosen direction.
- No parameter sweep; no short/long-only variants were adopted.

## Results
| Candidate | n | Expectancy | PF | First half | Second half | Doubled cost exp/PF |
|---|---:|---:|---:|---:|---:|---:|
| M1 | 32,742 | −0.0459R | 0.950 | +0.0207R | −0.1125R | −0.1813R / 0.817 |
| M2 | 796 | −0.0849R | 0.909 | +0.0216R | −0.1914R | −0.2139R / 0.785 |
| M3 | 499 | +0.0790R | 1.095 | +0.0985R | +0.0596R | −0.0455R / 0.950 |

## Decision
**M1 and M2 rejected outright.** M3 is positive and survives both halves, but
fails the pre-registered **PF >= 1.5** gate, has a weak edge, and loses money
after doubled transaction costs. It is **not registered, not routed, not
paper-tested and not live-approved**. The next momentum step is a bounded new
hypothesis, not a parameter sweep of these three.
