# VIZHI EDGE — V19 Consolidated Strategy & Product Qualification Report

**Date:** 2026-12-16 (UTC), updated 2026-12-17 for monitoring/V16.7 verification · **Base commit:** `4c2441648d612f596eb524e5407e78c4167e43c7` (V18 continuation, `research/strategy-v6`)
**V19 research branch:** `research/strategy-v7` (this branch; V19 commit `d3c5acf`) · **Paper implementation branch:** `research/vol-funding-v1` @ `13fe839bffc17b835ce5c9118c752b9f5d5ec644`, worktree `/home/ubuntu/edge-vol-funding`
**Playwright QA fix branch:** `fix/v19-playwright-qa` @ `bd5e705` (cherry-picked into this branch as `bf5aa25`) · **Deployed staging:** unchanged `cbf4dee` (`/home/ubuntu/edge`) · **Report tooling fix:** `ops/release-evidence` @ `3737743` (`/home/ubuntu/edge-report-v16-1`)
**Scope:** research/new paper book/UI QA only — **no production deployment, no live/real-money order, no strategy/risk/config change to the deployed engine, no paid credits or paid models.**

## 0. Verdict summary

| Workstream | Result | Evidence |
|---|---|---|
| 1. New strategy: Volatility Expansion 4H + Funding Tailwind | Implemented as isolated paper engine; historical parity **357/357**; independent implementation audit **ACCEPT** (conditional, `impl_r2`) then closure **ACCEPT** (`closure_r1`); service started **2026-12-16T06:18:41Z** after all pre-start conditions; health/cycles verified. | §1, `research/external_tech/evidence/v19/vol_funding_impl_audit/`, `.../vol_funding_impl_closure/` |
| 2. Advanced research | Causal gate-first 730d: n=357, **+0.4483 R**, PF **1.978**, holdout +0.395, folds 4/4; unseen 2019–2024 validation **PASS** (n=436, +0.1408 R, PF 1.254, 4/5 years positive, beats unfiltered baseline); 3 fixed improvement trials **REJECTED out-of-sample**; portfolio adding it **does not improve** combined return/DD at unchanged risk. C2 variants' no-trade question answered: no bug; first rejected by **0.1131 bp**, second accepted and entered. | §2, `advanced_research.json`, `unseen_validation.json`, `portfolio.json`, `c2_no_trades_diagnosis.json` |
| 3. Playwright CLI + page QA | Official `@playwright/cli` **0.1.26** (Apache-2.0, Microsoft) verified; Chrome-for-Testing 160.0.8195.19 installed; reusable skill added; **48 page records / 43 page screenshots / 2 extra shots / 1 trace**, 0 horizontal-overflow, 0 non-2xx API, 0 unexpected console errors in final run. **3 confirmed UI defects fixed** in separate worktree with 4 regression tests. | §3, `research/external_tech/evidence/v19/playwright_qa/`, `.agents/skills/playwright-cli-qa/SKILL.md` |
| 4. Token optimization / Free Pi | Strict allowlist only (`glm-5.3-flash`, `deepseek-v4.1-flash`, `particle`); no paid fallback; actual allowance drawdown tracked: 4,000 → **769 credits** ($0.076925) remaining by 06:18Z; purchased `credit_usd` remains **0**; one GLM `upstream_error` stopped after one attempt (no retry loop). | §4, `vol_funding_impl_audit/credit_*.json`, `vol_funding_impl_closure/credit_*.json`, `FREEPI_MODEL_USAGE_AUDIT.md` |
| 5. Continuous monitoring | All eight services active at snapshot 2026-12-17T10:20Z after a host unattended-upgrade restart at 06:49Z (state persisted, cycles continued); all paper books tracked separately with accepted/rejected signals, open/closed, realised/unrealised. `c2_original` +$29.2955 realised / +$6.4068 open; new C2 variants 3 open each; **`vol_funding_tailwind` 336 cycles, 2 accepted / 2 rejected, 1 open / 1 closed (−$5.1563 realised, +$2.3278 open)**. | §5, `forward_status.json/.md`, `v16_7_report_status.json`, `v19_watch.jsonl` |
| 6. V16.7 monitoring window | First completed 24h report `20261215T1757Z-24h` = **FAIL** on one bookkeeping failure (`baseline C2 continuity missing`); the window runtime itself was green (97/97 samples, 0 gaps/restarts, verify ok, integrity ok, C2 +$24.9522, maxDD 0.906%). Root cause: baseline captured via CLI defaulting `c2={}`; fixed fail-closed in `3737743` (+10 regression tests, 44 passed); corrected baseline captured **2026-12-17T10:19:28Z** (C2 cycles 3139); first valid report due **2026-12-18T18:09Z**. | §6, `v16_7_report_status.json`, report `REPORT.md`, `/home/ubuntu/edge-staging/evidence/v16-7/` |

