# Research defect ledger — V5 overnight audit

Baseline: `research/external-tech` @ `0e4ad94` (2026-12-06).
Every entry below was found by reading the implementation and then reproduced
with a test or a numeric cross-check **before** the fix. "Recomputed" means the
affected evidence files were regenerated and the report numbers updated.

| ID | Where | Defect | Reproduced by | Fix | Recomputed |
|---|---|---|---|---|---|
| D1 | `tools/mc_robustness.py::max_drawdown`, `tools/portfolio_bootstrap.py::compound_stats`, `tools/portfolio_mtm.py` | Drawdown started at the first **post-trade** equity, so a loss on the first trade counted as 0 % drawdown. For a book with a front-loaded loss the probability of a 10 % drawdown was understated. | `test_starting_equity_counts_in_first_bucket_drawdown` (one −1 R bucket at 1 % risk must give 1 %, old code gave 0 %) | Starting equity is prepended to every path (`start=1.0`, must be positive) | All `portfolio_*`, `mtm_*`, `regime_*` evidence |
| D2 | `tools/portfolio_bootstrap.py::book_metrics`, `tools/edge_monitor.py` | Equity curves and sequential monitoring used **entry** order. A trade entered first but closed last is realised last; monitoring falsely consumes future outcomes. | `test_book_metrics_use_realised_exit_order` (+3/−2/−1 entered in one order, realised in another: 3 R vs 2 R drawdown) | Sort realised metrics and monitor streams by `exit_dt`; concurrency still uses entry | `portfolio_*`, `edge_monitor_*` |
| D3 | `tools/meta_label.py::_num` | Missing feature values were filled with the **test frame's own median**, leaking test-set distribution into test features. | code inspection; no NaNs in the V4 features, so results happened not to move — the leak is latent, not harmless | Train medians are computed once and applied to train and test; medians persisted in the JSON | `meta_label_h8/c2` |
| D4 | `tools/edge_monitor.py` | (a) Detection delay was censored at the horizon and reported as a delay, mixing "never detected" with "slow"; (b) CUSUM was calibrated to a *median* run length but called ARL; (c) the baseline cutoff used entry dates, so a trade closed after the cutoff could enter the baseline; (d) CUSUM/Bayes were compared at unmatched false-alarm rates; (e) dead placeholder line. | `test_monitor_requires_positive_baseline`; simulation of H0/H1 streams in the tool | Detection probability and uncensored median reported separately; CUSUM and Bayes calibrated to a **matched 5 % false-alarm rate at 600 trades**; baseline uses exit dates; dead code removed; Bayes monitor added | `edge_monitor_h8/c2/adaptive` |
| D5 | `tools/portfolio_bootstrap.py::load_family` | Gold/Oil book contained 21 **spot shorts** of PAXG (not executable: no spot borrow) and 26 futures trades with `funding_complete=false` (understated cost). All previous Gold/Oil risk numbers were contaminated. | `test_gold_oil_drops_spot_shorts_and_incomplete_funding` | Executability and funding rules applied in `clean_trades`; drops counted in `data_quality` | `portfolio_gold_oil`, `mtm_gold_oil`, `regime_mc_gold_oil` |
| D6 | `tools/portfolio_bootstrap.py::_norm` | Rows with bad timestamps, non-finite R or duplicates were silently kept/skipped with no count; no validation of entry/exit ordering across the book. | tests for the loader and the data-quality block | Every drop is counted (`bad_timestamps`, `non_finite_r`, `missing_r`, `duplicate`) and surfaced as `data_quality` in all outputs | all portfolio/MTM evidence |
| D7 | `tools/portfolio_mtm.py::_run_one` | P&L was added as `risk_frac × R` although the position was sized on **equity at entry**; cash was additive instead of compounding. At 0.25 % risk the H8 drawdown read 10.6 % instead of 15.3 %. | cross-check against `prod(1+f·r)`; after fix `dd_realised == 0.153` vs direct 0.155 | Realised and unrealised P&L use `risk_amount` (currency at entry) | `mtm_*` |
| D8 | `tools/portfolio_mtm.py::bootstrap_dd_samples` | New coverage sampler computed **absolute** peak−equity instead of peak-relative drawdown, inflating the percentile comparison at high equity. | direct comparison with `compound_stats`, which divides by the peak | Divide by the running peak, same as `max_drawdown` | `mtm_*` historical percentile |
| D9 | `tools/portfolio_mtm.py::_run_one` | 39 s per book (pandas scalar lookups per bar). Correct but needlessly expensive on a 2-OCPU VPS. | `/usr/bin/time -v` before/after | Price matrix and event indices precomputed once; identical results to 1e-12 | `mtm_*` (2.5 s) |
| D10 | `tools/meta_label.py` (H8) | Six diagnostic rows have no matching base trade, and exit times are derived as `entry + bars×4h`. Verified that derived exits equal the recorded exits exactly on all 1 384 matched rows, so this is a documented limitation, not a live leak. | join check on `(pair, entry_dt)` | none (documented) | — |

