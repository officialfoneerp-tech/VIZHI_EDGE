# Codex independent audit handoff

**Audited source commit `c5ac7a2a7c2a527f0431fa1158df5afa44f408ab`.** Repository `officialfoneerp-tech/VIZHI_EDGE`. The evidence branch is `audit/codex-independent-v1`, a direct child of the audited commit. All paths and line numbers below are relative to that source. Keep these IDs when comparing findings with GLM Flash. Recheck them on any candidate that incorporates the implementation changes.

**Release verdict: HOLD software deployment and live trading.** The register contains 3 critical, 30 high and 9 medium findings. The pinned suite passed 1,243 tests and 31 subtests. The independent regression suite has 40 failing cases across 37 findings. The other five findings use captured browser, dependency, benchmark or strategy evidence.

[Reproduction setup](audit_evidence/REPRODUCE.md) · [Full defect register](CODEX_DEFECT_REGISTER.md) · [Baseline log](audit_evidence/baseline-pinned.log) · [Regression evidence](audit_evidence/regression.log) · [Financial calculations](CODEX_FINANCIAL_AUDIT.md) · [Strategy validation](CODEX_STRATEGY_AUDIT.md) · [Test gaps](CODEX_TEST_GAP_REPORT.md) · [Release review](CODEX_INDEPENDENT_AUDIT.md)

## Critical defects

### F03 · Critical

- **Affected source** `core/supply_demand.py:1186–1209` · run_live.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F03`. Reconciliation assigns the last same-side execution price to every unit and estimates fees. For two $100-entry units exited one each at $95 and $105, with total fees $0.20, the engine posts Exit $105 and **+$9.795** instead of VWAP $100 and **−$0.20**. Orders, lifecycle timestamps and quantities are absent from its selection.
- **Impact** Wrong P&L sign can suppress daily-loss and streak holds and mislead account reporting.
- **Correction** Reconcile fills by immutable order, time, side, fill ID and quantity. Book actual fee events, including entry fees and currency conversion.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** The two fills reconcile to $100 VWAP and −$0.20 net, with each quantity and fee counted exactly once.

### F12 · Critical

- **Affected source** `main.py:630–639,721–735`, `core/supply_demand.py:1918–1922` · trading_loop, run_live.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F12`. Cross-strategy pair ownership is special-cased for Adaptive. An existing V2 position on the same account and pair does not prevent V1's synthetic order from being accepted.
- **Impact** On a one-way venue the second strategy can aggregate, reduce or flip the first strategy's exposure and duplicate stops.
- **Correction** Introduce account/venue/symbol ownership across all strategies, including PENDING rows, with transactional reservation.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** A different strategy cannot open on the owned symbol until the ownership and exposure reservation are released.

### F15 · Critical

- **Affected source** `core/supply_demand.py:1376–1402,2114–2124`, `database/db_handler.py:1164–1188` · run_live, run_live._settle_fresh_entry, DBHandler.promote_pending.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F15`. Exchange fill confirmation is followed by DB promotion before protection. A confirmed pending fill plus a failed promotion yields neither protection, flattening nor a SAFE signal in the offline simulation.
- **Impact** A position can remain naked during a DB outage, with exposure unrelated to its advertised stop.
- **Correction** Persist intent before placement and protect confirmed exchange exposure even while accounting recovery is pending. Hold fresh entries and reconcile the idempotent protection on recovery.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** A confirmed fill gets bounded-time protection or emergency reduction even when the DB cannot promote it. New entries remain held until resolved.

## Remaining findings

### F01 · High

- **Affected source** `database/db_handler.py:951–979` · DBHandler.close_trade.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F01`. `close_trade` overwrites an existing close and posts the P&L again. Close one $10-loss trade twice. User P&L remains −$10 and platform DailyStats reaches −$20.
- **Impact** Aggregate P&L and win/loss counts diverge after retries.
- **Correction** Make close a conditional transition and post once per settlement identity in the same transaction.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** A retry leaves one trade close and exactly one −$10 posting, with stable settlement identity and timestamp.

### F02 · High

