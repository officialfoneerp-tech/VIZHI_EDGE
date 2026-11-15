"""Telegram message composition.

Every alert the platform sends is built here and nowhere else. Keeping the
formatting in one module means a change to the house style lands on all six
surfaces (mean-reversion open/close, supply-demand live and paper, momentum
rebalance, daily report) instead of drifting apart the way six inline
f-strings do.

The card shape is deliberate. Telegram renders <pre> as a monospace block,
which is the only way to get columns to line up on a phone; labels are padded
to a fixed width so the eye can scan straight down the values. Everything a
person needs to judge the trade is on the card — result in money AND in R,
how long it was held, and where the account stands after it — because an
alert that forces you to open the dashboard has not really told you anything.

Lines are kept under ~32 characters: that is roughly what fits in Telegram's
monospace block on a phone before it wraps, and a wrapped column is worse
than no column.
"""

from datetime import datetime, timezone

# Box-drawing rule sized to the card body.
RULE = "─" * 28
LABEL_W = 10

STRATEGY_LABELS = {
    'mean_reversion': 'Mean Reversion',
    'momentum': 'Momentum',
    'supply_demand': 'Supply / Demand',
}


# --------------------------------------------------------------------------
# formatting primitives
# --------------------------------------------------------------------------

def esc(text) -> str:
    """Escape for Telegram HTML. Pair names are safe today, but an exchange
    error string reaching a message body is not."""
    return (str(text).replace('&', '&amp;')
                     .replace('<', '&lt;')
                     .replace('>', '&gt;'))


def fmt_price(value):
    """Price with enough decimals to actually be readable.

    Most traded pairs are sub-dollar — RUNE at 0.4177, 1000PEPE at 0.000012 —
    so a fixed 2-decimal format renders them as "0.42" and "0.00", useless on
    exactly the pairs the alert is most needed for.
    """
    if value is None:
        return "—"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "—"
    a = abs(v)
    if a >= 1000:
        return f"{v:,.2f}"
    if a >= 100:
        return f"{v:.2f}"
    if a >= 1:
        return f"{v:.4f}"
    if a >= 0.01:
        return f"{v:.5f}"
    return f"{v:.8f}".rstrip('0').rstrip('.')


def fmt_money(value, signed=True):
    """Money at 2dp, dropping to 4dp below a dollar.

    Real PnL on these account sizes is cents — rounding a −$0.0577 stop-out
    to "−$0.06" hides the scale people are actually trading at — but showing
    a $14.10 result as "$14.1000" beside it just looks broken. The dollar is
    the natural switch point, and it keeps every figure on one card reading
    the same way.
    """
    if value is None:
        return "—"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "—"
    sign = '+' if signed and v >= 0 else '-' if v < 0 else ''
    a = abs(v)
    if a >= 1000:
        return f"{sign}${a:,.2f}"
    if a >= 1 or a == 0:
        return f"{sign}${a:.2f}"
    # Sub-dollar: keep the precision only where there is something to keep.
    # $0.6500 and $0.65 carry the same information; $0.0577 does not survive
    # 2dp, so trailing zeros are trimmed down to a floor of two decimals.
    whole, _, frac = f"{a:.4f}".partition('.')
    frac = frac.rstrip('0').ljust(2, '0')
    return f"{sign}${whole}.{frac}"


def fmt_pct(value, signed=True, dp=2):
    if value is None:
        return "—"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "—"
    sign = '+' if signed and v >= 0 else ''
    return f"{sign}{v:.{dp}f}%"


def fmt_qty(value):
    if value is None:
        return "—"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "—"
    if v >= 1000:
        return f"{v:,.2f}"
    if v >= 1:
        return f"{v:.4f}".rstrip('0').rstrip('.')
    return f"{v:.6f}".rstrip('0').rstrip('.')


def fmt_duration(start, end=None):
    """Held-for, in the largest two units that matter."""
    if not start:
        return "—"
    start = _as_dt(start)
    end = _as_dt(end) if end else datetime.now(timezone.utc)
    if not start or not end:
        return "—"
    secs = max(0, int((end - start).total_seconds()))
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    if m:
        return f"{m}m {s}s" if s else f"{m}m"
    return f"{s}s"


def _as_dt(value):
    """DB timestamps are naive-UTC; ccxt and the engine work in aware UTC.
    Mixing the two raises, so everything is normalised to aware UTC here."""
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return None


