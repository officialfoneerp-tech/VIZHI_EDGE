# FINAL V7 ACCEPTANCE — defect closure and staging readiness

Date: 2026-12-07 · base `73bf9d3` (V6) · no deployment, no restart, no order.

| Artefact | Commit |
|---|---|
| Research branch work | `22a1b29` (feature) → `24fb6fd` (B108 fix) |
| Staging release candidate | `release/v7-staging-candidate`: code `3d30ea8`, docs tip `4b9dabb`, on base `73bf9d3` (research tools stripped) |
| Rollback reference | `73bf9d3` |

Evidence files are under `research/external_tech/evidence/` (research branch);
the release branch carries only code, tests and `RELEASE_V7.md`.

## 1. Scope and verdict

**Locally resolvable defects: closed. Staging release candidate: prepared and
verified, not deployed.** The running engine still needs an owner restart to
activate the fixes; until then the observed CL/USDT errors and the absence of
per-user status documents are the expected pre-restart state, not new defects.

## 2. Fixes in this release

| # | Fix | Verification |
|---|---|---|
| V7-1 | **Strict venue validation everywhere**: `core/market_validation.py` distinguishes a definitive “venue does not list this symbol” (cached per venue+symbol, logged once, never requested again) from temporary network/timeout/rate-limit failures (retried). Wired into `main.fetch_market_data` (covers scan, explicit leader fetch and held-position management) and re-used by gold/oil. No cross-venue fallback exists or was added. | 5 unit tests; gold/oil skip-before-fetch; per-venue isolation (Binance “no” does not block Gate) |
| V7-2 | **Per-customer status**: `core/user_status.py` publishes `user_status:<uid>` + `user_heartbeat:<uid>` every cycle with state, strategy, paper flag, evaluated vs available markets, open trades, entries-allowed and rejection reasons. Publication failure cannot break the loop. `verify_start_stop()` independently flags positions opened after an account was disabled. | 3 tests; main imports cleanly; read-only probe `tools/user_status_probe.py` |
| V7-3 | **Funding provenance and reconciliation**: `paper_funding` gains `venue`, `venue_account`, `exchange_event_id`; signed amounts, idempotent replay, conflicting-evidence rejection and trade-ownership checks were already present and are now covered by tests. `paper_funding_reconciliation()` verifies ledger sum = equity delta, duplicate event ids and ownership. | 5 tests; staging DB copy reconciles (no rows yet) |
| V7-4 | **MTM correctness**: a candle close is now usable only after its interval ends (`price_matrix` shifts each series by its bar interval). Staleness is measured in elapsed hours and entries on a stale/absent price are refused; missing pairs are reported; the last recorded exit gets a settlement bar. | look-ahead unit test; all five books re-run |
| V7-5 | **C2 paper audit**: state/recovery, cash/equity/funding, open risk, stop geometry, equity history and health consistency checked read-only. | `tools/c2_paper_audit.py` → `evidence/c2_paper_audit_v7.json`: **ok** |
| V7-6 | **Release separation**: `release/v7-staging-candidate` removes 74 research paths (MTM/regime/meta-label/feature/trial tools, their tests and evidence); no product code imports them. | tree review; full suite on the stripped tree |

## 3. Evidence highlights (raw JSON in parentheses)

* **Market validation** — before: 1 173 `CL/USDT` failures in ~10 h (~2 per
  cycle). After: the symbol is skipped before the request, logged once, and no
  other venue is tried (`test_market_validation.py`, `test_gold_oil.py`).
* **Per-customer status** — on the *running* process no status documents exist
  yet (`evidence/user_status_v7.json`: 3 enabled accounts, no published
  status). This is the expected pre-restart state; the feature is proven by
  tests and is written at the end of each cycle by the new `main.py`.
* **Funding** — C2 paper cash delta is **+0.015340812874** and the sum of the
  five positions’ signed funding is **+0.015340812874** (exact). Staging’s
  single paper trade is CLOSED with fees 0.031895 ≈ 0.10 % of notional; its 2 h
  hold crossed no settlement, so zero funding is correct.
* **Demo** — 0 positions, 0 open orders, one signed funding credit
  +0.01017418 USDT matching the engine log exactly (`demo_funding_verify.json`).
