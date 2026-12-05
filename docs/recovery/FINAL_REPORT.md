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
| Net / PF / max DD | **−22.6 R / 0.66 / −21.5 R** |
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
6. **No account-level drawdown hold** — the daily loss limit could not see a
   slow month-long bleed. Added `risk.max_drawdown_percent: 15` (peak-to-
   trough, entries only, fails closed). Wired into both real live entry checks
   and all paper books; 5 regression tests.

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
| Strategy comparison matrix (20 pairs) | `tools/strategy_matrix.py`, `STRATEGY_MATRIX.md` |
| Adaptive mode A/B | `tools/adaptive_ab.py` |
| Persistent paper forward runner | `tools/paper_forward.py` |
| MariaDB staging integration tests | `tests/test_mariadb_staging.py` |
| Peak-to-trough drawdown hold | `core/user_runtime.py`, `main.py`, configs |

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
- **Adaptive (20 pairs, same costs):** 68 trades, **58.8 % win**, **+1.046 R**,
  +71.1 R, PF **3.38**, max DD **−5.3 R**; first half +39.0 R, second +32.1 R;
  up +39.4 R, down +31.7 R. The shipped entry-mode filter is a measured
  improvement over all-modes on the same 8 pairs (30 trades, +0.845 R, PF 2.69,
  DD −4.35 R vs 39 trades, +0.555 R, PF 1.93, DD −4.89 R). This is replay
  evidence, **not** a live or long-term forward result.
- **S&D V2 (20 pairs):** 59 trades, 37.3 % win, **−0.159 R**, PF 0.77, DD
  −14.4 R; first half +0.5 R, second −9.9 R. Rejected for real money.
- **Funding costs are now charged per trade** from Gate.io settled rates.
  Over V1's 177 trades funding is +0.043 R in aggregate; it does not rescue
  any row.
- **Longer 8-pair × 5,000-bar extension:** V1 −0.211 R (both halves negative),
  V2 +0.025 R (first half −0.280 R, second +0.329 R — unstable), Adaptive
  +0.983 R (first +1.476 R, second +0.509 R — both positive).
- **9,000-bar extension + untouched 2,000-hour holdout:** V1 −0.180 R
  (holdout +0.179 R then after −0.281 R), V2 −0.181 R (holdout −0.245 R),
  Adaptive **+0.718 R/PF 2.32** (holdout **+0.545 R/PF 1.90**, after +0.771 R).
  Rules were frozen before the holdout read. `HOLDOUT_REPORT.md`.
- **S&D repair experiments:** entry-at-near, TP 1.5/3.0, stop 0.5, ADX 20,
  zone-score 65, trend EMA 100, long-only and combinations. The only positive
  full-window variants reverse in the second half; none is robust. **No rule
  was adopted.** Adaptive's ADX threshold 35 beats 30 and 25 on expectancy/PF,
  so the low frequency is the filter working as designed.
- **S&D Unified candidate:** 8p × 5,000: 45 trades, +0.048 R/PF 1.078,
  first half −0.035 R, second +0.128 R, doubled cost **−0.087 R/PF 0.877** —
  **REJECTED**, not registered or routed.
- **VIZHI Momentum M1/M2/M3 (corrected):** the earlier run used ATR from the
  future entry candle and ignored shared-capital ownership, so those numbers
  are invalid. With real OHLC stops, strategy-specific exits and shared
  ownership, M1 is positive raw only on Gate but portfolio-negative; M2 is
  −15.58 % Gate / +14.42 % Binance; M3 is −3.91 % Gate / +7.37 % Binance. No
  result is stable across venues. **All rejected.** See `EXIT_RESEARCH.md`.
- **H4 range reversion / H5 volatility expansion:** H4 flips sign by venue and
  by raw-versus-portfolio view; H5 is negative on both venues. Both
  **rejected**; nothing registered, routed or paper-promoted.
- **Independent data:** 20 Binance pairs × 12,005 1h bars and 20 Gate pairs ×
  9,005 1h bars, 0 gaps, 0 duplicates, SHA-256 manifest. Gate funding only
  covers 180 days, so the 9,000-bar Gate run is inspection-only; the 3,000-bar
  Gate and 12,000-bar Binance runs are validated.
