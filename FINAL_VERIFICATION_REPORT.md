# FINAL VERIFICATION REPORT — VIZHI EDGE

Date: 2026-12-05 · Verifier: GLM 5.3 Flash (independent) · Branch `recovery/production-v2`

Three-pass verification of the audit outcome. Every claim below carries the
command that produced it and the actual outcome. Nothing is marked PASS that
was not demonstrated in this session.

## Pass 1 — Deterministic suite + artifact integrity

| Check | Command | Outcome |
|---|---|---|
| Full test suite (MariaDB staging + disposable audit schema) | `PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q` | **1325 passed / 0 failed / 31 subtests** (baseline at `c5ac7a2`: 1243 passed; the delta is the new regression + integrity tests) |
| Imported Codex regression cases | `pytest tests/test_independent_audit_cases.py -q` | **40 passed** (37 + 3 MariaDB-only), 0 failed, 0 skipped — all original assertions preserved |
| Research artifact hashes | sha256 vs `docs/recovery/research_artifact_hashes.txt` | **28 ok / 0 mismatches** |
| Gold/oil artifact regeneration | `.venv/bin/python tools/gold_oil_lab.py --cached --json` | regenerated evidence **identical** to the committed artifact (modulo timestamp) — the R05 execution fix changes no trade in the sample |
| Mutation testing | funding sign flip; order-amount round-UP mutant | both caught (5 and 7 tests respectively); mutants restored, `git diff` clean |
| Dependency consistency | `.venv/bin/python -m pip check` | **clean** (ccxt 4.5.96, cryptography 50.0.2, aligned pins) |
| Dependency vulnerability scan | pip-audit over the resolved 76-package tree | **0 known vulnerabilities** (setuptools upgraded past GHSA-xmj3-9gf7-h52w) |

## Pass 2 — Focused evidence re-verification

| Check | Method | Outcome |
|---|---|---|
| Adaptive concentration | recomputed from raw per-pair trades | +25.78 R total; top-2 (BNB +15.55, ETH +10.19) = 99.8 %; removing them → +0.04 R over 90 trades; non-overlapping segment still concentrated |
| Study overlap | window arithmetic | 32 % of the 12k trades sit inside the 3k window — not independent samples |
| Gold/Oil reproduction | `gold_oil_lab --cached` vs committed table | all 5 instruments match to 4 decimals, before AND after the R05 fix |
| Leader causality | `test_R03_…` + `test_engine_no_lookahead` (5 tests) | poisoned leader future bars do not reach the pair's decision |
| V07 enabled-vs-alive | Flask test client against `/api/my_bot` | no heartbeat → `engine_alive: False`; fresh → `True`; stale → `False`; the template renders the not-reporting state instead of "running" |
| V05/V06 MariaDB | disposable MariaDB schema (fresh `CREATE`/`ALTER`/`DROP`) | lifecycle transition persists; full risk snapshot persists and reads back |
| Secret scan | pattern grep over the final diff, each commit | clean; `.runtime/`, credentials, keys never staged |

## Pass 3 — Final suite on the final commit

Final full-suite run executed against the final committed state (see
`WORK_PROGRESS.md` for the exact SHA and timestamp recorded at completion):
same command as Pass 1, same green outcome. The one regression caught during
verification (a JS syntax error introduced by the V07 template edit, caught
by `test_ui_layout`) was fixed and the suite re-run — recorded here rather
than hidden.

## What is NOT verified (honest limits)

- No authenticated exchange keys were exercised; all execution tests run
  against emulators/fixtures.
- No external penetration test; the API probe suite is internal only.
- No human pixel-level UI review (the vision tool cannot read this
  workspace's screenshots; DOM-measured evidence stands in).
- The forward paper record has 0 entries — nothing was manufactured to fill it.
- Adaptive replay numbers were regenerated through the corrected leader join
  (R03) on 2026-12-05; the committed root and walk-forward artifacts are
  post-fix.

## Post-audit re-verification (2026-12-06)
The only open research item in `FINAL_OWNER_HANDOFF.md` — the Adaptive replay
through the corrected leader join (R03) — was rerun. Root and unseen-pair
walk-forward artifacts were regenerated, and the conclusion is unchanged
(PAPER_ONLY; fold 1 negative for every profile). Final regression after that
work: **1367 passed / 3 environment-conditional skipped / 0 failed /
31 subtests** with MariaDB staging.

## Release verdict

**HOLD deployment and live trading** (unchanged from the Codex audit).
Paper release and paper trading: ready. Research: claims corrected; all
candidates PAPER_ONLY. Full reasoning: `GLM_INDEPENDENT_AUDIT.md` §3.

## Addendum — 2026-12-05 (session recovery, Phase 2/3)

| Check | Command | Outcome |
|---|---|---|
| Full suite after exchange isolation + provenance + diagnostics | `PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q` | **1346 passed / 0 failed / 5 skipped / 31 subtests** (was 1325; +21 net) |
| Exchange isolation regression | `pytest tests/test_exchange_venue_isolation.py -q` | 7 passed — credentialless paper honours the selected venue, venue switch is held while a book is open, Gate-only symbols survive and prices are never mixed |
| Provenance regression | `pytest tests/test_exchange_provenance.py -q` | 7 passed — both columns migrate onto a pre-existing schema, rows store their venue, unknown provenance stays NULL |
| No-trade diagnostics | `pytest tests/test_no_trade_diagnostics.py tests/test_adaptive_market_filter.py -q` | 23 passed — a gate hold is never reported as starvation, a refusal never as starvation, and the CLI is run end-to-end against a real database |
| MariaDB parity for `trades.exchange` / `signal_events.exchange` | `STAGING_DATABASE_URL=... pytest tests/test_mariadb_staging.py -q` on a disposable schema | 2 passed (round trip + real mysqldump restore); disposable DB and user dropped after the run |
| T151 artefact determinism | `tools/adaptive_validate.py` re-run, compared with the committed artefacts | identical: Binance 12k baseline −14.579 %/DD 15.715 %/7 trades; Gate 3k baseline +67.061 %/DD 11.117 % |
