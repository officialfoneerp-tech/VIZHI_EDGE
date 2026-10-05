# Gate.io testnet validation checklist

Status: **not done**. Gate.io LIVE stays OFF (`LIVE_ENABLED_EXCHANGES` unset, no
`live_enabled_exchanges` in config) until every check below passes with
authenticated requests against Gate.io itself.

What exists today is verified only against a simulator (`tests/gate_sim.py`)
plus unauthenticated reads of the real API. This checklist is the missing part.

## What is needed

| Need | Detail |
|---|---|
| Gate.io **futures testnet** API key | APIv4 key created in Gate.io's testnet (futures testnet / "TestNet" trading), **not** a mainnet key. Mainnet keys do not work on the testnet host. |
| Key permissions | Perpetual Futures (USDT): **Read + Trade**. No withdrawal. If IP-restricted, allow the machine the script runs from. |
| Testnet funds | At least 20 testnet USDT in the testnet USDT perpetual futures account (free testnet funds). |
| Account settings | Classic futures account, **one-way (single)** position mode, no open position or order on the test pair (default `BTC/USDT`). |
| How to hand it over | Environment variables only: `GATEIO_TESTNET_API_KEY`, `GATEIO_TESTNET_API_SECRET`. Never in chat, never in `config.yaml`, never in `.env` of the production tree. |
| Host | `https://api-testnet.gateapi.io/api/v4` (verified reachable; ccxt 4.2.82's built-in testnet host `fx-api-testnet.gateio.ws` is retired and answers 502 - the adapter replaces it). |

## How to run

```
set GATEIO_TESTNET_API_KEY=...        (PowerShell: $env:GATEIO_TESTNET_API_KEY = '...')
set GATEIO_TESTNET_API_SECRET=...
.venv\Scripts\python tools\gateio_testnet_validate.py --pair BTC/USDT
```

The script refuses any request that is not addressed to the testnet host, uses
two contracts of testnet money, and cancels / closes everything it created.
Run it twice: once with the local ccxt (4.2.82) and once with production's
(4.5.68). Both must pass.

## Checks

Result column: fill in PASS / FAIL / INCONCLUSIVE from the script output.

| # | Area | Check | Pass criterion | Result |
|---|---|---|---|---|
| 1.1 | Authentication | Key authenticates on `GET /futures/usdt/accounts` | wallet returned, no error | |
| 1.2 | Authentication | Trade-scope probe: cancel of a non-existent order | answered `ORDER_NOT_FOUND` (confirmed) | |
| 2.1 | Futures account | Raw reply has `total`, `available`, `position_margin`, `order_margin` | all four present; note `margin_mode` and `in_dual_mode` values | |
| 2.2 | Futures account | Margin snapshot | `{wallet, available, position_margin, order_margin}` | |
| 2.3 | Futures account | Funds | wallet >= 20 USDT | |
| 3.1 | USDT perpetual market | Pair resolves to linear USDT-settled swap | `BTC/USDT:USDT` / `BTC_USDT` | |
| 3.2 | USDT perpetual market | Contract size, tick, minimum | present and > 0 | |
| 3.3 | USDT perpetual market | Pair is clean before the run | no position, no order | |
| 4.1 | Isolated one-way mode | Account in single mode | `in_dual_mode` false | |
| 4.2 | Leverage | `setup_futures_symbol()` | returns True (reply confirmed isolated 10x) | |
| 4.3 | Leverage | Position read-back | leverage 10, `cross_leverage_limit` 0, mode `single` | |
| 5.1 | Limit entry | Resting limit accepted | id returned | |
| 5.2 | Limit entry | Amount in base units | contracts x contract size | |
| 5.3 | Limit entry | State | `('open', 0.0, None)` | |
| 5.4 | Limit entry | Listed per pair | buy / limit / not reduce-only / base amount | |
| 5.5 | Limit entry | Listed account-wide (no contract given) | present | |
| 6.1 | Cancellation | Cancel resting entry | True | |
| 6.2 | Cancellation | Cancelled, nothing filled | reads `gone` | |
| 6.3 | Cancellation | Cancel again | False, no exception | |
| 6.4 | Cancellation | Unknown order id | reads `gone` (`ORDER_NOT_FOUND`) | |
| 7.1 | Fill detection | Marketable limit accepted | id returned | |
| 7.2 | Fill detection | State | `closed`, filled = size, average price > 0 | |
| 7.3 | Fill detection | Position | LONG, base size = filled | |
| 8.1 | Partial fill | Order larger than top of book | `('open', filled > 0)` | |
| 8.2 | Partial fill | Cancel remainder | True | |
| 8.3 | Partial fill | After cancel | `('closed', filled)` - fill kept | |
| 9.1 | Stop-loss | Accepted | `trg-<id>` | |
| 9.2 | Stop-loss | Read-back | `open`, reduce-only true | |
| 9.3 | Stop-loss | Raw order | negative size, price 0, rule 2 | |
| 9.4 | Stop-loss | Expiry | `expiration` 0 (does not expire) | |
| 10.1 | Take-profit | Accepted | `trg-<id>` | |
| 10.2 | Take-profit | Read-back | `open`, reduce-only true | |
| 10.3 | Take-profit | Raw order | negative size, rule 1 | |
| 10.4 | Take-profit | Account trigger listing | both ids present | |
| 10.5 | Take-profit | Regular listing | trigger ids absent | |
| 10.6 | Take-profit | Unknown trigger id | reads `gone` (`AUTO_ORDER_NOT_FOUND`) | |
| 10.7 | Stop-loss | Stop on the wrong side of the market | refused (None) | |
| 11.1 | Cancellation | Cancel a trigger order | True | |
| 11.2 | Cancellation | Cancelled trigger | reads `stale` (or `gone`) | |
| 12.1 | Reduce-only close | Market close accepted | truthy | |
| 12.2 | Reduce-only close | Position flat | 0 | |
| 12.3 | Reduce-only close | Closing fill readable | last trade is a sell with a price | |
| 12.4 | Reduce-only close | Close with NO position | no short position appears | |
| 13.1 | Position reconciliation | Leftover stop after close | still `open` (engine must cancel it) | |
| 13.2 | Position reconciliation | Cleanup of the leftover stop | True | |
| 13.3 | Position reconciliation | Pair clean at the end | no position / order / trigger | |

## Manual checks the script cannot force

| # | Check | How |
|---|---|---|
| M1 | A stop-loss that actually FIRES closes the position and reads `closed` (`finish_as: succeeded`) | Open a small testnet long, place the stop just under the market, wait for it to trigger; then run one engine cycle and confirm the row closes and the target is cancelled. |
| M2 | A fired trigger with no position left does not open a short | Close the position by hand, then let the leftover trigger fire. |
| M3 | Engine end-to-end on testnet | One test account, `use_testnet: true`, `dry_run: false` in a NON-production config and database, `LIVE_ENABLED_EXCHANGES=gateio`; watch entry -> fill -> SL/TP -> close through `run_live()`. |
| M4 | Rate limits | A full cycle for one user stays within Gate's futures limits. |

## Exit criteria for enabling Gate.io LIVE

1. All script checks PASS on ccxt 4.2.82 **and** on the production ccxt version.
2. M1 - M3 done and recorded.
3. Server-side Python 3.10 import test of the changed modules passes.
4. Only then: set `live_enabled_exchanges: [gateio]` (or `LIVE_ENABLED_EXCHANGES=gateio`) in a normal gated deploy.
