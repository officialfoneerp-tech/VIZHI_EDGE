# V19 Volatility-Expansion-4H + Funding-Tailwind Paper Engine — Independent Closure Audit

Auditor: independent closure auditor (did not write this code). No source modified; this report is the only
file written here. No service started/stopped, no paper state dir touched, no AI API called. Worktree
`/home/ubuntu/edge-v19-vol-closure`, `git log -1` =
`13fe839bffc17b835ce5c9118c752b9f5d5ec644 fix(v19-vol): close implementation audit conditions M1/M2/M4/L4 + docs`
(detached, branch `research/vol-funding-v1`), `git status --porcelain` empty before this file. Deploy worktree
`/home/ubuntu/edge-vol-funding` is at the same commit, engine `sha256 9ee3425c…6089c5` identical. Prior audit
`impl_r2` (`deepseek-v4.1-flash`) ACCEPT-conditional: `…/evidence/v19/vol_funding_impl_audit/`.

## Verdict

**ACCEPT** — all four pre-start conditions are closed and verified; `vizhi-vol-fund-paper.service` may be
installed and started against `/home/ubuntu/vol-fund-paper`. Two informational residuals (R1, R3) and one doc
nit (R2) do not gate the start.

## 1. Scope of the fix diff — PASS

```
git diff 6c62202..HEAD --stat
 docs/research_v4/V19_VOL_FUNDING_PAPER.md     | 68 +++
 tests/test_vol_funding_engine.py              | 66 +++
 tools/research_v4/vol_funding_paper_engine.py | 17 ++-
 tools/research_v4/vol_funding_parity.py       | 14 +-
 4 files changed, 156 insertions(+), 9 deletions(-)
```

Engine/parity/tests/docs only; `deploy/` untouched; no added line matches
`create_order|fetch_balance|apiKey|secret|environ|requests.|sqlite|openai|anthropic`; no C2/paper/trading/
staging/config/service file in the diff.
- **M1 — closed, safe, but test not discriminating (R1).** `_process_entry_ltf` (`:468-481`) computes
  `entry_end = entry_ms + TF_MS` and, before any fetch, returns done when
  `until >= entry_end and last + LTF_MS >= entry_end`, setting `entry_bar_done`/`last_bar_ms = entry_ms`
  (same state as the existing post-loop completion at `:511`); 4H processing continues from `last_bar_ms`.
  Probe: position survives, `entry_bar_done True`, 0 errors.
- **M2 — verified.** `metrics()['ledger_reconciled']` also subtracts open positions' accrued `funding`.
  Probe (2 closed trades ±funding + open positions +0.37/−0.12, cash built to match): residual `0.0`;
  mutating one open funding gives `-0.12`, i.e. the identity still detects genuine mismatches.
- **M4 — verified.** `_reconcile_closed_funding` sets `funding_r = -total/risk_dollars` like `_close`, so
  `r == gross_r - fee_r - funding_r` holds after reconciliation.
- **L4 — verified.** Parity docstring/command use `…/evidence/v19/vol_funding_gate_first.json` (n=357); the
  only overlay mention states n=328 is not the target. No network imports in the parity tool.

Discrimination check (engine copied to `/tmp`, source untouched): **M2 and M4 tests fail on `6c62202`**
(0.4 vs 0.0; `funding_r` 0.0 vs 0.06) — genuinely regression-guarding. The **M1 test also passes on
`6c62202`**, so it does not guard the new early return.

## 2. Docs — PASS

`docs/research_v4/V19_VOL_FUNDING_PAPER.md` (135 lines) has the frozen rule, cost/funding model, state/safety
model, verification, audit finding list (M1/M2/M4/H1/H2/M3/L4), parity command and four pre-start actions.
Independently reproduced from the 357-trade evidence:
- **H1 caveat present and numerically correct.** Max concurrent **11** (exit-before-entry tie-break) /
  **12** (entry-before-exit) = "11–12". Entries with ≥5 others open at the **entry bar close** = **68/357**
  (at `entry_ms`: 30/357 strict, 42/357 exit-inclusive; the doc uses the entry-bar-close definition). Greedy
  5-slot cap in entry order blocks **41/357**, admits 316 — exact. Doc says the book is judged on per-trade R
  expectancy/PF, not equity vs the uncapped replay, and cites the capped study (119 trades, +16.63%,
  4.86% DD).
- **M3 raw-ms convention present with the exact figures:** 99 settlements 1–30 ms after `entry_ms`,
  **53/357** gate flips under strict 8h canonicalization, **88** boundary settlements counted present but
  uncharged, **Σ|ΔR| = 0.284 R** (net +0.135 R if charged), conservative bias, change needs a new
  pre-registration. Code matches: only `_funding_gaps` canonicalizes.
