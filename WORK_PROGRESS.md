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

## Second session (2026-12-06, continued)

| # | Work | Evidence | State |
|---|---|---|---|
| 12 | Independent MC engine audit: 5 defects (block floor, NaN drawdown, ruin semantics, duplicate matrices, label) found and fixed | `research/external_tech/MC_ENGINE_AUDIT.md` | **ADOPTED** fixes |
| 13 | MC audit regressions added | `tests/test_mc_robustness.py` — 12 passed | done |
| 14 | Crypto data availability measured: OI REST = 21 days only; metrics archive = 5-min OI/long-short/taker history; bookDepth archive = 3-second ±5 % depth | research doc §1a | done |
| 15 | Pre-registered H-F1…H-F4 (taker imbalance, OI change, funding percentile, positioning divergence) before computing | `CRYPTO_FEATURE_RESEARCH.md` | done |
| 16 | Feature engine with causal joins, block-bootstrap CIs, BH-FDR, half-split stability | `tools/crypto_features.py`, evidence JSON | done |
| 17 | H-F1…H-F4 results: only taker imbalance is real (IC 0.022) and it is below the fixed 0.05 floor; OI/funding/positioning are noise | `evidence/crypto_features.json` | **REJECTED** |
| 18 | Pre-registered H-F5 depth imbalance; 30-day pass (IC 0.057) then 125-day failure (IC 0.028, 2.7 bps vs 14 bps cost) | `evidence/depth_hf5.json`, `depth_hf5_full.json` | **REJECTED** |
| 19 | Trade conditioning by regime / RVOL / funding / prior return across 3 strategies; 0 of 35 buckets survive FDR | `evidence/cond_*.json` | **NOT PROPOSED** |
| 20 | No-look-ahead and statistics unit tests | `tests/test_crypto_features.py` — 7 passed | done |
| 21 | Research workflow now includes the MC engine, feature study and conditioning tools | `.agents/skills/vizhi-research/SKILL.md` | done |

### Second-session decisions

* **ADOPTED** — MC engine hardening (documented in the audit); no change to the
  estimator on non-degenerate data.
* **REJECTED** — taker imbalance (statistically real, economically trivial),
  OI change, funding percentile, top-trader/retail divergence, book-depth
  imbalance (failed out-of-window and cost), regime/RVOL/funding filters
  (no FDR survivor). No strategy was registered or promoted.
* **NOT TOUCHED** — frozen strategies, config, registry, paper services,
  staging, production, databases. No real-money order.

## Third session (2026-12-06, continued)

| # | Work | Evidence | State |
|---|---|---|---|
| 22 | Pre-registered and tested H-F6 crypto Fear & Greed sentiment | `evidence/sentiment_hf6.json` | **REJECTED** |
| 23 | Backward-looking diagnostic: F&G vs past 7-day return IC 0.41 vs forward IC 0.03–0.04 | same | done |
| 24 | PSR / DSR / MinTRL implementation (Bailey & López de Prado 2014), no scipy | `tools/trial_statistics.py` | **ADOPTED** (tooling) |
| 25 | DSR calibration and monotonicity validated by Monte Carlo | `tests/test_trial_statistics.py` — 7 passed | done |
| 26 | Deflated Sharpe applied to the real streams: adaptive DSR 0.036 at 25 trials | `evidence/trial_statistics.json` | recorded |
| 27 | Risk-of-ruin surface at 0.5–5 % risk for adaptive and S&D | `INTEGRATION_BENCHMARKS.md` §B7 | done |
| 28 | Skill now requires PSR/DSR beside expectancy at close-out | `.agents/skills/vizhi-research/SKILL.md` | done |

| 29 | Data-alignment validation: taker imbalance same-bar IC 0.401 vs forward IC 0.020 (20 pairs) | `evidence/feature_alignment.json` | done |
| 30 | Duplicate-tool check: `regime_research.py` superseded by `trade_conditioning.py`; RVOL definition sensitivity recorded | research doc | done |

