# P23-REGIME Statistical Tests

Generated: 2026-12-21T07:59:21.068138+00:00

Pre-registered permutation tests, 10,000 permutations, seed 20261221; BH-FDR q=0.10 within each fixed family. Primary family = 4 streams × 4 dimensions; secondary bucket-vs-rest family = pre-registered exploratory contrasts.

## Primary regime-dependence family

| Test | n | categories | raw p | BH-adjusted p | rejected q=0.10 |
|---|---:|---|---:|---:|---|
| c2_baseline::btc_trend | 5902 | ['bear', 'bull', 'range'] | 0.04789521047895211 | 0.11267444684103019 | False |
| c2_baseline::btc_vol | 5902 | ['high', 'low', 'mid'] | 0.6239376062393761 | 0.7130715499878584 | False |
| c2_baseline::btc_reversal | 5902 | ['other', 'reversal_down', 'reversal_up', 'stable'] | 0.38106189381061895 | 0.4689992539207618 | False |
| c2_baseline::pair_trend | 5902 | ['bear', 'bull', 'range'] | 0.7734226577342266 | 0.7734226577342266 | False |
| c2_funding_tailwind::btc_trend | 2392 | ['bear', 'bull', 'range'] | 0.027897210278972105 | 0.08927107289271073 | True |
| c2_funding_tailwind::btc_vol | 2392 | ['high', 'low', 'mid'] | 0.2548745125487451 | 0.3398326833983268 | False |
| c2_funding_tailwind::btc_reversal | 2392 | ['other', 'reversal_down', 'reversal_up', 'stable'] | 0.012398760123987601 | 0.049595040495950406 | True |
| c2_funding_tailwind::pair_trend | 2392 | ['bear', 'bull', 'range'] | 0.08869113088691132 | 0.17738226177382263 | False |
| vol_funding_tailwind::btc_trend | 1324 | ['bear', 'bull', 'range'] | 0.010298970102989701 | 0.049595040495950406 | True |
| vol_funding_tailwind::btc_vol | 1324 | ['high', 'low', 'mid'] | 0.0037996200379962005 | 0.030396960303969604 | True |
| vol_funding_tailwind::btc_reversal | 1324 | ['other', 'reversal_down', 'reversal_up', 'stable'] | 0.7235276472352765 | 0.7717628237176283 | False |
| vol_funding_tailwind::pair_trend | 1324 | ['bear', 'bull', 'range'] | 0.049295070492950704 | 0.11267444684103019 | False |
| adaptive_committed::btc_trend | 318 | ['bear', 'bull', 'range'] | 0.21377862213778623 | 0.3109507231095072 | False |
| adaptive_committed::btc_vol | 318 | ['high', 'low', 'mid'] | 0.0013998600139986002 | 0.022397760223977603 | True |
| adaptive_committed::btc_reversal | 318 | ['other', 'reversal_down', 'reversal_up', 'stable'] | 0.1601839816018398 | 0.28477152284771523 | False |
| adaptive_committed::pair_trend | 318 | ['bear', 'bull', 'range'] | 0.1840815918408159 | 0.29453054694530545 | False |

Family summary: {'tests': 16, 'k_rejected': 5, 'q': 0.1, 'adjusted_pvalues': [0.11267444684103019, 0.7130715499878584, 0.4689992539207618, 0.7734226577342266, 0.08927107289271073, 0.3398326833983268, 0.049595040495950406, 0.17738226177382263, 0.049595040495950406, 0.030396960303969604, 0.7717628237176283, 0.11267444684103019, 0.3109507231095072, 0.022397760223977603, 0.28477152284771523, 0.29453054694530545]}

## Side/expectancy family

| Stream | n | LONG mean | SHORT mean | diff | raw p | BH-adjusted p | rejected |
|---|---:|---:|---:|---:|---:|---:|---|
| c2_baseline | 5902 | 0.0408 | 0.0565 | -0.0156 | 0.6945305469453055 | 0.6945305469453055 | False |
| c2_funding_tailwind | 2392 | -0.0693 | 0.1438 | -0.2132 | 0.0163983601639836 | 0.0655934406559344 | True |
| vol_funding_tailwind | 1324 | 0.0051 | 0.2635 | -0.2584 | 0.09019098090190981 | 0.18038196180381963 | False |
| adaptive_committed | 318 | -0.0605 | 0.2033 | -0.2638 | 0.24737526247375263 | 0.32983368329833684 | False |

