# MODEL REVIEW HANDOFF — VIZHI EDGE V3

Date: 2026-12-04 · branch `recovery/production-v2` · commit at handoff below
Primary implementation model: DeepSeek V4.1 Flash. Independent reviewer: GLM
5.3 Flash (owner-run; no other model performed an audit).

## 1. What to inspect first
1. `core/strategy_lifecycle.py` — owner-only promotion, version-bound
   artifact-backed evidence, CAS concurrency, approval invalidation on code or
   config change.
2. `core/runtime_status.py` — heartbeat missing/invalid/future/stale blocked;
   engine risk-state freshness; `BLOCKED_RISK`; no false RUNNING.
3. `core/supply_demand.py` — open-time candle alignment, completeness
   validation, suspension cancellation, existing-position management.
4. `tools/portfolio_sim.py` — MTM marks at open+bar, shared margin, per-
   observation drawdown, guards, data completeness.
5. `core/supply_demand_unified.py`, `tools/momentum_lab.py`,
   `tools/extended_dataset.py` — failed research candidates and independent
   datasets, deliberately not registered.
6. `tests/test_strategy_lifecycle.py`, `test_runtime_status.py`,
   `test_portfolio_sim.py`, `test_strategy_suspension.py`,
   `test_momentum_lab.py`.
7. `.agents/skills/` — reusable research, release-verification and
   paper-forward procedures.
8. `tools/momentum_lab.py` + `tests/test_momentum_lab.py` — real OHLC stop
   execution, signal-time ATR, strategy-specific exits, funding audit.
9. `docs/recovery/EXIT_RESEARCH.md`, `ADAPTIVE_EXTENDED_VALIDATION.md`,
   `GOLD_OIL_RESEARCH.md`, `SD_UNIFIED_FAILURE_ANALYSIS.md`.

## 2. Reproduce
```
cd ~/edge
PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q -p no:cacheprovider -rs
STAGING_DATABASE_URL='mysql+pymysql://vizhi_stage:***@127.0.0.1:3306/vizhi_edge_staging' \
  PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_mariadb_staging.py -q
PYTHONPATH=.venv/lib/python3.12/site-packages .venv/bin/python tools/portfolio_sim.py \
  --strategies adaptive --json /tmp/ve/portfolio_adaptive_review.json
```
Expected current: **1144 passed / 0 skipped / 0 failed / 31 subtests**.
Current evidence: all momentum/H4/H5 rejected; Adaptive/Pro paper-only;
Gold/Oil actual instruments positive but paper-only; Unified redesign rejected.

## 3. Questions for the independent reviewer
- Does `live_entries_allowed(..., verify_code=True)` truly fail closed on any
  source/config change, including partial registry writes?
- Can an attacker or bug submit evidence whose artifacts pass hashes but whose
  gate content is unrelated to the strategy?
- Does the MTM timeline ever use a candle at or after the observation time?
- Does momentum sizing use only ATR known at the signal close, and do
  overlapping signals consume shared capital/ownership?
- Can unavailable funding ever be counted as zero-cost validated evidence?
- Does an incomplete pair always make `validation_ok` false and the CLI exit 2?
- Can suspended strategies open new real money or leave a pending order?
- Are risk-state staleness and heartbeat staleness both enforced before every
  healthy label?
- Any financial-accounting identity or cross-user leak that remains.
- Does every stop execute against OHLC with gap-at-open semantics, and is the
  stop always checked before target?
- Does any missing funding interval or incomplete candle still validate?
- Are the exit policies genuinely strategy-specific rather than a universal
  hold?

## 4. Extended research
`EXTENDED_RESEARCH.md` is the current evidence: Binance 20p × 12,005 and Gate
20p × 9,005 1h bars, 0 gaps/duplicates. Gate funding only covers 180 days, so
its 9,000-bar result is inspection-only. Corrected M1/M2/M3, H4 and H5 are all
rejected. The hardcoded staging DB password was removed and the staging
credential rotated.

## 5. Known external blockers (not fixes)
Authenticated testnet keys, production VPS/SSH, production fills, external
penetration test and human pixel-level UI review. No live promotion, deploy,
merge or real-money order is authorized or performed.