def row(label, value):
    return f"{label:<{LABEL_W}}{value}"


def block(lines):
    """Wrap body rows in a monospace block, dropping any that came back empty
    so an absent stop does not leave a dangling label."""
    body = "\n".join(l for l in lines if l is not None)
    return f"<pre>{body}</pre>"


def stamp():
    return datetime.now(timezone.utc).strftime('%d %b %H:%M UTC')


# --------------------------------------------------------------------------
# shared pieces
# --------------------------------------------------------------------------

def strategy_label(strategy):
    return STRATEGY_LABELS.get(strategy or '', (strategy or 'Strategy').replace('_', ' ').title())


def subtitle(trade, mode, show_account=False, context=None):
    """The line under the headline: which strategy, real or simulated, whose.

    Real and paper must never be ambiguous in an alert — a person reading a
    green number on their phone has to know instantly whether that is money.
    """
    bits = [strategy_label(trade.get('strategy'))]
    if trade.get('is_paper'):
        bits.append('PAPER')
    else:
        bits.append((mode or 'LIVE').upper())
    if show_account:
        who = None
        if context and context.get('username'):
            who = context['username']
        elif trade.get('user_id'):
            who = f"user {trade['user_id']}"
        if who:
            bits.append(who)
    return f"<i>{esc(' - '.join(bits))}</i>"


def pct_move(entry, other, side):
    """Signed % move from entry, in the direction of the trade."""
    try:
        entry = float(entry)
        other = float(other)
    except (TypeError, ValueError):
        return None
    if not entry:
        return None
    direction = -1.0 if str(side).upper() == 'SHORT' else 1.0
    return (other - entry) / entry * 100.0 * direction


def r_multiple(trade, exit_price):
    """Result in units of the risk taken.

    This is the only figure comparable across pairs and account sizes, which
    is why it is on every close card. It needs the ORIGINAL stop: on the
    mean-reversion path `stop_loss` is overwritten by trailing, so a trailed
    row understates its own risk and the ratio is discarded rather than shown
    wrong.
    """
    try:
        entry = float(trade.get('entry_price'))
        stop = float(trade.get('stop_loss'))
        exit_price = float(exit_price)
    except (TypeError, ValueError):
        return None
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    direction = -1.0 if str(trade.get('side', '')).upper() == 'SHORT' else 1.0
    return (exit_price - entry) * direction / risk


# What the engine's own protection result means on a card. The card may only
# claim what the exchange CONFIRMED: `protect()` returns 'ok' solely after the
# stop and target were read back from the exchange, so every other state is
# reported as the doubt it is. Values are fixed text — an exchange's own error
# payload must never reach a message body.
PROTECTION_TEXT = {
    'ok': '✅ SL + TP',
    'tp_failed': '⚠️ SL only, TP retry',
    'tp_unverified': '⚠️ SL ok, TP unsure',
    'sl_unverified': '⚠️ SL unverified',
    'sl_failed': '🚨 NONE — closed',
}


def protection_text(state):
    """Fixed sentence for a protection state, or None when there is none."""
    if not state:
        return None
    return PROTECTION_TEXT.get(str(state)) or '⚠️ unconfirmed'


def account_rows(context):
    """The 'where does this leave me' footer.

    `context` is optional everywhere — an alert must still send if the
    account summary could not be read.
    """
    if not context:
        return []
    out = [RULE]
    wins = context.get('today_wins')
    losses = context.get('today_losses')
    if wins is not None and losses is not None:
        record = f"{wins}W / {losses}L"
        today = context.get('today_pnl')
        if today is not None:
            record = f"{record}  {fmt_money(today)}"
        out.append(row('Today', record))
    if context.get('balance') is not None:
        out.append(row(context.get('balance_label', 'Balance'),
                       fmt_money(context['balance'], signed=False)))
    return out if len(out) > 1 else []


# --------------------------------------------------------------------------
# trade cards
# --------------------------------------------------------------------------

