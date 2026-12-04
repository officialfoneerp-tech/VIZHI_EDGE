---
name: vizhi-research
description: Run or review VIZHI EDGE strategy research with pre-registered rules, real funding costs, no look-ahead and honest rejection. Use for replay, backtest, walk-forward, holdout, momentum or S&D experiments.
---

# VIZHI research

Read `docs/recovery/STRATEGY_MASTER_PLAN_V3.md`,
`STRATEGY_TRIAL_LEDGER.md` and `MODEL_REVIEW_HANDOFF.md` first. Every new
hypothesis gets a trial ID before results are seen.

## Non-negotiables
- The signal may use only bars closed at decision time. Entry is the next bar
  open. Position size uses ATR/volatility known at the **signal close**, never
  the future entry candle.
- Candle timestamps are OPEN times. Mark-to-market is available only at
  `open_time + bar_seconds`.
- Costs: fee per side and actual funding. Missing funding is `validation_ok=False`
  and the CLI exits 2. Never treat an unavailable funding request as zero cost.
- Raw signals must pass shared capital, per-pair ownership, slot, stop-risk,
  margin, exposure, daily-loss and peak-drawdown constraints before being
  called a portfolio result.
- No martingale, averaging or risk escalation. No parameter sweep after seeing
  results. Adopt only after both halves, independent venue/window, doubled cost
  and PF >= 1.5 gates pass.
- Reject and record. Do not register, route or live-promote a rejected rule.

## Commands
```bash
.venv/bin/python tools/strategy_replay.py --pairs 20 --bars 3000 --json /tmp/ve/x.json
.venv/bin/python tools/strategy_matrix.py --pairs 8 --bars 3000 --cached --json /tmp/ve/m.json
.venv/bin/python tools/momentum_lab.py --pairs 8 --bars 3000 --cached --json /tmp/ve/mo.json
.venv/bin/python tools/extended_dataset.py --pairs 20 --bars 12000
.venv/bin/python tools/portfolio_sim.py --help
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_replay_integrity.py tests/test_funding_costs.py tests/test_portfolio_sim.py -q
```

## Close-out
Append the trial row to `STRATEGY_TRIAL_LEDGER.md`, the result to
`MOMENTUM_RESEARCH.md` or `EXTENDED_RESEARCH.md`, and the decision to
`WORK_PROGRESS.md`. State the verdict as ADOPTED, REJECTED or PAPER_ONLY.
Nothing is live-ready without explicit owner approval.
