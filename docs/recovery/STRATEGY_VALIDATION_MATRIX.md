# STRATEGY VALIDATION MATRIX

All figures after 0.07 %/side and Gate.io funding. Full raw trades in
`backtest_crypto_20pairs_funding.json`, `backtest_crypto_8pairs_5000_funding.json`
and `backtest_8x9000_all.json`.

| Strategy | Trades 3k / 5k | Expectancy 3k | Expectancy 5k | PF 3k / 5k | Max DD 3k | Win 3k | 1st/2nd half 5k | Up / Down / Flat 5k | Forward | Decision |
|---|---:|---:|---:|---:|---:|---:|---|---|---|---|
| S&D V1 | 177 / 153 / 260 | −0.2119 R | −0.2110 R (5k); −0.1801 R (9k) | 0.727 / 0.733 / 0.765 | −42.9 R | 30.5 % | −0.211 / −0.211 | −0.224 / −0.122 / −0.347 | 0 trades | REJECT |
| S&D V2 | 59 / 46 / 112 | −0.1597 R | +0.0246 R (5k); −0.1810 R (9k) | 0.772 / 1.039 / 0.729 | −14.4 R | 37.3 % | −0.280 / +0.329 | −0.203 / +0.340 / −0.253 | 0 trades | REJECT |
| Adaptive | 68 / 49 / 86 | +1.0401 R | +0.9826 R (5k); +0.7182 R (9k) | 3.350 / 3.129 / 2.318 | −5.38 R | 58.8 % | +1.476 / +0.509 | +1.227 / +0.836 / +2.532 | 0 trades | PAPER_ONLY |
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

| Strategy | 1 | 2 | 3 | 4 | 5 | 6 | Holdout | Result |
|---|---|---|---|---|---|---|---|---|
| V1 | no | no | no | yes | no | no | +0.179 R (n=57), then −0.281 R | **FAIL** |
| V2 | no | no | no | yes | no | no | **−0.245 R** (n=36) | **FAIL** |
| Adaptive | yes | yes | yes | ok (86) | **yes** (+0.97R, p05 +0.49) | yes (35>30>25) | **+0.545 R** (n=20) | **PAPER_ONLY candidate** |
| Trend candidate | no | no | no | yes | no | yes | not run | **FAIL** |
| Gold/oil | yes | XAU/PAXG yes, CL no | n/a | **no** (19–21) | **yes** (paper lab) | **yes** (TP sweep) | old only | **PAPER_ONLY** |

Adaptive passes the pre-registered **research** screen (costs, funding,
doubled costs, block bootstrap, walk-forward, untouched holdout) but has **no
completed forward record**. It remains PAPER_TEST and cannot take real money.
No live promotion.


## V3 candidates (2026-12-04)
| Candidate | n | Net expectancy | PF | 1st / 2nd half | Doubled cost | Decision |
|---|---:|---:|---:|---|---:|---|
| Supply & Demand Unified | 45 | +0.0483 R | 1.078 | −0.0346 / +0.1276 | −0.0866 R / PF 0.877 | **REJECT** |
| Momentum M1 | 32,742 | −0.0459 R | 0.950 | +0.0207 / −0.1125 | −0.1813 R / PF 0.817 | **REJECT** |
| Momentum M2 | 796 | −0.0849 R | 0.909 | +0.0216 / −0.1914 | −0.2139 R / PF 0.785 | **REJECT** |
| Momentum M3 | 499 | +0.0790 R | 1.095 | +0.0985 / +0.0596 | −0.0455 R / PF 0.950 | **REJECT** (PF < 1.5, doubled cost) |

No V3 candidate was promoted, registered as a selectable strategy or routed.
Adaptive remains PAPER_TEST; nothing is live-approved.

