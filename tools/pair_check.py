"""Why does the engine fail to load candles for some pairs? Read-only.

    venv/bin/python tools/pair_check.py               # pairs with candle errors in the engine log
    venv/bin/python tools/pair_check.py POWR/USDT ... # these pairs

For each pair: how often and when the engine log (with its last two rotated
copies) shows "Error fetching OHLCV" (the newest error in full), and what the platform exchange says now:
is the contract still listed, its status, its delivery (delisting) date, and
do its candles load. Public market data only - no key is used, nothing is
changed.

Exit 0: report printed. 2: cannot run.
"""
import datetime
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ERROR = re.compile(r'^(\S+ \S+) \[ERROR\] Error fetching OHLCV for (\S+): (.*)$')
# Binance gives a perpetual this delivery date until a delisting is scheduled
NO_DELIVERY_MS = 4133404800000


def log_files(log):
    """The log and its latest rotated copies (deploy/logrotate: daily,
    copytruncate, delaycompress), oldest first: .2.gz, .1, the log itself."""
    log = pathlib.Path(log)
    return [f for f in (log.with_name(log.name + '.2.gz'), log.with_name(log.name + '.1'), log) if f.exists()]


def log_errors(path):
    """{pair: [count, first time, last time, last message]} from the engine
    log and its last two rotated copies, read line by line (they can be large)."""
    import gzip
    out = {}
    for log in log_files(path):
        with (gzip.open(log, 'rb') if log.suffix == '.gz' else open(log, 'rb')) as f:
            for raw in f:
                if b'Error fetching OHLCV' not in raw:
                    continue
                m = ERROR.match(raw.decode('utf-8', 'replace').rstrip('\r\n'))
                if not m:
                    continue
                when, pair, msg = m.groups()
                row = out.setdefault(pair, [0, when, when, msg])
                row[0] += 1
                row[2], row[3] = when, msg
    return out


def _ms_date(ms):
    try:
        ms = int(ms)
    except (TypeError, ValueError):
        return None
    if not ms or ms >= NO_DELIVERY_MS:
        return None
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')


def exchange_view(ex, pair):
    """One line: what the exchange says about this pair now."""
    sym = ex.get_exchange_symbol(pair)
    m = (ex.exchange.markets or {}).get(sym)
    if not m:
        return 'NOT LISTED on the exchange any more'
    info = m.get('info') or {}
    parts = [f"status {info.get('status') or ('active' if m.get('active') else 'inactive')}"]
    delist = _ms_date(info.get('deliveryDate'))
    if delist:
        parts.append(f'delisting/settlement {delist}')
    try:
        rows = ex.exchange.fetch_ohlcv(sym, '1h', limit=3) or []
        last = datetime.datetime.fromtimestamp(rows[-1][0] / 1000, datetime.timezone.utc) if rows else None
        parts.append(f"candles load (newest {last:%Y-%m-%d %H:%M} UTC)" if last else 'candles: none returned')
    except Exception as e:
        parts.append(f'candles FAIL: {type(e).__name__}: {str(e)[:300]}')
    return ', '.join(parts)


def main(argv=None, ex=None, log_path=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    log = pathlib.Path(log_path or ROOT / 'logs/bot.log')
    errors = log_errors(log)
    files = ', '.join(f'{f.name} {f.stat().st_size / 1e6:.1f} MB' for f in log_files(log)) or 'no log file'
    print(f'== Candle errors in the engine log ({files})')
    if not errors:
        print('  none')
    for pair, (n, first, last, msg) in sorted(errors.items(), key=lambda kv: kv[1][2], reverse=True):
        print(f'  {pair}: {n}x, first {first}, last {last}')
        print(f'    newest: {msg[:400]}')
    pairs = argv or sorted(errors)
    if not pairs:
        return 0
    if ex is None:
        import yaml
        from core.exchange_handler import ExchangeHandler
        with open(ROOT / 'config.yaml') as f:
            ex = ExchangeHandler(yaml.safe_load(f))
    try:
        ex.exchange.load_markets(reload=True)       # the exchange's list as it is now
    except Exception as e:
        print(f'cannot read the market list: {type(e).__name__}: {str(e)[:200]}')
        return 2
    print(f'== What {getattr(ex, "exchange_id", "the exchange")} says now')
    for pair in pairs:
        print(f'  {pair}: {exchange_view(ex, pair)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