- Full table: `docs/recovery/STRATEGY_MATRIX.md`; experiments:
  `STRATEGY_ENGINEERING.md`; trial ledger: `STRATEGY_TRIAL_LEDGER.md`.

## 5. Remaining strategy risks
- V1 is negative across both halves and every regime; the 20-pair replay has
  177 trades, −37.5 R, −43.0 R max drawdown, 15 consecutive losses.
- V2 is negative overall and unstable between halves.
- Adaptive is positive in replay (86 trades over 9,000 bars, +0.718 R/PF 2.32)
  and in the frozen holdout (+0.545 R/PF 1.90, n=20), but 20 holdout trades is
  a small sample and the live forward record has zero entries in the short run
  because BTC ADX 32.9 < 35. Not proven live.
- S&D Unified and all three momentum candidates failed the pre-registered
  doubled-cost / PF gates. Nothing was promoted because a backtest was not
  attractive enough.
- The gold/oil sample is short (19–21 trades on the new perps).
- Paper results are still not live fills; funding is now modelled from
  Gate.io settled rates.
- The owner’s real-money switches for V1/Adaptive are unchanged by this work.

## 6. Lifecycle + status controls (new)
- `core/strategy_lifecycle.py` persists per-strategy state in DB
  `meta.strategy_lifecycle_v1`; only `APPROVED_FOR_LIVE` permits new real-money
  entries. Engine checks every cycle; existing positions are still managed.
- Admin `GET/POST /api/strategy_lifecycle`; promotion requires reason +
  `confirm == strategy`.
- `core/runtime_status.py` + `/api/runtime_status` exposes one honest state
  (`RUNNING`, `PAPER_RUNNING`, `WAITING_SIGNAL`, `WAITING_MARKET_FILTER`,
  `BLOCKED_LIFECYCLE`, `BLOCKED_SAFE`, `STOPPED`, `STALE`, ...). The My Bot page
  shows it; it no longer equates heartbeat with RUNNING.
- Capital-constrained portfolio simulator (mark-to-market, per-observation
  drawdown): Adaptive **+139.66 % / DD −12.72 %**; S&D V1 **−18.23 % /
  DD −20.01 %**; all three **+13.50 % / DD −18.33 %** with 267 signals held by
  the drawdown guard. Aggressive 5 % book **+45.66 % / DD −16.97 %**; 10 %
  **+32.10 % / DD −21.12 %** — still not robust; defaults unchanged.
- Regime research: no routing rule adopted (Adaptive high-ATR +1.294 R but n=50,
  small sample; V1/V2 have no stable bucket).

## 7. Test counts (executed here)
| Result | Count |
|---|---|
| PASS | **1147** |
| FAIL | **0** |
| SKIP | **0** with `STAGING_DATABASE_URL` set (2 conditional skips only when it is unset) |
| Subtests | 31 passed |
| Emulator scenario suite | 336 passed / 31 subtests |
| Security/account suite | 104 passed |
| Backup/restore | 9 passed |
| MariaDB staging integration | 2 passed against real MariaDB 10.11 |
| Drawdown guard | 5 passed |
| Load-test guard | 4 passed |
| Funding-cost guard | 4 passed |
| Compile / pyflakes / bandit | clean / no undefined names / 0 HIGH |

Blocked (not executed, not counted as passed):
- 8 authenticated testnet checks (Binance + Gate order placement, SL/TP,
  partial fill + cancel, position reconciliation)
- real VPS install/update
- exact historical loss reconstruction from production fills
- pixel-level visual review (vision API returned 403)

## 8. Emulator and real-client results
- **Emulator:** 336 passed / 31 subtests. Real engine against a simulated
  Gate.io APIv4 REST server through a real `ccxt.gateio` parse/sign path:
  partial fills, stops/targets, cancellation, rejection, rate limits, timeouts,
  duplicate/out-of-order replies, restart recovery, exchange reconciliation.
- **Real clients (public):** **17 PASS / 0 FAIL** — live Binance and Gate.io
  candles, closed-bar discipline, metadata, precision, min size/notional,
  clock skew (57–63 ms), rate limits.
- **Real clients (authenticated):** **8 BLOCKED** — no testnet keys. Not faked.
- **MariaDB 10.11 staging:** installed, isolated `vizhi_edge_staging`
  database; migrations, users/settings/trades/signals, `strategy_trades`,
  `get_full_report`, paper equity, real `mysqldump` → restore round trip:
  **2 passed**. Credentials only in a temporary 0600 defaults file.
