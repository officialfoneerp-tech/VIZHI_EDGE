"""Isolated V19 Volatility Expansion 4H + Funding Tailwind paper engine.

Research-only paper execution: no exchange orders, no private keys, no
database, no staging connection. Public Binance USD-M candles/funding only.
State is one JSON file guarded by an flock and replaced atomically.

Frozen rule (V18-CONT-1, no parameter sweep):
  * resample 1h Binance candles to closed 4h bars;
  * ATR(14) / close percentile rank over the prior 100 bars (current bar
    included in the comparison, prior 100 as the window);
  * enter next 4h open when the rank crosses above 0.70 and the bar closes
    in its own direction and beyond EMA200: LONG if close>open & close>EMA200,
    SHORT if close<open & close<EMA200;
  * keep only signals with a settled funding tailwind: last settled rate with
    ts <= entry-bar open; carry = -side * rate >= +0.00005 (0.5 bp); fail closed
    if funding history is unavailable;
  * stop 1.5 * ATR(14), target 3R, maximum 20 holding bars, one position per
    pair, max 5 open, 0.5 % equity risk per trade, 10x leverage / 30 % max
    margin cap;
  * costs: 0.07 % per side on entry and exit notional (the V18 research
    conservative fee assumption), plus actual settled Binance funding on the
    entry notional for every settlement in (entry_ms, exit_ms]; missing
    funding is unresolved, never assumed zero.

Live entries (like the existing C2 books) execute at the current public
ticker mark after the signal bar closes, within 15 minutes of the next 4h bar
open, and monitor closed 1m bars after the fill for the entry-bar stop/target.
Historical parity replays next-open entries with the same decision, exit,
cost and funding functions.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import signal
import sys
import time
from datetime import datetime, timezone

import ccxt
import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.strategy_replay import DEFAULT_PAIRS  # noqa: E402

PAIRS = DEFAULT_PAIRS[:20]
STATE_DIR = os.environ.get('VOL_PAPER_DIR', '/home/ubuntu/vol-fund-paper')
STATE_PATH = os.path.join(STATE_DIR, 'state.json')
HEALTH_PATH = os.path.join(STATE_DIR, 'health.json')
EVENTS_PATH = os.path.join(STATE_DIR, 'events.jsonl')
LOCK_PATH = os.path.join(STATE_DIR, 'engine.lock')

STRATEGY = 'VOL_EXPANSION_FUNDING_TAILWIND'
VARIANT = 'vol_funding'
START_EQUITY = 1000.0
RISK_PCT = 0.5
MAX_OPEN = 5
MAX_BARS = 20
TARGET_R = 3.0
STOP_ATR = 1.5
ATR_LEN = 14
ATR_RANK_LOOKBACK = 100
ATR_RANK_THRESHOLD = 0.70
FILTER_THRESHOLD = 0.00005
FEE_PER_SIDE = 0.0007
LEVERAGE = 10.0
MAX_MARGIN_FRAC = 0.30
MIN_NOTIONAL = 5.0
ENTRY_GRACE_SECONDS = 900
TF_MS = 4 * 3600_000
MAX_STALE_MS = 2 * TF_MS
FUNDING_MS = 8 * 3600_000
LTF_MS = 60_000
FUNDING_LOOKBACK_MS = 14 * 24 * 3600 * 1000
REPLAY_START_I = 210
MAX_RISK_FRAC = 0.25
RULE = ('Volatility Expansion 4H + funding tailwind (ATR14/close rank crosses '
        '0.70; close direction + EMA200; carry=-side*settled_rate >= +0.00005; '
        '1.5 ATR stop, 3R target, 20 bars, 0.5% risk, 0.07%/side fee)')


def rule_text():
    return RULE


def _last_settled_funding(pair, entry_ms, fetch=None):
    """(rate, error): last SETTLED funding event with ts <= entry_ms."""
    reader = fetch or fetch_funding
    since = int(entry_ms) - FUNDING_LOOKBACK_MS
    rows, error = reader(pair, since)
    if error:
        return None, error
    if not rows:
        return None, 'no funding history'
    settled = [(int(ts), float(rate)) for ts, rate in rows
               if int(ts) <= int(entry_ms)]
    if not settled:
        return None, 'no settlement before entry'
    settled.sort()
    return settled[-1][1], None


def funding_gate(pair, side_s, entry_ms, threshold=None, fetch=None):
    """(allowed, reason, detail) for the frozen funding-tailwind gate."""
    t = FILTER_THRESHOLD if threshold is None else float(threshold)
    rate, error = _last_settled_funding(pair, entry_ms, fetch=fetch)
    if error is not None:
        return False, f'funding unavailable: {error}', {'rate': None}
    side = 1 if str(side_s).upper() == 'LONG' or side_s == 1 else -1
    carry = -side * float(rate)
    detail = {'rate': float(rate), 'carry': carry, 'threshold': float(t)}
    if carry < t:
        return False, f'funding headwind (carry {carry:+.6f} < {t:+.5f})', detail
    return True, None, detail


def _empty_state():
    return {
        'version': 1, 'created': _iso(), 'strategy': STRATEGY,
        'variant': VARIANT, 'start_equity': START_EQUITY,
        'cash': START_EQUITY, 'equity': START_EQUITY, 'peak': START_EQUITY,
        'max_dd_pct': 0.0, 'positions': [], 'closed': [],
        'processed': [], 'last_bar': {}, 'equity_history': [],
        'cycles': 0, 'errors': [], 'rule': rule_text(),
        'filter': {'threshold': FILTER_THRESHOLD,
                   'convention': 'last settled rate at or before entry; carry = -side*rate'},
        'costs': {'fee_per_side': FEE_PER_SIDE,
                  'model': 'fixed 7 bps/side entry+exit notional (V18 research conservative)'},
    }


def _load_state():
    if not os.path.exists(STATE_PATH):
        return _empty_state()
    with open(STATE_PATH) as fh:
        s = json.load(fh)
    for k, v in (('positions', []), ('closed', []), ('processed', []),
                 ('last_bar', {}), ('equity_history', []), ('errors', [])):
        s.setdefault(k, v)
    return s


def _save_state(state):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_PATH + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(state, fh, indent=2, default=str)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, STATE_PATH)
    try:
        os.chmod(STATE_PATH, 0o600)
    except Exception:
        pass


def _health(state, status='ok', error=None, cycle_start=None):
    h = {
        'status': status, 'updated': _iso(), 'pid': os.getpid(),
        'strategy': STRATEGY, 'variant': VARIANT, 'rule': rule_text(),
        'equity': round(float(state.get('equity', START_EQUITY)), 4),
        'cash': round(float(state.get('cash', START_EQUITY)), 4),
        'open_positions': len(state.get('positions', [])),
        'closed_trades': len(state.get('closed', [])),
        'funding_unresolved': sum(1 for t in state.get('closed', [])
                                  if not t.get('funding_complete', True)),
        'max_drawdown_pct': round(float(state.get('max_dd_pct', 0.0)), 4),
        'cycles': int(state.get('cycles', 0)),
        'last_cycle_seconds': round(time.time() - cycle_start, 2) if cycle_start else None,
        'error': error,
    }
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = HEALTH_PATH + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(h, fh, indent=2)
    os.replace(tmp, HEALTH_PATH)
    return h


def _event(kind, data):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(EVENTS_PATH, 'a') as fh:
        fh.write(json.dumps({'at': _iso(), 'kind': kind, **data},
                            default=str) + '\n')


def now():
    return datetime.now(timezone.utc)


def _iso(t=None):
    return (t or now()).isoformat(timespec='seconds')


# ---------------------------------------------------------------------------
# Indicators and frozen signal
# ---------------------------------------------------------------------------

def add_indicators(d):
    """Add EMA200, ATR(14), ATR/close and causal prior-100 percentile rank.

    Expects columns ts,o,h,l,c,v,dt. Returns a copy. The rank at bar i
    compares ATR/close[i] with the immediately preceding 100 bars (the
    V18-CONT-1 convention), and uses only bars <= i.
    """
    d = d.copy().reset_index(drop=True)
    c = d['c'].astype(float)
    h = d['h'].astype(float)
    l = d['l'].astype(float)
    d['ema200'] = c.ewm(span=200, adjust=False).mean()
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()],
                   axis=1).max(axis=1)
    d['atr'] = tr.rolling(ATR_LEN).mean()
    d['atr_pct'] = d['atr'] / c
    vals = d['atr_pct'].to_numpy(dtype=float)
    pct = np.full(len(d), np.nan, dtype=float)
    for i in range(len(d)):
        lo = max(0, i - ATR_RANK_LOOKBACK)
        win = vals[lo:i]
        if len(win) >= 20 and not np.isnan(vals[i]):
            pct[i] = float((win <= vals[i]).mean())
    d['atr_pct_rank'] = pct
    return d


def signal_at(d, i):
    """(side_s, stop_distance, target_r, max_bars) or None at closed bar i."""
    if i < 206 or i >= len(d) or i < 1:
        return None
    atr = d['atr'].iloc[i]
    prev_rank = d['atr_pct_rank'].iloc[i - 1]
    rank = d['atr_pct_rank'].iloc[i]
    if pd.isna(atr) or pd.isna(prev_rank) or pd.isna(rank):
        return None
    if not (float(prev_rank) < ATR_RANK_THRESHOLD <= float(rank)):
        return None
    o, c = float(d['o'].iloc[i]), float(d['c'].iloc[i])
    e200 = float(d['ema200'].iloc[i])
    dist = STOP_ATR * float(atr)
    if not math.isfinite(dist) or dist <= 0:
        return None
    if c > o and c > e200:
        return 'LONG', dist, TARGET_R, MAX_BARS
    if c < o and c < e200:
        return 'SHORT', dist, TARGET_R, MAX_BARS
    return None


# ---------------------------------------------------------------------------
# Public market data (no keys, no orders)
# ---------------------------------------------------------------------------

def fetch_entry_ltf(pair, since_ms, until_ms):
    ex = ccxt.binanceusdm({'enableRateLimit': True, 'timeout': 30000})
    ex.load_markets()
    rows = ex.fetch_ohlcv(pair, '1m', since=int(since_ms), limit=1000)
    d = pd.DataFrame(rows, columns=['ts', 'o', 'h', 'l', 'c', 'v'])
    if not len(d):
        return None, 'no entry lower-timeframe data'
    d = d[(d.ts + LTF_MS <= int(until_ms)) & (d.ts >= int(since_ms))]
    if not len(d):
        return None, 'no closed entry lower-timeframe bars'
    ts = d.ts.to_numpy(dtype='int64')
    if np.any(np.diff(ts) <= 0) or np.any(ts % LTF_MS != 0):
        return None, 'invalid lower-timeframe timestamps'
    return d.reset_index(drop=True), None


def fetch_bars(pair, limit=320):
    ex = ccxt.binanceusdm({'enableRateLimit': True, 'timeout': 30000})
    ex.load_markets()
    rows = ex.fetch_ohlcv(pair, '4h', limit=limit)
    d = pd.DataFrame(rows, columns=['ts', 'o', 'h', 'l', 'c', 'v'])
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    return add_indicators(d)


def fetch_funding(pair, since_ms):
    """(events, error). error is not None when the public read failed."""
    try:
        ex = ccxt.binanceusdm({'enableRateLimit': True, 'timeout': 30000})
        ex.load_markets()
        rows = ex.fetch_funding_rate_history(pair, since=int(since_ms), limit=100)
        return sorted((int(r['timestamp']), float(r['fundingRate']))
                      for r in rows if r.get('fundingRate') is not None), None
    except Exception as e:                            # noqa: BLE001
        return [], f'{pair}: funding {type(e).__name__}'


def fetch_last_price(pair):
    ex = ccxt.binanceusdm({'enableRateLimit': True, 'timeout': 30000})
    ex.load_markets()
    t = ex.fetch_ticker(pair)
    px = float(t.get('last') or 0)
    if not math.isfinite(px) or px <= 0:
        raise RuntimeError(f'{pair}: no executable price')
    return px


# ---------------------------------------------------------------------------
# Accounting
# ---------------------------------------------------------------------------

def _mark(state, prices):
    eq = float(state['cash'])
    for p in state['positions']:
        px = float(prices.get(p['pair'], p['entry']))
        eq += (px - p['entry']) * (1 if p['side'] == 'LONG' else -1) * p['qty']
    return eq


def _observe_equity(state, eq):
    state['equity'] = round(eq, 4)
    state['peak'] = max(float(state.get('peak', START_EQUITY)), eq)
    dd = (state['peak'] - eq) / state['peak'] * 100.0 if state['peak'] > 0 else 0.0
    state['max_dd_pct'] = max(float(state.get('max_dd_pct', 0.0)), dd)
    state['equity_history'].append({'ts': _iso(), 'equity': round(eq, 4)})
    state['equity_history'] = state['equity_history'][-20000:]


def _bar_end_ms(bars):
    if 'ts' in bars.columns and len(bars):
        return int(bars['ts'].iloc[-1]) + TF_MS
    return int(pd.Timestamp(bars['dt'].iloc[-1]).timestamp() * 1000) + TF_MS


def _expected_funding(entry_ms, exit_ms):
    first = ((int(entry_ms) // FUNDING_MS) + 1) * FUNDING_MS
    return list(range(first, int(exit_ms) + 1, FUNDING_MS))


def _funding_gaps(entry_ms, exit_ms, rows):
    seen = {int(round(int(ts) / FUNDING_MS)) * FUNDING_MS for ts, _rate in rows}
    return [ts for ts in _expected_funding(entry_ms, exit_ms) if ts not in seen]


def _apply_funding(pos, bars, state, end_ms=None, fetch=None):
    """Apply settled funding once per event; never silently assume zero.

    Positive rate: long PAYS, short RECEIVES. Funding is charged on entry
    notional (research convention) for settlements in (entry_ms, end_ms].
    """
    first = max(int(pos['entry_ms']), int(pos.get('funding_ms', 0)))
    last = int(end_ms if end_ms is not None else _bar_end_ms(bars))
    reader = fetch or fetch_funding
    events, error = reader(pos['pair'], first)
    if error:
        pos['funding_missing'] = True
        pos['funding_error'] = error
        return False, error
    events = [(int(ts), float(rate)) for ts, rate in events]
    gaps = _funding_gaps(first, last, events)
    if gaps:
        pos['funding_missing'] = True
        pos['funding_error'] = 'missing settlement(s): ' + ','.join(str(g) for g in gaps)
        return False, pos['funding_error']
    side = 1 if pos['side'] == 'LONG' else -1
    for ts, rate in events:
        if ts <= int(pos.get('funding_ms', 0)) or ts > last:
            continue
        paid = rate * pos['qty'] * pos['entry'] * side
        pnl = -paid                               # signed cash effect
        state['cash'] += pnl
        pos['funding'] = float(pos.get('funding', 0.0)) + pnl
        pos['funding_ms'] = ts
    pos['funding_ms'] = max(int(pos.get('funding_ms', 0)), int(pos['entry_ms']))
    pos['funding_missing'] = False
    pos['funding_covered_until'] = last
    return True, None


def _funding_total(pos, rows):
    side = 1 if pos['side'] == 'LONG' else -1
    total = 0.0
    for ts, rate in rows:
        if int(pos['entry_ms']) < int(ts) <= int(pos['exit_ms']):
            total += -float(rate) * float(pos['qty']) * float(pos['entry']) * side
    return total


def _reconcile_closed_funding(state, fetch=None):
    unresolved = 0
    for t in state.get('closed', []):
        if t.get('funding_complete', True):
            continue
        reader = fetch or fetch_funding
        rows, error = reader(t['pair'], int(t['entry_ms']))
        if error:
            t['funding_error'] = error
            unresolved += 1
            continue
        gaps = _funding_gaps(t['entry_ms'], t['exit_ms'], rows)
        if gaps:
            t['funding_error'] = 'missing settlement(s): ' + ','.join(str(g) for g in gaps)
            unresolved += 1
            continue
        total = _funding_total(t, rows)
        delta = total - float(t.get('funding', 0.0))
        t['funding'] = round(total, 8)
        t['net_pnl'] = round(float(t['net_pnl']) + delta, 8)
        t['r'] = round(float(t['net_pnl']) / max(1e-9, float(t['risk_dollars'])), 8)
        # Keep the funding attribution consistent with the signed cash field
        # (+ funding_r = cost, matching _close's -funding/risk_dollars).
        t['funding_r'] = round(-total / max(1e-9, float(t['risk_dollars'])), 8)
        t['funding_complete'] = True
        t['funding_reconciled_at'] = _iso()
        state['cash'] = float(state['cash']) + delta
    return unresolved


def _close(pos, exit_px, why, bars, state, funding_error=None, exit_ms=None):
    side = 1 if pos['side'] == 'LONG' else -1
    gross = (exit_px - pos['entry']) * side * pos['qty']
    # V18-CONT-1 research cost: fixed 7 bps per side on entry + exit notional.
    fee = (float(pos['entry']) + float(exit_px)) * FEE_PER_SIDE * float(pos['qty'])
    funding = float(pos.get('funding', 0.0))
    net = gross - fee + funding        # funding already moved cash at settlement
    state['cash'] += gross - fee       # add trade P&L, not funding twice
    complete = (funding_error is None and not bool(pos.get('funding_missing', False)))
    close_ms = int(exit_ms if exit_ms is not None else _bar_end_ms(bars))
    risk_dollars = float(pos['risk_dollars'])
    trade = {
        'id': pos['id'], 'pair': pos['pair'], 'side': pos['side'],
        'entry': pos['entry'], 'exit': round(exit_px, 8),
        'entry_time': pos['entry_time'],
        'exit_time': str(pd.Timestamp(close_ms, unit='ms', tz='UTC')),
        'entry_ms': pos['entry_ms'], 'exit_ms': close_ms,
        'signal_bar_ms': pos.get('signal_bar_ms'),
        'entry_bar_ms': pos.get('entry_bar_ms'),
        'qty': round(pos['qty'], 8), 'risk_dollars': risk_dollars,
        'funding_error': funding_error, 'reason': why,
        'gross_pnl': round(gross, 6), 'cost': round(fee, 6),
        'fee': round(fee, 6), 'fee_r': round(fee / max(1e-9, risk_dollars), 8),
        'funding': round(funding, 6),
        'funding_r': round(-funding / max(1e-9, risk_dollars), 8),
        'funding_complete': bool(complete),
        'net_pnl': round(net, 6),
        'r': round(net / max(1e-9, risk_dollars), 8),
        'gross_r': round(gross / max(1e-9, risk_dollars), 8),
        'bars': int(pos.get('bars_held', 0)),
        'atr_pct_rank': pos.get('atr_pct_rank'),
        'atr_pct': pos.get('atr_pct'),
        'funding_rate_entry': pos.get('funding_rate_entry'),
        'carry_entry': pos.get('carry_entry'),
        'fee_model': 'fixed_0.0007_per_side',
    }
    state['closed'].append(trade)
    state['positions'] = [p for p in state['positions'] if p['id'] != pos['id']]
    _event('close', trade)
    return trade


def _process_entry_ltf(pos, state, now_ms):
    """Watch the entry candle after the fill using closed 1m bars only."""
    if pos.get('entry_at_open'):
        pos['entry_bar_done'] = True
        return None
    if pos.get('entry_bar_done'):
        return None
    entry_ms = int(pos['entry_bar_ms'])
    entry_end = entry_ms + TF_MS
    last = int(pos.get('ltf_last_ms', int(pos['entry_fill_ms']) - LTF_MS))
    until = min(int(now_ms), entry_end)
    if last + LTF_MS > until:
        return None
    # The last closed 1m bar of the entry candle has already been consumed:
    # there is no newer closed bar before entry_end, so mark the entry bar
    # done instead of issuing an empty fetch that reports an error forever.
    if until >= entry_end and last + LTF_MS >= entry_end:
        pos['entry_bar_done'] = True
        pos['last_bar_ms'] = entry_ms
        return None
    bars, error = fetch_entry_ltf(pos['pair'], last + LTF_MS, until)
    if error:
        return error
    side = 1 if pos['side'] == 'LONG' else -1
    for idx, bar in bars.iterrows():
        ts = int(bar['ts'])
        if ts <= last:
            continue
        o, h, l, c = (float(bar['o']), float(bar['h']),
                      float(bar['l']), float(bar['c']))
        exit_px = why = None
        if (o <= pos['stop']) if side == 1 else (o >= pos['stop']):
            exit_px, why = o, 'Stop Loss'
        elif (o >= pos['target']) if side == 1 else (o <= pos['target']):
            exit_px, why = o, 'Take Profit'
        elif (l <= pos['stop']) if side == 1 else (h >= pos['stop']):
            exit_px, why = pos['stop'], 'Stop Loss'
        elif (h >= pos['target']) if side == 1 else (l <= pos['target']):
            exit_px, why = pos['target'], 'Take Profit'
        pos['ltf_last_ms'] = ts
        pos['mfe'] = max(float(pos.get('mfe', 0)),
                         (h - pos['entry']) * side / pos['risk0'])
        pos['mae'] = min(float(pos.get('mae', 0)),
                         (l - pos['entry']) * side / pos['risk0'])
        if exit_px is not None:
            pos['bars_held'] = 1
            _ok, ferr = _apply_funding(pos, None, state, end_ms=ts + LTF_MS)
            _close(pos, exit_px, why, bars.iloc[[idx]], state,
                   funding_error=ferr, exit_ms=ts + LTF_MS)
            return None
    if until >= entry_ms + TF_MS:
        pos['entry_bar_done'] = True
        pos['last_bar_ms'] = entry_ms
    return None


def _process_position(pos, d, state, fetch=None):
    """Process every closed bar newer than persisted last_bar_ms."""
    entry_ms = int(pos['entry_bar_ms'])
    last_ms = int(pos.get('last_bar_ms', entry_ms - TF_MS))
    side = 1 if pos['side'] == 'LONG' else -1
    funding_error = None
    max_bars = int(pos.get('max_bars', MAX_BARS))
    for idx, bar in d.iterrows():
        bar_ms = int(bar['ts'])
        if bar_ms <= last_ms or bar_ms < entry_ms:
            continue
        o, h, l, c = (float(bar['o']), float(bar['h']),
                      float(bar['l']), float(bar['c']))
        exit_px = why = None
        if (o <= pos['stop']) if side == 1 else (o >= pos['stop']):
            exit_px, why = o, 'Stop Loss'
        elif (o >= pos['target']) if side == 1 else (o <= pos['target']):
            exit_px, why = o, 'Take Profit'
        elif (l <= pos['stop']) if side == 1 else (h >= pos['stop']):
            exit_px, why = pos['stop'], 'Stop Loss'
        elif (h >= pos['target']) if side == 1 else (l <= pos['target']):
            exit_px, why = pos['target'], 'Take Profit'
        bars_held = int((bar_ms - entry_ms) // TF_MS) + 1
        pos['bars_held'] = bars_held
        if exit_px is None and bars_held >= max_bars:
            exit_px, why = c, 'Time'
        pos['last_bar_ms'] = bar_ms
        if exit_px is not None:
            _ok, ferr = _apply_funding(pos, d.iloc[[idx]], state, fetch=fetch)
            _close(pos, exit_px, why, d.iloc[[idx]], state, funding_error=ferr)
            return ferr
        pos['mfe'] = max(float(pos.get('mfe', 0)),
                         (h - pos['entry']) * side / pos['risk0'])
        pos['mae'] = min(float(pos.get('mae', 0)),
                         (l - pos['entry']) * side / pos['risk0'])
    if len(d):
        _ok, err = _apply_funding(pos, d.iloc[-1:], state, fetch=fetch)
        funding_error = err
    return funding_error


def _enter(pair, d, i, sig, state, entry_px=None, entry_bar_ms=None,
           entry_at_open=False, entry_fill_ms=None, gate_detail=None):
    side_s, dist, target_r, max_bars = sig
    side = 1 if side_s == 'LONG' else -1
    entry = float(entry_px if entry_px is not None else d['o'].iloc[i + 1])
    entry_ms = int(entry_bar_ms if entry_bar_ms is not None else d.ts.iloc[i + 1])
    entry_bar = str(pd.Timestamp(entry_ms, unit='ms', tz='UTC'))
    fill_ms = int(entry_fill_ms if entry_fill_ms is not None else
                  (entry_ms if entry_at_open else now().timestamp() * 1000))
    ltf_start = ((fill_ms + LTF_MS - 1) // LTF_MS) * LTF_MS
    stop = entry - side * dist
    risk0 = abs(entry - stop)
    if risk0 <= 0 or risk0 / entry > MAX_RISK_FRAC:
        return None
    target = entry + side * float(target_r) * risk0
    equity = float(state['equity'])
    risk_dollars = equity * RISK_PCT / 100.0
    qty = risk_dollars / risk0
    notional = qty * entry
    cap = equity * LEVERAGE * MAX_MARGIN_FRAC
    if notional > cap:
        qty = cap / entry
        notional = qty * entry
        risk_dollars = qty * risk0
    if notional < MIN_NOTIONAL:
        return None
    pos = {
        'id': f'{pair}:{entry_bar}', 'pair': pair,
        'side': side_s, 'entry': entry, 'stop': stop,
        'target': target, 'risk0': risk0,
        'max_bars': int(max_bars), 'target_r': float(target_r),
        'qty': qty, 'notional': notional, 'risk_dollars': risk_dollars,
        'entry_time': _iso(), 'entry_ms': entry_ms,
        'entry_bar_ms': entry_ms, 'signal_bar_ms': int(d.ts.iloc[i]),
        'entry_bar': entry_bar,
        'signal_bar': str(pd.Timestamp(int(d.ts.iloc[i]), unit='ms', tz='UTC')),
        'last_bar_ms': entry_ms - TF_MS if entry_at_open else entry_ms,
        'entry_at_open': bool(entry_at_open),
        'entry_fill_ms': fill_ms, 'ltf_last_ms': ltf_start - LTF_MS,
        'entry_bar_done': bool(entry_at_open),
        'bars_held': 0, 'funding': 0.0, 'funding_missing': False,
        'funding_ms': entry_ms, 'mfe': 0.0, 'mae': 0.0,
        'quote_vol': float(d['v'].iloc[i]) * float(d['c'].iloc[i]),
        'atr_pct_rank': round(float(d['atr_pct_rank'].iloc[i]), 4),
        'atr_pct': round(float(d['atr'].iloc[i]) / float(d['c'].iloc[i]), 5),
        'funding_rate_entry': (detail_rate(gate_detail)),
        'carry_entry': (detail_carry(gate_detail)),
    }
    state['positions'].append(pos)
    _event('open', {k: pos[k] for k in ('id', 'pair', 'side', 'entry', 'stop',
                                        'target', 'qty', 'notional',
                                        'risk_dollars', 'atr_pct_rank',
                                        'funding_rate_entry', 'carry_entry')})
    return pos


def detail_rate(detail):
    return None if not detail else detail.get('rate')


def detail_carry(detail):
    return None if not detail else detail.get('carry')


def _closed_bars(d, at_ms=None):
    at_ms = int(at_ms if at_ms is not None else time.time() * 1000)
    if d is None or len(d) == 0:
        return None, 'empty candle feed'
    ts = pd.to_numeric(d['ts'], errors='coerce').to_numpy(dtype='float64')
    if not np.isfinite(ts).all():
        return None, 'non-finite candle timestamp'
    its = ts.astype('int64')
    if np.any(np.diff(its) <= 0):
        return None, 'timestamps not strictly increasing'
    if np.any(its % TF_MS != 0):
        return None, 'timestamp not aligned to 4h'
    px = d[['o', 'h', 'l', 'c', 'v']].to_numpy(dtype='float64')
    if not np.isfinite(px).all() or np.any(px <= 0):
        return None, 'invalid OHLCV'
    closed = d[its + TF_MS <= at_ms].reset_index(drop=True)
    if len(closed) < 220:
        return None, 'not enough closed candles'
    age = at_ms - (int(closed.ts.iloc[-1]) + TF_MS)
    if age > MAX_STALE_MS:
        return None, f'stale feed ({age // 60000} min since last close)'
    if 'atr_pct_rank' not in closed.columns:
        closed = add_indicators(closed)
    return closed, None


# ---------------------------------------------------------------------------
# Historical engine replay (same functions as live; used by parity tests)
# ---------------------------------------------------------------------------

def replay_pair(pair, d, funding_rows, threshold=None):
    """Replay one pair with the engine's own gate, entry, exit and accounting.

    Entries fill at the next 4h open (historical convention). Funding lookup
    is served from `funding_rows` and obeys the same causal <= entry rule.
    Returns (trades, open_positions).
    """
    rows = sorted((int(ts), float(rate)) for ts, rate in funding_rows)

    def fetcher(_pair, since):
        return [(t, r) for t, r in rows if t >= int(since)], None

    global _event
    orig_event = _event
    _event = lambda *a, **k: None          # pure replay: never write events
    try:
        state = _empty_state()
        n = len(d)
        i = REPLAY_START_I
        out = []
        while i < n - 1:
            sig = signal_at(d, i)
            if not sig:
                i += 1
                continue
            side_s, dist, target_r, max_bars = sig
            side = 1 if side_s == 'LONG' else -1
            entry = float(d['o'].iloc[i + 1])
            stop = entry - side * dist
            risk0 = abs(entry - stop)
            if risk0 <= 0 or risk0 / entry > MAX_RISK_FRAC:
                i += 1
                continue
            entry_ms = int(d['ts'].iloc[i]) + TF_MS
            allowed, _reason, detail = funding_gate(
                pair, side_s, entry_ms, threshold=threshold, fetch=fetcher)
            if not allowed:
                i += 1
                continue
            state['positions'] = []
            pos = _enter(pair, d, i, sig, state, entry_at_open=True,
                         entry_fill_ms=entry_ms, gate_detail=detail)
            if pos is None:
                i += 1
                continue
            _process_position(pos, d, state, fetch=fetcher)
            if state['positions']:
                return out, list(state['positions'])
            trade = state['closed'][-1]
            out.append(trade)
            exit_bar_ts = int(trade['exit_ms']) - TF_MS
            idx = d.index[d['ts'].astype('int64') == exit_bar_ts]
            if not len(idx):
                raise ValueError(f'could not locate exit bar {exit_bar_ts} for {pair}')
            i = int(idx[0]) + 1
        return out, []
    finally:
        _event = orig_event


def cycle():
    started = time.time()
    os.makedirs(STATE_DIR, exist_ok=True)
    lock = open(LOCK_PATH, 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('another cycle holds the lock')
        return
    state = _load_state()
    state['cycles'] = int(state.get('cycles', 0)) + 1
    errors = []
    prices = {}
    now_ms = int(time.time() * 1000)
    for pair in PAIRS:
        pos = next((p for p in state['positions'] if p['pair'] == pair), None)
        closed_ltf = False
        if pos and not pos.get('entry_bar_done'):
            lerr = _process_entry_ltf(pos, state, now_ms)
            if lerr:
                errors.append(f'{pair}: entry LTF {lerr}')
            closed_ltf = not any(p is pos for p in state['positions'])
        try:
            raw = fetch_bars(pair)
        except Exception as e:                        # noqa: BLE001
            errors.append(f'{pair}: fetch {type(e).__name__}')
            continue
        if closed_ltf:
            continue
        d, cerr = _closed_bars(raw, at_ms=now_ms)
        if cerr:
            errors.append(f'{pair}: {cerr}')
            continue
        final_i = len(d) - 1
        prices[pair] = float(d['c'].iloc[final_i])
        had_position = any(p['pair'] == pair for p in state['positions'])
        pos = next((p for p in state['positions'] if p['pair'] == pair), None)
        if pos:
            ferr = _process_position(pos, d, state)
            if ferr:
                errors.append(ferr)
        if had_position:
            continue
        i = final_i
        if state['last_bar'].get(pair) == str(d.dt.iloc[i]):
            continue
        state['last_bar'][pair] = str(d.dt.iloc[i])
        sig = signal_at(d, i)
        key = f'{pair}:{d.dt.iloc[i].isoformat()}'
        if key in state['processed']:
            continue
        state['processed'].append(key)
        state['processed'] = state['processed'][-500:]
        if not sig:
            continue
        next_open = int(d.ts.iloc[i]) + TF_MS
        allowed, reason, detail = funding_gate(pair, sig[0], next_open)
        if not allowed:
            _event('filtered', {
                'pair': pair, 'signal_bar': str(d.dt.iloc[i]),
                'strategy': STRATEGY, 'variant': VARIANT, 'side': sig[0],
                'reason': reason, 'rate': (detail or {}).get('rate'),
                'carry': (detail or {}).get('carry'),
                'threshold': (detail or {}).get('threshold'),
                'atr_pct_rank': round(float(d['atr_pct_rank'].iloc[i]), 4)})
            continue
        if (now_ms - next_open) > ENTRY_GRACE_SECONDS * 1000:
            _event('missed', {'pair': pair, 'signal_bar': str(d.dt.iloc[i]),
                              'strategy': STRATEGY,
                              'reason': 'entry window missed'})
            continue
        if len(state['positions']) >= MAX_OPEN:
            _event('missed', {'pair': pair, 'signal_bar': str(d.dt.iloc[i]),
                              'strategy': STRATEGY, 'reason': 'max_open'})
            continue
        try:
            entry_px = fetch_last_price(pair)
        except Exception as e:                        # noqa: BLE001
            errors.append(f'{pair}: entry price {type(e).__name__}')
            _event('missed', {'pair': pair, 'signal_bar': str(d.dt.iloc[i]),
                              'strategy': STRATEGY,
                              'reason': 'no executable price'})
            continue
        entered = _enter(pair, d, i, sig, state, entry_px=entry_px,
                         entry_bar_ms=next_open, entry_at_open=False,
                         gate_detail=detail)
        if entered is None:
            _event('missed', {'pair': pair, 'signal_bar': str(d.dt.iloc[i]),
                              'strategy': STRATEGY,
                              'reason': 'sizing/min notional'})
    unresolved = _reconcile_closed_funding(state)
    _observe_equity(state, _mark(state, prices))
    if unresolved:
        errors.append(f'{unresolved} closed trade(s) with unresolved funding')
    state['errors'] = (state.get('errors', []) + errors)[-50:]
    _save_state(state)
    h = _health(state, 'ok' if not errors else 'degraded',
                '; '.join(errors) or None, cycle_start=started)
    print(json.dumps(h))
    fcntl.flock(lock, fcntl.LOCK_UN)
    lock.close()


def metrics():
    state = _load_state()
    closed = state.get('closed', [])
    complete = [t for t in closed if t.get('funding_complete', True)]
    incomplete = [t for t in closed if not t.get('funding_complete', True)]
    pnl = [float(t['net_pnl']) for t in complete]
    wins = [x for x in pnl if x > 0]
    losses = [-x for x in pnl if x < 0]
    hist = pd.DataFrame(state.get('equity_history', []))
    monthly = {}
    if len(hist):
        hist['ts'] = pd.to_datetime(hist['ts'], utc=True)
        s = hist.set_index('ts')['equity'].resample('ME').last().dropna()
        if len(s):
            r = s.pct_change().dropna()
            monthly = {str(k.date()): round(float(v * 100), 3)
                       for k, v in r.items()}
    qnet = sum(pnl)
    return {
        'qualified': len(incomplete) == 0,
        'qualified_net_pnl': round(qnet, 2),
        'qualified_return_pct': round(
            qnet / max(1e-9, float(state.get('start_equity', START_EQUITY))) * 100, 4),
        'start_equity': state.get('start_equity'),
        'equity': state.get('equity'), 'cash': state.get('cash'),
        'open_positions': len(state.get('positions', [])),
        'closed_trades': len(closed),
        'complete_trades': len(complete), 'incomplete_trades': len(incomplete),
        'funding_unresolved': len(incomplete),
        'win_rate_pct': round(len(wins) / len(pnl) * 100, 2) if pnl else None,
        'profit_factor': round(sum(wins) / sum(losses), 3) if losses else None,
        'net_pnl': round(sum(pnl), 2),
        'return_pct': round((float(state.get('equity', START_EQUITY)) / START_EQUITY - 1) * 100, 3),
        'max_drawdown_pct': round(float(state.get('max_dd_pct', 0.0)), 3),
        'monthly_returns_pct': monthly,
        'profitable_months': sum(1 for v in monthly.values() if v > 0),
        'losing_months': sum(1 for v in monthly.values() if v < 0),
        'flat_months': sum(1 for v in monthly.values() if v == 0),
        'net_pnl_incomplete': round(sum(float(t['net_pnl']) for t in incomplete), 4),
        'ledger_reconciled': round(
            float(state.get('cash', START_EQUITY)) - START_EQUITY
            - sum(float(t.get('gross_pnl', t.get('net_pnl', 0.0)))
                  - float(t.get('cost', 0.0)) + float(t.get('funding', 0.0))
                  for t in closed)
            - sum(float(p.get('funding', 0.0))
                  for p in state.get('positions', [])), 6),
        'cycles': state.get('cycles'), 'errors': state.get('errors', [])[-10:],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--loop', action='store_true')
    ap.add_argument('--interval', type=int, default=300)
    ap.add_argument('--metrics', action='store_true')
    args = ap.parse_args()
    if args.metrics:
        print(json.dumps(metrics(), indent=2))
        return
    if args.once or not args.loop:
        cycle()
        return
    stop = {'flag': False}

    def _stop(*_a):
        stop['flag'] = True
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    while not stop['flag']:
        started = time.time()
        try:
            cycle()
        except Exception as e:                        # noqa: BLE001
            state = _load_state()
            _health(state, 'error', f'{type(e).__name__}: {e}', started)
            print(f'cycle error: {type(e).__name__}: {e}')
        wait = max(5, args.interval - (time.time() - started))
        end = time.time() + wait
        while time.time() < end and not stop['flag']:
            time.sleep(1)


if __name__ == '__main__':
    main()
