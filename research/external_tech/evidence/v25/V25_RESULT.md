# V25 Research Reset — Honest Failure Report

**Generated (UTC):** 2026-12-23T10:39:32.887766+00:00  
**Mode:** research-only; no strategy/config/risk/paper-state/service/production change; no real-money orders.  
**Outcome:** **NO CANDIDATE QUALIFIED** — all three pre-registered hypotheses were rejected on at least one pre-registered gate. New V25 experiments stop here.

## 1. Pre-registration, data and verification

- Pre-registration commit: `d5909e04b4aae976a5e4c1a08365fbad6ace3965` (file hashes recorded in `prereg/PREREGISTRATION_COMMIT.json` before data fetch).
- Validation data manifest: file SHA-256 `fd183597e29c9c81849465472964b0102b7a82572f7abe0fdbfa8d05633a9968`, canonical self-hash `88b49a50d0c156514d1ab8e4b88728031d2bebc665636d9d44843ad23e26139f`; self-hash reproducible = `True`; 12 pairs, 391,256 1h bars, 71,051 settled funding rows, zero missing/duplicate/OHLC/funding-boundary errors.
- Window: `2025-01-06T00:00:00Z` .. `2026-12-22T00:00:00Z` (715 UTC daily buckets, 2025-01-06..2026-12-21).
- Costs: 7 bps/side baseline, 14/21 bps/side 2x/3x stress, all settled funding `(entry, exit]` including exit boundary; 1x gross, no leverage.
- Data-quality/causality: `True`; raw-file hash checks all ok; pre-registration files unchanged; clean-room second verifier parity `True`.
- Native CLI credit: all 4 V25 sessions (1 DeepSeek research + 3 GLM pre-reg reviews, 10:02–10:19Z) showed Free Unlimited and unchanged `/usage` before/after (4,000/4,000 free, credit 0, bonus 1,000; delta 0; zero server tools). A final no-prompt recheck at 10:39Z read 3,769/4,000 because a concurrent SK session made two `web_search` tool calls at 10:36:41Z (2 × 115.5 = 231 credits; exact match 4,000→3,769). V25 native CLI credit consumption = 0; see `V25_FINAL_CREDIT_CHECK.json`.
- Note: the first fetch attempt failed closed because Binance settlement timestamps have 1–2 ms jitter beyond the raw cutoff; the fetch tool was corrected to request the final settlement within the documented 60s hour-grid tolerance (no rule/threshold change; no data before pre-registration commit existed).

- Implementation note: an initial raw run exposed that trade/weekly PnL had been computed multiplicatively (open-to-open) while protocol §6 prescribes the linear hourly fixed-base engine. The implementation was corrected to the exact protocol §6 equations (no rule, threshold or gate changed); afterwards simulated-vs-trade and simulated-vs-weekly differences are 0.0 and clean-room parity passed. Final evidence is the corrected run.
## 2. Headline results (1x costs, net of fees and settled funding)

| Hypothesis | n | Total net | Mean net | PF | Sharpe (ann.) | maxDD | P(DD>=15%) | BH q | DSR | PBO | Verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| V25-H1-SESSION-MOMENTUM | 8458 | -101.3575% | -0.0120% | 0.633722 | -5.332 | 103.73% | 1.0000 | 1.0000 | 0.0000 | 0.0000 | **REJECT** |
| V25-H2-XS-FUNDING-CARRY | 102 | +143.0907% | +1.4028% | 2.26003 | 2.164 | 12.04% | 0.4636 | 0.0048 | 0.0000 | 0.0000 | **REJECT** |
| V25-H3-VOLSHOCK-REVERSAL | 2602 | -77.2398% | -0.0297% | 0.7115 | -2.372 | 83.09% | 0.9996 | 1.0000 | 0.0000 | 0.0000 | **REJECT** |

## 3. Simple benchmarks and no-trade baseline

| Benchmark | Total net | Sharpe (ann.) | maxDD |
|---|---:|---:|---:|
| NO_TRADE | +0.0000% | 0.000 | 0.00% |
| BUY_HOLD | -108.0849% | -0.653 | 131.81% |
| ALWAYS_LONG_SESSION | -99.5152% | -3.716 | 111.27% |
| STATIC_LS | -20.4605% | -0.510 | 33.70% |
| CONTINUATION | +16.5265% | 0.515 | 16.11% |

Comparison: H1 underperformed NO_TRADE, BUY_HOLD and ALWAYS_LONG_SESSION; H3 underperformed NO_TRADE and BUY_HOLD and lost while its same-event CONTINUATION benchmark was positive; H2 beat NO_TRADE/BUY_HOLD/STATIC_LS on return and Sharpe (BH p=0.0048, PBO=0.00) but **failed** the pre-registered drawdown-risk gate (P(DD>=15%) = 0.4636 > 0.10) and DSR gate (DSR = 0.0 at 110 trials), so it is rejected. No gate is weakened or overridden.

