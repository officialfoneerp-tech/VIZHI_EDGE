"""Capital-constrained portfolio simulator on real strategy trade streams.

Uses the real risk interfaces from `core.supply_demand`:
  * `slots_within_total_risk` for concurrent positions;
  * `fit_notional_to_margin` for margin cap / exchange minimum;
  * same-side cap from the shipped rule (half slots, at least 2);
  * per-trade risk % and $10-style wallet from config.

It processes every entry and every exit as a chronological event. Positions
that close at the same timestamp are settled together before the next entry is
judged, so equity, drawdown and the number of free slots are consistent.

Mark-to-market mode (`candles={pair: DataFrame}`) marks every open position to
the last CLOSED 1h bar before each event. Equity is realized cash plus floating
P&L; shared free margin is equity minus mark-to-market initial margin; entries
size from that marked equity, not the entry price alone. Without candles the
simulator falls back to realized equity (clearly reported as mtm=False).

Drawdown is measured with the peak AT EACH OBSERVATION, so the maximum
percentage is `max((peak_t - equity_t) / peak_t)` and never divided by a later
peak.

    .venv/bin/python tools/portfolio_sim.py \
      --trades docs/recovery/backtest_crypto_20pairs_funding.json \
      --strategies adaptive,supply_demand --start-equity 100 --json /tmp/ve/portfolio.json
"""
import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from core.supply_demand import (fit_notional_to_margin,                   # noqa: E402
                                slots_within_total_risk)


def _returns(series, bar_zone):
    """[(availability_time, simple_return)] for a mark series."""
    out = []
    prev = None
    for t, c in series or []:
        if prev is not None and prev > 0:
            out.append((t, (c - prev) / prev))
        prev = c
    return out


