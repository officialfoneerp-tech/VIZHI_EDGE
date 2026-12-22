# FreePI credit-drop attribution & isolated verification — 2026-12-22

## Result

- **Credit drop:** 115 free credits (`4,000 -> 3,885`) detected `2026-12-21T19:05:44Z` during V24-T3 implementation; credit 0 and bonus 1,000 unchanged.
- **Attributed cause:** a single `web_search` server-tool call from the concurrently running **SK Player** `free-pi-cli` session (`/home/ubuntu/SK`, root HOME `/home/ubuntu/.free-pi`) on the same `@InDevBase` account at `2026-12-21T18:59:41.823Z` (result `18:59:52.139Z`). Its tool result records `{"ok": true, "cost_usd": "0.011550000"}` = `115.5` credits at `1e4 credits/USD` (client displays ceiling 116; server delta 115).
- **VIZHI T3 own calls:** 59 `deepseek-v4.1-flash` calls, 11,934,551 total tokens, only local `read/bash/write/edit` tools, **0** server tools (`web_search`/`docs_lookup`/etc.); inference consumed 0 credits.
- **Why Free Unlimited still saw a credit charge:** CLI 0.6.41 source states server tools use the daily allowance first, then credits, *even on free models*. Free Unlimited covers model inference only.
- **Same charge recurred 2026-12-22:** after the UTC daily reset (4,000), the same SK session made another `web_search` at `11:19:10Z` (`cost_usd 0.011550000`), taking the balance back to `3,885` (current reading `18:30Z`); confirms the mechanism.
- **Isolated native verification:** both allowed models (`deepseek-v4.1-flash`, `glm-5.3-flash`) showed `Free Unlimited`, answered `PI_NATIVE_OK`, and `/usage` was unchanged before/after (`3,885/4,000` free, `0` credit, `1,000` bonus; deltas 0). Evidence: `freepi_native_verification_20261222.json`.
- **Shared-account caution:** other sessions using `web_search`, `docs_lookup`, image tools or paid models can still trip the VIZHI before/after guard; the guard remains unchanged. No other session was killed or modified.

## Evidence files

- Detailed JSON: `research/external_tech/evidence/autonomous/CREDIT_ATTRIBUTION_20261222.json`
- Verification JSON: `research/external_tech/evidence/autonomous/freepi_native_verification_20261222.json`
- Attribution session excerpt: `/home/ubuntu/.free-pi/agent/sessions/--home-ubuntu-SK--/2026-12-21T18-53-59-408Z_01a299f4-12f0-72ca-946f-75e19a651511.jsonl` (toolCall/result timestamps above)
- T3 implementation session: `/home/ubuntu/vizhi-autonomous/runtime/T3/implementation/.free-pi/agent/sessions/--home-ubuntu-vizhi-autonomous-sandboxes-T3-implementation-65800956--/2026-12-21T18-34-20-101Z_01a299e2-1444-7691-873a-b538fea43f65.jsonl`
