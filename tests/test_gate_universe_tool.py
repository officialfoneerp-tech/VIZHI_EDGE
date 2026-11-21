"""tools/gate_universe.py: the Gate pairs scanned now vs the Gate-only ones."""
from tools import gate_universe


class _Ccxt:
    def __init__(self, vols):
        self.markets = {f'{b}/USDT:USDT': {'swap': True, 'linear': True, 'quote': 'USDT', 'active': True,
                                           'info': {}} for b in vols}
        self.vols = vols

    def load_markets(self, reload=False):
        return self.markets

    def fetch_tickers(self, symbols=None):
        return {f'{b}/USDT:USDT': {'quoteVolume': v, 'last': 1.0, 'percentage': 0} for b, v in self.vols.items()}


class _Ex:
    def __init__(self, vols, supported=None):
        self.exchange = _Ccxt(vols)
        self._supported = supported

    def supported_pairs(self):
        return self._supported


def test_split_keeps_rank_order_and_the_engine_filters():
    scanned, only = gate_universe.split(['A/USDT', 'B/USDT', 'C/USDT', 'D/USDT'], ['C/USDT', 'A/USDT', 'Z/USDT'],
                                        {'A/USDT', 'B/USDT', 'C/USDT'}, cap=150)
    assert scanned == ['A/USDT', 'C/USDT'] and only == ['B/USDT']      # D not tradable on Gate
    assert gate_universe.split(['A/USDT', 'C/USDT'], ['A/USDT', 'C/USDT'], {'A/USDT', 'C/USDT'}, 1)[0] == ['A/USDT']


def test_cap_is_read_from_main_py(tmp_path):
    (tmp_path / 'main.py').write_text('x = 1\nNON_PLATFORM_MARKET_PAIR_CAP = 120\n')
    assert gate_universe.venue_cap(tmp_path / 'main.py') == 120
    assert gate_universe.venue_cap() >= 1


def test_report(capsys):
    cfg = {'supply_demand': {'tp_atr_mult': 2.5}, 'risk': {'max_open_trades': 5, 'api_key': 'NOPE'},
           'pair_filter': {'mode': 'auto', 'min_volume_24h': 0}, 'timeframe': '1h', 'htf_timeframe': '4h'}
    binance = _Ex({'BTC': 9e9, 'ETH': 5e9, 'SOL': 1e9})
    gate = _Ex({'BTC': 8e9, 'GONLY': 7e9, 'ETH': 6e9}, supported={'BTC/USDT', 'GONLY/USDT', 'ETH/USDT'})
    assert gate_universe.main([], config=cfg, binance=binance, gate=gate) == 0
    out = capsys.readouterr().out
    assert "supply_demand: {'tp_atr_mult': 2.5}" in out and 'max_open_trades=5' in out and 'NOPE' not in out
    assert 'SCANNED: BTC/USDT,ETH/USDT\n' in out and 'GATE_ONLY: GONLY/USDT\n' in out
