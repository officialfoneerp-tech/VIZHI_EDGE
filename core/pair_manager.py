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
        
        self._cache = []
        self._rejection_log = []
        self._last_refresh = 0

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
            
            # Rank by volume and cap
            eligible.sort(key=lambda x: -x['volume_24h'])
            self._cache = eligible[:self.max_pairs]
            self._last_refresh = time.time()
            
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
            
            if not m.get('active'):
                rejected.append({'symbol': sym, 'reason': 'inactive market'})
                continue
                
            info = m.get('info', {})
            if info.get('underlyingType') in TRADFI_SET:
                rejected.append({'symbol': sym, 'reason': f"TradFi: {info.get('underlyingType')}"})
                continue
                
            # ccxt symbol (e.g. BTC/USDT:USDT) vs standard bot symbol (BTC/USDT)
            norm_sym = sym.split(':')[0]
            
            if norm_sym in self.exclude_pairs or sym in self.exclude_pairs:
                rejected.append({'symbol': sym, 'reason': 'manually excluded'})
                continue
                
            if vol < self.min_volume_24h:
                rejected.append({'symbol': sym, 'reason': f'low volume: ${vol/1e6:.1f}M < ${self.min_volume_24h/1e6:.0f}M'})
                continue
                
            eligible.append({
                'symbol': norm_sym,          
                'exchange_symbol': sym,
                'volume_24h': vol,
                'price': float(ticker.get('last', 0) or 0),
                'change_pct': float(ticker.get('percentage', 0) or 0),
                'status': 'eligible'
            })
            
        return eligible, rejected
        
    def get_rejection_log(self):
        return self._rejection_log