* **C2 audit** — 5 positions, 0 closed; equity 1002.31, cash 1000.0153,
  unrealised +2.293; open risk 2.49 % of equity; stored max DD 0.1029 %
  matches the recomputed history; health.json agrees. A live-price re-mark
  differs by −2.68 USDT (0.27 %) purely from price movement since the last
  cycle, which is expected and recorded.
* **MTM (no look-ahead)** — H8 0.25 % risk: DD 0.160 (was 0.162), historical
  percentile 0.26; C2 unseen: 0.057 / 0.138 at 0.10 % / 0.25 %; Gold/Oil:
  0.007 / 0.018. Oracle: identity error 2e−15, sizing rule exact, replay gap
  −0.036398 = basis −0.008623 + order −0.027775 (`mtm_oracle_h8.json`).

## 4. Tests

| Run | Result |
|---|---|
| Full suite on the research branch (`pytest tests/ -q`) | **1 476 passed, 8 skipped** |
| Full suite on the release candidate (research tests removed) | **1 422 passed, 11 skipped** |
| The 11 release-branch skips | 8 are environment-gated disposable MariaDB tests (all executed successfully in V6); 3 need optional UI/build tooling (`node`, `tailwindcss`, `playwright`) not installed here |
| Release candidate targeted suite (`market_validation`, `user_status`, `funding_ledger`, `gold_oil`, `runtime_status`, `exchange_venue_isolation`) | **56 passed** |
| Multi-user / book isolation on the release candidate | **12 passed** |
| Rollback drill at `73bf9d3` (import `main` + `test_gold_oil`, `test_runtime_status`) | **36 passed** |
| Bandit (release-changed files) | 0 high, 0 medium (B108 fixed) |

## 5. Security and financial integrity

* No tracked secrets; the only hardcoded credential is the pre-existing
  disposable-database placeholder in `tools/ui_audit.py` (not part of the
  release branch).
* New operational tools are read-only; the funding reconciliation never writes.
* Demo credentials remain mode 600 outside git; Demo host enforcement is used
  for the signed funding probe.
* Ledger identity, idempotency, ownership isolation and equity reconciliation
  are covered by tests and by the C2/Demo evidence above.

## 6. Remaining blockers (external or post-restart)

1. **Restart required** to activate V7-1/V7-2 in the running staging engine.
   Not performed: no owner approval. Until then the legacy process keeps
   logging CL/USDT failures and has no per-user status documents.
2. **CL/USDT venue decision** is the owner’s: Binance accounts cannot trade it;
   the code now skips it safely. Trading it requires a Gate account/mapping.
3. **No per-customer heartbeat existed before this release**; the new one is
   engine-published per cycle (not a separate process). It is not independent
   of engine liveness by design; the global heartbeat remains authoritative.
4. **Staging paper funding ledger is empty** because no settlement has been
   booked for the one closed trade; the new reconciliation tool will flag a
   missing row as soon as one is crossed.

## 7. Reproduce

```bash
# research branch
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/ -q
.venv/bin/python tools/c2_paper_audit.py --json evidence/c2_audit.json
.venv/bin/python tools/funding_reconcile.py --db sqlite:////path/to/copy.db
.venv/bin/python tools/user_status_probe.py --db sqlite:////path/to/copy.db

# release candidate
cd /home/ubuntu/edge-release-v7
PYTHONPATH=.:tests /home/ubuntu/edge/.venv/bin/python -m pytest \
  tests/test_market_validation.py tests/test_user_status.py \
  tests/test_funding_ledger.py tests/test_gold_oil.py \
  tests/test_runtime_status.py tests/test_exchange_venue_isolation.py -q

# rollback drill
git worktree add /tmp/v7-rollback 73bf9d3
cd /tmp/v7-rollback && PYTHONPATH=.:tests /home/ubuntu/edge/.venv/bin/python \
  -m pytest tests/test_gold_oil.py tests/test_runtime_status.py -q
```

## 8. Sign-off

Every locally resolvable defect from the V7 brief is closed with a test or a
reconciliation artefact. The release candidate is isolated from research code
and was verified from a clean worktree. No production deployment, service
restart, real-money order or qualification change was made.
