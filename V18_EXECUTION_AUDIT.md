# V18 EXECUTION AUDIT — Independent auditor report

- Auditor: independent execution auditor (did not author the work)
- Worktree: /home/ubuntu/edge-v18-exec-audit @ 7e602f4568878e99a3a6a1607712b3920da6e518 (detached, branch research/strategy-v6 off V17 c8aad40)
- Status: COMPLETE — verdict ACCEPT. No live AI API calls made. No source files modified. Only this file written (disk 55.7%, archive gate not triggered).

## Method
See §E end for the full command list. Independent recomputation was used everywhere possible (own bisect-based overlay lookup, own trade-table statistics, own SHA-256 rehashing) rather than trusting committed summaries.

## A. Free Pi strict policy — PASS

**A.1 Test run**
```
$ python3 -m pytest tests/test_freepi_audit_policy.py -q
17 passed in 0.40s
```
All 17 test names verified individually (allowlist, order, wrong-access/unavailable, empty catalog, envelope, retry-after, bounded wait, stable session, Node provider pickModels, refusal before any call, no-transcript meta).

**A.2 Offline policy proofs (source read, not just tests)**
- `tools/freepi_audit.py:88-90` — `PREFERRED = ('glm-5.3-flash', 'deepseek-v4.1-flash', 'particle')`; `ALLOWED_MODELS = frozenset(PREFERRED)`. `free_unlimited_models()` (tools/freepi_audit.py:135-153) requires `mid in ALLOWED_MODELS AND access=='free_unlimited' AND not unavailable`; extra `free_unlimited` ids, `free`, `premium_only`, wrong-class duplicates and unavailable rows are dropped (covered by hostile CATALOG in tests).
- `_chat()` raises `ValueError('refusing non-allowlisted model ...')` before any connection (tools/freepi_audit.py:226-229); test `test_chat_refuses_non_allowlisted_model_without_network` monkeypatches `_http_json` to `boom` — passes.
- `main()` computes `disallowed` first; `--models hy4-flash,some-unlimited` → `candidates=[]`, rc=5, `called==[]`, meta records `policy.strict_allowlist=true`, `disallowed_models`, empty `attempts` (tools/freepi_audit.py:352-375; test passes).
- Provider: `tools/freepi_provider.mjs:22-25` same three-id set; `pickModels()` filters on `ALLOWED.has(m.id) && access==='free_unlimited' && !m.unavailable`; `only` outside ALLOWED → `[]` (executed under Node in test). Provider throws on non-allowlisted `FREEPI_MODEL` before registration (mjs:76-80) and throws when zero verified models rather than falling through to credit models (mjs:84-90).
- Account-level wait codes: `WAIT_CODES = {hourly_ceiling, global_cap, queue_wait, rolling_cap, daily_cap, concurrent, concurrent_session, guest_allowance}` (freepi_audit.py:92-95). On wait code: `meta['blocked']={model, code, retry_after, retried: False}` then `break` — no sleep, no further attempts (freepi_audit.py:403-412); `discover_and_verify()` also breaks. Test `test_failed_attempt_meta_has_no_transcript` asserts `blocked.retried is False` with `hourly_ceiling` — passes.
- PAID_CODES (`premium_allowance`, `upgrade_required`, `model_requires_credits`) → `refused_paid_model=True` and stop (freepi_audit.py:414-416). `model_requires_credits` is deliberately in PAID_CODES so it is refused, not used to switch models.
- No purchase/reset path: `grep -rniE "buy-credits|buy_credits|session/reset|session_reset" tools/` → only docstring mentions in freepi_credit_check.py:11 ("never calls /buy-credits"); no code path. No automatic paid fallback anywhere (provider throws instead).

**A.3 Credit evidence (committed, read-only)**
`research/external_tech/evidence/freepi_model_audit/`: evidence.json (pre-reset, 2026-12-15T15:32-15:40Z), post_reset_credit_check.json (2026-12-16T00:00Z), raw/ (8 files incl. post_reset_baseline.json, catalog.json).