- **Affected source** `database/db_handler.py:969–979` · DBHandler.close_trade.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F02`. DailyStats uses a read-modify-write. Synchronize two distinct closes just after their MariaDB aggregate SELECTs. Both trades commit at −$10 and the daily aggregate finishes at −$10.
- **Impact** Platform books understate concurrent losses by 50% in the fixture. With no existing row, competing inserts also require conflict handling.
- **Correction** Use a database-atomic upsert/increment backed by idempotent trade settlement.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** A barrier-synchronized MariaDB close of two distinct trades produces two committed rows and −$20 in each independent total.

### F04 · High

- **Affected source** `core/supply_demand.py:1184–1203` · run_live.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F04`. A fill-history timeout leaves a stop-price default in place. A verified-flat two-unit fixture posts **−$10.195** despite missing executions.
- **Impact** A temporary exchange error becomes a final financial record. The next healthy poll skips the closed trade.
- **Correction** Record a durable flat-but-unsettled state and retry exact fills. Exclude estimated P&L from finalized balances.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** An unavailable fill query leaves P&L unsettled. The next valid query posts actual fills once.

### F05 · High

- **Affected source** `core/supply_demand.py:1520,1575–1579,1598–1626`, `database/db_handler.py:1126–1133` · run_live, DBHandler.update_open_amount.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F05`. A confirmed shrink overwrites the only quantity. Reduce 2 units opened at $100 by one at $110, then close the rest at $95. Modeled expected P&L is **+$4.7975**, while the ledger posts **−$5.0975**. The accumulation path also discards the returned cumulative average `_e_avg`.
- **Impact** Realized legs and cost basis can disappear, changing P&L and original R.
- **Correction** Preserve initial cost basis and append size-changing executions. Derive remaining quantity, cumulative VWAP and realized P&L independently.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** The earlier reduction survives the final close. The fixture nets +$4.7975 and later partial entry fills preserve the cumulative acquisition cost.

### F06 · High

- **Affected source** `core/user_runtime.py:478–535,547–551`, `core/gateio_handler.py:414–420`, `main.py:572–576` · UserRuntime.peak_drawdown_limit_reached, UserRuntime.refresh_balances, GateioHandler.get_wallet_balance, trading_loop.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F06`. The live branch reads a realized wallet and ignores independently supplied $80 marked equity. At a $100 peak and 15% limit the fixture remains allowed with 20% open loss.
- **Impact** Live risk does not enforce the documented marked drawdown.
- **Correction** Use exchange account equity including open P&L and persist a cash-flow-adjusted marked high-water mark.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** The fixture holds new entries at 20% marked drawdown while existing positions continue to be managed.

### F07 · High

- **Affected source** `core/order_constraints.py:63–105,126–130` · _step_from_precision, market_rules_from_ccxt, apply_order_rules.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F07`. The numeric precision heuristic ignores CCXT precision mode. At native steps 1, 2 and 5, the Decimal floor oracle generates 177 requests and sees off-step values such as 1.1 for step 1.
- **Impact** Paper can approve order quantities the venue rejects.
- **Correction** Interpret precision by venue mode and validate the floored amount against the venue formatter.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** For all 177 candidates across three native steps, accepted amounts match the Decimal floor and venue precision mode.

### F08 · High

- **Affected source** `core/supply_demand.py:2534–2597` · manage_paper.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F08`. A later cycle loads the persisted break-even stop and reapplies it to previous bars. With a $100 entry, $95 stop and candle low $98/high $106, the first pass moves the stop and the unchanged second pass fabricates a close at $100.
- **Impact** Simulation depends on poll frequency and can remove winners or losers.
- **Correction** Persist the stop's effective timestamp and the last processed candle.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** Replaying the same closed bar does not close a position under a stop that only became effective after that bar.

### F09 · High

- **Affected source** `core/supply_demand.py:1203–1227` · run_live.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F09`. The close result is checked for notification only. Inject a failed close commit with known exchange fills. The row stays OPEN while the result still lists it as reconciled and cancellation proceeds.
- **Impact** Operators and risk code see contradictory state. Cleanup may progress without a durable record of what remains.
- **Correction** Keep settlement and confirmed-flat cleanup in separately retryable states and report success only after durable commit.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** A failed DB write cannot report reconciled success. A retry can resume settlement and account for residual order cleanup.

### F10 · Medium

- **Affected source** `core/user_runtime.py:211–220,268–277` · UserRuntime._account_orphans.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F10`. Known order IDs omit the storage field for a pending break-even replacement. Restart with a persisted replacement ID and the matching synthetic open algo order. It is declared an orphan.
- **Impact** False SAFE latch and unnecessary operator intervention at a normal recovery point.
- **Correction** Reconcile all IDs in the protection state machine, including pending replacements.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** The persisted replacement order is recognized as owned, with restart management continuing and no false orphan latch.

