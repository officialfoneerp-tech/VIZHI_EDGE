# TASK LEDGER — every discovered task / defect

Status: TODO · DOING · DONE · BLOCKED
Severity: Critical · High · Medium · Low · Info

| ID | Task / defect | Severity | Status | Verification |
|---|---|---|---|---|
| T0 | Verify workspace, origin, branch, clean tree | Info | DONE | `pwd`, `git status`, `git remote -v` |
| T1 | Install isolated venv + requirements | Info | DONE | imports of flask, ccxt, pandas, sqlalchemy |
| T2 | Baseline full suite | Info | DONE | 1037 passed / 3 failed / 18 skipped |
| T3 | Audit tree, 13 layers, strategy registry | High | DONE | `ARCHITECTURE_AUDIT.md` |
| T4 | D1 gold TP config drift 6 vs 10 | High | DONE | example + test synced; suite green |
| T5 | D2 paper break-even scan-only | Critical | DONE | chronological fix + 2 tests |
| T6 | D3 duplicate TP method | Medium | DONE | dead copy removed; suite green |
| T7 | D4 SQLite raw DATETIME crash | High | DONE | `_iso()` + 2 tests |
| T8 | Dependency advisories (Flask/dotenv/cryptography) | High | DONE | pins bumped; OSV 0 |
| T9 | Crypto replay framework | High | DONE | `tools/strategy_replay.py` |
| T10 | Crypto 8-pair replay + regime/half split | High | DONE | `BACKTEST_RESULTS.md` |
| T11 | Gold/oil TP sweep + config rationale | Medium | DONE | `backtest_gold_oil_sweep.txt` |
| T12 | Real public-client verification | High | DONE | 17 PASS / 0 FAIL JSON |
| T13 | Authenticated testnet checks | High | BLOCKED | no testnet keys |
| T14 | Emulator coverage audit | High | DONE | 336 passed / 31 subtests |
| T15 | Risk control audit | High | DONE | `RISK_AUDIT.md` |
| T16 | UI browser audit + screenshots | High | DONE | 26 pages, 0 overflow |
| T17 | Pixel-level visual review | Medium | BLOCKED | vision API 403 |
| T18 | Security audit + static analysis | High | DONE | `SECURITY_AUDIT.md`, bandit 0 HIGH |
| T19 | Backup/restore tools + tests | High | DONE | 9 tests |
| T20 | Real MariaDB restore drill | High | DONE | MariaDB 10.11 staging + real dump/restore (2 tests) |
| T21 | Deployment/rollback scripts review | High | DONE | `bash -n`, nginx sim tests |
| T22 | Real VPS install/update | High | BLOCKED | no VPS/SSH |
| T23 | Historical trade-export reconstruction | High | BLOCKED | no fills in workspace |
| T24 | V1/V2 real-money live decision | Critical | OPEN | 20-pair replay negative; owner must switch off |
| T25 | Final full regression | High | DONE | 1084 passed / 0 skipped / 0 failed / 31 subtests with `STAGING_DATABASE_URL` |
| T26 | Release package + docs | High | DONE | `docs/recovery/*`, JSON, screenshots |
| T27 | Commit verified changes | High | DONE | see `WORK_PROGRESS.md` |
| T28 | Push / merge / production deploy | Critical | BLOCKED | requires owner approval |
| T29 | 20-pair strategy matrix vs original baselines | High | DONE | `STRATEGY_MATRIX.md`; V1/V2 reject, Adaptive paper candidate |
| T30 | Adaptive mode-filter A/B | High | DONE | 8-pair A/B; +0.845R vs +0.555R, DD −4.35R vs −4.89R |
| T31 | Peak-to-trough drawdown hold | High | DONE | `risk.max_drawdown_percent` + 5 tests |
| T32 | Persistent paper forward runner | High | DONE (short run) | live public feeds, ~53 min / 53 cycles, 0 trades; not long-term |
| T33 | Two independent final audits | High | DONE | `FINAL_AUDIT_1.md` (release), `FINAL_AUDIT_2.md` (strategy/risk) |
| T34 | Push recovery branch to GitHub | High | DONE | `recovery/production-v2`, secret scan clean |
| T35 | Real concurrency/load test | High | DONE | 250 accounts × 20 pairs, 0 errors; `LOAD_TEST_REPORT.md` |
| T36 | Adaptive paper forward book | High | DONE (short run) | S&D V1 + Adaptive runner; ~3 adaptive cycles, 0 trades |
| T37 | Re-run final suite after load-test work | High | DONE | 1084 passed / 0 skipped / 0 failed |
| T38 | Fresh OSV dependency re-audit | High | DONE | 14 pinned packages, 0 advisories (`osv_result.json`) |
| T39 | Include funding costs in replay | High | DONE | `load_funding`/`funding_cost_r` + 4 tests; 375 events/pair |
| T40 | 5,000-bar extension | High | DONE | 8 pairs: V1 −0.211R, V2 +0.025R unstable, Adaptive +0.983R both halves |
| T41 | S&D V1/V2 live-rule sweep | High | DONE | `sd_sweep.py`; no robust positive variant, nothing adopted |
| T42 | Adaptive low-frequency diagnosis | High | DONE | 80 setups, 55 ADX-blocked, 24 allowed; ADX 35 best expectancy/PF |
| T43 | Research evidence pack | High | DONE | `RESEARCH_EVIDENCE.md`, `STRATEGY_DISPOSITION.md`, `STRATEGY_VALIDATION_MATRIX.md`, `ADAPTIVE_ENGINE_DESIGN.md`, `PORTFOLIO_RISK_REPORT.md`, `FORWARD_TEST_REPORT.md`, `SYSTEM_STATUS_AUDIT.md` |
| T44 | Automated replay-integrity tests | High | DONE | `test_replay_integrity` 2 passed (causality, stop-first) |
| T45 | Independent trend-continuation candidate | High | DONE | 20-pair −0.056R / 5k −0.191R; **REJECTED**, not registered |
| T46 | Final suite after evidence work | High | DONE | 1086 passed / 0 skipped / 0 failed |
| T47 | Capital-constrained portfolio simulator on real risk interfaces | High | DONE | `tools/portfolio_sim.py` + 8 tests; MTM + per-observation DD: Adaptive +139.66 %/DD −12.72 %, V1 −18.23 %, all +13.50 % |
| T48 | Longer 9,000-bar data + genuinely untouched holdout | High | DONE | 8 pairs; frozen rules; Adaptive holdout +0.545 R/PF 1.90 (n=20), V1 +0.179 R then −0.281 R, V2 −0.245 R; `HOLDOUT_REPORT.md` |
| T49 | Adaptive doubled-cost, block-bootstrap, walk-forward stress | High | DONE | 1,000 bootstraps: +0.969 R, p05 +0.489, P(exp≤0)=0.00; all folds positive; `STRESS_TEST_REPORT.md` |
| T50 | Market-regime / routing research | High | DONE | `tools/regime_research.py`; no rule adopted (Adaptive high-ATR +1.294 R n=50; V1/V2 no stable bucket); `REGIME_RESEARCH.md` |
| T51 | Persistent strategy lifecycle registry + controls | High | DONE | `core/strategy_lifecycle.py` DB meta, 8 tests; admin GET/POST API; promotion needs reason+confirm |
| T52 | Enforce rejected-strategy entries while managing existing positions | High | DONE | `main.py` per-cycle lifecycle gate; `tests/test_legacy_strategy_attribution.py`; existing positions untouched |
| T53 | Legacy V2→V1 routing / honest attribution | High | DONE | alias + engine-set tests; historical rows never relabelled; `STRATEGY_DISPOSITION.md` |
| T54 | Aggressive risk-default portfolio stress | High | DONE | 5 % book +45.66 %/DD −16.97 %; 10 % +32.10 %/DD −21.12 %; not robust; defaults unchanged |
| T55 | Honest runtime/market/strategy/blocker status API + dashboard | High | DONE | `core/runtime_status.py` + 8 tests; `/api/runtime_status`; My Bot banner; published Adaptive ADX |
| T56 | 9,000-bar replay integrity + holdout bug regression | High | DONE | `tests/test_holdout_eval.py` (2), holdout no-trade crash fixed |
| T57 | Final full regression after T47–T56 | High | DONE | see below |
| T58 | Commit/push verified milestone | High | DONE | branch only; no main merge/deploy |
| T59 | Portfolio max drawdown per observation + simultaneous-close ordering | Critical | DONE | rewritten simulator; 8 tests |
| T60 | Mark-to-market equity, unrealized P&L, shared margin, drawdown guards | High | DONE | `candles` mode + guards; results recalculated |
| T61 | Recalculate portfolio results after simulator correction | High | DONE | Adaptive +139.66 %/DD −12.72 %; S&D V1 −18.23 %; all +13.50 %; JSON updated |
| T62 | Runtime status cannot be healthy without valid heartbeat | High | DONE | 13 tests: missing/invalid/future/stale |
| T63 | Report actual risk-entry restrictions | High | DONE | engine publishes `entry_risk:*`; BLOCKED_RISK; 13 tests |
| T64 | Version-bound evidence + mandatory gates + owner-only promotion | Critical | DONE | 11 lifecycle tests |
| T65 | Concurrency-safe lifecycle transition | High | DONE | SQL compare-and-set + stale-writer test |
| T66 | Legacy routing + pending cancellation + position management after suspension | Critical | DONE | 4 suspension tests + alias/engine-set tests |
| T67 | Full regression after independent-review fixes | High | DONE | 1136 passed / 0 failed / 0 skipped / 31 subtests |
| T68 | Candle open-time vs close-time mark alignment | Critical | DONE | availability = open_time + bar; no-lookahead test |
| T69 | Missing/incomplete candles cannot validate results | Critical | DONE | `validation_ok`/`data_errors`; CLI exit 2; test |
| T70 | Risk-state freshness fails closed | High | DONE | `published_at`, 180 s max; missing/stale tests |
| T71 | Approval evidence bound to code/config SHA + artifact SHA | Critical | DONE | `code_sha256`, `config_sha256`, artifact hash checks; 13 tests |
| T72 | Recalculate portfolio after open-time shift | High | DONE | Adaptive +139.66 %/DD −12.72 %; V1 −18.23 %; all +13.50 % |
| T73 | UI + MariaDB staging re-verification | High | DONE | 26 pages/0 problems; MariaDB 2 passed |
| T74 | Final full regression after hardening | High | DONE | 1136 passed / 0 failed / 0 skipped / 31 subtests |
| T75 | Consolidated Supply & Demand Unified candidate | High | DONE | `core/supply_demand_unified.py`; 8p5k +0.048R/PF1.08, first half negative, doubled cost negative → REJECTED |
| T76 | VIZHI Momentum M1/M2/M3 bounded research | High | DONE | `tools/momentum_lab.py`; all fail PF/doubled-cost gates → REJECTED |
| T77 | Approval invalidated by code/config change | Critical | DONE | stored code/config SHA; engine/status verify; regression test |
| T78 | Risk-state freshness fails closed | High | DONE | `published_at` required, ≤180s; missing/stale/future tests |
| T79 | Data completeness/manifest + hashes | High | DONE | `DATASET_MANIFEST.md`; SHA-256 artifacts |
| T80 | V3 UI/staging/full verification | High | DONE | 26 pages/0 problems; MariaDB 2 passed; 1136 passed / 0 failed |
| T81 | Strategy trial ledger + master plan + review handoff | High | DONE | `STRATEGY_MASTER_PLAN_V3.md`, `STRATEGY_TRIAL_LEDGER.md`, `MODEL_REVIEW_HANDOFF.md` |
| T82 | Commit/push V3 verified milestone + package | High | DONE | branch only; no merge/deploy |

