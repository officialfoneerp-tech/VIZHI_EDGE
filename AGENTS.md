# AGENTS.md — VIZHI EDGE engineering policy

Repository-wide rules. `CLAUDE.md` (short reply + autonomous-work rules) still
applies; this file adds the **external-technology discovery and
benchmark-first development policy** for any work that proposes a new library,
service, algorithm, MCP server, AI skill or plugin.

## 1. Discovery before adoption

1. Read the existing VIZHI implementation first. State, in one sentence, what
   the candidate would replace or extend.
2. Inspect the **actual source**, not the README: the hot function, the licence
   file, the dependency list, the last release date and the maintenance signal
   (commits/issues). Record all of it.
3. Reject on licence before benchmarking: no AGPL in the served product, no
   Commons Clause, no "source available" terms. LGPL only for a separate
   process with a documented boundary.
4. Prefer a ~100-line in-repo implementation of a **published algorithm** over
   a framework when the framework brings unused surface (example: the
   Politis–White block-length estimator was ported and verified against `arch`
   instead of adding `arch` + `scipy`).

## 2. Benchmark-first development

1. Pre-register: hypothesis, metric, data window, seed and the threshold that
   counts as "better than the baseline" **before** running.
2. Measure the baseline on the same host, data and seed. Report absolute
   numbers (ms, MB, coverage) **and** the ratio. "Feels faster" is not
   evidence.
3. Correctness gate first: if the change touches anything a rule depends on,
   prove outputs are identical (bit-identical for prices/R, or an explicitly
   agreed tolerance plus identical discrete decisions). If they are not,
   the change is rejected regardless of speed.
4. Measure the cost side: wall time, peak RSS, added dependency size/licence,
   new failure modes, and the smallest realistic load at which the benefit
   appears.
5. A POC lives in `research/external_tech/` or a `poc_*.py` file and never
   imports into a service. Integration happens only after the gates below.

## 2a. External data and signal measurement

Any study of a new data source (exchange archives, sentiment, on-chain,
order-book history) follows these rules:

1. **Public, keyless, cached.** No paid feed and no credential. Raw archive
   files go to a temporary cache, never into git.
2. **Pre-register before computing**: feature definition, horizon, effect-size
   floor (default |IC| ≥ 0.05 for a 1 h-class horizon), sample window,
   multiplicity correction (BH-FDR at q < 0.10) and decision rule.
3. **No look-ahead by construction**: a feature at bar `t` may only use rows
   known at that bar's close; entry is the next open. A unit test must prove
   the join is causal (synthetic contemporaneous signal, future-return IC ~0).
4. **Non-overlapping targets** for inference; overlapping windows may be
   reported for precision only.
5. **Out-of-window replication** before anything is called a candidate: a pass
   on a short window must be rerun on the full available window. Economic size
   is checked against the real round-trip cost, not just significance.
6. **Measurement ≠ strategy.** A passing feature is a candidate hypothesis for
   `STRATEGY_TRIAL_LEDGER.md`; it is never wired into a strategy from a study.
7. **Negative results are recorded** with their measured IC so the same idea is
   not re-run without new data.

## 2b. Drawdown and monitoring claims

1. Any drawdown, ruin or risk-budget claim for a book whose positions overlap in
   time must use the **portfolio** bootstrap (`tools/portfolio_bootstrap.py`),
   which resamples calendar buckets. Trade-level resampling understates the
   drawdown probability by 3-15 percentage points on the V4 books and is only
   an approximation for single-position books.
2. Report `P(DD >= limit)` at the proposed risk fraction, not only the realised
   maximum drawdown of one path.
3. Degradation claims use a sequential test with a stated false-alarm rate
   (`tools/edge_monitor.py`, SPRT/CUSUM). A point-estimate rule that fires on
   20 trades and no error control is not evidence of decay.
4. Combining books is only a diversification claim if the comparison holds
   total risk constant; report the correlation of realised daily P&L and the
   drawdown probability at matched risk.
5. Where 1 h candles exist, a risk claim is cross-checked with
   `tools/portfolio_mtm.py` (mark-to-market, concurrency, margin, funding,
   gaps). State the trade-level, bootstrap and MTM drawdowns together and say
   which one is the headline. Report MTM/realised and the count of exits worse
   than -1 R.
6. A regime-aware estimate (`tools/regime_mc.py`) is a diagnostic, not a risk
   estimate: its in-sample calibration gain on H8 reversed out of sample
   (0.94 vs 0.80 percentile). Do not use it to lower a risk number or to
   justify sizing; the bootstrap stays the accepted estimate unless a future
   regime model passes an explicit OOS calibration test.
7. Validity before statistics: a trade must be executable on its venue (no
   spot shorts) and funding-complete, or it is excluded and counted in
   `data_quality`. A contaminated book's previous numbers are withdrawn, not
   quietly patched.

## 2c. Venue symbol validation

1. A venue is never assumed to list a symbol because another venue does. Every
   market-data path checks the venue's own answer (`supports_symbol`, else its
   `markets`) and skips unsupported symbols **before** the request.
2. A `BadSymbol`/`MarketNotFound` response is learned for the process lifetime
   and logged once at INFO; it is never retried every cycle and never counted
   as a data outage.
3. No silent fallback to another venue. If the owner wants a symbol that the
   account's venue does not list, that is a configuration/account decision, not
   a routing one.

## 3. Adoption gates

A candidate is ADOPTED only if **all** hold:

- measurable gain on VIZHI data (documented in `INTEGRATION_BENCHMARKS.md`);
- no behaviour change to frozen strategies, risk guards or qualification
  thresholds;
- licence-compatible, security-reviewed (`bandit`, `pip-audit` clean), and no
  credential or order-placing capability added to a runtime path;
- tests added, existing suites still green;
- reproducible command and raw evidence JSON committed under
  `research/external_tech/evidence/`.

Otherwise the verdict is `REJECTED` or `DEFERRED`, with the threshold or the
condition that would change it written down. A deferred item must name the
trigger (for example "apply DB composites when `trades` > 50 000").

## 4. Hard constraints

- Never modify frozen strategies (`core/supply_demand*.py`,
  `core/adaptive_strategy.py`), `config.yaml`, risk limits, qualification
  thresholds or live/staging services from a research task.
- Never place a real-money order. Paper/demo only.
- Never add an MCP server, AI skill or plugin that can place orders or hold
  exchange credentials in the trading path. Ad-hoc analyst use must be
  read-only, offline from the engine and without secrets.
- Never add a dependency that duplicates existing functionality without a
  measured >2× benefit or a correctness requirement.
- Research branches only; no merge to `main`, no deployment and no live
  promotion without explicit owner approval.

## 5. Bookkeeping

- `EXTERNAL_TECHNOLOGY_RESEARCH.md` — candidate register and verdicts.
- `INTEGRATION_BENCHMARKS.md` — measurements, commands, evidence paths.
- `WORK_PROGRESS.md` — what was done, what was deliberately not touched.
- `.agents/skills/vizhi-research/SKILL.md` — strategy research rules still win
  for any signal hypothesis; this policy only governs tooling and
  infrastructure.