## Verification of the fixes

```bash
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_v4_research_tools.py -q
# 19 passed
```

Numeric cross-checks used during the audit (all passing):

* H8 mtm realised drawdown 0.153 vs the direct compounded `prod(1+0.0025·r)`
  drawdown 0.155 (difference is the intra-trade cost accrual timing).
* `_replay_realised` reconciliation is 0.0 for a synthetic two-trade book.
* HMM parameter recovery on a simulated 2-state series: state accuracy 0.943,
  |Δμ| ≤ 0.011, relative σ error ≤ 0.011
  (`evidence/regime_hmm_validation.json`).

## Unresolved limitations (not defects)

1. **C2 unseen has no 1 h cache** for its 9 alt pairs in 2020-2022, so the
   mark-to-market engine cannot replay it. Its bootstrap risk remains valid
   but is not cross-checked against MTM.
2. **MTM is one historical path.** Bootstrap/regime distributions are the
   sampling evidence; the single path is used for calibration, not as a
   probability.
3. **Cost split inside a trade is an approximation.** Fees/slippage are charged
   half at entry and half at exit; funding is accrued on the 00/08/16 UTC grid.
   Total `cost_r` is exact (it reconciles to the dataset R), only its timing
   within the hold is modelled.
4. **Liquidation** triggers only when book equity reaches zero. Isolated-margin
   liquidation per position is not modelled because the datasets do not carry
   leverage or margin mode.
5. **Regime model** is 2-state Gaussian on daily R, fitted in-sample (a 70/30
   split is reported for parameter stability). It is a risk estimate, never a
   trading signal.

---

## V6 defect closure (2026-12-07)

Continuation of the same ledger; IDs D11–D18. Each entry was reproduced before
the fix and has a test or a reconciliation artefact.

