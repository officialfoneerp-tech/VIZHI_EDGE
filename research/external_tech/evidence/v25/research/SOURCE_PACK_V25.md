# V25 Research Reset — Source Pack (verified public sources + prior VIZHI rejections)

Research-only. No strategy/config/risk/paper-state/production changes. No paid data,
no credentials, no API keys. Validation data must remain unseen until after a
pre-registration commit.

## 1. Already-tested / binding rejected mechanisms (do NOT re-propose as new)

From `docs/recovery/STRATEGY_TRIAL_LEDGER.md`, `STRATEGY_EXPERIMENT_LEDGER.md`,
and V24 T1-T4:

- Supply & demand zones and variants (SD-V1/V2/U/RJ; structure/BOS/quality/rejection filters): REJECTED.
- Adaptive / Adaptive Pro market filters, ADP1/APD2/ADP3, walk-forward variants: PAPER_ONLY/INSUFFICIENT/REJECTED; edge concentrated in June 2026 short crash. V24-T4 high-BTC-vol gate for Adaptive: REJECT (also failed exact baseline subset).
- Trend continuation / EMA pullback; time-series/cross-sectional momentum M1/M2/M3, H4 range mean reversion, H5 volatility-contraction breakout: REJECTED.
- Funding carry single-asset time-series H6/CARRY-8H/CARRY-7D (one-settlement, weekly amortised): REJECTED (fees, negative net).
- Gold/Oil Donchian breakout: PAPER_ONLY small n; high-risk only, not a fresh candidate for this reset.
- Portfolio risk overlays DERISK, CORR-0.8, XASSET, V5-BUDGET: REJECTED/NOT ADOPTED/INCONCLUSIVE.
- C2/VOL funding-tailwind and VOL expansion variants (V19-IMP-1/2/3, V19-CORR1, V21 breadth/correlation/same-side, V24-T1 regime/side guards, V24-T2 pair-centred funding gate): REJECTED.
- V24-T3 +1R 50% scale-out exit policy: REJECTED.
- Calendar/time-series/short-term mechanisms listed below are NOT in the historical trials; verify distinctness in your report.
- Binding rejections that must never be relabelled or re-run: V21-T1..T4, V19-IMP-1..3, V19-CORR1 promotion, V20-C2-E4, DERISK, CORR-0.8, XASSET, M1-M3, H4, H5, H6/CARRY-8H, CARRY-7D, SD-V1/V2/U/RJ, V24-T1/T2/T3/T4.

## 2. Candidate mechanisms with public evidence

### Candidate A — Intraday session momentum (first session predicts last session)

Academic:
1. Shen, D., Urquhart, A., & Wang, P. (2022). "Bitcoin intraday time series momentum." *Financial Review*, 57(2), 319-344. DOI 10.1111/fire.12290. Abstract: first half-hour positively predicts last half-hour return; strongest in highest-volume/volatility sessions; consistent with liquidity provision rather than late-informed trading.
2. Wen, Z., Bouri, E., Xu, Y., & Zhao, Y. (2022). "Intraday return predictability in the cryptocurrency markets: Momentum, reversal, or both." *North American Journal of Economics and Finance*, 62, 101733. DOI 10.1016/j.najef.2022.101733. Abstract: evidence of intraday momentum and reversal in BTC (2013-2020), also ETH/LTC/XRP; timing strategy based on intraday predictors has higher economic value than always-long or buy-and-hold; patterns change around jumps, FOMC releases, liquidity and COVID.

Proposed exact fixed rule (hourly adaptation to Binance USD-M 1h bars; no sweep):
- For each UTC day and each validation pair: take the first hourly bar `00:00 UTC` (bar stamped ts=00:00, closed at 01:00). Signal direction `d = sign(close_00 / open_00 - 1)`; skip if zero or missing.
- Enter at the open of the `23:00 UTC` hourly bar (the last hour of the same UTC day), in direction `d`; exit at the open of the next UTC day `00:00` bar (same as close of 23:00 bar). One-hour hold. No stop/target; no overlapping same-pair trades.
- Costs: 7.0 bps/side (`fee` on entry and exit) + all settled funding events with entry_ms < funding_ts <= exit_ms (dynamic intervals; fail-closed if missing hold settlement).
- Equal fixed 1/12 notional sleeve per signal pair (1x gross, no leverage); max one position per pair per day.
- Benchmarks: (i) NO_TRADE flat 0; (ii) BUY_HOLD equal-weight basket of all validation pairs over the window (1/N each, 1x gross, fees at entry/exit, funding); (iii) ALWAYS_LONG_SESSION same last-hour timing/sizing/cost as candidate but always long.

