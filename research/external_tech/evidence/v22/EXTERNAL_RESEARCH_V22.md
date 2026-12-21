# V22 External Research Register

Generated 2026-12-21 for the V1–V21 root-cause investigation. Every source below was
located through public web search; entries record URL, methodology, dataset/period,
reported findings and limitations. Nothing here is a trading recommendation. All
adoption decisions remain with the owner.

## A. Backtest overfitting, multiple testing and inference

| ID | Source / URL | Method & data | Findings relevant to VIZHI | Limitations |
|---|---|---|---|---|
| R1 | Bailey, Borwein, López de Prado & Zhu (2016), *The Probability of Backtest Overfitting*, J. Computational Finance 20(4):39–69, doi:10.21314/JCF.2016.322 — https://www.risk.net/journal-of-computational-finance/2471206/the-probability-of-backtest-overfitting | Combinatorially Symmetric Cross-Validation (CSCV) over strategy configurations; probability that the in-sample best ranks below median out-of-sample | CSCV estimates PBO with small error; a high in-sample optimum is weak evidence without trial accounting | Assumes a finite, recorded configuration set; does not fix a process that keeps searching |
| R2 | Bailey & López de Prado (2014), *The Deflated Sharpe Ratio*, J. Portfolio Management 40(5):94–107 — https://www.pm-research.com/content/iijpormgmt/40/5/94 ; reference implementation (dependency-free Python, validated on paper examples) https://github.com/DaruFinance/deflated-sharpe | DSR = PSR evaluated at expected maximum Sharpe of N null trials; accounts for N, variance across trials, skew, kurtosis, sample length | With N≈100 independent trials, an annualised Sharpe 2.5 over 5 years has DSR≈0.90 (<95%); a single-test t>2 hurdle is far too low for a search across V1–V21 | Requires honest N and cross-trial Sharpe variance; correlated trials need effective N adjustment |
| R3 | Harvey, Liu & Zhu (2016), *… and the Cross-Section of Expected Returns*, Review of Financial Studies 29(1):5–68 — summary https://calchasquant.com/library/papers/cross-section-expected-returns-harvey-liu-zhu | Catalogues 316 factors from 313 papers; applies Bonferroni, Holm and BHY across time; models hidden tests | New factor needs t>3.0; at FDR 5% the 2012 hurdle was ~2.78; most claimed findings likely false | Equity factor universe, not crypto; directionally applicable to repeated strategy trials |
| R4 | Sullivan, Timmermann & White (1999), *Data-Snooping, Technical Trading Rule Performance, and the Bootstrap*, J. Finance 54(5):1647–1691 — https://onlinelibrary.wiley.com/doi/full/10.1111/0022-1082.00163 | White Reality Check stationary bootstrap across a universe of 7,846 technical rules on 100 years of DJIA | Best-rule performance is not significant once the full search universe is priced in | Old US equity data; rule universe choice matters; illustrates the required trial register |
| R5 | Politis & Romano (1994), *The Stationary Bootstrap*, JASA 89(428):1303–1313 — https://www.tandfonline.com/doi/abs/10.1080/01621459.1994.10476870 | Geometric-block resampling for weakly dependent stationary series | Justifies VIZHI's block bootstrap for overlapping/autocorrelated P&L and the Politis–White block length | Stationarity assumption; regime breaks not captured (see V5-REGIME OOS failure) |
| R6 | López de Prado (2018), *Advances in Financial Machine Learning*, ch. 7 & 12 (Wiley) — https://www.oreilly.com/library/view/advances-in-financial/9781119482086/c12.xhtml | Purged/embargoed CV and walk-forward vs leakage | Walk-forward is the honest default; purging/embargo matters when labels overlap; CV leakage inflates results | Book-length treatment; implementation details matter |

## B. Crypto returns, momentum, carry and regimes

