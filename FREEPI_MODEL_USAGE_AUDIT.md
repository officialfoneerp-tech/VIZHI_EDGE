# Free Pi Model Usage Audit — 2026-12-15

**Repository / branch:** `VIZHI_EDGE` branch `fix/freepi-model-policy` (based on accepted V16.7 `cbf4dee`).
**Scope:** the agent workflow that calls Free Pi (`tools/freepi_audit.py`, `tools/freepi_provider.mjs`, `AUDITOR_MODELS.md`, tests, and the account session usage observed on this host).
**Verdict:** configuration corrected to a **strict three-model allowlist**; all three allowed models answered through `/v1/chat/completions`; credit-balance fields changed by **zero**; no active Free Pi consumer was running during the quiet check; one unrelated external-provider background consumer was identified and left untouched; Ollama fallback is unavailable locally.

## 1. What was wrong (code and workflow)

- `tools/freepi_audit.py::free_unlimited_models()` accepted **any** catalog entry with `access == "free_unlimited"`. The policy claimed only the three named models were used, but a future/additional `free_unlimited` id would have been admitted, and `main()` appended all extra `free_unlimited` models as automatic fallbacks.
- `tools/freepi_provider.mjs::pickModels()` also appended every other `free_unlimited` model, and accepted `FREEPI_MODEL` aliases not in the three-id set.
- On an account-level wait code (`hourly_ceiling`, `global_cap`, `rolling_cap`, `queue_wait`, `concurrent*`), `freepi_audit.py` slept a capped 300 s and continued, rather than stopping with the server's `retry_after`. The external V18 retry loops amplified this into hundreds of repeated requests.
- No end-to-end credit-balance measurement existed; `--verify` only checked that a tiny request returned.

## 2. Correction implemented

Files changed in this commit:

- `tools/freepi_audit.py`
  - Adds `ALLOWED_MODELS = frozenset(PREFERRED)` with exactly `glm-5.3-flash`, `deepseek-v4.1-flash`, `particle`.
  - `free_unlimited_models()` now requires **both** `id in ALLOWED_MODELS` **and** live catalog `access == "free_unlimited"` and not unavailable. Every other `free_unlimited`, `free`, `premium_only` and legacy id is dropped.
  - `main()` refuses unknown `--models` ids before any request or attempt and records `policy.strict_allowlist`, `disallowed_models`, `requested_models`; the generic free-unlimited fallback loop was removed.
  - `_chat()` refuses any non-allowlisted model with `ValueError` before opening a connection.
  - Account-level/time-based server blocks now **stop immediately**, record `blocked = {model, code, retry_after, retried: false}`, and are not retried in a loop. Per-model capacity errors may move once to the next allowlisted model. Paid/premium error codes are refused.
  - `discover_and_verify()` (`--verify`) stops on the first account-level wait code instead of probing the remaining models.
- `tools/freepi_provider.mjs`
  - `ALLOWED` set; `pickModels()` filters strictly on allowlist + `free_unlimited` + available and no longer appends other free-unlimited models.
  - Invalid `FREEPI_MODEL` throws before catalog/model registration; provider still throws rather than registering any credit/premium model.
- `tools/freepi_credit_check.py` (new)
  - Measures `/me` + `/me/stats` before and after one tiny request per allowlisted model, records deltas and `retry_after`, stops without retry on account-level blocks, refuses disallowed models before network, never buys credits/resets quota.
- `tests/test_freepi_audit_policy.py`
  - Strict-three allowlist assertions (extra free-unlimited, wrong access class, unavailable, `free`, `premium_only` rejected), provider `pickModels` executed under Node against a hostile catalog, disallowed `--models` refused before any call, and blocked-run meta assertions (`retried=false`).
- `AUDITOR_MODELS.md` updated to the strict policy and this audit.

No paid model was configured, called, or made available as an automatic fallback. No purchase endpoint (`/buy-credits`), no `/session/reset`, no quota bypass was used.

## 3. Server catalog verification

`GET https://api.freepi.ai/client-version` at 2026-12-15T15:40Z (raw snapshot:
`research/external_tech/evidence/freepi_model_audit/raw/catalog.json`):

