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
