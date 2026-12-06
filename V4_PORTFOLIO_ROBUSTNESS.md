# V4 portfolio robustness — Monte Carlo and statistical validation

> **Partially superseded (2026-12-06, V5).** Defect D1 (starting equity was
> missing from every drawdown path) and D5 (the Gold/Oil file contains 21
> non-executable PAXG spot shorts and 26 trades with incomplete funding)
> change the numbers below. The Gold/Oil section is **withdrawn**; the
> corrected 67-trade book and the execution-aware mark-to-market results are
> in `OVERNIGHT_RESEARCH_V5.md` and `RESEARCH_DEFECT_LEDGER.md`. Treat this
> document as the historical record of the 11dc2a3 session.

Date: 2026-12-06 · branch `research/external-tech` · base `11dc2a3`
Datasets are the **corrected V4 evidence** from `research/strategy-v4`
(worktree `~/edge-research-v4`), read-only. No strategy, service, config or
production system was touched; no order was placed.

## 1. Books

| Book | Source file | n | Window | Pairs | Expectancy | Win | PF | Max DD (R) |
|---|---|---:|---|---:|---:|---:|---:|---:|
| Adaptive (next-open fills) | `binance_adaptive_nextopen.json` | 318 | 2022-10-13 → 2026-11-21 | 8 | +0.0731 R | 30.5 % | 1.100 | 58.7 |
| H8 crypto trend (base, corrected) | `crypto_trend_policies_fixed_v4.json` | 1 384 | 2022-10-29 → 2026-12-03 | 8 | +0.0857 R | 26.0 % | 1.111 | 67.2 |
| C2 trend-pullback, development | `regime_dev_v4.json` | 833 | 2022-10-30 → 2024-12-24 | 8 | +0.0616 R | 35.7 % | 1.099 | 34.1 |
| C2 trend-pullback, unseen | `regime_unseen_v4.json` | 908 | 2020-02-21 → 2022-09-22 | 9 | +0.1455 R | 39.1 % | 1.245 | 43.8 |
| Gold & Oil | `gold_oil_v4.json` | 114 | 2021-02-16 → 2026-12-04 | 5 | +0.5479 R | 36.0 % | 1.838 | 9.6 |

These reproduce the V4 ledger's corrected numbers (H8 PF 1.111, C2 unseen PF
1.245, C2 dev PF 1.099), so the tooling is reading the same books the research
branch qualified.

## 2. Concurrency — why trade-level resampling is not enough

| Book | Peak simultaneous | Trades overlapping another | Mean hold |
|---|---:|---:|---:|
| H8 | 8 | 90 % | 2.8 d |
| C2 unseen | 9 | 86 % | 2.7 d |
| C2 dev | 8 | 88 % | 2.6 d |
| Adaptive | 6 | 51 % | 0.8 d |
| Gold & Oil | 5 | 55 % | 20.6 d |

Most H8 and C2 trades are open at the same time as another trade, so their
realised losses arrive together. A bootstrap that resamples single trades
breaks that clustering.

## 3. Drawdown risk surface (portfolio bootstrap, 4 h buckets, 5 000 paths)

Blocks are resampled calendar buckets of realised R, so simultaneous exits stay
simultaneous. `P(DD>=10%)` is the probability of a 10 % peak-to-trough decline
at the stated risk per trade.

| Book | 0.05 % | 0.1 % | 0.25 % | 0.5 % | 1 % |
|---|---:|---:|---:|---:|---:|
| Adaptive | 0.000 | 0.006 | 0.499 | 0.963 | 1.000 |
| H8 | 0.012 | 0.313 | 0.994 | 1.000 | 1.000 |
| C2 dev | 0.000 | 0.041 | 0.700 | 0.997 | 1.000 |
| C2 unseen | 0.000 | 0.007 | 0.505 | 0.990 | 1.000 |
| Gold & Oil | 0.000 | 0.000 | 0.002 | 0.132 | 0.772 |

Highest tested risk with `P(DD>=10%) <= 5 %`:

| Book | Safe risk (tested grid) |
|---|---:|
| Adaptive | 0.10 % |
| H8 | 0.05 % |
| C2 dev / unseen | 0.10 % |
| Gold & Oil | 0.25 % |

H8 is the clearest structural problem: at 0.1 % per trade it already has a 31 %
chance of a 10 % drawdown, despite +0.0857 R expectancy. That independently
supports its NOT QUALIFIED verdict and shows a "PF just above 1" book cannot be
sized safely.

## 4. Portfolio vs trade-level bootstrap (the measured correction)

Same book, same risk, same seed family; trade-level = the original
`mc_robustness` path that ignores concurrency.

| Book | Risk | P(DD≥10 %) portfolio | P(DD≥10 %) trade-level | DD p95 portfolio | DD p95 trade-level |
|---|---:|---:|---:|---:|---:|
| C2 unseen | 0.25 % | **0.505** | 0.351 | 0.175 | 0.155 |
| C2 dev | 0.25 % | **0.700** | 0.643 | 0.227 | 0.201 |
| H8 | 0.10 % | **0.313** | 0.242 | 0.156 | 0.139 |
| Gold & Oil | 0.50 % | **0.132** | 0.049 | 0.120 | 0.099 |
| Adaptive | 0.25 % | 0.499 | 0.441 | 0.184 | 0.179 |

The trade-level estimator understates the probability of a 10 % drawdown by
**3–15 percentage points** (up to 2.7× relative for Gold & Oil) on every book
with meaningful concurrency. All drawdown claims in future research must use
the portfolio bootstrap.

## 5. Combination (shared risk budget)

Only the overlapping window is used; correlation is of daily realised R.