Family summary: {'tests': 4, 'k_rejected': 1, 'q': 0.1}

## Secondary exploratory bucket-vs-rest contrasts

| Test | n | group n | group mean | rest mean | diff | raw p | BH-adjusted p | rejected |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| c2_baseline::btc_trend::bull | 5902 | 2057 | 0.0682 | 0.0391 | 0.0291 | 0.4901509849015098 | 0.6273932606739325 | False |
| c2_baseline::btc_trend::bear | 5902 | 1929 | -0.0194 | 0.0826 | -0.102 | 0.015398460153984602 | 0.07039296070392961 | True |
| c2_baseline::btc_vol::high | 5902 | 2074 | 0.0747 | 0.0354 | 0.0393 | 0.3491650834916508 | 0.5586641335866414 | False |
| c2_baseline::btc_vol::low | 5902 | 1815 | 0.0278 | 0.0587 | -0.0309 | 0.48085191480851913 | 0.6273932606739325 | False |
| c2_baseline::btc_reversal::reversal_up | 5902 | 764 | 0.0853 | 0.0439 | 0.0414 | 0.4881511848815118 | 0.6273932606739325 | False |
| c2_baseline::btc_reversal::reversal_down | 5902 | 926 | 0.0822 | 0.0431 | 0.0391 | 0.47685231476852313 | 0.6273932606739325 | False |
| c2_baseline::pair_trend::bull | 5902 | 2369 | 0.0584 | 0.0431 | 0.0153 | 0.6999300069993001 | 0.7723365594475036 | False |
| c2_baseline::pair_trend::bear | 5902 | 2828 | 0.0509 | 0.0477 | 0.0032 | 0.938006199380062 | 0.968264463876193 | False |
| c2_funding_tailwind::btc_trend::bull | 2392 | 456 | -0.0521 | 0.1481 | -0.2002 | 0.018098190180981903 | 0.07239276072392761 | True |
| c2_funding_tailwind::btc_trend::bear | 2392 | 1051 | 0.1097 | 0.1102 | -0.0005 | 0.9948005199480052 | 0.9948005199480052 | False |
| c2_funding_tailwind::btc_vol::high | 2392 | 818 | 0.0848 | 0.123 | -0.0382 | 0.5772422757724227 | 0.6841389935080565 | False |
| c2_funding_tailwind::btc_vol::low | 2392 | 740 | 0.1879 | 0.075 | 0.1129 | 0.10068993100689931 | 0.21480518614805186 | False |
| c2_funding_tailwind::btc_reversal::reversal_up | 2392 | 211 | -0.1723 | 0.1373 | -0.3096 | 0.006899310068993101 | 0.055194480551944806 | True |
| c2_funding_tailwind::btc_reversal::reversal_down | 2392 | 494 | 0.2426 | 0.0754 | 0.1672 | 0.0341965803419658 | 0.11454854514548544 | False |
| c2_funding_tailwind::pair_trend::bull | 2392 | 336 | -0.0568 | 0.1372 | -0.194 | 0.0357964203579642 | 0.11454854514548544 | False |
| c2_funding_tailwind::pair_trend::bear | 2392 | 1794 | 0.1449 | 0.005 | 0.14 | 0.061993800619938005 | 0.18034560180345602 | False |
| vol_funding_tailwind::btc_trend::bull | 1324 | 246 | -0.0162 | 0.3022 | -0.3184 | 0.0023997600239976003 | 0.025597440255974404 | True |
| vol_funding_tailwind::btc_trend::bear | 1324 | 510 | 0.3352 | 0.1853 | 0.15 | 0.08139186081391861 | 0.19380919050952047 | False |
| vol_funding_tailwind::btc_vol::high | 1324 | 610 | 0.164 | 0.3106 | -0.1466 | 0.08289171082891711 | 0.19380919050952047 | False |
| vol_funding_tailwind::btc_vol::low | 1324 | 209 | 0.574 | 0.181 | 0.393 | 0.000999900009999 | 0.015998400159984 | True |
| vol_funding_tailwind::btc_reversal::reversal_up | 1324 | 118 | 0.1013 | 0.2569 | -0.1556 | 0.2820717928207179 | 0.47506828264541967 | False |
| vol_funding_tailwind::btc_reversal::reversal_down | 1324 | 225 | 0.2963 | 0.2321 | 0.0641 | 0.5667433256674332 | 0.6841389935080565 | False |
| vol_funding_tailwind::pair_trend::bull | 1324 | 47 | 0.053 | 0.25 | -0.197 | 0.3752624737526247 | 0.5718285314325711 | False |
| vol_funding_tailwind::pair_trend::bear | 1324 | 602 | 0.352 | 0.1522 | 0.1998 | 0.015198480151984802 | 0.07039296070392961 | True |
| adaptive_committed::btc_trend::bull | 318 | 145 | -0.0714 | 0.1942 | -0.2656 | 0.2450754924507549 | 0.4356897643568976 | False |
| adaptive_committed::btc_trend::bear | 318 | 125 | 0.3182 | -0.0857 | 0.4038 | 0.0847915208479152 | 0.19380919050952047 | False |
| adaptive_committed::btc_vol::high | 318 | 179 | 0.4303 | -0.3869 | 0.8172 | 0.00039996000399960006 | 0.012798720127987202 | True |
| adaptive_committed::btc_vol::low | 318 | 45 | -0.6244 | 0.1881 | -0.8125 | 0.013898610138986101 | 0.07039296070392961 | True |
| adaptive_committed::btc_reversal::reversal_up | 318 | 78 | -0.0061 | 0.0988 | -0.1049 | 0.6875312468753124 | 0.7723365594475036 | False |
| adaptive_committed::btc_reversal::reversal_down | 318 | 54 | -0.2963 | 0.1486 | -0.4449 | 0.13738626137386262 | 0.27477252274772523 | False |
| adaptive_committed::pair_trend::bull | 318 | 108 | 0.1131 | 0.0525 | 0.0606 | 0.7986201379862014 | 0.8518614805186148 | False |
| adaptive_committed::pair_trend::bear | 318 | 131 | 0.252 | -0.0523 | 0.3043 | 0.18488151184881513 | 0.34801225759776966 | False |

