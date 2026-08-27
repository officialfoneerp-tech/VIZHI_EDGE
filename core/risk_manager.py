import logging
from datetime import timezone

logger = logging.getLogger(__name__)

class RiskManager:
    def __init__(self, config):
        self.config = config

    def can_open_new_trade(self, db, signal: str, pair: str = None, cached_balance: float = 0.0,
                           equity: float = None) -> bool:
        # Default balance 0.0 = fail-safe: if a caller forgets to pass the real
        # balance, we block the trade instead of sizing against a fake $10k.
        open_trades = db.get_open_trades()
        if len(open_trades) >= self.config.get('max_open_trades', 3): return False
        if pair:
            for trade in open_trades:
                if trade.pair == pair: return False
        balance = cached_balance
        if balance <= 0:
            logger.error(f"[{pair}] Balance <= 0 (${balance}). Blocking trades.")
            return False
        daily_loss = db.get_daily_loss()
        daily_limit_pct = self.config.get('daily_loss_limit_percent', 5.0)
        # Measure the daily limit against realized equity, not available margin
        # (available swings with the floating PnL of any open position).
        limit_base = equity if equity and equity > 0 else balance
        max_daily_loss = limit_base * (daily_limit_pct / 100.0)
        if daily_loss < -max_daily_loss:
            # Block only this account's new entries. Never touch the global bot
            # state here: this runs per user, and pausing the platform would
            # stop everyone else trading because one account had a bad day.
            # Returning False is also self-healing — entries resume at the
            # next UTC day rollover without anyone re-enabling anything.
            logger.warning(f"Daily loss limit hit (${daily_loss:.2f} of "
                           f"${max_daily_loss:.2f} allowed). No new entries today.")
            return False
        return True

    def cancel_resting_orders(self, exchange, trade, skip=None):
        """Cancels the stop and take-profit orders left on the exchange.

        Must run on EVERY close path. A reduceOnly order that outlives its
        position does not simply expire: it stays on the book and can trigger
        against the next position opened on the same symbol, closing a new
        trade at a price that belonged to the old one.
        """
        for oid in (trade.stop_order_id, getattr(trade, 'tp_order_id', None)):
            if not oid or oid == skip:
                continue
            try:
                exchange.cancel_order(oid, trade.pair)
            except Exception as e:
                logger.debug(f"[{trade.pair}] resting order {oid} already gone ({e})")

    @staticmethod
    def _balance(exchange):
        """Wallet balance for a close alert's footer, or None.

        Cosmetic only — an alert must still go out if the exchange cannot be
        reached, so every failure here is swallowed rather than raised.
        """
        try:
            if getattr(exchange, 'dry_run', False) or getattr(exchange, 'public_only', False):
                return None
            return exchange.get_wallet_balance()
        except Exception:
            return None

    def calc_pnl(self, trade, exit_price):
        """Net PnL including estimated taker fees on both legs.
        Without this, tiny 'wins' of $0.02-0.06 are actually net losses."""
        gross = ((exit_price - trade.entry_price) * trade.amount if trade.side == 'LONG'
                 else (trade.entry_price - exit_price) * trade.amount)
        fee_pct = self.config.get('taker_fee_percent', 0.05) / 100.0
        fees = (trade.entry_price + exit_price) * trade.amount * fee_pct
        return gross - fees

    def calculate_sl_tp_mr(self, side, entry_price, atr, ema_long):
        """Mean-reversion bracket: stop 1.5 ATR, target at the mean (EMA21),
        clamped to [1.2, 3.0] ATR. Matches the backtest-validated variant."""
        tp_dist = min(max(abs(ema_long - entry_price), 1.2 * atr), 3.0 * atr)
        if side == 'LONG':
            return entry_price - atr * 1.5, entry_price + tp_dist
        return entry_price + atr * 1.5, entry_price - tp_dist

    def calculate_sl_tp(self, side, entry_price, atr):
        sl_multiplier = self.config.get('stop_loss_atr_multiplier', 1.5)
        tp_multiplier = self.config.get('take_profit_atr_multiplier', 3.0)
        if side == 'LONG':
            stop_loss = entry_price - (atr * sl_multiplier)
            take_profit = entry_price + (atr * tp_multiplier)
        else:
            stop_loss = entry_price + (atr * sl_multiplier)
            take_profit = entry_price - (atr * tp_multiplier)
        return stop_loss, take_profit

    def manage_open_positions(self, exchange, db, latest_candles, strategy=None, notifier=None):
        open_trades = db.get_open_trades()
        for trade in open_trades:
            try:
                # NEW: if this trade has a resting exchange-side stop order, check
                # whether IT already filled (e.g. bot was down when price hit it).
                if trade.stop_order_id and not exchange.dry_run:
                    order = exchange.fetch_order_status(trade.stop_order_id, trade.pair)
                    if order:
                        order_status = order.get('status')
                        if order_status == 'closed':
                            # FILLED/FINISHED — stop triggered, position closed by exchange
                            actual_price = float(order.get('average') or order.get('price') or trade.stop_loss)
                            pnl = self.calc_pnl(trade, actual_price)
                            if strategy and pnl < 0: strategy.set_cooldown(trade.pair)
                            # The stop consumed the position; the take-profit
                            # is now orphaned and must not outlive it.
                            self.cancel_resting_orders(exchange, trade, skip=trade.stop_order_id)
                            closed = db.close_trade(trade.id, actual_price, pnl, reason="Stop Loss")
                            if notifier and closed: notifier.notify_trade_close(closed, pnl, "Stop Loss (exchange fill)", "LIVE", db=db, balance=self._balance(exchange))
                            logger.info(f"[{trade.pair}] Detected exchange-side stop fill. Closed in DB. PnL: ${pnl:.2f}")
                            continue  # done with this trade for this cycle
                        elif order_status == 'stale':
                            # Stop was removed (cancelled/expired) but position may still be open —
                            # clear stale stop_order_id so bot places a fresh one
                            logger.warning(f"[{trade.pair}] Algo stop {trade.stop_order_id} was cancelled/expired. Clearing stale ID.")
                            db.update_stop_loss(trade.id, trade.stop_loss, None)
                            trade.stop_order_id = None
                            # Don't continue — fall through to normal SL/TP checks

                # ATR comes from the candle; the PRICE must not.
                # fetch_ohlcv drops the unclosed candle, so a candle close is
                # up to a whole timeframe old — an hour on 1h candles. Checking
                # take-profit against that misses targets the market actually
                # reached. The stop-loss has an exchange-side order behind it;
                # take-profit does not, so it has to be checked against a live
                # price or it is not really being watched at all.
                if isinstance(latest_candles, dict):
                    candle = latest_candles.get(trade.pair)
                    current_atr = float(candle.get('atr', 0)) if candle is not None else 0.0
                    fallback_price = float(candle['close']) if candle is not None else None
                else:
                    current_atr = float(latest_candles.get('atr', 0))
                    fallback_price = float(latest_candles['close'])

                current_price = None
                try:
                    ticker = exchange.fetch_ticker(trade.pair)
                    if ticker and ticker.get('last'):
                        current_price = float(ticker['last'])
                except Exception as e:
                    logger.warning(f"[{trade.pair}] live price unavailable ({e}); using candle close")

                if current_price is None:
                    current_price = fallback_price
                if current_price is None:
                    # No price at all — leave the position alone this cycle
                    # rather than acting on a guess.
                    continue

                if self.config.get('use_trailing_stop', False) and current_atr > 0:
                    self._update_trailing_stop(exchange, db, trade, current_price, current_atr)

                if trade.side == 'LONG':
                    if trade.stop_loss and current_price <= trade.stop_loss:
                        self._close_position(exchange, db, trade, current_price, "Stop Loss", strategy, notifier)
                    elif trade.take_profit and current_price >= trade.take_profit:
                        self._close_position(exchange, db, trade, current_price, "Take Profit", strategy, notifier)
                elif trade.side == 'SHORT':
                    if trade.stop_loss and current_price >= trade.stop_loss:
                        self._close_position(exchange, db, trade, current_price, "Stop Loss", strategy, notifier)
                    elif trade.take_profit and current_price <= trade.take_profit:
                        self._close_position(exchange, db, trade, current_price, "Take Profit", strategy, notifier)
            except Exception as e:
                logger.error(f"[{trade.pair}] Error managing open position: {e}")
                continue

    def _update_trailing_stop(self, exchange, db, trade, current_price, current_atr):
        # Use the ATR captured at ENTRY, not the live ATR. Entries fire on
        # volume spikes when ATR is elevated; it contracts afterwards, which
        # shrank the activation/trail thresholds and caused $0.02 exits.
        atr = getattr(trade, 'entry_atr', None) or current_atr
        activation_atr = self.config.get('trailing_stop_activation_atr', 1.0)
        trail_distance_atr = self.config.get('trailing_stop_distance_atr', 0.75)
        be_activation_atr = self.config.get('breakeven_activation_atr', 0)
        be_buffer_atr = self.config.get('breakeven_buffer_atr', 0.1)
        new_stop = None

        if trade.side == 'LONG':
            profit_distance = current_price - trade.entry_price
            candidate = None
            if profit_distance >= (atr * activation_atr):
                candidate = current_price - (atr * trail_distance_atr)
            elif be_activation_atr and profit_distance >= (atr * be_activation_atr):
                # Breakeven stage: lock the trade risk-free (+ fee buffer)
                candidate = trade.entry_price + (atr * be_buffer_atr)
            if candidate is not None and (trade.stop_loss is None or candidate > trade.stop_loss):
                new_stop = candidate
        elif trade.side == 'SHORT':
            profit_distance = trade.entry_price - current_price
            candidate = None
            if profit_distance >= (atr * activation_atr):
                candidate = current_price + (atr * trail_distance_atr)
            elif be_activation_atr and profit_distance >= (atr * be_activation_atr):
                candidate = trade.entry_price - (atr * be_buffer_atr)
            if candidate is not None and (trade.stop_loss is None or candidate < trade.stop_loss):
                new_stop = candidate

        if new_stop is None:
            return

        old_sl_str = f"${trade.stop_loss:.2f}" if trade.stop_loss is not None else "None"
        logger.info(f"[{trade.pair}] Trailing stop: {old_sl_str} -> ${new_stop:.2f}")

        new_order_id = trade.stop_order_id
        if trade.stop_order_id and not exchange.dry_run:
            # cancel the old resting stop and replace it at the new price
            cancel_ok = exchange.cancel_order(trade.stop_order_id, trade.pair)
            
            if not cancel_ok:
                # Cancel failed — check if the stop order was already FILLED
                # (price hit stop while bot was between cycles)
                filled_order = exchange.fetch_order_status(trade.stop_order_id, trade.pair)
                if filled_order and filled_order.get('status') == 'closed':
                    actual_price = float(filled_order.get('average') or filled_order.get('price') or trade.stop_loss)
                    pnl = self.calc_pnl(trade, actual_price)
                    self.cancel_resting_orders(exchange, trade, skip=trade.stop_order_id)
                    closed = db.close_trade(trade.id, actual_price, pnl, reason="Trailing Stop")
                    logger.info(f"[{trade.pair}] Stop was already filled on exchange @ ${actual_price:.4f}. PnL: ${pnl:.2f}")
                    return
                # If fetch also failed, fall through to retry placement
            
            # Retry mechanism for placing the new trailing stop
            import time
            new_order_id = None
            for attempt in range(3):
                new_order_id = exchange.place_stop_loss_order(trade.pair, trade.side, trade.amount, new_stop)
                if new_order_id:
                    break
                logger.warning(f"[{trade.pair}] Trailing stop placement failed (attempt {attempt+1}/3). Retrying...")
                time.sleep(1)
            
            if not new_order_id:
                logger.critical(f"[{trade.pair}] CRITICAL: Could not replace trailing stop after 3 attempts. Emergency closing position.")
                # Prevent recursive closing by clearing stop_order_id in memory since it's already canceled
                trade.stop_order_id = None 
                self._close_position(exchange, db, trade, current_price, "Trailing Stop Fail-Safe", strategy=None, notifier=None)
                return

        db.update_stop_loss(trade.id, new_stop, new_order_id)

    def reconcile_open_trades(self, exchange, db, notifier=None, strategy=None):
        """Closes DB rows whose position no longer exists on the exchange.

        Drift happens whenever a position leaves the exchange without this
        process recording it — a restart at the wrong moment, an exchange-side
        fill, a manual close in the Binance app. Left alone the row stays OPEN
        for ever, blocks re-entry on that pair and corrupts the reports.
        """
        if exchange.dry_run:
            return 0
        open_trades = db.get_open_trades()
        if not open_trades:
            return 0
        try:
            live = {p['symbol'].replace('/', '').replace(':USDT', '')
                    for p in exchange.fetch_positions_cached()}
        except Exception as e:
            logger.error(f"reconcile: could not read positions: {e}")
            return 0

        fixed = 0
        for trade in open_trades:
            symbol = trade.pair.replace('/', '')
            if symbol in live:
                continue
            try:
                exit_price, pnl = self._realized_from_exchange(exchange, trade)
                # A loss found here is still a loss. Every other exit path
                # starts the cooldown; without this one a stop that filled
                # while the bot was between cycles would leave the pair free
                # to be re-entered immediately.
                if strategy and pnl < 0:
                    strategy.set_cooldown(trade.pair)
                reason = self._infer_exit_reason(trade, exit_price)
                closed = db.close_trade(trade.id, exit_price, pnl, reason=reason)
                if closed:
                    fixed += 1
                    logger.warning(f"[{trade.pair}] reconciled orphaned trade #{trade.id}: "
                                   f"exit ${exit_price:.6f}, PnL ${pnl:+.4f}")
                    if notifier:
                        notifier.notify_trade_close(closed, pnl, reason, "LIVE", db=db, balance=self._balance(exchange))
                self.cancel_resting_orders(exchange, trade)
            except Exception as e:
                logger.error(f"[{trade.pair}] reconcile failed for #{trade.id}: {e}")
        return fixed

    def _infer_exit_reason(self, trade, exit_price):
        """Name the exit by which resting level the fill landed on, so the
        history shows 'Take Profit' rather than a generic reconciliation note.
        A small tolerance absorbs normal slippage on the trigger."""
        try:
            tol = abs(trade.entry_price) * 0.002
            if trade.take_profit:
                if (trade.side == 'LONG' and exit_price >= trade.take_profit - tol) or \
                   (trade.side == 'SHORT' and exit_price <= trade.take_profit + tol):
                    return "Take Profit"
            if trade.stop_loss:
                if (trade.side == 'LONG' and exit_price <= trade.stop_loss + tol) or \
                   (trade.side == 'SHORT' and exit_price >= trade.stop_loss - tol):
                    return "Stop Loss"
        except Exception:
            pass
        return "Closed on exchange"

    def _realized_from_exchange(self, exchange, trade):
        """Best available exit price and net PnL for a position that closed
        without us seeing it. Falls back to the stop price if the exchange
        gives us nothing."""
        symbol = trade.pair.replace('/', '')
        since = None
        if trade.entry_time:
            # entry_time is naive UTC. A naive .timestamp() would be read as
            # LOCAL time (this host runs UTC+8), putting the window hours
            # early and sweeping in income from earlier trades on this symbol.
            entered = trade.entry_time
            if entered.tzinfo is None:
                entered = entered.replace(tzinfo=timezone.utc)
            since = int(entered.timestamp() * 1000) - 60_000
        try:
            fills = exchange.exchange.fetch_my_trades(
                trade.pair, since=since, limit=50)
            closing = 'sell' if trade.side == 'LONG' else 'buy'
            exits = [f for f in fills if f['side'] == closing]
            exit_price = float(exits[-1]['price']) if exits else float(trade.stop_loss or trade.entry_price)

            # Attribute income to THIS position only. Binance stamps each income
            # row with the tradeId that produced it, so matching on the fills
            # that belong to this trade avoids absorbing a previous trade's
            # commission or funding on the same symbol.
            fill_ids = {str(f.get('id')) for f in fills if f.get('id')}
            rows = exchange.exchange.fapiPrivateGetIncome(
                {'symbol': symbol, 'limit': 200, **({'startTime': since} if since else {})})
            wanted = ('REALIZED_PNL', 'COMMISSION', 'FUNDING_FEE')
            matched = [r for r in rows
                       if r.get('incomeType') in wanted
                       and (not r.get('tradeId') or str(r['tradeId']) in fill_ids)]
            net = sum(float(r['income']) for r in (matched or rows)
                      if r.get('incomeType') in wanted)
            return exit_price, round(net, 6)
        except Exception as e:
            logger.warning(f"[{trade.pair}] could not read realized PnL ({e}); using stop price")
            exit_price = float(trade.stop_loss or trade.entry_price)
            return exit_price, self.calc_pnl(trade, exit_price)

    def _close_position(self, exchange, db, trade, current_price, reason, strategy=None, notifier=None):
        """Returns True only if the position was actually closed and recorded."""
        pnl = self.calc_pnl(trade, current_price)
        if strategy and pnl < 0: strategy.set_cooldown(trade.pair)

        if exchange.dry_run:
            closed = db.close_trade(trade.id, current_price, pnl, reason=reason)
            if notifier and closed: notifier.notify_trade_close(closed, pnl, reason, "DRY RUN", db=db)
            emoji = "🟢" if pnl >= 0 else "🔴"
            logger.info(f"{emoji} [DRY RUN] Closed {trade.pair} {trade.side}. PnL: ${pnl:.2f} ({reason})")
            return bool(closed)

        try:
            # Cancel BOTH resting orders first. Leaving either behind can block
            # the close, and a surviving reduceOnly order would sit on the
            # exchange after the position is gone.
            # Both resting orders must go before the market close: one of them
            # holds margin that would make this order fail, and either could
            # outlive the position and hit the next trade on this symbol.
            self.cancel_resting_orders(exchange, trade)

            close_ccxt_side = 'sell' if trade.side == 'LONG' else 'buy'
            
            # Setup order params. reduceOnly is critical for Futures to prevent reversing positions
            params = {}
            if exchange.market_type == 'futures':
                params['reduceOnly'] = True
                
            order = exchange.exchange.create_order(trade.pair, 'market', close_ccxt_side, trade.amount, params=params)
            actual_price = float(order.get('average') or current_price)

            pnl = self.calc_pnl(trade, actual_price)
            closed = db.close_trade(trade.id, actual_price, pnl, reason=reason)

            if notifier and closed: notifier.notify_trade_close(closed, pnl, reason, "LIVE", db=db, balance=self._balance(exchange))
            emoji = "🟢" if pnl >= 0 else "🔴"
            logger.info(f"{emoji} Closed live {trade.pair} {trade.side}. PnL: ${pnl:.2f} ({reason})")
            return bool(closed)
        except Exception as e:
            logger.error(f"Failed to close {trade.pair} #{trade.id}: {e}")
            return False
