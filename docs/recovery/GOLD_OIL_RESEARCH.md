# GOLD & OIL — INDEPENDENT ACTUAL-INSTRUMENT RESEARCH

Date: 2026-12-04 · `tools/gold_oil_lab.py` · paper only

## 1. Instruments
Only actual traded derivatives are used for the live decision:

| Instrument | Venue | Contract | Window | Bars |
|---|---|---|---|---:|
| XAU/USDT:USDT | Gate.io | USDT-margined perpetual | 2026-01-14 → 2026-12-04 | 1,945 |
| XAU/USDT:USDT | Binance | USDT-margined perpetual | 2025-12-11 → 2026-12-04 | 2,149 |
| CL/USDT:USDT | Gate.io | USDT-margined perpetual | 2026-04-30 → 2026-12-04 | 1,310 |
| CL/USDT:USDT | Binance | USDT-margined perpetual | 2026-04-01 → 2026-12-04 | 1,483 |
| PAXG/USDT | Binance | spot gold token — supplementary only | 2025-03-27 → 2026-12-04 | 3,703 |

No spot/tokenized proxy is used to validate an oil contract, or one metal
contract to validate another.

## 2. Rules and execution
- 4h Donchian-20 breakout with EMA50/200 trend filter.
- Entry at the NEXT 4h open after a closed-bar signal.
- Stop 3 % / target 6 % (the shipped setting; TP 10 % was superseded).
- Gap through stop fills at the open; stop is tested before target.
- Fee 0.07 %/side (0.05 % taker + 0.02 % slippage).

## 3. Results
| Instrument | n | Win | Expectancy | Total R | PF | Max DD | Buy-hold |
|---|---:|---:|---:|---:|---:|---:|---:|
| Gate XAU | 19 | 52.6 % | +0.532 R | +10.1 R | 2.07 | −2.2 R | −20.9 % |
| Binance XAU | 26 | 46.2 % | +0.338 R | +8.8 R | 1.60 | −3.3 R | −13.2 % |
| Gate CL | 21 | 42.9 % | +0.239 R | +5.0 R | 1.40 | −3.1 R | −23.8 % |
| Binance CL | 22 | 40.9 % | +0.181 R | +4.0 R | 1.29 | −3.1 R | −16.5 % |
| PAXG (supplement) | 31 | 58.1 % | +0.695 R | +21.6 R | 2.58 | −2.2 R | +18.9 % |

Chronological halves (oldest first):
| Instrument | 1st n | 1st exp | 1st total | 2nd n | 2nd exp | 2nd total |
|---|---:|---:|---:|---:|---:|---:|
| Gate XAU | 9 | +0.953R | +8.58R | 10 | +0.153R | +1.53R |
| Gate CL | 10 | +0.153R | +1.53R | 11 | +0.317R | +3.49R |
| Binance XAU | 13 | +0.338R | +4.39R | 13 | +0.338R | +4.39R |
| Binance CL | 11 | +0.044R | +0.49R | 11 | +0.317R | +3.49R |
| PAXG (supplement) | 15 | +0.753R | +11.30R | 16 | +0.641R | +10.25R |

Both actual instruments are positive on **both independent venues**, and every
chronological half is positive. The Binance XAU halves happen to have the same
aggregate because the trade list is symmetric in size. This is still a small
sample, so it does not justify live promotion. That is stronger evidence than the previous
single-venue sample. It is still only 19–26 trades per instrument/window, not
a forward record, and the confidence interval on PF 1.29 is wide.

## 4. Decision
**PAPER_ONLY, `paper_only: true`, `live_enabled: false`.** Do not promote from
this replay. The next required evidence is a live-forward paper record of both
contracts across sessions and at least one rollover/volatility event.

Artifacts: `docs/recovery/gold_oil_independent.json`, instrument CSVs under
`/tmp/ve-replay/` (raw candles outside git).