### F11 · High

- **Affected source** `core/supply_demand.py:1051–1083,1122–1126`, `database/db_handler.py:1493–1503` · run_live.bracket, DBHandler.update_stop_loss.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F11`. The bracket path treats the exchange ID write as successful even when the DB update failed. Reject the stop-ID UPDATE and return a verified live stop from the fake venue. Result lists a bracket while the stored ID is NULL.
- **Impact** On restart the bot may recreate protection, leave duplicate orders or latch SAFE.
- **Correction** Persist scheduled/placed/verified steps and reconcile deterministic client IDs before replacement.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** An ID write fault cannot return durable protection success. Restart resolves the original order identity before placing another.

### F13 · High

- **Affected source** `core/supply_demand.py:1188–1203,2601–2604`, `core/gateio_handler.py:414–420`, `database/models.py:66–127` · run_live, manage_paper, GateioHandler.get_wallet_balance, Trade.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F13`. The P&L path books price and an estimated fee only. A synthetic flat-price exit with fees $0.20 and signed funding debit $3.00 records **−$0.20**, while the independent wallet ledger expects **−$3.20**.
- **Impact** Runtime strategy P&L, daily losses and streaks omit funding. A wallet already includes settled funding, so summing it into wallet a second time would also be incorrect.
- **Correction** Import signed exchange balance events once with immutable IDs and reconcile attribution separately from wallet equity.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** The fixture reports −$3.20 net and counts signed funding movements exactly once in the trade ledger and wallet reconciliation.

### F14 · High

- **Affected source** `database/db_handler.py:138–160`, `main.py:812–823` · DBHandler.paper_momentum_equity, trading_loop.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F14`. Paper equity queries catch every exception and return the starting stake. After booking −$10, inject a transient SQL read error and the sizing input reverts from $90 to $100.
- **Impact** A partial read outage can allow paper entries using an overstated stake and corrupt forward evidence.
- **Correction** Return an explicit unavailable result and hold sizing until the equity read is valid.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** A failed sizing-equity read yields an explicit hold, without silently substituting the starting balance.

### F16 · Medium

- **Affected source** `dashboard/accounts.py:621–648` · decide_payment, grant_paid.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F16`. Billing commits confirmation before granting the plan. Inject a plan-grant failure, then retry legitimate confirmation after grant service recovers. The row is already confirmed and the retry is refused.
- **Impact** A customer can pay and receive no entitlement without manual repair.
- **Correction** Make confirmation and grant atomic or use a durable, idempotently retryable provisioning step.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** Retrying after a grant outage produces exactly one entitlement and a matching confirmed payment.

### F17 · High

- **Affected source** `core/supply_demand.py:2880–2898,2950–2978`, `core/order_constraints.py:112–137`, `core/gateio_handler.py:122–130` · run_paper, apply_order_rules, GateioRules.format_amount and min_amount.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F17`. Paper sizes in base units, sends that quantity into contract-unit minima and then computes USD notional as if the returned amount were base again. Four valid native contracts representing 0.4 base are rejected against a two-contract minimum.
- **Impact** Gate forward acceptance and sizing differ from live independently of the precision bug F07.
- **Correction** Normalize execution rules to base units once or convert at the validator boundary in both directions.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** The executable 0.4-base order is checked as four contracts against the two-contract floor and recorded in base with correct notional.

### F18 · High

- **Affected source** `core/supply_demand.py:2430–2469,2503–2508,2545–2551`, `database/db_handler.py:1176–1180` · _settle_paper_entries, manage_paper, DBHandler.promote_pending.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F18`. A recovered paper fill is stamped at processing time. Supply a historical fill candle plus a later stop candle after a simulated outage. The parse promotes the order but skips all previously closed candles and leaves it OPEN.
- **Impact** An outage or restart can miss stops and overstate paper results. Trading timestamps also diverge from venue time.
- **Correction** Store the effective fill timestamp separately from discovery time and replay post-fill candles in chronological order.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** On restart, a historical fill is followed by chronological evaluation of the later stop bar. The persisted exit is $95.

