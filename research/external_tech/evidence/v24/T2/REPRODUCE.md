# V24-T2 — Reproduction

Trial: `V24-T2` — C2/VOL funding-gate selection rework (COFG, pair-centred
funding gate). Research-only; no strategy, `config.yaml`, risk limit, paper
state, service or production change; no promotion.

## Worktree / environment

- Working directory: this research worktree root.
- Python: `/home/ubuntu/edge/.venv/bin/python`
- Frozen research code (read-only): `/home/ubuntu/edge-research-v4/tools`
  (`research_v4/regime_framework.py`, `research_v4/crypto_trend.py`,
  `research_v4/replay.py`) and repository `tools/` (`c2_variants.py`,
  `v18_mechanisms.py`, `v19_vol_funding.py`, `mc_robustness.py`,
  `statistical_validation.py`, `portfolio_bootstrap.py`, `portfolio_mtm.py`,
  `data_quality_gate.py`, `p23_common.py`).
- Fresh data (read-only mount): `/tmp/data/fresh`
  Environment: `VIZHI_FRESH_DATA=/tmp/data/fresh`
- Committed validated manifest:
  `research/external_tech/evidence/v24/T2/DATA_MANIFEST_T2.json`
  (`manifest_sha256 = 09f91087bb7afb2737f61db84af6df458a028d779aa79e4cb53ac24b9b0a0c4e`)
- Pre-registration:
  `research/external_tech/evidence/v24/T2/T2_PREREGISTRATION.md`
  (`pre_registration_sha256 = 7e731420438de279eca5e674f6860cd6ad4498f04667ed4e90f99de0b6e68b65`)
- No network, no credentials, no paid API. Raw data stays in
  `/tmp/data/fresh` and is never committed. The MTM cross-check uses a
  throwaway symlink cache under `/tmp/v24_t2_mtm_*` (not committed).
- Deterministic seed: **20261221** for every bootstrap/permutation
  (trade-level stationary bootstrap 2,000; paired daily-difference bootstrap
  2,000; calendar-bucket portfolio bootstrap 5,000; permutation 10,000).
- Block-length estimator: Politis–White via
  `tools/mc_robustness.optimal_block_length` (`stationary`), computed per
  series and recorded in `result.json` / `statistics.json`.

## Exact commands

1. Data-quality gate only (pre-registration §2.2):

```
VIZHI_FRESH_DATA=/tmp/data/fresh /home/ubuntu/edge/.venv/bin/python \
  tools/v24_t2_funding_gate.py --data /tmp/data/fresh \
  --manifest research/external_tech/evidence/v24/T2/DATA_MANIFEST_T2.json \
  --out research/external_tech/evidence/v24/T2 --quality-only
```

Expected: `{"quality_only": true, "ok": true, "totals": {"rows_1h": 382838,
"rows_4h": 95715, "funding_rows": 50939, "pairs_ok": 8,
"pairs_requested": 8, "context_ok": 1, "context_requested": 1}, "errors": []}`.

2. Fixed pre-registered experiment (Appendix A interface; ~2m36s):

```
VIZHI_FRESH_DATA=/tmp/data/fresh /home/ubuntu/edge/.venv/bin/python \
  tools/v24_t2_funding_gate.py --data /tmp/data/fresh \
  --manifest research/external_tech/evidence/v24/T2/DATA_MANIFEST_T2.json \
  --out research/external_tech/evidence/v24/T2 \
  --seed 20261221 --arms c2,vol --gate c2_tailwind_5e-5,cofg_k90
```

Only the fixed flags above are accepted: `--arms c2,vol`,
`--gate c2_tailwind_5e-5,cofg_k90`, `--seed 20261221`; any other value aborts.
Writes (under `research/external_tech/evidence/v24/T2/`):
`result.json`, `statistics.json`, `quality_gate.json`,
`trades/trades_t2_{c2,vol}_{baseline,candidate}.csv.gz` and matching `.json`.

3. Tests (causality i–vi, evidence integrity, cost convention, next-open timing,
manifest/pre-registration hashes, data-quality gate on `/tmp/data/fresh`):

```
/home/ubuntu/edge/.venv/bin/python -m pytest -q tests/test_v24_t2.py
```

Expected: `12 passed`.

## Block lengths actually used (recorded in `result.json`)

- Trade-level stationary bootstrap (2,000 resamples): pooled candidate
  7.1284; Arm A (C2) candidate 5.5857; Arm B (VOL) candidate 2.5631.
- Paired UTC-calendar-day difference bootstrap (2,000): 3.5081.
- Calendar-bucket (24 h) portfolio bootstrap (5,000): baseline book 6.0667;
  candidate book 2.7197.

## Verification of recorded hashes

- `T2_PREREGISTRATION.md` SHA-256 equals
  `PREREGISTRATION_COMMIT.json.pre_registration_sha256`
  (`7e731420…68b65`); the pre-registration file was not modified.
- `DATA_MANIFEST_T2.json` recomputed `manifest_sha256` (over the manifest
  without the hash field, sorted keys) equals `09f91087…0a0c4e`; every fresh
  file SHA-256 and row count was re-verified against it.

## Result

`verdict = REJECT` (`decision = REJECTED_AT_DEV`). All pre-registered gates
are in `result.json["gates"]`; the evidence report is `T2_RESULT.md`.
Local recomputation of headline metrics from the committed per-trade CSVs
matches `result.json` to `max_abs_diff = 1.42e-14`; the reviewer's independent
rerun remains a separate required step.
