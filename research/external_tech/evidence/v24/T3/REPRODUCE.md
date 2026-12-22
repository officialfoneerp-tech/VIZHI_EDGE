# V24-T3 — Exact reproduction

RESEARCH ONLY. No network, no credentials, no exchange account, no paid API,
no strategy/config/risk/paper-state or production change.

## Required inputs (already in this worktree and mounted read-only)

- Pre-registration (locked): `research/external_tech/evidence/v24/T3/T3_PREREGISTRATION.md`
  (expected SHA-256 `3c0b1126706752b135a8828f1e91c6959acdb85b28755bcb931c1700cdd192b4`).
- Committed validated fresh manifest:
  `research/external_tech/evidence/v24/T3/DATA_MANIFEST_T3.json`
  (`manifest_sha256` field `884aa03b3c20cf99a638bfc29c8afd57d41206b0820e1538a4c01057c058fcaf`,
  file SHA-256 `2a9e6b86275d8df20a53f8f555fdcbf5dbf0a80eb4137487e6093c8a2727a020`).
- Fresh public data mounted read-only at `/tmp/data/fresh` (8 pairs 1h/4h/funding
  + context-only `CONTEXT_BTC_USDT-USDT_4h.csv.gz`).

## Environment

```bash
export VIZHI_FRESH_DATA=/tmp/data/fresh
export PYTHONDONTWRITEBYTECODE=1
cd <this worktree>
```

Python: `/home/ubuntu/edge/.venv/bin/python` (pandas 2.2.2, numpy 1.26.4).
Frozen research code imported read-only from `/home/ubuntu/edge-research-v4/tools`
(C2 rule `regime_framework.py`, `crypto_trend.resample_4h`, `gold_oil_lab.indicators`,
`strategy_replay.funding_cost_r`, `tools/c2_variants.py::simulate_pair_variant`
baseline parity).

## Run the fixed experiment (writes all evidence under the T3 directory)

```bash
VIZHI_FRESH_DATA=/tmp/data/fresh PYTHONDONTWRITEBYTECODE=1 \
/home/ubuntu/edge/.venv/bin/python tools/v24_t3_analysis.py \
  --data /tmp/data/fresh \
  --manifest research/external_tech/evidence/v24/T3/DATA_MANIFEST_T3.json \
  --out research/external_tech/evidence/v24/T3
```

The same command is recorded as `reproduction_command` and `command` in
`result.json`.

## Run the tests

```bash
VIZHI_FRESH_DATA=/tmp/data/fresh PYTHONDONTWRITEBYTECODE=1 \
/home/ubuntu/edge/.venv/bin/python -m pytest -q tests/test_v24_t3.py
```

## Determinism

- `SEED = 20261221` for all trade-level and portfolio bootstraps, permutation
  tests and synthetic causality checks.
- Trade-level bootstrap: 2,000 resamples, Politis–White (2004) / Patton–Politis–
  White (2009) optimal block length via `tools/mc_robustness.optimal_block_length(...)['stationary']`.
- Portfolio bootstrap: calendar-day (24h UTC) buckets by realised leg
  timestamp, 5,000 runs, block length estimated on the daily R series,
  risk grid 0.25%/0.5%/1.0% (headline 0.5%), DD limits 10% and 15%.
- MTM: `tools/portfolio_mtm.py` conventions (1h candles, mark-to-market each
  bar close, leverage 3.0, equity sizing, risk 0.5% per trade, max_positions 0,
  max_stale_hours 6.0).
- Parity gate: `tools/c2_variants.py::simulate_pair_variant(pair, variant='baseline')`
  on the fresh-built frozen state; cost-model difference documented in
  `result.json` gate `baseline_parity`.

## Outputs

`result.json`, `T3_RESULT.md`, `REPRODUCE.md`, `TRADES_BASELINE_T3.csv.gz`,
`TRADES_CANDIDATE_T3.csv.gz`, `T3_DIAGNOSTICS.json`.
