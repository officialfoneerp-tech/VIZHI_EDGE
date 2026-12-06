# Overnight research V5 — reliability, validation and execution-aware risk

Session 2026-12-06 19:00 → 2026-12-07 · branch `research/external-tech`
Base commit `0e4ad94` · all datasets read-only from
`~/edge-research-v4/docs/research_v4/evidence` and the `/tmp/ve-v4` candle cache.

**Safety:** no production change, no service restart, no strategy edit, no
order, no database write. Services were only queried read-only (Phase 6).

---

## 0. What changed, in one table

| Area | Before (0e4ad94) | After (this session) | Evidence |
|---|---|---|---|
| Drawdown definition | peak started at first post-trade equity | starting equity is part of every path (D1) | `RESEARCH_DEFECT_LEDGER.md` |
| Realised ordering | entry order in curves and monitors | exit order everywhere (D2) | tests + evidence |
| Gold/Oil book | 114 trades incl. 21 spot shorts + 26 incomplete funding | 67 executable, fully funded trades (D5) | `portfolio_gold_oil.json` |
| Portfolio risk | resampled realised R only, no unrealised P&L | mark-to-market engine with concurrency, margin, fees, funding, gaps, liquidation (D7) | `mtm_*.json` |
| Regime risk | stationary bootstrap only | validated 2-state HMM regime bootstrap (no new dependency); **not accepted as superior** after the out-of-sample check | `regime_mc_*.json` |
| Decay monitoring | point rule + SPRT/CUSUM, censored delay | matched false-alarm calibration, detection probability, plus Bayesian monitor (D4) | `edge_monitor_*.json` |
| Meta-label POC | test-median imputation leak (latent) | train-median imputation (D3); still rejected | `meta_label_*.json` |
| MTM runtime | 39 s per book | 2.5 s per book, identical results (D9) | `/usr/bin/time -v` |
| Tests | 11 research-tool tests | 19 (+MTM, +HMM recovery, +settlements, +gold validity, +regime OOS) | pytest |

---

## 1. Phase 1 — independent audit

Full defect list, reproduction and fix: **`RESEARCH_DEFECT_LEDGER.md`**
(D1–D10). The audit was line-by-line over
`mc_robustness.py`, `portfolio_bootstrap.py`, `portfolio_mtm.py`,
`edge_monitor.py`, `meta_label.py`, `regime_mc.py`, `stress_validation.py` and
`trade_conditioning.py`.

The defect that changes a conclusion: **Gold/Oil.** The V4 file contains
PAXG **spot** trades with `side=-1`, which cannot be executed (no borrow on a
spot pair), and 26 futures trades with `funding_complete=false`, whose cost is
understated. Removing both:

| Gold/Oil | Before (114) | After (67) |
|---|---:|---:|
| Expectancy | +0.5479 R | **+0.6565 R** |
| PF | 1.838 | **2.038** |
| Win rate | 36.0 % | 38.8 % |
| Max DD (R) | 9.6 | 5.5 |
| P(DD≥10 %) at 0.5 % risk | 0.132 | **0.003** |

The corrected book is *better per trade* and *far safer*, but it is also
smaller (67 trades, 3 pairs, 2021-02 → 2026-12). It stays **PAPER_ONLY /
insufficient sample**; nothing is promoted.

Two audit items were confirmed as **not** defects after checking: H8's derived
exit (`entry + bars×4h`) equals the recorded exit on all 1 384 matched rows,
and the SPRT's low power at 600 trades is a property of the sample size, not a
coding error — it is now reported explicitly instead of being hidden by a
censored "median delay".

---

## 2. Phase 2 — mark-to-market portfolio engine

`tools/portfolio_mtm.py` replays the actual lifecycles against the V4 candles
(binance 1 h; gold/oil 4 h). For each bar it: closes due positions at the
recorded fill, marks every open position to the bar close, checks that a new
position's initial margin fits the remaining capacity, then admits it at a
risk fraction of **current equity**. Fees/slippage are charged half at entry
and half at exit; funding accrues on the 00/08/16 UTC settlement grid; a book
whose equity reaches zero liquidates. Realised P&L reconciles to the dataset R
(reconciliation field: 0.0 on synthetic books, < 1e-15 on the real books, the
residual being funding timing only).

### 2.1 Historical MTM path vs the bootstrap (risk-per-trade mode)

