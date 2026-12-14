# STRATEGY AUDIT AND REPAIR HISTORY — V17

Every independent research-audit round, its findings and what was actually
changed. An item is only `FIXED` when a test or a regenerated evidence file
proves it.

Auditor: Free Pi headless `pi` CLI, model **GLM 5.3 Flash**
(`glm-5.3-flash`, `free_unlimited`) through the corrected catalog-driven
integration (`tools/freepi_audit.py`); fallbacks DeepSeek V4.1 Flash and
Particle-1. No credits purchased, no paid model selected.

| Round | Base | Verdict | Report |
|---|---|---|---|
| 1 | (this cycle) | pending | `INDEPENDENT_STRATEGY_AUDIT.md` |

## Methodology defects found by the author before the first audit

| ID | Defect | Effect | Fix |
|---|---|---|---|
| V17-M01 | funding cache written by a 30-day run reused by 365-day runs (BTC/ETH/SOL: 90 events instead of 1,095); `validation_ok` ignored coverage | the 365-day baseline under-charged funding for 3 of 10 pairs; the V16.5 "complete funding" claim was false for those pairs | `funding_coverage()` requires ≥ 98 %; short caches are refetched; `validation_ok` requires coverage per pair; all windows regenerated |
| V17-F01 | feature resampler used the higher-timeframe bucket containing the entry bar, including bars after the decision | a phantom "mixed regime" edge (−0.599 R) in S&D | resampled buckets carry a `closed` timestamp; only buckets closed ≤ decision time are used; every feature number in the reports is from the corrected run |
| V17-A01 | Adaptive funding-tailwind variant keyed funding by the real pair while `replay_pair` passes the literal label `PAIR` | variant returned n=0 (silently "no edge") | bind the series per pair; re-run; the first result is discarded and recorded here |

## Audit round 1 (pending)

The auditor was asked to: break the funding-coverage guard; try to construct a
look-ahead in the feature study; re-validate the C2 harness against the frozen
simulator; reproduce every headline number from the JSON; check claims against
data; and confirm no frozen strategy, config or service changed.

Its verdict and findings will be appended here, with the same
`FOUND / FIXED / DEFERRED` discipline as the engineering audit history.
