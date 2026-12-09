"""Gold & Oil breakout — a strategy of its own.

Kept separate from Supply & Demand on purpose: its pairs, timeframe, levels
and risk are its own, and nothing here imports or changes `supply_demand`.

Rules (owner spec, 2026-11-26):
  long   : a 4h bar closes above the previous `breakout_bars` high and the
           fast EMA is above the slow EMA
  short  : mirror (close below the low, fast EMA below slow)
  entry  : at the market right after that bar closes
  stop   : entry -/+ 3%          target: entry +/- 10%
  one position per pair, max `max_open_trades` pairs, no averaging.

Paper only in this release. `gold_oil.live_enabled` is False and real money
is refused by main.py and the dashboard before this module is reached.
"""
import logging
import math
import time
from datetime import timedelta, timezone

import pandas as pd

logger = logging.getLogger(__name__)

STRATEGY_NAME = 'gold_oil'
DEFAULT_PAIRS = ['XAU/USDT', 'CL/USDT']
TF_SECONDS = {'1h': 3600, '4h': 14400, '1d': 86400}
TAKER_FEE = 0.0005


def normalize(symbol):
    return str(symbol or '').split(':')[0].upper()


class GoldOil:
    """Config + candle cache for the gold/oil breakout strategy."""

    def __init__(self, config):
        cfg = (config or {}).get('gold_oil') or {}
        self.config = config or {}
        self.enabled = bool(cfg.get('enabled', True))
        self.pairs = [normalize(p) for p in (cfg.get('pairs') or DEFAULT_PAIRS)]
        self.timeframe = str(cfg.get('timeframe', '4h'))
        self.tf_seconds = TF_SECONDS.get(self.timeframe, 14400)
        self.breakout_bars = int(cfg.get('breakout_bars', 20))
        self.ema_fast = int(cfg.get('trend_ema_fast', 50))
        self.ema_slow = int(cfg.get('trend_ema_slow', 200))
        self.sl_pct = float(cfg.get('sl_pct', 3.0)) / 100.0
        self.tp_pct = float(cfg.get('tp_pct', 10.0)) / 100.0
        self.risk_percent = float(cfg.get('risk_per_trade_percent', 1.0))
        self.max_open = int(cfg.get('max_open_trades', len(self.pairs)))
        self.paper_only = bool(cfg.get('paper_only', True))
        self.live_enabled = bool(cfg.get('live_enabled', False))
        self.paper_start_equity = float(cfg.get('paper_start_equity', 1000.0))
        self.cooldown_bars = int(cfg.get('cooldown_bars', 1))
        self.history_bars = int(cfg.get('history_bars', 400))
        self.cache_seconds = float(cfg.get('cache_seconds', 120))
        self._cache = {}
        self._last_bar = {}
        self._cooldown = {}
        self.last_status = {}    # (user_id, pair) -> (bar_ts, why) for the last bar judged
        # (venue, pair) pairs this process has proven the venue does not list.
        # Skipping them before the fetch is what stops the repeated
        # "CL/USDT: BadSymbol: binance does not have market symbol" errors.
        from core.market_validation import MarketValidation
        self._market = MarketValidation()
        self._cycle_seen = set()      # (user_id, pair) evaluated this cycle

    # ---- data -----------------------------------------------------------

    def _cache_key(self, exchange, pair):
        return (getattr(exchange, 'user_id', None),
                getattr(exchange, 'exchange_id', None), pair)

    def candles(self, exchange, pair):
        """Closed `timeframe` bars for one pair, cached for a few minutes.

        The bar still forming is dropped: a breakout must be judged on a bar
        that has closed, exactly as the backtest judged it.
        """
        key = self._cache_key(exchange, pair)
        if not self._market.guard(exchange, pair):
            return None
        now = time.time()
        hit = self._cache.get(key)
        if hit and now - hit[0] < self.cache_seconds:
            # V14 (audit L2): a cache HIT is still this cycle's evaluation.
            # Only a cache miss was counted before, so a 4h strategy whose
            # candles are cached for 2 minutes reported `evaluated_markets: 0`
            # on every other cycle - the account looked idle while it was
            # working exactly as designed.
            try:
                self._cycle_seen.add((getattr(exchange, 'user_id', None), pair))
            except Exception:
                pass
            return hit[1]
        try:
            fetch = exchange.fetch_ohlcv
            try:
                params = __import__('inspect').signature(fetch).parameters
            except (TypeError, ValueError):
                params = {}
            if 'raise_errors' in params:
                raw = fetch(pair, self.timeframe, limit=self.history_bars,
                            raise_errors=True)
            else:
                raw = fetch(pair, self.timeframe, limit=self.history_bars)
        except Exception as e:
            kind = self._market.note_error(exchange, pair, e)
            if kind == 'unsupported':
                return None
            logger.warning(f"[{pair}] gold/oil candles unavailable: {type(e).__name__}: {e}")
            # A cache hit that needed a refresh is EXPIRED: serving it turns
            # "data unavailable" into "data is minutes old", and a breakout
            # judged on stale bars is judged on a market that no longer
            # exists. Only a still-fresh hit may be served.
            return hit[1] if hit and now - hit[0] < self.cache_seconds else None
        # The engine's handlers answer with a DataFrame (timestamps as naive
        # UTC datetimes); a raw ccxt client answers with a list of rows.
        if isinstance(raw, pd.DataFrame):
            if raw.empty:
                return hit[1] if hit and now - hit[0] < self.cache_seconds else None
            df = raw[['timestamp', 'open', 'high', 'low', 'close', 'volume']].copy().reset_index(drop=True)
            ts = df['timestamp']
            df['timestamp'] = (pd.to_datetime(ts, unit='ms', utc=True) if pd.api.types.is_numeric_dtype(ts)
                               else pd.to_datetime(ts, utc=True))
        else:
            if not raw:
                return hit[1] if hit and now - hit[0] < self.cache_seconds else None
            df = pd.DataFrame(raw, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms', utc=True)
        for col in ('open', 'high', 'low', 'close', 'volume'):
            df[col] = pd.to_numeric(df[col], errors='coerce')
        cutoff = pd.Timestamp.now(tz='UTC') - pd.Timedelta(seconds=self.tf_seconds)
        df = df[df['timestamp'] <= cutoff].reset_index(drop=True)
        df = df.sort_values('timestamp').drop_duplicates('timestamp').reset_index(drop=True)
        if df.empty or cutoff - df['timestamp'].iloc[-1] >= pd.Timedelta(seconds=self.tf_seconds):
            return None
        df['ema_fast'] = df['close'].ewm(span=self.ema_fast, adjust=False).mean()
        df['ema_slow'] = df['close'].ewm(span=self.ema_slow, adjust=False).mean()
        df['dc_high'] = df['high'].rolling(self.breakout_bars).max().shift(1)
        df['dc_low'] = df['low'].rolling(self.breakout_bars).min().shift(1)
        tr = pd.concat([df['high'] - df['low'],
                        (df['high'] - df['close'].shift(1)).abs(),
                        (df['low'] - df['close'].shift(1)).abs()], axis=1).max(axis=1)
        df['atr'] = tr.ewm(alpha=1 / 14, adjust=False).mean()
        self._cache[key] = (now, df)
        try:
            self._cycle_seen.add((getattr(exchange, 'user_id', None), pair))
        except Exception:
            pass
        return df

    # ---- signals --------------------------------------------------------

    def check_entry(self, user_id, pair, df, is_paper=True):
        """A breakout on the last CLOSED bar, or None."""
        need = max(self.ema_slow + 2, self.breakout_bars + 2)
        if df is None or len(df) < need:
            return None
        i = len(df) - 1
        bar_ts = df['timestamp'].iloc[i]
        key = (user_id, pair)
        if self._last_bar.get(key) == bar_ts:
            return None                       # already judged this bar
        self._last_bar[key] = bar_ts
        until = self._cooldown.get(key)
        if until is not None and bar_ts <= until:
            return None

        close = float(df['close'].iloc[i])
        if not (close > 0):
            return None
        fast = float(df['ema_fast'].iloc[i])
        slow = float(df['ema_slow'].iloc[i])
        hi_prev = df['dc_high'].iloc[i]
        lo_prev = df['dc_low'].iloc[i]
        if pd.isna(hi_prev) or pd.isna(lo_prev):
            return None

        side = None
        regime = None
        if fast > slow and close > float(hi_prev):
            side, regime = 'LONG', 'UP'
        elif fast < slow and close < float(lo_prev):
            side, regime = 'SHORT', 'DOWN'
        if side is None:
            self._log_no_signal(user_id, pair, bar_ts, close, fast, slow,
                                float(hi_prev), float(lo_prev))
            return None
        self.last_status[key] = (bar_ts, f"{side} breakout")

        if side == 'LONG':
            stop = close * (1 - self.sl_pct)
            target = close * (1 + self.tp_pct)
        else:
            stop = close * (1 + self.sl_pct)
            target = close * (1 - self.tp_pct)
        risk = abs(close - stop)
        if risk <= 0:
            return None
        return {
            'pair': pair,
            'side': side,
            'entry_price': close,
            'stop_loss': stop,
            'take_profit': target,
            'entry_atr': float(df['atr'].iloc[i]) if pd.notna(df['atr'].iloc[i]) else None,
            'risk': risk,
            'reward': abs(target - close),
            'zone_key': f"{user_id}_{pair}_GO_{bar_ts.isoformat()}",
            'zone': f"breakout {self.breakout_bars} bars",
            'market_regime': regime,
            'signal_score': None,
            'entry_reason': (f"4h close {close:.6g} beyond the previous "
                             f"{self.breakout_bars}-bar "
                             f"{'high' if side == 'LONG' else 'low'}, "
                             f"EMA{self.ema_fast} {'>' if side == 'LONG' else '<'} "
                             f"EMA{self.ema_slow}"),
            'source_candle_time': str(bar_ts),
        }

    def instrument_report(self, exchange=None):
        """Per-pair availability on THIS account's venue (V14, audit M4).

        The configured universe is gold and WTI oil, but a venue is never
        assumed to list a symbol because another venue does: Binance lists no
        CL market, so the oil leg is simply unreachable there. This reports
        that fact — `available: False` plus the venue's own reason — instead
        of letting the customer-facing page promise a trade that cannot
        happen. It never changes the strategy's pairs or behaviour.

        `available: None` means the venue could not be asked (indeterminate):
        that is reported as unknown, never as available.
        """
        report = []
        for pair in self.pairs:
            entry = {'pair': pair, 'available': None, 'reason': None,
                     'instrument': None}
            if exchange is not None:
                if self._market.blocked(exchange, pair):
                    entry.update(available=False,
                                 reason='venue does not list this market')
                else:
                    support = self._market.supplies(exchange, pair)
                    if support is False:
                        entry.update(available=False,
                                     reason='venue does not list this market')
                    elif support is None:
                        entry.update(available=None,
                                     reason='venue market list unavailable')
                    else:
                        entry.update(available=True)
                try:
                    from core import instrument_metadata as im
                    meta = im.lookup(getattr(exchange, 'exchange_id', None),
                                     pair)
                    if not meta.get('error'):
                        entry['instrument'] = meta.get('kind')
                except Exception:
                    pass
            report.append(entry)
        return report

    def _log_no_signal(self, user_id, pair, bar_ts, close, fast, slow, hi_prev, lo_prev):
        """Why this closed bar opened nothing - once per bar, read-only.

        The rules are untouched; this only says which half failed: no
        breakout at all, or a breakout against the EMA trend.
        """
        trend = 'UP' if fast > slow else 'DOWN'
        if close > hi_prev:
            why = f"breakout UP but trend {trend} (EMA{self.ema_fast} < EMA{self.ema_slow})"
        elif close < lo_prev:
            why = f"breakout DOWN but trend {trend} (EMA{self.ema_fast} > EMA{self.ema_slow})"
        else:
            need = (f"close > {hi_prev:.6g}" if trend == 'UP' else f"close < {lo_prev:.6g}")
            why = f"no breakout, trend {trend}: needs {need}"
        self.last_status[(user_id, pair)] = (bar_ts, why)
        logger.info(f"[user {user_id}][gold_oil] {pair} {self.timeframe} bar {bar_ts:%Y-%m-%d %H:%M} "
                    f"close {close:.6g}: no trade - {why}")

    def start_cooldown(self, user_id, pair, df):
        if not len(df) or self.cooldown_bars <= 0:
            return
        self._cooldown[(user_id, pair)] = (
            df['timestamp'].iloc[-1] + timedelta(seconds=self.tf_seconds * self.cooldown_bars))


def _leverage(exchange):
    try:
        lev = max(float(exchange._calculate_dynamic_leverage(None)), 1.0)
    except Exception:
        return 1.0
    return lev if math.isfinite(lev) else 1.0


def _log_signal(db, user_id, sig, strategy_name, venue=None):
    try:
        return db.log_signal_event({
            'user_id': user_id, 'symbol': sig['pair'], 'side': sig['side'],
            'exchange': venue,
            'strategy': strategy_name, 'timeframe': '4h',
            'entry_price': sig['entry_price'], 'stop_loss': sig['stop_loss'],
            'take_profit': sig['take_profit'],
            'zone_info': sig.get('zone'),
            'market_regime': sig.get('market_regime'),
            'signal_status': 'DETECTED',
            'source_candle_time': sig.get('source_candle_time'),
        })
    except Exception as e:
        logger.warning(f"[user {user_id}][gold_oil] signal logging failed: {e}")
        return None


def run_paper(engine, user_id, db, exchange, equity, notifier=None, max_open=None,
              risk_percent=None, min_notional=5.0, strategy_name=STRATEGY_NAME,
              max_margin_usage_percent=50.0, max_margin_per_trade_pct=10.0):
    """Open gold/oil paper positions on a fresh 4h breakout."""
    closed = []
    if not engine.enabled:
        return {'opened': [], 'closed': closed}

    cap_open = min(int(max_open or engine.max_open), engine.max_open)
    rows = db.get_open_trades(user_id=user_id, include_paper=True) or []
    held = [t for t in rows if getattr(t, 'strategy', None) == strategy_name
            and getattr(t, 'is_paper', False)]
    # The exchange nets a symbol, so a pair held under ANY strategy is left
    # alone. Paper does not net, but keeping the same rule makes the book read
    # the way live would.
    busy_pairs = {t.pair for t in rows if t.pair in engine.pairs}
    if len(held) >= cap_open:
        return {'opened': [], 'closed': closed}

    risk_pct = float(engine.risk_percent if risk_percent is None else risk_percent)
    if not (risk_pct > 0):
        risk_pct = engine.risk_percent
    lev = _leverage(exchange)
    total_cap = float(equity) * float(max_margin_usage_percent) / 100.0
    trade_cap = float(equity) * float(max_margin_per_trade_pct) / 100.0
    used = 0.0
    for t in held:
        try:
            used += abs(float(t.amount) * float(t.entry_price)) / lev * (1 + 2 * TAKER_FEE)
        except Exception:
            pass

    opened = []
    for pair in engine.pairs:
        if pair in busy_pairs or len(held) >= cap_open:
            continue
        df = engine.candles(exchange, pair)
        sig = engine.check_entry(user_id, pair, df, is_paper=True)
        if not sig:
            continue
        if db.has_signal_for_candle(user_id, pair, strategy_name, sig['side'],
                                    sig['source_candle_time']):
            continue
        sig_evt = _log_signal(db, user_id, sig, strategy_name,
                               venue=getattr(exchange, 'exchange_id', None))

        entry = float(sig['entry_price'])
        try:
            ticker = exchange.fetch_ticker(pair)
            live_px = float((ticker or {}).get('last') or 0)
            if live_px > 0 and abs(live_px / entry - 1) < 0.05:
                entry = live_px
        except Exception:
            pass
        if sig['side'] == 'LONG':
            stop = entry * (1 - engine.sl_pct)
            target = entry * (1 + engine.tp_pct)
        else:
            stop = entry * (1 + engine.sl_pct)
            target = entry * (1 - engine.tp_pct)
        risk_per_unit = abs(entry - stop)
        if risk_per_unit <= 0:
            continue

        amount = (float(equity) * risk_pct / 100.0) / risk_per_unit
        notional = amount * entry
        margin = notional / lev * (1 + 2 * TAKER_FEE)
        limit = min(trade_cap, total_cap - used)
        if margin > limit:
            notional = max(limit, 0.0) * lev / (1 + 2 * TAKER_FEE)
            amount = notional / entry if entry > 0 else 0.0
            margin = notional / lev * (1 + 2 * TAKER_FEE)
        if not math.isfinite(amount) or amount <= 0 or notional < min_notional:
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED',
                                           rejection_reason='SIZE_OR_MIN_NOTIONAL')
            except Exception:
                pass
            continue

        trade = db.log_trade({
            'user_id': user_id, 'pair': pair, 'side': sig['side'],
            'amount': amount, 'entry_price': entry,
            'stop_loss': stop, 'take_profit': target,
            'entry_atr': sig.get('entry_atr'), 'zone_key': sig['zone_key'],
            'strategy': strategy_name, 'is_paper': True,
            'entry_reason': sig.get('entry_reason'),
            'market_regime': sig.get('market_regime'),
            'exchange': getattr(exchange, 'exchange_id', None),
        })
        if not trade:
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED',
                                           rejection_reason='DB_LOG_TRADE_FAILED')
            except Exception:
                pass
            continue
        try:
            if sig_evt:
                db.update_signal_event(sig_evt['id'], 'ACCEPTED', trade_id=trade['id'])
        except Exception:
            pass
        held.append(trade)
        busy_pairs.add(pair)
        used += margin
        opened.append(pair)
        logger.info(f"[user {user_id}][gold_oil] PAPER {sig['side']} {pair} @ {entry:.6g} "
                    f"sl {stop:.6g} tp {target:.6g} risk {risk_pct:g}%")
        if notifier:
            try:
                notifier.notify_trade_open(trade, 'PAPER', db=db)
            except Exception as e:
                logger.warning(f"[user {user_id}][gold_oil] open notification failed: {e}")
    return {'opened': opened, 'closed': closed}