| Book | n | Risk | MTM DD | Realised-only DD | Bootstrap DD95 | Historical pct in bootstrap | MTM / realised |
|---|---:|---:|---:|---:|---:|---:|---:|
| Adaptive | 318 | 0.10 % | 6.0 % | 5.8 % | 7.7 % | 0.83 | 1.03 |
| Adaptive | 318 | 0.25 % | 14.5 % | 14.0 % | 18.3 % | 0.83 | 1.03 |
| H8 | 1 384 | 0.10 % | 6.8 % | 6.4 % | 15.7 % | 0.27 | 1.06 |
| H8 | 1 384 | 0.25 % | 16.2 % | 15.3 % | 35.1 % | 0.26 | 1.06 |
| C2 dev | 833 | 0.10 % | 4.0 % | 3.5 % | 9.6 % | 0.27 | 1.14 |
| C2 dev | 833 | 0.25 % | 9.7 % | 8.6 % | 22.7 % | 0.27 | 1.12 |
| Gold/Oil | 67 | 0.10 % | 0.8 % | 0.6 % | 1.4 % | 0.51 | 1.41 |
| Gold/Oil | 67 | 0.25 % | 1.9 % | 1.4 % | 3.5 % | 0.51 | 1.40 |

Findings:

1. **Unrealised P&L matters**, most for books with long holds: MTM drawdown is
   3 % (Adaptive) to 41 % (Gold/Oil) larger than the realised-only curve.
2. **The bootstrap is not optimistic for these books.** The single historical
   MTM drawdown sits at the 26th–83rd percentile of the bootstrap distribution
   (0.5 would be perfectly typical). H8/C2 at ~0.27 means the bootstrap's 95th
   percentile is roughly 2× the path that actually happened — a conservative
   risk statement, not an understatement.
3. **Gap losses are common**: 433/1 384 H8 trades (31 %), 184/833 C2 (22 %),
   74/318 Adaptive (23 %) closed worse than −1 R gross. Stops are not
   guaranteed fills; the R-stream already carries this cost.

### 2.2 Capital allocation (shared risk budget)

H8 at 0.25 % per trade with a **1 % aggregate open-risk budget** skips 153 of
1 384 entries (11 %) and reduces historical MTM drawdown from 16.2 % to
11.7 %; final equity 1.371 vs 1.289 unconstrained. The admitted subset
happened to contain fewer losers, so the return difference is **not**
evidence of a better rule. The measurable effect is the drawdown control; the
experiment is recorded as **INCONCLUSIVE for return, effective for risk
capping** and would need a walk-forward test before any use.

### 2.3 Window stability (MTM, 0.10 % risk)

Split at 2024-01-01 by exit date:

| Book | First half n / final / MTM DD | Second half n / final / MTM DD |
|---|---|---|
| H8 | 351 / 1.017 / 4.6 % | 1 033 / 1.099 / 6.8 % |
| Adaptive | 72 / **0.983** / 3.0 % | 246 / 1.040 / 4.9 % |
| C2 dev | 439 / 1.009 / 4.0 % | 394 / 1.041 / 3.8 % |

H8 and C2 are positive in both halves with a stable drawdown. **Adaptive's
first half is negative** (0.983) and the 2022-2023 sample is small (72 trades);
its positive full-window result depends on the second half. This is consistent
with the earlier per-pair concentration finding and reinforces PAPER_ONLY; no
new claim is made from these sub-windows beyond window sensitivity.

### 2.4 Validation and limitations

* Reconciliation: final MTM equity equals `prod(1+f·r)` for the identical
  trade set (synthetic test, exact; real books, ≤1e-12 excluding funding
  timing).
* MTM needs a 1 h cache; **C2 unseen (2020-2022) has none** for its 9 alt
  pairs, so it is bootstrap-only.
* Costs are exact in total (they reconcile to `r`) but their **timing inside a
  trade** is modelled (half/half fees, 8 h funding grid).
* Liquidation is account-level (equity ≤ 0); per-position isolated-margin
  liquidation is not modelled because leverage/margin mode are not in the
  datasets.
* One historical path is used for calibration; probabilities come from the
  resampling distributions.

---

## 3. Phase 3 — external technology discovery

Candidates evaluated with source/licence metadata downloaded (not installed):

| Candidate | Version | Licence | Dependency cost | Decision |
|---|---|---|---|---|
| `hmmlearn` (Gaussian HMM) | 0.3.3 | BSD-3 | wheel 164 KB **+ scikit-learn + scipy** | **Rejected** — our 2-state Gaussian HMM is 100 lines, stdlib+numpy, and recovers a simulated truth to 94 % state accuracy |
| `statsmodels` (`MarkovRegression`) | 0.14.4 | BSD-3 | 10.3 MB wheel + scipy + patsy | **Rejected** — same reason; adds ~40 MB of dependencies to the VPS for one estimator |
| `arch` (bootstrap block length) | already used as a reference only | NCSA | — | Alternative-verified earlier; not a runtime dependency |
| `Riskfolio-Lib` / `PyPortfolioOpt` | — | BSD/MIT | scipy/cvxpy | **Not applicable** — books are single-strategy R streams, no cross-asset weights to optimise; would add a solver stack |

