# V18 C2 Variant Implementation Audit — INDEPENDENT IMPLEMENTATION AUDITOR

Date: 2026-12-15
Worktree: `/home/ubuntu/edge-c2-variant-audit`, detached at `00b36f0`
("feat(c2): funding-filter variant gate, tests and replay parity verifier").
Auditor did not write the code. Read-only; nothing executed against
`/home/ubuntu/c2-paper`, no services started/stopped, no source modified.

## Verdict: ACCEPT

The two variant books may be started once the pre-start checklist in §E is
satisfied. No blocking defect found. All evidence below was produced in this
audit run with `/home/ubuntu/edge/.venv/bin/python`.

---

## A. Evidence summary (exact commands & counts)

```
git show --stat HEAD                       # delta as specified in scope; no other files touched
PYTHONPATH=tests /home/ubuntu/edge/.venv/bin/python -m pytest \
  tests/test_c2_paper_engine.py tests/test_c2_variant_engine.py \
  tests/test_paper_upgrades.py tests/test_paper_funding.py \
  tests/test_paper_risk.py tests/test_paper_execution_rules.py -q
  → 91 passed in 9.56s
/home/ubuntu/edge/.venv/bin/python tools/research_v4/c2_variant_parity.py \
  --evidence /home/ubuntu/edge-research-v5/research/external_tech/evidence/strategy \
  --json /tmp/audit_parity.json
  → loop_original          {expected_n:850, engine_gate_n:850, missing:0, extra:0, ok:True}
  → loop_funding_tailwind  {expected_n:321, engine_gate_n:321, missing:0, extra:0, ok:True}
  → loop_funding_short_only{expected_n:290, engine_gate_n:290, missing:0, extra:0, ok:True}
  → accounting {ok:True}  (LONG LTC diff 2.2e-16, SHORT ETH diff 0.0)
  → constants  {ok:True}  risk_pct 0.5==0.5, max_bars 30==30, start_equity 1000, max_open 5
  → written /tmp/audit_parity.json, ok True
```

Runtime checks performed (no live service touched):
- `diff -q` engine file in `/home/ubuntu/edge-research-v4` (where the unit
  `ExecStart` runs) vs this worktree → identical; `edge-research-v4` is at the
  same commit `00b36f0`.
- `ls /etc/systemd/system | grep c2` → only `vizhi-c2-paper.service` exists;
  `vizhi-c2-ft-paper.service` / `vizhi-c2-short-paper.service` are NOT
  installed (as stated).
- `/home/ubuntu/c2-paper/state.json` and `health.json` mtimes are from the
  running original service itself; this audit wrote nothing there.

## B. Findings

### B1. Original book unchanged — PASS (proof)

- `tools/research_v4/c2_paper_engine.py:84-86` — `variant_gate` returns
  `(True, None, None)` for `original` **before** any funding read. Test
  `test_original_makes_no_funding_read` (test_c2_variant_engine.py:41-52)
  installs a fetch that raises `AssertionError`; it is never called.
- Fresh state: `c2_paper_engine.py:137-152` — for `original` no `variant`/`filter`
  keys are added and `'rule'` = `rule_text()` = `RULE` (`rule_text` final
  return, line 77). Test `test_original_fresh_state_shape_is_unchanged`.
- `cycle()` original path: the only inserted code is the `variant_gate` call at
  `c2_paper_engine.py:653` which for `original` is a no-op returning constants;
  no new blocking read, no `filtered` event (`test_original_enters_without_
  funding_read` asserts zero filtered events and one position entered with
  funding fetch stubbed to error `([], 'down')`).
- `_health` now uses `rule_text()` (line 175) which equals `RULE` for
  `original`; health schema otherwise unchanged.

### B2. Filter correctness — PASS, no look-ahead or sign error found

Sign and threshold, `variant_gate` (c2_paper_engine.py:88-116) +
`_last_settled_funding` (lines 66-83):

- `carry = -side * rate`; SHORT (side=-1) receives when `rate > 0` (carry=rate);
  LONG (side=1) receives when `rate < 0` (carry=−rate). Allowed iff
  `carry >= FILTER_THRESHOLD` (default 0.00005, `>=` boundary — test
  `test_tailwind_rule` covers rate==+0.00005 SHORT allowed, +0.000049 rejected,
  LONG −0.00005 allowed, 0.0 SHORT rejected).
- `funding_short_only` rejects LONG unconditionally before the carry check
  (line 111), including a strongly tailwind LONG (`test_short_only_rule`).