**No strategy is qualified or promoted.** The new book is a research forward observation only (1 closed trade at this snapshot, equity $997.17); the 100-closed-trade forward floor is not met. The V16.7 **FAIL** is recorded as FAIL (runtime green, bookkeeping defect fixed for the recaptured window); no deployed code/config/risk changed.

---

## 1. New strategy — Volatility Expansion 4H + Funding Tailwind

### 1.1 Frozen rule (no parameter sweep)
20 Binance USD-M pairs (`DEFAULT_PAIRS[:20]`), closed 4h bars:
- ATR(14)/close percentile rank over prior 100 bars crosses **0.70** (`prev < 0.70 <= current`);
- bar closes in own direction and beyond EMA200: LONG if `close>open & close>EMA200`, SHORT if `close<open & close<EMA200`;
- **funding gate before entry:** last settled rate with `ts <= entry_ms`; `carry = -side*rate >= +0.00005` (0.5 bp; V18 docs mislabelled this numeric value as "5 bp" — corrected in V19 docs only, numeric rule unchanged); fail closed if read fails/no prior settlement;
- next 4h open in historical replay; live = current public ticker mark within 15 min of next bar open (mid-bar entry, entry bar monitored from closed 1m bars opening at/after fill);
- stop 1.5×ATR(14), target 3R, max 20 bars; stop wins ambiguous bars; gaps fill at open;
- start equity 1000, **0.5% risk/trade**, **max 5 open**, one per pair, 10× leverage/30% margin cap, $5 min notional;
- costs: fixed 0.07%/side on entry+exit notional (V18 research conservative model) + settled Binance funding on entry notional for every settlement in `(entry_ms, exit_ms]`; missing funding is unresolved, never zero.

### 1.2 Why V19-CORR1 exists (causal gate-first replay)
V18-CONT-1 (`328` trades) filtered the **already simulated unfiltered** trade list. A rejected unfiltered trade still occupied its pair for up to 20 bars, hiding later signals. The live engine applies the funding gate **before** entry; V19 reran the same frozen rule in-loop (no threshold/rule change): **357 trades**; 327 keys overlap V18 overlay, **30 gate-first-only**, **1 overlay-only** (AVAX 2026-07-29), no overlapping same-pair trades. V18-CONT-1 is therefore labelled a post-hoc overlay; V19-CORR1 is the forward implementation target. Evidence: `vol_funding_gate_first.json`, `v19_vol_funding.py`.

### 1.3 Historical parity, funding accuracy, timing, costs
`vol_funding_impl/parity.json` / `vol_funding_impl_audit/parity_after_fix.json`:
- **357/357** trades matched (entry/exit/reason/bars/fee_r/funding_r/net R), missing 0, extra 0, mismatches 0;
- max errors: r **5e-9**, funding_r **5e-9**, fee_r **4.936e-9**, exit price **4.293e-9**, entry price 0.0 (tolerance 5e-6);
- funding coverage **20/20 pairs** (2,196 events/pair; 8h grid coverage ≥98%; every hold window all settlements present, 0 gaps);
- gate rate mismatches 0; timing invariants 0; cost formula bad 0; all trades funding-complete; side SHORT 329 / LONG 28; reasons TP 71 / SL 153 / Time 133.

### 1.4 Independent implementation acceptance
- **Audit `impl_r2`** — independent session `deepseek-v4.1-flash` (`free_unlimited`, worktree detached at `6c62202`): **ACCEPT conditional**, no CRITICAL; confirmed no orders/keys/DB/AI path, no indicator future leakage, causal gate, 357/357 parity (20/20 funding), correct costs/funding cash accounting. Findings: M1 entry-bar monitor empty-fetch loop, M2 ledger reconciliation missed open funding, M4 `funding_r` not recomputed after reconcile, H2 state dir must exist before systemd namespacing, H1 uncapped research stream concurrency caveat, M3 raw-ms funding convention shared with research, L4 stale parity docstring.
- **Fixes commit `13fe839`** (`research/vol-funding-v1`): M1 entry-bar completion, M2 open-funding ledger identity, M4 reconcile `funding_r`, L4 parity command/docstring, H1/M3 documentation, tests added. `tests/test_vol_funding_engine.py` **36 passed**; full paper suite **127 passed**; parity still **357/357**.
- **Audit `closure_r1`** — same independent model, detached at `13fe839`: **ACCEPT for starting the isolated service**; all four conditions closed; M2/M4 tests discriminate against old code; informational residuals: M1 test does not fail on old code with a faithful 1m fetcher (new precedence still safer), docs say "four expected files" though `events.jsonl` is lazy (only 3 files before an event), pre-existing `fetch_entry_ltf` does not wrap ccxt exceptions (cycle-level error/retry; no accounting impact), and M3/H1 remain disclosed research conventions.
- **Pre-start conditions:** `/home/ubuntu/vol-fund-paper` created mode **700** owner `ubuntu:ubuntu` (empty); isolated sandbox `VOL_PAPER_DIR=/tmp/vol-fund-sandbox --once` status ok, cycles 1, 0 open/closed/errors, 20 processed bars, files only engine.lock/health.json/state.json mode 600, events lazy/absent; no writes outside sandbox.
- **Service started:** `vizhi-vol-fund-paper.service` installed `0644`, enabled/started **2026-12-16T06:18:41Z**; PID 3747083, invocation `dd34012e…`; health `ok`, cycles **2**, equity 1000, 0 open/0 closed, state files mode 600, error null. All 7 pre-existing services have identical PID/InvocationID/ActiveEnterTimestamp (none restarted). Evidence: `vol_funding_impl_closure/runtime_before.json` + `runtime_start.json`.

