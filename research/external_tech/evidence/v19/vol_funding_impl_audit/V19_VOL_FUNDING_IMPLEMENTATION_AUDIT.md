# V19 Volatility-Expansion-4H + Funding-Tailwind Paper Engine — Independent Implementation Audit

Auditor: independent implementation auditor (did not write this code). No source file was modified; the
only artifact written in this worktree is this file.
Worktree `/home/ubuntu/edge-v19-impl-audit`, detached at `6c62202edc7f47414bb9700ec9538bafdde63a57`
(`git log -1`), branch `research/vol-funding-v1`, base `00b36f0d6182286b4b9c2fb36342a5a71833f829`.
Scope: `tools/research_v4/vol_funding_paper_engine.py`, `tools/research_v4/vol_funding_parity.py`,
`tests/test_vol_funding_engine.py`, `deploy/vizhi-vol-fund-paper.service`, `docs/research_v4/V19_VOL_FUNDING_PAPER.md`.

## Verdict

**ACCEPT — conditional** on the four pre-start actions in the last section.
No CRITICAL defect: no order/credential/database/AI path, no accounting corruption, exact 357/357 parity
with the V19-CORR1 gate-first stream (max error 5e-9). Remaining defects are in the surrounding paths
(systemd state dir, entry-bar monitor loop, reconciled `funding_r`, `ledger_reconciled`) plus one
expectation-fidelity gap (`MAX_OPEN=5` vs an 11-concurrent research stream).

## Method (exact commands)

```
git log -1 ; git status --porcelain ; git diff 00b36f0..HEAD --name-status ; git show --stat HEAD
ls /etc/systemd/system | grep -i vol-fund ; systemctl list-units --all | grep -i vol-fund ; ls -d /home/ubuntu/vol-fund-paper
grep -nE "environ|openai|anthropic|requests\.|sqlite|psycopg|create_order|fetch_balance|apiKey|secret" tools/research_v4/vol_funding_*.py
systemd-analyze verify deploy/vizhi-vol-fund-paper.service
PYTHONPATH=tests /home/ubuntu/edge/.venv/bin/python -m pytest tests/test_vol_funding_engine.py \
  tests/test_c2_paper_engine.py tests/test_c2_variant_engine.py tests/test_paper_upgrades.py \
  tests/test_paper_funding.py tests/test_paper_risk.py tests/test_paper_execution_rules.py -q
/home/ubuntu/edge/.venv/bin/python tools/research_v4/vol_funding_parity.py \
  --evidence /home/ubuntu/edge-v19/research/external_tech/evidence/v19/vol_funding_gate_first.json \
  --json /tmp/v19_audit_parity.json
# plus (stdin heredocs, nothing written outside /tmp): socket-blocked suite rerun, real-data future-bar
# mutation, adversarial gate mutation, re-derivation of all 357 side/gate decisions, simulated live cycle,
# 1-minute entry-bar monitor simulation, reconcile/ledger probes, concurrency analysis of both streams.
```

## A. Scope / safety — **PASS**

1. `git diff 00b36f0..HEAD --name-status` = exactly 5 additions, 0 modified, 0 deleted
   (`deploy/vizhi-vol-fund-paper.service`, `docs/research_v4/V19_VOL_FUNDING_PAPER.md`,
   `tests/test_vol_funding_engine.py`, `tools/research_v4/vol_funding_paper_engine.py`,
   `tools/research_v4/vol_funding_parity.py`). `git show --stat HEAD` = 2 files / 2 lines (docstring
   `5 bp` → `0.5 bp`; numeric rule unchanged). No C2/paper/trading/staging/config file touched;
   `git status --porcelain` was empty before this file.
2. Not started: `ls /etc/systemd/system | grep -i vol-fund` empty; `systemctl list-units --all` shows no
   vol-fund unit; `/home/ubuntu/vol-fund-paper` absent. Deploy worktree `/home/ubuntu/edge-vol-funding` is at
   the same commit `6c62202` with a byte-identical engine (`diff` clean).
3. Exchange/safety surface: stdlib + `ccxt`/`numpy`/`pandas`/`DEFAULT_PAIRS`; ccxt calls only
   `load_markets`, `fetch_ohlcv` (:263, :279), `fetch_funding_rate_history` (:290), `fetch_ticker` (:300).
   No orders, `fetch_balance`, apiKey/secret, DB driver or HTTP/AI SDK. `VOL_PAPER_DIR` (:54) is the only
   environment read; thresholds are module constants. Writes go to `STATE_DIR` only (`state.json`,
   `health.json`, `events.jsonl`, `engine.lock`), tmp+`os.replace`+`fsync`+chmod 600 (:150-161),
   `fcntl.flock(LOCK_EX|LOCK_NB)` (:705). A simulated cycle created exactly those 4 files, 0 in cwd.
