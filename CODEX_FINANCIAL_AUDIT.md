# VIZHI EDGE financial and execution audit

Source `c5ac7a2a7c2a527f0431fa1158df5afa44f408ab`. The balances below are independently computed USDT fixtures. No production exports, private exchange requests or real fills were used. See the [defect register](CODEX_DEFECT_REGISTER.md) for the complete set of findings and [observed regression output](audit_evidence/regression.log) for reproducible evidence.

## Settlement truth and independent arithmetic

For a fully closed linear position, gross P&L is the sum of signed execution cashflows for matched units. Net P&L is gross minus commissions plus signed funding. The risk unit is the original stop distance multiplied by the initial filled quantity. Wallet reconciliation takes separately posted transfers into account. A successful position-quantity query only establishes what remains open. Exact execution attribution requires the fills and cashflow events.

| Fixture | Independent expected amount | Pinned code observed | ID |
|---|---:|---:|---|
| Repeated $10 loss on the same trade identity | Platform daily −$10 | Platform −$20, user −$10 | F01 |
| Two distinct concurrent $10 losses | Platform and user daily −$20 | Platform −$10, user −$20 | F02 |
| Buy 2 at $100. Sell 1 at $95 and 1 at $105. $0.20 total commission | $100 exit VWAP and −$0.20 net | $105 exit and +$9.795 net | F03 |
| Flat exchange position, unavailable fills | Unsettled state with no realized booking | Closed at assumed $95 and −$10.195 | F04 |
| Buy 2 at $100, reduce one at $110, sell remaining one at $95 | +$5.00 gross. Estimated fees $0.2025 under the shipped 0.05% rule. **+$4.7975** net | **−$5.0975** on the last unit only | F05 |
| Flat-price close of two units, $0.20 fees and $3.00 funding debit | **−$3.20** | **−$0.20** | F13 |
| $100 wallet and $80 marked equity at a 15% drawdown threshold | 20% drawdown and entry hold | Entry hold false | F06 |
| Gold/Oil long from $100, stop $97, next opening print $80, one unit | −$20.09 including estimated fees | −$3.0985 at the $97 stop | R09 |

MariaDB reproduced the aggregate race using a barrier after both transactions read the seeded aggregate. The two trade rows committed successfully. Grouping the actual trade states is an independent control for the aggregate. The race is caused by application-level read/modify/write even though each individual close and aggregate update share a transaction.

The Lab track also computes R using the mutable stop. With $10 of original risk, a +$10 close after moving the stop to entry should report +1R. The track returns a null R (F19).

Live reconciliation does not identify the matching closing orders, position lifecycle, quantity, commission asset or funding. The declared live-fee documentation in `database/models.py:124–127` says actual venue fees are stored when available. The exercised close code estimates fees even when simulated venue rows include them. The same fallback can invert an account's loss streak and daily-loss guard. Close time is written as reconciliation time, so a delayed overnight reconciliation can attribute a close to a different UTC reporting day.

## Capital protection and recovery

- **F12 and F15 are live blockers.** A V2-owned account/pair remains tradable to the V1 entry path in the offline venue simulation. With a one-way netted account, strategy-level views do not create separate legal positions. A different fault injection confirmed a filled entry is left unprotected when writing its OPEN state fails. A conditional SAFE latch alone should hold new entries while the real exposure is separately protected or flattened.
- **F09–F11 expose recovery gaps across DB and venue.** Failed persistence can produce affirmative reconciliation or bracket status. A persisted in-flight break-even order is classified as an orphan by account reconciliation. The engine needs durable and independently replayable states for protection and settlement.
- **The account-wide total stop risk claim is stronger than the live boundary.** Code converts the configured percentage to a slot limit in `core/supply_demand.py:832–842,904–908` and computes busy symbols within the strategy. The shared margin budget is useful, but existing stops and remaining quantities across strategies need a common risk reservation. The cross-strategy same-symbol case is proven by F12. The exact portfolio overflow under a specific production roster was outside the isolated fixtures.
- **Paper and live have different execution contracts.** F07 and F17 are distinct defects in native tick interpretation and base/contract units. The forward runner passes venue rules, while the dashboard's normal paper entry path at `main.py:822–843` omits the optional rules argument. The live and paper branches share a liquidation helper but do not always use the same caller settings, exchange tiers, or event order. F08 and F18 show that poll cadence and restart timing can change the paper result even with identical candle history.
- **Paper risk can differ from the displayed product limits.** The forward runner builds its own per-profile brakes from realized equity. The normal application paper branch passes equity to a drawdown guard but does not pass it to the earlier daily-loss call. The runtime's paper daily-loss guard returns false when that argument is absent. Without a marked equity journal, neither forward nor live demonstrates a persisted high-water mark across intraday open gains and losses. Source `main.py:556–561,812–843`, `core/user_runtime.py:369–407`, `tools/paper_forward.py:172–195`.

## Funding and duplicate accounting

The replay baseline models a payment as entry notional times the historical rate, rather than contemporaneous settlement mark times eligible quantity. It does not retain a settlement ID per booked event. Tests R04 and R07 show duplicates can pass coverage and affect R. R01 shows that a signal-bar open label shifts the holding window. Rates, duplicates, effective timestamps and paid/received amounts need independent provenance. Gate's published classic wallet total already includes settled funding, so importing a funding event should explain a wallet movement and update attributed P&L exactly once. [Gate futures account wallet and history](https://www.gate.com/docs/developers/apiv4/en/futures/)

A corrected reconciliation should maintain immutable execution, fee, funding and transfer events with a venue/account/type/identifier uniqueness key. For each account and UTC day, reconcile opening wallet plus matched net events and transfers to ending wallet, then reconcile marked equity separately using exchange unrealized P&L. Unattributed movements remain visible until explained. Use exact stored precision for financial postings, and record currency, effective time, discovery time and source provenance.

## Positive controls and evidence boundary

The shipped MariaDB integration covered user, trade, report and signal round trips. Across 250 synthetic paper writes, an independent query found 250 CLOSED probe rows. The local backup and restore produced identical counts and digests across 11 populated/schema tables. These controls demonstrate ordinary persistence. The concurrent, retry and fault results show exactly where that success stops. [Restore manifest](audit_evidence/restore-manifest.json)

**Financial signoff withheld.** Realized trade P&L, daily ledger equality, exposure ownership, restart protection and funding settlement each require correction and a passing invariant on the intended database and venue contracts. A real-money readiness verdict requires additional sanitized wallet/fill exports and credentialed testnet evidence from a separately authorized environment.