### F19 · Medium

- **Affected source** `database/db_handler.py:1003–1039` · DBHandler.strategy_trades.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F19`. Strategy track computes R from the mutable stop. A two-unit position from $100 with original stop $95 has $10 initial risk. After moving stop to $100 and closing with +$10, the track omits R.
- **Impact** Break-even and trailed trades are missing or mis-scaled in strategy-level performance evidence.
- **Correction** Use immutable initial risk with legacy migration and a shared R calculator.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** The Lab records +1R using $10 original risk after the stop moves to entry.

### F20 · High

- **Affected source** `core/user_runtime.py:581–625`, `main.py:538–554,666–679` · RuntimeRegistry.sync, trading_loop.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_F20`. When the roster query fails, retained runtimes clear Pro flags but keep their prior entry permission. A timeout injected into the registry preserves management and also leaves `can_enter=True`.
- **Impact** A live-eligible non-Pro strategy can retain cached entry permission while entitlement or account state is unavailable.
- **Correction** Reset entry permission on each failed eligibility refresh and retain only management authority.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** Roster failure removes entry permission from cached runtimes and preserves management authority.

### R01 · High

- **Affected source** `tools/strategy_matrix.py:153–187`, `tools/strategy_replay.py:274–306` · replay_pair, simulate_pair.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_R01`. Replay reads the closed signal candle but stamps the position at that bar's open. A decision available at 11:00 appears at 10:00. Entry uses the already observed signal price or close.
- **Impact** Portfolio capacity, marks, funding windows and traded prices can precede the information that triggered them.
- **Correction** Record signal availability, order simulation and execution as distinct timestamps. For next-open research, execute at the first tradable subsequent open.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** Entry timestamps never precede signal availability and next-open fills use the eligible next opening print.

### R02 · High

- **Affected source** `tools/strategy_matrix.py:105–122`, `tools/strategy_replay.py:221–240` · replay_pair, simulate_pair.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_R02`. Both replay loops fill a crossed stop at the stop even when the candle opens beyond it. Entry 100, stop 99, next open 80 yields 99 in both engines.
- **Impact** Zero-fee loss changes from −20R to −1R in the fixture.
- **Correction** Apply known opening events before intrabar ambiguity rules.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** Both replays price the stop gap at $80 and retain stop-first behavior only for genuinely ambiguous intrabar sequences.

### R03 · High

- **Affected source** `tools/strategy_matrix.py:160–165`, `tools/adaptive_root_cause.py:55–59` · replay_pair, adaptive_root_cause data replay loop.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_R03`. Leader LTF context uses row number instead of decision time. A shifted leader series supplies a row 48 hours after the decision.
- **Impact** Adaptive can use future BTC context when pair and leader histories are offset. Affected stored trade rows require source-data replay before their historical degree of leakage can be judged.
- **Correction** Join both leader timeframes by closed timestamp and require freshness.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** Every leader feature used by the signal has closed by the decision time. Offset-series checks confirm freshness and alignment.

### R04 · High

- **Affected source** `tools/strategy_replay.py:120–126,157–171` · load_funding, funding_cost_r.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_R04`. Cached rows are accepted with repeated timestamps and summed by the funding calculator. One 0.1% event on $100 with $5 risk should cost 0.02R. A duplicate produces 0.04R.
- **Impact** Double debit or credit contaminates cost and derived PF.
- **Correction** Canonicalize by venue/instrument/settlement and reject conflicting duplicates before summing.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** A duplicate rate record yields one 0.02R debit or an invalid-series error. Conflicting repeated records fail closed.

### R05 · Medium

