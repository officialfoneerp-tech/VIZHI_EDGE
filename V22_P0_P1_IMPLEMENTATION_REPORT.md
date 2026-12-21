# VIZHI EDGE — V22 P0/P1 Implementation Report and P2 Gate Assessment

**Date:** 2026-12-21 (UTC) · **Branch:** `research/v22-p0-p1` (worktree
`/home/ubuntu/edge-v22`, base `a9acef2`) · **Deployed staging checkout:**
`/home/ubuntu/edge` detached at `217609c89213b613a447c8b2ef3288ca46e57294`
(only the approved monitor fix).
**Owner decisions executed:** D-V22-01 (plan adopted), D-V22-02 (monitor fix
deployed), D-V22-03 Option A (staging declared ops/testnet-only), D-V22-04
(staging mark reporting via explicit unavailable labels, never fabricated).

**Safety declaration:** no production deployment, no live/real-money orders,
no change to frozen strategies (`core/supply_demand*.py`,
`core/adaptive_strategy.py`), `config.yaml`, risk limits, paper state or
trading services; no paid API/model/credit used. Existing paper books and
monitoring continue unchanged. P2 remains deferred pending separate owner
approval.

## 1. P0 workstream results

### P0-1 — Keep mainnet paper books and monitoring running unchanged
- All eight services + `vizhi-v16-1-report.timer` active in
  `observability_check.json` and `forward_refresh_status.json`.
- No strategy/risk/config/paper-state change; the only service restart was the
  approved `vizhi-stability-monitor` (P0-4).
- Mainnet paper books unchanged: `c2_original` 18 closed / equity 996.2974,
  `c2_funding_tailwind` 8 / 959.2511, `c2_short_only` 8 / 959.2575,
  `vol_funding_tailwind` 3 / 984.5757; all health `ok`, 0 open positions,
  `funding_unresolved=0`; 37 closed trades total vs 100-trade qualification
  floor — no book qualified.

### P0-2 — Freeze new strategy/version development
- Freeze documented in the canonical ledger and this report; no new strategy,
  version, trial or experiment was run in P0/P1. Only descriptive analysis of
  existing forward trades (`market_condition_study.md`) and infrastructure
  work were performed. P2 items remain deferred.

### P0-3 — Resolve staging evidence status (CD-01, D-V22-03 Option A)
- Staging formally declared `staging_ops_testnet_only` and excluded from
  strategy evidence. No config/feed/service change.
- `tools/daily_paper_report.py` now emits `evidence_class:
  staging_ops_testnet_only`, `strategy_evidence: false`, and
  `staging_evidence_policy` text in JSON and Markdown; staging books are
  labelled as testnet operations/smoke-test evidence only.
