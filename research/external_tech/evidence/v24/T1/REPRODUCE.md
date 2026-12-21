# V24-T1 reproduction

All commands run from the task worktree with the fresh public data mounted
read-only at `/tmp/data/fresh`. No network, credentials, paid API, old P23
data, live paper directory or production state is used.

## Environment

- Python: `/home/ubuntu/edge/.venv/bin/python`
- Fresh data env: `VIZHI_FRESH_DATA=/tmp/data/fresh`
- Frozen rule code (read-only): `/home/ubuntu/edge-research-v4/tools/research_v4/`
- Worktree: `/home/ubuntu/vizhi-autonomous/sandboxes/T1/implementation-36fc56cf`
- Seed: `20261221`; resamples: `2000`; block length:
  `tools/mc_robustness.py` `optimal_block_length` (Politis–White 2004 +
  Patton–Politis–White 2009) applied to the 24h calendar-bucket realised-R
  series.
- Costs: `7.0` bps per side (`fee_per_side_bps=7.0`; stress 2x=14 bps,
  3x=21 bps) plus every settled funding event strictly after entry through
  exit, dynamic 1h/4h/8h intervals preserved, missing hold settlement fails
  closed.
- Pre-registration SHA-256:
  `138cc1c8f0d050c5f72ade6dc342ef185abec4e8827ccc07b5d6ee699257d4f7`
- Fresh manifest internal SHA-256 (`fresh_manifest_sha256` in result.json):
  `ac2c25a5d787c34c059f021d51a940f6697f46bf95bd3b433597dd42b0a6babd`
  (manifest file SHA-256: `4e829121d1b9e6cde07f874e1c1a2c78c7b3fbe366454091e6569e69bd1935ef`)

## Exact commands

```bash
cd /home/ubuntu/vizhi-autonomous/sandboxes/T1/implementation-36fc56cf

# Fixed experiment on the fresh T1 panel (writes result.json + T1_RESULT.md)
VIZHI_FRESH_DATA=/tmp/data/fresh \
  /home/ubuntu/edge/.venv/bin/python tools/v24_t1.py

# Tests (guard, causal BTC join, P23 regimes, funding fail-closed,
# synthetic future-return IC ~ 0, multi-timestamp truncation parity,
# trade-for-trade baseline parity, manifest/data-quality gate)
VIZHI_FRESH_DATA=/tmp/data/fresh \
  /home/ubuntu/edge/.venv/bin/python -m pytest tests/test_v24_t1.py -q
```

Implemented files (new; no frozen strategy, config, risk, paper state or
service changed):

- `tools/v24_t1.py` — fixed experiment, metrics, gates, bootstrap/MTM, report
- `tools/v24_t1_common.py` — fresh data/manifest validation, causal BTC/pair
  context, funding fail-closed helpers, statistics
- `tools/v24_t1_replay.py` — frozen C2/V19 adapters, single fixed guard G,
  frozen-reference parity adapters
- `tests/test_v24_t1.py` — tests

## Expected evidence

- `research/external_tech/evidence/v24/T1/result.json`
- `research/external_tech/evidence/v24/T1/T1_RESULT.md`
- Verdict on the fixed run: **REJECT** (honest failed pre-registered gates;
  no parameter was re-tuned after the result).

The `independent_reproduction` entry in `result.json` records that the local
reproduction package (command, tests, parity/causality/truncation checks) is
ready; the independent reviewer re-runs the commands above and verifies the
hashes and numbers.