| ID | Source / URL | Method & data | Findings relevant to VIZHI | Limitations |
|---|---|---|---|---|
| R7 | Schmeling, Schrimpf & Todorov (2023), *Crypto Carry*, BIS Working Paper 1087 — https://www.bis.org/publications/working-paper-1087-crypto-carry.pdf | Spot/futures basis across crypto venues; panel regressions | Carry can reach ~60% p.a.; driven by leveraged retail demand and scarce arbitrage capital; time-varying and crashes | Basis/spot-futures carry, not perp funding-only; capacity/limits not modelled |
| R8 | Fracassi & Kogan (2022), *Pure Momentum in Cryptocurrency Markets*, SSRN 4138685 — https://assets.ctfassets.net/c5bd0wqjc7v0/4RzmvaUG64ixNPXWuZGXbo/7115cc7bef963d2ff5abbacf879f5b1e/SSRN-id4138685.pdf | Time-series momentum on liquid crypto universe, OOS checks | Momentum is persistent in liquid coins but strongly state-dependent | Pre-2022 sample; survivorship/liquidity caveats |
| R9 | Han, Kang & Ryu (2024/2026), *Time-Series and Cross-Sectional Momentum in the Cryptocurrency Market under Realistic Assumptions*, Review of Asset Pricing Studies (forthcoming), working paper https://acfr.aut.ac.nz/__data/assets/pdf_file/0009/918729/Time_Series_and_Cross_Sectional_Momentum_in_the_Cryptocurrency_Market_with_IA.pdf | Adds transaction costs, daily mark-to-market and liquidation to momentum portfolios | Many cross-sectional portfolios are liquidated; t-test of mean return insufficient; time-series evidence stronger than cross-sectional; short leg loses | Authors acknowledge data-snooping across lookback/holding grid |
| R10 | *Cryptocurrency momentum has (not) its moments*, Financial Markets and Portfolio Management (2025), doi:10.1007/s11408-025-00474-9 — https://link.springer.com/article/10.1007/s11408-025-00474-9 | Large-cap crypto momentum, tail/volatility-managed portfolios | Momentum suffers severe crashes; single coins can dominate; volatility management helps | Sample/portfolio construction sensitive |
| R11 | *Momentum in the Cryptocurrency Market: A Comprehensive Analysis under Realistic Assumptions*, Review of Asset Pricing Studies (2026), doi:10.1093/rapstu/raag011 — https://academic.oup.com/raps/advance-article-abstract/doi/10.1093/rapstu/raag011/8914819 | Time-series vs cross-sectional momentum with liquidation and frictions | Strong time-series evidence; cross-sectional almost nonexistent; fat tails dominate inference | Recent paper; exact implementation not public |
| R12 | *Structural breaks and double long memory of cryptocurrency prices*, Finance Research Letters (2019) — https://www.sciencedirect.com/science/article/abs/pii/S1544612318303076 | ARFIMA-GARCH family with structural breaks on BTC/ETH | Structural breaks alter persistence/volatility forecasts; single-regime assumptions are fragile | BTC/ETH only; in-sample fit |
| R13 | *Time-series momentum and market timing in Bitcoin*, Risk Management (2026) — https://link.springer.com/article/10.1057/s41283-026-00234-7 | Continuous speed parameter for BTC TSMOM | Slower signals outperform fast signals in BTC; fast signals overreact to noise | BTC only; single-asset timing |

## C. Market microstructure, execution and data quality

