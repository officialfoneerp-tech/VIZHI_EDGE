# ADAPTIVE PRO — EDGE CONCENTRATION AND STABILITY

Date: 2026-12-05 · branch `recovery/production-v2` · descriptive, no re-tuning

Source: the committed per-pair results in `adaptive_root_binance_8x12000.json`,
`adaptive_root_binance_8x3000.json`, `adaptive_root_gate_8x3000.json`. No new
run and no parameter was changed; this reads what the existing evidence already
records.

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

## 4b. Leader-context leakage caveat (independent audit R03, 2026-12-05)

The replay fed Adaptive its BTC leader window by ROW POSITION, not by decision
time. If a pair's and the leader's histories are offset, gapped or listed at
different dates, the model could see leader bars that close AFTER the decision
being made. The join is now clipped by closed timestamp
(`strategy_matrix.replay_pair`), and a causality probe
(`test_R03_leader_context_never_extends_past_decision`) pins it.

Consequence, stated honestly: every committed Adaptive replay number on this
page (including the +25.78 R headline and the per-pair table) was produced by
the row-position join and therefore carries an UNQUANTIFIED degree of leader
leakage until it is re-run through the corrected join. The concentration
finding itself (top-2 pairs ≈ 100 % of the profit, reproduced independently
from raw trades) does not depend on the leader join, but the absolute
expectancies do. No stored Adaptive result may be cited as leakage-free
evidence until the source-data replay is re-run; the forward paper record is
unaffected because it runs on live data through the real engine.

## 5. Consequence for the paper books

No change. The paper runner keeps all eight pairs and both Adaptive profiles,
so the forward record will show whether the concentration persists out of
sample. That forward record — not another replay cut — is the evidence that
would let this finding be acted on.