- **Affected source** `tools/gold_oil_lab.py:98–113` · gold_oil_lab.simulate.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_R05`. A later intrabar stop is tested before a target already crossed at the opening print. Long entry 100, target 110, stop 97, next open 115 and later low 96 are reported as a stop at 97.
- **Impact** A known event sequence is turned into a false loss.
- **Correction** Evaluate at-open conditions before same-bar ambiguous conditions.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** The known $115 target gap executes before any later intrabar stop.

### R06 · High

- **Affected source** `tools/portfolio_sim.py:266–280,298–315` · simulate, simulate.observe.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_R06`. Midnight exits settle before the simulator initializes the day baseline. A $10 midnight loss on $100 does not trip a 5% daily limit and a new entry is accepted.
- **Impact** Session-boundary trades can bypass a modeled protective hold.
- **Correction** Freeze start-of-day equity before that day's postings, and define UTC attribution explicitly.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** The midnight $10 loss is assigned to the correct UTC day and blocks the subsequent entry under the 5% cap.

### R07 · High

- **Affected source** `tools/momentum_lab.py:358–386` · audit_funding.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_R07`. Funding validation checks median and maximum gaps, and accepts duplicate event times. Eight regularly spaced rows plus a duplicate incorrectly pass completeness.
- **Impact** Invalid input can receive the research claim of complete funding.
- **Correction** Validate unique IDs, venue-specific cadence, edges and actual effective coverage.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** The coverage audit detects repeated settlement identities and documents or rejects each missing interval.

### R08 · Medium

- **Affected source** `tools/adaptive_walkforward.py:58–76,172–183` · _fold_trades, main.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_R08`. The CLI-supplied warmup changes the slice, but the replay is invoked with its default 250. A 100-bar request is reported and the probe observes 250.
- **Impact** First eligibility and analyzed sample differ from the recorded experiment.
- **Correction** Pass warmup explicitly and record actual effective warmup and coverage.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** A 100-bar request reaches replay and reported warmup and eligible evaluation bars match actual behavior.

### R09 · High

- **Affected source** `core/gold_oil.py:365–390`, `tools/gold_oil_lab.py:98–105` · gold_oil.manage_paper, gold_oil_lab.simulate.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_R09`. Gold/Oil paper closes at the stop through an opening gap. For entry 100/stop 97/open 80, paper posts exit 97 and the lab's opening stop rule would use 80.
- **Impact** Paper can understate large losses in the product marketed as a validated breakout track.
- **Correction** Share the chronological fill policy across research and paper.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** Paper and the lab both use the $80 observation when a stop is already crossed at the open.

### R10 · Medium

- **Affected source** `core/gold_oil.py:76–97,268–277` · GoldOil.candles, gold_oil.run_paper.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_R10`. Failed fetches serve expired cached bars without an age limit. A forced cache expiry followed by unavailable feed returns an old frame.
- **Impact** Fresh users and restarted processes can evaluate obsolete signals. Old bars are insufficient for current position management.
- **Correction** Apply a close-aware freshness bound and publish the feed hold when breached.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** Expired cache data cannot generate new decisions after a failed refresh. Feed age and entry hold are observable.

### R11 · High

- **Affected source** `tools/holdout_eval.py:32–49` · holdout_eval.main.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_R11`. The holdout start is inferred from report generation time and row count. Membership only tests the upper bound. A trade 1h before the announced start turns a +2R holdout into +102R.
- **Impact** Claimed holdout quality and isolation can be overstated by including trades outside the announced sample.
- **Correction** Use immutable data boundaries, explicit half-open membership and a predefined rule for exits crossing the window.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** Only trades in the immutable half-open holdout window count. The fixture yields one qualifying trade and +2R.

### R12 · High

- **Affected source** `tools/gold_oil_lab.py:77–129,154–157,232–249`, `docs/recovery/GOLD_OIL_EXTENDED_VALIDATION.md:27–57`, `docs/recovery/STRATEGY_MASTER_PLAN_V3.md:62–69` · gold_oil_lab.simulate, _doubled, main and published promotion criteria.
- **Reproduce** Run `.venv/bin/python audit_evidence/research_readback.py`. The appendix states the doubled-cost gate passed, yet the two Binance perp PFs are **1.4817** and **1.4794** against the 1.5 gate. The first Binance CL trade-count half is −0.7533R. Doubled cost covers fees only.
- **Impact** The positive sample is promising, but the stated completion implies stronger acceptance evidence than the committed data shows.
- **Correction** Label positive expectancy separately from the PF/half gates. Require all-in costs and frozen chronological partitions. [Independent readback](audit_evidence/research-readback.json), `gold_oil` rows.
- **Regression evidence** Inspect the gold_oil rows for Binance XAU/CL doubled-fee PF and CL first half.
- **Acceptance** Publication uses the declared gates, correctly reports both doubled-fee PF misses and the negative CL half, and identifies missing funding.

### V01 · High

- **Affected source** `tools/load_test.py:78–87,132–159` · write_probe, main.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_V01`. The write probe ignores the close result. Return a successful insert and a failed close and the probe reports latency without an error.
- **Impact** “Zero failed writes” in a historical invocation was inferred from an incomplete signal.
- **Correction** Assert each persisted outcome and independently count and reconcile rows.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** A failed close is counted as a failed write and separately detectable in persistent row counts.