- **Persistent paper forward:** `tools/paper_forward.py` on live Gate/Binance
  public feeds with a throwaway SQLite book, now running **both S&D V1 and
  Adaptive**. Latest checkpoint **390 cycles / ~6 h 38 m**, no entries, equity 100.0 for both
  books. Adaptive is currently filtered out by BTC ADX 32.9 < 35. Duration is
  reported honestly; it is not a long-term forward test.
- **Load/concurrency:** 100 accounts × 20 pairs: 10.1 s wall, p95 scan 2.57 s,
  0 errors. 250 accounts × 20 pairs: 34.0 s wall, p95 6.87 s, 0 errors, 0
  failed writes; practical limit **250 accounts/process**. See
  `LOAD_TEST_REPORT.md`.

## 9. Thirteen production layers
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
| 11 | Scaling & performance | PASS up to 250 accounts/process (measured, MariaDB staging) |
| 12 | Monitoring & logging | PASS |
| 13 | Backup, DR & rollback | PASS/PARTIAL (tools + real MariaDB round trip tested; VPS and key escrow owner action) |

## 10. Extended research integrity (2026-12-04)

- Momentum risk is now sized from ATR at the **signal close**; the future entry
  candle can no longer set position size. Regression test added.
- Raw momentum signals are filtered through shared equity, max open positions,
  per-pair ownership, stop-risk, margin, exposure and drawdown guards; raw and
  portfolio results are reported separately.
- Missing funding is no longer free: unavailable/empty funding sets
  `funding_valid=False`, `validation_ok=False` and the CLI exits 2.
- Two independent datasets were built (`tools/extended_dataset.py`): Binance
  20 pairs × 12,005 1h bars (2025-07-22 → 2026-12-04) and Gate.io 20 pairs ×
  9,005 1h bars (2025-11-24 → 2026-12-04), 0 gaps and 0 duplicates. Gate's
  public funding endpoint only covers 180 days, so its 9,000-bar result is
  inspection-only; the 3,000-bar Gate and 12,000-bar Binance runs have complete
  funding.
- Corrected conclusions: M1/M2/M3 all rejected; H4 rejected (sign unstable);
  H5 rejected (negative both venues). No new rule was adopted.
- The hardcoded staging DB password was removed from documentation and the
  staging MariaDB credential was rotated; the staging tests pass with the new
  unrecorded password.
- Reusable project skills were added under `.agents/skills/`.
- Full suite after these changes: **1147 passed / 0 skipped / 0 failed /
  31 subtests**.

## 11. Remaining owner actions
1. **Use the reusable project skills** in `.agents/skills/` for research,
   release verification and paper-forward runs.
2. **Switch Supply & Demand V1 and V2 to paper-only** — the 20-pair replay
   rejects both. Keep Adaptive paper-only too until its forward record has
   enough elapsed time and trades; do not treat this replay as live proof.
3. Supply **sanitized production trade exports** so the exact loss window can
   be reconstructed and the software-vs-market split measured.
4. Provide **testnet keys + a staging MariaDB** to clear the 8 BLOCKED client
   checks and the real restore drill.
5. Have a human open `docs/recovery/screenshots/desktop-mybot.png` and
   `desktop-dashboard.png` for a final visual pass.
6. Back up `.env` and the encryption key offline; set
   `SESSION_COOKIE_SECURE=1` behind HTTPS.
7. Approve (or reject) the merge/deploy — this recovery did **not** push,
   merge or deploy.

## 12. Release readiness verdict
**Software release candidate: PASS with documented PARTIAL/BLOCKED layers.**
The application builds, the suite is green, account isolation and risk
controls are tested, the emulator and public real-client checks pass, and
deployment/restore/rollback are documented.

**Live-strategy release: FAIL / NOT VALIDATED.**
Supply & Demand V1 and V2 are not repaired: V1 is negative in every robust
cut, V2 is unstable across halves/regimes. Adaptive is positive in replay
(+1.040 R, PF 3.35 on 20 pairs; +0.983 R on the 5,000-bar extension, both
halves positive), but a short, trade-free forward run is not proof. A functioning application is not proof of a profitable strategy. Keep
real money off until a forward record proves it.

