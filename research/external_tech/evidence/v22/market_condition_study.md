# V22 Descriptive Market-Condition Study of Existing Forward Trades

Generated: 2026-12-21T06:24:13.011450+00:00

**Descriptive only.** No strategy rule, threshold or filter was changed
or tested; no new experiment was run. n=37 closed forward trades (all
SHORT) is too small for regime inference.

- BTC 30d realised-vol median cut: 81.072%

## Buckets

| Bucket | n | Win % | Expectancy R | Total R | PF |
|---|---:|---:|---:|---:|---:|
| btc_up_30d | 0 | None | None | None | None |
| btc_down_30d | 37 | 24.32 | -0.5412 | -20.0243 | 0.303 |
| btc_high_vol | 22 | 0.0 | -1.0269 | -22.5912 | 0.0 |
| btc_low_vol | 15 | 60.0 | 0.1711 | 2.5669 | 1.417 |
| btc_rose_over_hold | 25 | 16.0 | -0.7409 | -18.5222 | 0.14 |
| btc_fell_over_hold | 12 | 41.67 | -0.1252 | -1.5021 | 0.792 |
| pair_rose_over_hold | 23 | 0.0 | -1.0256 | -23.5888 | 0.0 |
| pair_fell_over_hold | 14 | 64.29 | 0.2546 | 3.5645 | 1.691 |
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
