# V24-T1 result — C2/VOL causal BTC regime/side guard

- Trial ID: `V24-T1`
- Generated UTC: 2026-12-21T16:21:21.225993+00:00
- Pre-registration SHA-256: `138cc1c8f0d050c5f72ade6dc342ef185abec4e8827ccc07b5d6ee699257d4f7`
- Fresh manifest SHA-256: `ac2c25a5d787c34c059f021d51a940f6697f46bf95bd3b433597dd42b0a6babd`
- Verdict: **REJECT**
- Reason: failed gates: net_expectancy, profit_factor, drawdown_no_worse, year_bucket_stability, chronological_halves, cost_stress, mtm_cross_check, multiple_testing
- Fresh data: `/tmp/data/fresh` (read-only), validated manifest `research/external_tech/evidence/v24/T1/DATA_MANIFEST_T1.json`
- Rules: frozen C2 `trend_pullback` and frozen V19 gate-first `VOL_EXPANSION_4H` + funding tailwind (`carry >= +0.00005`), 7 bps/side fee, all settled funding events in hold, next 4h open, stop-first/gap-at-open.
- Single fixed guard G: reject SHORT entry when causal `btc_trend == bull` OR `btc_reversal == reversal_up`; fail closed on missing/undefined BTC context; LONG unfiltered.

## Fixed gates

| Gate | Result |
|---|---|
| data_quality | true |
| causality_no_lookahead | true |
| truncation_parity | true |
| baseline_parity_trade_for_trade | true |
| sample_adequacy | true |
| net_expectancy | false |
| profit_factor | false |
| drawdown_no_worse | false |
| year_bucket_stability | false |
| chronological_halves | false |
| cost_stress | false |
| side_split_reported | true |
| portfolio_drawdown_bootstrap | true |
| mtm_cross_check | false |
| multiple_testing | false |
| independent_reproduction | true |

## Primary metrics (fresh T1, full window, net of costs)

| Arm | n cand/base | exp R cand/base | PF cand/base | total R cand/base | maxDD R cand/base | win% cand/base |
|---|---:|---:|---:|---:|---:|---:|
| V24-T1-C2 | 1195/1391 | -0.0062/-0.0050 | 0.9902/0.9921 | -7.44/-6.99 | 102.98/95.12 | 34.39/34.44 |
| V24-T1-VOL | 742/900 | 0.0838/0.0406 | 1.1552/1.0726 | 62.15/36.58 | 32.59/47.98 | 40.84/39.56 |
| B-C2-reference (no funding filter) | 2603/- | 0.0575/- | 1.0906/- | 149.57/- | 109.72/- | 35.88/- |

## Side split and chronological halves

| Arm | Side | n | exp R | PF | maxDD R |
|---|---|---:|---:|---:|---:|
| V24-T1-C2 candidate | LONG | 117 | 0.0006 | 1.0010 | 19.66 |
| V24-T1-C2 baseline | LONG | 117 | 0.0006 | 1.0010 | 19.66 |
| V24-T1-C2 candidate | SHORT | 1078 | -0.0070 | 0.9890 | 107.30 |
| V24-T1-C2 baseline | SHORT | 1274 | -0.0055 | 0.9913 | 99.44 |
| V24-T1-VOL candidate | LONG | 44 | -0.1373 | 0.8078 | 13.86 |
| V24-T1-VOL baseline | LONG | 44 | -0.1373 | 0.8078 | 13.86 |
| V24-T1-VOL candidate | SHORT | 698 | 0.0977 | 1.1848 | 34.38 |
| V24-T1-VOL baseline | SHORT | 856 | 0.0498 | 1.0902 | 46.52 |

| Arm | Half | n cand/base | exp R cand/base |
|---|---|---:|---:|
| V24-T1-C2 | half1 | 494/587 | 0.0247/-0.0012 |
| V24-T1-C2 | half2 | 701/804 | -0.0280/-0.0078 |
| V24-T1-VOL | half1 | 363/430 | 0.0105/0.0155 |
| V24-T1-VOL | half2 | 379/470 | 0.1539/0.0636 |

## Cost stress (7 / 14 / 21 bps per side)

| Arm | Role | 1x exp/PF | 2x exp/PF | 3x exp/PF/total R |
|---|---|---:|---:|---:|
| V24-T1-C2 | candidate | -0.0062/0.9902 | -0.0407/0.9382 | -0.0751/0.8898/-89.79 |
| V24-T1-C2 | baseline | -0.0050/0.9921 | -0.0403/0.9393 | -0.0755/0.8900/-105.08 |
| V24-T1-VOL | candidate | 0.0838/1.1552 | 0.0528/1.0946 | 0.0218/1.0379/16.20 |
| V24-T1-VOL | baseline | 0.0406/1.0726 | 0.0090/1.0155 | -0.0227/0.9621/-20.40 |

## Regime buckets (candidate / baseline n, expectancy R)