### V02 · Medium

- **Affected source** `tools/restore_db.py:72–107` · _count, restore.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_V02`. Post-import count failure is returned as `None` while restore logs success. Simulate a successful import and a failed verification SELECT.
- **Impact** An operational recovery can be declared complete before the target is verified.
- **Correction** Fail verification on missing counts and compare a trusted multi-table manifest.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** A missing post-import count fails verification. A successful drill checks counts and content digests for the target tables.

### V03 · High

- **Affected source** `main.py:857–858,879–928` · trading_loop.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_V03`. The loop continues for Supply & Demand before per-account risk telemetry runs, then writes the platform heartbeat. Simulate complete cycles for an enabled default strategy and inspect the DB. Heartbeat advances, `entry_risk` remains absent.
- **Impact** Dashboard may indefinitely lack the active account's risk state while the platform appears healthy.
- **Correction** Publish a scoped outcome through a common per-account completion path.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** A completed default-strategy cycle publishes per-account risk even when new entries are held.

### V04 · High

- **Affected source** `core/strategy_lifecycle.py:36–41,166–183,208–227`, `main.py:192–215,691–705` · SOURCE_FILES, live_entries_allowed, code_fingerprint, config_fingerprint, trading_loop.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_V04`. Lifecycle fingerprints omit shared runtime, execution and order-risk dependencies. The defensive manifest invariant confirms the shared order constraints are outside V1's digest. The config digest reads disk while models use the startup config.
- **Impact** A code approval can survive implementation changes material to risk. The check can describe a disk config distinct from the config held by the running engine.
- **Correction** Bind approval to an immutable engine artifact and the active effective configuration and risk profile.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** Changes to effective runtime execution, shared risk, or engine-held config invalidate the previously approved fingerprint.

### V05 · High

- **Affected source** `database/models.py:129–132`, `database/db_handler.py:73–134,857–882`, `core/strategy_lifecycle.py:307–347` · BotState, DBHandler._migrate, DBHandler.compare_and_set_meta, _persist_transition.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_V05`. The complete lifecycle registry and history are stored in a 255-character column. A valid admin suspension on fresh local MariaDB fails with error 1406 on every attempt and surfaces as a concurrency conflict.
- **Impact** Operators cannot reliably persist lifecycle control on the supported dialect.
- **Correction** Introduce a real migration to a versioned durable schema and propagate storage failures distinctly from CAS conflicts.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** A legitimate suspension persists and reads back across MariaDB restart. Storage errors have a distinct failure classification.

### V06 · High

