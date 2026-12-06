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

## Robustness and conditioning (required at close-out)
Before a verdict, report the drawdown risk at the configured risk per trade and
the conditional structure of the edge:

```bash
# path-level drawdown / ruin at the book's risk fraction (block length estimated)
.venv/bin/python tools/mc_robustness.py --strategy adaptive --runs 5000 \
  --risk 0.02 --json /tmp/ve/mc.json

# regime / RVOL / funding / prior-return buckets with CIs and BH-FDR
.venv/bin/python tools/trade_conditioning.py \
  --trades docs/recovery/backtest_8x9000_all.json --strategy <name>

# portfolio-level drawdown risk (concurrent trades, cross-asset correlation)
.venv/bin/python tools/portfolio_bootstrap.py --family <v4-family> \
  --bucket-hours 4 --risk-grid 0.001,0.0025,0.005 --json /tmp/ve/pb.json

# execution-aware risk: mark-to-market, concurrency, margin, funding, gaps
.venv/bin/python tools/portfolio_mtm.py --family <v4-family> \
  --risk 0.001,0.0025 --json /tmp/ve/mtm.json

# regime diagnostic only — NOT accepted as a risk estimate (fails OOS on H8)
.venv/bin/python tools/regime_mc.py --family <v4-family> --risk 0.001,0.0025

# sequential edge-decay monitor with false-alarm control
.venv/bin/python tools/edge_monitor.py --family <v4-family> \
  --baseline-family <dev-family>

# selection-bias correction for the number of trials actually run
.venv/bin/python tools/trial_statistics.py --trades <file> --batch \
  --trials <ledger rows> --json /tmp/ve/trials.json

# external crypto features (public Binance archives; measurement only)
.venv/bin/python tools/crypto_features.py --pairs 20 --bars 3000 \
  --start 2026-08-03 --end 2026-12-06
```

Rules for these tools:
- `mc_robustness` never replaces the funded replay; it quantifies the drawdown
  distribution of the trades the replay produced. If the replay is not
  `validation_ok`, its numbers are not evidence.
- Any drawdown claim for an overlapping book comes from
  `portfolio_bootstrap`, not from trade-level resampling; report
  `P(DD >= limit)` at the proposed risk.
- `trade_conditioning` is exploratory.
- Report the bootstrap P(DD≥limit) **and** the MTM historical drawdown; if they
  disagree by >2×, say which one you trust and why. Never use the regime model
  to lower a risk number. Withdraw numbers from any
  book that fails validity (non-executable venue side, incomplete funding). A bucket is a candidate hypothesis, not
  a filter; it never enters a strategy without a trial ID and the gates below.
- `crypto_features` pre-registers an effect-size floor (|IC| >= 0.05), uses
  non-overlapping targets, and applies BH-FDR. A passing 30-day result must be
  re-run on the full window before it is even mentioned as a candidate.

## Commands
```bash
.venv/bin/python tools/strategy_replay.py --pairs 20 --bars 3000 --json /tmp/ve/x.json
.venv/bin/python tools/strategy_matrix.py --pairs 8 --bars 3000 --cached --json /tmp/ve/m.json
.venv/bin/python tools/momentum_lab.py --pairs 8 --bars 3000 --cached --json /tmp/ve/mo.json
.venv/bin/python tools/extended_dataset.py --pairs 20 --bars 12000
.venv/bin/python tools/portfolio_sim.py --help
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_replay_integrity.py tests/test_funding_costs.py tests/test_portfolio_sim.py -q
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_mc_robustness.py tests/test_crypto_features.py -q
```

## Close-out
Append the trial row to `STRATEGY_TRIAL_LEDGER.md`, the result to
`MOMENTUM_RESEARCH.md` or `EXTENDED_RESEARCH.md`, and the decision to
`WORK_PROGRESS.md`. State the verdict as ADOPTED, REJECTED or PAPER_ONLY.
Report expectancy, PF, win rate, max drawdown, P(DD >= the configured
limit) at the book's risk fraction, and the deflated Sharpe (DSR) against the
number of trials in the ledger. A trial whose DSR is below 0.10 cannot be
called robust no matter how good its raw Sharpe looks. Nothing is live-ready without explicit
owner approval.


