# V24-T4 — Adaptive volatility/regime context: result

**Verdict: `REJECT`** — not all pre-registered gates pass. Research-only; no
strategy/config/risk/paper-state/service/production change; no promotion
approval. Independent reviewer reproduction (G15) remains a separate binding
step before any decision; the trial itself fails on multiple pre-registered
gates regardless.

## Identity and inputs

| Field | Value |
|---|---|
| Trial ID | `V24-T4` |
| Pre-registration | `T4_PREREGISTRATION.md`, SHA-256 `5d9985de2a69482c6f61c478a374383268f6f5f282554a0523b1c56c49ca351b` (commit `36bea583608add77aa744e9813e36530c875fac5`) |
| Fresh manifest | `DATA_MANIFEST_T4.json`, file SHA-256 `54cfa4dda6c799141ef8680f5cf2c67d3a44d03582f38e5766392d01c09be24c` (embedded manifest self-hash field is `9e1cfdc1d981479b81ea79f07afeb94830272e9d0aca0706fb0d0f88fc67e03e`) |
| Fresh data | read-only `VIZHI_FRESH_DATA=/tmp/data/fresh` only; 8 T4 pairs 1h + funding + BTC/USDT:USDT 4h context-only |
| Window | entries `2024-12-15T00:00:00Z` .. `2026-12-14T23:00:00Z` (cutoff `2026-12-15T00:00:00Z`) |
| Costs | 7.0 bps/side fee-only; settled funding strictly after entry through exit (dynamic 1h/4h/8h); 2x/3x re-costing on identical trades |
| Seeds / bootstrap | seed `20261221`; 2000-resample stationary-bootstrap CI; 5000-resample calendar-day portfolio bootstrap; block length from `mc_robustness.optimal_block_length` (fallback 5 days if <10 non-zero days) |
| Command | `VIZHI_FRESH_DATA=/tmp/data/fresh /home/ubuntu/edge/.venv/bin/python tools/v24_t4_run.py` |

Data-quality gate: PASS fail-closed for 8/8 pairs + BTC 4h context: 0 missing
bars, 0 duplicates, 0 misaligned, 0 OHLC violations, 0 NaN, 0 non-positive
prices; funding 0 missing 8h-grid boundaries, 0 misaligned, 0 non-finite, 0
duplicates; manifest SHA-256 hashes verified against `/tmp/data/fresh`.

## Headline metrics (1x cost, net R)

| Stream | n | win % | expectancy R | PF | total R | max DD R | 95% CI expectancy |
|---|---:|---:|---:|---:|---:|---:|---|
| `T4-C1` candidate | 49 | 28.57 | **+0.03754** | **1.04998** | +1.8395 | **16.9952** | -0.4687 .. +0.6024 |
| `T4-BASE` frozen baseline | 107 | 27.10 | **-0.07136** | **0.90722** | -7.6357 | 30.2303 | -0.4086 .. +0.2757 |

Candidate vs baseline: expectancy +0.03754 vs -0.07136 (better), PF 1.04998
vs 0.90722 (better), max drawdown 16.995R vs 30.230R (no worse), but PF is
below the fixed 1.10 gate, and candidate n is 49 = 45.8% of baseline (below
the 60% "broad" threshold). Funding completeness: 100% counted trades both
streams; 0 excluded for incomplete funding; 0 `End` closes; gap-through-stop
exits 0 candidate / 0 baseline; exits worse than -1R: 34 candidate / 75
baseline (trade-level count; all funding-complete and venue-valid).

### Cost stress (deterministic re-costing, identical trades)

| Fee/side | Candidate expectancy R | Candidate PF | Baseline expectancy R | Baseline PF |
|---|---:|---:|---:|---:|
| 1x 7 bps | +0.03754 | 1.04998 | -0.07136 | 0.90722 |
| 2x 14 bps | -0.01709 | 0.97840 | -0.12932 | 0.83832 |
| 3x 21 bps | -0.07173 | 0.91377 | -0.18728 | 0.77461 |

Candidate net expectancy is negative at both 2x and 3x fee stress.

### Chronological halves, calendar years, sides (candidate)

