# V20 C2 drawdown investigation

Generated: 2026-12-20T14:33:43.702028+00:00

Descriptive, read-only; **no rule, filter, risk limit or service changed**.

## Live C2 original

- Peak: **1070.6499** at 2026-12-16 16:01:51+00:00
- Trough: **996.2974** at 2026-12-19 04:03:42+00:00
- Drawdown peak→trough: **74.3525 USD (6.945%)**; current: 74.3525 USD (6.945%), recovered=False
- Peak→trough duration: 2.501 days; trough→as-of 1.436 days
- Closed trades since peak: 12 (sum -19.9841 USD / -3.7882 R); reasons={'Time': 4, 'Stop Loss': 8}; sides={'SHORT': 12}
- Stop-loss exits since peak: 8; time exits: 4; trailing consecutive stop-loss entries by entry order: 8
- Note: peak_equity is marked with open-position unrealised P&L; the realised P&L of trades closed after the peak is drawdown_trades_pnl, while the balance of the peak-to-trough move is mark-to-market giveback of unrealised gains
- Short adverse move (exit/entry-1): {'min': -5.87, 'max': 3.9, 'mean': 0.94}
- Losing streaks (all live closed): {'max_losing_streak': 4, 'runs_ge_6': 0, 'runs_ge_8': 0, 'runs_ge_9': 0, 'run_lengths': [4, 4, 1], 'n_losses': 9, 'n_wins': 9, 'win_rate_pct': 50.0}

## Historical / unseen context

- 730d baseline: n=850 exp=0.0634R maxDD=-46.45R max losing streak=26 runs>=9=17 worst3d={'worst_sum_r': -12.31, 'end': '2025-11-27 00:00:00+00:00'} worst7d={'worst_sum_r': -15.56, 'end': '2026-03-25 16:00:00+00:00'}
- 365d baseline: n=391 exp=0.1255R maxDD=-46.45R
- Unseen pre-2024 baseline: n=1833 exp=0.0724R maxDD=-39.45R max losing streak=29 worst3d={'worst_sum_r': -14.17, 'end': '2022-11-08 20:00:00+00:00'} worst7d={'worst_sum_r': -16.34, 'end': '2022-03-01 04:00:00+00:00'}

## Other JSON paper books (closed trades only)

- c2_funding_tailwind: equity=959.2511 closed=8 R=-8.2069 pnl=-40.749 funding=0.2659 fees=1.2928 all_stops=True sides={'SHORT': 8}
- c2_short_only: equity=959.2575 closed=8 R=-8.2068 pnl=-40.7426 funding=0.2657 fees=1.2923 all_stops=True sides={'SHORT': 8}
- vol_funding_tailwind: equity=984.5757 closed=3 R=-3.0921 pnl=-15.4243 funding=0.0236 fees=0.4829 all_stops=True sides={'SHORT': 3}