- Settled-only: `_last_settled_funding` filters `int(ts) <= int(entry_ms)`,
  sorts and takes the last; a settlement **after** entry is never used
  (`test_uses_the_last_settlement_not_a_future_one`: old headwind 0.0001,
  near-entry 0.000001, future +0.001 → rejected with rate 0.000001).
- Fail-closed on: read error (`'funding unavailable: …'`), empty history
  (`'no funding history'`), no settlement at/before entry (`'no settlement
  before entry'`). All three tested.
- The engine passes `next_open = d.ts[i] + TF_MS` (entry-bar open) as
  `entry_ms` (cycle, line 652) — exactly the research convention
  (`tools/c2_variants.py::_funding_before`, `ts <= entry_ms`; the parity run
  reproducing the committed trade lists trade-for-trade confirms the
  conventions agree).
- No look-ahead found: `fetch_funding` reads only `fundingRateHistory`
  (public, settled); the gate discards `ts > entry_ms`. A rate settled exactly
  at the entry instant is knowable in practice (Binance fixes the rate at
  settlement); same boundary as the committed V17 research, and the parity
  equality proves engine == research on this point.

### B3. Sequence semantics — PASS

- In `cycle()` the signal-bar key is appended to `state['processed']` and
  `state['last_bar'][pair]` is set **before** the gate (lines 646-650); a
  filtered signal therefore consumes the bar. It `continue`s before `_enter`,
  so no position and no slot is used; `MAX_OPEN` is untouched.
- Test `test_tailwind_rejects_headwind_signal_with_event` shows position list
  empty and exactly one `filtered` event with the reason/rate/carry; a later
  bar with a tailwind rate is taken (`test_tailwind_accepts_tailwind_short`),
  matching the replay where filtering frees the slot — this is why a
  trade-list gate comparison would be invalid and the parity tool re-runs the
  loop instead.
- Restart: `processed` (last 500) and `last_bar` are persisted in
  `state.json`, atomically replaced under flock (`_save_state`, `_load_state`);
  the pre-existing `test_paper_*` suite covers duplicate-bar suppression. The
  parity tool proves trade-for-trade equality of the gate decision itself
  against the committed V17 lists (original 850/850, tailwind 321/321,
  short-only 290/290, missing=0 extra=0 in all three).
- Accounting parity: engine `r = net/risk_dollars` with
  `net = gross − cost + funding`, funding charged on **entry notional**
  (`_apply_funding`: `paid = rate * qty * pos['entry'] * side`), costs via the
  shared `execution_costs` (entry taker, exit maker only on TP). Parity
  accounting check reproduces research R for both a LONG and a SHORT baseline
  trade (diff ≤ 2.2e-16). Sizing constants identical (RISK_PCT 0.5, MAX_BARS
  30, START_EQUITY 1000, MAX_OPEN 5, LEVERAGE 10, MAX_MARGIN_FRAC 0.30,
  MIN_NOTIONAL 5 — engine lines 43-51; constants check ok).
- Remaining documented difference between forward books and the replay is the
  live-execution difference only: entry at the current mark within the 15-min
  grace window vs next-open replay. Unavoidable and disclosed.

### B4. Isolation and safety — PASS

- All persistence paths derive from `C2_PAPER_DIR`
  (c2_paper_engine.py:38-42): `state.json`, `health.json`, `events.jsonl`,
  `engine.lock` inside the book directory only. `os.makedirs(STATE_DIR)` is
  the only directory write; no other file path in the engine.
- Grep for `create_order|apiKey|secret|sign|private` in the engine: only
  docstring words and `signal.signal` — no order placement, no key handling.
  ccxt instances are created with no auth (public endpoints only: ohlcv,
  funding rate history, ticker).
- Units `deploy/vizhi-c2-ft-paper.service` / `vizhi-c2-short-paper.service`:
  `C2_PAPER_DIR=/home/ubuntu/c2-ft-paper` / `c2-short-paper`,
  `C2_PAPER_VARIANT=funding_tailwind` / `funding_short_only` — names match the
  code's env reads exactly (`C2_PAPER_DIR`, `C2_PAPER_VARIANT`).
  `ExecStart=/home/ubuntu/edge/.venv/bin/python -m tools.research_v4.
  c2_paper_engine --loop --interval 300` — correct module and interpreter.
  Hardening present: `NoNewPrivileges=true`, `PrivateTmp=true`,
  `ProtectSystem=full`, `ProtectHome=read-only`, `ReadWritePaths` limited to
  the book's own directory. With `ProtectSystem=full` and only the book dir in
  `ReadWritePaths`, the units cannot write `/home/ubuntu/c2-paper`, the
  staging DB, or any other path; `PrivateTmp` + no keys → no staging service
  contact.