Secondary family summary: {'tests': 32, 'k_rejected': 8, 'q': 0.1}

## DSR diagnostics (trials=103, conservative default variance; diagnostic only)

| Stream | n | SR/trade | E[max SR] | PSR vs 0 | DSR |
|---|---:|---:|---:|---:|---:|
| c2_baseline | - | 0.0318 | 2.541 | 0.9935 | 0.0 |
| c2_funding_tailwind | - | 0.0699 | 2.541 | 0.9998 | 0.0 |
| vol_funding_tailwind | - | 0.1603 | 2.541 | 1.0 | 0.0 |
| adaptive_committed | - | 0.0366 | 2.541 | 0.7532 | 0.0 |
| c2_funding_short_only | - | 0.0908 | 2.541 | 1.0 | 0.0 |
| vol_unfiltered | - | 0.0816 | 2.541 | 1.0 | 0.0 |
| gold_oil_actual | - | 0.2153 | 2.541 | 0.9762 | 0.0 |
| gold_oil_actual_estimated_funding | - | 0.3682 | 2.541 | 0.8926 | 0.0 |
| gold_oil_paxg | - | 0.4466 | 2.541 | 0.9977 | 0.0 |
| legacy_supply_demand | - | -0.1377 | 2.541 | 0.0098 | 0.0 |
| legacy_supply_demand_v2 | - | -0.0677 | 2.541 | 0.2262 | 0.0 |
| legacy_supply_demand_unified | - | -0.0463 | 2.541 | 0.2965 | 0.0 |
| forward_mainnet | - | -0.6108 | 2.541 | 0.0048 | 0.0 |

## Cost stress (where fee/cost components exist)

| Stream | 1x exp | 2x exp | 3x exp | 3x PF |
|---|---:|---:|---:|---:|
| c2_baseline | 0.0492 | 0.0183 | -0.0127 | 0.9813 |
| c2_funding_tailwind | 0.11 | 0.0768 | 0.0437 | 1.0664 |
| vol_funding_tailwind | 0.243 | 0.2071 | 0.1713 | 1.3065 |
| adaptive_committed | 0.0731 | 0.0316 | -0.0098 | 0.9878 |
| c2_funding_short_only | 0.1438 | 0.1118 | 0.0798 | 1.1242 |
| vol_unfiltered | 0.1231 | 0.0847 | 0.0463 | 1.0743 |
| legacy_supply_demand | -0.1928 | -0.2982 | -0.4036 | 0.5589 |
| legacy_supply_demand_v2 | -0.1032 | -0.2092 | -0.3153 | 0.597 |
| legacy_supply_demand_unified | -0.0657 | -0.1576 | -0.2495 | 0.6602 |