def trade_open(trade, mode='LIVE', context=None, show_account=False, is_global=False,
               exchange=None, leverage=None, order_id=None, protection=None):
    """`exchange` is the venue LABEL ('Binance' / 'Gate.io'), resolved by the
    caller from the runtime that placed the order — never inferred here. It and
    the other three are omitted from the card when not supplied, so a paper
    trade (which has no venue, leverage or order) keeps exactly the shape it
    had before these fields existed."""
    side = str(trade.get('side', '')).upper()
    arrow = '🟩 <b>LONG' if side == 'LONG' else '🟥 <b>SHORT'
    pair = esc(trade.get('pair', '?'))

    entry = trade.get('entry_price')
    stop = trade.get('stop_loss')
    target = trade.get('take_profit')
    amount = trade.get('amount')

    lines = []
    if exchange:
        lines.append(row('Exchange', esc(exchange)))
    lines.append(row('Entry', fmt_price(entry)))

    if stop is not None:
        lines.append(row('Stop', f"{fmt_price(stop)}  {fmt_pct(pct_move(entry, stop, side))}"))
    if target is not None:
        lines.append(row('Target', f"{fmt_price(target)}  {fmt_pct(pct_move(entry, target, side))}"))

    if not is_global:
        if amount and entry:
            try:
                notional = float(amount) * float(entry)
                lines.append(row('Size', f"{fmt_qty(amount)}  ({fmt_money(notional, signed=False)})"))
            except (TypeError, ValueError):
                pass

        # Risk in money and the reward:risk ratio — what the trade actually costs
        # if it is wrong, which is the number that decides whether to worry.
        if stop is not None and amount:
            try:
                risk_usd = abs(float(entry) - float(stop)) * float(amount)
                lines.append(row('Risk', fmt_money(risk_usd, signed=False)))
            except (TypeError, ValueError):
                pass
                
    if stop is not None and target is not None:
        try:
            rr = abs(float(target) - float(entry)) / abs(float(entry) - float(stop))
            lines.append(row('R:R', f"1 : {rr:.2f}"))
        except (TypeError, ValueError, ZeroDivisionError):
            pass

    if leverage:
        try:
            lines.append(row('Leverage', f"{float(leverage):g}x"))
        except (TypeError, ValueError):
            pass
    if order_id:
        lines.append(row('Order', esc(order_id)[:24]))
    guard = protection_text(protection)
    if guard:
        lines.append(row('Protected', guard))

    if not is_global:
        lines += account_rows(context)

    return (f"{arrow} OPENED</b>\n"
            f"<b>{pair}</b>\n"
            f"{subtitle(trade, mode, show_account, context)}\n"
            f"{block(lines)}"
            f"<i>{stamp()}</i>")


def trade_close(trade, pnl, reason, mode='LIVE', context=None, show_account=False,
                is_global=False, exchange=None, fee=None, order_id=None):
    """`exchange` is the venue LABEL, as in `trade_open`. `fee` falls back to
    the row's own `fees`; `order_id` is the protective order that closed the
    position where one applies. All three are omitted when absent."""
    try:
        pnl_f = float(pnl)
    except (TypeError, ValueError):
        pnl_f = 0.0
    win = pnl_f >= 0
    mark = '🟢' if win else '🔴'
    pair = esc(trade.get('pair', '?'))
    side = str(trade.get('side', '')).upper()

    entry = trade.get('entry_price')
    exit_price = trade.get('exit_price')

    lines = []
    if exchange:
        lines.append(row('Exchange', esc(exchange)))
    lines += [
        row('Side', side or '—'),
        row('Entry', fmt_price(entry)),
        row('Exit', fmt_price(exit_price)),
    ]

    move = pct_move(entry, exit_price, side)
    if move is not None:
        lines.append(row('Move', fmt_pct(move)))

    if not is_global:
        lines.append(RULE)
        lines.append(row('Net PnL', fmt_money(pnl_f)))

        # PnL against the money committed, which is how a person reads a result —
        # not against the whole account, which flatters a small position.
        if entry and trade.get('amount'):
            try:
                notional = float(entry) * float(trade['amount'])
                if notional:
                    lines.append(row('On size', fmt_pct(pnl_f / notional * 100.0)))
            except (TypeError, ValueError):
                pass

        # What the round trip cost in fees. The PnL above is already net of
        # them; this says how much of the move went to the exchange.
        charged = fee if fee is not None else trade.get('fees')
        if charged not in (None, ''):
            try:
                lines.append(row('Fee', fmt_money(abs(float(charged)), signed=False)))
            except (TypeError, ValueError):
                pass

    r = r_multiple(trade, exit_price)
    if r is not None and -10 < r < 10:
        lines.append(row('R', f"{r:+.2f} R"))

    held = fmt_duration(trade.get('entry_time'), trade.get('exit_time'))
    if held != "—":
        lines.append(row('Held', held))

    if order_id:
        lines.append(row('Order', esc(order_id)[:24]))

    if not is_global:
        lines += account_rows(context)

    pnl_header = f"   {fmt_money(pnl_f)}" if not is_global else ""
    return (f"{mark}  <b>{esc((reason or 'CLOSED').upper())}</b>\n"
            f"<b>{pair}</b>{pnl_header}\n"
            f"{subtitle(trade, mode, show_account, context)}\n"
            f"{block(lines)}"
            f"<i>{stamp()}</i>")


