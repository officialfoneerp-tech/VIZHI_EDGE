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

- Entry: next 4h open after the closed signal bar; a signal older than
  15 minutes is marked missed, never filled retrospectively.
- Exit: gap/intrabar stop or target; stop wins an ambiguous bar; time exit at
  30 bars.
- Size: `risk$ = equity × 0.5 %`; `qty = risk$ / |entry−stop|`; margin cap
  30 % of 10× equity; $5 minimum notional.
- Costs: research `execution_costs` (fees, half-spread, square-root impact).
- Funding: actual public settled rates charged/credited on the open notional at
  each settlement while the position is open.
- Mark-to-market equity includes open P&L; drawdown is peak-to-trough on that
  equity.

## Persistence and restart safety

- Single `state.json`, written byte-atomically (`tmp` + `os.replace`) with mode
  600.
- `engine.lock` uses `flock`; a second cycle exits instead of double-executing.
- `processed` signal keys prevent duplicate signals; one position per pair.
- Open positions carry `bar_index`; on restart the engine replays every closed
  bar since that index, including exits and funding.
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

- Historical decision/exit equivalence: **1,583 / 1,583** trades matched the
  research simulator (`c2_equivalence_v4.json`).
- Lifecycle unit test: entry → target → costs → closed trade.
- State round-trip/restart test; metrics/PF/monthly test.
- Service restart test: process restarted, state remained, cycle counter
  continued, no duplicate position.
- Health after restart: `status=ok`, equity 1000, 0 open, 0 closed.

Commands:

```bash
systemctl status vizhi-c2-paper.service
cat /home/ubuntu/c2-paper/health.json
/home/ubuntu/edge/.venv/bin/python -m tools.research_v4.c2_paper_engine --metrics
```
