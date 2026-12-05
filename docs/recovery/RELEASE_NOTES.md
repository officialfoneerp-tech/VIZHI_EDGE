# RELEASE NOTES — recovery/production-v2

Date: 2026-12-04
Base: `2f95934` (`main`)
Branch: `recovery/production-v2`

## Fixed
1. **Paper break-even was applied after a full history scan**
   (`core/supply_demand.py`). A paper trade that reached +1R, returned through
   entry and then hit target was booked as a full win while live (exchange stop
   already at entry) would have stopped at ~0R. Break-even is now chronological,
   from the bar after the trigger; the stop is persisted only for open trades.
   New regression test. Inactive at the shipped `breakeven_at_r: 0`, active for
   any account that enables it.
2. **Gold TP config drift** — `config.yaml` shipped TP 6 from the 2026-11-27
   tuning, but `config.example.yaml` and the shipped-config test still said 10.
   Both synced to 6; the stop/target geometry tests still pin 3 %/10 %
   independently of the tuning.
3. **SQLite DATETIME crash in `strategy_trades()`** — raw `text()` SQL returns
   DATETIME as text on SQLite; `.isoformat()` raised and the Admin Lab page
   silently showed no tracks. Added `_iso()` for both dialects; the previously
   skipped SQLite test now runs, plus a dedicated test.
4. **Duplicate `place_take_profit_order`** in `ExchangeHandler` (dead first
   copy with different Binance semantics). Removed; the live implementation is
   unchanged.
5. **Security dependency advisories** — Flask 3.0.3 → **3.1.3**
   (GHSA-68rp-wp8r-4726 / PYSEC-2026-2151), python-dotenv 1.0.1 → **1.2.4**
   (GHSA-mf9w-mj56-hr94 / PYSEC-2026-2270), cryptography 49.0.0 → **51.0.1**
   (GHSA-g6cj-pr64-35w5 / PYSEC-2026-3552). OSV re-audit: 0 advisories.
6. **No peak-to-trough drawdown hold** — only a same-day loss limit existed,
   so a month of small losses was invisible. Added
   `risk.max_drawdown_percent: 15` (entries only, fails closed) to real and
   paper books, with 5 regression tests.

## Added in V3
- `core/supply_demand_unified.py` — rejected research candidate (BOS + near
  entry + structure TP); never registered or routed.
- `tools/momentum_lab.py` — bounded M1/M2/M3 research; all rejected at PF /
  doubled-cost gates.
- `docs/recovery/STRATEGY_MASTER_PLAN_V3.md`, `STRATEGY_TRIAL_LEDGER.md`,
  `MOMENTUM_RESEARCH.md`, `DATASET_MANIFEST.md`, `MODEL_REVIEW_HANDOFF.md`.
- Approval invalidation on strategy source/config change; risk-state
  `published_at` freshness; candle open-time MTM alignment; completeness gate.

## Added
- `tools/strategy_replay.py` — drives the real S&D signal code on historical
  Gate.io candles with the shipped fill/cost rules; per-pair, per-regime,
  per-year report and JSON output.
- `tools/live_client_verify.py` — real Binance/Gate public-adapter verification
  (17 PASS, 8 authenticated checks reported BLOCKED without testnet keys).
- `tools/restore_db.py` — verified, `--yes`-gated restore with integrity gate.
- `tests/test_backup_db.py`, `tests/test_restore_db.py` — 9 backup/restore tests.
- `tools/ui_audit.py` — isolated SQLite UI seed + Playwright screenshots.
- `tools/gold_oil_lab.py` — `--sl/--tp/--sweep` parameter sweep.
- `tools/strategy_matrix.py` — 20-pair S&D V1/V2/Adaptive replay on identical
  candles, costs, fills and exits; per-pair/regime/monthly/half JSON.
- `tools/adaptive_ab.py` — shipped mode filter versus all modes on the same
  candles and execution assumptions.
- `tools/paper_forward.py` — persistent paper runner on real public feeds,
  throwaway SQLite book, never a private client.
- `tests/test_mariadb_staging.py` — real MariaDB migrations, report and
  `mysqldump`/restore round trip (skips unless `STAGING_DATABASE_URL` is set).
- `tools/holdout_eval.py`, `docs/recovery/HOLDOUT_REPORT.md` — frozen
  9,000-bar run with a one-read 2,000-hour untouched holdout.
- `tools/portfolio_sim.py`, `docs/recovery/PORTFOLIO_SIMULATION_REPORT.md` —
  capital-constrained portfolio + aggressive-risk stress on real risk code.
- `tools/regime_research.py`, `docs/recovery/REGIME_RESEARCH.md` — ATR/volume
  bucket research; no routing rule adopted.
- `core/strategy_lifecycle.py` + admin API — persistent per-strategy
  approval/suspension/rejection registry; only APPROVED_FOR_LIVE opens real
  money, existing positions still managed.
- `core/runtime_status.py` + `/api/runtime_status` + My Bot banner — one
  honest RUNNING / PAPER_RUNNING / WAITING_SIGNAL / WAITING_MARKET_FILTER /
  BLOCKED_LIFECYCLE / BLOCKED_SAFE / STOPPED / STALE state.
- `docs/recovery/STRATEGY_MATRIX.md` — the required comparison table.
- `docs/recovery/` — full audit, evidence, layer status, checklist and report.

## Extended research integrity (post-V3 review)
- Momentum risk uses ATR from the **signal close**, never the future entry
  candle. Regression test added.
- Overlapping M1/M2/M3/H4/H5 signals are filtered through shared equity, slots,
  per-pair ownership, stop-risk, margin, exposure and drawdown guards.
