# FINAL REPORT — VIZHI EDGE recovery

Branch: `recovery/production-v2` · Base: `2f95934` · Date: 2026-12-04
Workspace: `~/edge` (isolated; production untouched)

## 1. Original problems
- The bot sometimes profits for ~2 days, then loses for ~30.
- Old Adaptive, Adaptive Pro and the other strategies were not satisfactory.
- Earlier stop-loss / take-profit / indicator tweaks did not fix it.

## 2. Confirmed root causes
### Strategy edge (the dominant cause)
Independent replay of the **actual** `SupplyDemand.check_entry()` on real
Gate.io candles (8 liquid pairs × 3,000 × 1h, 2026-08-14 → 2026-12-02), shipped
fill-or-cancel rule, stop-first exits, 0.07 % per side:

| Metric | Result |
|---|---|
| Trades | 83 |
| Win rate | **30.1 %** |
| Avg win / avg loss | +1.754 R / −1.146 R (1.53:1) |
| Break-even win rate needed | **≈ 39.5 %** |
| Expectancy | **−0.272 R / trade** |
| Net / PF / max DD | **−22.6 R / 0.66 / −25.5 R** |
| Both halves | −0.249 R and −0.303 R (not one bad patch) |
| Regimes | up −3.6 R, down −10.2 R, flat −8.7 R |

The entry rule has **negative expectancy after costs**. No stop/target nudge
can fix a 30 % win rate at 1.53:1. This is a strategy failure, not a software
crash — and it is consistent with a short profitable run followed by a long
bleed.

### Software defects found and fixed
1. **Paper break-even applied after a full scan** (critical paper/live parity).
   A paper trade that reached +1R, returned through entry and then hit target
   was booked as a win while live would have stopped at ~0R. Now chronological;
   regression test added. Inactive at the shipped `breakeven_at_r: 0`, active
   for any account that enables it.
2. **Gold TP config drift** — config shipped 6 %, example/test still 10 %.
3. **SQLite raw-DATETIME crash** in `strategy_trades()` — the Admin Lab page
   silently showed no tracks on SQLite. Fixed for both SQLite and MariaDB.
4. **Duplicate take-profit method** — dead copy shadowed by the live one.
5. **Dependency advisories** — Flask, python-dotenv, cryptography bumped to
   fixed versions; OSV re-audit 0.

### Historical reconstruction — INCOMPLETE
No production fills, dumps or trade exports exist in this workspace. The exact
“+X on days 1–2, −Y on days 3–32” cannot be reconstructed and was **not
invented**. The replay is the substitute evidence and is marked as such.

## 3. Implemented fixes and additions
| Fix | File |
|---|---|
| Chronological paper break-even + persisted only for open trades | `core/supply_demand.py` |
| Gold TP 6 synced to example and tests | `config.example.yaml`, `tests/test_gold_oil.py` |
| `_iso()` for raw-SQL DATETIME on SQLite/MariaDB | `database/db_handler.py` |
| Dead duplicate TP method removed | `core/exchange_handler.py` |
| Advisory pins: Flask 3.1.3, dotenv 1.2.4, cryptography 51.0.1 | `requirements.txt` |
| Replay framework driving real strategy code | `tools/strategy_replay.py` |
| Real public-client verification | `tools/live_client_verify.py` |
| Restore tool + integrity gate | `tools/restore_db.py` |
| Backup/restore tests | `tests/test_backup_db.py`, `tests/test_restore_db.py` |
| Browser UI audit + screenshots | `tools/ui_audit.py`, `docs/recovery/screenshots/` |
| Gold/oil parameter sweep | `tools/gold_oil_lab.py` |

## 4. Before-versus-after strategy performance
- **Supply & Demand crypto:** the parity fix does not change results at
  `breakeven_at_r: 0`; it removes an optimistic bias for accounts that enable
  break-even. The rule itself was **not** tuned to make the replay positive.
  Before/after at BE 0: unchanged (83 trades, −0.272 R). With BE 1 the fixed
  accounting materially lowers paper wins (see regression test).
- **Gold & Oil:** TP 10 → 6 (2026-11-27 sweep, re-run here):
  XAU +7.9 R → **+10.1 R** (44.4 % → 52.6 % win),
  CL +9.3 R → **+5.0 R** (37.5 % → 42.9 %),
  PAXG +30.1 R → **+36.3 R** (37.0 % → 50.0 %).
  Better totals on gold/PAXG, worse on oil; sample is small (9–80 trades).
