# V19 — Volatility Expansion 4H + Funding Tailwind paper engine

Status: **implementation candidate** until independent implementation audit ACCEPT
and first post-start verification. Research workflow branch `research/strategy-v7`
(base `4c24416`); implementation branch `research/vol-funding-v1` (base
`00b36f0`), worktree `/home/ubuntu/edge-vol-funding`. Service
`vizhi-vol-fund-paper.service`; isolated state `/home/ubuntu/vol-fund-paper`.
Existing C2, staging Adaptive/gold and collector services are untouched.

## Frozen rule (V18-CONT-1 / V19-CORR1, no parameter sweep)

- 20 Binance USD-M pairs (`DEFAULT_PAIRS[:20]`), closed 4h bars.
- Signal: ATR(14)/close percentile rank over the prior 100 bars crosses above
  0.70 (`prev < 0.70 <= current`); bar closes in its own direction and beyond
  EMA200 (LONG if close>open & close>EMA200, SHORT if close<open & close<EMA200).
- Funding gate before entry: last settled public rate with `ts <= next 4h bar
  open`; `carry = -side * rate >= +0.00005` (0.5 bp; V18 reports labelled the same number "5 bp"); fail closed if funding is
  unavailable or no settlement exists at/before entry.
- Entry: next 4h open in historical replay; in live forward the current public
  ticker mark within 15 minutes of the next bar open (mid-bar entry, entry bar
  monitored with closed 1m bars opening at/after the actual fill).
- Exits: stop 1.5 × ATR(14), target 3R, time exit on the 20th holding bar;
  gaps fill at the open; stop wins an ambiguous bar.
- Risk: start equity 1000, 0.5 % equity risk/trade, max 5 open positions, one
  per pair, 10× leverage / 30 % max margin cap, $5 minimum notional.
- Costs: fixed 0.07 % per side on entry+exit notional (V18 research
  conservative fee model; doubled 0.14 %/side and tripled 0.21 %/side stresses
  are reported in research), plus actual settled Binance funding on entry
  notional for every settlement in `(entry_ms, exit_ms]`. Missing funding is
  unresolved, never assumed zero.
- State: atomic JSON, mode 600, flock `engine.lock`, `processed` and
  timestamp-keyed bars prevent duplicate signals/restarts. Writes only state
  dir; public keyless reads only (`fetch_ohlcv`, `fetch_funding_rate_history`,
  `fetch_ticker`), no keys/orders/database.

## Verification

- Historical trade-for-trade parity: engine replay matches the independent
  V19 gate-first research stream trade-for-trade (entry, exit, reason, bars,
  fee_r, funding_r and net r within 5e-9; see parity JSON in V19 evidence).
  Note: V18-CONT-1 was a post-hoc filter of the unfiltered trade list; the
  gate-first correction is V19-CORR1 and is documented in the V19 report.
- Unit/regression tests: `tests/test_vol_funding_engine.py` plus existing
  `tests/test_c2_paper_engine.py tests/test_c2_variant_engine.py` and paper
  safety suite.
- Funding coverage: 20/20 pairs complete (2,196 events/pair), every holding
  window has all 8h settlements; fail-closed tests cover missing history,
  missing settlement, and unavailable fetch.
- Pre-start sandbox `--once` artifact must be recorded before starting the
  actual service; independent implementation audit ACCEPT is required first.

## Operations

```bash
# metrics only (does not fetch or write state)
VOL_PAPER_DIR=/home/ubuntu/vol-fund-paper \
  /home/ubuntu/edge/.venv/bin/python -m tools.research_v4.vol_funding_paper_engine --metrics

# isolated sandbox one-cycle check (never point at the live state dir)
VOL_PAPER_DIR=/tmp/vol-fund-sandbox \
  /home/ubuntu/edge/.venv/bin/python -m tools.research_v4.vol_funding_paper_engine --once
```

Start unit only after audit ACCEPT and evidence recorded:
`sudo cp deploy/vizhi-vol-fund-paper.service /etc/systemd/system/` +
`daemon-reload` + enable/start; verify `/home/ubuntu/vol-fund-paper/health.json`
and that pre-existing services' PIDs were unchanged.
