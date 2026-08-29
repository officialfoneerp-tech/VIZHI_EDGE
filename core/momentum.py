"""Cross-sectional momentum — a portfolio strategy, not a signal strategy.

Every `hold_hours`, rank the whole universe by its trailing `lookback_hours`
return, hold the strongest `basket_size` coins long, and drop everything else.
It never asks whether a coin is cheap or extended, only how it ranks against
its peers, which is why it kept working in the backtest through both a rising
and a falling market where mean reversion did not.

Validated (lab.py, 120-day in-sample + 120-day out-of-sample, both windows,
70-pair and 202-pair universes, with and without newly-listed coins):
top2 long-only compounded $9.93 -> $57.47 in-sample and $9.93 -> $21.88
out-of-sample, worst drawdown -74.5% / -29.4%.

Two things that were NOT settled by any backtest, and are the reason this
runs in paper mode first:
  * delisting bias — coins that died are absent from today's market list, so
    a backtest can never buy one on its way to zero;
  * the drawdown above is survivable on paper and quite different to sit
    through with real money.

The backtested rule holds for a fixed clock with no stop-loss. Adding a stop
would be a different strategy to the one that was tested, so this does not
add one — which also means position size, not a stop, is the only risk
control here.
"""
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

TAKER_FEE = 0.0005      # per leg, matches the fee assumption in lab.py


class MomentumPortfolio:
    def __init__(self, config):
        m = (config or {}).get('momentum', {}) or {}
        self.lookback_hours = int(m.get('lookback_hours', 72))
        self.hold_hours = int(m.get('hold_hours', 24))
        self.basket_size = int(m.get('basket_size', 2))
        # Ranking a handful of coins is not a cross-sectional bet. If the
        # market fetch degraded this cycle, skip the rebalance rather than
        # rank whatever happened to arrive.
        self.min_candidates = int(m.get('min_candidates', 30))
        # A paper run is not limited by a real wallet, and sizing it off one
        # that holds $0.47 would produce 23-cent positions that say nothing
        # about how the strategy behaves. This is the notional stake a paper
        # account starts from; realised paper PnL then compounds on top, so
        # the growth and the drawdown are both visible.
        self.paper_start_equity = float(m.get('paper_start_equity', 100.0))
        # Weighting. Equal weight is what the original backtest used; inverse
        # volatility beat it in ALL SEVEN out-of-sample stress tests
        # (universe halves, window halves, fee x2 and x4) — see `lab.py
        # momup`. It also has a mechanism rather than just a number: with two
        # names at equal weight one wild coin decides the book, which is
        # exactly what happened on day two of the paper run when TUT fell
        # 42.3% and halved it.
        self.weighting = str(m.get('weighting', 'inverse_volatility'))
        self.vol_lookback = int(m.get('vol_lookback_hours', 72))

    # ------------------------------------------------------------- ranking

    def scores(self, market):
        """pair -> trailing return over the lookback window."""
        out = {}
        for pair, m in market.items():
            df = m.get('df')
            if df is None or len(df) < self.lookback_hours + 1:
                continue
            try:
                then = float(df['close'].iloc[-1 - self.lookback_hours])
                now = float(df['close'].iloc[-1])
            except (IndexError, ValueError, TypeError):
                continue
            if then > 0 and now > 0:
                out[pair] = now / then - 1.0
        return out

    def target_basket(self, market):
        """The pairs that should be held after this rebalance, or None if the
        universe is too thin to rank honestly."""
        s = self.scores(market)
        if len(s) < self.min_candidates:
            logger.warning(
                f"[momentum] only {len(s)} rankable pairs "
                f"(need {self.min_candidates}) — skipping this rebalance")
            return None
        ranked = sorted(s.items(), key=lambda kv: kv[1])
        return [p for p, _ in ranked[-self.basket_size:]]

    def weights(self, target, market):
        """How much of the equity each leg gets. Sums to 1.

        Inverse volatility: a leg's share is proportional to 1/σ of its own
        recent hourly returns, so a coin that moves twice as much gets half
        the money and both legs contribute roughly equally to the risk.
        Falls back to equal weight the moment any leg's volatility cannot be
        measured — a half-weighted basket is not the strategy that was
        validated, and guessing at the missing one would be worse than
        weighting them all the same.
        """
        equal = {p: 1.0 / len(target) for p in target} if target else {}
        if self.weighting != 'inverse_volatility' or not target:
            return equal

        inv = {}
        for pair in target:
            df = (market.get(pair) or {}).get('df')
            if df is None or len(df) < self.vol_lookback + 2:
                return equal
            try:
                rets = df['close'].astype(float).pct_change().tail(self.vol_lookback)
                sd = float(rets.std())
            except (ValueError, TypeError, KeyError):
                return equal
            if not sd or sd <= 0 or sd != sd:      # zero, None or NaN
                return equal
            inv[pair] = 1.0 / sd

        total = sum(inv.values())
        if total <= 0:
            return equal
        return {p: v / total for p, v in inv.items()}

    # -------------------------------------------------------------- clock

    def due(self, last_iso, now=None):
        """Is a rebalance due? First run (no recorded rebalance) is due."""
        now = now or datetime.now(timezone.utc)
        if not last_iso:
            return True
        try:
            last = datetime.fromisoformat(last_iso)
        except (TypeError, ValueError):
            return True
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        return (now - last).total_seconds() >= self.hold_hours * 3600