4. Hardening present and statically accepted (`systemd-analyze verify` exit 0, no vol-fund warnings):
   `NoNewPrivileges=`, `PrivateTmp=`, `ProtectSystem=full`, `ProtectHome=read-only`,
   `ReadWritePaths=/home/ubuntu/vol-fund-paper`, `UMask=0077`, `User/Group=ubuntu`.
5. Tests make no live calls: full suite rerun with `socket.socket.connect`/`create_connection`/`getaddrinfo`
   raising → **125 passed**, identical to the normal run.

## B. Frozen signal & causality — **PASS**

- `add_indicators` (:206-230): EMA200 `ewm(span=200, adjust=False)`; ATR = `rolling(14).mean()` of true range
  incl. `|h-prev_c|,|l-prev_c|`; rank `(vals[max(0,i-100):i] <= vals[i]).mean()` — window excludes the
  current bar (:226). `signal_at` (:233-252): `i>=206`, non-NaN inputs, `prev_rank < 0.70 <= rank`,
  `dist=1.5*atr` finite and `>0`, then `c>o and c>ema200` → LONG, `c<o and c<ema200` → SHORT. Threshold,
  ATR len, EMA span, 3R target and 20 bars are constants; nothing is env-overridable.
- Real-data causality (BTC 1h→4h; last 3 bars multiplied by up to 4x): `ema200`, `atr`, `atr_pct`,
  `atr_pct_rank` **max abs diff = 0.0** on all earlier bars and all 80 earlier `signal_at` results identical.
  (`test_indicators_are_causal` covers the synthetic case.)
- Independent re-derivation from cached public candles: for **357/357** trades the signal bar is
  `entry_ms - 4h` and `signal_at` returns the committed `side` (0 mismatches).
- Gate causality on real rows: replacing every post-entry settlement with +0.5 leaves the decision
  bit-identical; corrupting only the last pre-entry settled rate flips it (`1.439e-05 → -0.9` ⇒ reject).
  Covered by `test_last_settled_not_future`, `test_settlement_at_entry_timestamp_is_known`,
  `test_fails_closed_on_read_error_empty_or_no_prior`, `test_threshold_override_only_by_argument`.

## C. Funding correctness — **PASS (one shared-convention caveat, M3)**

1. Gate (:93-121): rows filtered `ts <= entry_ms`, sorted, last used; `carry = -side*rate`; pass iff
   `carry >= 0.00005`; fail closed on error/empty/no prior. SHORT receives positive rate, LONG receives
   negative rate (unit boundary tests 0.00005 / 0.000049 / 0.0002 / -0.00005 / -0.00001 / 0.0001 / 0).
   Independent check: last raw settlement `<= entry_ms` equals committed `funding_rate_entry` for 357/357.
2. Holding funding (:344-377): settlements in `(entry_ms, end]` (`ts <= funding_ms` skipped, :366), charged on
   **entry notional** (`rate*qty*entry*side`, :368), sign `-paid` ⇒ positive rate long pays / short receives
   (tested both sides); missing settlement sets `funding_missing` and never assumes zero; `_close` (:415-440)
   records `funding_complete=False` and does not add funding to cash twice; `_reconcile_closed_funding`
   (:388-411) recomputes `funding/net_pnl/r/cash` and clears the flag (second pass no-op: cash 999.70 twice).
   Exit stamp = bar close (`_bar_end_ms` = last ts + 4h; LTF exit = 1m ts + 60s).
3. Parity run (`/tmp/v19_audit_parity.json`, 88.8 s, exit 0): **expected_n 357, matched 357, missing 0,
   extra 0**; max abs errors `r 5e-9, funding_r 5e-9, fee_r 4.936e-9, entry 0.0, exit 4.293e-9`;
   `funding_coverage_20_pairs true` (2,196 rows/pair), `funding_gaps_in_holds 0`, `gate_rate_mismatches 0`,
   `timing_invariants_bad 0`, `cost_formula_bad 0`, `all_funding_complete true`, `ok true`.
   SHORT 329 / LONG 28; TP 71 / SL 153 / Time 133.
4. Gate-first is not the V18 post-hoc overlay: 327 keys shared, **30 gate-first-only**, **1 overlay-only**
   (AVAX 2026-07-29 00:00, whose slot is held in gate-first by 2026-07-27 16:00 → 2026-07-31 00:00), and the
   gate-first stream has 0 same-pair overlapping trades — slot release is genuinely causal.

## D. Execution, accounting, restart — **PASS (with findings below)**