# --------------------------------------------------------------------------
# strategy cycle cards
# --------------------------------------------------------------------------

def momentum_rebalance(user_id, target, closed, opened, per_leg=None,
                       paper=True, equity=None, closed_pnl=None, show_account=False, username=None):
    """Momentum trades a basket on a clock, so the useful alert is the whole
    book after the rebalance rather than one leg at a time."""
    tag = 'PAPER' if paper else 'LIVE'
    lines = []

    if closed:
        lines.append('CLOSED')
        for pair in closed:
            pnl = (closed_pnl or {}).get(pair)
            lines.append(f"  {esc(pair.replace('/USDT', '')):<8}"
                         f"{fmt_money(pnl) if pnl is not None else '—'}")
        lines.append(RULE)

    lines.append('HOLDING')
    if target:
        for pair in target:
            lines.append(f"  {esc(pair.replace('/USDT', '')):<8}"
                         f"{fmt_money(per_leg, signed=False) if per_leg else ''}".rstrip())
    else:
        lines.append('  — nothing —')

    if opened:
        lines.append(RULE)
        lines.append(f"Opened    {esc(', '.join(p.replace('/USDT', '') for p in opened))}")

    if equity is not None:
        lines.append(RULE)
        lines.append(row('Equity', fmt_money(equity, signed=False)))

    who = ""
    if show_account:
        if username:
            who = username
        else:
            who = f"user {user_id}"
        who = f" - {who}"

    total = None
    if closed_pnl:
        total = sum(v for v in closed_pnl.values() if v is not None)

    head = "🔁  <b>MOMENTUM REBALANCE</b>"
    if total is not None:
        head += f"   {fmt_money(total)}"
    return (f"{head}\n"
            f"<i>Momentum - {tag}{esc(who)}</i>\n"
            f"{block(lines)}"
            f"<i>{stamp()}</i>")


def sd_cycle(user_id, placed=None, filled=None, paper=False, show_account=False, username=None):
    """Supply/Demand rests limit orders at a zone and waits, so 'an order is
    now waiting' and 'an order filled' are different events and the alert has
    to distinguish them — a resting order is not a position."""
    tag = 'PAPER' if paper else 'LIVE'
    lines = []
    if filled:
        lines.append('FILLED')
        for pair in filled:
            lines.append(f"  {esc(pair)}")
    if placed:
        if lines:
            lines.append(RULE)
        lines.append('RESTING AT ZONE')
        for pair in placed:
            lines.append(f"  {esc(pair)}")
    if not lines:
        return None
    who = ""
    if show_account:
        if username:
            who = f" - {username}"
        else:
            who = f" - user {user_id}"
    return (f"📐  <b>SUPPLY / DEMAND</b>\n"
            f"<i>Zone orders - {tag}{esc(who)}</i>\n"
            f"{block(lines)}"
            f"<i>{stamp()}</i>")


# --------------------------------------------------------------------------
# reports
# --------------------------------------------------------------------------

