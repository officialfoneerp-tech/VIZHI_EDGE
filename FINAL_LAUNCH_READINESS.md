# Final launch readiness — V6 defect closure

Date: 2026-12-07 · branch `fix/v6-launch-readiness` → `research/external-tech`
Base: `7b085c0` · all changes tested in this tree; **no service restart, no
production deployment, no order**.

## 1. Verdict

**Paper/research launch: READY.** **Live-money launch: NOT READY** (and not
requested): every staging account is paper-mode with no exchange keys, the
strategies remain PAPER_ONLY/NOT QUALIFIED, and one configuration decision is
still the owner's (CL/USDT venue, §3.1).

## 2. Confirmed defects closed (details: `RESEARCH_DEFECT_LEDGER.md` D11–D18)

| ID | Defect | Evidence it is closed |
|---|---|---|
| D11 | Gold/oil requested unsupported `CL/USDT` on Binance, 2 failures per cycle | unit tests; 1 173 historical failures, 0 requests after the guard |
| D12 | H8 MTM vs replay gap −0.035510 unexplained | ledger identity 2e−15, sizing rule exact, decomposition via `tools/mtm_oracle.py` (PASS) |
| D13 | Unbounded stale forward-fill could size entries from old prices | stale/gap test; `--max-stale-hours` (6 h) and `stale_price` counter |
| D14 | Trade exiting after the last candle was dropped (67→66) | settlement-bar fix + test; Gold/Oil back to 67 |
| D15 | C2 unseen had no MTM coverage | pre-2022 cache merged; 908 trades, 22 685 bars, DD 5.7 % / 13.8 % |
| D16 | Demo funding only in a log | signed record matches log exactly; 0 positions, 0 open orders |
| D17 | `paper_funding` table unused | recorded as a low-severity reconciliation gap (C2 cash = Σ funding exactly) |
| D18 | 8 tests skipped for missing schemas | executed against disposable MariaDB; all pass |

## 3. External blockers (not resolvable in this session)

1. **CL/USDT venue decision.** `config.yaml` documents CL as Gate's WTI perp,
   but the running Binance paper accounts cannot receive it. The fix now skips
   it safely. If the owner wants CL traded, a Gate account (or a venue mapping)
   is required — no silent cross-venue routing is implemented, by rule.
2. **No per-customer heartbeat.** The engine publishes one heartbeat; per-user
   health derives from it plus lifecycle/risk state. Per-user heartbeats would
   require an engine change and are not a launch blocker for a single process.
3. **Staging paper trades do not persist funding** (`paper_funding` empty, no
   funding column on `trades`). P&L is correct at the book level (C2 cash delta
   equals funding), but per-trade funding cannot be audited from the DB.

## 4. System health snapshot (read-only, 2026-12-07 03:16 UTC)

| Check | Result |
|---|---|
| `vizhi-c2-paper` | active, 178 cycles, last cycle 9.9 s, heartbeat < 1 min, `error=null` |
| C2 paper book | 5 open positions, 0 closed, equity 1002.31, cash 1000.0153, max DD 0.103 % |
| C2 funding | every position `funding_missing=false`; Σ funding = +0.015341 = cash − start (exact) |
| `vizhi-staging-engine` | active, heartbeat < 1 min, 500 eligible / 547 scanned pairs, dry-run true |
| `vizhi-staging-web` | active |
| Staging book | 3 users, 5 subscriptions, 1 paper trade CLOSED (fees 0.0319), 0 open |
| Entry diagnostics | `account_cannot_enter` only (2 adaptive, 2 S&D, 1 gold/oil); no silent rejection |

## 5. Financial integrity

* **C2 paper**: `cash − start_equity = 0.015341` equals the sum of the five
  positions' `funding` fields to 1e−6. With zero closed trades, no other cash
  movement is possible.
* **Staging paper trade**: SHORT 71.727 @ 0.4377, stop 0.45164, P&L −1.0319,
  fees 0.031895 ≈ 0.10 % of ~$31.4 notional (taker 0.05 % × 2). Arithmetic is
  consistent with the configured cost model; no funding settlement fell inside
  the 2 h hold.
* **Demo account**: no positions, no open orders; one signed funding credit
  (+0.01017418 USDT) exactly matches the engine's funding log entry.
* **Isolation**: zero stored exchange keys in the staging DB; all accounts are
  paper; per-user risk settings distinct (2.0 %/3 slots, 1.6 %/2, 3.0 %/4);
  every trade carries `user_id`.

## 6. Security audit (independent pass)

| Check | Result |
|---|---|
| Tracked secrets | none. Only a pre-existing placeholder password in `tools/ui_audit.py` (disposable demo DB, not imported by services) |
| Demo credentials | `~/.config/vizhi-edge/binance-demo.env`, mode 600, outside git |
| Demo verification script | read-only calls only (balance/positions/orders/trades/income), Demo host enforced by `guard_requests` |
| New DB code | read-only SQLite URIs; no INSERT/UPDATE/DELETE in new tools |
| Bandit (changed files) | 0 high, 0 medium; B110 low `except: pass` pre-existing in `core/gold_oil.py` |
| Untrusted input | symbol validation fail-closed; candle loader de-duplicates and bounds staleness |

## 7. Deployment readiness

| Item | State |
|---|---|
| Code on a branch, tests green | **yes** (`fix/v6-launch-readiness`, 1 461 passed + all skips executed) |
| Backward compatibility | `candles()` still returns the same DataFrame for supported pairs; no schema or config change |
| Rollback | revert the branch merge (single commit) — no data migration involved |
| Service restart needed for D11 | yes, but **not performed** by this session (rule). The running process keeps its old module; a future restart picks the fix |
| Live trading gates | untouched: paper_mode all users, no keys, PAPER_ONLY strategies |
| Monitoring | funding log, health.json, heartbeat, Demo reconciliation script available on demand |

## 8. Evidence index

* `research/external_tech/evidence/mtm_*.json` — MTM risk incl. C2 unseen
* `research/external_tech/evidence/mtm_oracle_h8.json` — reconciliation oracle
* `research/external_tech/evidence/demo_funding_verify.json` — Demo funding/positions
* `research/external_tech/evidence/customer_runtime_v6.json` — users, risk, heartbeat, start/stop
* `/tmp/ve/full_suite_v6.log` — full regression log (not committed)
* `RESEARCH_DEFECT_LEDGER.md` D11–D18 · `INTEGRATION_BENCHMARKS.md` §B11

## 9. Sign-off

All locally resolvable confirmed defects are closed. The three remaining items
are external decisions or observability gaps, listed in §3 with reproduction
and impact. No production deployment, real-money order, forced trade or
qualification change was made.