## V3.1 candidates (2026-12-04, independent-venue screens)
| Candidate | Venue / window | n | Net expectancy | PF | Portfolio | Decision |
|---|---|---:|---:|---:|---|---|
| S&D confirmed rejection after tap | Binance 8×3k | 29 | −0.3551 R | 0.345 | −13.65 % / DD 15.16 % | **REJECT** |
| S&D confirmed rejection after tap | Gate 8×3k | 25 | −0.3166 R | 0.409 | −14.95 % / DD 14.95 % | **REJECT** |

Negative on both venues (consistently bad, not unstable). Detail:
`SD_REJECTION_RESEARCH.md`.

## Adaptive profile / walk-forward screen (2026-12-04)
Genuine instrument-split walk-forward: 12 Binance perps **outside** the design
universe, 4 contiguous non-overlapping windows, 250-bar warm-up only, complete
funding audits (`validation_ok=True`). `HOLDOUT_REPORT.md` §6.

| Profile | Fold 1 | Fold 2 | Fold 3 | Fold 4 | Worst DD | Gate |
|---|---:|---:|---:|---:|---:|---|
| `adaptive_baseline_v1` (2 % / 5) | −16.04 % | +17.24 % | +57.82 % | +77.77 % | 16.73 % | **FAIL** (fold 1) |
| `adaptive_conservative_v1` (0.5 % / 3) | −10.45 % | +2.53 % | +10.84 % | +12.08 % | **10.76 %** | **FAIL** (fold 1) |
| `production` (3 % / effective 3) | −15.18 % | +11.83 % | +66.60 % | +47.38 % | 16.61 % | **FAIL** (fold 1) |

Requirement is a positive result in every fold; no profile meets it. Adaptive
stays **PAPER_ONLY**, the conservative profile stays a paper candidate, and no
default changed.

## V3.2 research (2026-12-05)

| Candidate | Universe / window | n | Net expectancy | PF | Gate that fails | Decision |
|---|---|---:|---:|---:|---|---|
| H6 funding carry, 8h hold | Binance + Gate | thousands | ≈ −0.03 % / −0.09 % per trade | 0.76–1.03 | fees exceed one settlement | **REJECT** |
| H7 funding carry, 168h hold | Binance 20p × 12k | 769 | **−0.0729 R** | 0.912 | expectancy, PF, halves, doubled cost, unseen universe (−0.0877 R) | **REJECT** |
| H8 progressive de-risk | 4 unseen-pair folds | 137 | see below | — | fold improvement 1/4 in every profile | **REJECT** (sizing, not edge) |
| Gold/Oil extended | Gate + Binance XAU/CL + PAXG | 9–23 each | +0.378 to +1.026 R | 1.57–2.88 | **sample size only**; doubled cost passes | **PAPER_ONLY** |

H8 detail: de-risking improves fold 1 in all three profiles (−16.04→−15.11,
−10.93→−9.91, −15.18→−13.74 %) and lowers worst drawdown, but mean return falls
for baseline (34.20→30.79 %) and production (27.66→19.41 %). It converts tail
loss into larger foregone gains; the conservative book is the only one net
positive (+3.63→+3.88 %). `DRAWDOWN_CONTROL_RESEARCH.md`.

## Adaptive edge concentration (2026-12-05, descriptive)

Read from the committed per-pair results; no new run, no re-tuning.

| Window | Total | Positive pairs | Top-2 share | Removing top 2 leaves |
|---|---:|---:|---:|---:|
| Binance 8p × 12k | +25.78 R | 5/8 | **99.8 %** | **+0.04 R** |
| Binance 8p × 3k | +14.10 R | 5/8 | 102.7 % | negative |
| Gate 8p × 3k | +25.26 R | 7/8 | 80.9 % | +4.7 R |

BNB is the top contributor in all three windows; BTC is negative in all three.
The headline positive is therefore pair-concentrated, not market-wide.
`ADAPTIVE_STABILITY_RESEARCH.md`. Verdict unchanged: **PAPER_ONLY**.