- Parity command in the doc is exactly the command re-run below; the pre-start artifact section and the
  isolated-sandbox `--once` procedure are documented; `MAX_OPEN=5` enforcement is tied to the H1 caveat.

## 3. Tests and parity — PASS

```
/home/ubuntu/edge/.venv/bin/python -m pytest tests/test_vol_funding_engine.py tests/test_c2_paper_engine.py tests/test_c2_variant_engine.py tests/test_paper_upgrades.py tests/test_paper_funding.py tests/test_paper_risk.py tests/test_paper_execution_rules.py -q
→ 127 passed in 40.10s

/home/ubuntu/edge/.venv/bin/python tools/research_v4/vol_funding_parity.py --evidence /home/ubuntu/edge-v19/research/external_tech/evidence/v19/vol_funding_gate_first.json --json /tmp/vol_closure_parity.json
→ expected_n 357, matched 357, missing 0, extra 0, mismatches [], ok true (exit 0)
```

Max errors: `r 5e-9`, `funding_r 5e-9`, `fee_r 4.936e-9`, `exit_price 4.293e-9`, `entry_price 0.0`
(comparison tolerance 5e-6 R ⇒ observed error ~1000× below tolerance). Checks: `all_keys_match`,
`trade_fields_match`, `funding_coverage_20_pairs`, `all_funding_complete` true; `funding_gaps_in_holds 0`,
`gate_rate_mismatches 0`, `timing_invariants_bad 0`, `cost_formula_bad 0`; funding validation 20/20 ok; side
mix SHORT 329 / LONG 28; reasons TP 71 / SL 153 / Time 133.

## 4. Pre-start runtime conditions (read-only) — PASS

- `/home/ubuntu/vol-fund-paper`: `drwx------ ubuntu ubuntu` (mode **700**, owner ubuntu:ubuntu), **empty**.
- `systemctl list-unit-files` / `list-units --all | grep -i vol-fund`: **nothing installed or loaded** (H2 met).
- Sandbox `/tmp/vol-fund-sandbox` holds exactly `engine.lock` (0 B), `health.json` (569 B), `state.json`
  (2856 B), all mode **600** ubuntu:ubuntu; `events.jsonl` absent (no events emitted). `state.json`:
  `cycles=1`, `positions=0`, `closed=0`, `errors=[]`, cash=equity=1000.0, 20 processed bars; `health.json`:
  `status=ok`, `cycles=1`, `open=0`, `closed=0`, `funding_unresolved=0`, `error=null`.
- `runtime_safety.json`: `writes_outside_sandbox=false`, `events_written=false`, `services_started=false`,
  `implementation_final_commit=13fe839…`. My runs wrote only under `/tmp` (+ ignored `.pytest_cache`);
  `git status` stayed clean and no paper state dir was touched.

## Residual findings (non-gating)

- **R1 (informational).** M1 is a defensive early return, not a demonstrated loop fix: with
  `fetch_entry_ltf`'s real filter (`ts >= since and ts + LTF_MS <= until`) and 5-minute cycles, `6c62202`
  produced **0 errors / 48 fetches / entry_bar_done True** in the same probe, because it already sets
  `entry_bar_done` at the end of the call that consumes the final 1m bar. New precedence is still correct and
  strictly safer (no empty fetch, no pre-fill bar when a fill lands at the entry-candle boundary); the 4H
  stop/target path stays covered by `test_restart_after_open_position_and_time_exit`.
- **R2 (doc nit).** Doc says the sandbox run writes "the four expected files"; only three exist until an
  event fires (`events.jsonl` is lazy). No operational impact.
- **R3 (pre-existing, outside the diff).** `fetch_entry_ltf` returns error tuples only for empty frames, not
  for ccxt exceptions (unlike `fetch_funding`); such a failure is caught by `main()`'s cycle-level handler, so
  one cycle aborts with `health.status='error'` and its other pairs are skipped, then retried next cycle from
  persisted state. No accounting/safety effect — fold into the first post-start monitoring review.
- **R4 (disclosed, unchanged).** M3 raw-ms funding convention and the H1 concurrency expectation gap are
  documented and match the frozen research; both are research decisions, not implementation defects.

**Final verdict for starting the isolated paper service: ACCEPT.**
Start only via the documented procedure, then verify `health.json` freshness, incrementing `cycles`, and that
pre-existing service PIDs are unchanged.
