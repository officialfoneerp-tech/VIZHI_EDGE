# Independent auditor — Free Pi model policy

The VIZHI EDGE independent audit runs on Free Pi (headless `pi` CLI), which
serves its model catalog from the server rather than from this repository. The
catalog labels every model with an access class. This file records the policy,
the catalog as observed, and how to reproduce a verification.

## Policy (enforced in code, not by habit)

1. **Only `free_unlimited` models are registered and selected.** In the catalog
   that means the limited-time Free Unlimited models. `free` models spend the
   daily allowance and `premium_only` models need purchased credits; neither is
   ever selected. `tools/freepi_provider.mjs` throws if no `free_unlimited`
   model is available instead of falling through to a paid one.
2. **Preferred order:** `glm-5.3-flash` → `deepseek-v4.1-flash` → `particle`.
   Any further free-unlimited model follows alphabetically.
3. **A zero credit balance is not a block.** Free Unlimited models keep working
   on spare capacity after the daily allowance is spent. The runner retries with
   the server's instructions instead of refusing.
4. **No purchases, ever.** `/buy-credits`, `/session/reset` (which would close
   other projects' sessions) and any paid model are out of bounds.
5. **One stable session id** (`~/.free-pi/agent/vizhi-audit-session`, 0600).
   Free Pi counts concurrent sessions per id; the previous integration minted a
   new uuid per process, so four audit attempts filled the account's four slots
   and the fifth failed with `concurrent_session`. The id is reused by every
   attempt and shared by the Node provider and the Python runner.
6. **Server retry instructions win.** `Retry-After` is honoured; for
   `hourly_ceiling`, `queue_wait`, `concurrent*`, `global_cap` and
   `rolling_cap` the runner waits the instructed time (bounded to 300 s) and
   then moves to the next free-unlimited model. `model_at_capacity` and
   `upstream_error` switch model immediately.
7. **Privacy.** Requests to the model contain only the audit prompt and
   whatever the agent itself reads through its tools inside the isolated
   worktree. Credentials, `.env` files, customer data and database dumps are
   never placed in a prompt; the runner prints no token and the provider reads
   it from the local credentials file.

## Catalog as observed

`GET https://api.freepi.ai/client-version` with the signed-in token
(2026-12-14T12:23Z):

| id | display name | access | notes |
|---|---|---|---|
| `glm-5.3-flash` | GLM 5.3 Flash | `free_unlimited` | 1,048,576-token context (site) |
| `deepseek-v4.1-flash` | DeepSeek V4.1 Flash | `free_unlimited` | 1,048,576-token context (site) |
| `particle` | Particle-1 | `free_unlimited` | default model on the server |
| `hy4-flash`, `solar-mini-4`, `ling-3.0/3.1-flash`, `qwen3.7-flash`, `savant-1.4`, `gpt-oss-20b` | — | `free` | spend the daily allowance |
| `deepseek-v4-pro`, `glm-5.4`, `gemini-4-*`, `gpt-6.*`, `kimi-k3.1-pro`, … | — | `premium_only` | require purchased credits |

The previous integration hard-coded `deepseek/deepseek-v4-flash`, an id that is
not in the catalog (a legacy alias), so the audit never actually ran on a model
the server classifies as Free Unlimited.

## Reproduce the verification

```
# catalog + a 16-token request per free-unlimited model, preferred order
.venv/bin/python tools/freepi_audit.py --verify
```

A successful probe prints the model and `OK`; a capacity or session limit
prints the server's code (`hourly_ceiling`, `concurrent_session`, …) and the
runner either waits or tries the next free-unlimited model.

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