| ID | Where | Defect | Reproduction | Fix | Status |
|---|---|---|---|---|---|
| D11 | `core/gold_oil.py::candles` | The engine requested every configured pair on the account's own venue. On Binance it asked for `CL/USDT` — a market Binance does not list — twice per cycle (1 173 failures in ~10 h). | `grep -c "CL/USDT: BadSymbol" /home/ubuntu/edge-staging/logs/bot.log` → 1173 | Venue support check before the fetch (`supports_symbol` / `markets`), fail-closed; a `BadSymbol`-type response is learned and cached so it is requested once, never again. No fallback venue is introduced. | **FIXED**; `test_candles_skip_a_market_the_venue_does_not_list`, `test_badsymbol_response_is_learned_and_not_retried` |
| D12 | `tools/portfolio_mtm.py` reconciliation | H8 showed a −0.0355100677 gap between MTM equity and the fixed-fraction replay. Audit shows it is **not** a ledger error: cash = 1 + Σ P&L holds to 2e−15 and risk_amount = f × basis holds exactly. The gap is the replay convention: the engine sizes at ENTRY on live equity, the replay compounds f·R in EXIT order. | `tools/mtm_oracle.py` on a dumped ledger | Decomposition recorded in every run: basis effect (equity vs cash, −0.007735) + overlap/order effect (−0.027775) = replay error (−0.035510). `--sizing realised` reproduces the same order effect, proving it is a convention, not unrealised P&L. | **EXPLAINED / ORACLE BUILT** |
| D13 | `tools/portfolio_mtm.py` loaders | Unlimited forward-fill meant a stale price could size a new entry; a cache hole was invisible because the grid was built from the pair's own bars. | `test_stale_prices_block_entries_and_are_counted` | Per-pair forward-fill bounded by `--max-stale-hours` (6 h default); an entry whose first available bar is later than that is refused (`stale_price`); stale marks are counted. | **FIXED** |
| D14 | `tools/portfolio_mtm.py` lifecycle | A trade whose recorded exit was after the last cached candle was dropped as `outside_grid` (Gold/Oil 67 → 66). | `test_exit_after_last_candle_is_still_settled` | The last recorded exit time is appended as a settlement bar; exit indices clamp to the grid; the trade settles at its recorded R. | **FIXED**; Gold/Oil back to 67 |
| D15 | `tools/portfolio_mtm.py` data | C2 unseen (2020-2022) had no 1 h cache, so MTM was impossible; cache files for the 9 alt pairs existed as `*_pre2022` segments and were not used. | n/a (coverage gap) | `candle_paths` concatenates pre-2022 + main segments, de-duplicates the boundary bar and reports bars/gaps/duplicates per pair. C2 unseen MTM now runs (908 trades, 22 685 bars). | **FIXED** |
| D16 | Demo funding verification | No read-only reconciliation existed; the funding record was only in a log. | `tools/demo_funding_verify.py` | Signed `FUNDING_FEE` income, balance, positions, open orders fetched read-only from the Demo host; compared with `funding.log` and the staging DB. Result: exact match (+0.01017418), 0 positions, 0 open orders. | **VERIFIED** |
| D17 | `paper_funding` table | The table exists but has 0 rows; funding evidence for staging paper trades lives only in `state.json`/logs, and the `trades` row has no funding column. | DB count | Recorded as a reconciliation gap (not a P&L error: C2 cash delta equals the sum of position funding exactly). | **OPEN (low)** |
| D18 | test suite skips | 8 tests were skipped for missing disposable MariaDB schemas. | `pytest -rs` | Ran them against disposable databases: `vizhi_edge_staging` (4) and two throwaway instances on 127.0.0.1:43367/43368 (4). All 8 pass; identities asserted by the tests themselves. | **CLOSED** |

### V6 verification commands

```bash
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_gold_oil.py tests/test_v4_research_tools.py -q
# 46 passed

STAGING_DATABASE_URL='mysql+pymysql://vizhi_v6:...@127.0.0.1:3306/vizhi_edge_staging' \
  PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_mariadb_staging.py tests/test_settlement_concurrency.py -q
# 11 passed

AUDIT_DEFECT_DB_URL='mysql+pymysql://root@127.0.0.1:43367/vizhi_defect_test' \
AUDIT_NATIVE_DB_URL='mysql+pymysql://root@127.0.0.1:43368/vizhi_native_test' \
  PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_independent_audit_cases.py tests/test_acceptance_execution_evidence.py -q
# 53 passed

PYTHONPATH=.:tests .venv/bin/python -m pytest tests/ -q -rs
# 1461 passed, 8 skipped (the 8 skips above are environment-gated and were executed separately)
```

---

## V22 staging/monitoring findings (2026-12-21)

The V1–V21 root-cause investigation added three confirmed issues; all are
staging/monitoring-only and none changes frozen mainnet strategies or paper
books. Evidence: `V22_ROOT_CAUSE_INVESTIGATION_REPORT.md`,
`research/external_tech/evidence/v22/ROOT_CAUSE_EVIDENCE_MATRIX_V22.md`.