### 1.5 Concurrency / funding convention disclosures (H1/M3)
- Research 357-trade stream is per-pair with **no portfolio cap**: max concurrency **11–12**, **68/357 (19%)** entries occurred while ≥5 others were open, greedy 5-slot cap blocks **41/357 (11.5%)**. The live book enforces `MAX_OPEN=5`. Forward evaluation must use per-trade R expectancy/PF and the capped portfolio study, **not** trade count/equity versus the uncapped 357 replay. Capped portfolio standalone (365d, 0.5% risk, 5 slots): **119 trades, +16.63%, 4.86% DD**.
- Raw-ms funding convention: only coverage grid canonicalizes; raw exchange timestamps retain ms offsets. Audit measured 99 settlements 1–30 ms after `entry_ms`; **53/357** gate decisions would flip under strict canonicalization; **88** exit-boundary settlements counted present but uncharged; **Σ|ΔR| = 0.284 R** (net +0.135 R if charged). Matches frozen research/parity, conservative bias; changing requires new preregistration.

---

## 2. Advanced strategy research

### 2.1 V19-CORR1 gate-first 730-day study (20 pairs, fixed 2026-12-15 data cut)
All numbers in R after 0.07%/side fee and settled funding; `vol_funding_gate_first.json` and `advanced_research.json`.

| Slice | n | Win % | Exp R | PF | Total R | Max DD R |
|---|---:|---:|---:|---:|---:|---:|
| All | 357 | 51.5 | **+0.4483** | **1.978** | +160.04 | −15.75 |
| Development (< 2026-06-14) | 284 | 51.8 | +0.4620 | 2.021 | +131.21 | −15.75 |
| Holdout (≥ 2026-06-14) | 73 | 50.7 | +0.3950 | 1.820 | +28.83 | −8.84 |
| Fold 1/2/3/4 | 103/112/69/73 | — | +0.558/+0.297/+0.586/+0.395 | 2.25/1.62/2.42/1.82 | — | — |

- Robustness: doubled cost **+0.4096 R PF 1.859**, tripled cost **+0.3709 R PF 1.748**; stationary-bootstrap 2000 runs **P(E≤0)=0.0%**, **DD p95 21.0%** at 1% risk; 19/20 pairs positive (ATOM −0.0553 R, n=16); SHORT 329 +0.4941 R PF 2.108; LONG 28 **−0.0899 R PF 0.851**.
- Regimes (BTC closed-bar trend/vol): bear 149 +0.4640; bull 63 +0.2233; range 145 +0.5300; high vol 163 +0.4962; mid 147 +0.3473; low 47 +0.5984.
- Monthly consistency: **14/24 exit months positive (58.3%)**, worst −9.11 R, best +35.13 R; dev 61.1%, holdout 50.0%. This is well short of 80% aspiration; no claim of strong monthly consistency.

### 2.2 Genuinely unseen data — V19-E1 (pre-registered)
Fetched keyless public Binance USD-M 1h candles + funding for 8 core pairs through **2024-12-14 00:00Z** (strictly before V18 window; **0 overlapping bars**), 37,241–46,159 raw candles/pair, funding coverage **1.000** (≥98% grid, 0 missing; 4,732–5,766 rows/pair), cache `/tmp/ve-v19` (not committed). Evidence: `unseen_data_manifest.json`, `unseen_validation.json`.

