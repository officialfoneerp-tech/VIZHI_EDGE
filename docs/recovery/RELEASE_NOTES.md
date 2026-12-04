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
- `docs/recovery/` — full audit, evidence, layer status, checklist and report.

## Evidence (short)
- Full suite: **1052 passed, 17 skipped, 0 failed**.
- Crypto replay: 83 trades, 30.1 % win, **−0.272 R / trade**, PF 0.66,
  max DD −25.5 R (2026-08-14 → 2026-12-02, 8 Gate pairs).
- Gold/oil 4h breakout: XAU +10.1 R, CL +5.0 R, PAXG +36.3 R at shipped TP 6 %.
- Real public clients: 17 PASS / 0 FAIL.
- UI: 26 rendered pages, 0 overflow, 0 placeholder leakage.

## Not changed on purpose
- No strategy rule or parameter was tuned to make the replay positive.
- No `main` merge, no production deploy, no real-money order.
- `supply_demand` real-money switch and Adaptive’s Live switch remain as the
  owner left them; the evidence recommends paper-only for V1.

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
- No MariaDB here → real dump/restore BLOCKED.
- No external pen test; CSP still allows inline scripts.
- Single-process, 60 s engine cadence; no load test.