| Dimension | Bucket | C2 cand/base | VOL cand/base |
|---|---|---:|---:|
| btc_trend | bear | 618/620: 0.0036/0.0002 | 344/344: 0.0773/0.0773 |
| btc_trend | bull | 40/256: 0.3993/0.1279 | 24/190: -0.0588/-0.1044 |
| btc_trend | range | 537/515: -0.0477/-0.0774 | 374/366: 0.0989/0.0815 |
| btc_reversal | other | 320/306: -0.0643/-0.1035 | 233/227: 0.0260/0.0178 |
| btc_reversal | reversal_down | 273/275: 0.1418/0.1331 | 161/161: 0.0937/0.0937 |
| btc_reversal | reversal_up | 16/98: 0.2187/0.1366 | 9/77: 0.0119/-0.0635 |
| btc_reversal | stable | 586/712: -0.0496/-0.0356 | 339/435: 0.1207/0.0514 |
| btc_vol | high | 425/493: -0.0325/-0.0538 | 331/429: 0.0445/-0.0199 |
| btc_vol | low | 365/423: 0.0896/0.0791 | 154/173: 0.0517/0.0962 |
| btc_vol | mid | 405/475: -0.0650/-0.0293 | 257/298: 0.1536/0.0955 |
| pair_trend | bear | 969/1125: 0.0115/-0.0142 | 422/463: 0.0561/0.0695 |
| pair_trend | bull | 108/108: -0.0303/-0.0303 | 19/19: -0.0675/-0.0675 |
| pair_trend | range | 118/158: -0.1296/0.0777 | 301/418: 0.1321/0.0136 |

## Statistical accounting

- Seed `20261221`, 2000 stationary-bootstrap resamples, block length via `mc_robustness.optimal_block_length (Politis-White 2004 + Patton-Politis-White 2009), applied to 24h calendar-bucket realised-R series`.
- V24-T1-C2: candidate exp -0.0062, CI95 [-0.1379, 0.1355], p(>0)=0.541229, diff vs baseline -0.0012, CI95 [-0.0466, 0.0416], p(diff>0)=0.529735, p_primary=0.541229, BH2 adj p=0.541229, ledger-105 adj p=1.000000, DSR=0.0009, PBO=0.5482.
- V24-T1-VOL: candidate exp 0.0838, CI95 [-0.0925, 0.2555], p(>0)=0.159420, diff vs baseline 0.0431, CI95 [-0.0191, 0.1008], p(diff>0)=0.077961, p_primary=0.159420, BH2 adj p=0.318841, ledger-105 adj p=1.000000, DSR=0.0151, PBO=0.5482.

- DSR variance resampling: pooled_var_sr=0.00057458, n_trials=105.
- CSCV PBO (16 blocks, daily buckets, 5 tested streams): 0.5482; periods=2466.

## Portfolio bootstrap and MTM cross-check

| Arm | Role | P(DD>=15%) bootstrap | DD p50/p95 | MTM max DD | MTM realised DD | exits < -1R | peak open |
|---|---|---:|---:|---:|---:|---:|---:|
| V24-T1-C2 | candidate | 0.9990 | 0.3903/0.6119 | 0.3749 | 0.3668 | 689 | 8 |
| V24-T1-C2 | baseline | 1.0000 | 0.4191/0.6498 | 0.3560 | 0.3476 | 807 | 8 |
| V24-T1-VOL | candidate | 0.8475 | 0.2109/0.3759 | 0.1596 | 0.1510 | 362 | 8 |
| V24-T1-VOL | baseline | 0.9495 | 0.2626/0.4557 | 0.2175 | 0.2144 | 455 | 8 |

Portfolio-bootstrap: `tools/portfolio_bootstrap.py` `compound_stats` on 24h calendar buckets, risk 0.5%/trade, dd_limit 0.15, seed 20261221, 2000 resamples. MTM: `tools/portfolio_mtm.py` `simulate_book` on fresh 4h candles, risk 0.005, max_positions=5, leverage=10, sizing=equity, complete-data check; supplementary full convention `tools/portfolio_sim.py` cross-check is in result.json.

## Data quality, causality and parity

- Fresh pairs passing data-quality gate: 8/8; context BTC 4h ok: true.
- Synthetic future-return IC: 0.018324 / 0.022537 (threshold 0.10); BTC join boundary ok: true.
- Truncation parity: true (3 cuts on NEO/USDT:USDT).
- Baseline trade-for-trade parity vs frozen reference: true (24/24 pair/stream checks).

## Reproduction

```bash
cd /home/ubuntu/vizhi-autonomous/sandboxes/T1/implementation-36fc56cf && VIZHI_FRESH_DATA=/tmp/data/fresh /home/ubuntu/edge/.venv/bin/python tools/v24_t1.py
cd /home/ubuntu/vizhi-autonomous/sandboxes/T1/implementation-36fc56cf && VIZHI_FRESH_DATA=/tmp/data/fresh /home/ubuntu/edge/.venv/bin/python -m pytest tests/test_v24_t1.py -q
```

No strategy, config, risk limit, paper state or service was touched. Research-only; any candidate promotion requires separate owner approval.