- Gate-first: **n=436, +0.1408 R, PF 1.254**, win 40.6%, total +61.4 R, max DD −28.6 R.
- Baseline unfiltered VOL same period: n=1005, +0.0635 R, PF 1.104.
- Calendar years: 2020 n52 +0.1637; 2021 n98 **−0.1472**; 2022 n90 +0.4795; 2023 n103 +0.1043; 2024 n91 +0.1261 (4/5 year buckets positive = 80%; 2019 n2 excluded by n≥5 rule).
- Regimes: BTC trend bear +0.1708 (184), bull +0.0106 (69), range +0.1598 (183); vol high +0.1827 (210), mid +0.0929 (170), low +0.1293 (56); LONG +0.1431 (24), SHORT +0.1407 (412).
- **Pre-registered acceptance gate:** all five pass → **PASS** (n≥40, exp>0, PF≥1.10, ≥60% year buckets positive, beats unfiltered baseline). Caveats: one extra era only (8 pairs), edge much smaller than 2025–26 (+0.14 vs +0.46), 2021 negative, active-month positive share only **41%**, LONG 24 trades is thin. Validation supports the rule; it does not qualify it for live or justify risk increase.

### 2.3 Fixed improvement trials — all REJECTED out-of-sample
Pre-registered before running (`V19_PREREGISTRATION.md`); dev gate then frozen holdout/unseen. No tuning/rescue.

| Trial | Dev n / Exp / PF | Holdout n / Exp / PF | Unseen n / Exp / PF | Failure | Verdict |
|---|---|---|---|---|---|
| IMP-1 carry +0.00010 (1 bp) | 150 / +0.6458 / 2.632 ✓ | 37 / +0.6608 / 2.605 ✓ | 352 / +0.1468 / 1.262 ✓ | unseen positive-year share 0.60 < core 0.80 | **REJECTED_OOS** |
| IMP-2 short-only | 262 / +0.4956 / 2.111 ✓ | 67 / +0.4881 / 2.093 ✓ | 412 / +0.1407 / 1.253 | unseen exp/PF not better than core | **REJECTED_OOS** |
| IMP-3 ATR cross 0.80 | 237 / +0.4701 / 2.070 ✓ | 64 / +0.3784 / 1.870 | 357 / +0.2087 / 1.393 (better unseen) | holdout exp 0.378 < core 0.395 | **REJECTED_OOS** |

No candidate replaces the frozen rule; the paper book runs the pre-registered core only.

### 2.4 Portfolio allocation at unchanged risk limits
`tools/v19_portfolio.py` over 365-day committed streams, shared equity 1000, **0.5% risk/trade, max 5 slots, same margin/leverage limits unchanged**, daily 4h MTM. Selected cases (`portfolio.json`):

| Portfolio | Trades | Return % | Max DD % | Positive months |
|---|---:|---:|---:|---:|
| vol_funding only | 119 | +16.63 | 4.86 | 7/13 |
| adaptive + c2_short | 167 | **+62.82** | **6.57** | 9/13 |
| adaptive + c2_ft | 184 | +60.20 | 7.80 | 9/13 |
| adaptive + c2_short + vol_funding | 241 | +49.69 | 9.06 | 9/13 |
| adaptive + c2_ft + vol_funding | 257 | +48.09 | 9.77 | 8/13 |
| all existing paper books | 312 | +53.59 | 10.72 | 10/13 |
| all paper books + vol_funding | 360 | +42.69 | 12.77 | 10/13 |

Daily-R correlation of `vol_funding` with adaptive 0.286, c2_base 0.176, c2_ft 0.224, c2_short 0.245, gold 0.123. **Conclusion:** at existing risk budget, adding vol_funding to the combined book lowers return and raises drawdown; keep it as a separate isolated research paper book; **no allocation or risk-limit increase recommended or made**.

### 2.5 Why new C2 variants had produced no accepted trades
`c2_no_trades_diagnosis.json` (live snapshot + cached research replay):
- New `c2-ft-paper` and `c2-short-paper` started 2026-12-15T03:47Z; in ~24h they processed **64 pair-bars**, observed **2 raw C2 signals**, both ADA/USDT SHORT.
- First signal (16:00Z Dec 15 bar): settled rate 3.869e-5; SHORT carry **+0.00003869 (0.3869 bp)**, threshold +0.00005 (0.5 bp); short by **0.1131 bp** → correctly `filtered` (reason recorded).
- Second signal (00:00Z Dec 16 bar) passed the gate and **both books entered ADA short at the 04:00Z cycle** (entry 0.122 / 0.1219; stop/target recorded; 1 open, 0 closed).
- Historical 365d replay (8 pairs, 17,520 pair-bars): raw signals **2,261** (0.129/pair-bar); funding pass rate **21.3%** tailwind, **19.5%** short-only. Expected raw signals in 64 pair-bars ≈ 8.3 but market clustering gave 2; no engine/filter defect. **No filter loosened.**

---

## 3. Official Playwright CLI installation, skill and page-by-page QA

