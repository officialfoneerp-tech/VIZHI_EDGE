# VIZHI Autonomous Alerts

Updated: 2026-12-21T17:20:50.744211+00:00

- **warning** 2026-12-21T15:16:50.908510+00:00: checkpoint skipped due to unrelated dirty files: ['?? research/external_tech/evidence/v24/', '?? tests/test_v23_autonomous.py', '?? tools/freepi_native.py']
- **critical** 2026-12-21T15:19:15.571144+00:00: Free Unlimited/model unavailable; pausing AI research, paper monitoring continues: native CLI did not show DeepSeek V4.1 Flash Free Unlimited: ───────────────────────────────────────────────────────────────────────────────────────────
  Try "explain this repo" · /help for commands
─────────────────────────────────────────────────────────────────────────────────────────────────────
- **warning** 2026-12-21T15:19:16.228106+00:00: git push failed for research/v23-autonomous: /home/ubuntu/edge/.git/ve-github-officialfoneerp-helper.sh: 6: gh: not found
remote: Invalid username or token. Password authentication is not supported for Git operations.
fatal: Authentication failed for 'https://github.com/officialfoneerp-tech/VIZHI_EDGE.git/'

- **critical** 2026-12-21T15:34:23.984027+00:00: runner error (T1): TypeError: copy_back_changes() missing 1 required positional argument: 'allowed_prefixes'
- **warning** 2026-12-21T15:48:19.742828+00:00: T1 auto-rejected at pre-registration review
- **critical** 2026-12-21T15:53:00.830660+00:00: fresh data fetch/validation failed for T1
- **critical** 2026-12-21T15:53:00.830759+00:00: T1 fresh data insufficient/unavailable; entering monitoring mode
- **warning** 2026-12-21T16:23:56.469621+00:00: T1 result validation not passing: ['result verdict=REJECT', 'gate not passed: net_expectancy=False', 'gate not passed: profit_factor=False', 'gate not passed: drawdown_no_worse=False', 'gate not passed: year_bucket_stability=False', 'gate not passed: chronological_halves=False', 'gate not passed: cost_stress=False', 'gate not passed: mtm_cross_check=False', 'gate not passed: multiple_testing=False']
- **warning** 2026-12-21T16:26:32.591256+00:00: V24-T1 auto-rejected honestly (C2 fails return/risk; VOL fails multiple-testing); no retry/tuning; next T2
- **critical** 2026-12-21T16:47:13.350400+00:00: T2 prereg review scope violation: ['forbidden path changed: tools/__pycache__/strategy_replay.cpython-312.pyc', 'unexpected file changed: tools/__pycache__/strategy_replay.cpython-312.pyc', 'forbidden path changed: core/__pycache__/supply_demand_v2.cpython-312.pyc', 'unexpected file changed: core/__pycache__/supply_demand_v2.cpython-312.pyc', 'forbidden path changed: core/__pycache__/supply_demand_pro.cpython-312.pyc', 'unexpected file changed: core/__pycache__/supply_demand_pro.cpython-312.pyc', 'forbidden path changed: core/__pycache__/indicators.cpython-312.pyc', 'unexpected file changed: core/__pycache__/indicators.cpython-312.pyc', 'forbidden path changed: core/__pycache__/order_constraints.cpython-312.pyc', 'unexpected file changed: core/__pycache__/order_constraints.cpython-312.pyc', 'forbidden path changed: core/__pycache__/supply_demand_unified.cpython-312.pyc', 'unexpected file changed: core/__pycache__/supply_demand_unified.cpython-312.pyc', 'forbidden path changed: core/__pycache__/adaptive_strategy.cpython-312.pyc', 'unexpected file changed: core/__pycache__/adaptive_strategy.cpython-312.pyc', 'forbidden path changed: core/__pycache__/supply_demand.cpython-312.pyc', 'unexpected file changed: core/__pycache__/supply_demand.cpython-312.pyc']
- **info** 2026-12-21T16:54:16.412265+00:00: T2 prereg review requested revision: ['reviewer verdict=REJECT']
- **critical** 2026-12-21T17:09:54.621436+00:00: credit/bonus changed during prereg review
- **info** 2026-12-21T17:20:50.740516+00:00: T2 pre-registration committed 073b1785c01b58254dbc8e6fe2dd07861713867d