def daily_report(stats, title=None, show_account=False):
    """End-of-day card.

    `stats` is whatever the caller could compute; every row is optional, so a
    track with no closed trades still produces a sensible card instead of a
    row of dashes.
    """
    trades = stats.get('trades', 0)
    wins = stats.get('wins', 0)
    losses = stats.get('losses', 0)
    pnl = stats.get('pnl')

    lines = [row('Trades', str(trades))]
    if trades:
        wr = wins / trades * 100.0
        # 1dp unless it lands whole — "17%" for 1 of 6 is a rounding that
        # matters when the whole point of the card is an honest record.
        shown = f"{wr:.0f}%" if abs(wr - round(wr)) < 0.05 else f"{wr:.1f}%"
        lines.append(row('Win rate', f"{shown}   ({wins}W / {losses}L)"))
    lines.append(RULE)
    lines.append(row('Net PnL', fmt_money(pnl)))
    if stats.get('pnl_pct') is not None:
        lines.append(row('Return', fmt_pct(stats['pnl_pct'])))
    if stats.get('avg_r') is not None:
        lines.append(row('Avg R', f"{stats['avg_r']:+.3f} R"))

    if stats.get('best'):
        pair, amount = stats['best']
        lines.append(RULE)
        lines.append(row('Best', f"{esc(pair.replace('/USDT', ''))}  {fmt_money(amount)}"))
    if stats.get('worst'):
        pair, amount = stats['worst']
        lines.append(row('Worst', f"{esc(pair.replace('/USDT', ''))}  {fmt_money(amount)}"))

    if stats.get('equity') is not None or stats.get('open_count'):
        lines.append(RULE)
    if stats.get('equity') is not None:
        lines.append(row(stats.get('equity_label', 'Equity'),
                         fmt_money(stats['equity'], signed=False)))
    if stats.get('total_pct') is not None:
        lines.append(row('All time', fmt_pct(stats['total_pct'])))
    if stats.get('drawdown') is not None:
        lines.append(row('Drawdown', f"-{abs(float(stats['drawdown'])):.1f}%"))
    if stats.get('open_count'):
        lines.append(row('Open now', str(stats['open_count'])))

    heading = title or datetime.now(timezone.utc).strftime('%d %b %Y')
    sub = [strategy_label(stats.get('strategy'))] if stats.get('strategy') else []
    sub.append('PAPER' if stats.get('paper') else 'REAL MONEY')
    if show_account and stats.get('user_id'):
        sub.append(f"user {stats['user_id']}")

    # A day with no trades is neither up nor down — a green arrow on it would
    # read as a gain that never happened.
    mark = '📊'
    if trades and pnl is not None:
        try:
            mark = '📈' if float(pnl) >= 0 else '📉'
        except (TypeError, ValueError):
            pass

    return (f"{mark}  <b>DAILY REPORT</b>\n"
            f"<b>{esc(heading)}</b>\n"
            f"<i>{esc(' · '.join(sub))}</i>\n"
            f"{block(lines)}"
            f"<i>{stamp()}</i>")


def open_book(positions, equity=None, unrealised=None, title='OPEN POSITIONS'):
    """On-demand snapshot of what is live right now."""
    lines = []
    if not positions:
        lines.append('  — nothing open —')
    for p in positions:
        pair = esc(str(p.get('pair', '?')).replace('/USDT', ''))
        side = 'L' if str(p.get('side', '')).upper() == 'LONG' else 'S'
        pnl = p.get('pnl')
        lines.append(f"{pair:<9}{side}  {fmt_money(pnl) if pnl is not None else '—'}")
        pct = p.get('pnl_pct')
        if pct is not None:
            lines.append(f"  {fmt_price(p.get('entry_price'))} → "
                         f"{fmt_price(p.get('price'))}  {fmt_pct(pct)}")
        elif p.get('entry_price') is not None:
            lines.append(f"  entry {fmt_price(p.get('entry_price'))}")
        # A price already through the bracket will be booked at that level on
        # the candle close — say so, rather than showing a number as if the
        # position were still running.
        if p.get('pending'):
            lines.append(f"  {esc(p['pending'])} pending at candle close")
    if unrealised is not None or equity is not None:
        lines.append(RULE)
    if unrealised is not None:
        lines.append(row('Unreal.', fmt_money(unrealised)))
    if equity is not None:
        lines.append(row('Equity', fmt_money(equity, signed=False)))
    return (f"📋  <b>{esc(title)}</b>\n"
            f"{block(lines)}"
            f"<i>{stamp()}</i>")


def status_card(rows, title='BOT STATUS'):
    lines = [row(k, v) for k, v in rows]
    return (f"🤖  <b>{esc(title)}</b>\n"
            f"{block(lines)}"
            f"<i>{stamp()}</i>")


def alert(message, level='warning'):
    """Operational alerts — untracked position, engine problem, kill switch."""
    marks = {'warning': '⚠️', 'critical': '🚨', 'info': 'ℹ️', 'ok': '✅'}
    return f"{marks.get(level, '⚠️')}  <b>{esc(message)}</b>\n<i>{stamp()}</i>"