### Candidate B — Cross-sectional funding-rate carry (market-neutral long low funding / short high funding)

Academic:
1. Schmeling, M., Schrimpf, A., & Todorov, K. (2023). "Crypto carry." BIS Working Paper 1087 (04 April 2023); *Management Science* DOI 10.1287/mnsc.2024.05069. Documents large, volatile crypto futures/perp carry (up to 60% p.a.) driven by convenience yield/trend-chasing leverage demand; high carry predicts later crashes.
2. He, S., Manela, A., Ross, O., & von Wachter, V. (2022/2025). "Fundamentals of Perpetual Futures." arXiv:2212.06888v5. Explains funding rate as long-pay/short-receive when perp > spot, typically every 8h; funding varies across coins/time.
3. PERP3: "Funding-anchored asset pricing for cryptocurrency perpetual futures" (2026, International Review of Economics & Finance, ScienceDirect S1059056026010816) — cross-sectional funding-related expected returns; also SSRN 7736138 "What Funding Does to Crypto Factor Returns: Evidence from Perpetual Futures". These are supporting context; primary empirical test is our fixed rule, not their claims.

Open source (actual source/license inspected; NOT copied into VIZHI):
- `hummingbot/hummingbot` (Apache-2.0; HEAD/refs checked; strategy `scripts/v2_funding_rate_arb.py`): cross-exchange funding-rate arbitrage based on differentials between connectors; not cross-sectional single-venue. We do not copy code.
- `Mykola-Quant/funding-rate-carry-falsification` (MIT; HEAD 14a0aeda326b7693febd79226074de4a7fa79fce): locked pre-registration falsifies delta-neutral single-asset funding timing (BTC/ETH/SOL, 90d percentile, 24h hold, taker 0.48% RT + slippage). Negative across every symbol/variant; cost floor and basis-risk problems. Supports caution, does not test our cross-sectional weekly factor.
- `blitzcrieg1/sentinel-trader-research` (MIT; HEAD f5d348e071ffcf524110d26a0bbb44b38a747aff): claims delta-neutral funding carry on high-consistency altcoin perps with walk-forward/bootstrap; claims ~10-20%/yr capacity-limited but no long live track record; treat claims as unverified.
- `santzmr/funding-rate-arbitrage` (no license file shown; read-only evidence only): single-asset BTC delta-neutral carry loses -1.52% over 3.2y on 33 trades at taker fees; fees turn thin positive gross into loss.

Proposed exact fixed rule (single-venue Binance USD-M perps, 1x gross, no spot leg):
- Universe = 12 validation pairs; at each Monday 00:00 UTC rebalance (first rebalance 2025-01-06 00:00 UTC; last entry 2026-12-14 00:00 UTC, exit 2026-12-21 00:00 UTC).
- Signal: for each pair, mean settled funding rate over all settled funding events in the prior 7 days (strictly after previous Monday 00:00 UTC and <= current Monday 00:00 UTC? Use timestamps <= decision; decision at 00:00 Monday must not use a 00:00 funding event not yet known? Funding at 00:00 is known at 00:00; safer use strictly before decision: prev Monday 00:00 <= ts < this Monday 00:00, 7 full days). Rank ascending; long bottom 3 (lowest funding paid), short top 3 (highest funding received), equal weight: each leg gets 0.5/3 of portfolio notional (0.5 long + 0.5 short = 1.0 gross, net 0). Skip if fewer than 12 pairs have valid 7-day funding history or any required funding settlement is missing (fail-closed).
- Hold one week (Monday 00:00 open? Signal known at Monday 00:00; enter at next 1h open Monday 01:00 UTC; exit next Monday 01:00 UTC? For clean weekly periods and causality, define signal uses funding events with ts <= Monday 00:00? Actually funding events at 00:00 are settled at 00:00; to be strictly causal at decision time 00:00, use events ts <= decision and entry at next open >= decision + 1ms, i.e., 01:00 UTC open if decision computed after 00:00 bar open? Simpler: rebalance decision at Monday 00:00 UTC after close of Sunday 23:00 bar and all funding with ts <= Monday 00:00; enter at Monday 00:00 bar open? That would be same timestamp as funding settlement; avoid lookahead. Use decision at Monday 01:00 UTC after 00:00 bar close; trailing 7 days funding window ends at Monday 00:00 inclusive; enter next 1h open 02:00 UTC; exit following Monday 02:00 UTC. I will let primary agent make a clear causal choice.)
  (The exact timing will be fixed in pre-registration; use a 1h gap after decision if needed.)