- Unknown variant refuses to start (`raise SystemExit` at import, line 65;
  test `test_unknown_variant_is_refused`).
- Original `vizhi-c2-paper.service` unit and directory untouched; new units
  not yet installed (verified).

### B5. Regressions — PASS

`91 passed in 9.56s` (exact suite as specified, zero failures/skips).

## C. Minor observations (non-blocking)

1. **LOW** — `cycle()` checks the funding gate before the entry-window/
   `max_open` checks, so a stale-window signal that would have been `missed`
   is logged as `filtered`. Cosmetic ordering only; does not affect trades.
2. **INFO** — `FILTER_THRESHOLD` is parsed with `float()` at import; a bad
   value aborts startup (fail-closed, acceptable).
3. **INFO** — `fetch_funding` uses `limit=100` from `entry − 14d`; 14 days at
   8h settlement = ≤42 events, so the window cannot be truncated in practice.
4. **INFO** — parity `--signal-parity` (live vs research indicator frame) was
   NOT run in this audit (needs network; optional flag). The loop/accounting/
   constants checks it layers on were run and pass.

## D. Runtime safety verification plan (pre-start `--once`)

Judged **safe** as a pre-start check: the engine only writes inside
`C2_PAPER_DIR`, uses a key-less public-only ccxt client, has no order
functions, and `--once` runs a single cycle and exits. It must be run in a
temporary directory, never against `/home/ubuntu/c2-paper`:

```
TMP=$(mktemp -d /tmp/c2-ft-once.XXXX)
env C2_PAPER_DIR=$TMP C2_PAPER_VARIANT=funding_tailwind \
  /home/ubuntu/edge/.venv/bin/python -m tools.research_v4.c2_paper_engine --once
```

The orchestrator must assert, before `systemctl start`:

1. Exit status 0; `$TMP/state.json` exists with `variant=funding_tailwind`,
   `rule` containing "funding tailwind", fresh `start_equity=1000`,
   `cycles=1`; `$TMP/health.json` `status` in {ok, degraded} with the variant
   rule echoed.
2. `stat -c %a $TMP/state.json` = `600` (set by `_save_state`).
3. `$TMP/engine.lock` exists and is unlocked after exit (no stale holder).
4. `events.jsonl` entries (open/filtered/missed) carry a transparent `reason`;
   any `filtered` event shows variant, side, rate, carry, threshold.
5. **No writes outside `$TMP`**: `find / -newer $TMP/state.json` scoped to
   `/home/ubuntu` shows nothing new under `/home/ubuntu/c2-paper`,
   `edge-research-v4` runtime dirs, or the staging DB path; and the original
   book's state/health `mtime` and `cycles` are unchanged before/after.
6. No order/endpoint abuse: confirm the process's network reads are
   `fapi.binance.com` public markets/ohlcv/funding/ticker only (no auth headers
   are even possible — no keys configured).
7. If a live signal was in the 15-min grace window, one paper position may
   open inside `$TMP` — expected and confined; the temp book is then discarded.

## E. Pre-start checklist

- [ ] Install both unit files; `systemctl daemon-reload`.
- [ ] `mkdir -p /home/ubuntu/c2-ft-paper /home/ubuntu/c2-short-paper`,
      owner ubuntu.
- [ ] Run the §D `--once` check in a temp dir for each variant; all 7
      assertions PASS; temp dir removed afterwards.
- [ ] Confirm `/home/ubuntu/edge-research-v4` remains at `00b36f0` (units run
      from that tree; it currently matches this audited worktree exactly).
- [ ] Confirm original `vizhi-c2-paper.service` state untouched
      (equity/cycles/counters unchanged before vs after each check).
- [ ] Do NOT set `C2_FUNDING_THRESHOLD` unless a change is authorised; default
      0.00005 matches the accepted V17 research.

## F. What I could not verify

- `--signal-parity` (live engine frame vs research frame) — requires live
  network; optional; not part of the required checks.
- Actual `systemctl start` behaviour of the new units (units not installed;
  starting them is out of this audit's scope). The unit analysis is static.
- Real-time Binance rate-limit behaviour under 3 concurrent books (public
  reads only; low risk, unmeasured).
- That the committed V17 evidence files themselves are beyond tampering — I
  verified the parity tool reproduces them from the frozen research loop with
  the engine's own gate (850/321/290 exact), which is the strongest available
  cross-check.