| ID | Source / URL | Method & data | Findings relevant to VIZHI | Limitations |
|---|---|---|---|---|
| R14 | Aleti & Mizrach (2021), *Bitcoin spot and futures market microstructure*, J. Futures Markets 41(2) — https://onlinelibrary.wiley.com/doi/full/10.1002/fut.22163 | Tick/quote data across CME + four spot venues | BTC quoted spreads often <1 bp; trade sizes >$1m move <1%; CME leads price discovery; liquidity varies by time | Pre-2021 sample; spot-centric; thin-tail behaviour differs in stress |
| R15 | De Blasis (2022), *Arbitrage, contract design, and market structure in Bitcoin futures markets*, J. Futures Markets — https://onlinelibrary.wiley.com/doi/full/10.1002/fut.22305 | Binance BTC perpetual/quarterly trades Feb–Sep 2021 | Perpetual intraday seasonality and spillovers; arbitrage appears mainly at dislocations | Short sample, BTC only |
| R16 | *High-frequency dynamics of Bitcoin futures: market microstructure*, (2025) — https://www.sciencedirect.com/science/article/pii/S2214845025001188 | Binance BTC/ETH perp trades 2020–2024 at 1m–daily | 1m data dominated by microstructure noise; 5m more reliable for realised volatility; larger trades have higher return variance/slippage | Descriptive; not strategy-specific |
| R17 | Schwenkler, Shah & Yang (2025), *Aggregate Confusion in Crypto Market Data* (SEC-hosted paper) — https://www.sec.gov/files/cryptodata-sec-102525.pdf | Systematic audit of vendor crypto data | Pervasive mislabelling, identifier instability, large cross-provider price/volume discrepancies; wash trading cited | Vendor focus; exchange-native APIs less affected but same diligence needed |
| R18 | Gate API v4 Futures docs — https://www.gate.com/docs/developers/apiv4/en/futures and https://www.gate.com/docs/developers/apiv4/en/futures?x=1 ; pagination/limit issue reported by ccxt/freqtrade: https://github.com/ccxt/ccxt/issues/27861 , https://github.com/freqtrade/freqtrade/issues/12814 | Official API docs + community bug reports | `GET /futures/{settle}/candlesticks` returns at most 2000 points; `from`/`to`/`limit` constraints; recent hard cap ~10,000 candles; zero-volume placeholder candles can appear | Documentation inconsistent; must validate every response |
| R19 | Binance USD-M public data docs/repo — https://github.com/binance/binance-public-data and FAQ mark price/funding — https://www.binance.com/en/support/faq/detail/360033525071 | Official endpoints `/fapi/v1/klines`, `/fapi/v1/fundingRate`, `/fapi/v1/fundingInfo` | Klines and settled funding are public/keyless; mark price = median(Price1, Price2, Contract price); funding intervals vary by symbol (1h/4h/8h since 2025) | Public endpoints can change; dynamic intervals must be read from data, not assumed 8h |
| R20 | Binance funding formula update (2025-09-18) — https://www.binance.com/en/support/announcement/detail/c00588a7e8504b3eb28d02a2da00530b | Official announcement | F = [Avg Premium + clamp(I−P, ±0.05%)] / (8/N); interest 0.01%/8h default; funding interval N varies; cap/floor by symbol | Must query actual settlements; assuming 8h cadence or fixed 0.01% misprices carry |
| R21 | Binance VIP fee schedule (retail) — https://www.binance.com/en/fee/schedule ; summary checked 2026-11-29 https://bimence.com/binance-fees/ | Official fee schedule | USD-M VIP0 maker/taker 0.0200%/0.0500%; taker 5 bp base | VIZHI models 7 bp/side (5 bp taker + 2 bp slippage), conservative vs pure taker but small vs stress |
| R22 | Gate fee schedule — https://www.gate.io/en/fee | Official fee table | Futures VIP0 0.1%/0.1% listed (promotional/GT tiers differ); much higher than Binance unless tiered | Fee page mixes spot/futures/GT; must verify per account |

## D. Stops, risk and open-source engines

| ID | Source / URL | Method & data | Findings relevant to VIZHI | Limitations |
|---|---|---|---|---|
| R23 | Janorium, *Does a stop-loss help? A backtest on 6 coins, 2020–2026* — https://janorium.com/articles/stop-loss-crypto-backtest | 4h EMA50 trend rule on 6 coins with fixed/ATR/trailing stops | Fixed 5% stop lowered return on 5/6 coins and maxDD on only 1; in 118/208 stop-outs trade ended better without stop; stops mostly cost return on 4h crypto | Blog backtest, not peer-reviewed; single rule; no funding |
| R24 | NautilusTrader (LGPL-3.0) — https://github.com/nautechsystems/nautilus_trader | Rust-native deterministic event-driven backtest/live engine | Production-grade deterministic replay; good reference for parity and fill modelling | LGPL boundary/process separation; heavy dependency; not adopted (AGENTS.md licence policy) |
| R25 | `deflated-sharpe` OSS — https://github.com/DaruFinance/deflated-sharpe | Dependency-free Python implementation validated against Bailey–López de Prado examples | Reproducible DSR/PSR/MinTRL; licence permissive (check repository LICENSE before any use) | Small single-purpose package; used as reference method, not runtime dependency |

## E. Synthesis for VIZHI

1. **Trial accounting:** V1–V21 represent far more than a handful of independent tests
   (dozens of strategy families, parameter variants and filters). Harvey–Liu–Zhu and
   Bailey–López de Prado imply the acceptance bar for any survivor must be well above
   the naive t>2 / positive-holdout hurdle; a pre-registered forward paper sample is the
   only clean evidence left.
2. **Crypto-specific:** momentum/trend has real time-series evidence but fat tails,
   liquidation and crash states dominate; short legs are the weak side; carry is large
   but fee-sensitive. VIZHI's historical edge concentrated in short crypto legs in one
   quarter is exactly the fragile pattern the literature warns about.
3. **Execution:** retail taker fees (5 bp Binance, up to 10 bp Gate) plus slippage and
   funding are material relative to a ~0.1–0.5 R per-trade edge; 1m bars are noisy and
   stop/target sequencing inside a bar is uncertain, so replay must state both
   lower/upper bounds.
4. **Data:** venue-native public APIs are the cleanest free source, but need completeness,
   zero-volume, duplicate, alignment and cross-venue checks; Gate has hard pagination
   caps and placeholder candles.