### Third-session decisions

* **REJECTED** — Fear & Greed sentiment (describes past price; no forward edge).
* **ADOPTED (tooling)** — PSR/DSR/MinTRL as a mandatory close-out statistic.
  Finding: Adaptive's naive PSR is 1.000 but its deflated Sharpe is 0.036 given
  25 tested hypotheses. Paper-only status unchanged and reinforced.
* **NOT TOUCHED** — strategies, config, registry, paper services, staging,
  production, databases. No real-money order.

## Fourth session (2026-12-06): corrected V4 application

| # | Work | Evidence | State |
|---|---|---|---|
| 31 | Applied the MC/statistical tools to corrected V4 books: Adaptive (next-open), H8 base, C2 dev/unseen, Gold/Oil | `V4_PORTFOLIO_ROBUSTNESS.md` §1 | done |
| 32 | Built portfolio-level stationary bootstrap (calendar buckets, concurrency + cross-asset correlation preserved) | `tools/portfolio_bootstrap.py`, `evidence/portfolio_*.json` | **ADOPTED** |
| 33 | Quantified the trade-level understatement of drawdown: +3–15 pp `P(DD>=10 %)`, up to 2.7× for Gold/Oil | report §4 | done |
| 34 | Risk surface per book; highest risk with `P(DD>=10 %)<=5 %`: Adaptive 0.10 %, H8 0.05 %, C2 0.10 %, Gold/Oil 0.25 % | report §3 | done |
| 35 | Combination study: Adaptive+H8 daily-R correlation 0.091, C2+H8 0.209; no measured drawdown improvement at fixed per-book risk | report §5 | done |
| 36 | New edge-decay monitor (SPRT + CUSUM with simulated error rates) and benchmark vs the shipped degradation rule | `tools/edge_monitor.py`, `evidence/edge_monitor_*.json` | **ADOPTED (tooling)** |
| 37 | New meta-labeling POC (purged-time logistic on pre-trade features) | `tools/meta_label.py`, `evidence/meta_label_*.json` | **REJECTED** |
| 38 | Fixed a research-engine defect: `stress_validation.py` crashed on <10-trade and empty streams | `tests/test_v4_research_tools.py` — 11 passed | fixed |
| 39 | New tools wired into the research workflow and rules | `.agents/skills/vizhi-research/SKILL.md`, `AGENTS.md` | done |

### Fourth-session decisions

* **ADOPTED** — portfolio bootstrap for every overlapping-book drawdown claim;
  edge monitor as a read-only paper-forward aid.
* **REJECTED** — meta-label filtering on H8 and C2 (no out-of-sample gain; the
  C2 filtered subset lost −0.334 R/trade against +0.0915 R unfiltered).
* **KEY NUMBERS** — H8 at 0.1 % risk: 31 % chance of a 10 % drawdown; C2
  unseen at 0.25 %: 50.5 % (trade-level said 35.1 %); Gold/Oil at 0.5 %:
  13.2 % (trade-level said 4.9 %).
* **NOT TOUCHED** — frozen strategies, config, registry, paper services
  (`vizhi-c2-paper`, `vizhi-staging-engine`, `vizhi-staging-web` all active),
  staging/production databases, the V4 research worktree. No real-money order.

## Next steps (proposed, not started)

1. When `trades` > 50 000, apply the measured composites through a
   dry-run-first migration modelled on `database/migrate_signal_candle_index.py`.
2. ~~Add `tools/mc_robustness.py` to the research close-out commands~~ — done;
   the skill now requires P(DD ≥ limit) beside expectancy for every trial.
3. If a vectorised zone scan is ever funded, start from
   `research/external_tech/poc_zones.py` and require full behavioural
   re-qualification (it changes R at the 1e-16 level).
4. Any funding/OI signal idea goes through `STRATEGY_TRIAL_LEDGER.md` first;
   the data is already free through `ccxt`, so no new dependency is needed.
