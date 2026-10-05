# tools/

Read-only analysis. Nothing here places an order or writes to the trades
table. Run from the repo root, on the VPS, with the venv:

```bash
./venv/bin/python tools/analyse_strategies.py
```

| script | answers |
|---|---|
| `analyse_strategies.py` | Which strategy is working? Deduplicates signals across paper accounts, then gives win rate, avg R and a 95% range per strategy. |
| `analyse_deeper.py` | Momentum judged on return per trade (it has no stop), and supply/demand's real fills against its simulated ones. |
| `momentum_equity.py` | Momentum's true portfolio equity — legs grouped by rebalance and compounded, which is not what summing per-leg PnL gives you. |

Two traps these exist to avoid, both of which produced wrong answers before
they were written:

**Paper accounts on the same strategy take the SAME signals.** Their rows are
copies of each other, so adding accounts up inflates the sample without
adding information. `analyse_strategies.py` counts each distinct signal once.

**Summing per-leg returns is not the portfolio return.** Momentum holds
`basket_size` legs at once, so a -42% leg is -21% of a two-name book.
`momentum_equity.py` groups legs by the rebalance that closed them, averages
within the group, then compounds.

Related: `lab.py` (historical experiments, both windows) and
`compare_paper.py` (live paper run against the expectation written down
before it started).

## Operator tools

These are not analysis scripts: they read and, where stated, write account
state. Each one is read-only until told otherwise.

| script | does |
|---|---|
| `gateio_admin_connect.py` | Connects ONE verified Gate.io APIv4 key to ONE account, and removes it again. Read-only preflight by default; `--apply` plus the typed `--confirmed` word to write. Credentials come only from `GATEIO_API_KEY` / `GATEIO_API_SECRET` and are never printed. |
| `gateio_account_readonly.py` | GET-only snapshot of a Gate.io account through the adapter. |
| `gateio_key_scope.py` | What a Gate.io key is permitted to do (read-only / trade), without trading. |
| `gateio_testnet_validate.py` | The Gate.io testnet validation checklist. |
| `gateio_canary_user.py`, `gateio_canary_approve.py`, `gateio_canary_trade.py` | The LOCAL Gate.io canary: these can place a real order, and only with `--execute` and a typed confirmation. |

```bash
# what is connected today
./venv/bin/python tools/gateio_admin_connect.py --status --user-id 23

# verify the key against Gate.io and check every guard - writes nothing
export GATEIO_API_KEY=...  GATEIO_API_SECRET=...
./venv/bin/python tools/gateio_admin_connect.py --connect --user-id 23 \
    --email trader@example.com

# the same, then store it
./venv/bin/python tools/gateio_admin_connect.py --connect --user-id 23 \
    --email trader@example.com --apply --confirmed CONNECT
```

Connecting Gate.io does NOT make it trade: real Gate.io orders also need
`live_enabled_exchanges: [gateio]` (or `LIVE_ENABLED_EXCHANGES=gateio`), which
is deliberately absent in production, and the account's own Live approval.