### 3.1 Install / verify
- `npm view @playwright/cli` → **0.1.26**, repository `git+https://github.com/microsoft/playwright-cli.git`, Apache-2.0, integrity `sha512-8MtcuWmPapsavTuDiT1Es1f4IQmxKPUoUIhyutUjVNfz2hSoB6xti9PV8TLqV8qw2QH0STv+4MbS75AF4shBCA==`; globally installed at `/home/ubuntu/.local/lib/node_modules/@playwright/cli`.
- CLI needed Chrome-for-Testing matching playwright-core: ran `playwright-cli install-browser chrome-for-testing` → Chrome for Testing **160.0.8195.19** (`chromium-1259`, `chromium_headless_shell-1259`); smoke test open/snapshot/close passed.
- Reusable skill added: `.agents/skills/playwright-cli-qa/SKILL.md` (setup, session isolation, compact snapshot/JSON workflow, console/network/overflow checks, screenshots/traces, separate-worktree defect fixing, honest handoff).

### 3.2 Isolated synthetic QA environment
`tools/v19_qa_env.py` creates disposable SQLite DB + config + synthetic users/trades/signals in `/tmp/vizhi-v19-qa`, serves real Flask app at `127.0.0.1:8619` with deterministic fake public quotes/OHLC (no keys, no exchange orders, no production/staging/paper state touched). Accounts: admin, Alice (paper Supply&Demand with known closed/open trades), Bob (paper Adaptive), Dave (real-mode closed trades), Carol (unverified), plus fresh registered user via UI. Known arithmetic expected: Alice realised +$15.50, open +$5.00, MTM $1020.50, today +$7.50, closed 3 / wins 2 / 66.7%; Dave 4 closed trades total +$15.00 = +$10/−$4 (today) +$6 (yesterday) +$3 (two days ago), win rate 75%.

### 3.3 Final page-by-page run
Driver `tools/v19_playwright_qa.py` using **only** `playwright-cli` actions (`open`, `snapshot`, `fill`, `click`, `select`, `check`, `eval`, `screenshot`, `console`, `requests`); evidence `qa_evidence.json`, screenshots 30 desktop + 13 mobile + 2 extra, short trace zip (`traces/trace-short-alice-login-reports-mybot.tar.gz`, 4.6 MB).
- **48 page records**, **0 defects/problems** in final run after fixes; **0 horizontal overflow** at 1280px and 390×844; **0 API responses ≥400** on normal flows; 0 unexpected console errors (only intentional invalid-reset page returns 400 with allowed error; reference-chart external TradingView iframe logs third-party CORS/Permissions-Policy messages in earlier run and was cleared; not an app API error).
- Coverage: `/login` valid/invalid/password toggle; `/register` -> `/welcome`; `/forgot-password`; `/reset-password` invalid; `/terms`,`/privacy`,`/risk`; `/verify-email` pending+resend; `/` dashboard KPIs, open positions, resting orders, closed today, signals incl. rejected reason, market pulse, performance details, Chart.js equity chart, range buttons 7D/30D/All, Close-all modal cancel (no position change), reference chart expand; `/reports` empty paper/live notes, Dave daily table, 3 charts, lifetime report modal open/close; `/settings` account risk save/reload/restore, Telegram unconfigured state, wrong-current-password error; `/mybot` running state, paper-only mode refusal, empty API validation, exchange picker, LightweightCharts OHLC + 4h switch, stop/start bot; `/billing` payment destinations, invalid ref validation, successful payment submission -> pending, request-live; `/monitor`, `/admin`, `/admin/accounts` (confirm pending payment, approve Live request, verify email), `/admin/terminal`, `/lab`, admin `/settings` price check + save config persistence; mobile bottom tabs, More sheet navigation, status sheet, all main pages at 390px.

### 3.4 Confirmed defects fixed in separate worktree + regression tests
Separate worktree `/home/ubuntu/edge-v19-qa-fix`, branch `fix/v19-playwright-qa`, commit `bd5e705` (cherry-picked to V19 as `bf5aa25`). Tests: `tests/test_v19_playwright_qa_regressions.py` **4 passed** (plus targeted existing dashboard/accounts/security **49 passed** total).

| Defect found | Fix | Regression test |
|---|---|---|
| Dashboard paper chart summary displayed MTM Equity `$1020.50` but computed "Since start" from realised `pnl_pct` `+1.55%` (should `+2.05%`). | `dashboard/static/js/dashboard.js`: compute Since start from shown equity/start equity. | `test_paper_dashboard_since_start_matches_mtm_equity` (real browser, seeded paper book) |
| Admin Accounts "Mark email verified" posted `{kind:'verify'}` to `/api/admin/accounts/decide` → `400 Unknown decision kind`; user unverified. | `dashboard/templates/admin_accounts.html`: use `/api/admin/accounts/verify_email` with `{id}`. | `test_admin_mark_email_verified_uses_verify_endpoint` (UI click + DB verified + no HTTP errors) |
| Billing Request Live first posted `{}` → 400 "Select your exchange first", then JS auto-selected and retried; normal flow produced a failed request/console error. | `dashboard/account_routes.py` accepts optional `exchange` and persists selection before request; `billing.html` sends selected exchange in one POST (removed retry hack). | `test_billing_request_live_sends_exchange_in_one_clean_request` + `test_request_live_api_accepts_selected_exchange_in_same_post` |

