# V24-T4 — Reproduction instructions

## Environment

- Worktree: the V24-T4 implementation worktree containing this file.
- Read-only fresh public data: `VIZHI_FRESH_DATA=/tmp/data/fresh`
  (`RSR/BEL/ZEN/SFP/COTI/CHR/ALICE/GTC` 1h + 4h + funding CSVs and
  `CONTEXT_BTC_USDT-USDT_4h.csv.gz`).
- Python: `/home/ubuntu/edge/.venv/bin/python` (bound read-only; pandas/numpy/ta
  present). Frozen strategy code: `core/adaptive_strategy.py` +
  `core/indicators.py` (read-only). Frozen research helpers:
  `/home/ubuntu/edge-research-v4/tools` (read-only; `research_v4/replay.py`,
  `strategy_replay.py`, used for parity checks only).
- Trial evidence directory: `research/external_tech/evidence/v24/T4/`.
- Fixed seed: `20261221`. Bootstrap: 2000-resample stationary-bootstrap CI;
  5000-resample calendar-day stationary bootstrap at 1% risk/trade, block
  length from `tools/mc_robustness.optimal_block_length`, fallback fixed 5-day
  block when <10 non-zero days. Cost: 7.0 bps/side fee-only; all settled
  funding strictly after entry through exit (dynamic 1h/4h/8h; fail closed).

## Exact commands from this worktree

```bash
cd /home/ubuntu/vizhi-autonomous/sandboxes/T4/implementation-5e790b40
export VIZHI_FRESH_DATA=/tmp/data/fresh

# 1. Re-verify pre-registration and manifest hashes (must match locked values)
sha256sum research/external_tech/evidence/v24/T4/T4_PREREGISTRATION.md \
          research/external_tech/evidence/v24/T4/DATA_MANIFEST_T4.json
# expected:
# 5d9985de2a69482c6f61c478a374383268f6f5f282554a0523b1c56c49ca351b  T4_PREREGISTRATION.md
# 54cfa4dda6c799141ef8680f5cf2c67d3a44d03582f38e5766392d01c09be24c  DATA_MANIFEST_T4.json

# 2. Fail-closed data-quality gate on the read-only mount
/home/ubuntu/edge/.venv/bin/python tools/v24_t4_data_quality.py \
  --manifest research/external_tech/evidence/v24/T4/DATA_MANIFEST_T4.json \
  --json research/external_tech/evidence/v24/T4/data_quality_gate_t4.json

# 3. Run the single fixed pre-registered experiment (baseline + C1 + all gates)
/home/ubuntu/edge/.venv/bin/python tools/v24_t4_run.py

# 4. Run the V24-T4 tests (causality, parity, evidence reproduction, gates)
/home/ubuntu/edge/.venv/bin/python -m pytest -q tests/test_v24_t4.py
```

The runner writes every evidence file under
`research/external_tech/evidence/v24/T4/` only: `result.json`,
`T4_RESULT.md`, `REPRODUCE.md`, `data_quality_gate_t4.json`,
`statistics_t4.json`, `portfolio_bootstrap_t4.json`,
`portfolio_mtm_t4.json`, `causality_t4.json`, `trades_T4-BASE.csv/.json`,
`trades_T4-C1.csv/.json`, `vetoed_T4-C1.json`. It never writes raw data into
git and never touches strategy/config/risk/paper-state/service files.

## Independent reviewer reproduction (G15/K7)

1. Run steps 1–4 above in this worktree with `VIZHI_FRESH_DATA=/tmp/data/fresh`.
   The experiment is deterministic for the fixed data, seeds and rule; result
   hashes/values should reproduce to 1e-9 on the reported metrics.
2. Independently recompute from the committed per-trade evidence without
   trusting `result.json`:
   - read `trades_T4-BASE.csv` and `trades_T4-C1.csv`;
   - expectancy = mean(`r`), PF = sum positive `r` / abs(sum negative `r`),
     max DD R = max peak-to-trough of cumulative `r` sorted by `exit_ms`
     (entry-order variant is also reported in `result.json`);
   - chronological halves at entries `<`/`>= 2025-12-15T00:00:00Z`;
     calendar-year buckets by entry year over entries with n >= 5;
   - calendar-day stationary bootstrap at 1% risk/trade, 5000 resamples,
     seed 20261221, block from `tools/mc_robustness.optimal_block_length`
     (fallback 5 days if <10 non-zero days), P(DD >= 15%) and P(DD >= 10%);
   - verify `T4-C1` trades are decision-time `btc_vol_at_decision == 'high'`
     and inspect the pre-registered subset audit (it records 1 path-dependent
     mismatch on BEL 2025-09-25, causing G14 to fail);
   - verify `causality_t4.json` proofs: synthetic contemporaneous IC,
     future-bar perturbation, truncation parity (1e-12), label boundaries and
     `ts+4h <= decision` join, frozen-engine parity and leader causality.
3. `tests/test_v24_t4.py::test_metrics_reproduce_from_committed_csv` already
   performs the deterministic CSV reproduction check; any mismatch beyond
   tolerance is a K7 blocker to record rather than silently re-run/tune.

## Notes

- Fresh mount contains BTC 4h context only. The frozen market filter's 1h
  leader input is derived causally from that authorized BTC 4h series
  (previous closed 4h close until the bucket's last hour, which receives the
  bucket close at close time); its 4h resample reproduces the real BTC 4h
  OHLC for the frozen ADX read. See `tools/v24_t4_common.py`.
- No network, credentials, paid APIs, exchange accounts, orders, or writes
  outside the research evidence/tools/tests paths are used.
- Result: `verdict = REJECT`; see `result.json` and `T4_RESULT.md` for the
  full gate ledger and all measured metrics.
