# ADAPTIVE PRO — EDGE CONCENTRATION AND STABILITY

Date: 2026-12-05 · branch `recovery/production-v2` · descriptive, no re-tuning

Source: the post-R03 per-pair results in `adaptive_root_binance_8x12000.json`,
`adaptive_root_binance_8x3000.json`, `adaptive_root_gate_8x3000.json`. The
artifacts were regenerated through the corrected leader join; no parameter was
changed.

## 1. The aggregate hides the structure

The 12,000-bar Binance window is the headline positive result: **+25.78 R over
126 signals**, expectancy +0.205 R, PF 1.29. By pair:

| Pair | n | Total R | Expectancy | Win % | Share of total |
|---|---:|---:|---:|---:|---:|
| BNB/USDT | 22 | **+15.55** | +0.707 | 50.0 | 60.3 % |
| ETH/USDT | 14 | **+10.19** | +0.728 | 50.0 | 39.5 % |
| ADA/USDT | 14 | +6.84 | +0.488 | 42.9 | 26.5 % |
| SOL/USDT | 9 | +4.81 | +0.535 | 44.4 | 18.7 % |
| LTC/USDT | 13 | +3.90 | +0.300 | 38.5 | 15.1 % |
| BTC/USDT | 17 | **−4.62** | −0.272 | 23.5 | −17.9 % |
| XRP/USDT | 18 | **−4.89** | −0.272 | 22.2 | −19.0 % |
| DOGE/USDT | 19 | **−5.99** | −0.315 | 21.1 | −23.2 % |

**The top two pairs are 99.8 % of the total edge.** Removing BNB and ETH leaves
**+0.04 R** — statistically indistinguishable from zero over 90 signals.

## 2. It repeats on the other windows

| Window | Total R | Positive pairs | Top-2 share of total | Worst pair |
|---|---:|---:|---:|---|
| Binance 8p × 12,000 | +25.78 R | 5 / 8 | **99.8 %** | DOGE −5.99 R |
| Binance 8p × 3,000 | +14.10 R | 5 / 8 | **102.7 %** | BTC −4.55 R |
| Gate 8p × 3,000 | +25.26 R | 7 / 8 | **80.9 %** | BTC −3.22 R |

Two patterns are stable across three independent windows and two venues:

- **BNB is the strongest contributor every time** (+15.55, +8.02, +12.86 R).
- **BTC is negative every time** (−4.62, −4.55, −3.22 R) and is the only pair
  that is negative on all three.

## 3. What this means for the verdict

- The "Adaptive is positive in replay" claim is **true but structurally thin**:
  it is closer to "BNB and ETH worked in this sample" than to a market-wide
  edge. That raises, not lowers, the bar for promotion.
- It is consistent with the walk-forward result: the genuinely unseen 12 pairs
  (which exclude BTC, the persistent loser) produced the positive folds 2–4,
  and one fold still lost.
- It does **not** justify dropping the losing pairs. Excluding BTC after seeing
  three windows is universe selection on the evidence that produced the
  verdict — the same error as tuning a threshold. It is a hypothesis, not a
  result.

## 4. Pre-registered next step (not run)

If this is to be pursued, the only defensible form is a fresh, pre-registered
test on **new history that did not select the filter**:

1. freeze the rule "exclude pairs whose expectancy is negative in every one of
   three prior windows" (a *mechanical*, not hand-picked, criterion);
2. apply it to the next unseen window forward (paper or new bars), with no
   further pair removal;
3. require the same acceptance gates (PF ≥ 1.5, both halves, doubled cost,
   portfolio drawdown) on that window alone.

Until then the current universe stands, and Adaptive remains **PAPER_ONLY**.

## 4b. Leader-context leakage caveat — CLEARED (R03, 2026-12-05)

The old replay fed Adaptive its BTC leader window by ROW POSITION. If a
pair's and the leader's histories were offset or gapped, the model could see
leader bars that closed after the decision. `strategy_matrix.replay_pair` now
clips both the 1h and 4h leader windows by closed timestamp, and
`test_R03_leader_context_never_extends_past_decision` pins the boundary.

All three `adaptive_root_*` artifacts and `adaptive_walkforward_unseen.json`
were regenerated through the corrected join. The post-R03 12k results are
+25.80 R / 126 signals, top two pairs **99.8 %**, removing BNB+ETH **+0.04 R**:
the concentration finding is unchanged and the absolute expectancies are now
leakage-free. Single-pair shares and the fold table above use that rerun.

## 5. Consequence for the paper books

No change. The paper runner keeps all eight pairs and both Adaptive profiles,
so the forward record will show whether the concentration persists out of
sample. That forward record — not another replay cut — is the evidence that
would let this finding be acted on.
