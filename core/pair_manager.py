import time
import logging

logger = logging.getLogger(__name__)

TRADFI_SET = {
    'EQUITY', 'HK_EQUITY', 'KR_EQUITY', 'CN_EQUITY',
    'COMMODITY', 'INDEX', 'PREMARKET'
}

class PairManager:
    def __init__(self, exchange_handler, filter_config=None):
        self.handler = exchange_handler
        self.config = filter_config or {}
        
        self.mode = self.config.get('mode', 'auto')
        self.min_volume_24h = float(self.config.get('min_volume_24h', 10_000_000))
        self.max_pairs = int(self.config.get('max_pairs', 50))
        self.refresh_interval = int(self.config.get('refresh_hours', 1)) * 3600
        self.exclude_pairs = set(self.config.get('exclude', []))
        self.manual_pairs = self.config.get('manual_pairs', [])
        # Symbols that must always be in the universe, whatever their class or
        # volume: commodities and tokenized stocks are rejected as "TradFi" by
        # the crypto scan below, and their 24h volume is far under the crypto
        # floor. Named here, they are still active-checked and still obey
        # `exclude`, but they are never dropped by volume or by class.
        self.include_pairs = {self._norm(s) for s in self.config.get('include', [])}
        
        self._cache = []
        self._rejection_log = []
        self._last_refresh = 0

    @staticmethod
    def _norm(symbol):
        """'XAU/USDT:USDT' and 'xau/usdt' both become 'XAU/USDT'."""
        return str(symbol or '').split(':')[0].upper()

    def get_tradeable_pairs(self):
        if self.mode == 'manual':
            # For manual mode, just return the predefined list. 
            # Format must match the dict expected by the engine.
            return [{'symbol': p, 'status': 'manual'} for p in self.manual_pairs]
            
        if time.time() - self._last_refresh > self.refresh_interval or not self._cache:
            self.refresh()
            
        return self._cache
        
    def refresh(self):
        logger.info("PairManager: Discovering and filtering markets...")
        try:
            ex = self.handler.exchange
            raw_markets = ex.load_markets()
            
            candidates = []
            for sym, m in raw_markets.items():
                if m.get('swap') and m.get('linear') and m.get('quote') == 'USDT' and m.get('active'):
                    candidates.append(sym)
            
            if not candidates:
                logger.warning("PairManager: No USDT perpetual candidates found on exchange.")
                return
            
            # Fetch 24h volume for candidates
            tickers = ex.fetch_tickers(candidates)
            
            eligible, rejected = self._filter_markets(raw_markets, tickers)
            self._rejection_log = rejected
            
            # Rank by volume and cap. Included pairs are kept before the cap:
            # a commodity/stock is named in config, so a crypto-volume cap must
            # never silently drop it.
            eligible.sort(key=lambda x: -x['volume_24h'])
            kept = [p for p in eligible if p.get('included')]
            rest = [p for p in eligible if not p.get('included')]
            window = (kept + rest)[:self.max_pairs]
            # Gate's class lives only in `contract_type`, so it is applied
            # here - after the cap - to keep the ranked universe identical to
            # the pre-classification one. A named instrument still passes.
            self._cache = [p for p in window
                           if p.get('included') or p.get('asset_class') == 'crypto']
            dropped = len(window) - len(self._cache)
            self._last_refresh = time.time()

            found = {p['symbol'] for p in self._cache if p.get('included')}
            missing = sorted(self.include_pairs - found)
            if missing:
                logger.warning(f"PairManager: included symbols not found as "
                               f"active USDT perpetuals: {', '.join(missing)}")
            if dropped:
                logger.info(f"PairManager: {dropped} non-crypto market(s) in the "
                            f"ranked window left out (not in include)")
            
            logger.info(f"PairManager: Refreshed pairs. {len(self._cache)} eligible active pairs capped at {self.max_pairs}.")
        except Exception as e:
            logger.error(f"PairManager: Failed to refresh pairs: {e}")
            if not self._cache:
                logger.critical("No tradeable pairs available! Check API connectivity.")

    def _filter_markets(self, raw_markets, tickers):
        eligible = []
        rejected = []
        
        for sym, ticker in tickers.items():
            m = raw_markets.get(sym, {})
            vol = float(ticker.get('quoteVolume', 0) or 0)
            # ccxt symbol (e.g. BTC/USDT:USDT) vs standard bot symbol (BTC/USDT)
            norm_sym = sym.split(':')[0]
            wanted = norm_sym in self.include_pairs or sym in self.include_pairs

            if not m.get('active'):
                rejected.append({'symbol': sym, 'reason': 'inactive market'})
                continue
                
            info = m.get('info', {})
            klass = self._asset_class(m)
            # Binance names the class in `underlyingType`; reject it before the
            # cap, as always. Gate only names it in `contract_type`, and there
            # the class is applied AFTER the volume cap (refresh()), so the
            # ranked universe a Gate user sees is exactly the one it saw
            # before classes were read. Only a pair named in `include` is let
            # in regardless.
            if info.get('underlyingType') in TRADFI_SET and not wanted:
                rejected.append({'symbol': sym, 'reason': f"TradFi: {klass}"})
                continue

            if norm_sym in self.exclude_pairs or sym in self.exclude_pairs:
                rejected.append({'symbol': sym, 'reason': 'manually excluded'})
                continue

            if vol < self.min_volume_24h and not wanted:
                rejected.append({'symbol': sym, 'reason': f'low volume: ${vol/1e6:.1f}M < ${self.min_volume_24h/1e6:.0f}M'})
                continue
                
            eligible.append({
                'symbol': norm_sym,          
                'exchange_symbol': sym,
                'volume_24h': vol,
                'price': float(ticker.get('last', 0) or 0),
                'change_pct': float(ticker.get('percentage', 0) or 0),
                'asset_class': self._asset_class(m),
                'included': wanted,
                'status': 'eligible'
            })
            
        return eligible, rejected

    @staticmethod
    def _asset_class(market):
        """'crypto' | 'commodity' | 'stock' | 'index' | 'forex' for a raw market.

        Gate.io names the class in `info.contract_type` (metals, commodities,
        stocks, indices, forex); Binance uses `info.underlyingType`. Both are
        read, so neither venue's non-crypto listings can slip into the scan.
        """
        info = (market or {}).get('info') or {}
        ct = str(info.get('contract_type') or '').lower()
        if ct in ('metals', 'commodities'):
            return 'commodity'
        if ct == 'stocks':
            return 'stock'
        if ct == 'indices':
            return 'index'
        if ct == 'forex':
            return 'forex'
        ut = str(info.get('underlyingType') or '').upper()
        if ut == 'COMMODITY':
            return 'commodity'
        if ut in ('EQUITY', 'HK_EQUITY', 'KR_EQUITY', 'CN_EQUITY'):
            return 'stock'
        if ut == 'INDEX':
            return 'index'
        return 'crypto'
        
    def get_rejection_log(self):
        return self._rejection_log
