"""tools/pair_check.py: read-only report on pairs whose candles fail."""
from tools import pair_check


class _Ccxt:
    def __init__(self, markets, fail=()):
        self.markets, self.fail, self.reloaded = markets, set(fail), False

    def load_markets(self, reload=False):
        self.reloaded = reload
        return self.markets

    def fetch_ohlcv(self, sym, tf, limit=3):
        if sym in self.fail:
            raise RuntimeError('binance GET .../klines 400 {"code":-1121,"msg":"Invalid symbol."}')
        return [[1_700_000_000_000, 1, 1, 1, 1, 1]]


class _Ex:
    exchange_id = 'binance'

    def __init__(self, ccxt):
        self.exchange = ccxt

    def get_exchange_symbol(self, pair):
        perp = f"{pair}:{pair.split('/')[1]}"
        return perp if perp in self.exchange.markets else pair


LOG = """2026-11-18 14:00:01,000 [INFO] cycle
2026-11-18 15:00:13,250 [ERROR] Error fetching OHLCV for POWR/USDT: binance GET https://fapi.binance.com/fapi/v1/klines?symbol=POWRUSDT 400 {"code":-1121}
2026-11-18 15:01:13,250 [ERROR] Error fetching OHLCV for POWR/USDT: second
2026-11-18 15:00:14,324 [ERROR] Error fetching OHLCV for EDEN/USDT: timeout
"""


def test_log_errors_counts_each_pair_and_keeps_the_newest_message(tmp_path):
    (tmp_path / 'bot.log').write_text(LOG)
    got = pair_check.log_errors(tmp_path / 'bot.log')
    assert got['POWR/USDT'] == [2, '2026-11-18 15:00:13,250', '2026-11-18 15:01:13,250', 'second']
    assert got['EDEN/USDT'][0] == 1
    assert pair_check.log_errors(tmp_path / 'missing.log') == {}


def test_log_errors_reads_the_rotated_copies_oldest_first(tmp_path):
    """logrotate (daily, copytruncate, delaycompress) empties bot.log: an error
    from before the rotation is in bot.log.1 or bot.log.2.gz."""
    import gzip
    with gzip.open(tmp_path / 'bot.log.2.gz', 'wt') as f:
        f.write('2026-11-16 10:00:00,000 [ERROR] Error fetching OHLCV for EDEN/USDT: old\n')
    (tmp_path / 'bot.log.1').write_text(LOG)
    (tmp_path / 'bot.log').write_text('2026-11-18 16:00:00,000 [ERROR] Error fetching OHLCV for EDEN/USDT: newest\n')
    got = pair_check.log_errors(tmp_path / 'bot.log')
    assert got['EDEN/USDT'] == [3, '2026-11-16 10:00:00,000', '2026-11-18 16:00:00,000', 'newest']
    assert got['POWR/USDT'][0] == 2


def test_report_says_listed_status_delisting_date_and_candle_result(tmp_path, capsys):
    (tmp_path / 'bot.log').write_text(LOG)
    ccxt = _Ccxt({
        'POWR/USDT:USDT': {'active': False, 'info': {'status': 'SETTLING', 'deliveryDate': 1763478000000}},
        'BTC/USDT:USDT': {'active': True, 'info': {'status': 'TRADING', 'deliveryDate': 4133404800000}},
    }, fail={'POWR/USDT:USDT'})
    assert pair_check.main([], ex=_Ex(ccxt), log_path=tmp_path / 'bot.log') == 0
    out = capsys.readouterr().out
    assert ccxt.reloaded                                  # the list as it is now, not a cached one
    assert 'POWR/USDT: 2x' in out and 'newest: second' in out
    powr = next(l for l in out.splitlines() if l.startswith('  POWR/USDT: status'))
    assert 'status SETTLING' in powr and 'delisting/settlement 2025-11-18' in powr and 'candles FAIL' in powr
    assert '  EDEN/USDT: NOT LISTED on the exchange any more' in out
    pair_check.main(['BTC/USDT'], ex=_Ex(ccxt), log_path=tmp_path / 'none.log')
    btc = capsys.readouterr().out
    assert 'BTC/USDT: status TRADING, candles load' in btc and 'delisting' not in btc