def _exit_fill_price(exchange, trade):
    """Where a leg that left the exchange without us actually closed.

    Reads the most recent fill on the closing side. Returns None when it
    cannot be established, so the caller falls back to a current price rather
    than recording a number invented here.
    """
    try:
        closing = 'sell' if (trade.side or 'LONG').upper() == 'LONG' else 'buy'
        fills = exchange.exchange.fetch_my_trades(trade.pair, limit=20) or []
        outs = [f for f in fills if f.get('side') == closing and f.get('price')]
        if outs:
            return float(outs[-1]['price'])
    except Exception as e:
        logger.debug(f"[{trade.pair}] could not read the closing fill: {e}")
    return None


def _min_step_usd(exchange, pair, price):
    """Dollar value of the smallest tradeable increment, or None if unknown.

    Separate from the minimum notional and easy to miss: an expensive coin's
    step can dwarf a small position. Proved live on 2026-08-27 — a $6 BTC
    order was refused because 0.001 BTC is about $79.
    """
    try:
        m = exchange.exchange.market(f"{pair}:USDT")
    except Exception:
        try:
            m = exchange.exchange.market(pair)
        except Exception:
            return None
    try:
        step = float(((m.get('limits') or {}).get('amount') or {}).get('min') or 0)
    except (TypeError, ValueError):
        return None
    return step * price if step > 0 else None


def _price(market, pair, exchange=None):
    """Best available price for `pair`.

    market[pair]['price'] is the last CLOSED candle, which on 1h data is up to
    an hour stale — enough to misprice a paper fill badly on a fast mover. Ask
    the exchange for a live ticker first and fall back to the candle only if
    that fails. This is read-only even in paper mode; it never places an order.
    """
    if exchange is not None:
        try:
            t = exchange.fetch_ticker(pair) or {}
            px = t.get('last') or t.get('close')
            if px and float(px) > 0:
                return float(px)
        except Exception as e:
            logger.debug(f"[momentum] live ticker for {pair} failed ({e}); "
                         f"falling back to the candle close")
    m = market.get(pair)
    try:
        return float(m['price']) if m and m.get('price') else None
    except (TypeError, ValueError):
        return None


