# STRATEGY VALIDATION MATRIX

All figures after 0.07 %/side and Gate.io funding. Full raw trades in
`backtest_crypto_20pairs_funding.json` and
`backtest_crypto_8pairs_5000_funding.json`.

| Strategy | Trades 3k / 5k | Expectancy 3k | Expectancy 5k | PF 3k / 5k | Max DD 3k | Win 3k | 1st/2nd half 5k | Up / Down / Flat 5k | Forward | Decision |
|---|---:|---:|---:|---:|---:|---:|---|---|---|---|
| S&D V1 | 177 / 153 | −0.2119 R | −0.2110 R | 0.727 / 0.733 | −42.9 R | 30.5 % | −0.211 / −0.211 | −0.224 / −0.122 / −0.347 | 0 trades | REJECT |
| S&D V2 | 59 / 46 | −0.1597 R | +0.0246 R | 0.772 / 1.039 | −14.4 R | 37.3 % | −0.280 / +0.329 | −0.203 / +0.340 / −0.253 | 0 trades | REJECT |
| Adaptive | 68 / 49 | +1.0401 R | +0.9826 R | 3.350 / 3.129 | −5.38 R | 58.8 % | +1.476 / +0.509 | +1.227 / +0.836 / +2.532 | 0 trades | PAPER_ONLY |
| Trend candidate | 551 / 416 | −0.0563 R | −0.1906 R | 0.921 / 0.754 | −70.5 R | 35.0 % | 3k −0.136 / +0.023; 5k −0.351 / −0.030 | not separately scored | not run | REJECT |
| Gold XAU | 19 | +0.532 R | — | 2.07 | −2.2 R | 52.6 % | single window | 4h breakout | not run | PAPER_ONLY |
| Oil CL | 21 | +0.239 R | — | 1.40 | −3.1 R | 42.9 % | single window | 4h breakout | not run | PAPER_ONLY |
| PAXG | 80 | +0.453 R | — | 1.87 | −5.7 R | 50.0 % | 6 calendar years | 4h breakout | not run | PAPER_ONLY |

## Acceptance screen (pre-registered)
A candidate must have:
1. positive net expectancy after fees **and** funding;
2. PF ≥ 1.5;
3. positive expectancy in both chronological halves;
4. enough trades (not a handful);
5. survive doubled costs;
6. not depend on one exact parameter value.

| Strategy | 1 | 2 | 3 | 4 | 5 | 6 | Result |
|---|---|---|---|---|---|---|---|
| V1 | no | no | no | yes | no | no | **FAIL** |
| V2 | no | no | no | yes | no | no | **FAIL** |
| Adaptive | yes | yes | yes | ok (68/49) | **not yet run** | yes (35>30>25) | **PARTIAL** |
| Trend candidate | no | no | no | yes | no | yes | **FAIL** |
| Gold/oil | yes | XAU/PAXG yes, CL no | n/a | **no** (19–21) | **not yet run** | **not yet run** | **PAPER_ONLY** |

Adaptive is not "validated" yet: doubled-cost and block-bootstrap tests remain,
and the forward record is empty. No live promotion.