| access class | count | action |
|---|---:|---|
| `free_unlimited` | 3 | allowlisted only when id is one of `glm-5.3-flash`, `deepseek-v4.1-flash`, `particle` |
| `free` | 6 | never registered/selected (spends daily allowance) |
| `premium_only` | 24 | never registered/selected (needs purchased credits) |

The three allowlisted ids are exactly Particle-1 (`particle`), GLM 5.3 Flash
(`glm-5.3-flash`) and DeepSeek V4.1 Flash (`deepseek-v4.1-flash`).

## 4. Live verification and credit-balance evidence

Raw captures: `research/external_tech/evidence/freepi_model_audit/raw/`; consolidated evidence: `research/external_tech/evidence/freepi_model_audit/evidence.json`.

Baseline before probes: account `InDevBase` (`tier=new`, `lane=fallback`),
`allowance_credits=4000`, `remaining_credits_today=0`,
`remaining_usd_today=0`, `credit_usd=0`, all bonus/premium fields `0`,
`spent_usd_today=0.639644542` (already above `cap_usd_today=0.4`),
`request_count_today=309`, `prompt_tokens_today=16,728,307`,
`completion_tokens_today=83,616`.

### 4.1 OpenAI-compatible HTTP interface (`POST /v1/chat/completions`)

Each model received exactly one minimal request (39 prompt / 16 completion
tokens) with `/me/stats` read immediately before and after:

| Model | Display | HTTP | Time | request delta | prompt/comp delta | `credit_usd` Δ | `remaining_credits_today` Δ | `remaining_usd_today` Δ | `spent_usd_today` Δ |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `particle` | Particle-1 | 200 | 3.6 s | +1 | +39/+16 | **0** | **0** | **0** | +$0.000023175 |
| `glm-5.3-flash` | GLM 5.3 Flash | 200 | 5.0 s | +1 | +39/+16 | **0** | **0** | **0** | +$0.000023175 |
| `deepseek-v4.1-flash` | DeepSeek V4.1 Flash | 200 | 4.0 s | +1 | +39/+16 | **0** | **0** | **0** | +$0.000023175 |

`premium_credits`, `premium_bought_credits`, `premium_gifted_credits`,
`bonus_credits` and `bonus_wallet_credits` remained 0 at the post-probe `/me`
snapshot; `credit_credits` remained 0. Additional fields recorded before/after
in the raw captures are in `raw/probe_*.json`.

**Conclusion on credits:** all three allowed models returned HTTP 200 and
**no credit balance field was consumed**: `credit_usd` Δ 0,
`remaining_credits_today` Δ 0, `remaining_usd_today` Δ 0, premium/bonus
Δ 0. The server's token metering did increment `spent_usd_today` by
$0.000023175 per probe and `request_count_today` by 1 per probe; that is
server usage accounting on the exhausted-allowance `fallback` lane, not a
credit-balance deduction. **Limitation disclosed:** the account started the
probe with `remaining_credits_today=0` (daily 4000 credits already exhausted),
so this probes the exhausted-allowance `fallback` lane only; it is not a
positive-balance test. Later post-reset real-workload evidence (§8) showed
that tiny immediate probes can show zero delta even though actual usage
consumes the free daily allowance, so this pre-reset result is not evidence of
zero marginal credit cost. A fresh-allowance test was run after the
2026-12-16T00:00Z refill and confirmed real allowance consumption.

### 4.2 CLI/provider interface

One end-to-end `pi` CLI + `tools/freepi_provider.mjs` probe (`particle`) was
attempted after the three HTTP probes. It returned HTTP
`429 hourly_ceiling — "Our spare capacity is busy right now"`. Per instruction
it was **not retried**; delta fields were all 0 and no tokens/requests were
metered (`raw/cli_provider_attempt.json`). The supported HTTP interface
succeeded for all three models. The provider allowlist itself was verified
offline with Node against a hostile catalog (extra `free_unlimited`, `free`,
`premium_only`, duplicate wrong-class ids) and returns only the three allowed
ids.

## 5. Existing agent / background session audit

Read-only checks are in `research/external_tech/evidence/freepi_model_audit/raw/active_consumers.json` and `raw/idle_check.json`.

### 5.1 No active Free Pi consumer now

- **45-second quiet check** (15:36Z): `request_count_today`, `prompt_tokens_today`,
  `completion_tokens_today`, `spent_usd_today` and all credit fields had
  **zero delta**. No Free Pi TCP connections existed.
