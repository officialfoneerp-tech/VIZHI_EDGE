# Engine correction sync — production-v2 → research/strategy-v4

Date: 2026-12-05 · Target branch `research/strategy-v4` · Source
`origin/recovery/production-v2` at `661f9af`.

## What was synced

| Production correction | Files | Why it belongs in research |
|---|---|---|
| Per-stage Adaptive counters (`no_setup`, `market_filter`, `cooldown`, `bar_already_judged`, `foreign_owner`, `zone_exhausted`) | `core/adaptive_strategy.py` | Makes "five days without a trade" measurable in the research worktree instead of inferred after the fact. No entry/exit behaviour changed. |
| Entry-diagnostic helper | `core/entry_diagnostics.py` (new) | Reads those counters and separates starvation from a rejected gate. No strategy logic. |

Both files were copied verbatim from the production branch. The research
regression suite (`tests/test_research_v4.py`, 15 tests) passes after the sync.

## What was deliberately not merged

A full merge of `recovery/production-v2` was attempted and **aborted**: it
conflicted in `core/supply_demand.py` because the research branch already
carries its own next-open-v4 execution semantics, which are the object under
test. Replacing them with production's broker-reconciliation code would have
changed the replay engine after the pre-registration, invalidating every
result.

The production changes that were not synced are execution/reconciliation-layer
fixes (exact fill settlement, protection journal, bracket cleanup, Binance Demo
endpoint pinning, Gate lifecycle). They do not change entry/exit decisions and
are covered by the production branch's own tests. Research results therefore
continue to be produced by the frozen engine documented in
`PREREGISTRATION_V4.md` and `verify_engine.py`, with only the diagnostic
counters added.

## Rule going forward

No strategy-semantics change enters this worktree after a pre-registered run
without a new pre-registration entry. Execution-layer fixes can be synced when
they change only what is recorded, never what is traded.
