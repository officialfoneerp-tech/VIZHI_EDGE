# Monte Carlo engine — independent audit (2026-12-06)

Auditor: this session, on `tools/mc_robustness.py` (commit `e499b22`).
Method: adversarial edge-case probes, an independent re-reference against
`arch.bootstrap` 9.0.0 in a throwaway venv, algebraic checks of the equity
model, memory profiling, and regression tests. The audit did not trust the
author's own tests.

## Findings

| # | Finding | Severity | Status |
|---|---|---|---|
| A1 | `optimal_block_length` returned a **sub-observation block** (0.008) for near-constant input; `arch` returns 0.008 too, and NaN for exactly constant input | correctness (degenerate input) | **fixed** — clamped to `[1, b_max]`; deviation from `arch` documented below |
| A2 | `max_drawdown` returned **NaN** when a path's equity reached zero (running peak = 0, 0/0) | correctness | **fixed** — a zero/negative peak is reported as a full 1.0 drawdown |
| A3 | `prob_terminal_le_0` was `<= 1.0`, i.e. "not profitable", and read as ruin. At `risk_frac=0` it returned **1.0** | semantics | **fixed** — split into `prob_ruin` (`terminal <= 0`) and `prob_terminal_below_start` (`terminal < 1`) |
| A4 | `simulate` allocated the full `(runs × n)` index and return matrices twice (`sampled` built twice) — a 100 000 × 3 000 request would need ~4.8 GB | operational | **fixed** — paths are processed in fixed 2 M-element chunks, `sampled` built once; 20 000 × 3 000 peaks at 117 MB |
| A5 | `--scheme fixed5` was implemented as `stationary` with a hard-coded block and shared the label with a real scheme | clarity | **fixed** in output (labelled `fixed5`, block 5, stationary scheme); the baseline mapping is unchanged |
| A6 | `simulate` accepted 1-element / zero-run / negative-risk inputs silently | robustness | **fixed** — explicit `ValueError` |

No statistical bug was found in the estimator, the samplers or the compounding
maths. Parity with `arch` remains exact where `arch` is defined and
non-degenerate.

## Parity after the clamp

| Series | n | ours | arch | diff |
|---|---|---|---|---|
| supply_demand | 177 | 4.8278 | 4.8278 | 0.0 |
| adaptive | 68 | 3.5404 | 3.5404 | 0.0 |
| supply_demand_v2 | 59 | **1.0** | 0.4288 | deviation (arch < 1) |
| i.i.d. synthetic | 200 | 1.4135 | 1.4135 | 0.0 |
| AR(1) φ=0.6 synthetic | 300 | 13.0822 | 13.0822 | 0.0 |
| short synthetic | 12 | 2.2810 | 2.2810 | 0.0 |

`supply_demand_v2` (n = 59) is the one real stream where the estimator falls
below one observation. An average block shorter than a single trade has no
meaning, so the floor is deliberate; `arch`'s 0.4288 would silently make the
stationary sampler draw independent singletons with p ≈ 2.3. This is recorded
as an intentional, documented divergence, not parity.

## Checks that passed

* **Scale invariance**: ×10⁻¹² … ×10¹² changes the estimate only at ~1e-15
  relative (float round-off in the power-of-two pre-scaling).
* **Sample-size behaviour**: on AR(1) φ=0.7 the estimate grows with n
  (3.4 → 8.7 → 12.1 → … → 25.0 at n = 1 600); the non-monotonic step at
  n = 400 matches `arch`'s own estimator noise (it is a noisy plug-in).
* **Sampler mechanics**: 20 000 stationary paths, mean block length 4.83 for a
  requested 5 (geometric mean of a geometric draw with p = 1/5 is 5; the
  observed 4.83 is the finite-sample boundary effect), first index uniform
  (75–126 counts over 200 values), resampled mean unbiased on a dependent
  series (−0.0695 vs true −0.0671 over 20 000 paths).
* **Compounding**: equity = ∏(1 + f·r) verified against a hand-computed path;
  `risk_frac = 0` gives equity 1.0, zero drawdown, zero ruin.
* **Determinism**: identical results for the same `(runs, n, seed)` including
  across the new chunking constant.
* **Extreme path**: `risk_frac = 0.5` with r = −2 repeated produces ruin 1.0
  and drawdown 1.0, no NaN.

## Known limitations (not defects, documented)

1. **Under-coverage under strong dependence**: at φ = 0.9 the 90 % CI covers
   0.69–0.71, not 0.90. This is the known small-sample behaviour of block
   bootstrap and is reported, never hidden.
2. **Block length is a point estimate**: no uncertainty band is reported for
   `b`. `verify_mc.py` reports the median across replications instead.
3. **Trade-level resampling ignores cross-sectional correlation** between
   simultaneous trades. A portfolio-level block bootstrap over daily P&L would
   be the next step if multi-strategy inference is needed.
4. **Drawdown timing**: paths treat trades as sequential multiples; concurrent
   positions are represented only through the R values already realised by the
   portfolio simulator.

## Regression coverage

`tests/test_mc_robustness.py` now has **12 tests**: the original 7 plus 5 audit
regressions (degenerate block, zero-risk semantics, total-loss drawdown,
chunked determinism, input validation). All pass.

## Reproduce

```bash
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_mc_robustness.py -q
/tmp/venv-ext/bin/python research/external_tech/verify_mc.py --coverage-reps 300
.venv/bin/python tools/mc_robustness.py --strategy adaptive --runs 5000
```
