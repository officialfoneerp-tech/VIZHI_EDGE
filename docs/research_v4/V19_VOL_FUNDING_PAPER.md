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

## Independent implementation audit and pre-start conditions (2026-12-16)

Independent execution audit `impl_r2` (`deepseek-v4.1-flash`,
`free_unlimited`, worktree `/home/ubuntu/edge-v19-impl-audit` @
`6c62202edc7f47414bb9700ec9538bafdde63a57`; evidence under
`research/external_tech/evidence/v19/vol_funding_impl_audit/`) verdict:
**ACCEPT**, conditional on pre-start actions. It independently reproduced
357/357 trade parity (max error 5e-9), 20/20 funding coverage, zero live
order/key/database/AI paths, 0.0 future-data indicator delta and causal
gate decisions. Findings and closure:

- **M1 (fixed before start):** `_process_entry_ltf` now marks
  `entry_bar_done` when the final 1m entry-candle bar has been consumed
  (`until >= entry_end and last + LTF_MS >= entry_end`) instead of issuing an
  empty fetch that logged `no closed entry lower-timeframe bars` every cycle
  for the life of a surviving position. Regression test added.
- **M2 (fixed before start):** `metrics()['ledger_reconciled']` now includes
  open positions' accrued funding alongside closed trades. Regression test
  added.
- **M4 (fixed before start):** `_reconcile_closed_funding` now recomputes
  `funding_r = -funding / risk_dollars` with `net_pnl`/`r`, preserving
  `r == gross_r - fee_r - funding_r`. Regression test added.
- **H2 (required before start):** `/home/ubuntu/vol-fund-paper` must exist
  mode 700 owned by `ubuntu` before systemd applies `ReadWritePaths`;
  pre-start artifact records `ls -ld`.
- **H1 (disclosed):** the 357-trade research stream is a per-pair replay with
  no portfolio cap and reached **11–12 concurrent positions**; **68/357
  (19%)** entries occurred while at least five others were open, and a greedy
  5-position cap blocks **41/357 (11.5%)**. The live paper book enforces
  `MAX_OPEN=5`; it is judged on per-trade R expectancy/PF, not trade count
  or equity versus the uncapped 357-trade replay. The capped portfolio study
  (`tools/v19_portfolio.py`, 0.5% risk, max 5 shared slots, 365d) is the
  comparable portfolio evidence: 119 trades, +16.63% return, 4.86% max DD
  standalone (and adding it to Adaptive+C2 did not lower drawdown).
- **M3 (shared research convention; do not change unilaterally):** funding
  lookup/charge uses the raw exchange settlement timestamp (millisecond
  offsets retained); only `_funding_gaps` canonicalizes to the 8h grid. The
  independent audit measured 99 settlements 1–30 ms after `entry_ms`, of
  which **53/357** gate decisions would flip under strict canonicalization,
  and **88** settlements canonicalizing onto `exit_ms` that are counted
  present but not charged; Σ|ΔR| = 0.284 R over 357 trades (net +0.135 R if
  charged). The current convention matches the frozen research and parity
  target, with a conservative bias; changing it requires a new
  pre-registration.
- **L4 (fixed):** parity tool docstring/command now point at the V19-CORR1
  gate-first evidence (`vol_funding_gate_first.json`, n=357), not the old
  V18 post-hoc overlay (n=328).

Parity command (cached public data):

```bash
/home/ubuntu/edge/.venv/bin/python tools/research_v4/vol_funding_parity.py \
  --evidence /home/ubuntu/edge-v19/research/external_tech/evidence/v19/vol_funding_gate_first.json \
  --json /tmp/opencode/vol_funding_parity.json
```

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

## Pre-start artifact (after audit conditions)

1. Create the isolated state dir: `install -d -m 700 -o ubuntu -g ubuntu /home/ubuntu/vol-fund-paper`
   (record `ls -ld` and stat mode).
2. Sandbox one-cycle run (never point at the live state dir):
   `VOL_PAPER_DIR=/tmp/vol-fund-sandbox /home/ubuntu/edge/.venv/bin/python -m tools.research_v4.vol_funding_paper_engine --once`
   and record state/health/events, mode 600 state, lock, and that only the
   four expected files are written under the sandbox dir.
3. Re-run the test suite and parity command; record exact counts and hashes.
4. Only then install/start `vizhi-vol-fund-paper.service` and verify existing
   paper/engine service PIDs were unchanged.