Pre-reset (each probe HTTP 200, `credit_fields_unchanged=true`):
| model | credit_usd | remaining_credits_today | remaining_usd_today | spent_usd_today | req | prompt_tok | compl_tok |
|---|---|---|---|---|---|---|---|
| particle | 0→0 (Δ0) | 0→0 | 0→0 | .639644542→.639667717 (Δ2.3175e-05) | 309→310 | +39 | +16 |
| glm-5.3-flash | 0→0 | 0→0 | 0→0 | .639667717→.639690892 (Δ2.3175e-05) | 310→311 | +39 | +16 |
| deepseek-v4.1-flash | 0→0 | 0→0 | 0→0 | .639690892→.639714067 (Δ2.3175e-05) | 311→312 | +39 | +16 |
All premium/credit fields Δ0; only token/spend meters moved. Catalog: `free_unlimited:3, free:6, premium_only:24` — exactly the three allowlisted ids are free_unlimited (raw/catalog.json).

Post-reset (reset boundary 2026-12-16T00:00Z, baseline `raw/post_reset_baseline.json`: remaining_credits_today 4000, remaining_usd_today 0.4, spent_usd_today 0, all meters 0):
| model | status | credit_usd | remaining_credits_today | remaining_usd_today | spent_usd_today | req | prompt_tok | compl_tok |
|---|---|---|---|---|---|---|---|---|
| glm-5.3-flash | 200 | 0→0 | 4000→4000 | 0.4→0.4 | 0→0 | 0→1 | +19 | +12 |
| deepseek-v4.1-flash | 200 | 0→0 | 4000→4000 | 0.4→0.4 | 0→0 | 1→2 | +39 | +16 |
| particle | 200 | 0→0 | 4000→4000 | 0.4→0.4 | 0→0 | 2→3 | +91 | +16 |
Post-run `account_now`: remaining_credits_today=4000, request_count_today=3, prompt_tokens_today=149, completion_tokens_today=44, all credit/premium fields 0. `blocked: null`, `no_purchases: true`.

Truthful observations: (1) credit-balance fields changed by exactly zero in both runs; (2) pre-reset the server's `spent_usd_today` meter incremented 2.3175e-05/request even with 0 remaining credits, post-reset `spent_usd_today` stayed 0 while token/request meters incremented — i.e. the spend meter behaves inconsistently across the reset boundary; this is recorded as-is, not hidden. (3) Post-reset verification is present, complete (3/3 models), and not blocked. FREEPI_MODEL_USAGE_AUDIT.md §8 and evidence.json `post_reset_verification` match the raw files.

A verdict: **PASS**.

## B. V18-CORR2 complete funding + V18-CONT-1 overlay — PASS

**B.1 Funding coverage (V18-CORR2)**
`research/external_tech/evidence/v18/mechanisms_4h.json` `funding_validation`: all 20 pairs `rows=2196`, `expected=2189–2190`, `coverage=1.0027–1.0032` (≥98% everywhere, zero failing pairs), identical `first=2024-12-14 00:00Z` (≤ first bar) and `last=2026-12-15 16:00:00.002Z` (≥ last bar close) for every pair. `mechanisms_funding_coverage.json` independently records `events=2196` per pair with `old_events` 1095–2190 (10/20 caches previously covered only 365 d, min old 1095 — the correction is real, window_start_ms=1734134400000 = 2024-12-14).

Fail-closed gate: `tools/v18_mechanisms.py:333-357` requires `first_ms <= bar_first AND last_ms >= bar_last_end AND coverage >= 0.98`, else `SystemExit('funding coverage incomplete for: ...; refusing to treat missing funding as zero')`. Synthetic test (temp script, no network, monkeypatched loaders, synthetic 4h bars + funding rows):
- full coverage (302/300) → rc=0, validation `ok:true`;
- half coverage (151/300) → `SystemExit: funding coverage incomplete for: BTC/USDT:USDT; refusing to treat missing funding as zero`;
- just under 98% (291/300 = 0.97) → same SystemExit.
Gate verified fail-closed at the boundary.

