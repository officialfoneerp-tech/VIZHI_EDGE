# VIZHI EDGE Autonomous Research & Monitoring — Progress Report

Updated: 2026-12-24T09:17:16.108713+00:00

- **Runner status:** `paper_observation`; cycle 312
- **Active models:** primary `deepseek-v4.1-flash` (DeepSeek V4.1 Flash 1214), reviewer `glm-5.3-flash` (GLM 5.3 Flash), selected only if native CLI labels them Free Unlimited
- **Native CLI:** `/usr/bin/free-pi-cli` (no FreePI API/keys/OpenCode API; bubblewrap isolated sandbox)
- **Credit check:** {"credit_fields_unchanged": true, "free_unlimited": true, "primary_ok": true, "usage": {"account": "@InDevBase", "bonus_remaining": 1000, "credit_remaining": 0, "free_allowance_today": 4000, "free_left_today": 4000, "tier": "new", "today_tokens": "0 prompt / 0 completion"}}
- **Last checkpoint UTC:** 2026-12-24T09:17:16.108692+00:00
- **Next checkpoint UTC:** 2026-12-24T09:22:16.108705+00:00
- **Paper monitoring:** {"c2_ft": {"closed": 10, "equity": 949.399, "funding_unresolved": 0, "health": "ok", "open": 0}, "c2_original": {"closed": 21, "equity": 979.7163, "funding_unresolved": 0, "health": "ok", "open": 1}, "c2_short": {"closed": 10, "equity": 949.4052, "funding_unresolved": 0, "health": "ok", "open": 0}, "vol_funding": {"closed": 4, "equity": 967.7503, "funding_unresolved": 0, "health": "ok", "open": 4}}
- **Services:** {"vizhi-c2-ft-paper": "active", "vizhi-c2-paper": "active", "vizhi-c2-short-paper": "active", "vizhi-collector": "active", "vizhi-stability-monitor": "active", "vizhi-staging-engine": "active", "vizhi-staging-web": "active", "vizhi-v16-1-report.timer": "active", "vizhi-vol-fund-paper": "active"}
- **Monitor heartbeat:** {"critical": [], "gap_s": 897.9, "ok": true, "restart_detected": false, "samples": 830, "ts": "2026-12-24T08:55:55.420561+00:00"}

## Paper observation mode

- **Active:** True; status active; 2026-12-24T03:54:35.913231+00:00 .. 2027-01-23T03:54:35.913231+00:00 (30 days)
- **Verified daily reports:** 1; last date 2026-12-24; paths {'json': '/home/ubuntu/edge-v22/research/external_tech/evidence/autonomous/paper_observation/daily/paper_daily_2026-12-24.json', 'markdown': '/home/ubuntu/edge-v22/research/external_tech/evidence/autonomous/paper_observation/daily/paper_daily_2026-12-24.md'}
- **Weekly audits completed:** 0; last paths None; final paths None
- **Service recovery:** events 1; unresolved failed services []; last recovery 2026-12-24T09:16:58.236160+00:00
- **Telegram:** configured True; last_ok True; last_error None
- **Observation safety:** paper only; live trading disabled; no new strategies; no parameter tuning; FreePI native CLI not called.

## Experiments

| Trial | Title | Status | Pre-reg commit | Fresh manifest | Result |
|---|---|---|---|---|---|
| V24-T1 | C2/VOL causal regime/side guard | rejected | 871954fdcf8a106bf5be2c95ac8343fa4395e010 | ac2c25a5d787c34c059f021d51a940f6697f46bf95bd3b433597dd42b0a6babd | REJECT |
| V24-T2 | C2/VOL funding-gate selection rework | rejected | 073b1785c01b58254dbc8e6fe2dd07861713867d | 09f91087bb7afb2737f61db84af6df458a028d779aa79e4cb53ac24b9b0a0c4e | REJECT |
| V24-T3 | Exit-policy giveback candidate | rejected | 84cb9210d18ab9b63834ac6a18c9c0d77e532e2a | 884aa03b3c20cf99a638bfc29c8afd57d41206b0820e1538a4c01057c058fcaf | REJECT |
| V24-T4 | Adaptive volatility/regime context | rejected | 36bea583608add77aa744e9813e36530c875fac5 | 9e1cfdc1d981479b81ea79f07afeb94830272e9d0aca0706fb0d0f88fc67e03e | REJECTED |

## Recent runner alerts

- [critical] 2026-12-21T19:05:44.915999+00:00: CREDIT GUARD TRIPPED: free credits 4000->3885 during T3 implementation; AI research PAUSED pending owner verification; paper monitoring continues. T3 sandbox preserved, not validated/committed.
- [info] 2026-12-22T18:42:53.329004+00:00: T3 resuming implementation from preserved checkpoint /home/ubuntu/vizhi-autonomous/sandboxes/T3/implementation-65800956 (14 files restored)
- [warning] 2026-12-22T18:48:20.943125+00:00: T3 auto-rejected: pre-registered gates failed honestly (verdict=REJECT; failed gates: vs_baseline_return, chronological_halves, regime_context, multiple_testing, portfolio_risk)
- [info] 2026-12-22T19:03:45.921223+00:00: T4 prereg review requested revision: ['reviewer verdict=REJECT']
- [info] 2026-12-22T19:16:21.394602+00:00: T4 pre-registration committed 36bea583608add77aa744e9813e36530c875fac5
- [warning] 2026-12-22T19:57:04.731648+00:00: T4 auto-rejected: invalid result integrity/validation (problems=['fresh_manifest_sha256 mismatch', 'result verdict=REJECT', 'gate not passed: G1_net_expectancy', 'gate not passed: G2_profit_factor', 'gate not passed: G3_improvement_vs_baseline', 'gate not passed: G4_drawdown', 'gate not passed: G5_sample_adequacy', 'gate not passed: G6_calendar_year_buckets', 'gate not passed: G7_chronological_halves', 'gate not passed: G8_cost_stress', 'gate not passed: G9_sides', 'gate not passed: G10_funding_integrity', 'gate not passed: G11_concentration', 'gate not passed: G12_portfolio_bootstrap', 'gate not passed: G13_mtm_cross_check', 'gate not passed: G14_parity_causality', 'gate not passed: G15_independent_reproduction'])
- [critical] 2026-12-23T16:11:43.474865+00:00: paper monitoring: monitor heartbeat not ok: critical=['errors_since_start']
- [critical] 2026-12-23T17:27:57.298759+00:00: paper monitoring: monitor heartbeat not ok: critical=['funding_observability']
- [critical] 2026-12-23T17:43:35.111665+00:00: paper monitoring: monitor heartbeat not ok: critical=['funding_observability']
- [critical] 2026-12-24T09:17:05.082202+00:00: paper service failure recovered: vizhi-staging-engine was 'error:TimeoutExpired'; auto-restart attempt 1 succeeded; now active

## Boundaries

No running strategy rule, risk setting, config.yaml, paper balance, service, production or live/real-money system is modified. Experimental strategies are not deployed. Owner approval is required before promotion of any candidate. Free Unlimited models only; pause AI research if unlimited access is unavailable or credits change.