def manage_paper(engine, user_id, db, exchange, notifier=None, strategy_name=STRATEGY_NAME):
    """Close gold/oil paper positions whose stop or target has printed."""
    closed = []
    for t in db.get_open_trades(user_id=user_id, include_paper=True) or []:
        if getattr(t, 'strategy', None) != strategy_name or not getattr(t, 'is_paper', False):
            continue
        df = engine.candles(exchange, t.pair)
        if df is None or df.empty:
            continue
        et = getattr(t, 'entry_time', None)
        if et is not None and et.tzinfo is None:
            et = et.replace(tzinfo=timezone.utc)

        exit_p = reason = None
        for j in range(len(df)):
            bar_ts = df['timestamp'].iloc[j]
            bar_close = bar_ts + timedelta(seconds=engine.tf_seconds)
            if et is not None and bar_close <= pd.Timestamp(et):
                continue                        # the entry bar itself is never judged
            hi, lo = float(df['high'].iloc[j]), float(df['low'].iloc[j])
            op = float(df['open'].iloc[j])
            stop = float(t.stop_loss) if t.stop_loss else None
            tp = float(t.take_profit) if t.take_profit else None
            # Events known at the OPEN print come first: a stop gapped
            # through fills at the open, never at a better stop price, and a
            # target gapped through fills at the open before any later
            # intrabar move can reach the stop. Then intrabar levels, stop
            # before target (the ambiguous-bar rule).
            if t.side == 'LONG':
                if stop and op <= stop:
                    exit_p, reason = op, 'Stop Loss'
                elif tp and op >= tp:
                    exit_p, reason = op, 'Take Profit'
                elif stop and lo <= stop:
                    exit_p, reason = stop, 'Stop Loss'
                elif tp and hi >= tp:
                    exit_p, reason = tp, 'Take Profit'
            else:
                if stop and op >= stop:
                    exit_p, reason = op, 'Stop Loss'
                elif tp and op <= tp:
                    exit_p, reason = op, 'Take Profit'
                elif stop and hi >= stop:
                    exit_p, reason = stop, 'Stop Loss'
                elif tp and lo <= tp:
                    exit_p, reason = tp, 'Take Profit'
            if exit_p is not None:
                break
        if exit_p is None:
            continue

        direction = 1.0 if t.side == 'LONG' else -1.0
        gross = (exit_p - float(t.entry_price)) * float(t.amount) * direction
        fees = (float(t.entry_price) + exit_p) * float(t.amount) * TAKER_FEE
        row = db.close_trade(t.id, exit_p, gross - fees, reason, fees=fees)
        engine.start_cooldown(user_id, t.pair, df)
        closed.append((t.pair, reason, gross - fees))
        logger.info(f"[user {user_id}][gold_oil] PAPER {t.pair} closed {reason} @ "
                    f"{exit_p:.6g}, PnL ${gross - fees:+.4f}")
        if notifier and row:
            try:
                notifier.notify_trade_close(row, gross - fees, reason, 'PAPER', db=db)
            except Exception as e:
                logger.warning(f"[user {user_id}][gold_oil] close notification failed: {e}")
    return closed