- **Adaptive:** not independently replayed in this session; no claim made.

## 5. Remaining strategy risks
- V1 is negative across both halves and every regime; 58 of 83 exits are stops.
- The gold/oil sample is short (19–21 trades on the new perps).
- Paper results are still not live fills; funding is not modelled in the
  crypto replay.
- The owner’s real-money switches for V1/Adaptive are unchanged by this work.

## 6. Test counts (executed here)
| Result | Count |
|---|---|
| PASS | **1052** |
| FAIL | **0** |
| SKIP | **17** (documented conditionals, e.g. MariaDB-only) |
| Subtests | 31 passed |
| Emulator scenario suite | 336 passed / 31 subtests |
| Security/account suite | 104 passed |
| Backup/restore | 9 passed |
| Compile / pyflakes / bandit | clean / no undefined names / 0 HIGH |

Blocked (not executed, not counted as passed):
- 8 authenticated testnet checks (Binance + Gate order placement, SL/TP,
  partial fill + cancel, position reconciliation)
- real MariaDB dump/restore and real VPS install/update
- exact historical loss reconstruction from production fills
- pixel-level visual review (vision API returned 403)

## 7. Emulator and real-client results
- **Emulator:** 336 passed / 31 subtests. Real engine against a simulated
  Gate.io APIv4 REST server through a real `ccxt.gateio` parse/sign path:
  partial fills, stops/targets, cancellation, rejection, rate limits, timeouts,
  duplicate/out-of-order replies, restart recovery, exchange reconciliation.
- **Real clients (public):** **17 PASS / 0 FAIL** — live Binance and Gate.io
  candles, closed-bar discipline, metadata, precision, min size/notional,
  clock skew (57–63 ms), rate limits.
- **Real clients (authenticated):** **8 BLOCKED** — no testnet keys. Not faked.

## 8. Thirteen production layers
| # | Layer | Verdict |
|---|---|---|
| 1 | UI & UX | PARTIAL (26 pages render, no overflow; no pixel review) |
| 2 | Backend & API | PASS |
| 3 | Database & financial integrity | PASS |
| 4 | Authentication & account isolation | PASS |
| 5 | Hosting & deployment | PARTIAL (scripts reviewed; no VPS) |
| 6 | Background jobs & trading engine | PARTIAL (risk/recovery pass; edge negative) |
| 7 | CI/CD & testing | PASS |
| 8 | Security & privacy | PASS/PARTIAL (no external pen test) |
| 9 | Rate limiting & exchange reliability | PASS |
| 10 | Caching & market-data integrity | PASS |
| 11 | Scaling & performance | PARTIAL (no load test) |
| 12 | Monitoring & logging | PASS |
| 13 | Backup, DR & rollback | PARTIAL (tools tested; MariaDB drill BLOCKED) |

## 9. Remaining owner actions
1. **Switch Supply & Demand V1 to paper-only** until a positive forward paper
   record exists after costs. The evidence does not support its current
   real-money test. (Do not enable Adaptive LIVE; it is already owner-enabled.)
2. Supply **sanitized production trade exports** so the exact loss window can
   be reconstructed and the software-vs-market split measured.
3. Provide **testnet keys + a staging MariaDB** to clear the 8 BLOCKED client
   checks and the real restore drill.
4. Have a human open `docs/recovery/screenshots/desktop-mybot.png` and
   `desktop-dashboard.png` for a final visual pass.
5. Back up `.env` and the encryption key offline; set
   `SESSION_COOKIE_SECURE=1` behind HTTPS.
6. Approve (or reject) the merge/deploy — this recovery did **not** push,
   merge or deploy.

## 10. Release readiness verdict
**Software release candidate: PASS with documented PARTIAL/BLOCKED layers.**
The application builds, the suite is green, account isolation and risk
controls are tested, the emulator and public real-client checks pass, and
deployment/restore/rollback are documented.

**Live-strategy release: FAIL / NOT VALIDATED.**
Supply & Demand V1 loses after costs in independent replay; Adaptive was not
independently validated here. A functioning application is not proof of a
profitable strategy. Keep real money off until a forward record proves it.

`UNINTENDED CHANGES = 0` on the reviewed diff; every change is listed in
`RELEASE_NOTES.md` and `WORK_PROGRESS.md`.