- **Idle Free Pi TUI processes** (left untouched):
  - tmux `sk`: PID 814452 `/home/ubuntu/SK` `free-pi` (started Dec 13;
    footer shows DeepSeek V4.1 Flash, "0 credits · spare capacity");
  - tmux `glm1`: PID 1365018 `/tmp/glmprobe` `free-pi` (started Dec 13;
    `models_probe` ran with legacy selector earlier; no saved session files);
  - tmux `SK`: PID 2622330 `free-pi` `--device-login` shell/TUI (started Dec 14).
  All are idle, made no session-file writes on 2026-12-15 (latest user
  session files are 2026-12-14T21:55Z and 2026-12-14T22:11Z), have no TCP
  connections, and were **not interrupted**. They are generic interactive CLI
  TUIs that *can* select `free`/`premium_only` models from the picker, so
  they remain a policy risk if used manually; the repository-driven workflow
  is now allowlist-locked.

### 5.2 Where today's usage came from

Before the verification probes, the account already showed `309` requests,
`16,728,307` prompt tokens, `83,616` completion tokens and
`spent_usd_today=0.639644542` (cap `0.40`), `remaining_credits_today=0`.
The only Free Pi session artifacts dated **2026-12-15** are from the completed
V18 audit workflow in this host: `impl_r1` (03:41Z), the `research_r1` attempts
(106 session files 07:01–10:51Z plus the final 14:52Z one), all using the
allowed `glm-5.3-flash`/`deepseek-v4.1-flash`/`particle` ids. No other
project's Free Pi session wrote today. Source of today's Free Pi metered
usage: **the completed V18 audit retry/agent attempts** (not an active
background process at audit time), now stopped; this is why the baseline
balance was zero at probe time. The prior retry loop behavior has been fixed
(account-level blocks stop with `retry_after`, no loop).

### 5.3 Other background consumer found (not Free Pi; not interrupted)

FONE's continuous OpenCode runner is actively working on an unrelated project
and is consuming **external CheapLLM API credits**, not the Free Pi account:

- processes: tmux `fone-continuous` shell PID 363788 → runner
  `/home/ubuntu/fone-hardening/scripts/agent/continue_runner.mjs` → `opencode`
  PID 1700706; runner state at 2026-12-15T15:33:56Z cycle **363**, branch
  `hardening/prod-trust-v1`, push verified. Logs append every cycle with token
  counts and `"cost":0` (local provider config declares no cost).
- source config: global `/home/ubuntu/.config/opencode/opencode.json` defines
  provider `cheapllm` (`baseURL: https://cheapllm.shop/v1`, model
  `deepseek-v4.1-flash-1017`) with a **hardcoded bearer key** (redacted;
  value not printed or copied into this repo). This is a paid external API
  key, outside Free Pi and outside this repo; left running as instructed.
- recommendation for owner (not executed): move that key to an environment
  file/secret store, rotate it if it was committed/exposed, and decide
  whether the unrelated continuous runner should be allowed to keep spending
  that provider's credits.
- separate paused/historical harness: `/home/ubuntu/SK-4.2/harness/glm_pty.py`
  + `audit_runner.py` drove the interactive Free Pi TUI via PTY and selected
  `/model` by text filter "GLM" (not a strict allowlist). It is **not running
  now** (no processes; last state finished 2026-12-14T22:38:52Z; no files
  modified today). Untouched; flagged as a policy risk to port to the strict
  repo runner instead of interactive TUI.

## 6. Local Ollama fallback evaluation

Because Free Pi CLI/provider capacity returned `hourly_ceiling` for the larger
CLI probe (although all three tiny HTTP probes succeeded), the requested local
fallback was evaluated read-only:

- `ollama` binary: **not installed** (`command -v ollama` empty);
- Ollama systemd service: **inactive/absent**; localhost:11434 not listening;
- model files: no `.gguf` / manifest/models directory under
  `/home/ubuntu/.ollama`, `/usr/share/ollama`, `/var/lib/ollama` (only old
  cache/history/keys files; no models);
- hardware: **no GPU**, 2 vCPU, 11 GiB RAM (1.9 GiB free, 7.2 GiB available),
  9 GiB swap.

