# VIZHI EDGE replay handoff

Implementation baseline `1b82159887a1a7a3eed91b4c6aac45dcd6b9220c`. Acceptance criteria come from the independent audit at `f984e3fb8e631d60c97a5a8c0c21b9c5d1fc4359`.

Replay decides at a closed signal bar. Both replay entry points execute at the next contiguous bar’s open and derive R from that execution and the original stop. An opening stop or target takes precedence over intrabar touches. An ambiguous intrabar touch still resolves stop first. Adaptive walk-forward preserves native BTC timestamps. The matrix requires an aligned closed lower-timeframe leader print and a recent closed higher-timeframe leader print.

Invalidate prior profitability, ranking, attribution, and promotion claims derived from fills at the signal close, forward-filled BTC timestamps, the old intrabar priority, or fee-only Gold/Oil results. Keep prior results as historical diagnostics. A cached candle set is an input and needs its own provenance and coverage verification.

```bash
PYTHONPATH="$PWD:$PWD/tests" python -m pytest -q tests/test_replay_integrity.py \
  tests/test_independent_audit_cases.py -k 'replay_integrity or R01 or R02 or R03 or R04 or R05 or R06 or R07 or R08 or R09 or R10 or R11'
python tools/strategy_matrix.py --cached --pairs 8 --bars 9000 \
  --holdout-start "$FROZEN_START_UTC" --holdout-end "$FROZEN_END_UTC" --json /tmp/vizhi-matrix-v4.json
python tools/holdout_eval.py --input /tmp/vizhi-matrix-v4.json --json /tmp/vizhi-holdout-v4.json
python tools/gold_oil_lab.py --cached --validation-manifest "$FROZEN_MANIFEST" --json /tmp/vizhi-gold-oil-v4.json
```

Matrix manifests bind UTC holdout bounds to the cached inputs’ SHA-256 values. The holdout includes trades whose entries and observable exits are both inside its bounds. It counts cross-boundary and pre-window trades separately. Legacy data can produce diagnostics with `manifest_validated=false`.

Gold/Oil manifests must fix `sl_pct`, `tp_pct`, and the exact `contracts` entries before evaluation. Each entry is keyed by venue and perpetual symbol, and contains `ohlcv_sha256`, `funding_file`, `funding_sha256`, `funding_cadence_ms`, `funding_anchor_ms`, `taker_fee_per_side`, `slippage_per_side`, and three or more ordered `partitions`. A partition declares `name`, UTC `start` and `end`, `min_trades`, `min_expectancy_r`, `min_doubled_expectancy_r`, `min_pf`, and `min_doubled_pf`. Funding is a JSON array of exchange-sourced `timestamp` (epoch ms), signed `rate`, and venue `mark`. Proxy spot data counts only as a diagnostic. The lab requires complete cadence, applies funding on the mark, and evaluates both normal and doubled friction for each partition.

Independent validation still needs dated manifests, verified historical mark and funding inputs, and the resulting calendar results. This branch leaves the independent strategy-research branch and its process untouched.