| T83 | Momentum signal-time ATR sizing | Critical | DONE | `_trade(signal_row,...)`; regression test |
| T84 | Realistic overlapping M1 ownership | Critical | DONE | raw signals filtered by `portfolio_sim`; shared capital/slots/margin/exposure |
| T85 | Funding cannot silently be zero | Critical | DONE | `funding_valid`, `validation_ok=False`, CLI exit 2 |
| T86 | Independent Binance + Gate datasets, 20 pairs, multiple cycles | High | DONE | 12,005 Binance / 9,005 Gate bars, 0 gaps/dups, SHA-256 manifest |
| T87 | H4 range reversion + H5 volatility expansion bounded tests | High | DONE | both REJECTED; `EXTENDED_RESEARCH.md` |
| T88 | Remove/rotate staging credentials | Critical | DONE | docs redacted; live MariaDB staging password rotated; tests pass |
| T89 | Reusable project skills | High | DONE | `.agents/skills/vizhi-research`, `vizhi-release-verification`, `vizhi-paper-forward` |
| T90 | Final full regression after extended research | High | DONE | 1147 passed / 0 failed / 0 skipped / 31 subtests |
| T91 | Commit/push extended-research milestone | High | DONE | `2b33eb3` on `recovery/production-v2`; no merge/deploy |
| T92 | Final package after extended research | High | DONE | `git archive` source only; SHA-256 sidecar; no secrets/DBs/venv |
| T93 | Implement real OHLC stop-loss execution in momentum lab | Critical | DONE | gap fills at open, stop-before-target, entry-bar stop; tests |
| T94 | Replace universal 24h hold with strategy-specific exits | Critical | DONE | M1/M2/M3 168h, H4 EMA20/72h, H5 trail/120h; pre-registered |
| T95 | Strict portfolio completeness in momentum/adaptive | Critical | DONE | `require_complete_data=True`; incomplete sets `validation_ok=False` |
| T96 | Funding coverage/interval/calculation audit | Critical | DONE | per-trade audits, 4–8h median, gap/coverage/rate checks; tests |
| T97 | Lower-turnover/price-channel/trailing/structure exits | High | DONE | M1/M3/H5 trails, M2 168h, H4 mean exit, H5 24-bar channel |
| T98 | Benchmarks vs frozen Adaptive baseline | High | DONE | buy-hold, always-long, real AdaptiveStrategy on same candles |
| T99 | Adaptive/Adaptive Pro extended Binance + Gate validation (pre-R03; post-fix in T151) | High | DONE | pre-fix Binance −14.57 %/DD 15.70 %; Gate +67.05 %/DD 11.13 %; post-fix T151; PAPER_ONLY |
| T100 | Independent Gold/Oil actual instruments | High | DONE | Gate + Binance XAU/CL actual perps; both positive, paper-only |
| T101 | Point-in-time listing metadata + survivorship disclosure | High | DONE | `universe_audit.py`; onboarding dates; delisted limitation explicit |
| T102 | SD Unified failure analysis + down-regime redesign test | High | DONE | independent 8p3k both venues; down-only worse; REJECTED |
| T103 | Correct dataset docs/hashes and preserve research summary | High | DONE | `DATASET_MANIFEST.md`, `exit_research_summary.json`, hash file |
| T104 | Persistent forward paper status verification | High | DONE | process alive, 390 cycles / 23,907 s, 0 entries, equity 100.0 |
| T105 | Full regression after exit/data/validation work | High | DONE | 1147 passed / 0 skipped / 0 failed / 31 subtests |
| T106 | Commit/push verified milestone | High | DONE | branch only; no merge/deploy |
| T107 | Candle-close exit availability + no same-bar capital reuse | Critical | DONE | `exit_available_dt` threaded through replay, momentum, matrix, portfolio; regression test |
| T108 | Adaptive/Adaptive Pro root-cause + conservative scenario study | High | DONE | `ADAPTIVE_ROOT_CAUSE.md`, `adaptive_root_cause.py`; 12k/3k identical venue tests; defaults unchanged |
| T109 | Re-run momentum after timestamp fix on identical 3k windows | High | DONE | M1 raw positive both but portfolio −12.90/−11.73; all rejected; `EXIT_RESEARCH.md` |
| T110 | Update dataset hashes and preserve research artifacts | High | DONE | `exit_research_summary.json`, `research_artifact_hashes.txt` |
| T111 | Final regression after root-cause/timestamp work | High | DONE | 1147 passed / 0 skipped / 0 failed / 31 subtests |
| T112 | Commit/push verified milestone | High | DONE | commit + push on recovery branch; no merge/deploy |
| T113 | Persistent paper heartbeat field and true elapsed restart | High | DONE | 463 cycles / 28,424.6 s pre-restart; `heartbeat_at` added; DB persisted; 0 trades still not forward evidence |
| T114 | Versioned risk profiles shared by research/paper/deploy | Critical | DONE | `core/risk_profiles.py`; production derived from config; 7 tests |
| T115 | Fix production scenario silently using research defaults | Critical | DONE | root cause mislabelled; config now forwarded; regression test; numbers corrected |
| T116 | Isolated Adaptive baseline + conservative 0.5 %/3 paper books | High | DONE | `tools/paper_forward.py` 3 independent books (S&D, baseline, conservative); running |
| T117 | Genuine walk-forward on unseen instrument universe | Critical | DONE | `tools/adaptive_walkforward.py`; 12 unseen pairs, 4 folds, fold 1 negative in all profiles → FAIL, PAPER_ONLY |
| T118 | Small-account minimum-order verification | High | DONE | `core/order_constraints.py` + `tools/min_order_audit.py`; 7 tests; Binance $10/0.5 % only 5/32 fills |
| T119 | Strict funding coverage in root-cause/walk-forward/rejection tools | Critical | DONE | `audit_funding` completeness gate; incomplete funding drops the pair and invalidates the run |
| T120 | Confirmed-rejection-after-zone-tap S&D research | High | DONE | `core/supply_demand_rejection.py`; 5 tests; Binance −0.355R/PF0.345, Gate −0.317R/PF0.409 → **REJECTED** |
| T121 | Extended Gold/Oil quarterly validation | High | DONE | `tools/gold_oil_lab.py` quarterly stats; Gate/Binance XAU+CL positive, 1–3 of 3–4 quarters positive; PAPER_ONLY |
| T122 | Persistent paper-forward verification after profile split | High | DONE | process alive, 70 cycles / 4,267 s, 3 isolated books, 0 errors, 0 trades, equity 100.0 |
| T123 | Full regression after V3.1 work | Critical | DONE | 1166 passed / 0 skipped / 0 failed / 31 subtests (real MariaDB staging) |
| T124 | Sync recovery reports + GLM review handoff | High | DONE | WORK_PROGRESS, TRIAL_LEDGER, VALIDATION_MATRIX, ROOT_CAUSE, RISK_PROFILES, MIN_ORDER, SD_REJECTION, HOLDOUT §6, hashes |
| T125 | Reconcile both sessions' uncommitted V3.1 work | Critical | DONE | invariants verified by inspection; full suite 1226 passed / 0 skipped |
| T126 | `--warmup` silently ignored in walk-forward | High | DONE | `warm = int(args.warmup)`; dead index bounds removed |
| T127 | Paper path ignored `LIQ_TOO_CLOSE` (live enforced it) | Critical | DONE | shared `stop_vs_liquidation()` used by `run_live` + `run_paper`; 6 tests |
| T128 | Empirical no-lookahead proof for real engines + carry | High | DONE | `test_engine_no_lookahead.py`: future-bar poisoning, 4 passed |
| T129 | Paper liquidation parity (paper had no LIQ_TOO_CLOSE) | Critical | DONE | shared `stop_vs_liquidation()`; 6 tests; live regression green |
| T130 | Empirical no-lookahead proof for real engines + carry | High | DONE | `test_engine_no_lookahead.py`, 4 passed |
| T131 | H7 funding carry (168h) | High | DONE | 769 trades, −0.0729 R, PF 0.912 → REJECTED |
| T132 | H8 progressive de-risking study | High | DONE | fixes fold 1, hurts folds 2–4 → NOT SUPPORTED |
| T133 | H9 correlated-position guard + impact study | High | DONE | off by default; conservative book DD 11.24→8.59 % → not enabled |
| T134 | Gold/Oil extended halves + doubled cost | High | DONE | 5/5 positive, doubled cost survives; PAPER_ONLY (n=9–23) |
| T135 | Paper-runner restart + isolation verification | High | DONE | 3 books, leverage/rules/brakes live; restart persistence test |
| T136 | Security re-scan + triage | Medium | DONE | 0 HIGH; 41 MEDIUM triaged in SECURITY_AUDIT.md |
| T137 | Artifact hash verification | Medium | DONE | 26 artifacts, 0 mismatches |
| T138 | Overnight report + GLM Flash handoff | High | DONE | OVERNIGHT_REPORT.md, MODEL_REVIEW_HANDOFF §7 |
| T139 | Adaptive edge concentration analysis | High | DONE | BNB+ETH = 99.8 % of 12k edge; BTC negative in all 3 windows; descriptive only |
| T140 | H10 cross-asset portfolio study | High | DONE | combined R/DD 2.84 < metals 3.03 → COMBINED_NOT_BETTER |
| T141 | Paper-vs-live parity map | High | DONE | PAPER_LIVE_PARITY.md; two residual asymmetries named |
| T142 | Final staging regression + artifact verification | Critical | DONE | 1243 passed / 0 skipped / 31 subtests; 0 hash mismatches |
| T143 | Engine enforced the 10 % total stop-risk cap only as a static slot count | High | DONE | shared `concurrent_stop_risk_dollars()`; dynamic check in `run_live` + `run_paper`; fail closed on unmeasurable stops; 4 tests |
| T144 | Integrate Codex independent audit; import its 40 regression cases | Critical | DONE | 37 failed initially → all 40 pass; IDs and assertions preserved |
| T145 | Fix Codex F01–F20 (financial/execution) | Critical | DONE | 20/20 fixed and test-pinned; F12/F15 criticals fixed at engine + orchestrator layers |
| T146 | Fix Codex R01–R11 (research integrity) | High | DONE | both replay loops, gold/oil lab + paper, leader join, funding canonicalisation, holdout bounds |
| T147 | Fix Codex V01–V07 (verification/operations) | High | DONE | V05/V06 MariaDB TEXT migration; V03/V04 lifecycle/telemetry; V07 enabled-vs-alive |
| T148 | Resolve dependency conflicts + scan resolved tree (V08/V09) | High | DONE | pip check clean; pip-audit: 0 known vulnerabilities (76 packages) |
| T149 | Correct Gold/Oil + Adaptive + load-test evidence claims (R12/V10) | High | DONE | doc corrections + artifact re-verified identical; PARTIALLY_FIXED remainder stated in the register |
| T150 | Three-pass final verification + handoff documents | Critical | DONE | 1325 passed / 0 failed / 31 subtests; 28/28 artifact hashes; FINAL_VERIFICATION_REPORT.md, FINAL_OWNER_HANDOFF.md |
| T151 | Re-run Adaptive root and unseen-pair walk-forward through corrected R03 leader join | High | DONE | `adaptive_root_*` + `adaptive_walkforward_unseen.json` regenerated; stopper conclusion unchanged; docs corrected |
| T152 | Exchange isolation: credentialless paper venue selection + safe venue switching | High | DONE | `core/exchange_factory.paper_exchange_id`, `UserRuntime.venue`, rebuild holds while open; 7 regression tests (`tests/test_exchange_venue_isolation.py`) |
| T153 | Exchange provenance on trades and signal events | High | DONE | `trades.exchange` + `signal_events.exchange` (migration), stamped by `main.py build_market`, `venue_of()` on the S&D entry paths; 7 tests (`tests/test_exchange_provenance.py`) |
| T154 | Adaptive no-trade diagnostics: per-stage rejection counters + report tool | High | DONE | `core/entry_diagnostics.py`, gateway `gate_reason` chain, `AdaptiveStrategy.stage_counts`, explicit leader fetch, `tools/no_trade_diagnostics.py`; 11 tests |
| T155 | Full suite after T152–T154 | Critical | DONE | 1346 passed / 0 failed / 5 skipped / 31 subtests (`PYTHONPATH=.:tests pytest tests -q`) |
| T156 | MariaDB parity for the new provenance column | High | DONE | `tests/test_mariadb_staging.py` 2 passed against a disposable MariaDB schema + real mysqldump restore; schema and disposable user dropped afterwards |
| T157 | Post-R03 Adaptive artifact regen, evidence corrections, final regression | High | DONE | `adaptive_root_*`, `adaptive_walkforward_unseen`, `adaptive_*` regenerated; 1367 passed / 3 skipped / 0 failed / 31 subtests |
| T158 | V5 platform audit plan + 50-row acceptance matrix | High | DONE | `PLATFORM_MASTER_PLAN_V5.md`, `PLATFORM_ACCEPTANCE_MATRIX.md` |
| T159 | Shared market intelligence infrastructure | High | DONE | `core/market_intelligence.py`: regime/trend/vol/liquidity/structure, signal quality, performance/degradation, conflict resolution, exposure, shadow AUTO; 10 tests |
| T160 | Read-only strategy performance/degradation report tool | High | DONE | `tools/market_intel_report.py` |
| T161 | Public health endpoint with real DB probe | Critical | DONE | `/health` 200 ok / 503 on DB failure; route smoke test |
| T162 | V5 route/auth/header smoke suite | High | DONE | `tests/test_platform_v5_routes.py` (6 tests) |
| T163 | V5 load capacity 10/25/50/100/250 | High | DONE | 250 accounts 33.3 s, p95 3.31 s, 0 errors; `PLATFORM_CAPACITY_V5.md` |
| T164 | Backup/restore and E2E re-verification | High | DONE | 11 restore/MariaDB tests; 129 launch/account tests |
| T165 | Security/dependency re-scan | High | DONE | bandit 0 HIGH severity; pip-audit 0 known vulnerabilities; pip check clean |
| T166 | V5 final report + deployment verdict | Critical | DONE | `PLATFORM_V5_FINAL_REPORT.md` |
| T167 | V6 recovery/branch review; v4 + research branches inspected | High | DONE | `V6_*` documents; v4 unmerged execution fixes named as blockers |
| T168 | Replace process-local auth/reset throttles with shared atomic DB counters | Critical | DONE | `rate_limit_counters`, atomic UPSERT, fail-closed; 5 tests |
| T169 | MariaDB parity for rate-limit counters; fix reserved `key` SQL | Critical | DONE | staging test 3 passed, SQL quoting fixed |
| T170 | Run the 3 disposable-audit-schema cases | High | DONE | 40/40 independent audit cases passed on :43367 |
| T171 | Public exchange qualification harness | High | DONE | `tools/exchange_qualification.py`, independent venue hashes |
| T172 | V6 100/250 account capacity re-measurement | High | DONE | 250 accounts 28.18 s, p95 2.82 s, 0 errors |
| T173 | V6 security/regression/backup re-verification | Critical | DONE | 1392 passed / 0 skipped; bandit 0 HIGH; pip-audit 0 |
| T174 | V6 final deliverables + deployment verdict | Critical | DONE | `V6_FINAL_VERIFICATION_REPORT.md`, `V6_OWNER_HANDOFF.md`, runbook, DR, security, exchange, performance |
| T175 | Final v4 integration attempt and adversarial review | Critical | REJECTED_INTEGRATION | isolated merge produced 67 failures in frozen contracts; reverted, documented |
| T176 | Adaptive no-trade observable root cause | Critical | DONE | paper publishes per-profile stage counts; `no_setup=8` → SIGNAL_STARVATION, not a gate |
| T177 | Final production closure report and owner actions | Critical | DONE | `FINAL_PRODUCTION_READINESS.md`, `FUTURE_ROADMAP.md` |
| T178 | Exact execution evidence module | Critical | DONE | assigned fills, actual fees, funding reconciliation, incomplete-settlement rejection; 6 tests |
| T179 | H8 final qualification | High | REJECTED | 4h Donchian DEV PF 1.111 / VALIDATION PF 1.170, below pre-registered 1.5 |
| T180 | Full regression after execution module | Critical | DONE | 1395 passed / 3 skipped (audit URL absent), 0 failed; 1398 with audit schema |
| T181 | V4 integration regression closure | Critical | DONE | all 67 regressions fixed; 1409 passed / 0 skipped / 0 failed |
| T182 | Exact settlement wired to live reconciler | Critical | DONE | assigned-fill VWAP/fees/funding, UNSETTLED on missing evidence |
| T183 | Protection journal + cleanup retry + native reservation | Critical | DONE | safe mode on journal fault, consumed-trigger handling, MariaDB atomic reservation |
| T184 | CSP nonce and inline-script removal | High | DONE | per-response nonce, no script-src unsafe-inline; attribute handlers confined |
| T185 | Staging backup/restore drill | Critical | DONE | 18-table manifest-verified restore, 838 users / 824 trades |
| T186 | Final qualification and regression | Critical | DONE | 1410 passed / 0 skipped / 0 failed / 31 subtests |
| T187 | Admin payment/request notifications | High | DONE | admin-only Telegram + SMTP hooks for payment submit/decision and LIVE request |
| T188 | Binance Demo credential setup | Critical | DONE | hidden-input setup, chmod 600, demo-only validator, virtual balance/exercise path |
| T189 | Launch-scope regression | Critical | DONE | 1414 passed / 0 failed / 31 subtests |
| T190 | Binance Demo CCXT 4.5 migration | Critical | DONE | enable_demo_trading(True), V3/coin/spot demo pins, request guard |
| T191 | Demo authenticated balance | Critical | PARTIAL | auth PASS; futures 0, spot 5000; owner funding action required |
| T192 | Demo regression | Critical | DONE | 1415 passed / 0 failed / 31 subtests |
| T193 | Binance Demo authenticated execution | Critical | DONE | 29/29 checks; LONG/SHORT, SL/TP, partial close, cancel, restart, fees/PnL |
| T194 | Futures symbol/order-routing defects | Critical | DONE | perpetual preference, mapped fetch/cancel, STOP_MARKET stopPrice |
| T195 | Demo execution regression | Critical | DONE | 1416 passed / 0 failed / 31 subtests |
| T196 | Demo SL/TP actual trigger and crash recovery | Critical | DONE | 36/36 checks including market triggers, open-position restart, duplicate refusal |
| T197 | Final blocker correction and regression | Critical | DONE | final report updated; 1416 passed / 0 failed |
| T198 | Exact trigger identity and DB reconciliation | Critical | DONE | 41/41 Demo checks; exact child order, fills, fees, PNL |
| T199 | SIGKILL open-position restart | Critical | DONE | position + SL/TP recovered; DB reconciled CLOSED |
| T200 | Funding across timestamp | Critical | BLOCKED | no settlement crossed; probe ready, not marked PASS |
| T201 | Rollback and security verification | High | DONE | prior commit worktree 30 passed; pip check/bandit clean |
| T202 | Reconciler queried spot symbol, no `since`, and could not bind Binance child fills → closed rows at the stop price (fabricated loss) | Critical | DONE | `RECONCILIATION_FIX.md`; Demo restart DB_EQUALS_VENUE (exit 43929.1, pnl −0.16032 = venue net); 2 regression tests |
| T203 | Isolated staging deployment drill: two git releases, own DB/port, security headers, monitoring, rollback + roll-forward | High | DONE | `tools/staging_drill.py` 20/20 PASS; `staging_drill.json`; bandit HIGH 0, pip check clean, pip-audit 0 |
| T204 | Binance Demo funding settlement across a funding timestamp | Critical | BLOCKED | holder started 08:58Z for the 16:00Z settlement; no cashflow observed yet — not marked PASS |
| T205 | Paper-forward validation continued without forcing signals | High | DONE (ongoing) | 263 cycles, 3 isolated books, 0 trades, 0 errors, equity 100.0; genuine signal starvation |
