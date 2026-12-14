# Test fixtures

## `btc_1h_3100.csv.gz`

Deterministic real-market fixture for `tests/test_engine_no_lookahead.py`.

| Field | Value |
|---|---|
| Instrument | `BTC/USDT:USDT` perpetual |
| Venue | Binance USD-M (public, keyless) |
| Timeframe | 1 h |
| Rows | 3,100 |
| Span (UTC) | 2026-08-06T15:00Z → 2026-12-13T18:00Z |
| Columns | `ts,open,high,low,close,volume` (`ts` = open time, ms) |
| Uncompressed CSV SHA-256 | `2bcba4c55166ac1b2df83836e99c7fe92842b7f63ee4822c1d412bdf42bbb11d` |
| File SHA-256 | `de1b97e9c00441ccbe168fa16759f7d9d9cc6083d96e17d2a4647d6b299a15fb` |

**Why it is committed.** The no-lookahead tests used to read an untracked
`/tmp` cache and silently skip whenever it was absent or produced no setups;
three tests were skipped in every V16.3/V16.4 run. A committed, immutable
fixture makes the causality proof actually run on every checkout.

**Why these bars.** The window was chosen before the test was edited to be one
where the shipped strategies do emit setups inside the 2,400-bar decision
region: `SupplyDemandV2` 4 trades (all closed before the cutoff) and
`AdaptiveStrategy` 4 trades (3 closed before it), so the poisoned-future
comparison has real trades to compare instead of passing vacuously.

**How to regenerate** (must reproduce the SHA above exactly):

```
.venv/bin/python - <<'PY'
import pandas as pd, gzip, hashlib
df = pd.read_csv('<Binance 1h BTC/USDT:USDT cache>').tail(3100)
out = df[['ts','open','high','low','close','volume']].reset_index(drop=True)
raw = out.to_csv(index=False).encode()
with gzip.GzipFile('tests/fixtures/btc_1h_3100.csv.gz','wb',mtime=0) as f:
    f.write(raw)
print(hashlib.sha256(raw).hexdigest())
PY
```

Market data is public and unencumbered; it contains no account, key or order
information.
