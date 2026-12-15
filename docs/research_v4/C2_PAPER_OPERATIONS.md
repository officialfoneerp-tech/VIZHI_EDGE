# C2 prospective paper execution — operations

Status: **running** · Service `vizhi-c2-paper.service` · State
`/home/ubuntu/c2-paper` · Research worktree only.

## Isolation

- No exchange API keys, no signed requests, no orders.
- No staging database, no production config, no shared service.
- Public Binance USD-M 4h candles and public funding history only.
- Writes only under `/home/ubuntu/c2-paper`; systemd unit runs with
  `ProtectHome=read-only`, `ProtectSystem=full`, `NoNewPrivileges=true`.
- Existing `vizhi-staging-web` and `vizhi-staging-engine` are untouched.

## Frozen rule

C2 `trend_pullback`: trend/pullback regime, EMA20 pullback with EMA50/200
alignment, next 4h open entry, stop = 1.5 × ATR(14), target = 3R, maximum
30 bars. One open position per pair, maximum 5 positions, 0.5 % equity risk.

No parameter is set from the live paper result.

## Execution model

- Entry: after the closed signal bar, the engine uses the **current public
  ticker mark** (not a retrospective opening price) while the next bar is fresh;
  a signal older than 15 minutes is marked missed.
- Exit: gap/intrabar stop or target; stop wins an ambiguous bar; time exit at
  30 bars.
- Size: `risk$ = equity × 0.5 %`; `qty = risk$ / |entry−stop|`; margin cap
  30 % of 10× equity; $5 minimum notional.
- Costs: research `execution_costs` (fees, half-spread, square-root impact).
- Funding: actual public settled rates charged/credited on the **entry
  notional** at each settlement. Positive rate: long pays, short receives.
  Coverage requires every 8h settlement in the holding window (exchange
  timestamps with millisecond offsets are canonicalised to the 8h grid);
  missing settlements are unresolved, never treated as zero.
- If funding cannot be read at closure, the trade closes with
  `funding_complete=false` and the unresolved amount persisted. It is excluded
  from PF/net/win/monthly qualification metrics, health reports
  `funding_unresolved`, and every later cycle retries reconciliation exactly
  once before admitting the trade to qualified metrics. `metrics()` reports
  `qualified=false`, `qualified_net_pnl` and `qualified_return_pct` until every
  trade is settled.
- Mark-to-market equity includes open P&L; drawdown is peak-to-trough on that
  equity.

## Persistence and restart safety

- Single `state.json`, written byte-atomically (`tmp` + `os.replace`) with mode
  600.
- `engine.lock` uses `flock`; a second cycle exits instead of double-executing.
- `processed` signal keys prevent duplicate signals; one position per pair.
- Open positions carry the exchange timestamp `last_bar_ms`; on restart the
  engine replays every candle with a newer timestamp. Rolling array indexes are
  never used.
- Only **fully closed** 4h candles are eligible: timestamps must be strictly
  increasing, 4h-aligned and finite; the current forming bar is removed; a feed
  older than 8 hours is rejected as stale.
- A live entry is mid-bar. The entry candle is monitored with **closed 1m
  candles whose open is at/after the actual fill**, so pre-entry high/low cannot
  trigger an exit and the candle is not skipped. `entry_fill_ms`, `ltf_last_ms`
  and `entry_bar_done` make this restart-safe; later exits use 4h candles.
- `health.json` is rewritten every cycle; `Restart=always` with 15 s delay.

## Systemd

```ini
[Service]
WorkingDirectory=/home/ubuntu/edge-research-v4
Environment=C2_PAPER_DIR=/home/ubuntu/c2-paper
ExecStart=/home/home/ubuntu/edge/.venv/bin/python -m tools.research_v4.c2_paper_engine --loop --interval 300
Restart=always
RestartSec=15
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectHome=read-only
ReadWritePaths=/home/ubuntu/c2-paper
```

## Verification

- Closed-candle validation tests (forming bar excluded, stale/misaligned feed
  rejected); post-fill 1m entry-candle stop test (pre-entry movement ignored);
  8h funding-coverage test; missing-funding closure, restart and reconciliation.
- Complete historical execution equivalence: **1,583 / 1,583** trades matched
  entry, exit, reason, fees, spread/impact, funding, sizing and net R (max net-R
  error 0.00223R, tolerance 0.005R). `c2_equivalence_v4.json`.
- Lifecycle unit test: entry → target → costs → closed trade.
- State round-trip/restart test; open-position restart with advancing candles;
  funding sign/missing-data test; time-exit test; metrics/PF/monthly test.
- Service restart test: process restarted, state remained, cycle counter
  continued, no duplicate position.
- Health after restart: `status=ok`, equity 1000, 0 open, 0 closed.

Commands:

```bash
systemctl status vizhi-c2-paper.service
cat /home/ubuntu/c2-paper/health.json
/home/ubuntu/edge/.venv/bin/python -m tools.research_v4.c2_paper_engine --metrics
```

## V18 funding-filter variants (2026-12-15)

Two **additional isolated books** run the same frozen rule and the same risk
assumptions (start equity 1000, 0.5 %/trade, max 5 positions, 30-bar cap, 3R
target) with a settled-funding gate before entry. The original `vizhi-c2-paper`
book is unchanged: with `C2_PAPER_VARIANT` unset the gate returns allowed
without reading funding.

| Book | State dir | Unit | Env | Filter |
|---|---|---|---|---|
| C2 original | `/home/ubuntu/c2-paper` | `vizhi-c2-paper.service` | — | none |
| C2 Funding Tailwind | `/home/ubuntu/c2-ft-paper` | `vizhi-c2-ft-paper.service` | `C2_PAPER_VARIANT=funding_tailwind` | last settled rate at or before the entry bar; carry = −side × rate ≥ +0.00005 |
| C2 Short-only Funding Tailwind | `/home/ubuntu/c2-short-paper` | `vizhi-c2-short-paper.service` | `C2_PAPER_VARIANT=funding_short_only` | SHORT side only, same carry rule |

Rules:

- the rate is the last **settled** public funding event with timestamp ≤ the
  entry bar open (the research parity convention); nothing after the decision
  is read;
- fail closed: if funding cannot be read or has no settlement before entry the
  signal is not taken and a `filtered` event is appended to `events.jsonl`
  with the reason, rate and carry;
- a filtered signal is consumed like any other processed bar; no position and
  no slot are used, so the book can take a later signal the unfiltered book
  would have missed while in a position (this is how the historical replay
  with the filter behaves, verified trade-for-trade by
  `tools/research_v4/c2_variant_parity.py`);
- threshold override: `C2_FUNDING_THRESHOLD` (default `0.00005`); an unknown
  variant name refuses to start;
- each book has its own directory, lock and state file; systemd units use
  `ProtectSystem=full`, `ProtectHome=read-only`, `PrivateTmp=true`,
  `NoNewPrivileges=true` and `ReadWritePaths` limited to that directory.

Verification (2026-12-15): `c2_variant_parity.py` replayed the frozen loop with
the engine's own gate and matched the committed V17 trade lists exactly —
original 850/850, funding_tailwind 321/321, funding_short_only 290/290 — plus
accounting, risk-constant and live-indicator-frame checks.