| ID | Where | Defect | Reproduction | Status |
|---|---|---|---|---|
| CD-01 | `/home/ubuntu/edge-staging/config.yaml` + `core/exchange_handler.py` | Staging paper engine uses Binance Futures **testnet** market data (`use_testnet: true`, no `demo_api_url` → CCXT `set_sandbox_mode(True)`). Testnet wicks/targets can differ from mainnet. | `tools/v22_staging_testnet_audit.py`: 11/11 closed staging adaptive exits match testnet 1m replay, 10/11 mainnet; AVAX trade #2 testnet TP (+2.55 R) vs mainnet stop-on-fill-bar (−1 R); `bot.log` logs `Enabled binance Sandbox / Testnet mode.` | **CLOSED — policy D-V22-03 Option A (2026-12-21):** staging formally declared `staging_ops_testnet_only` and excluded from strategy evidence; report JSON/Markdown carry `evidence_class`/`strategy_evidence:false` and policy text; no config/service change. All-books audit (`staging_all_books_audit.md`) classifies 11/11 closed trades, `supply_demand` 0 trades, `gold_oil` 2 open. |
| CD-02 | `staging_verify.py` | `(d['age_s'] or 1e9) <= 180` treats valid `age_s=0.0` as missing; caused V16.7 `20261219T1019Z-24h` false FAIL. | Reproduced in V20; fix branch `fix/v20-monitor-heartbeat-zero` @ `217609c` with `age_within()` + 3 regression tests; targeted suite 57 passed, 2 warnings. | **FIXED & DEPLOYED 2026-12-21 06:10:53Z** at `217609c89213b613a447c8b2ef3288ca46e57294` per D-V22-02; only `vizhi-stability-monitor` restarted (PID 1861416→1944684, NRestarts 0), trading service PIDs unchanged; `staging_verify.py --since 2026-12-21T06:00:00Z` ok; expected one-sample `monitor_restart` at 06:10:58Z, recovery verified next sample (`P0_4_MONITOR_FIX_DEPLOYMENT.md`). |
| CD-03 | Staging DB / reports | No live mark feed for open positions; unrealised P&L reported `null` and XAU marks unavailable (users 2/3 open XAU short since 2026-12-10). | Read-only DB/snapshot inspection; `bot.log` `no mark for XAU/USDT`. | **MITIGATED per D-V22-04 (2026-12-21):** `core/funding_summary.py` adds per-position `mark_price`/`mark_source`/`mark_status`/`unavailable_reason` and top-level `unavailable_reasons`/`mark_status`; `daily_paper_report.py` and `paper_report_collector.py` emit explicit `unavailable` valuation, never treat null as zero/complete, and show marks or explicit reasons in Markdown. No mark fabricated; read-only audit `staging_all_books_audit.md`. |

No mainnet C2/VOL engine, data, funding or execution defect was found: exact
parity 34/34 C2 + 3/3 VOL trades, 1m replay 48 trades 0 errors, Binance 19/19
complete, funding reconciles max diff 4.7e-05 USD.

## P2-3 investigation correction (2026-12-21)

| ID | Where | Defect | Reproduction / evidence | Status |
|---|---|---|---|---|
| P23-CD1 | `tools/v22_market_condition_study.py` (`btc_context`, `pair_hold_return`) | V22 descriptive market-condition study used `btc[btc['ts'] <= entry_ms]`, including the entry-time 4h bar whose close/high/low are future at decision time; `pair_hold_return` also included bars beyond `exit_ms` (`ts <= exit_ms + 4h`). Its high/low-vol labels were non-causal descriptive buckets (also using a cross-trade median of 30d realized vol, not causal trailing ATR ranks). | Inspected source; P23 pre-registered causal analysis (`p23_common._at_closed_bar`: `ts + 4h <= entry_ms`; hold bars `entry_ms <= ts < exit_ms`) found different forward hold counts (BTC rose 29/37 vs prior claim 25/37; pair rose 27/10 vs 23/14). Original artifact preserved at `research/external_tech/evidence/p23/V22_market_condition_study_original_non_causal.*`; V22 script/evidence corrected in place under owner T0 approval (2026-12-21) with causal closed-bar context and hold window; original preserved under evidence/p23; V22 report numbers updated; P23 causal ATR-rank buckets authoritative for P2-3. | **FIXED (research tool/evidence) 2026-12-21; no strategy/risk/config/paper-state change.** |
