# V22 Descriptive Market-Condition Study of Existing Forward Trades

Generated: 2026-12-21T14:43:18.731869+00:00

**Descriptive only; corrected 2026-12-21 (T0/P23) for causal bar alignment.** Original non-causal artifact preserved in `evidence/p23/V22_market_condition_study_original_non_causal.*`.
No strategy rule, threshold or filter was changed
or tested; no new experiment was run. n=37 closed forward trades (all
SHORT) is too small for regime inference.

- BTC 30d realised-vol median cut: 81.284%

## Buckets

| Bucket | n | Win % | Expectancy R | Total R | PF |
|---|---:|---:|---:|---:|---:|
| btc_up_30d | 0 | None | None | None | None |
| btc_down_30d | 37 | 24.32 | -0.5412 | -20.0243 | 0.303 |
| btc_high_vol | 22 | 0.0 | -1.0269 | -22.5912 | 0.0 |
| btc_low_vol | 15 | 60.0 | 0.1711 | 2.5669 | 1.417 |
| btc_rose_over_hold | 29 | 10.34 | -0.8394 | -24.3423 | 0.088 |
| btc_fell_over_hold | 8 | 75.0 | 0.5398 | 4.318 | 3.09 |
| pair_rose_over_hold | 27 | 0.0 | -1.0264 | -27.7135 | 0.0 |
| pair_fell_over_hold | 10 | 90.0 | 0.7689 | 7.6892 | 8.457 |
| all_forward | 37 | 24.32 | -0.5412 | -20.0243 | 0.303 |

## By book

| Book | n | Win % | Expectancy R | Total R | PF |
|---|---:|---:|---:|---:|---:|
| c2_original | 18 | 50.0 | -0.0288 | -0.5185 | 0.944 |
| c2_ft | 8 | 0.0 | -1.0259 | -8.2069 | 0.0 |
| c2_short | 8 | 0.0 | -1.0259 | -8.2068 | 0.0 |
| vol_funding | 3 | 0.0 | -1.0307 | -3.0921 | 0.0 |

## Limitations

- n=37 closed trades, all SHORT; buckets are descriptive and underpowered, not a test of any regime rule.
- BTC 30d context is measured at entry (all 37 entries followed a negative 30d BTC return); the forward window itself was a broad rally (BTC rose during 25/37 trade holds). Pair hold return is the realised 4h open-to-close move over the trade window.
- No parameter, rule, filter or strategy was changed or evaluated.