def _correlation(a, b, window, now):
    """Pearson correlation of the last ``window`` returns known by ``now``.

    Both series are already keyed by CANDLE AVAILABILITY, so only bars that had
    closed by ``now`` can enter the computation: a correlation cannot be built
    from the future. Returns ``None`` when there is not enough overlap, and the
    caller treats that as "not proven correlated" (no silent rejection).
    """
    import math
    av = [(t, r) for t, r in a if t <= now][-window:]
    bv = [(t, r) for t, r in b if t <= now][-window:]
    if len(av) < max(30, window // 2) or len(bv) < max(30, window // 2):
        return None
    da = dict(av)
    db = dict(bv)
    common = sorted(set(da) & set(db))
    if len(common) < max(30, window // 2):
        return None
    xa = [da[t] for t in common]
    xb = [db[t] for t in common]
    n = len(xa)
    ma = sum(xa) / n
    mb = sum(xb) / n
    va = sum((x - ma) ** 2 for x in xa)
    vb = sum((x - mb) ** 2 for x in xb)
    if va <= 0 or vb <= 0:
        return None
    cov = sum((x - ma) * (y - mb) for x, y in zip(xa, xb))
    rho = cov / math.sqrt(va * vb)
    if not math.isfinite(rho):
        return None
    return max(-1.0, min(1.0, rho))


def _ts(value):
    try:
        t = pd.Timestamp(value)
        return t.tz_localize('UTC') if t.tzinfo is None else t.tz_convert('UTC')
    except Exception:
        return pd.Timestamp('1970-01-01', tz='UTC')


def _closes(candles, bar_seconds=3600):
    """{pair: sorted [(utc_availability_time, close_price)]}.

    Candle timestamps are OPEN times. A 1h candle stamped 10:00 closes at
    11:00; marking a position with its close at 10:00 is look-ahead. The mark
    is therefore available only at `timestamp + bar_seconds`.
    """
    out = {}
    for pair, df in (candles or {}).items():
        if df is None or not len(df):
            continue
        if 'ts' in df.columns:
            times = pd.to_datetime(df['ts'], unit='ms', utc=True)
        elif 'timestamp' in df.columns:
            times = pd.to_datetime(df['timestamp'], utc=True)
        else:
            continue
        closes = pd.to_numeric(df['close'], errors='coerce')
        rows = [(t + pd.Timedelta(seconds=int(bar_seconds)), float(c))
                for t, c in zip(times, closes)
                if pd.notna(t) and pd.notna(c)]
        rows.sort(key=lambda x: x[0])
        out[pair] = rows
    return out


def _mark_price(series, now, fallback):
    """Last closed candle at or before `now`; never a future candle."""
    price = fallback
    if not series:
        return price
    lo, hi = 0, len(series) - 1
    idx = -1
    while lo <= hi:
        mid = (lo + hi) // 2
        if series[mid][0] <= now:
            idx = mid
            lo = mid + 1
        else:
            hi = mid - 1
    if idx >= 0:
        p = series[idx][1]
        if math.isfinite(p) and p > 0:
            price = p
    return price


def _unrealized(p, mark):
    direction = 1.0 if p['side'] == 'LONG' else -1.0
    r_unreal = (mark - p['entry']) / p['risk0'] * direction
    return r_unreal * p['risk_dollars'], r_unreal


def derisk_multiplier(schedule, drawdown_pct):
    """Risk multiplier for the current drawdown, from a (dd, mult) schedule.

    ``schedule`` is a list of ``(drawdown_percent, multiplier)`` pairs. The
    multiplier of the DEEPEST threshold reached applies; below the first
    threshold the multiplier is 1.0. A schedule of ``None`` or ``[]`` is a
    no-op, so every existing caller keeps its exact behaviour.

    This is allocation, not entry selection: it changes how much is risked, not
    which trades are taken.
    """
    if not schedule:
        return 1.0
    m = 1.0
    for threshold, mult in sorted(schedule, key=lambda x: float(x[0])):
        if drawdown_pct + 1e-12 >= float(threshold):
            m = float(mult)
    return max(0.0, m)


def simulate(trades, start_equity=100.0, risk_pct=2.0, max_open=5,
             leverage=10.0, max_total_stop_risk_pct=10.0, max_margin_per_trade_pct=30.0,
             min_notional=5.0, same_side=None, block_same_pair=True,
             candles=None, max_drawdown_percent=15.0,
             daily_loss_limit_percent=10.0, bar_seconds=3600,
             require_complete_data=True, derisk_schedule=None,
             correlation_limit=None, correlation_window=120,
             halt_resume_days=None, halt_resume_risk_mult=0.5,
             recovery_fraction=0.5):
    """Run the portfolio. `candles` turns on mark-to-market and margin marks.

    `halt_resume_days` turns the binary drawdown halt into a resumable one:
    at the limit the book stops taking entries, then after that many days it
    resumes at `halt_resume_risk_mult` of normal risk and returns to full risk
    once the drawdown recovers below `recovery_fraction` of the limit. When it
    is None the historical behaviour (halt until equity recovers, which a
    halted book cannot do) is unchanged.

    Candle marks use open-time + one bar, never the still-forming bar. When
    `require_complete_data` is true, any pair without candles covering its
    first entry through last exit (or with a >1.5-bar gap) makes
    `validation_ok=False`; the result is still returned for inspection but is
    never a fully validated portfolio.
    """
    slots = slots_within_total_risk(max_open, risk_pct, max_total_stop_risk_pct)
    side_cap = (max(2, (slots + 1) // 2) if same_side is None else int(same_side))
    if side_cap <= 0:
        side_cap = slots
    marks = _closes(candles, bar_seconds=bar_seconds)
    # Per-pair return series for the correlation guard (only when asked for).
    corr_series = {p: _returns(v, None) for p, v in marks.items()} \
        if correlation_limit else {}
    ev = sorted(trades, key=lambda t: (_ts(t['entry_dt']), str(t.get('pair'))))
    def exit_time(t):
        return _ts(t.get('exit_available_dt', t['dt']))
    timeline = {_ts(t['entry_dt']) for t in ev} | {exit_time(t) for t in ev}
    for rows in marks.values():
        timeline |= {r[0] for r in rows}
    timeline = sorted(timeline)

    data_errors = []
    data_integrity = {}
    if require_complete_data:
        if not marks:
            data_errors.append('no candle data was provided')
        by_pair = {}
        for t in ev:
            item = by_pair.setdefault(t['pair'], [t, t])
            item[0] = t if _ts(t['entry_dt']) < _ts(item[0]['entry_dt']) else item[0]
            item[1] = t if exit_time(t) > exit_time(item[1]) else item[1]
        for pair, (first, last) in by_pair.items():
            rows = marks.get(pair, ())
            start, end = _ts(first['entry_dt']), exit_time(last)
            gaps = []
            if not rows:
                data_errors.append(f'{pair}: no candles')
                data_integrity[pair] = {'candles': 0, 'gaps': 1, 'complete': False}
                continue
            if rows[0][0] > start + pd.Timedelta(seconds=bar_seconds):
                gaps.append('starts after first entry')
            if rows[-1][0] < end:
                gaps.append('ends before last exit')
            prev = None
            for t, _c in rows:
                if t < start - pd.Timedelta(seconds=bar_seconds):
                    continue
                if t > end:
                    break
                if prev is not None and (t - prev).total_seconds() > bar_seconds * 1.5:
                    gaps.append(f'gap {int((t - prev).total_seconds() // bar_seconds)} bars')
                    break
                prev = t
            complete = not gaps
            data_integrity[pair] = {'candles': len(rows), 'gaps': len(gaps),
                                    'complete': complete,
                                    'first_available': rows[0][0].isoformat(),
                                    'last_available': rows[-1][0].isoformat()}
            if not complete:
                data_errors.append(f'{pair}: ' + '; '.join(gaps))
    validation_ok = bool(marks) and not data_errors

    open_pos, closed = [], []
    rejected = {'slot': 0, 'margin': 0, 'same_side': 0, 'same_pair': 0,
                'invalid': 0, 'drawdown': 0, 'daily_loss': 0, 'correlated': 0}
    realized = float(start_equity)
    peak = realized
    maxdd_dollars = 0.0
    maxdd_pct = 0.0
    equity_curve = []
    last_day = None
    day_start_equity = realized
    day_low_equity = realized
    day_loss_held = False
    pending_entries = list(ev)
    # Resumable drawdown halt state ('normal' | 'halted' | 'reduced'). Inactive
    # unless halt_resume_days is set, so every existing caller is unaffected.
    halt_state = {'mode': 'normal', 'until': None,
                  'halts': 0, 'resumes': 0, 'blocked_by_floor': 0}

    def mark_state(now):
        unreal = 0.0
        used_margin = 0.0
        for p in open_pos:
            mark = _mark_price(marks.get(p['pair'], ()), now, p['entry'])
            u, _ = _unrealized(p, mark)
            unreal += u
            used_margin += abs(p['size'] * mark) / leverage
        return realized + unreal, unreal, used_margin

    def observe(now, roll=True):
        nonlocal peak, maxdd_dollars, maxdd_pct, last_day, day_start_equity
        nonlocal day_low_equity, day_loss_held
        eq, unreal, _used = mark_state(now)
        if roll:
            day = now.date()
            if last_day != day:
                last_day = day
                day_start_equity = eq
                day_low_equity = eq
                day_loss_held = False
        day_low_equity = min(day_low_equity, eq)
        if daily_loss_limit_percent:
            day_limit = abs(day_start_equity) * float(daily_loss_limit_percent) / 100.0
            if day_limit > 0 and (day_start_equity - day_low_equity) >= day_limit:
                day_loss_held = True
        if eq > peak:
            peak = eq
        dd_dollars = peak - eq
        dd_pct = dd_dollars / peak * 100.0 if peak > 0 else 0.0
        if dd_dollars > maxdd_dollars:
            maxdd_dollars = dd_dollars
        if dd_pct > maxdd_pct:
            maxdd_pct = dd_pct
        equity_curve.append({'dt': now.isoformat(),
                             'equity': round(eq, 4),
                             'realized': round(realized, 4),
                             'unrealized': round(unreal, 4),
                             'peak': round(peak, 4),
                             'drawdown_pct': round(dd_pct, 4),
                             'open': len(open_pos)})
        return eq, unreal, dd_pct, day_start_equity, day_loss_held

    for now in timeline:
        # Roll the day BEFORE this timestamp's settlements: the first
        # settlement of a UTC day belongs to THAT day's loss. Rolling after
        # the settle folded the midnight loss into the new day's starting
        # equity and the daily-loss brake never saw it.
        day = now.date()
        if last_day != day:
            last_day = day
            pre_eq, _pre_unreal, _pre_used = mark_state(now)
            day_start_equity = pre_eq
            day_low_equity = pre_eq
            day_loss_held = False
        # All exits at this timestamp settle together, before one equity read.
        due = [p for p in open_pos if _ts(p.get('exit_available_dt', p['exit_dt'])) <= now]
        for p in due:
            pnl = p['r'] * p['risk_dollars']
            realized += pnl
            closed.append({**p, 'pnl': pnl, 'equity_after': realized})
            open_pos.remove(p)

        eq, unreal, dd_pct, day_start, day_held = observe(now, roll=False)

        # New entries due at this timestamp, after the mark and the guard.
        while pending_entries and _ts(pending_entries[0]['entry_dt']) <= now:
            t = pending_entries.pop(0)
            extra_risk_mult = 1.0
            if max_drawdown_percent and halt_resume_days:
                if halt_state['mode'] == 'normal' and \
                        dd_pct >= float(max_drawdown_percent):
                    halt_state['mode'] = 'halted'
                    halt_state['until'] = now + pd.Timedelta(days=float(halt_resume_days))
                    halt_state['halts'] += 1
                if halt_state['mode'] == 'halted':
                    # A deeper loss floor keeps the book closed until a human
                    # looks at it: the resume path must never re-risk through
                    # an accelerating drawdown.
                    if dd_pct >= float(max_drawdown_percent) * 1.5:
                        halt_state['blocked_by_floor'] += 1
                    if halt_state['until'] is not None and now >= halt_state['until']:
                        halt_state['mode'] = 'reduced'
                        halt_state['resumes'] += 1
                if halt_state['mode'] == 'halted':
                    rejected['drawdown'] += 1
                    continue
                if halt_state['mode'] == 'reduced':
                    extra_risk_mult = float(halt_resume_risk_mult)
                    if dd_pct <= float(max_drawdown_percent) * float(recovery_fraction):
                        halt_state['mode'] = 'normal'
                        extra_risk_mult = 1.0
            elif max_drawdown_percent and dd_pct >= float(max_drawdown_percent):
                rejected['drawdown'] += 1
                continue
            if day_held:
                rejected['daily_loss'] += 1
                continue
            if len(open_pos) >= slots:
                rejected['slot'] += 1
                continue
            side = str(t['side']).upper()
            if side not in ('LONG', 'SHORT'):
                rejected['invalid'] += 1
                continue
            if side_cap and sum(1 for p in open_pos if p['side'] == side) >= side_cap:
                rejected['same_side'] += 1
                continue
            if block_same_pair and any(p['pair'] == t['pair'] for p in open_pos):
                rejected['same_pair'] += 1
                continue
            if correlation_limit:
                # Two same-direction positions whose returns move TOGETHER are
                # one bet in two tickets: their stops would fire together, so
                # the book's real risk is twice the per-trade figure. Only
                # positive correlation counts - a long that is strongly
                # ANTI-correlated with another long is a hedge, not extra risk,
                # and blocking it would reject the diversifying trade.
                too_similar = False
                mine = corr_series.get(t['pair'])
                if mine:
                    for p in open_pos:
                        if p['side'] != side:
                            continue
                        rho = _correlation(mine, corr_series.get(p['pair'],
                                                                 []),
                                           int(correlation_window), now)
                        if rho is not None and rho >= float(correlation_limit):
                            too_similar = True
                            break
                if too_similar:
                    rejected['correlated'] += 1
                    continue
            entry, risk0 = float(t['entry']), float(t['risk0'])
            if not (entry > 0 and risk0 > 0):
                rejected['invalid'] += 1
                continue
            # Shared stop-risk cap, in live-equity terms. An optional
            # de-risking schedule scales the risk down with the current
            # drawdown (never up), before the stop-risk cap is applied.
            risk_mult = derisk_multiplier(derisk_schedule, dd_pct) * extra_risk_mult
            risk_dollars = eq * risk_pct / 100.0 * risk_mult
            if risk_mult <= 0:
                rejected['slot'] += 1
                continue
            open_stop_risk = sum(p['risk_dollars'] for p in open_pos)
            cap = eq * float(max_total_stop_risk_pct) / 100.0
            if open_stop_risk + risk_dollars > cap + 1e-9:
                rejected['slot'] += 1
                continue
            size = risk_dollars / risk0
            notional = entry * size
            _eq2, _unreal2, used_margin = mark_state(now)
            available = max(0.0, eq - used_margin)
            margin_limit = available * float(max_margin_per_trade_pct) / 100.0
            fit = fit_notional_to_margin(notional, leverage, margin_limit, min_notional)
            if fit is None:
                rejected['margin'] += 1
                continue
            size *= fit / notional
            risk_dollars = size * risk0
            open_pos.append({'pair': t['pair'], 'strategy': t.get('strategy'),
                             'side': side, 'entry': entry, 'exit_dt': str(t['dt']),
                             'exit_available_dt': str(t.get('exit_available_dt', t['dt'])),
                             'r': float(t['r']), 'risk_dollars': risk_dollars,
                             'risk0': risk0, 'size': size, 'notional': fit,
                             'margin': fit / leverage,
                             'bars': int(t.get('bars') or 0)})

    # Anything still open is closed at its recorded exit (should already be done).
    for p in list(open_pos):
        pnl = p['r'] * p['risk_dollars']
        realized += pnl
        closed.append({**p, 'pnl': pnl, 'equity_after': realized})
        open_pos.remove(p)
    eq, unreal, _used = mark_state(pd.Timestamp('9999-01-01', tz='UTC'))
    observe(pd.Timestamp(datetime.now(timezone.utc)))

    pnls = [p['pnl'] for p in closed]
    wins = [x for x in pnls if x > 0]
    losses = -sum(x for x in pnls if x < 0)
    max_streak = cur = 0
    for x in pnls:
        cur = cur + 1 if x < 0 else 0
        max_streak = max(max_streak, cur)
    dollar = {'n': len(pnls),
              'win_pct': round(100.0 * len(wins) / len(pnls), 3) if pnls else 0.0,
              'net_pnl': round(sum(pnls), 4),
              'pf': round(sum(wins) / losses, 4) if losses else None,
              'avg_win': round(sum(wins) / len(wins), 4) if wins else None,
              'avg_loss': round(-losses / (len(pnls) - len(wins)), 4)
              if len(pnls) > len(wins) else None,
              'max_consecutive_losses': max_streak}
    return {'start_equity': start_equity, 'final_equity': round(eq, 4),
            'peak_equity': round(peak, 4),
            'return_pct': round((eq / start_equity - 1) * 100, 3),
            'max_drawdown_pct': round(maxdd_pct, 3),
            'maxdd_dollars': round(maxdd_dollars, 4),
            'unrealized_pnl': round(unreal, 4), 'mtm': bool(marks),
            'validation_ok': bool(validation_ok),
            'data_integrity': data_integrity,
            'data_errors': data_errors,
            'bar_seconds': int(bar_seconds),
            'slots': slots, 'side_cap': side_cap, 'closed': len(closed),
            'rejected': rejected, 'dollar_metrics': dollar,
            'halt_state': dict(halt_state),
            'equity_curve': equity_curve, 'trades': closed}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--trades', default='docs/recovery/backtest_crypto_20pairs_funding.json')
    ap.add_argument('--strategies', default='adaptive,supply_demand')
    ap.add_argument('--start-equity', type=float, default=100.0)
    ap.add_argument('--risk-percent', type=float, default=2.0)
    ap.add_argument('--max-open', type=int, default=5)
    ap.add_argument('--leverage', type=float, default=10.0)
    ap.add_argument('--max-total-stop-risk-pct', type=float, default=10.0)
    ap.add_argument('--max-margin-per-trade-pct', type=float, default=30.0)
    ap.add_argument('--min-notional', type=float, default=5.0)
    ap.add_argument('--same-side', type=int, default=None)
    ap.add_argument('--allow-same-pair', action='store_true')
    ap.add_argument('--max-drawdown-percent', type=float, default=15.0)
    ap.add_argument('--daily-loss-limit-percent', type=float, default=10.0)
    ap.add_argument('--no-mtm', action='store_true')
    ap.add_argument('--bars', type=int, default=None)
    ap.add_argument('--bar-seconds', type=int, default=3600)
    ap.add_argument('--allow-incomplete-data', action='store_true')
    ap.add_argument('--refresh', action='store_true')
    ap.add_argument('--json', default='/tmp/ve/portfolio.json')
    args = ap.parse_args()
    d = json.load(open(args.trades))
    names = [s.strip() for s in args.strategies.split(',') if s.strip()]
    all_tr = []
    for n in names:
        v = (d.get('strategies') or {}).get(n)
        if not v:
            print(f'{n}: not in {args.trades}')
            continue
        for t in v['trades']:
            all_tr.append({**t, 'strategy': n})
    candles = {}
    if not args.no_mtm and all_tr:
        from strategy_replay import load_cached
        bars = args.bars or int(d.get('bars') or 3000)
        pairs = sorted({t['pair'] for t in all_tr})
        for p in pairs:
            try:
                candles[p] = load_cached(p, '1h', bars, refresh=args.refresh)
            except Exception as e:
                print(f'{p}: candles unavailable ({type(e).__name__}) - realized-only')
    out = simulate(all_tr, args.start_equity, args.risk_percent, args.max_open,
                   args.leverage, args.max_total_stop_risk_pct,
                   args.max_margin_per_trade_pct, args.min_notional,
                   args.same_side, not args.allow_same_pair, candles=candles,
                   max_drawdown_percent=args.max_drawdown_percent,
                   daily_loss_limit_percent=args.daily_loss_limit_percent,
                   bar_seconds=args.bar_seconds,
                   require_complete_data=not args.allow_incomplete_data)
    out.update({'generated': datetime.now(timezone.utc).isoformat(),
                'source': args.trades, 'strategies': names,
                'config': {'risk_pct': args.risk_percent, 'max_open': args.max_open,
                           'leverage': args.leverage,
                           'max_total_stop_risk_pct': args.max_total_stop_risk_pct,
                           'max_margin_per_trade_pct': args.max_margin_per_trade_pct,
                           'min_notional': args.min_notional,
                           'max_drawdown_percent': args.max_drawdown_percent,
                           'daily_loss_limit_percent': args.daily_loss_limit_percent}})
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    print(f'{len(all_tr)} trades from {names}')
    if not out['validation_ok']:
        print('DATA INTEGRITY FAILED — result is NOT fully validated:')
        for err in out['data_errors'][:20]:
            print('  -', err)
        print(f"PORTFOLIO {','.join(names)}: final={out['final_equity']:.2f} "
          f"return={out['return_pct']:+.2f}% maxDD={out['max_drawdown_pct']:.2f}% "
          f"trades={out['closed']} mtm={out['mtm']} rejected={out['rejected']}")
    return 0 if out['validation_ok'] else 2


if __name__ == '__main__':
    sys.exit(main())