1. Replay enters at the next 4h open (`replay_pair` :640-696) using the same decision/exit/cost functions as
   live; live enters at the public ticker within `ENTRY_GRACE_SECONDS=900` of the bar open (:766), else logs
   `missed`. Entry-bar monitoring uses only closed 1m bars opening at/after `entry_fill_ms`
   (`ltf_start` :555, `ltf_last_ms` :584, monitor :457-503) — the fill-minute bar is excluded, so pre-entry
   movement cannot exit (`test_ltf_pre_entry_movement_ignored_and_post_fill_stop_seen` asserts
   `calls[0][0] == fill_ms` and the post-fill stop at 50.0).
2. Simulated live cycle (LONG 100, stop 98, target 106): `qty 2.5`, `risk_dollars 5.00` (0.5 % of 1000),
   `notional 250` vs cap `equity*10*0.30 = 3000`, min notional 5. TP exit 106: `gross 15.000000`,
   `fee 0.360500 = (100+106)*0.0007*2.5`, funding `-0.05` (one settlement at `exit_ms`, +0.0002 on 250 entry
   notional, LONG pays), `net 14.589500`, `r 2.9179`; `cash-start == gross-fee+funding_cash` exact (<1e-9)
   and `r == gross_r - fee_r - funding_r` exact — no double counting. Gap/ambiguous bars (stop wins) and the
   20th-bar time exit are unit-tested. `MAX_RISK_FRAC 0.25` (:558) never binds (max stop/entry = 0.0841).
3. Tests: **125 passed in 8.55 s** (34 in `tests/test_vol_funding_engine.py`), substantive assertions:
   crossing vs already-above, direction vs EMA200, doji; gate boundary ±1e-6, per-side sign, future
   settlement ignored, at-entry settlement allowed, three fail-closed shapes, threshold only via argument;
   state `0o600` with no leftover `.tmp`; AST scan for order/credential symbols; fee/funding/R algebra;
   strictly-after-entry funding; gap ⇒ `funding_missing`; reconcile once; restart resumes at `last_bar_ms`
   and time-exits at bar 20; replay never creates `events.jsonl`.
4. Semantics: `filtered` events carry `reason/rate/carry/threshold/side/variant/atr_pct_rank`; `missed` covers
   window/max_open/no-price/min-notional; `open`/`close` written; `processed` (`pair:iso-bar`) plus per-pair
   `last_bar` prevent duplicates; health exposes status/strategy/variant/rule/equity/cash/open/closed/
   funding_unresolved/maxDD/cycles/error; `metrics()` excludes `funding_complete=false` from qualified stats.

## Findings

**CRITICAL — none.**

**H1 (expectation fidelity, HIGH).** `MAX_OPEN=5` (:64, :771) exists only in the live engine. The
preregistered stream is a per-pair replay (`/home/ubuntu/edge-v19/tools/v19_vol_funding.py`) with no portfolio
cap: the 357-trade stream reaches **11–12 concurrent positions** (tie-break dependent), **68/357 (19 %)** of
trades enter while at least five others are open, and a greedy 5-cap blocks **41/357 (11.5 %)**. The forward
book cannot reproduce the research trade count or equity path (the cap bites in PAIRS order, BTC first). Fix: declare that the forward book is judged on per-trade R expectancy/PF, not
trade count/equity vs the 357-trade replay, or preregister a capped portfolio replay.

**H2 (deployment, HIGH).** `deploy/vizhi-vol-fund-paper.service:27` `ReadWritePaths=/home/ubuntu/vol-fund-paper`
while that directory does not exist. With `ProtectSystem=full`/`ProtectHome=read-only` systemd 255 applies
those paths during NAMESPACE setup, before `ExecStart`, so the first start fails
(`Failed to set up mount namespacing: No such file or directory`); the engine's own `os.makedirs` runs too
late. Peer evidence: the C2 state dirs are mode 700 and predate their services (`/home/ubuntu/c2-paper` birth
2026-12-06, `vizhi-c2-paper` active since 2026-12-14). Not run-verified (service start prohibited).
Fix: `sudo install -d -m 700 -o ubuntu -g ubuntu /home/ubuntu/vol-fund-paper`.

**M1 (monitoring, MEDIUM).** `_process_entry_ltf` (:467-501): once the entry bar's last 1m bar is consumed,
`last + LTF_MS == until == entry_ms + TF_MS` passes the guard, the fetch at `since == until` is empty,
`fetch_entry_ltf` returns `no closed entry lower-timeframe bars`, and the function returns **before** setting
`entry_bar_done` (:499-500). Simulation with a faithful fake fetcher and 5-min cycles: `entry_bar_done False`,
**35 repeated errors over 3 h**, health `degraded` every cycle until exit, plus endless 1m re-fetches. No
accounting effect (4h processing continues from `last_bar_ms = entry_ms`). Fix: mark the entry bar done when
`until >= entry_ms + TF_MS` (or `since >= until`) before the error path; add a test for a position that
survives its entry bar.

