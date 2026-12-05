# ADAPTIVE — NO-TRADE DIAGNOSTICS (runtime)

Date: 2026-12-05 · Branch `recovery/production-v2` · Owner observation: about
five days without an Adaptive trade.

## What was wrong with the previous answer

The research path (`tools/adaptive_root_cause.py`, `docs/recovery/ADAPTIVE_ROOT_CAUSE.md`)
proves what the strategy does on replay. It cannot answer what the RUNNING
engine did, because the runtime never recorded why an entry did not happen.
The only trace was log text, which rotates away.

Two very different failures look identical from outside:

| Cause | What it means | What would be wrong to do |
|---|---|---|
| SIGNAL STARVATION | no setup formed on any pair | loosen a safety gate that was never involved |
| EXECUTION REJECTION | a setup formed and something refused it | "fix" the strategy when the gate is the bug |

## What the engine records now

1. **Entry gate reason, per cycle** — `core/entry_diagnostics.py`.
   Every stage that can hold new entries now names itself:

   `strategy_inactive`, `paused`, `account_cannot_enter`,
   `preflight_incomplete`, `safe_mode`, `pro_required`, `live_opt_in`,
   `strategy_unsaved`, `lifecycle`.

   Counted into `bot_state['entry_diag:<uid>:<strategy>']` (per-day buckets,
   7 days kept). The gate itself is untouched — the boolean is the same
   boolean; only the reason is now written down.

2. **Adaptive stage counters** — `core/adaptive_strategy.py`.
   Inside the entry path, each rejection stage increments a counter:

   | stage | meaning |
   |---|---|
   | `insufficient_bars` | not enough history for the pair |
   | `bar_already_judged` | the same closed bar (once per bar, not a refusal) |
   | `cooldown` | post-exit cooldown still running |
   | `foreign_owner` | another strategy holds the pair |
   | `no_setup` | no structure setup on this bar |
   | `zone_exhausted` | this zone already produced its allowed fills |
   | `market_filter` | the leader-trend filter refused the setup |

   Published each cycle to `bot_state['adaptive_stages:<uid>']`, alongside the
   existing `adaptive_market:<uid>` leader reading (ADX, direction, and the
   reason when the leader could not be read).

3. **Signals and entries** — read back from `signal_events` and `trades`,
   which the strategies already wrote: detected / accepted / rejected with
   the rejection reason, and how many entries actually opened.

4. **Leader availability** — the Adaptive leader pair (`BTC/USDT`) is now
   fetched explicitly when an account is running Adaptive and the ranked
   universe did not include it (a missing ticker that cycle, a filter, the
   cap). Its absence used to read as "trend too weak" and hold every entry,
   which is a total silence indistinguishable from starvation.

## How to read it

```
venv/bin/python tools/no_trade_diagnostics.py --hours 120
```

One verdict per account and strategy:

- `TRADING` — entries were opened in the window.
- `BLOCKED_BY_GATE` — a gate held every cycle; the counters name the gate.
- `SIGNAL_STARVATION` — nothing was detected; the market offered no setup.
- `EXECUTION_REJECTION` — setups were detected and refused; the reasons are
  printed with counts.

Exit code 0 only when every verdict is `TRADING`, so it can be used as a
check. Read-only: no order is placed, nothing in the database is written.

## Regression pins

`tests/test_no_trade_diagnostics.py` (9 tests): counters are per account and
per strategy, a corrupt counter never breaks a cycle, a held gate is reported
as `BLOCKED_BY_GATE` and never as starvation, a refused signal is
`EXECUTION_REJECTION`, an opened trade is `TRADING`, and every Adaptive stage
counts itself.

`tests/test_adaptive_market_filter.py` (+2 tests): a leader-filter refusal is
counted, and a missing leader reading blocks entry with the reason the owner
needs ("leader data unavailable"), not a silent no-trade.

## What this does NOT do

- It does not relax, reorder or bypass any gate. `STAGES` exists to explain a
  hold, not to remove one.
- It does not claim the Adaptive strategy is profitable. The research verdict
  (`PAPER_ONLY`, fold 1 negative for every profile, 99.8 % of the return from
  two pairs) is unchanged by this work.
- It does not replace the replay root-cause analysis; it covers the runtime
  path that replay cannot see.