Residual/tooling notes: external TradingView widget is third-party (can log CORS/permissions policy messages depending on network/CDN; reference chart rendered child and `TradingView` object in isolated test); no browser automation runs against real accounts/exchange keys; QA env synthetic quotes/candles only.

---

## 4. Token / Free Pi usage discipline
- Strict policy tests: `tests/test_freepi_audit_policy.py` **17 passed**; only server-verified `free_unlimited` ids allowed (`glm-5.3-flash`, `deepseek-v4.1-flash`, `particle`), no `free`/premium/extra/paid fallback; disallowed `--models` refused; account-level wait codes stop with `retry_after` and no retry loop.
- Daily accounting (2026-12-16 UTC): baseline post-reset 4,000 credits / $0.40. V18 r2 audit (`deepseek-v4.1-flash`): 1993→1143 credits; closure audit (`deepseek-v4.1-flash`): 1143→**769** credits; final snapshot 06:18Z: `remaining_credits_today=769`, `remaining_usd_today=$0.076925`, `spent_usd_today=$0.323075426`, `credit_usd=0`, `request_count_today=184`, allowance 4000, premium/bonus 0, `lane=standard`. Purchased credits remained **0** throughout; no `/buy-credits`; no paid model.
- One `glm-5.3-flash` implementation attempt failed with `upstream_error` (model overloaded) after 583s and was not retried on that model; `deepseek-v4.1-flash` then succeeded for both implementation and closure audits (single attempt each; no continuous retry loops). Actual credit consumption is monitored/verified (tiny micro-probe zero deltas were previously withdrawn; see `FREEPI_MODEL_USAGE_AUDIT.md`).

---

## 5. Continuous paper-book monitoring

Final snapshot: `research/external_tech/evidence/v19/forward_status.json` / `.md` (2026-12-17 10:20Z; earlier 30-min watcher `/tmp/opencode/v19_watch.jsonl` through 2026-12-16 18:49Z). Tool: `tools/v19_forward_monitor.py` (read-only; accepted/rejected signals, open positions, closed trades, realised, unrealised/open funding, health/cycles/services).

| Book | Unit | Cycles | Equity | Return % | Realised | Unrealised | Open | Closed | PF | Accepted | Rejected |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| c2_original | vizhi-c2-paper | 3140 | 1035.7966 | +3.5797 | +29.2955 | +6.4068 | 5 | 8 | 6.759 | 13 | 69 |
| c2_funding_tailwind | vizhi-c2-ft-paper | 656 | 995.2469 | −0.4753 | 0 | −4.7789 | 3 | 0 | — | 3 | 8 |
| c2_short_only | vizhi-c2-short-paper | 655 | 994.9703 | −0.5030 | 0 | −5.0555 | 3 | 0 | — | 3 | 8 |
| vol_funding_tailwind | vizhi-vol-fund-paper | 336 | 997.1695 | −0.2831 | −5.1563 | +2.3278 | 1 | 1 | 0.0 | 2 | 2 |

- All **eight** services active: 7 pre-existing (`vizhi-staging-engine`, `vizhi-staging-web`, `vizhi-c2-paper`, `vizhi-c2-ft-paper`, `vizhi-c2-short-paper`, `vizhi-stability-monitor`, `vizhi-collector`) + isolated `vizhi-vol-fund-paper`.
- **Host maintenance restart:** at **2026-12-17T06:49:13–25Z** host `unattended-upgrades` upgraded `libpython3.12t64` and `needrestart` restarted all eight Python services (journal shown in `v16_7_report_status.json`). No host reboot (boot_id unchanged); state files persisted and cycle counters continued (C2 3097→3138+, vol 294→336); monitor raised one `service_restart` alert and resumed; no trades lost. This occurred outside the V16.7 2026-12-15T17:57Z window.
- **New C2 variants have accepted trades and movement:** 3 accepted / 8 rejected each, 3 open each, unrealised −$4.78 / −$5.06; no filter loosened.
- **`vol_funding_tailwind` first forward trades:** 2 accepted / 2 rejected (both filtered by funding headwind: ETH carry 4.13e-5, DOGE 8.4e-6 < 5e-5), 1 open / 1 closed. Closed: BTC short entered 2026-12-16T16:04:47Z, stopped 2026-12-17T04:00Z after 3 bars, **−1.031 R = −$5.1563** (funding received +$0.0068); open: LTC short (entry $41.06, stop $42.886, target $35.583), unrealised +$2.3278. Equity $997.1695, book health at 10:20Z `ok` (337 cycles, max DD 0.453%, 0 unresolved funding, error null). Still far below any qualification (100 closed trades) — observation only.
- Staging paper books (DB read-only): Adaptive **11 closed −$0.9903** (3 wins; 11 accepted / 31 rejected SAME_SIDE_CAP), Gold user2/user3 each 1 open XAU short (1 accepted each), heartbeat 10:19Z fresh; staging unrealised P&L not exposed by DB (no mark feed; reported null, not fabricated).
- Existing paper books preserved; no real-money order; no config/risk/strategy change to deployed staging.