- Costs: 7.0 bps/side on traded notional at each weight change (turnover = sum |new_weight - old_weight|; initial entry pays 7bps on gross 1.0); all settled funding events inside holding period credited/paid exactly to fixed weights (`-weight * rate` for each settlement); no leverage/liquidation; 1x gross.
- Benchmarks: NO_TRADE; BUY_HOLD equal-weight long-only all 12 pairs (1x gross); STATIC_LS equal-weight long first 6 alphabetically / short last 6, same weekly timing/cost/funding.

### Candidate C — Volume-shock short-term reversal (event-driven liquidity provision)

Academic:
1. Bianchi, D., Babiak, M., & Dickerson, A. (2022). "Trading volume and liquidity provision in cryptocurrency markets." *Journal of Banking & Finance*, 142; Riksbank Working Paper 413. Abstract: short-term reversal/liquidity-provision returns concentrated in lower-activity pairs; panel interaction lagged returns × trading volume predicts returns; consistent with inventory risk/adverse selection.
2. Zaremba, A. (2021). "Up or down? Short-term reversal, momentum, and liquidity effects in cryptocurrency markets" (ScienceDirect S1057521921002349): last-day return predicts cross-section; reversal/liquidity effects; treat as background, not exact rule.
3. Shen et al. (2022) / Wen et al. (2022) intraday jump/reversal evidence (above) and notes patterns differ with jumps/liquidity.

Proposed exact fixed rule (1h bars, event study; no sweep):
- Event at close of 1h bar t (bar known at ts+1h) if:
  (a) absolute 1h close-to-close (or open-to-close) return >= 3.0 × standard deviation of prior 30 one-hour returns (strictly before t), and
  (b) volume_t >= 2.0 × median volume of prior 30 one-hour bars (strictly before t).
  Use open-to-close for shock? Fix in pre-registration; require both thresholds strictly, skip if insufficient 30-bar history.
- Direction = contrarian (opposite sign of shock return). Enter at next 1h open (bar t+1 open). Hold fixed 4 hours; exit at open 4 bars later. No stop/target. Skip further signals in same pair during 24h cooldown after entry. One trade per pair event; aggregate overlapping different-pair events with fixed 1/12 notional sleeve each (1x gross per sleeve; no leverage), max total gross <= 1 (cap if too many concurrent? Define fixed cap: if multiple events same hour across pairs, each gets 1/12, max 12 events; excess skipped FIFO by symbol order).
- Costs: 7.0 bps/side on entry/exit; all settled funding events in (entry, exit] (dynamic 1h/4h/8h; fail-closed). Funding is usually zero during 4h except crossing funding timestamp.
- Benchmarks: NO_TRADE; BUY_HOLD; CONTINUATION (same events/timing/sizing/costs but position in shock direction).

## 3. Common requirements for V25 selection/pre-registration

- Maximum 3 hypotheses; each one fixed rule, no parameter grid/sweep, no result-driven tuning.
- Validation data: genuinely unseen Binance USD-M pairs not used in P23/V24/V21/V19/V18 or config; data not fetched until after pre-registration commit (candidate list to be locked in pre-registration). Evaluation window fixed in advance (e.g., 2025-01-06..2026-12-21); cutoff 2026-12-22T00:00Z; funding real; 7 bps/side, 2x/3x stress.
- Reject if fails: data quality/causality/no-lookahead/parity; net expectancy >0; PF >=1.10; beat NO_TRADE on net return and beat simple benchmarks on risk-adjusted return (or define exact fixed gates); 2x/3x fees still positive; chronological halves/buckets; side metrics; concentration; portfolio calendar-day bootstrap P(DD>=15%) at 1x gross <=0.10 and <= simple benchmark? plus P(DD>=10%) reported; funding 100%; multiple testing BH-FDR q=0.10 across 3 + DSR/PBO; independent reproduction.
- If no candidate passes, publish honest failure report and stop new experiments.
- Use only native `/usr/bin/free-pi-cli` with verified Free Unlimited models (`deepseek-v4.1-flash`, `glm-5.3-flash`); NEVER use `web_search`, `docs_lookup`, `look_at_image`, image/video/subagent/free_pi_usage or other server tools (they consume credits). Local file/bash tools only.
