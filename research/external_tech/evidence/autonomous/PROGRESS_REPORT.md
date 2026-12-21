# VIZHI EDGE Autonomous Research & Monitoring — Progress Report

Updated: 2026-12-21T16:47:17.199011+00:00

- **Runner status:** `running`; cycle 10
- **Active models:** primary `deepseek-v4.1-flash` (DeepSeek V4.1 Flash 1214), reviewer `glm-5.3-flash` (GLM 5.3 Flash), selected only if native CLI labels them Free Unlimited
- **Native CLI:** `/usr/bin/free-pi-cli` (no FreePI API/keys/OpenCode API; bubblewrap isolated sandbox)
- **Credit check:** {"credit_fields_unchanged": true, "free_unlimited": true, "primary_ok": true, "usage": {"account": "@InDevBase", "bonus_remaining": 1000, "credit_remaining": 0, "free_allowance_today": 4000, "free_left_today": 4000, "tier": "new", "today_tokens": "8791154 prompt / 44118 completion"}}
- **Last checkpoint UTC:** 2026-12-21T16:47:17.198986+00:00
- **Next checkpoint UTC:** 2026-12-21T16:52:17.199000+00:00
- **Paper monitoring:** {"c2_ft": {"closed": 8, "equity": 959.2511, "funding_unresolved": 0, "health": "ok", "open": 0}, "c2_original": {"closed": 18, "equity": 996.2974, "funding_unresolved": 0, "health": "ok", "open": 0}, "c2_short": {"closed": 8, "equity": 959.2575, "funding_unresolved": 0, "health": "ok", "open": 0}, "vol_funding": {"closed": 3, "equity": 984.5757, "funding_unresolved": 0, "health": "ok", "open": 0}}
- **Services:** {"vizhi-c2-ft-paper": "active", "vizhi-c2-paper": "active", "vizhi-c2-short-paper": "active", "vizhi-collector": "active", "vizhi-stability-monitor": "active", "vizhi-staging-engine": "active", "vizhi-staging-web": "active", "vizhi-v16-1-report.timer": "active", "vizhi-vol-fund-paper": "active"}
- **Monitor heartbeat:** {"critical": [], "gap_s": 896.2, "ok": true, "restart_detected": false, "samples": 572, "ts": "2026-12-21T16:25:55.522252+00:00"}

## Experiments

| Trial | Title | Status | Pre-reg commit | Fresh manifest | Result |
|---|---|---|---|---|---|
| V24-T1 | C2/VOL causal regime/side guard | rejected | 871954fdcf8a106bf5be2c95ac8343fa4395e010 | ac2c25a5d787c34c059f021d51a940f6697f46bf95bd3b433597dd42b0a6babd | REJECT |
| V24-T2 | C2/VOL funding-gate selection rework | rejected | - | - | - |
| V24-T3 | Exit-policy giveback candidate | queued | - | - | - |
| V24-T4 | Adaptive volatility/regime context | queued | - | - | - |

## Recent runner alerts

- [warning] 2026-12-21T15:16:50.908510+00:00: checkpoint skipped due to unrelated dirty files: ['?? research/external_tech/evidence/v24/', '?? tests/test_v23_autonomous.py', '?? tools/freepi_native.py']
- [critical] 2026-12-21T15:19:15.571144+00:00: Free Unlimited/model unavailable; pausing AI research, paper monitoring continues: native CLI did not show DeepSeek V4.1 Flash Free Unlimited: ───────────────────────────────────────────────────────────────────────────────────────────
  Try "explain this repo" · /help for commands
─────────────────────────────────────────────────────────────────────────────────────────────────────
- [warning] 2026-12-21T15:19:16.228106+00:00: git push failed for research/v23-autonomous: /home/ubuntu/edge/.git/ve-github-officialfoneerp-helper.sh: 6: gh: not found
remote: Invalid username or token. Password authentication is not supported for Git operations.
fatal: Authentication failed for 'https://github.com/officialfoneerp-tech/VIZHI_EDGE.git/'

- [critical] 2026-12-21T15:34:23.984027+00:00: runner error (T1): TypeError: copy_back_changes() missing 1 required positional argument: 'allowed_prefixes'
- [warning] 2026-12-21T15:48:19.742828+00:00: T1 auto-rejected at pre-registration review
- [critical] 2026-12-21T15:53:00.830660+00:00: fresh data fetch/validation failed for T1
- [critical] 2026-12-21T15:53:00.830759+00:00: T1 fresh data insufficient/unavailable; entering monitoring mode
- [warning] 2026-12-21T16:23:56.469621+00:00: T1 result validation not passing: ['result verdict=REJECT', 'gate not passed: net_expectancy=False', 'gate not passed: profit_factor=False', 'gate not passed: drawdown_no_worse=False', 'gate not passed: year_bucket_stability=False', 'gate not passed: chronological_halves=False', 'gate not passed: cost_stress=False', 'gate not passed: mtm_cross_check=False', 'gate not passed: multiple_testing=False']
- [warning] 2026-12-21T16:26:32.591256+00:00: V24-T1 auto-rejected honestly (C2 fails return/risk; VOL fails multiple-testing); no retry/tuning; next T2
- [critical] 2026-12-21T16:47:13.350400+00:00: T2 prereg review scope violation: ['forbidden path changed: tools/__pycache__/strategy_replay.cpython-312.pyc', 'unexpected file changed: tools/__pycache__/strategy_replay.cpython-312.pyc', 'forbidden path changed: core/__pycache__/supply_demand_v2.cpython-312.pyc', 'unexpected file changed: core/__pycache__/supply_demand_v2.cpython-312.pyc', 'forbidden path changed: core/__pycache__/supply_demand_pro.cpython-312.pyc', 'unexpected file changed: core/__pycache__/supply_demand_pro.cpython-312.pyc', 'forbidden path changed: core/__pycache__/indicators.cpython-312.pyc', 'unexpected file changed: core/__pycache__/indicators.cpython-312.pyc', 'forbidden path changed: core/__pycache__/order_constraints.cpython-312.pyc', 'unexpected file changed: core/__pycache__/order_constraints.cpython-312.pyc', 'forbidden path changed: core/__pycache__/supply_demand_unified.cpython-312.pyc', 'unexpected file changed: core/__pycache__/supply_demand_unified.cpython-312.pyc', 'forbidden path changed: core/__pycache__/adaptive_strategy.cpython-312.pyc', 'unexpected file changed: core/__pycache__/adaptive_strategy.cpython-312.pyc', 'forbidden path changed: core/__pycache__/supply_demand.cpython-312.pyc', 'unexpected file changed: core/__pycache__/supply_demand.cpython-312.pyc']

## Boundaries

No running strategy rule, risk setting, config.yaml, paper balance, service, production or live/real-money system is modified. Experimental strategies are not deployed. Owner approval is required before promotion of any candidate. Free Unlimited models only; pause AI research if unlimited access is unavailable or credits change.