- Early half (< 2025-12-15): n=24, expectancy **-0.66395R**, PF 0.2869, total -15.9349R (negative — G7 fails).
- Late half (>= 2025-12-15): n=25, expectancy **+0.71097R**, PF 2.2291, total +17.7744R.
- Calendar years with n>=5: 2025 (n=24, total -15.93R, negative) and 2026
  (n=25, total +17.77R, positive): 1/2 = 50% positive (< 60% — G6 fails);
  2024 has n=0 so is not an enforced bucket.
- LONG: n=9 (<15, insufficient/no claim), expectancy +0.42459R. SHORT: n=40,
  expectancy **-0.04955R** (>=15 and negative — G9 fails).
- Descriptive `btc_vol` regimes: candidate all 49 trades are decision-time
  `high` (by construction), expectancy +0.03754R, PF 1.050. Baseline: high
  n=48 (+0.05984R, PF 1.080), mid n=42 (-0.43599R, PF 0.490), low n=17
  (+0.45903R, PF 1.735). Other descriptive regime tables (`btc_trend`,
  `btc_reversal`, `pair_trend`) are in `result.json`; descriptive only, no
  bucket was selected as a filter.

### Concentration and portfolio risk

- Pair concentration: candidate total R +1.8395R; CHR contributes +3.4055R
  (>100% of total; max pair share 1.851) — G11 fails.
- Calendar-day stationary bootstrap at 1% risk/trade (5000 resamples, seed
  20261221): candidate **P(DD>=15%) = 0.4342**, P(DD>=10%) = 0.7578
  (DD p50 0.1389, p95 0.2673, block 1 day); baseline **P(DD>=15%) = 0.8178**,
  P(DD>=10%) = 0.9692 (DD p50 0.2232, p95 0.3854, block 2.896 days). Candidate
  is <= baseline but far above the 0.10 threshold — G12 fails.
- `portfolio_mtm` at matched 1% risk: candidate MTM max DD 0.16987 vs
  realised 0.14967 (MTM/realised 1.135), max concurrent positions 5, admitted
  48, skipped capacity 1, gap losses 6, funding total -0.1597R, cost total
  2.677R, exits worse than -1R = 34; baseline MTM max DD 0.27426 vs realised
  0.25951 (MTM/realised 1.057), peak concurrent 5, admitted 106, skipped
  capacity 1, gap losses 14, funding -0.1905R, cost 6.202R, exits worse than
  -1R = 75. Candidate MTM max DD <= baseline — G13 passes.

### Multiple-testing diagnostics (reported, not promotion gates)

- Two-sided permutation test of the high-`btc_vol` gate effect over baseline
  trades (10,000 label permutations, seed 20261221): mean high +0.05984R vs
  non-high -0.17810R, diff +0.23794R, **p = 0.48755** (not significant).
- BH-FDR q=0.10 across the reported single V24-T4 primary test: adjusted
  p=0.48755, 0 rejections (V24 T1–T3 primary p-values are not present in this
  worktree; the four-test V24 adjustment is left to review).
- DSR (deflated Sharpe ratio, `n_trials=107`, default conservative trial
  variance): candidate 0.0, baseline 0.0.
- CSCV PBO on the two pre-registered T4 streams (monthly R, 22 periods):
  `pbo = 0.3143` (2 columns only; the full 107-trial return matrix is not in
  this isolated worktree — diagnostic caveat recorded).

## Causality, parity and reproduction

- Synthetic contemporaneous-signal test (bar-own-return signal, next-open
  entry): IC 0.003346, 2021 entries, entry always next open — PASS.
- Future-bar perturbation (all bars >= 2026-09-01 perturbed): trades strictly
  before T identical, feature max abs diff before T = 0.0, labels tested before
  T mismatch 0 — PASS.
- Truncation parity at 2026-09-01: 2 natural trades before T in both full and
  truncated replay, max abs diff 0.0 <= 1e-12 — PASS.
- `btc_vol` label alignment: rank exactly 0.70 -> high, 0.30 -> low,
  0.6995/0.3005 -> mid, <200/NaN -> undefined; `ts+4h <= decision` join
  boundary PASS.
- Baseline parity vs frozen `research_v4/replay.py` on a fresh RSR slice:
  2/2 structural trades match, leader causality assertion PASS.