`UNINTENDED CHANGES = 0` on the reviewed diff; every change is listed in
`RELEASE_NOTES.md` and `WORK_PROGRESS.md`.


## 13. Latest exit / independent validation (2026-12-04)
- Momentum now executes real OHLC stops (gap at open, stop before target),
  sizes from signal-time ATR and uses pre-registered strategy-specific exits
  instead of a universal 24h hold. Missing/gapped candles and missing funding
  fail closed.
- Independent Binance 8×12,000 and Gate 8×3,000 runs: M1/M2/M3/H4/H5 do not
  produce a consistent positive portfolio. All **REJECTED**. Full tables:
  `EXIT_RESEARCH.md`.
- Adaptive / Adaptive Pro family: post-R03 Binance production 3 % portfolio
  **−16.94 %/DD17.33 %**; research baseline 2 % −14.58 %/DD15.71 %. Gate 3 %
  +89.45 %/DD11.34 %, baseline +67.06 %/DD11.12 %. Identical 3k windows are
  positive on both. Root cause: early 2025 drawdown cluster held 118 later
  signals that averaged +0.2927R. Diagnostic 0.5 % risk / 3 slots
  +9.62 %/DD8.40 %, not promoted. Venue/window instability → **PAPER_ONLY**
  (`ADAPTIVE_EXTENDED_VALIDATION.md`, `ADAPTIVE_ROOT_CAUSE.md`).
- Gold/Oil actual Gate and Binance XAU/CL: XAU +0.532/+0.338R and CL
  +0.239/+0.181R, both venues positive; small samples → **PAPER_ONLY**
  (`GOLD_OIL_RESEARCH.md`).
- Supply & Demand Unified down-regime redesign tested on independent data and
  rejected; down-only was worse (`SD_UNIFIED_FAILURE_ANALYSIS.md`).
- Point-in-time listing metadata added (`universe_audit.py`); delisted
  survivorship remains explicit. Dataset hashes corrected.
- Full suite after the changes: **1147 passed / 0 skipped / 0 failed /
  31 subtests**. No production change, no merge, no deploy, no real-money order.

## 14. V3.1 risk-profile / walk-forward / rejection milestone (2026-12-04)
- **Risk budgets are now explicit and versioned** (`core/risk_profiles.py`):
  production (live 3 % / 5 slots → 3 effective) is a different named budget
  from the frozen research baselines (2 %/5, 0.5 %/3). Paper-forward runs three
  isolated books and labels each one.
- **A mislabelling defect was found and fixed:** the root-cause tool ran its
  "production" scenario on the research default because it never passed the
  config. Post-R03 production 12k Binance: **−16.94 % / DD 17.33 %**; research
  baseline −14.58 % / 15.71 %. Also documented: the 15 % drawdown hold gates
  entries and does not liquidate, so MTM drawdown can exceed it.
- **Genuine walk-forward on an unseen universe** (12 Binance perps outside the
  design set, 4 contiguous windows): fold 1 is **negative for every profile**.
  Conservative 0.5 %/3 is the steadiest (+1.9/+10.8/+12.1 % in folds 2–4,
  worst DD 12.20 %) but still fails the all-folds-positive gate → Adaptive
  stays **PAPER_ONLY**.
- **Small-account minimums verified:** a $10 Binance book at 0.5 % risk fills
  only 5/32 pair/stop combinations, Gate.io 24/32. `MIN_ORDER_AUDIT.md`.
- **Confirmed-rejection-after-zone-tap S&D rejected:** Binance −0.3551 R /
  PF 0.345 and Gate −0.3166 R / PF 0.409 on independent 8×3k. Consistent
  negative on both venues, so it is not "unstable", it is simply worse.
- **Gold/Oil extended** with quarterly stability; still PAPER_ONLY (small n).
- **Paper-forward verified:** alive, 70 cycles / 4,267 s, three isolated books,
  0 errors, 0 entries, equity 100.0. No local trading records were altered.
- **Full suite:** **1166 passed / 0 skipped / 0 failed / 31 subtests** on real
  MariaDB 10.11 staging. `UNINTENDED CHANGES = 0`; no production change, no
  merge, no deploy, no real-money order.

**Live-strategy verdict unchanged: FAIL / NOT VALIDATED.** Adaptive has the
only positive replay and holdout evidence, but no completed forward record and
a negative first walk-forward fold. Real money stays off.