## 4.1 V25-H1-SESSION-MOMENTUM — REJECT

- Fixed rule result: n=8458, total net -101.3575%, mean net -0.0120%, PF=0.633722, price=-2.2613%, funding=-0.4196%, fees cost=98.6767%.
- Cost stress: 2x net -200.0342% PF=0.410203; 3x net -298.7109% PF=0.2706.
- Halves: {"early": -0.46568890009544694, "late": -0.5478864912189919}; positive quarters: 0/8; max quarter share: None.
- Risk bootstrap: P(DD>=15%)=1.0, P(DD>=10%)=1.0, block=1.0 (politis_white_flat_top_c2), seed=20260101.
- Sides/legs: {"LONG": {"n": 4058, "net": -0.48710978620949075, "share": 0.4797824544809648, "mean": -0.00012003691133797209}, "SHORT": {"n": 4400, "net": -0.5264656051049481, "share": 0.5202175455190352, "mean": -0.0001196512738874882}}; max pair share: None.
- Failed gates: **G2_net_return, G3_profit_factor, G4_cost_stress, G5_halves_quarters, G6_sample_sides_concentration, G7_benchmarks_risk, G8_multiple_testing**.

| Gate | Passed | Key value |
|---|---:|---|
| G2_net_return | FAIL | `{"n": 8458, "total_net": -1.0135753913144387, "mean_net": -0.00011983629597002114, "daily_total_net": -1.01357539}` |
| G3_profit_factor | FAIL | `{"pf": 0.633722, "pf_inf": false, "threshold": 1.1}` |
| G4_cost_stress | FAIL | `{"2x": {"total_net": -2.000342057981106, "mean_net": -0.00023650296263668787, "pf": 0.410203, "pf_inf": false}, "3x": {"total_net": -2.987108724647772, "mean_net": -0.00035316962930335446, "pf": 0.2706, "pf_inf": false}}` |
| G5_halves_quarters | FAIL | `{"halves": {"early": -0.46568890009544694, "late": -0.5478864912189919}, "quarters": {"2025Q1": -0.10133967927789854, "2025Q2": -0.10287368077885112, "2025Q3": -0.23329366941341095, "2025Q4": -0.03288791671373064, "2026Q1": -0.2063187772808373, "2026Q2": -0.11` |
| G6_sample_sides_concentration | FAIL | `{"n": 8458, "min_n": 100, "by_side": {"LONG": {"n": 4058, "net": -0.48710978620949075, "share": 0.4797824544809648, "mean": -0.00012003691133797209}, "SHORT": {"n": 4400, "net": -0.5264656051049481, "share": 0.5202175455190352, "mean": -0.0001196512738874882}}` |
| G7_benchmarks_risk | FAIL | `{"sharpe_ok": false, "risk_ok": false, "sharpe": -5.331937, "bench_sharpes": {"NO_TRADE": 0.0, "BUY_HOLD": -0.65311, "ALWAYS_LONG_SESSION": -3.715549}, "risk": {"runs": 5000, "seed": 20260101, "block": 1.0, "block_source": "politis_white_flat_top_c2", "prob_dd` |
| G1_data_quality_causality_parity | PASS | `{"data_quality_ok": true, "errors": []}` |
| G8_multiple_testing | FAIL | `{"raw_p": 1.0, "bh_adjusted_p": 1.0, "dsr": {"sr_daily": -0.27908633, "dsr": 0.0, "expected_max_sr": 0.34426548, "trial_sr_variance": 0.018028754446019517, "n_trials": 110, "trial_sharpes_count": 7, "dsr_conservative_default": 0.0, "psr_vs_zero": 0.0}, "pbo": ` |
| G10_preregistration_integrity | PASS | `{"manifest_ok": true, "prereg_files_ok": true}` |
| G9_independent_reproduction | PASS | `{"parity_ok": true, "net_diff_pp": 7.505107646466058e-12, "funding_diff_pp": 1.0061396160665481e-14, "trades_exact": true, "daily_ok": true}` |

## 4.2 V25-H2-XS-FUNDING-CARRY — REJECT