- **Candidate-subset audit FAILED (1 mismatch):** a candidate BEL SHORT entry
  at `2025-09-25T20:00:00Z` does not exist in `T4-BASE` because vetoing an
  earlier mid-`btc_vol` setup changes the path (the frozen replay goes flat
  and later takes a setup the baseline was in position/cooldown for). This
  violates pre-registered §4.2/G14 exact-subset requirement (kill K4) and is
  reported honestly; no parameter/rule was changed to hide it.
- Self-reproduction from committed `trades_T4-BASE.csv` / `trades_T4-C1.csv`
  with fixed seeds reproduces n/expectancy/PF/max-DD/years/halves/bootstrap
  (G15 evidence self-check PASS); **independent reviewer reproduction is
  still pending** per G15/K7 and must be run from `REPRODUCE.md`.

## Gate ledger

| Gate | Result | Value |
|---|---|---|
| G1 net expectancy > 0 | PASS | +0.03754R |
| G2 PF >= 1.10 | **FAIL** | 1.04998 |
| G3 improve vs baseline expectancy & PF | PASS | +0.03754 vs -0.07136; 1.04998 vs 0.90722 |
| G4 max DD R no worse | PASS | 16.995 vs 30.230 |
| G5 n >= 40 and >=60% baseline | **FAIL** | 49 >= 40 but 49/107 = 45.8% |
| G6 calendar-year buckets >=60% positive | **FAIL** | 1/2 = 50% |
| G7 both halves positive | **FAIL** | early -0.66395R |
| G8 2x/3x cost stress positive | **FAIL** | 2x -0.01709R; 3x -0.07173R |
| G9 sides n>=15 expectancy >=0 | **FAIL** | SHORT n=40 -0.04955R (LONG n=9 insufficient) |
| G10 funding integrity | PASS | 100% complete, 0 excluded |
| G11 pair concentration <=50% | **FAIL** | CHR +3.406R > total +1.839R (share 1.851) |
| G12 bootstrap P(DD>=15%) <=0.10 and <= baseline | **FAIL** | 0.4342 (baseline 0.8178) |
| G13 MTM max DD <= baseline | PASS | 0.1699 vs 0.2743 |
| G14 parity/causality (+subset) | **FAIL** | causality & frozen parity PASS; candidate subset mismatch 1 (BEL 2025-09-25) |
| G15 reproduction | PASS (self-check; reviewer pending) | deterministic CSV reproduction PASS |

Kill criteria: K1 false (data quality OK); K2 false (funding complete);
K3 false (causality proofs pass); **K4 true** (subset audit mismatch);
K5 false (n=49 >= 40); K6 false (no post-result changes); K7 pending
independent reviewer. The failed pre-registered gates G2, G5, G6, G7, G8, G9,
G11, G12 and G14 make the verdict **REJECT**.

## Limitations / implementation notes

- The fresh mount provides BTC context-only **4h** candles (no BTC 1h series).
  For the frozen market filter's leader input, the authorized BTC 4h context
  is causally expanded to an hourly step-close series (previous closed 4h
  close until the bucket's last hour, which receives the bucket close exactly
  at close time); resampling that expansion back to 4h reproduces the real 4h
  OHLC so the frozen 4h ADX reads the actual candle. This derivation uses only
  fresh BTC 4h data and is documented in `tools/v24_t4_common.py`; it is the
  only available way to run the frozen 1h/4h leader join without an
  unauthorized BTC 1h feed.
- Frozen `AdaptiveStrategy` code was imported read-only; the replay engine
  replicates frozen next-open / stop-first / gap-at-open / cooldown semantics
  and was parity-checked against frozen `research_v4/replay.py` on fresh data.
  Pre-registered fee-only 7 bps/side is used (no spread/impact term), with
  2x/3x re-costing on the same trades.
- `RSR`..`GTC` are fresh unseen pairs; the evaluation ran once on the whole
  fresh window with the single fixed C1 rule (decision-time BTC 4h ATR/close
  rank over trailing 200 closed bars >= 0.70); no threshold sweep, no
  re-selection, no post-result gate change.
- Independent reproduction (G15) is pending reviewer action: exact commands
  and environment are in `REPRODUCE.md`; per-trade CSV/JSON and all evidence
  JSON are committed under `research/external_tech/evidence/v24/T4/`.

*End of V24-T4 result. Research-only; no promotion approval; no strategy,
config, risk, paper-state or production change.*