**Conclusion:** no existing local Ollama model is available as an independent
offline audit fallback; none was downloaded or installed (no network/storage
cost and no unrequested software). Free Pi HTTP verification succeeded for all
three allowlisted models, so the fallback was not needed for this audit.

## 7. Tests and evidence

```
/home/ubuntu/edge/.venv/bin/python -m pytest tests/test_freepi_audit_policy.py -q
→ 17 passed
```

Evidence files:

- `research/external_tech/evidence/freepi_model_audit/evidence.json`
- `research/external_tech/evidence/freepi_model_audit/raw/catalog.json`
- `research/external_tech/evidence/freepi_model_audit/raw/probe_particle.json`
- `research/external_tech/evidence/freepi_model_audit/raw/probe_glm_deepseek.json`
- `research/external_tech/evidence/freepi_model_audit/raw/cli_provider_attempt.json`
- `research/external_tech/evidence/freepi_model_audit/raw/idle_check.json`
- `research/external_tech/evidence/freepi_model_audit/raw/account_after.json`
- `research/external_tech/evidence/freepi_model_audit/raw/active_consumers.json`

**Hard constraints kept:** no purchases; no paid API/model calls; no quota
bypass; no `/session/reset`; unrelated running projects were not interrupted.


## 8. Post-reset verification — 2026-12-16T00:00Z (positive allowance)

The earlier pre-reset probe had `remaining_credits_today=0`; after the daily
refill the allowlisted models were verified again with a positive balance:

- Baseline immediately after reset (`raw/post_reset_baseline.json`, captured
  00:00:18Z): `remaining_credits_today=4000`, `allowance_credits=4000`,
  `remaining_usd_today=0.4`, `spent_usd_today=0`, `credit_usd=0`, all
  bonus/premium fields 0, `request_count_today=0`, `lane=standard`.
- One minimal request per allowed model (`post_reset_credit_check.json`,
  run through `tools/freepi_credit_check.py`): GLM 5.3 Flash HTTP 200 (1.6 s,
  `PI_VERIFY_OK`), DeepSeek V4.1 Flash HTTP 200 (1.1 s), Particle-1 HTTP 200
  (1.8 s). Immediate before/after `/me` + `/me/stats` deltas for **every
  model**: `credit_usd` 0, `remaining_credits_today` 0, `remaining_usd_today`
  0.0, `spent_usd_today` 0, `allowance_credits` 0, bonus/premium fields 0;
  `request_count_today` +1 per probe (total 3), tokens 149 prompt / 44
  completion.
- Post-probe snapshot: `remaining_credits_today=4000`, `remaining_usd_today=0.4`,
  `spent_usd_today=0`, `credit_usd=0`, `request_count_today=3`.

**Important correction — actual credit consumption.** The immediate zero delta
from those tiny probes did **not** prove zero marginal credit cost. A
subsequent 10-minute independent execution audit (see
`V18_EXECUTION_AUDIT.md`) used the allowlisted `glm-5.3-flash`
(`free_unlimited`) through `tools/freepi_audit.py` for 78 additional requests
(attempt 1, rc 0, no block). The `/me/stats` snapshot at 00:12Z
(`raw/post_reset_after_execution_audit.json`) showed:

- `remaining_credits_today` 4000 → **2228** (**−1772 credits**);
- `remaining_usd_today` 0.4 → **0.222773** (**−$0.177227**);
- `spent_usd_today` 0 → **$0.177227697**;
- `request_count_today` 3 → **81** (+78);
- tokens 149 → 4,487,785 prompt (+4,487,636), 44 → 29,303 completion
  (+29,259);
- `credit_usd` stayed **0**, `credit_credits` 0, allowance 4000, and all
  premium/bonus fields stayed **0**; `blocked: null`.

**Conclusion:** after the reset, `free_unlimited` requests **do consume the
free daily allowance** (1,772 of 4,000 credits / $0.1772 for the 78-request
audit; 2,228 credits remained), while consuming **zero purchased-credit
(`credit_usd`) and premium/bonus credits**. The earlier tiny-probe
zero-delta result was a measurement limitation of that immediate snapshot and
is withdrawn as evidence of zero consumption. This matches the pre-reset
observation that the service keeps serving after the daily allowance reaches
zero on spare capacity, with no purchased-credit deduction.

