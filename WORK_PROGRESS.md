# VIZHI EDGE — Work Progress (external technology research)

Branch: `research/external-tech` (from `recovery/production-v2`).
Session: 2026-12-06. Scope: external discovery, source inspection, isolated
POCs, benchmarks, evidence. **No strategy, staging service or production change.**

## Done this session

| # | Work | Evidence | State |
|---|---|---|---|
| 1 | Baseline measurements: replay profile, indicator cost, RSS, DB scale | `INTEGRATION_BENCHMARKS.md` §B2, B4, B5 | done |
| 2 | External register: 15 candidates inspected (source/licence/maintenance) | `EXTERNAL_TECHNOLOGY_RESEARCH.md` §1 | done |
| 3 | Monte Carlo POC: Politis-White auto block length, stationary/moving bootstrap, path-level drawdown | `research/external_tech/poc_mc.py`, `verify_mc.py` | done |
| 4 | Verified bit-identical to `arch.bootstrap` 9.0.0 (`max_abs_diff = 0.0`) | `evidence/mc_verify.json` | done |
| 5 | Coverage study (φ = 0…0.9, 200 reps): i.i.d. 0.27–0.91 vs auto-block 0.69–0.90 | `evidence/mc_coverage_by_phi.json` | done |
| 6 | Promoted the MC engine to `tools/mc_robustness.py` + 7 unit tests | `tests/test_mc_robustness.py` — 7 passed | **ADOPTED** |
| 7 | numpy `zones_for` POC: 1.33× faster, same 40 trades, R differs at 1e-16 | `evidence/zones_e2e.json`, `poc_zones.py` | **REJECTED** |
| 8 | Composite-index benchmark on disposable MariaDB (200k trades / 500k signals): 2.54× admin aggregate, rows examined 199k → 4–14 | `evidence/db_bench.json`, `bench_db.py` | **DEFERRED** (staging has 857 rows) |
| 9 | Indicator library / MCP / websocket candidates evaluated | `EXTERNAL_TECHNOLOGY_RESEARCH.md` §4–§7 | REJECTED (no measurable gain) |
| 10 | Funding/execution correctness review (sign, window, duplicate handling, fail-closed split) | §5 of the research doc | no defect found |
| 11 | Policy added to `AGENTS.md` | §"External technology discovery" | done |

## Decisions

* **ADOPTED** — `tools/mc_robustness.py`: zero new dependencies, 287× faster
  than the fixed-block baseline, adds path-level drawdown/ruin probabilities and
  automatic block-length selection. Baseline tool untouched.
* **REJECTED** — numpy `zones_for`: 33 % tooling speed-up does not justify a
  frozen-strategy file edit with non-bit-identical R.
* **REJECTED** — `vectorbt` (Commons Clause), `backtesting.py` (AGPL),
  `nautilus_trader` (LGPL-3.0 + size), `quantstats`/`empyrical` (i.i.d. MC /
  unmaintained), `pandas-ta`/`ta-lib`/`polars`/`numba` (no measured need),
  exchange MCP servers (determinism + credential + order-capable risk).
* **DEFERRED** — DB composites (apply above ~50 000 trades), `hmmlearn`
  regime detection (needs a pre-registered hypothesis and out-of-sample test).

## Not touched

* `core/supply_demand.py`, `core/supply_demand_v2.py`,
  `core/supply_demand_unified.py`, `core/adaptive_strategy.py`,
  `core/paper_risk.py`, `config.yaml`, strategy registry and qualification
  thresholds.
* Staging service (`vizhi_edge_staging`), paper-forward runners, systemd units,
  production, databases (the benchmark used a throwaway `vizhi_bench` schema).
* No real-money order. No live promotion. No strategy trial row added — no
  strategy hypothesis was tested, only tooling.
* `requirements.txt` unchanged; `arch` exists only in a throwaway venv under
  `/tmp`.

## Next steps (proposed, not started)

1. When `trades` > 50 000, apply the measured composites through a
   dry-run-first migration modelled on `database/migrate_signal_candle_index.py`.
2. Add `tools/mc_robustness.py` to the research close-out commands in
   `.agents/skills/vizhi-research/SKILL.md` so every new trial reports
   P(DD ≥ limit) alongside expectancy.
3. If a vectorised zone scan is ever funded, start from
   `research/external_tech/poc_zones.py` and require full behavioural
   re-qualification (it changes R at the 1e-16 level).
4. Any funding/OI signal idea goes through `STRATEGY_TRIAL_LEDGER.md` first;
   the data is already free through `ccxt`, so no new dependency is needed.