---

## 6. V16.7 monitoring window verification

### 6.1 First completed 24h window `20261215T1757Z-24h` — **FAIL (bookkeeping; runtime green)**

Report: `/home/ubuntu/edge-report-v16-1/research/external_tech/evidence/releases/v16.7/20261215T1757Z-24h/REPORT.md` (timer run 2026-12-16T18:09:36Z, pushed on `ops/release-evidence` as `835c677`).

| Check | Result |
|---|---|
| Verdict | **FAIL** — single failure `baseline C2 continuity missing` |
| Samples | expected 97 / collected 97 / matched 97, missing 0, failed 0, duplicate records 0 |
| Duration | complete (2026-12-15T17:57:25Z → 2026-12-16T17:57:25Z) |
| Gaps / monitor restarts / numbering resets | 0 / none / none |
| Service identity vs baseline | unchanged (none); host reboot `False` |
| Runtime verification | `ok: true`, `critical: []` |
| Financial integrity | fingerprint consistent; expected growth fields only (`paper_funding_*`, `funding_coverage_rows`, `trades_rows`) |
| C2 in window | equity 1045.6977 → 1070.6499 (+24.9522), max DD 0.906%, 288 snapshots, 5 open at close |
| Staging books in window | Adaptive 0 closed, 2 open, DD 0%; Gold users 2/3 0 closed, 1 open each |

**Root cause:** the baseline (`/home/ubuntu/edge-staging/evidence/v16-7/baseline.json`) was captured via the `tools/release_baseline.py` CLI, which defaulted `c2={}`; the report's `require_c2` continuity check correctly refused to PASS. The fail-closed check is not weakened and the FAIL is not re-labelled — the report and baseline are preserved as history.

**Fix (`ops/release-evidence` `3737743`, pushed):**
- `release_baseline.snapshot_c2()` reads and validates `cycles`/positive `equity`/positions; `capture(c2_state=...)` fails closed (`BaselineError`, no file written) on unreadable/incomplete state; CLI requires `--c2-state`;
- `staging_deploy` passes `c2_state` through the same validated reader (no silent `{'error': ...}` baseline);
- 10 new regression tests (`TestBaselineC2Capture`) covering valid snapshot, unreadable state, incomplete/negative/bool states, CLI requirement, deploy-source use; repaired the stale V16.1-config test to read the active `v16_7_report.json`. `tests/test_v16_2_missing_evidence.py`: **44 passed**.

### 6.2 Recaptured window (in progress)

- Host maintenance restart (06:49Z, §5) had changed service PIDs/collector PIDs, so a fresh baseline was required anyway. Captured with the fixed CLI at the monitor sample timestamp **2026-12-17T10:19:28.099497Z**: `baseline-20261217.json`, C2 cycles **3139** / equity 1035.7966 / 5 positions, current service & collector identities, deployed commit `cbf4dee` verified in `/home/ubuntu/edge`.
- `deploy/v16_7_report.json` baseline repointed to the new file; commit `3737743`. Today's 18:09Z timer run will fail closed (`first observation window has not completed yet`, exit 2, no evidence written); the **first valid 24h report is due 2026-12-18T18:09Z** covering 2026-12-17T10:19:28Z → 2026-12-18T10:19:28Z.
- Historical V16.2/V16.3 baselines/reports and the failed V16.7 baseline (`baseline.json`) remain untouched. Monitor heartbeat 2026-12-17T10:19Z: ok, 162+ samples, critical `[]`, no missed samples.

---

