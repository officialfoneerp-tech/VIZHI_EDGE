# Independent auditor — Free Pi model policy

The VIZHI EDGE independent audit runs on Free Pi (headless `pi` CLI), which
serves its model catalog from the server rather than from this repository. The
catalog labels every model with an access class. This file records the policy,
the catalog as observed, and how to reproduce a verification.

## Policy (enforced in code, not by habit)

1. **Strict allowlist: only three server-verified `free_unlimited` models.**
   The only ids that may be registered or selected are `glm-5.3-flash` (GLM
   5.3 Flash), `deepseek-v4.1-flash` (DeepSeek V4.1 Flash) and `particle`
   (Particle-1), and only when the live `/client-version` catalog labels that
   id `access == "free_unlimited"` and not unavailable. Any other
   `free_unlimited` id, every `free` credit-spending model, every
   `premium_only` model and every legacy alias is ignored/rejected; unknown
   `--models` requests are refused before any request is sent.
   `tools/freepi_provider.mjs` throws instead of falling through to any other
   model, so there is no automatic paid fallback.
2. **Preferred order:** `glm-5.3-flash` → `deepseek-v4.1-flash` → `particle`.
   Order is preference only; the set is fixed to those three ids.
3. **A zero credit balance is not a block.** The allowlisted Free Unlimited
   models keep working on spare capacity after the daily allowance is spent.
   The 2026-12-15 probe confirmed that `credit_usd`, `remaining_credits_today`,
   `remaining_usd_today` and premium credit fields did not change; the server
   still records token usage in `spent_usd_today` (evidence:
   `research/external_tech/evidence/freepi_model_audit/`, report:
   `FREEPI_MODEL_USAGE_AUDIT.md`).