- Unavailable funding is never zero-cost validated evidence: `funding_valid`,
  `validation_ok=False`, CLI exit 2.
- `tools/extended_dataset.py` built independent Binance (20p × 12,005) and
  Gate.io (20p × 9,005) datasets with 0 gaps/duplicates and a SHA-256 manifest.
  Gate funding only covers 180 days, so the 9,000-bar Gate result is
  inspection-only.
- H4 range reversion and H5 volatility expansion were tested and **REJECTED**;
  M1/M2/M3 remain rejected. `docs/recovery/EXTENDED_RESEARCH.md`.
- Staging DB password removed from docs and rotated; `.agents/skills/` added.

## Latest exit / validation fixes
- Momentum executes real OHLC stops: gap fills at the open, intrabar away from
  the stop, stop before target, entry-bar stop check. Sizing uses ATR at the
  signal close.
- Universal 24h hold replaced by pre-registered strategy-specific exits:
  M1/M2/M3 168h with trails where specified, H4 EMA20/72h, H5 trail/120h.
- Strict candle completeness and funding coverage/interval audits fail closed.
- Benchmarks: buy-hold, always-long and the real AdaptiveStrategy on the same
  independent candles.
- Adaptive/Adaptive Pro family is PAPER_ONLY: post-R03 Binance production
  −16.94 %/DD17.33 % vs Gate +89.45 %/DD11.34 %; research baseline −14.58 % /
  15.71 % vs +67.06 %/11.12 %. Unified down-only redesign rejected.
- Gold/Oil actual Gate and Binance XAU/CL are positive on both venues, still
  PAPER_ONLY.
- Point-in-time onboarding metadata added; delisted survivorship limitation
  remains explicit.
- Evidence: `EXIT_RESEARCH.md`, `ADAPTIVE_EXTENDED_VALIDATION.md`,
  `GOLD_OIL_RESEARCH.md`, `SD_UNIFIED_FAILURE_ANALYSIS.md`,
  `exit_research_summary.json`.

## Evidence (short)
- Full suite: **1147 passed, 0 skipped, 0 failed, 31 subtests**.
- MariaDB 10.11 staging: **2 passed** (real `mysqldump`/restore round trip).
- 20-pair crypto replay (3,000 × 1h, 2026-08-14 → 2026-12-02, 0.07 %/side):
  S&D V1 177 trades, −0.212 R, PF 0.73, DD −43.0 R;
  S&D V2 59 trades, −0.159 R, PF 0.77, DD −14.4 R;
  Adaptive 68 trades, +1.046 R, PF 3.38, DD −5.3 R, both halves positive.
- Corrected momentum with real stops and strategy-specific exits: no candidate
  is positive in both raw and portfolio views on both venues. All rejected.
  Exact table: `EXIT_RESEARCH.md`.
- Adaptive holdout: **+0.545 R / PF 1.90 / n=20** in the untouched oldest
  2,000 h and +0.771 R after it; full 9,000 bars +0.718 R/PF 2.32/n=86.
  V1 holdout +0.179 R then −0.281 R; V2 holdout −0.245 R.
- Adaptive stress: doubled costs +0.969 R/PF 3.06; 1,000 block-bootstrap p05
  +0.489, P(exp≤0)=0.00; all four walk-forward folds positive.
- Adaptive A/B: shipped mode filter +0.845 R / PF 2.69 / DD −4.35 R vs all
  modes +0.555 R / PF 1.93 / DD −4.89 R (8 pairs).
- Capital-constrained portfolio (mark-to-market, per-observation drawdown):
  Adaptive +139.66 %/DD −12.72 %; S&D V1 −18.23 %/DD −20.01 %; all three
  +13.50 %/DD −18.33 % with 267 drawdown-held signals. Aggressive 5 % book
  +45.66 %/DD −16.97 %; 10 % +32.10 %/DD −21.12 % → defaults unchanged.
- Gold/oil 4h breakout: XAU +10.1 R, CL +5.0 R, PAXG +36.3 R at shipped TP 6 %.
- Real public clients: 17 PASS / 0 FAIL.
- UI: 26 rendered pages, 0 overflow, 0 placeholder leakage.

## Not changed on purpose
- No strategy rule or parameter was tuned to make the replay positive.
- No `main` merge, no production deploy, no real-money order.
- `supply_demand` real-money switch and Adaptive’s Live switch remain as the
  owner left them; the evidence recommends paper-only for V1/V2 and for
  Adaptive until a forward record exists.

## Upgrade notes
```
pip install -r requirements.txt
PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q
bash deploy/update.sh          # on the server, after owner approval
bash deploy/health.sh
```
Rollback: `deploy/update.sh` prints the previous commit; `git reset --hard`
to it and re-run with `--no-pull`. Restore procedure: `docs/recovery/BACKUP_RESTORE.md`.

## Known limitations
- No production fills → exact historical loss reconstruction incomplete.
- No testnet keys → authenticated order/stop/partial-fill/reconcile BLOCKED.
- No VPS → production install/update and production restore drill BLOCKED;
  staging MariaDB passed.
- No external pen test; CSP still allows inline scripts.
- Single-process, 60 s engine cadence; no load test.
- Paper forward now runs S&D V1 + Adaptive; latest checkpoint 259 cycles /
  ~4 h 25 m, 0 entries, equity 100.0 — still not a long-term forward record.
- Load test: 250 accounts × 20 pairs = 34 s wall, p95 6.9 s, 0 errors;
  practical limit is 250 accounts/process.
- V1/V2 rejected for real money; Adaptive is paper-only until forward-proven.