- Fixed rule result: n=102, total net +143.0907%, mean net +1.4028%, PF=2.26003, price=+132.4276%, funding=+16.8231%, fees cost=6.1600%.
- Cost stress: 2x net +136.9307% PF=2.180026; 3x net +130.7707% PF=2.103314.
- Halves: {"early": 0.7878498440990117, "late": 0.6430570324457126}; positive quarters: 7/8; max quarter share: 0.2125454598382192.
- Risk bootstrap: P(DD>=15%)=0.4636, P(DD>=10%)=0.844, block=1.0 (politis_white_flat_top_c2), seed=20260101.
- Sides/legs: {"LONG": {"n": 102, "net": 0.5328141953700551, "share": 1.0, "mean": 0.005223668582059364}, "SHORT": {"n": 102, "net": 0.8980926811746692, "share": 1.0, "mean": 0.008804830207594797}}; max pair share: 0.2639482770745314.
- Failed gates: **G7_benchmarks_risk, G8_multiple_testing**.

| Gate | Passed | Key value |
|---|---:|---|
| G2_net_return | PASS | `{"n": 102, "total_net": 1.4309068765447246, "mean_net": 0.014028498789654162, "daily_total_net": 1.43090688}` |
| G3_profit_factor | PASS | `{"pf": 2.26003, "pf_inf": false, "threshold": 1.1}` |
| G4_cost_stress | PASS | `{"2x": {"total_net": 1.3693068765447245, "mean_net": 0.01342457722102671, "pf": 2.180026, "pf_inf": false}, "3x": {"total_net": 1.3077068765447248, "mean_net": 0.012820655652399263, "pf": 2.103314, "pf_inf": false}}` |
| G5_halves_quarters | PASS | `{"halves": {"early": 0.7878498440990117, "late": 0.6430570324457126}, "quarters": {"2025Q1": 0.05829281167737113, "2025Q2": 0.21277741354487503, "2025Q3": 0.21828920224148304, "2025Q4": 0.3041327600608684, "2026Q1": 0.24272861776984414, "2026Q2": 0.27934231369` |
| G6_sample_sides_concentration | PASS | `{"n": 102, "min_n": 40, "by_side": {"LONG": {"n": 102, "net": 0.5328141953700551, "share": 1.0, "mean": 0.005223668582059364}, "SHORT": {"n": 102, "net": 0.8980926811746692, "share": 1.0, "mean": 0.008804830207594797}}, "max_pair": 0.3776854047180792, "max_pai` |
| G7_benchmarks_risk | FAIL | `{"sharpe_ok": true, "risk_ok": false, "sharpe": 2.163991, "bench_sharpes": {"NO_TRADE": 0.0, "BUY_HOLD": -0.65311, "STATIC_LS": -0.510475}, "risk": {"runs": 5000, "seed": 20260101, "block": 1.0, "block_source": "politis_white_flat_top_c2", "prob_dd_ge_15": 0.4` |
| G1_data_quality_causality_parity | PASS | `{"data_quality_ok": true, "errors": []}` |
| G8_multiple_testing | FAIL | `{"raw_p": 0.00159984, "bh_adjusted_p": 0.00479952, "dsr": {"sr_daily": 0.11326848, "dsr": 0.0, "expected_max_sr": 0.34426548, "trial_sr_variance": 0.018028754446019517, "n_trials": 110, "trial_sharpes_count": 7, "dsr_conservative_default": 0.0, "psr_vs_zero": ` |
| G10_preregistration_integrity | PASS | `{"manifest_ok": true, "prereg_files_ok": true}` |
| G9_independent_reproduction | PASS | `{"parity_ok": true, "net_diff_pp": 6.661338147750939e-14, "funding_diff_pp": 4.0245584642661925e-13, "trades_exact": true, "daily_ok": true}` |

## 4.3 V25-H3-VOLSHOCK-REVERSAL — REJECT

- Fixed rule result: n=2602, total net -77.2398%, mean net -0.0297%, PF=0.7115, price=-45.0646%, funding=-1.8186%, fees cost=30.3567%.
- Cost stress: 2x net -107.5965% PF=0.621634; 3x net -137.9532% PF=0.543064.
- Halves: {"early": -0.5872112686785247, "late": -0.1851869106697136}; positive quarters: 2/8; max quarter share: None.
- Risk bootstrap: P(DD>=15%)=0.9996, P(DD>=10%)=1.0, block=1.011445 (politis_white_flat_top_c2), seed=20260101.
- Sides/legs: {"LONG": {"n": 1315, "net": -0.31481085725852803, "share": 0.505380476556495, "mean": -0.0002393998914513521}, "SHORT": {"n": 1287, "net": -0.4575873220897103, "share": 0.494619523443505, "mean": -0.0003555457048094097}}; max pair share: None.
- Failed gates: **G2_net_return, G3_profit_factor, G4_cost_stress, G5_halves_quarters, G6_sample_sides_concentration, G7_benchmarks_risk, G8_multiple_testing**.