**M2 (reporting, MEDIUM).** `metrics()['ledger_reconciled']` (:842) compares `cash-start` with closed trades
only while open positions already moved cash at settlement. Probe: open SHORT with `funding 0.4` accrued,
cash 1000.4, equity flat ⇒ `ledger_reconciled 0.4` instead of 0.0. Fix: include open positions' accrued
funding in the identity, or only evaluate when no position carries funding.

**M3 (canonicalization, MEDIUM, shared with research — do not change unilaterally).** The 8h-grid
canonicalization exists only in `_funding_gaps` (:340); the gate (:103) and charge/reconcile paths (:366,
:381) compare raw `ts`. Cached funding has real offsets (`0:23360, 1:6600, 2:3380, … 26:20`), so
(a) 99 settlements fall 1–30 ms after an `entry_ms` and **53/357 gate decisions would flip (accept → reject)**
under strict canonicalization; (b) **88 settlements canonicalize exactly onto `exit_ms`, are counted present
by the gap check and never charged** — `funding_complete` stays true, Σ|ΔR| = 0.284 over 357 trades
(net +0.135R if charged). The research tool uses the identical convention (`_last_settled`,
`_holding_has_all_settlements`), so parity holds and the bias is conservative. Fix: document the raw-ms
convention and 53/88 counts; canonicalize only inside a new preregistration.

**M4 (reporting, MEDIUM).** `_reconcile_closed_funding` (:388-411) updates `funding/net_pnl/r` but not
`funding_r`: probe funding 0 → -0.3 leaves `funding_r 0.0` (expected +0.06), breaking
`r == gross_r - fee_r - funding_r` for reconciled trades. Headline metrics use `net_pnl`/`r`, so results are
unaffected, but funding attribution — the point of the strategy — is wrong. Fix: recompute
`funding_r = -funding/risk_dollars` beside `r`.

**L1 (LOW).** While in a position `last_bar[pair]` is never advanced (:741 `continue`), so the first cycle
after the close can evaluate the exit bar as a new signal, whereas `replay_pair` resumes at `exit_idx + 1`
(:694). Causal, but not the parity-target rule.

**L2 (LOW).** A persistent 1m fetch failure leaves the entry-bar stop unmonitored (error logged, position
keeps running until the next 4h bar); no explicit alert/fail-closed threshold.

**L3 (LOW).** `state.json.tmp` is written with default permissions and chmod'ed after `os.replace`
(:150-161), relying on `UMask=0077`. `metrics()['return_pct']` (:835) uses `state['equity']` (includes
unresolved funding) while `net_pnl`/`qualified_net_pnl` exclude it.

**L4 (LOW docs).** `tools/research_v4/vol_funding_parity.py:1-14` still names the V18 overlay (`n=328`) as the
parity target instead of the 357-trade gate-first file — an operator can run the wrong evidence. The paper
doc also lacks the H1/H2/M3 disclosures.

## Not verified

- Live ticker entry, 1m entry-bar monitoring and funding-publication lag against the real exchange: no live
  run permitted (unit/simulated evidence only).
- Actual unit installation/start (prohibited): H2 is code + man-page + peer-dir inference, not a run.
- Research-side metrics/selection (`unseen_validation.json`, IMP-1..3) — outside implementation scope.
- Long-run growth of `events.jsonl` / `processed` ring buffer under months of operation.

## Conditions for ACCEPT (all four before `systemctl start`)

1. **H2** — create `/home/ubuntu/vol-fund-paper` (mode 700, ubuntu:ubuntu) and record `ls -ld`.
2. **M1** — fix the entry-bar completion path, or record in writing that `health.status` will read `degraded`
   with `no closed entry lower-timeframe bars` for the whole life of every position that survives its entry bar.
3. **M2 + M4** — fix `ledger_reconciled` and recompute `funding_r` on reconcile before the first reconcile
   event, or declare both as known limitations in the ops doc.
4. **H1 + M3 + L4** — add the concurrency caveat (research max 11–12 concurrent vs live 5; 68/357 entries at
   ≥5 open, greedy 41/357 blocked), the
   raw-ms funding convention (53 gate flips / 88 uncharged boundary settlements) and the corrected parity
   command to `docs/research_v4/V19_VOL_FUNDING_PAPER.md`; then record the isolated
   `VOL_PAPER_DIR=/tmp/vol-fund-sandbox --once` pre-start artifact that the doc already requires.

Code safety and the 357/357 trade-for-trade equivalence are proven, so ACCEPT covers the implementation. It
does **not** cover starting the unit before conditions 1–4 are recorded: until then, verdict for service
start is REJECT.