**B.2 Headline table reproduced from committed JSON** (recomputed independently from the `trades` arrays; stored `all/development/holdout` all match within rounding, 0 trades with exit ≤ entry):

| mechanism | n | exp | PF | dev n/exp | holdout n/exp | pairs |
|---|---:|---:|---:|---:|---:|---:|
| MOM_BREAKOUT_4H | 1926 | **+0.0097** | **1.014** | 1398/+0.0366 | 528/−0.0615 | 20 |
| TREND_RETEST_4H | 1714 | **−0.0270** | **0.962** | 1261/−0.0694 | 453/+0.0912 | 20 |
| VOL_EXPANSION_4H | 1203 | **+0.1974** | **1.360** | 900/+0.2477 | 303/+0.0478 | 20 |
| MEANREV_RSI2_RANGE_4H | 777 | **−0.0733** | **0.698** | 556/−0.0613 | 221/−0.1035 | 20 |
| FUNDING_DIVERGENCE_4H | 31 | **+0.0596** | 1.102 | 28/+0.1244 | 3/**−0.5457** | 10 |

Matches report claims (+0.010/1.01, −0.027/0.96, +0.197/1.36, −0.073/0.70, FUNDING_DIV n=31 +0.060 holdout −0.546 n=3) in V18_CONTINUATION_REPORT.md:47-56, V18_STRATEGY_MASTER_REPORT.md:238+ and STRATEGY_EXPERIMENT_LEDGER.md:156-158.

VOL robustness (`mechanism_robustness.json`, recomputed consistent): folds +0.3312/+0.0729/+0.3584/+0.0478 (4/4 positive), 20/20 pairs all positive (min +0.033 ATOM, max +0.514 ETH), doubled cost **+0.1562** PF 1.273, tripled **+0.1151** PF 1.193, MC stationary bootstrap 2000 runs **P(E≤0)=0.005 (0.5%)**, **dd_p95=0.5915 (59.2%)** at 1% risk. All match the reports.

Stale-number scan: current-cycle docs (V18_CONTINUATION_REPORT, V18_STRATEGY_MASTER_REPORT, STRATEGY_COMPARISON_REPORT, STRATEGY_EXPERIMENT_LEDGER, WORK_PROGRESS, FINAL_OWNER_HANDOFF) contain no pre-correction mechanism number; the ledger V18-CORR2 row explicitly documents old→new (MOM +0.012→+0.010, TREND −0.025→−0.027, VOL +0.200→+0.197, RSI2 unchanged, FUNDING_DIV n18/−0.044→n31/+0.060) and states prior numbers withdrawn. LOW finding: `INDEPENDENT_STRATEGY_AUDIT.md:367` still cites the pre-correction VOL "+0.200, 42.5% win" — acceptable because that file is the dated V17 round-1 audit (base b6e71a4, deliberately preserved history), not a current-cycle report.

**B.3 V18-CONT-1 overlay**
`tools/v18_vol_funding_overlay.py` read: rule fixed pre-registration (carry = −side×last settled rate with `ts <= entry_ms`, threshold `+0.00005`, no sweep, fail-closed on missing funding — `raise SystemExit` if any lookup missing); gates fixed (full & holdout exp > 0, PF ≥ 1.20, P(E≤0) ≤ 0.10, ≥60% folds positive).

Independent recomputation (my own bisect-based lookup over `/tmp/ve-qual/funding/binance_*.csv`, not their code):
```
n=328 exp=+0.4785 PF=2.073 win=52.7% maxDD=−16.84R
dev n=261 exp=+0.4955 | holdout n=67 exp=+0.4120
doubled-cost n=328 exp=+0.4400 PF=1.948
missing lookups: 0 | lookups older than one 8h settlement: 0 | max lag entry−last_settlement: 8.00h (exactly one period, causal)
spot check: entry_ms 1737273600000 → settled ts 2025-01-19 08:00Z (≤ entry), rate 0.0001, LONG → carry = −rate = +0.0001 ≥ 5bp → kept
folds: +0.6123(96)/+0.2801(105)/+0.6858(60)/+0.4120(67) — 4/4
MC reproduced: block=7.3465, P(E≤0)=0.0, dd_p95=0.1934 (stored 7.3465/0.0/0.1934)
```
All claimed numbers (n=328, +0.479R, PF 2.07, dev +0.496/261, holdout +0.412/67, folds +0.612/+0.280/+0.686/+0.412, 20/20 pairs — verified all 20 pair exps > 0 in the JSON, doubled +0.440/PF 1.95, P(E≤0)=0.0%, DD95 19.3%, win 52.7%, maxDD −16.8R) reproduce exactly.

Labelling: V18_CONTINUATION_REPORT.md:88-91 states the overlay "was conceived after the base V18 mechanism results were seen, so the Jun–Dec 2026 holdout is not a fresh reserved split for this overlay rule; it needs independent forward/paper evidence" and "No forward book started, no implementation change, no live promotion". STRATEGY_EXPERIMENT_LEDGER.md:162 and V18_STRATEGY_MASTER_REPORT.md:333 label it `PROMISING_RESEARCH_CANDIDATE (post-hoc overlay; no forward book)`. Honest labelling confirmed.

Scope: `git diff c8aad40..HEAD --stat` touches only tools/, tests/, evidence JSONs and .md reports — no core/, no config.yaml (see D.1).

B verdict: **PASS**.


## C. V16.7 monitoring baseline correction — PASS (2 LOW notes)

**C.1 Baseline and report config validation**
```
$ python3 -c "import json,sys; sys.path.insert(0,'tools'); import release_baseline;
  print(release_baseline.validate(json.load(open('/home/ubuntu/edge-staging/evidence/v16-7/baseline.json'))))"
-> []   (clean)
$ python3 -c "... import release_report;
  print(release_report.validate_config(json.load(open('/home/ubuntu/edge-report-v16-1/deploy/v16_7_report.json'))))"
-> []   (clean)
```
Note: the task's literal commands (`release_baseline.validate` / `release_report.validate_config` as CLI subcommands) do not exist; they are library functions — called directly instead.

Baseline content: `release_id=v16.7`, `deployed_commit=cbf4dee8f5bff83804903d78f7953929930eb3d6` (full 40-hex), `checkout=/home/ubuntu/edge` — `git -C /home/ubuntu/edge log -1` → `cbf4dee audit(v16.7): round-8 ACCEPT...` (matches). `host_boot_id=a416e46c-3473-4dfc-a8ef-85269045750f` = current `/proc/sys/kernel/random/boot_id` (same boot). DB integrity ok, 0 FK violations; `db_counts` trades=8, users=5, user_settings=5, paper_funding=79, bot_state=50; financial fingerprint recorded (paper_realised_pnl 4.389099153029, fees 0.262188782183). `window_start=2026-12-15T17:57:25.319926Z` = first sample in `/home/ubuntu/edge-staging/evidence/v16-7/stability/samples/monitor-2026-12-15.jsonl` line 1 `ts` — exact match.

Service identity: baseline `services` = engine pid 2915787 inv a4f4b743…, web pid 2915792 inv bb4de112…, c2-paper pid 2649958 inv 71152c89…; current `systemctl show` gives identical MainPID + InvocationID + ActiveState=active for all three (no restart since capture). Collector pids [1172088, 1172103] both running since Sun 2026-12-13 15:43:18 UTC (predates the correction; collector untouched).

Monitor window: `monitor_state.json` boot_id matches, run_id 98df80ddf2604ee0b27160978813834a, first_ts 17:57:25.319926Z, last_ts 2026-12-15T23:57:18Z, 25 samples, `last_ok:true`, `restart_detected:false`, `service_restarts:[]`. Heartbeat at 23:57:18Z `ok:true`, 25 samples, gap 899s, 0 missed.

**C.2 Active services, timer alignment, ops commit**
- Report service ExecStart: `...release_report.py --config /home/ubuntu/edge-report-v16-1/deploy/v16_7_report.json --commit --push` — uses v16_7_report.json ✓.
- Timer `OnCalendar=*-*-* 18:05:00 UTC`, next elapse Wed 2026-12-16 18:07:13 UTC (+RandomizedDelaySec=300) — after the first window end 2026-12-16T17:57:25Z ✓; the 2026-12-15 18:05Z firing was deliberately not executed (reload after 18:05Z, recorded in warnings).
- Monitor effective ExecStart (after all drop-ins): `--outdir /home/ubuntu/edge-staging/evidence/v16-7/stability` ✓; monitor-check effective ExecStart same outdir with `--self-check` ✓. V16-2/V16-3 drop-ins still present but ordered after, so v16-7 wins (verified via `systemctl cat` output order). Monitor active, MainPID 2055294, started Tue 2026-12-15 17:57:17 UTC (the single documented restart).
- `ops/release-evidence` HEAD = `a59599f ops(report): correct active monitoring baseline for deployed V16.7 (cbf4dee)` (full sha `a59599ff69e36149406da9c8613e6464e06c523a`); commit touches exactly `deploy/v16_7_report.json` (+36), `deploy/vizhi-v16-1-report.service` (2±1), `deploy/vizhi-v16-1-report.timer` (4±2) — v16_7 config/unit present; no historical file in the commit.

**C.3 Historical preservation**
- Witness file set: 30 files = 18 under `/home/ubuntu/edge-staging/evidence/v16-2|v16-3` + 12 under `/home/ubuntu/edge-report-v16-1/.../releases/v16.2|v16.3` — exactly 30, matching `historical_files_hashed: 30`, `historical_files_changed: []`. The evidence JSON does not embed the per-file hash list (LOW note C-2 below); I recomputed all 30 SHA-256s now and verified consistency: the two recorded anchor hashes match byte-for-byte — v16-3 baseline.json recomputed `01461cecb5de01f0…` == recorded `v16_3_baseline_sha256`; and every one of the 30 historical files is git-clean (only the 3 pre-existing, explicitly-disclosed uncommitted `summary.json` metadata writes differ in the report worktree, which the correction left untouched and unstaged).
- v16-7/baseline.json sha256 `d9dd5963…` matches the evidence JSON; v16_7_report.json sha256 `00f05bea…` matches `new_report_config.sha256`.
- No historical file was modified by this audit (read-only).

**C.4 No trading-stack restart / no config change**
ExecMainStartTimestamps: engine+web Mon 2026-12-14 16:21:31 UTC (the V16.7 deployment), c2-paper Mon 2026-12-14 12:46:31 UTC, collector Sun 2026-12-13 15:43:18 UTC — none restarted on 2026-12-15. Only `vizhi-stability-monitor` restarted 17:57:17Z as documented. Staging checkout still `cbf4dee`. `git diff c8aad40..HEAD -- core config.yaml` empty (D.1).

LOW notes:
- **C-1 (LOW):** baseline service-identity block covers only engine/web/c2-paper (per `REQUIRED_SERVICES`), so the report gate cannot detect a c2-ft/c2-short restart. Not a defect of this correction; note for future baselines.
- **C-2 (LOW):** `v16_7_monitoring_baseline_correction.json` records the 30-file witness as counts + 2 anchor hashes + empty changed-list, not per-file hashes. The count (18+12=30) and both anchors reproduce, so the claim is consistent, but per-file hashes would make the witness independently re-verifiable. Required fix: none (recommend per-file list in future witnesses).

C verdict: **PASS**.


## D. Scope, paper books, safety — PASS

**D.1 Frozen scope**
```
$ git diff c8aad40..HEAD --name-only -- core config.yaml
(empty; exit 0)
```
No change to `core/` (frozen supply_demand*/adaptive_strategy), `config.yaml`, risk limits or qualification thresholds. Full diff is limited to tools/, tests/, research/external_tech/evidence/** and .md reports. No committed runtime path contains a purchase endpoint, paid-model call or real-money order code (grep for `buy-credits|session/reset` in tools/ → docstring-only mentions; v18 research tools have no network code — funding data came from a cached public fetch, `load_funding` reads `/tmp/ve-qual/funding/*.csv`).

**D.2 Services and paper books (live read-only, 2026-12-16 00:04Z)**
All seven services active (`systemctl list-units`): vizhi-staging-engine, vizhi-staging-web, vizhi-c2-paper, vizhi-c2-ft-paper, vizhi-c2-short-paper, vizhi-stability-monitor, vizhi-collector.

| Book | variant | created | equity (now) | open | closed | cycles now |
|---|---|---|---|---:|---:|---:|
| c2-paper | original | 2026-12-06T13:21:11Z | 1051.8681 | 5 (4 in committed snapshot +ADA later) | 6 | 2729 |
| c2-ft-paper | funding_tailwind | 2026-12-15T03:47:42Z | 1000.0 | 0 | 0 | 245 |
| c2-short-paper | funding_short_only | 2026-12-15T03:47:43Z | 1000.0 | 0 | 0 | 244 |
- New C2 books created 2026-12-15T03:47Z (predates their `state.json` writes; start_equity 1000, 0 trades) — consistent with ledger V18-BOOKS "started 2026-12-15T03:47Z". Original book preserved (created 2026-12-06, same frozen rule string in forward_status.json: "C2 trend_pullback frozen (EMA20 pullback, 1.5 ATR stop, 3R target, 30 bars)").
- Snapshot evidence vs live: `forward_status.json` (generated 2026-12-15T06:27Z) shows original 2517 cycles/equity 1042.7565/4 open/6 closed/PF 4.201; the later report-table snapshot (17:56Z) shows 2655/1045.6977/4/6; live now 2729/1051.8681/5/6 — a naturally growing forward series, all consistent (monotonic cycles, same 6 closed trades, PF identical).
- No fabrication: original book `closed` trades have `entry_ms < exit_ms`, exit_ms sequence non-decreasing, bar counts 17/30/30/30/30/30 consistent with the 30-bar cap, earliest entry 2026-12-06T16:00Z ≥ book creation 13:21Z, `processed` bars strictly unique/ordered at 4h cadence, equity_history appended in real time (latest samples 2026-12-16T00:00–00:05Z at ~5-min cadence = the engine's 300s cycle). ft/short books have zero closed trades — nothing to fabricate.
- state.json modes: all three `600 ubuntu` (verified via stat).
- Staging DB read-only respected by this audit; snapshot in baseline matches live DB counts (trades=8, users=5, user_settings=5, paper_funding=79 at capture).

**D.3 Safety**
- No paid purchase, paid-API code, production deploy or real-money path introduced (see D.1/A.2).
- Historical V16.2/V16.3 reports untouched (C.3).
- Docs vs evidence consistency: report mechanism/overlay numbers reproduced from committed JSONs (B.2/B.3); WORK_PROGRESS V18 rows match; ledger rows V18-CORR2/V18-CONT-1/V18-BOOKS match evidence; FINAL_OWNER_HANDOFF.md exists in diff and carries the corrected numbers.
- Test suite: the repo's full `pytest tests/` cannot run in the system environment (48 collection errors from missing `sqlalchemy` in user site-packages — pre-existing environment issue, not a code failure). Using the release venv: `tests/test_v16_report_automation.py` 11 passed, `tests/test_v16_monitor_identity.py` 10 passed; target suite `tests/test_freepi_audit_policy.py` 17 passed.

D verdict: **PASS**.


## E. Verdict

**ACCEPT.**

All four execution areas pass with reproducible commands and independently recomputed numbers:
- A: 17/17 strict-policy tests pass; allowlist/wait-code/no-paid-fallback verified in source and under Node; pre- and post-reset credit evidence complete and honestly reported.
- B: funding coverage 20/20 pairs ≥98% (2196 events/pair); fail-closed gate proven with synthetic partial data; headline mechanism table, VOL robustness and the full V18-CONT-1 overlay (n=328, +0.479R, PF 2.07, folds, MC, DD95) reproduce exactly from committed JSON + cached funding with an independent causal recomputation; post-hoc/no-fresh-holdout/no-forward-book labelling present.
- C: baseline and report config validate clean; service identities, boot id, DB fingerprint, window start, timer alignment and ops commit `a59599f` all verified; 30 historical witness files consistent (anchor hashes reproduce; git-clean); trading stack not restarted.
- D: frozen scope untouched (`git diff c8aad40..HEAD -- core config.yaml` empty); seven services active; paper books consistent, mode 600, no fabricated trades; no paid/deploy/order code introduced.

Conditions / findings (no CRITICAL, no HIGH):
- MEDIUM: **C-2** — the 30-file historical witness in `v16_7_monitoring_baseline_correction.json` records counts + two anchor hashes + `historical_files_changed: []` but no per-file hash list, so independent byte-level before/after verification is impossible from the evidence alone. Required fix: future witnesses must embed per-file SHA-256s. Current risk is low: count (18+12=30) reproduces, both recorded anchors match live files, and all 30 files are git-clean.
- LOW: **B-2** — `INDEPENDENT_STRATEGY_AUDIT.md:367` still cites the pre-correction VOL +0.200 (dated V17 audit, preserved history — acceptable, but a reader could mistake it for current).
- LOW: **C-1** — baseline service-identity gate covers only engine/web/c2-paper; a c2-ft/c2-short restart would not trip the report gate. Future baselines should include all three C2 books.
- LOW: **A-3** — `spent_usd_today` meter incremented pre-reset (+2.3175e-05/request) but stayed 0 post-reset despite token meters moving; server-side metering inconsistency, recorded truthfully in the evidence; nothing to fix in-repo.
- LOW: repo-wide `pytest tests/` fails to collect in the system Python (missing `sqlalchemy` user-site); passes under `/home/ubuntu/edge/.venv`. Environment hygiene, not a code defect.

Not verified / out of scope: no live Free Pi API call was made by this audit (by instruction), so the current account state beyond the committed 2026-12-16T00:00Z evidence is unverified; the first V16.7 daily report window had not completed at audit time (timer elapses 2026-12-16 ~18:07Z), so a successful green V16.7 report is NOT YET EVIDENCED — verify after that run; `ops/release-evidence` remote push verified via local branch HEAD + commit content, not by a fresh `git ls-remote` against the remote.

## Method (exact commands)
- `git log --oneline -3` → 7e602f4 / a519c48 / 02a1864; `git status --porcelain` → only this audit file.
- `python3 -m pytest tests/test_freepi_audit_policy.py -q` → 17 passed.
- Source reads: tools/freepi_audit.py (433 L), tools/freepi_provider.mjs (134 L), tools/freepi_credit_check.py (195 L), tests/test_freepi_audit_policy.py (240 L); `grep -rniE "buy-credits|buy_credits|session/reset|session_reset" tools/`.
- Evidence JSON reads + recomputation: freepi_model_audit/{evidence,post_reset_credit_check}.json (+raw/8 files); v18/mechanisms_4h.json, mechanisms_funding_coverage.json, mechanism_robustness.json, vol_funding_overlay.json (+ my own bisect-based overlay recomputation and MC reproduction over /tmp/ve-qual/funding).
- Synthetic gate test: temp script monkeypatching v18_mechanisms loaders (full / half / 97% coverage → pass / SystemExit / SystemExit), no network.
- Operational (read-only): `release_baseline.validate()` / `release_report.validate_config()` (library functions, no CLI subcommands exist), `systemctl cat/show/is-active`, `/proc/sys/kernel/random/boot_id`, `git -C /home/ubuntu/edge log -1`, `git -C /home/ubuntu/edge-report-v16-1 show a59599f --stat`, SHA-256 of 30 historical files, journalctl window, paper `state.json` reads (mode/stat/content), `agent-storage status` not needed (no artifacts written).

Everything above was executed in this session against this worktree; no source file was modified and the only written file is this report.

