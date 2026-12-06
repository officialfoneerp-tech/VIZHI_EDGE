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