| Gate | Passed | Key value |
|---|---:|---|
| G2_net_return | FAIL | `{"n": 2602, "total_net": -0.7723981793482382, "mean_net": -0.00029684787830447276, "daily_total_net": -0.77239818}` |
| G3_profit_factor | FAIL | `{"pf": 0.7115, "pf_inf": false, "threshold": 1.1}` |
| G4_cost_stress | FAIL | `{"2x": {"total_net": -1.075964846014905, "mean_net": -0.0004135145449711395, "pf": 0.621634, "pf_inf": false}, "3x": {"total_net": -1.3795315126815715, "mean_net": -0.0005301812116378061, "pf": 0.543064, "pf_inf": false}}` |
| G5_halves_quarters | FAIL | `{"halves": {"early": -0.5872112686785247, "late": -0.1851869106697136}, "quarters": {"2025Q1": -0.20852179166635085, "2025Q2": 0.00594258527309497, "2025Q3": -0.1421594596192526, "2025Q4": -0.24132944932426975, "2026Q1": -0.07238544991271573, "2026Q2": -0.0811` |
| G6_sample_sides_concentration | FAIL | `{"n": 2602, "min_n": 100, "by_side": {"LONG": {"n": 1315, "net": -0.31481085725852803, "share": 0.505380476556495, "mean": -0.0002393998914513521}, "SHORT": {"n": 1287, "net": -0.4575873220897103, "share": 0.494619523443505, "mean": -0.0003555457048094097}}, "` |
| G7_benchmarks_risk | FAIL | `{"sharpe_ok": false, "risk_ok": false, "sharpe": -2.371924, "bench_sharpes": {"NO_TRADE": 0.0, "BUY_HOLD": -0.65311, "CONTINUATION": 0.514904}, "risk": {"runs": 5000, "seed": 20260101, "block": 1.011445, "block_source": "politis_white_flat_top_c2", "prob_dd_ge` |
| G1_data_quality_causality_parity | PASS | `{"data_quality_ok": true, "errors": []}` |
| G8_multiple_testing | FAIL | `{"raw_p": 0.99870013, "bh_adjusted_p": 1.0, "dsr": {"sr_daily": -0.12415219, "dsr": 0.0, "expected_max_sr": 0.34426548, "trial_sr_variance": 0.018028754446019517, "n_trials": 110, "trial_sharpes_count": 7, "dsr_conservative_default": 0.0, "psr_vs_zero": 0.0001` |
| G10_preregistration_integrity | PASS | `{"manifest_ok": true, "prereg_files_ok": true}` |
| G9_independent_reproduction | PASS | `{"parity_ok": true, "net_diff_pp": 9.547918011776346e-13, "funding_diff_pp": 1.1622647289044608e-13, "trades_exact": true, "daily_ok": true}` |

## 5. Interpretation / limitations

- H1 (intraday session momentum): the first-hour sign did not survive 7 bps/side and 00:00 funding; price P&L was slightly negative and fees cost 98.68% of initial notional; 0/8 quarters positive; both sides negative; risk catastrophically below zero. Rejected.
- H2 (cross-sectional funding carry): positive net return/Sharpe and robustness to fee stress, halves/quarters, both legs and concentration, and PBO/BH looked favorable; however its 1x gross calendar-day bootstrap drawdown risk is far above the pre-registered 0.10 limit (P(DD>=15%) 0.4636) and DSR at 110 cumulative trials is 0.0. It is a high-risk factor that fails the risk/multiplicity gates, not a qualified candidate. It must not be promoted or tuned.
- H3 (volume-shock reversal): economic gates failed; price P&L negative after 4h holds and 7 bps/side fees; the same-event CONTINUATION benchmark was +16.53% (Sharpe 0.515) while contrarian H3 was -77.24%, i.e., the shock direction continued rather than reversed net of costs. Rejected.
- Validation universe was selected metadata-only by 24h quote volume (disclosed recency/selection-bias limitation); 12 pairs is a small cross-section; fees omit separately modelled spread/impact (2x/3x stress is the sensitivity); no spot legs/leverage. These strengthen rather than weaken the rejection.
- No candidate qualified; no retry, no threshold tuning, no new experiments. Paper monitoring continues unchanged; no production deployment or real-money trading.

## 6. Reproduction

Raw cache is `/home/ubuntu/vizhi-autonomous/public-data/V25` (not committed). From this worktree:

```bash
/home/ubuntu/edge/.venv/bin/python tools/v25_run.py
/home/ubuntu/edge/.venv/bin/python tools/v25_verify.py
/home/ubuntu/edge/.venv/bin/python -m pytest -q tests/test_v25_reset.py
```

Evidence files: `RESULT_V25.json`, `verification_v25.json`, `result_raw_v25.json`, `trades_V25-H*.csv`, `daily_pnl_v25.csv`, `DATA_MANIFEST_V25.json`, `prereg/`, `research/`.