Implemented instead (published methods, no dependency):

* **Portfolio-scale mark-to-market simulation** (§2).
* **Regime-aware Monte Carlo**: 2-state Gaussian HMM (Baum-Welch /
  Viterbi), fitted to the daily R series, then resampled **within regime**
  with the fitted Markov chain preserving regime persistence.
* **Bayesian sequential monitor** (normal-normal posterior, P(decay) read
  directly), calibrated to a matched false-alarm rate.
* **Data-validity gate** (executability, funding completeness, duplicates,
  timestamps) applied before any statistic.

### 3.1 Regime-aware MC results

HMM validation (`evidence/regime_hmm_validation.json`): on a simulated
2-state series the fit recovers state accuracy 0.943, |Δμ| ≤ 0.011, relative
σ error ≤ 0.011. **PASS.**

| Book | Risk | Stationary DD95 | Regime DD95 | Ratio | Hist DD | Pct stationary | Pct regime |
|---|---:|---:|---:|---:|---:|---:|---:|
| H8 | 0.10 % | 0.159 | 0.106 | 0.67 | 0.064 | 0.20 | 0.58 |
| H8 | 0.25 % | 0.355 | 0.249 | 0.70 | 0.153 | 0.19 | 0.57 |
| Adaptive | 0.10 % | 0.077 | 0.077 | 1.01 | 0.057 | 0.80 | 0.81 |
| Adaptive | 0.25 % | 0.182 | 0.184 | 1.01 | 0.138 | 0.80 | 0.81 |
| C2 dev | 0.10 % | 0.095 | 0.089 | 0.94 | 0.035 | 0.16 | 0.23 |
| C2 dev | 0.25 % | 0.223 | 0.211 | 0.95 | 0.086 | 0.17 | 0.24 |
| Gold/Oil | 0.25 % | 0.035 | 0.038 | 1.07 | 0.014 | 0.19 | 0.14 |

**In-sample**, the regime model looks better calibrated on H8 (|pct−0.5|
0.31 → 0.08). That advantage does **not replicate out of sample**: fitting the
models on the first 70 % of days and scoring the realised last-30 % drawdown
gives

| Book | Risk | OOS percentile, stationary | OOS percentile, regime |
|---|---:|---:|---:|
| H8 | 0.10 % | 0.80 | **0.94** |
| Adaptive | 0.10 % | 0.35 | 0.33 |
| C2 dev | 0.10 % | 0.46 | 0.51 |
| Gold/Oil | 0.10 % | 0.97 | 0.97 |

For H8 the regime model **understates** the unseen tail (the realised drawdown
is larger than 94 % of its simulations), while the bootstrap is only mildly
conservative (0.80). Its lower in-sample DD95 is therefore a model artifact,
not evidence of lower risk.

**Decision: NOT ADOPTED.** The regime model is kept as a diagnostic
(`tools/regime_mc.py`) and its numbers are not used for sizing, promotion or
any risk decision. The bootstrap stays the only accepted risk estimate. This
is the same discipline applied to the crypto features and meta-labels: an
in-sample calibration gain that fails out of sample is rejected.

## 4. Phase 4 — signal quality

Re-tested the two candidates that remained open, with the same frozen books,
costs and execution assumptions:

* **Meta-label filter** (pre-registered in `CRYPTO_FEATURE_RESEARCH.md`
  Addendum 3) after the imputation-leak fix: **REJECTED again.** H8: 0 of 418
  OOS trades reach p ≥ 0.5. C2: 27 filtered trades at −0.334 R vs +0.0915 R
  unfiltered (95 % CI of the difference −0.80…−0.04, permutation p = 0.84).
  The exploratory top-30 % remains positive on C2 (+0.245 R) and negative on
  H8 (−0.071 R), i.e. not stable across books, and is not used.
* **Aggregate risk budget** (§2.2): risk reduction confirmed, return effect
  inconclusive. Not a signal change; it is a sizing experiment and stays out
  of the strategy registry.

Cause analysis from the new MTM data: the dominant loss source is **stop
gaps**, not entry quality — 22–31 % of trades exit beyond −1 R and the MTM
drawdown is only 3–14 % larger than the realised curve, so exits are not
being systematically delayed. Entry filters were already shown to add nothing
(H-F1–H-F6, trade conditioning, meta-labels); no new filter is proposed
without a new economic mechanism.

---

## 5. Phase 5 — validation and anti-overfitting

* Chronological splits only; the meta-label trainer uses trades whose **exit**
  precedes the split and a test set whose entries follow it.
* Multiple-testing: the number of monitored hypotheses in V5 is 2
  (meta-label, aggregate risk budget); both are reported with their CIs /
  simulations. No result is called significant on a p-value alone.