def rebalance(portfolio, user_id, db, market, equity, paper=True,
              exchange=None, notifier=None, close_only=False,
              min_notional=5.0):
    """Move the book to the target basket. Returns a summary dict.

    `paper=True` simulates fills at the current candle close and records them
    with is_paper set; nothing is sent to the exchange. `paper=False` requires
    `exchange` and places real market orders.
    """
    if not paper:
        # Phase 1 is paper only. ExchangeHandler has no market-buy or
        # close-position entry point yet, so a live rebalance would die
        # halfway through with an AttributeError — after closing legs and
        # before opening any. Refuse up front instead of leaving the book
        # in a state nobody chose.
        missing = [m for m in ('execute_market_buy', 'close_position')
                   if not hasattr(exchange, m)]
        if missing:
            logger.error(
                f"[user {user_id}][momentum] LIVE rebalance refused — "
                f"ExchangeHandler is missing {missing}. Staying in paper mode.")
            return {'skipped': f'live path not built ({", ".join(missing)})'}

    if close_only:
        # Used when the account may no longer open positions — a stopped bot,
        # a lapsed subscription, a paused platform. The book still has to be
        # wound down: leaving it open would mean positions nobody rebalances
        # and DB rows that never record an exit.
        target = []
    else:
        target = portfolio.target_basket(market)
        if target is None:
            return {'skipped': 'not enough rankable pairs'}

    # Only this run's own book: a paper run must never see, price or close a
    # real position, and vice versa.
    # include_paper is required here: get_open_trades hides simulated rows by
    # default, because every other caller is deciding something about a real
    # exchange position. This is the one place that owns them.
    held = [t for t in db.get_open_trades(user_id=user_id, include_paper=True)
            if getattr(t, 'strategy', None) == 'momentum'
            and bool(getattr(t, 'is_paper', False)) == bool(paper)]

    closed, opened, errors = [], [], []
    # Per-leg results, so the rebalance alert can say what each name actually
    # made rather than only which names changed.
    closed_pnl = {}

    # What the exchange actually holds. A leg can leave without the bot doing
    # it — closed by hand in the Binance app, or liquidated — and then
    # `close_position` is rejected with -2022 ReduceOnly, the row is left OPEN
    # and NOTHING ever settles it: the next rebalance fails the same way, the
    # row keeps a max_open slot for ever, and the dashboard goes on quoting a
    # live price against a position that does not exist. (Mean reversion has
    # `reconcile_open_trades` and supply/demand reconciles at the top of
    # `run_live`; momentum had no equivalent.)
    #
    # `None` means the position list could not be read. That is NOT the same
    # as "no positions" — reconciling on an unreadable exchange would close
    # every row on a network blip — so nothing is settled in that case.
    live_positions = None
    if not paper:
        try:
            live_positions = {}
            for p in exchange.fetch_positions_cached(30) or []:
                if float(p.get('contracts') or 0):
                    live_positions[str(p.get('symbol', '')).split(':')[0]] = p
        except Exception as e:
            live_positions = None
            errors.append(f'could not read positions, skipped reconcile: {e}')

    # Every leg is closed and the whole basket re-entered at equal weight,
    # including names that are staying. That is what the backtest measured —
    # it charged a full round trip on the basket every period and re-weighted
    # from the current equity each time. Holding a winner across rebalances
    # without resizing would quietly drift the book away from the strategy
    # that was actually validated.
    for t in held:
        px = _price(market, t.pair, exchange)
        if px is None:
            errors.append(f'{t.pair}: no price, left open')
            continue
        try:
            if not paper:
                if live_positions is not None and t.pair not in live_positions:
                    # Already gone from the exchange. Settle the row at the
                    # price it actually left at — a manual close or a
                    # liquidation happens wherever it happens, not at the
                    # current mark — and never send an order for it.
                    exit_px = _exit_fill_price(exchange, t) or px
                    d = 1.0 if (t.side or 'LONG').upper() == 'LONG' else -1.0
                    gross = (exit_px - t.entry_price) * t.amount * d
                    fees = (t.entry_price + exit_px) * t.amount * TAKER_FEE
                    db.close_trade(t.id, exit_px, gross - fees,
                                   'Closed outside the bot')
                    closed.append(t.pair)
                    closed_pnl[t.pair] = gross - fees
                    logger.warning(
                        f"[user {user_id}][momentum] {t.pair} had already left "
                        f"the exchange — reconciled at {exit_px:.6g}, "
                        f"PnL ${gross - fees:+.4f}")
                    continue
                if not exchange.close_position(t.pair, t.side, t.amount):
                    errors.append(f'{t.pair}: close failed, left open')
                    continue
            direction = 1.0 if (t.side or 'LONG').upper() == 'LONG' else -1.0
            gross = (px - t.entry_price) * t.amount * direction
            fees = (t.entry_price + px) * t.amount * TAKER_FEE
            db.close_trade(t.id, px, gross - fees, 'Rebalance')
            closed.append(t.pair)
            closed_pnl[t.pair] = gross - fees
        except Exception as e:
            errors.append(f'{t.pair}: {e}')

    # Sized off the equity passed in, not off what happens to be left after
    # the closes, so the weights mean what they say.
    weights = portfolio.weights(target, market)
    if weights and len(set(round(w, 6) for w in weights.values())) > 1:
        logger.info(f"[user {user_id}][momentum] weights " + ", ".join(
            f"{p.replace('/USDT', '')} {w:.0%}" for p, w in weights.items()))
    # Still reported for the alert and the minimum-size messages: with equal
    # weight it is the per-leg budget, and with inverse volatility it is the
    # average one.
    per_leg = equity / portfolio.basket_size if portfolio.basket_size else 0.0

    # All of the basket, or none of it. Under equal weight every leg cleared
    # or failed the exchange minimum together, so a partial basket could not
    # happen. Inverse volatility breaks that: the most volatile name gets the
    # smallest share and can fall under the floor on its own, which would
    # leave a ONE-leg book — and top1 is not a smaller version of this
    # strategy, it is a different and much worse one (it compounds to a loss
    # out-of-sample with a -97.6% in-sample drawdown). Better to sit out a
    # rebalance and say why.
    if not paper and target:
        blocked = []
        for pair in target:
            px = _price(market, pair, exchange)
            budget = equity * weights.get(pair, 0.0)
            if px is None or px <= 0:
                continue
            if budget < min_notional:
                blocked.append(f'{pair} ${budget:.2f} < ${min_notional:.2f} minimum')
                continue
            step_usd = _min_step_usd(exchange, pair, px)
            if step_usd and budget < step_usd:
                blocked.append(f'{pair} ${budget:.2f} < ${step_usd:.2f} smallest step')
        if blocked:
            msg = (f'basket not opened — {len(blocked)} of {len(target)} legs are '
                   f'below an exchange floor on a ${equity:.2f} balance '
                   f'({"; ".join(blocked)}). Opening only the affordable legs '
                   f'would be a different strategy, so none were opened.')
            errors.append(msg)
            logger.warning(f"[user {user_id}][momentum] {msg}")
            target = []

    for pair in target:
        px = _price(market, pair, exchange)
        leg_budget = equity * weights.get(pair, 0.0)
        if px is None or px <= 0 or leg_budget <= 0:
            errors.append(f'{pair}: no price or no equity')
            continue
        amount = leg_budget / px
        try:
            if not paper:
                # Binance rejects anything under its minimum notional. Say so
                # plainly here rather than letting every leg come back as an
                # opaque exchange error — at a small balance split across the
                # basket this is the FIRST thing that goes wrong. Checked
                # against THIS leg's budget, which under inverse-volatility
                # weighting is not the same for every leg: the most volatile
                # name gets the smallest share and hits the floor first.
                if leg_budget < min_notional:
                    errors.append(
                        f'{pair}: ${leg_budget:.2f} allocated to this position is '
                        f'below the ${min_notional:.2f} exchange minimum — a '
                        f'${equity:.2f} balance cannot be split '
                        f'{portfolio.basket_size} ways')
                    continue
                # Minimum notional is not the only floor. Each market also has
                # a step size, and on an expensive coin one step can be worth
                # far more than the leg: BTC's is 0.001, which is ~$79. The
                # order would simply be refused, so say which limit was hit.
                step_usd = _min_step_usd(exchange, pair, px)
                if step_usd and leg_budget < step_usd:
                    errors.append(
                        f'{pair}: the smallest tradeable size is ${step_usd:.2f} '
                        f'(step {step_usd / px:.6g}), more than the ${leg_budget:.2f} '
                        f'allocated to this position')
                    continue
                order = exchange.execute_market_buy(pair, amount)
                if not order:
                    errors.append(f'{pair}: entry rejected')
                    continue
                amount = float(order.get('filled') or amount)
                px = float(order.get('average') or px)
            trade = db.log_trade({
                'user_id': user_id, 'pair': pair, 'side': 'LONG',
                'amount': amount, 'entry_price': px,
                'strategy': 'momentum', 'is_paper': paper,
            })
            if trade:
                opened.append(pair)
        except Exception as e:
            errors.append(f'{pair}: {e}')

    tag = 'PAPER' if paper else 'LIVE'
    logger.info(
        f"[user {user_id}][momentum {tag}] rebalanced -> {target} "
        f"(closed {closed or 'none'}, opened {opened or 'none'})")
    if errors:
        logger.warning(f"[user {user_id}][momentum] rebalance problems: {errors}")

    if notifier and (closed or opened):
        notifier.notify_momentum(db, user_id, target, closed, opened,
                                 per_leg=per_leg, paper=paper, equity=equity,
                                 closed_pnl=closed_pnl)

    return {'target': target, 'closed': closed, 'opened': opened,
            'errors': errors, 'per_leg': per_leg, 'closed_pnl': closed_pnl}