## 7. Remaining limitations / non-claims
- No strategy qualified; VOL funding book has 1 closed forward trade (stop) and the C2 variants 0 closed (3 open each) — the 100-closed-trade floor is far away; forward results are observations, not qualification.
- 730d monthly consistency weak (14/24 positive, 58.3%; holdout 50%); unseen active-month positive share 41%; LONG side negative on 730d; ATOM negative pair; unseen period single 8-pair era with lower edge.
- V18-CONT-1 (`n=328`) was post-hoc overlay; V19 causal gate-first stream (`n=357`) changes 30 trades/one missing; forward book max 5 vs uncapped 11–12 concurrent; capped portfolio assessed separately.
- Raw-ms funding convention shared with research; audit disclosed 53/357 gate flips and 88 uncharged exit-boundary settlements under strict 8h canonicalization; changing needs preregistration.
- Independent audit residuals R1–R3 (M1 test non-discriminating under faithful fetcher; docs "four files" nit events lazy; fetch_entry_ltf exception path delegated to cycle handler); M3/H1 disclosed.
- Staging DB paper unrealised P&L unavailable without a mark feed; reported null.
- Professional TradingView third-party widget logs external CORS/permissions policy messages in some environments; core charts (Chart.js equity/reports, LightweightCharts mybot) rendered and were checked.
- **V16.7 window `20261215T1757Z-24h` is FAIL** (`baseline C2 continuity missing` — baseline captured via CLI defaulting `c2={}`); runtime evidence for that window was green and the fail-closed report check was correct. Root cause fixed and tested in report tooling `3737743`; the recaptured window (`baseline-20261217.json`, anchored 2026-12-17T10:19:28Z) cannot produce its first valid 24h report before **2026-12-18T18:09Z**. That report is not yet verified here.
- The 2026-12-15T17:57Z baseline was a forward corrected baseline, not a reconstruction of the 2026-12-14 deployment instant; original historical baselines/reports untouched. The failed V16.7 baseline is preserved untouched beside the recaptured one.
- Host `unattended-upgrades` restarted all eight Python services at 2026-12-17T06:49Z (libpython3.12 upgrade via needrestart); state persisted and no trades were lost, but it reset service/collector identities and forced the recaptured baseline.
- No production deployment, no live exchange key/OAuth/withdrawals/trading, no real-money order, no paid credits, no risk-limit/config change to deployed staging; all changes are in research/fix branches and report tooling; one isolated research service added (`vizhi-vol-fund-paper`).

## 8. Evidence index
- `research/external_tech/evidence/v19/V19_PREREGISTRATION.md`
- `vol_funding_gate_first.json`, `unseen_data_manifest.json`, `unseen_validation.json`, `advanced_research.json`, `portfolio.json`, `c2_no_trades_diagnosis.json`, `forward_status.json/.md`, `v16_7_report_status.json` under `research/external_tech/evidence/v19/`
- V16.7 report evidence: `/home/ubuntu/edge-report-v16-1/research/external_tech/evidence/releases/v16.7/20261215T1757Z-24h/` (`REPORT.md`, `summary.json`, push `835c677`); failed baseline `/home/ubuntu/edge-staging/evidence/v16-7/baseline.json`; recaptured baseline `/home/ubuntu/edge-staging/evidence/v16-7/baseline-20261217.json`; report-tooling fix commit `3737743` (`ops/release-evidence`, pushed) with `tests/test_v16_2_missing_evidence.py` 44 passed.
- `research/external_tech/evidence/v19/vol_funding_impl/parity.json`
- `research/external_tech/evidence/v19/vol_funding_impl_audit/` (`V19_VOL_FUNDING_IMPLEMENTATION_AUDIT.md`, meta/log/session, `parity_after_fix.json`, `tests_after_fix.log`, `runtime_safety.json`, credit snapshots)
- `research/external_tech/evidence/v19/vol_funding_impl_closure/` (`V19_VOL_FUNDING_CLOSURE.md`, meta/attempt log/session, `credit_before/after.json`, `runtime_before/start.json`)
- `research/external_tech/evidence/v19/playwright_qa/` (`qa_evidence.json`, `screenshots/` 45 PNG, `traces/trace-short-alice-login-reports-mybot.tar.gz`)
- Code: `tools/v19_vol_funding.py`, `v19_unseen_validation.py`, `v19_research_extra.py`, `v19_portfolio.py`, `v19_c2_diagnosis.py`, `v19_fetch_unseen.py`, `v19_forward_monitor.py`, `v19_qa_env.py`, `v19_playwright_qa.py`; implementation in `edge-vol-funding` `research/vol-funding-v1` @ `13fe839`.
- Tests: `tests/test_v19_playwright_qa_regressions.py` (4), `tests/test_freepi_audit_policy.py` (17), implementation `tests/test_vol_funding_engine.py` (36) + paper suite (127), report tooling `tests/test_v16_2_missing_evidence.py` (44 passed).
- `STRATEGY_EXPERIMENT_LEDGER.md` V19 rows, `WORK_PROGRESS.md`, `FINAL_OWNER_HANDOFF.md`, `FORWARD_PAPER_TRADING_STATUS.md`, `.agents/skills/playwright-cli-qa/SKILL.md`.