* Deflated Sharpe is unchanged from the previous session's tool and was not
  re-used here because no new strategy was proposed.
* Regime model has an explicit 70/30 parameter-stability check in every JSON.
* Rejections that depend on small samples are labelled: Gold/Oil (67), and the
  H8/C2 MTM results are cross-checked against the bootstrap rather than
  trusted alone.
* Adverse conditions: doubled costs were already tested on these books in V4;
  V5 adds the MTM **gap** count as the execution-stress measure.

---

## 6. Phase 6 — system health (read-only)

`evidence/system_health_v5.json`.

| Check | Result |
|---|---|
| `vizhi-c2-paper.service` | active, PID 305954, 81 cycles, last cycle 10.5 s, heartbeat 19:17:32Z (< 1 min), status ok, error null |
| C2 paper book | equity 999.81, 3 open positions, 0 closed, `funding_unresolved=0`, max DD 1.92 % |
| `vizhi-staging-engine.service` | active, heartbeat 19:18:20Z (< 1 min), 500 eligible pairs / 547 scanned, dry-run True, 0 trades in DB |
| `vizhi-staging-web.service` | active |
| Customers | 3 users, 5 subscriptions, 0 payment entitlements, 0 trades |
| Entry diagnostics | `account_cannot_enter` (2 adaptive, 2 S&D, 1 gold/oil) — reasons recorded, no silent rejection |

**Confirmed runtime defect (not fixed by rule):** the staging gold/oil scan
requests `CL/USDT` on binance every cycle; binance has no CL market. The log
holds 1 173 such failures since 09:21 UTC (~2 per 60 s cycle), each wasting two
OHLCV calls. Reproduction:
`grep -c "CL/USDT: BadSymbol" /home/ubuntu/edge-staging/logs/bot.log`.
The fix is a config/universe change to a running service, which this session is
forbidden to make; it is logged for the owner.

No service was restarted, modified or starved: our heaviest job used 192 MB
peak against 12 GB, and staging stayed at 14.5 % CPU / 347 MB.

---

## 7. Phase 7 — optimisation

| Workload | Before | After | Change |
|---|---:|---:|---:|
| MTM replay, H8 1 384 trades × 35 941 bars | 39.0 s | **2.5 s** | 15.6×, identical outputs |
| MTM peak RSS | 96 MB | 96 MB | — |
| Regime MC (1 500 days, 3 000 paths, 2 risks) | — | 5.3 s | 120 MB |
| Portfolio bootstrap (5 000 paths, 4 h, 5 risks) | 27–30 s | 27–30 s | unchanged; index generation dominates |
| Full V5 test file | 11 tests | 18 tests, 6.5 s | +7 tests |

The MTM speed-up comes from precomputing per-pair price vectors and event
indices once per run instead of 36 k pandas scalar lookups. Correctness gate:
the optimised engine reproduces the pre-optimisation final equity, drawdown,
gap count and admitted count exactly.

---

## 8. Phase 8 — final acceptance

* `PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_v4_research_tools.py -q`
  → **19 passed**.
* Full applicable suite (research + replay integrity + portfolio sim + crypto
  features + trial stats + funding) → see `FINAL_INDEPENDENT_AUDIT.md`.
* Independent re-read of every new function and every new assertion is in the
  same document; no test asserts a tautology (each one was checked against the
  implementation and, where a pre-fix version exists, fails on that version).
* Every recomputed number in this report is loaded from the JSON in
  `research/external_tech/evidence/`; no number is typed from memory.

### Rejected / not adopted

* Meta-label filters (both books).
* Per-position isolated-margin liquidation (not data-supported).
* `hmmlearn` / `statsmodels` / portfolio-optimiser dependencies.
* Any use of the regime model or MTM sizing as a trading rule.

### Residual limitations

1. C2 unseen is bootstrap-only (no 1 h cache for 2020-2022 alts).
2. Gold/Oil corrected evidence is 67 trades — still too few for promotion.
3. MTM cost timing within a trade is modelled, not observed.
4. The regime model is 2-state and fitted in-sample; its lower H8 tail is a
   model artifact that fails the out-of-sample check. It is a diagnostic only.
   On homoscedastic i.i.d. input the 2-state split is unidentifiable, which is
   a known limitation of the method, not of the code.
5. The staging CL/USDT defect needs an owner decision outside this scope.

### Next actions (ordered)

1. Have the owner remove `CL/USDT` from the staging gold/oil universe (or map
   it to the gate venue that does list it), then verify the error count stops
   growing — the only confirmed live defect.
2. Extend the 1 h cache to the 2020-2022 alt pairs so C2 unseen can be
   MTM-validated, closing the last gap in the risk evidence.
3. Before any sizing change, walk-forward the aggregate-risk-budget rule on
   unseen folds; the current result is a drawdown control only.