- **Affected source** `database/models.py:129–132`, `database/db_handler.py:839–848`, `main.py:883–921` · BotState, DBHandler.set_meta, trading_loop.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh regression -k test_V06`. The real per-account risk JSON shape also exceeds the same column. Persist a regular risk snapshot on MariaDB and read it back. The write is rejected while the method returns normally.
- **Impact** Healthy runner, missing/stale risk data, repeated operational ambiguity. Independent of the V1 control-flow skip.
- **Correction** Migrate storage, validate publishing and gate UI display on freshness and completeness.
- **Regression evidence** The corresponding case asserts the acceptance behavior and fails on the audited source.
- **Acceptance** A complete risk snapshot is stored, read back and reported fresh through the shipped MariaDB path.

### V07 · Medium

- **Affected source** `dashboard/templates/mybot.html:394–411`, `core/runtime_status.py:95–112` · My Bot run-state renderer, runtime_status.describe.
- **Reproduce** Run [UI reproduction commands](audit_evidence/REPRODUCE.md#financial-strategy-and-infrastructure-evidence). One view uses configured `bot_enabled` for a running label while the runtime surface uses heartbeat. In the browser's offline fixture, “Bot is running” appears alongside “Unverified” and “Not Entering.”
- **Impact** A user can mistake a configured enable flag for engine health.
- **Correction** Name enabled and runtime status explicitly, drive the running label from canonical state, and assert semantic agreement in Playwright. [Desktop My Bot screenshot](audit_evidence/ui/desktop-mybot.png).
- **Regression evidence** Inspect the desktop My Bot screenshot from the seeded offline browser run.
- **Acceptance** The dashboard never labels the bot as running when canonical runtime status is stale or unverified.

### V08 · High

- **Affected source** `requirements.txt:1,14`, `deploy/install.sh:48–49`, `deploy/update.sh:45` · requirements pins and install/update pip invocations.
- **Reproduce** Run `.venv/bin/python -m pip install --dry-run --ignore-installed -r requirements.txt` and `.venv/bin/python -m pip check`. Clean pip resolution for declared pins fails. The acquired ccxt 4.5.68 metadata requires cryptography 49.0.0 while the application pins 51.0.1. `pip check` also flags installed charset-normalizer and pycparser constraints.
- **Impact** A green copied environment cannot be recreated by the documented install in this audit's package environment.
- **Correction** Produce a resolvable, hash-locked dependency set and gate a clean install and test. [Resolver output](audit_evidence/resolve.log), [installed dependency consistency](audit_evidence/pip-check.log).
- **Regression evidence** Read the ccxt and cryptography conflict in the resolver result.
- **Acceptance** A new isolated environment installs the reproducible runtime lock successfully and passes pip check.

### V09 · High

- **Affected source** `requirements.txt:1–15`, `docs/recovery/PRODUCTION_LAYER_AUDIT.md:17,30` · requirements pins, full runtime dependency verification.
- **Reproduce** Run [Direct and installed OSV commands](audit_evidence/REPRODUCE.md#dependency-and-package-checks). The direct-pin OSV scan is zero, while the scanned executable environment returns 51 records, 26 distinct advisory IDs across five dependency names.
- **Impact** The direct-pin clean result cannot certify the full executable dependency tree. Exposure depends on the final image and call paths.
- **Correction** Scan the resolved runtime SBOM and record reachable findings and dispositions. [Direct pins scan](audit_evidence/pip-audit-osv.json), [installed scan](audit_evidence/pip-audit-installed-osv.json).
- **Regression evidence** Compare scans across pinned direct requirements and the installed environment.
- **Acceptance** The resolved runnable dependency set is scanned and every applicable advisory has a verified remediation or disposition.

### V10 · Medium

- **Affected source** `tools/load_test.py:59–75,119–128`, `main.py:512–523`, `docs/recovery/LOAD_TEST_REPORT.md:20–32` · one_cycle, load_test.main, trading_loop.
- **Reproduce** Run `bash audit_evidence/run_reproduction.sh load-restore`. The benchmark parallelizes account scans and omits private exchange activity. Production iterates accounts serially. An independent 250-account/20-pair synthetic run took **60.18 s** scan wall and **12.71 s** p95 before the separate write phase.
- **Impact** A 250-account production ceiling is unsupported by the harness or the repeat measurement.
- **Correction** Measure the real loop under representative balances, positions, resting orders, API timing and retries. Publish bounds with workload and host details. [Load evidence](audit_evidence/load-250-synthetic.json).
- **Regression evidence** Compare the harness worker pool to the production account loop and verify the reported row counts. Timing is host-dependent.
- **Acceptance** A measured end-to-end account cycle includes private I/O and reconciliation, verifies persisted outcomes and supports its stated ceiling.

## Integration acceptance

Re-run the baseline and the relevant corrected regression cases on the integration candidate with both real MariaDB and the offline venue fixtures. Require a clean runtime install and dependency scan, durable hold and suspension state, and exact repeatable settlement before reconsidering the software hold. Complete the scoped authenticated testnet and strategy validation gates before any change to live eligibility. Reconcile overlapping findings with GLM's work using source commit, invariant and test outcome.