| Pair | Correlation | Combined n | Combined expectancy | Combined PF |
|---|---:|---:|---:|---:|
| Adaptive + H8 (2022-10 → 2026-11) | 0.091 | 1 679 | +0.0898 R | 1.118 |
| C2 dev + H8 (2022-10 → 2024-12) | 0.209 | 1 530 | +0.0726 R | 1.105 |

The low correlation is the genuine diversification input, but the measured
drawdown does **not** improve at a fixed per-book risk: adding the second book
also adds trade count and risk throughput (e.g. Adaptive+H8 at 0.05 % per book
has `P(DD≥10%) = 0.039` versus 0.006 for Adaptive alone and 0.012 for H8 alone
at the same per-trade risk). No capital-protection claim is made for combining
books; a proper comparison would normalise each book to the same standalone
drawdown probability first.

## 6. Edge-decay monitor (new method, benchmarked)

Existing rule (`core.market_intelligence.strategy_performance`) is a point
estimate: DEGRADED when realised expectancy ≤ 0 or < 50 % of baseline, minimum
20 trades, no false-alarm control. New tool `tools/edge_monitor.py` applies a
Wald SPRT (normal R, H0 baseline mean vs H1 mean 0, α = 0.05, β = 0.10), a
Bernoulli SPRT on win/loss, and a Page CUSUM calibrated by simulation to a
target in-control run length.

Out-of-sample test: fit the baseline on the development window, monitor the
later trades only.

| Book | Baseline (n, μ) | OOS n, expectancy | SPRT(R) | CUSUM | Shipped rule |
|---|---|---|---|---|---|
| H8 | 705, +0.0857 R | 679, +0.0858 R | no alert (correct) | false alarm at 487 | no alert (680) |
| C2 (dev → unseen) | 833, +0.0616 R | 908, +0.1455 R | INTACT at 341 | no alert | **false DEGRADED after 50** |
| Adaptive | 152, −0.0851 R | — | inapplicable | — | — |

Simulated error rates for the SPRT at these parameters: 0.1 % false alarms per
600 H0 trades, median 601 trades to detect a true decay to μ = 0 (i.e. it is
deliberately slow — a decay monitor should not fire on noise). CUSUM at the
calibrated threshold fires on 20 % of H0 streams within 600 trades and missed
the H8 false alarm's meaning, so it is the less reliable of the two.

**Verdict: ADOPTED as a paper-forward monitoring aid** (read-only; no strategy
change). The shipped rule's 50-trade false degradation on a *good* C2 stream is
a concrete defect in the existing monitoring logic, fixed here at the tooling
level. Adaptive's development window has negative expectancy, so a decay
monitor calibrated on it is meaningless — reported, not faked.

## 7. Meta-labeling (new method, rejected)

Linear logistic meta-model (numpy IRLS, L2) trained only on pre-trade features,
purged by time (train exits before split, test entries after), 70/30 split,
threshold fixed at 0.5 before fitting.

| Book | Train / test | OOS expectancy | Filtered@0.5 | Result |
|---|---|---:|---|---|
| H8 | 966 / 418 | +0.1300 R | 0 trades reach 0.5 | **REJECTED** |
| C2 | 1 214 / 523 | +0.0915 R | 27 trades, −0.3340 R (CI of difference −0.80…−0.04) | **REJECTED** |

A secondary top-30 % quantile (exploratory, not part of the pass rule) improved
C2 to +0.245 R but degraded H8 to −0.071 R, so it is not stable across books.
No meta-label filter is proposed. This is consistent with the earlier finding
that regime/RVOL/funding buckets do not survive FDR.

## 8. Research-engine defect fixed

`tools/stress_validation.py` crashed with `TypeError: 'NoneType' object is not
subscriptable` on any strategy with fewer than 10 trades (bootstrap returns
`None` below 2× block) and did not guard an empty stream. Both are normal
states for a new paper book. The tool now records `bootstrap_skipped` with the
reason, reports `skipped` for an empty stream, and exits 0. Regression tests:
`tests/test_v4_research_tools.py::test_stress_validation_small_stream_does_not_crash`
and `..._empty_stream_do_not_crash`.

## 9. Resource consumption

| Run | Paths | Wall time | Peak RSS |
|---|---:|---:|---:|
| Portfolio bootstrap, 4 h buckets, 5 000 paths | 5 000 | 27–30 s | 200 MB |
| Portfolio bootstrap, 24 h buckets, 5 000 paths | 5 000 | 3 s | 166 MB |
| Edge monitor (incl. calibration + simulations) | — | 2–4 s | 90 MB |
| Meta-label (fit + 50 permutations) | — | 1–2 s | 120 MB |

All tools are research-only, offline and unbounded by any service timer.

## 10. Reproduce

```bash
export VIZHI_V4_EVIDENCE=~/edge-research-v4/docs/research_v4/evidence
.venv/bin/python tools/portfolio_bootstrap.py --family h8 --bucket-hours 4 \
  --risk-grid 0.0005,0.001,0.0025,0.005,0.01 \
  --json research/external_tech/evidence/portfolio_h8.json
.venv/bin/python tools/portfolio_bootstrap.py --family combo --families adaptive,h8 \
  --bucket-hours 4 --json research/external_tech/evidence/portfolio_combo_adaptive_h8.json
.venv/bin/python tools/edge_monitor.py --family c2_unseen --baseline-family c2_dev
.venv/bin/python tools/meta_label.py --family c2
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_v4_research_tools.py -q
```

## 11. Not touched

* Frozen strategies, `config.yaml`, strategy registry, qualification gates.
* `vizhi-c2-paper.service`, `vizhi-staging-engine.service`,
  `vizhi-staging-web.service` (all still active), staging and production
  databases.
* The V4 worktree `research/strategy-v4` (read-only inputs).
* No real-money order, no live promotion, no forced trade.
