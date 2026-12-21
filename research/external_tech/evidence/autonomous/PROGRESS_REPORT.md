# VIZHI EDGE Autonomous Research & Monitoring — Progress Report

Updated: 2026-12-21T15:16:50.894079+00:00

- **Runner status:** `running`; cycle 0
- **Active models:** primary `deepseek-v4.1-flash` (DeepSeek V4.1 Flash 1214), reviewer `glm-5.3-flash` (GLM 5.3 Flash), selected only if native CLI labels them Free Unlimited
- **Native CLI:** `/usr/bin/free-pi-cli` (no FreePI API/keys/OpenCode API; bubblewrap isolated sandbox)
- **Credit check:** {"credit_fields_unchanged": true, "free_unlimited": true, "primary_ok": true, "usage": {"account": "@InDevBase", "bonus_remaining": 1000, "credit_remaining": 0, "free_allowance_today": 4000, "free_left_today": 4000, "tier": "new", "today_tokens": "8791154 prompt / 44118 completion"}}
- **Last checkpoint UTC:** 2026-12-21T15:16:50.894057+00:00
- **Next checkpoint UTC:** 2026-12-21T15:21:50.894070+00:00
- **Paper monitoring:** {"c2_ft": {"closed": 8, "equity": 959.2511, "funding_unresolved": 0, "health": "ok", "open": 0}, "c2_original": {"closed": 18, "equity": 996.2974, "funding_unresolved": 0, "health": "ok", "open": 0}, "c2_short": {"closed": 8, "equity": 959.2575, "funding_unresolved": 0, "health": "ok", "open": 0}, "vol_funding": {"closed": 3, "equity": 984.5757, "funding_unresolved": 0, "health": "ok", "open": 0}}
- **Services:** {"vizhi-c2-ft-paper": "active", "vizhi-c2-paper": "active", "vizhi-c2-short-paper": "active", "vizhi-collector": "active", "vizhi-stability-monitor": "active", "vizhi-staging-engine": "active", "vizhi-staging-web": "active", "vizhi-v16-1-report.timer": "active", "vizhi-vol-fund-paper": "active"}
- **Monitor heartbeat:** {"critical": [], "gap_s": 895.0, "ok": true, "restart_detected": false, "samples": 567, "ts": "2026-12-21T15:10:54.768305+00:00"}

## Experiments

| Trial | Title | Status | Pre-reg commit | Fresh manifest | Result |
|---|---|---|---|---|---|
| V24-T1 | C2/VOL causal regime/side guard | queued | - | - | - |
| V24-T2 | C2/VOL funding-gate selection rework | queued | - | - | - |
| V24-T3 | Exit-policy giveback candidate | queued | - | - | - |
| V24-T4 | Adaptive volatility/regime context | queued | - | - | - |

## Boundaries

No running strategy rule, risk setting, config.yaml, paper balance, service, production or live/real-money system is modified. Experimental strategies are not deployed. Owner approval is required before promotion of any candidate. Free Unlimited models only; pause AI research if unlimited access is unavailable or credits change.