- Evidence: `staging_all_books_audit.md` — 5 staging books, 11 closed trades
  all classified (11/11 testnet match, 10/11 mainnet; AVAX #2 TP→SL),
  `supply_demand` 0 trades/0 signals/0 funding rows, `gold_oil` two open
  XAU/USDT shorts. `STAGING_TESTNET_AUDIT_V22.md` remains the feed audit.

### P0-4 — Deploy monitor false-alert fix (CD-02, D-V22-02)
- Deployed `217609c89213b613a447c8b2ef3288ca46e57294` in `/home/ubuntu/edge`;
  only `vizhi-stability-monitor` restarted (PID 1861416 → 1944684,
  NRestarts 0, ActiveEnterTimestamp 2026-12-21 06:10:53 UTC). All seven
  trading/collector service PIDs unchanged.
- Post-deploy `tools/staging_verify.py --since "2026-12-21T06:00:00Z"`:
  `ok: true`, `critical: []`, heartbeat `age_s 1.3 ok true`, customer
  heartbeat ok, errors 0 (evidence `P0_4_MONITOR_FIX_DEPLOYMENT.md`).
- Expected one-sample `monitor_restart` alert at 06:10:58Z: `ok:false`,
  `gap_s: 386.4`, `missed_samples: 0`, `restart_detected: true`,
  `service_restarts: []`, `pid: 1944684`. Recovery sample verified in
  `P0_4_MONITOR_FIX_DEPLOYMENT.md`; historical V16.7 FAILs are preserved.
- Known consequence: restart occurred inside the current V16.7 24h window;
  the next `18:09Z` report may contain one expected `monitor_restart` sample.

### P0-5 — Fix staging mark observability (CD-03, D-V22-04)
- `core/funding_summary.py`: per open position adds `mark_price`,
  `mark_source`, `mark_status` (`ok`/`unavailable`), `unavailable_reason`;
  top-level `unavailable_reasons` list and `mark_status` (`unavailable` when
  any open position is unmarked, else `complete`). Unmarked positions yield
  `valuation: unavailable`, `unrealised_pnl: null`, `equity_mtm: null` — never
  zero or fabricated.
- `tools/daily_paper_report.py`: includes `open_book`, `unavailable_reasons`,
  `mark_status`, `valuation`; Markdown shows open positions with a real mark
  or explicit `unavailable: <reason>`; `financial_validity` separates
  explicit unavailable items from unexplained missing fields and never marks
  such a report `complete`.
- `tools/paper_report_collector.py`: `financial_validity` handles
  `unrealised`/`unrealised_pnl`, records `explicit_unavailable`,
  `explicit_unavailable_count`, `valuation_status`; explicit unavailable is
  `partial`/not complete; unexplained missing fields stay `problems`.
- Tests: `tests/test_v22_p0_evidence_integrity.py` (5 tests) + existing
  collector/stability/operations/audit suites: **102 passed** targeted.

### P0-6 — Publish one authoritative trial register and pre-registration process
- Canonical register: `docs/recovery/STRATEGY_TRIAL_LEDGER.md` (freeze and
  process adoption recorded; no historical rejection/FAIL relabelled).
- New template: `docs/recovery/EXPERIMENT_PREREGISTRATION_TEMPLATE.md`
  (trial ID, owner approval, pre-registration commit, hypothesis/mechanism,
  data manifest, costs/funding, fixed trials, gates, multiple-testing
  correction, holdout rule, kill criteria, rollback, results).
- `tools/v22_trial_register_check.py` validates template sections, canonical
  ledger/freeze phrases, 103 entries → 13 families, unique IDs, and 24 binding
  rejection IDs (including V21-T1..T4, H6, CARRY-8H/7D, SD-V1..): `ok: true`.

### P0-7 — Audit all staging strategy books
- `tools/v22_staging_books_audit.py` (read-only `mode=ro` DB) →
  `research/external_tech/evidence/v22/staging_all_books_audit.json/.md`.
- Results: 5 books (`adaptive`, `gold_oil`, `supply_demand`), 11 closed trades
  (all classified testnet/mainnet, 0 unclassified), 2 open positions.
  `gold_oil` users 2/3 open XAU/USDT SHORT since 2026-12-10 with no stored live
  mark; testnet ticker ~3661.88 vs mainnet ~3661.89 at audit time (testnet is
  the staging feed; mainnet shown only for divergence, never substituted);
  unrealised P&L explicitly unavailable.

### P0-8 — Forward monitoring cadence
- `tools/v22_forward_refresh.py`: read-only refresh of the four-book snapshot
  and v19 forward status; optional `--replay` reruns 1m replay, parity,
  funding/data audit and staging audit; `--download` fetches fresh public
  market data first. Writes `forward_refresh_status.json/.md`.
- Current refresh: all 4 books healthy, 0 open, 37/37 closed trades covered by
  parity and replay evidence, no failed commands; snapshot sha256 recorded.
  `--replay` refresh run at 2026-12-21T06:30:44Z: 5 commands (v19 monitor, 1m
  replay, parity, funding/data audit, staging audit), 0 failed, snapshot sha256
  `8da8475449cba632343b1b1f884bfd1526a27bd374439fcc651d2a8e870f46f7`.
- `tools/v22_observability_check.py`: P1-7 checks (below) → `ok: true`, 0
  critical, 0 warnings; data coverage complete for all traded pairs; execution
  replay 48 trades, 0 errors, 0 ambiguous bars, 0 gap-through-stop.

## 2. P1 infrastructure results

### P1-1/P1-2 — Data pipeline standard and reusable data-quality gate
- `tools/data_quality_gate.py` validates OHLCV schema/NaN, duplicate
  timestamps, interval alignment, missing bars, OHLC violations, non-positive
  prices, zero-volume flags; SHA-256 of every manifest file; funding JSON
  events with exchange settlement jitter tolerance (≤1 s off minute boundary,
  observed max 7 ms on Binance USD-M); cross-venue close deviation; funding
  reconciliation tolerance (default 1e-4 USD). Primary Binance USD-M datasets
  fail closed; Gate/optional venue gaps are recorded as warnings, never
  back-filled.
- Run on `research/external_tech/evidence/v22/data/dataset_manifest.json`:
  **PASS** — 19 pairs, 104 files, 223,263 rows, 0 missing bars, 0 duplicates,
  0 misaligned, 0 OHLC violations, 0 NaN rows, 0 non-positive prices,
  0 hash mismatches, 3,979 funding events, 0 misaligned/non-finite; 25
  warnings (zero-volume bars: 307 Binance / 4,175 Gate; Gate partial coverage).
  Evidence: `data_quality_gate.json/.md`.

### P1-3 — 1m execution validation
- Existing `tools/v22_replay_forward_trades.py` replays every closed forward
  trade on 1m data and explicitly reports entry delay, entry vs 1m open,
  first touch (STOP/TARGET/None), target/stop touched before recorded exit,
  MFE/MAE, exit slippage, ambiguous 1m bars and gap-through-stop. Current
  summary: 48 trades, 0 errors, 0 ambiguous bars, 0 gap-through; mainnet
  28/28 stop losses touched stop first. No 4h-only path-ordering claim is
  presented as exact; limitations documented in `FORWARD_TRADE_REPLAY_V22.md`.

### P1-4 — Pre-registration template
- Committed `docs/recovery/EXPERIMENT_PREREGISTRATION_TEMPLATE.md`; enforced
  by `tools/v22_trial_register_check.py`; required before any future trial.

### P1-5 — Statistical standard
- `tools/statistical_validation.py` (pure numpy/stdlib, no new dependencies):
  `summarize_r` (n, wins/losses, win %, expectancy R, PF, total R, max DD,
  max consecutive losses, best/worst, std, monthly distribution, long/short
  split, 1×/2×/3× cost stress); `probabilistic_sharpe_ratio` (PSR);
  `deflated_sharpe_ratio` (DSR with trial count and cross-trial Sharpe
  variance or documented conservative fallback); `benjamini_hochberg`
  (BH-FDR q=0.10 default); `probability_of_backtest_overfitting` (CSCV PBO);
  `multiple_testing_report` combining BH-FDR + DSR.
- Tests cover BH-FDR rejection counts, DSR bounds, CSCV split count, all
  standard summary fields and cost-stress ordering.

### P1-6 — Portfolio/risk study standard
- Ported internal tools into this worktree (no new dependency):
  `tools/portfolio_bootstrap.py` (calendar-bucket stationary bootstrap,
  `P(DD >= limit)`, ruin, concurrency, executability/funding cleaning),
  `tools/portfolio_mtm.py` (mark-to-market, concurrency, margin, funding,
  gaps), `tools/edge_monitor.py` (SPRT/CUSUM/Bayes sequential monitor with
  false-alarm calibration), `tools/regime_mc.py` (diagnostic only; not used to
  lower risk). Existing `tools/mc_robustness.py` (Politis–White block length,
  stationary bootstrap) reused.
- Standard recorded: no drawdown/diversification claim without matched total
  risk, calendar-bucket portfolio bootstrap, MTM cross-check, realised
  daily-P&L correlation, `P(DD >= limit)` at proposed risk, and sequential test
  with stated false-alarm rate; regime MC diagnostic only. Tests cover block
  length, compound stats, SPRT detection, book metrics and daily buckets.

### P1-7 — Observability/drift checks
- `tools/v22_observability_check.py` checks frozen-book health,
  `funding_unresolved`, parity coverage/drift for every closed trade
  (indicator, signal side, ATR distance, funding gate, exit reason/time),
  filtered funding-headwind events parity, 1m replay coverage/errors/
  ambiguous bars/gap-through, manifest data coverage/staleness per traded
  pair, staging feed label and mark status, service activity. New closed trades
  without refreshed evidence are non-silent warnings; parity drift, replay
  errors, missing required data, unresolved funding or inactive services are
  critical.
- Current result: **PASS** (`observability_check.json/.md`) — 37/37 parity and
  replay coverage, 0 drift, 0 critical/warnings, staging
  `staging_ops_testnet_only`, staging mark status `unavailable`, all services
  active.

### P1-8 — Version/evidence hygiene
- Evidence JSON/MD committed; raw caches stay in `/tmp/ve-v22` (not committed);
  manifests carry SHA-256; historical FAILs and binding rejections preserved;
  commands/test counts/limitations recorded in this report and handoffs.

## 3. Additional required research and descriptive analysis

- **Descriptive market-condition study** (`tools/v22_market_condition_study.py`
  → `market_condition_study.json/.md`): read-only join of the 37 existing
  closed forward trades to verified public Binance 4h data. No rule, filter or
  parameter was changed or evaluated. **Corrected 2026-12-21 (T0/P23):** the
  original script included the entry-time 4h bar (future close) in BTC context
  and used an over-long hold window; original artifact preserved at
  `research/external_tech/evidence/p23/V22_market_condition_study_original_non_causal.*`.
  Causal findings: all 37 entries followed a negative prior 30d BTC return;
  BTC rose during 29/37 holds (10.34 % win, −0.8394 R) vs fell 8 (75 % win,
  +0.5398 R); pair rose over hold 27 trades (0 % win, −1.0264 R) vs pair fell
  10 trades (90 % win, +0.7689 R); BTC 30d high-vol 22 trades (0 % win,
  −1.0269 R) vs low-vol 15 trades (60 % win, +0.1711 R). With n=37, all SHORT
  and one regime window, this is underpowered description only — not a decay
  claim and not a basis for a rule. P23 causal ATR-rank buckets supersede
  these 30d-median-vol labels for P2-3.
- **External research continuation** (`EXTERNAL_RESEARCH_V22.md` R26–R32):
  2025–2026 DSR/overfitting studies (Nefedov crypto factor deflation 2026;
  controlled DSR FDR study; randomized in-sample evaluation 2025), official
  Binance 2026 dynamic funding interval/mark-price docs, and 2025–2026 crypto
  momentum regime/tail papers. Synthesis: DSR/PBO/BH-FDR and real costs are
  required before any candidate; funding must come from settled history;
  crypto trend is regime/tail-dependent, matching the V22 forward finding.

## 4. Verification commands and results

```bash
cd /home/ubuntu/edge-v22
# targeted new + related suites
/home/ubuntu/edge/.venv/bin/python -m pytest -q \
  tests/test_v22_p0_evidence_integrity.py \
  tests/test_v22_p1_infrastructure.py \
  tests/test_collector_v14.py tests/test_stability_report.py \
  tests/test_v14_operations.py tests/test_chatgpt_audit_v14.py \
  tests/test_chatgpt_audit_v142.py
# full regression suite (runtime caches data/funding_schedules.json and
# data/instrument_metadata.json copied locally, untracked/gitignored)
/home/ubuntu/edge/.venv/bin/python -m pytest -q
# V22 reproducible checks
/home/ubuntu/edge/.venv/bin/python tools/v22_trial_register_check.py
/home/ubuntu/edge/.venv/bin/python tools/v22_forward_refresh.py
/home/ubuntu/edge/.venv/bin/python tools/v22_observability_check.py
/home/ubuntu/edge/.venv/bin/python tools/data_quality_gate.py \
  --manifest research/external_tech/evidence/v22/data/dataset_manifest.json \
  --json research/external_tech/evidence/v22/data_quality_gate.json \
  --md research/external_tech/evidence/v22/data_quality_gate.md
/home/ubuntu/edge/.venv/bin/python tools/v22_staging_books_audit.py
/home/ubuntu/edge/.venv/bin/python tools/v22_market_condition_study.py
```

- Targeted new/related suites: **102 passed** (new P0 5 + new P1 9 = 14 new
  tests; 88 existing related).
- New V22 tests alone: **14 passed** in 2.29s (rerun after evidence refresh).
- Full suite (`/home/ubuntu/edge/.venv/bin/python -m pytest -q`, with the
  two gitignored runtime caches `data/funding_schedules.json` and
  `data/instrument_metadata.json` copied locally): **1859 passed, 16 skipped,
  193 warnings, 31 subtests passed in 298.06s (0:04:58)**. Baseline before
  edits was 1838 passed + 7 failed from the missing local runtime caches; after
  supplying the caches the 7 passed, and 14 new tests bring the total to 1859.
- Audit: `tools/v22_p0_p1_audit.py` separate read-only verification pass →
  `INDEPENDENT_AUDIT_V22_P0P1.json/.md`: **46/46 checks PASS, 0 failed**
  (scope/frozen-file safety, evidence-claim consistency, governance, live
  deployment/recovery state).

## 5. Limitations and open items

1. Forward sample remains tiny (37 closed mainnet trades vs 100 floor); no
   strategy is qualified and no decay/edge claim is made.
2. Staging has no live mark feed; open XAU marks are reported as explicit
   `unavailable` with reasons (no fabrication). A mark feed remains an
   optional future owner-approved change.
3. Data-quality gate warnings: Gate partial coverage/zero-volume bars and
   Binance zero-volume bars are flagged; primary Binance missing/duplicate/
   OHLC/hash errors are 0. Raw market cache is in `/tmp/ve-v22`, not committed.
4. Historical 4h simulations cannot resolve intrabar ordering; 1m validation
   covers recent forward trades only.
5. Trial register may undercount pre-V22 exploratory runs (UH-07); the freeze
   and canonical process prevent further untracked runs.
6. Monitor restart falls inside the current V16.7 24h window; the next report
   may include one expected `monitor_restart` sample. Historical FAILs remain.
7. The 46-check audit is a separate read-only programmatic verification pass
   over git diff, evidence JSON, governance checker and live service state; a
   separate-agent/model review attempt was unavailable because subagents are
   restricted to the active OpenCode Go model and the task uses only free
   models. It is not an external human security audit.
8. No P2 item was started.

## 6. P2 approval gate — evidence-backed assessment

P2 items remain **DEFERRED**; separate owner approval is required for any of
them. Current evidence suggests none should start yet:

| P2 | Question | Current evidence | Trigger / recommendation |
|---|---|---|---|
| P2-1 | Forward qualification of four books | 37 closed vs 100 floor; no book near qualification; all healthy. | Wait for 100 closed or pre-registered sequential monitor alert; keep collecting prospectively. |
| P2-2 | Structural decay of C2/VOL edge? | Exact parity/execution/data clean; losses explained by rally vs all-short + small sample; no sequential-test evidence of decay. | Need sufficient forward sample and SPRT/CUSUM with stated false-alarm rate; do not infer from point estimate. |
| P2-3 | Long-side or regime-conditioned mechanism | Completed P23-REGIME investigation (`evidence/p23/P23_FINAL_REPORT.md`): 20-pair 2019–2026 unified panel, per-trade MFE/MAE/giveback/regime metrics, 5/16 primary causal regime associations, exact parity; correction plan recommendations only (NOT IMPLEMENTED). | Any correction requires new pre-registration, fresh unseen/forward data, all validation gates and owner approval; no implementation done. |
| P2-4 | Portfolio allocation/diversification | V21 T3/T4 rejected at dev; V19 matched-risk tests showed adding vol_funding lowered return/raised DD; correlations recorded; no new sample. | Wait for adequate stable samples + matched-risk portfolio bootstrap/MTM; prior rejections binding. |
| P2-5 | Cross-venue robustness / Gate microstructure | Gate coverage partial/zero-volume bars; Binance primary complete; no silent fallback. | Only with complete venue-native Gate coverage or new data source and owner approval. |
| P2-6 | Execution/live-readiness | No live/demo execution study authorized; 1m replay clean on paper; no demo fills/latency/slippage. | Only after a book qualifies on paper and owner approves demo-only study; no real-money orders. |
| P2-7 | Structural/mechanism research | Freeze in force; 103 trials/13 families already; many binding rejections. | Only a genuinely new pre-registered hypothesis with new data/mechanism and owner approval; no re-runs. |

**Recommended next owner actions:** (1) accept P0/P1 evidence; (2) keep the
strategy freeze and four mainnet paper books running unchanged; (3) schedule
periodic read-only refresh/observability checks (e.g. daily or before any
review); (4) when a book reaches the 100-trade floor or the sequential monitor
fires, decide whether to open P2-1/P2-2; (5) if staging mark observability
should become live rather than explicit-unavailable, approve a separate
read-only mark-feed change. No P2 work proceeds without explicit approval.

**Status:** P0-1..P0-8 implemented/verified; P1-1..P1-8 implemented/verified;
P2-1..P2-7 NOT STARTED (deferred at approval gate).