4. **No purchases, ever.** `/buy-credits`, `/session/reset` (which would close
   other projects' sessions) and any paid model are out of bounds.
5. **One stable session id** (`~/.free-pi/agent/vizhi-audit-session`, 0600).
   Free Pi counts concurrent sessions per id; the previous integration minted a
   new uuid per process, so four audit attempts filled the account's four slots
   and the fifth failed with `concurrent_session`. The id is reused by every
   attempt and shared by the Node provider and the Python runner.
6. **Server retry instructions win; blocked requests are not re-hammered.**
   On an account/time-based server block (`hourly_ceiling`, `queue_wait`,
   `concurrent*`, `global_cap`, `rolling_cap`, `daily_cap`) the runner records
   the server's `retry_after` in `<round>.meta.json` under `blocked` and stops
   immediately without sleeping in a retry loop or probing other models.
   Per-model capacity (`model_at_capacity`, `upstream_error`) may move once to
   the next allowlisted model. A paid/premium error is always refused.
7. **Privacy.** Requests to the model contain only the audit prompt and
   whatever the agent itself reads through its tools inside the isolated
   worktree. Credentials, `.env` files, customer data and database dumps are
   never placed in a prompt; the runner prints no token and the provider reads
   it from the local credentials file.

## Catalog as observed

`GET https://api.freepi.ai/client-version` with the signed-in token
(2026-12-15T15:40Z catalog snapshot in evidence: 3 `free_unlimited`, 6 `free`,
24 `premium_only`):

| id | display name | access | notes |
|---|---|---|---|
| `glm-5.3-flash` | GLM 5.3 Flash | `free_unlimited` | allowlisted |
| `deepseek-v4.1-flash` | DeepSeek V4.1 Flash | `free_unlimited` | allowlisted |
| `particle` | Particle-1 | `free_unlimited` | allowlisted; default model on the server |
| `hy4-flash`, `solar-mini-4`, `ling-3.0/3.1-flash`, `qwen3.7-flash`, `savant-1.4`, `gpt-oss-20b` | — | `free` | spend the daily allowance; never selected |
| `deepseek-v4-pro`, `glm-5.4`, `gemini-4-*`, `gpt-6.*`, `kimi-k3.1-pro`, … | — | `premium_only` | require purchased credits; never selected |

The previous integration hard-coded `deepseek/deepseek-v4-flash`, an id that is
not in the catalog (a legacy alias), so the audit never actually ran on a model
the server classifies as Free Unlimited. The 2026-12-15 audit found the old
code also accepted *any* `free_unlimited` id; that generic fallback was
removed in `fix/freepi-model-policy`.

## Reproduce the verification

```
# catalog + a 16-token request per allowlisted model, preferred order
.venv/bin/python tools/freepi_audit.py --verify

# credit-balance before/after probe + strict allowlist evidence
.venv/bin/python tools/freepi_credit_check.py \
  --json research/external_tech/evidence/freepi_model_audit/evidence.json
```

A successful probe prints the model and `OK`; an account-level block prints the
server's code (`hourly_ceiling`, `concurrent_session`, …) and `retry_after`,
stops immediately, and is not retried.

## What the audit reports

Every audit run writes `<round>.meta.json` next to its logs with:

* `catalog.free_unlimited` — the ids/access classes seen at run time,
* `model_used` — the model that actually produced the report,
* `attempts[]` — model, access, exit code, server error code, duration and log
  path for every attempt, so a fallback is visible rather than silent.

The final GitHub report cites the auditor's model and the tested commit from
that file.

## Audit rounds actually run

| Round | Date | Model | Access | Attempts | Result |
|---|---|---|---|---|---|
| 1 | 2026-12-13 | `deepseek/deepseek-v4-flash` (legacy id) | — | 1 | REJECT |
| 2 | 2026-12-13 | `deepseek/deepseek-v4-flash` (legacy id) | — | 1 | REJECT |
| 3 | 2026-12-14 | `deepseek/deepseek-v4-flash` (legacy id) | — | 1 | ACCEPT + 6 follow-ups |
| 4 | 2026-12-14 | `deepseek/deepseek-v4-flash` (legacy id) | — | 1 | ACCEPT |
| 5 | 2026-12-14 | `glm-5.3-flash` | `free_unlimited` | 1 | ACCEPT + F1 condition |
| 6 | 2026-12-14 | `glm-5.3-flash` | `free_unlimited` | 1 | ACCEPT |
| 7 | 2026-12-14 | `glm-5.3-flash` | `free_unlimited` | 1 | REJECT (evidence hygiene only) |
| 8 | 2026-12-14 | `glm-5.3-flash` | `free_unlimited` | 1 | **ACCEPT, no condition** |

Each round's `<round>.meta.json` records the catalog snapshot, the model, its
access class, the attempt count and the log path. The legacy id used in rounds
1–4 is not in the current catalog; those rounds ran before the integration was
corrected and are preserved as history.

## Credit and model-usage audit — 2026-12-15

Full report: `FREEPI_MODEL_USAGE_AUDIT.md`; raw evidence:
`research/external_tech/evidence/freepi_model_audit/`.

- **Strict allowlist enforced:** `tools/freepi_audit.py` and
  `tools/freepi_provider.mjs` now accept only `glm-5.3-flash`,
  `deepseek-v4.1-flash` and `particle` when the server labels them
  `free_unlimited`; additional `free_unlimited`, `free`, `premium_only` and
  legacy ids are rejected; disallowed `--models` requests fail before any
  request; account-level server blocks stop the runner without retry.
- **All three allowed models tested** through the OpenAI-compatible
  `/v1/chat/completions` interface: HTTP 200 for Particle-1 (3.6 s), GLM 5.3
  Flash (5.0 s) and DeepSeek V4.1 Flash (4.0 s). A single CLI/provider probe
  (Particle-1) hit `hourly_ceiling` and was **not retried**; offline provider
  allowlist tests pass.
- **Credit delta:** before/after `/me` + `/me/stats` for each probe:
  `credit_usd`, `remaining_credits_today`, `remaining_usd_today`, bonus and
  premium credit fields all unchanged (0 → 0). The server metered token usage
  in `spent_usd_today` (+$0.0000232 per 39 prompt / 16 completion tokens) and
  incremented `request_count_today` by 1 per probe; baseline `remaining_credits_today`
  was already 0 (`spent_usd_today` 0.6396 > cap 0.40) before probes, so this
  confirms no further credit-balance deduction, not a fresh-allowance test.
- **Existing consumers:** no active Free Pi process/connection during the 45 s
  quiet check (zero delta in requests/tokens/spend). Today's earlier Free Pi
  metered usage (`309` requests, `16.7M` prompt tokens, `$0.6396`) comes from
  the completed V18 audit attempts (session files dated 2026-12-15); the idle
  free-pi TUI sessions in tmux (`sk`, `glm1`, `SK`) made no requests today.
  Unrelated active background consumer: FONE's continuous OpenCode runner
  (`fone-hardening`, cycle 363) uses the global `cheapllm` provider config with
  a hardcoded bearer key (not Free Pi); reported without interrupting it.
- **Ollama fallback:** no binary, no service, no local model files, no GPU
  (2 vCPU / 11 GiB RAM); not installed/pulled. Free Pi HTTP probes succeeded.
- No purchases, no paid models, no quota bypass.

