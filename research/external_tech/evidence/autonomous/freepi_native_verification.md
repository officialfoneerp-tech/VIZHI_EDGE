# FreePI Native CLI Verification — VIZHI Autonomous Mode

Verified: 2026-12-21T15:16:50.815559+00:00

- **CLI:** `/usr/bin/free-pi-cli` version `free-pi-cli 0.6.41`
- **Interface:** existing authenticated native `free-pi-cli` TUI in bubblewrap sandbox (no FreePI API/API key/custom endpoint/OpenCode API).
- **Primary:** `deepseek-v4.1-flash` (DeepSeek V4.1 Flash 1214) — Free Unlimited header verified
- **Reviewer:** `glm-5.3-flash` (GLM 5.3 Flash) — Free Unlimited header verified
- **Native `/model` observed Free Unlimited group:** DeepSeek V4.1 Flash 1214, GLM 5.3 Flash, Particle-1 (runner strictly allows primary+reviewer only).
- **Privacy:** runtime HOME isolated; bwrap hides `/home`, `/tmp`, `/mnt`, `/media`, `/opt`, `/srv`, `/run`, `/var`; only task workdir, isolated HOME with native sign-in (CLI credential guard blocks agent tools), and read-only public data are exposed.

## DeepSeek V4.1 Flash (`deepseek-v4.1-flash`)

- ok: `True`; Free Unlimited label: `True`; probe: `True`
- usage before: `{"account": "@InDevBase", "bonus_remaining": 1000, "credit_remaining": 0, "free_allowance_today": 4000, "free_left_today": 4000, "tier": "new", "today_tokens": "8791154 prompt / 44118 completion"}`
- usage after: `{"account": "@InDevBase", "bonus_remaining": 1000, "credit_remaining": 0, "free_allowance_today": 4000, "free_left_today": 4000, "tier": "new", "today_tokens": "8791154 prompt / 44118 completion"}`
- credit/bonus/free delta: `{"bonus_remaining": 0, "credit_remaining": 0, "free_allowance_today": 0, "free_left_today": 0}`; unchanged: `True`
- error: `None`

## GLM 5.3 Flash (`glm-5.3-flash`)

- ok: `True`; Free Unlimited label: `True`; probe: `True`
- usage before: `{"account": "@InDevBase", "bonus_remaining": 1000, "credit_remaining": 0, "free_allowance_today": 4000, "free_left_today": 4000, "tier": "new", "today_tokens": "8812457 prompt / 44163 completion"}`
- usage after: `{"account": "@InDevBase", "bonus_remaining": 1000, "credit_remaining": 0, "free_allowance_today": 4000, "free_left_today": 4000, "tier": "new", "today_tokens": "8812457 prompt / 44163 completion"}`
- credit/bonus/free delta: `{"bonus_remaining": 0, "credit_remaining": 0, "free_allowance_today": 0, "free_left_today": 0}`; unchanged: `True`
- error: `None`

