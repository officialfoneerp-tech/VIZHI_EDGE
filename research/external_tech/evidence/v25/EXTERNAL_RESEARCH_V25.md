# V25 Research Reset — Independent Academic & Open-Source Research

Date: 2026-12-23. Research-only; no external code copied, no dependency added, no
paid data/credit/API used. Sources were inspected publicly for mechanism evidence
and prior art; full source notes and candidate selection are in
`research/CANDIDATES_V25.md/.json` and `research/SOURCE_PACK_V25.md`.

## 1. Academic evidence

| # | Source | Date / venue | Finding / relevance | Use in V25 |
|---|---|---|---|---|
| A1 | Shen, D., Urquhart, A., & Wang, P., "Bitcoin intraday time series momentum", *Financial Review* 57(2):319–344, DOI 10.1111/fire.12290 | 2022 | First half-hour positively predicts last half-hour return; strongest in highest-volume/volatility sessions; consistent with liquidity provision rather than late-informed trading. | Basis for H1 time-of-day session momentum (hourly adaptation, fixed ex ante). |
| A2 | Wen, Z., Bouri, E., Xu, Y., & Zhao, Y., "Intraday return predictability in the cryptocurrency markets: Momentum, reversal, or both", *North American Journal of Economics and Finance* 62:101733, DOI 10.1016/j.najef.2022.101733 | 2022 | Intraday momentum and reversal in BTC (2013–2020), also ETH/LTC/XRP; timing strategy outperforms always-long/buy-and-hold; patterns depend on jumps, FOMC, liquidity, COVID. | Supporting H1 evidence and risk caveat (regime dependence). |
| A3 | Schmeling, M., Schrimpf, A., & Todorov, K., "Crypto carry", BIS Working Paper 1087 (04 Apr 2023); *Management Science* DOI 10.1287/mnsc.2024.05069 | 2023 / 2026 | Large, volatile crypto futures/perp carry (up to 60% p.a.) driven by convenience yield and trend-chasing leverage demand; high carry predicts later crashes. | Economic rationale and crash risk for H2 cross-sectional funding carry. |
| A4 | He, S., Manela, A., Ross, O., & von Wachter, V., "Fundamentals of Perpetual Futures", arXiv:2212.06888v5 | 2022/2025 | Funding rate is the long-pay/short-receive equilibrium mechanism between perp and spot; funding varies across coins/time; not risk-free. | Mechanism definition for H2 and funding completeness discipline. |
| A5 | Bianchi, D., Babiak, M., & Dickerson, A., "Trading volume and liquidity provision in cryptocurrency markets", *Journal of Banking & Finance* 142 (2022); Riksbank Working Paper 413 | 2022 | Short-term reversal / liquidity-provision returns concentrate in lower-activity pairs; lagged return × volume interaction predicts returns (inventory risk/adverse selection). | Basis for H3 volume-confirmed 1h shock contrarian reversal. |
| A6 | Zaremba, A., "Up or down? Short-term reversal, momentum, and liquidity effects in cryptocurrency markets" (ScienceDirect S1057521921002349) | 2021 | Last-day return predicts cross-sectional returns; reversal/liquidity effects vary by size/liquidity. | Secondary background for H3; not used to tune thresholds. |
| A7 | SSRN 7736138 "What Funding Does to Crypto Factor Returns: Evidence from Perpetual Futures"; PERP3 "Funding-anchored asset pricing for cryptocurrency perpetual futures" (International Review of Economics & Finance 2026, S1059056026010816) | 2026 | Funding-aware decomposition of crypto factor returns / funding-anchored expected returns (supporting context only). | Context for H2 cross-sectional funding; not empirical proof. |

## 2. Open-source implementation research (actual source/license/commit inspected; nothing copied or imported)

| Repository | License | Commit/ref checked | What actual implementation does | Verdict for VIZHI |
|---|---|---|---|---|
| `Mykola-Quant/funding-rate-carry-falsification` | MIT | `14a0aeda326b7693febd79226074de4a7fa79fce` | Locked pre-registration falsifying delta-neutral single-asset funding timing (BTC/ETH/SOL, trailing percentile/z-score, 24h hold, taker fees + 5 bps slippage, OOS split); negative OOS net return every variant; documents cost floor (0.48% RT) and basis-risk failure. | Negative evidence/prior art; no code copied. Supports strict cost/funding/risk gates. |
| `blitzcrieg1/sentinel-trader-research` | MIT | `f5d348e071ffcf524110d26a0bbb44b38a747aff` | Directional bot disproved; separate delta-neutral alt-perp funding carry with walk-forward/bootstrap claims (~10–20%/yr, capacity-limited); no long live track record and claims unverified. | Caution/literature context only; claims not treated as proof. No code copied. |
| `hummingbot/hummingbot` | Apache-2.0 | tag refs inspected; strategy script `scripts/v2_funding_rate_arb.py` (commit `dd5a59e…` on file page) | Cross-exchange funding-rate arbitrage: compares funding across connectors, trades differential between exchanges; different from V25 single-venue cross-sectional factor. | Prior-art implementation only; no code copied. |
| `santzmr/funding-rate-arbitrage` | No license file shown (all rights reserved) | HEAD `b0cfb3aa4075bdecab2bab4a70313491366c2227` | Single-asset BTC funding/basis study; reports strategy −1.52% over 3.2y on 33 trades at taker fees, positive gross without fees; fees/basis dominate. | Read-only evidence; no code used due absence of license and negative result. |
| `freqtrade/freqtrade` | GPL-3.0 (LICENSE inspected) | tag refs include 2026.9 etc. | Mature GPL-3.0 trading/backtesting framework; futures funding support exists; copyleft and heavy surface vs our ~in-repo fixed simulator. | Not adopted/copied; no new dependency (existing repo policy: avoid framework for simple in-repo simulation). |

## 3. Selection outcome

All three genuinely different, non-duplicate mechanisms were selected and then
tested once on the locked unseen 12-pair data:

1. **V25-H1-SESSION-MOMENTUM** — hourly time-of-day session momentum (A1/A2).
2. **V25-H2-XS-FUNDING-CARRY** — cross-sectional long-low/short-high funding
   factor (A3/A4/A7, distinct from rejected single-asset carry H6/CARRY-8H/CARRY-7D).
3. **V25-H3-VOLSHOCK-REVERSAL** — volume-shock 1h contrarian reversal (A5/A6).

All three failed at least one pre-registered gate after dictating costs/funding/
risk/multiple-testing; see `V25_FAILURE_REPORT.md`. No external code was incorporated.
