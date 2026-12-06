"""Isolated C2 trend-pullback paper execution engine.

No exchange orders, no private keys, no database, no staging connection.
Public Binance USD-M candles/funding only. State is a single JSON file guarded
by an flock and replaced atomically, so a restart resumes open positions and
cannot duplicate a signal.

    python -m tools.research_v4.c2_paper_engine --once
    python -m tools.research_v4.c2_paper_engine --loop --interval 300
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

from gold_oil_lab import indicators                       # noqa: E402
from tools.research_v4.crypto_trend import _atr             # noqa: E402
from tools.research_v4.regime_framework import _signal, classify  # noqa: E402
from tools.research_v4.replay import execution_costs       # noqa: E402
from tools.strategy_replay import DEFAULT_PAIRS             # noqa: E402

PAIRS = DEFAULT_PAIRS[:8]
STATE_DIR = os.environ.get('C2_PAPER_DIR', '/home/ubuntu/c2-paper')
STATE_PATH = os.path.join(STATE_DIR, 'state.json')
HEALTH_PATH = os.path.join(STATE_DIR, 'health.json')
EVENTS_PATH = os.path.join(STATE_DIR, 'events.jsonl')
LOCK_PATH = os.path.join(STATE_DIR, 'engine.lock')
START_EQUITY = 1000.0
RISK_PCT = 0.5
MAX_OPEN = 5
MAX_BARS = 30
LEVERAGE = 10.0
MAX_MARGIN_FRAC = 0.30
MIN_NOTIONAL = 5.0
ENTRY_GRACE_SECONDS = 900
TF_MS = 4 * 3600_000
RULE = 'C2 trend_pullback frozen (EMA20 pullback, 1.5 ATR stop, 3R target, 30 bars)'


def now():
    return datetime.now(timezone.utc)


def _iso(t=None):
    return (t or now()).isoformat(timespec='seconds')


def _load_state():
    if not os.path.exists(STATE_PATH):
        return {
            'version': 1, 'created': _iso(), 'start_equity': START_EQUITY,
            'cash': START_EQUITY, 'equity': START_EQUITY, 'peak': START_EQUITY,
            'max_dd_pct': 0.0, 'positions': [], 'closed': [],
            'processed': [], 'last_bar': {}, 'equity_history': [],
            'cycles': 0, 'errors': [], 'rule': RULE,
        }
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
        'rule': RULE, 'equity': round(float(state.get('equity', START_EQUITY)), 4),
        'cash': round(float(state.get('cash', START_EQUITY)), 4),
        'open_positions': len(state.get('positions', [])),
        'closed_trades': len(state.get('closed', [])),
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
        fh.write(json.dumps({'at': _iso(), 'kind': kind, **data}, default=str) + '\n')


def fetch_bars(pair, limit=320):
    ex = ccxt.binanceusdm({'enableRateLimit': True, 'timeout': 30000})
    ex.load_markets()
    rows = ex.fetch_ohlcv(pair, '4h', limit=limit)
    d = pd.DataFrame(rows, columns=['ts', 'o', 'h', 'l', 'c', 'v'])
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d['dc20h'] = d['h'].rolling(20).max().shift(1)
    d['dc20l'] = d['l'].rolling(20).min().shift(1)
    d['ema20'] = d['c'].ewm(span=20, adjust=False).mean()
    d['ema50'] = d['c'].ewm(span=50, adjust=False).mean()
    d['ema200'] = d['c'].ewm(span=200, adjust=False).mean()
    import ta
    d['rsi'] = ta.momentum.RSIIndicator(d['c'], window=14).rsi()
    d['adx'] = ta.trend.ADXIndicator(d['h'], d['l'], d['c'], window=14).adx()
    d['atr'] = _atr(d)
    d['vol_ratio'] = d['v'] / d['v'].rolling(20).mean()
    d['sma20'] = d['c'].rolling(20).mean()
    d['std20'] = d['c'].rolling(20).std()
    return d


def fetch_funding(pair, since_ms):
    try:
        ex = ccxt.binanceusdm({'enableRateLimit': True, 'timeout': 30000})
        ex.load_markets()
        rows = ex.fetch_funding_rate_history(pair, since=int(since_ms), limit=100)
        return sorted((int(r['timestamp']), float(r['fundingRate']))
                      for r in rows if r.get('fundingRate') is not None)
    except Exception:
        return []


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


def _apply_funding(pos, bars, state):
    """Charge/credit settled funding while the position is open."""
    first = max(int(pos['entry_ms']), int(pos.get('funding_ms', 0)))
    last = int(pd.Timestamp(bars['dt'].iloc[-1]).timestamp() * 1000)
    events = fetch_funding(pos['pair'], first)
    for ts, rate in events:
        if ts <= int(pos.get('funding_ms', 0)) or ts > last:
            continue
        px = float(bars['o'].iloc[-1])
        amount = rate * pos['qty'] * px * (1 if pos['side'] == 'LONG' else -1)
        state['cash'] -= amount
        pos['funding'] = float(pos.get('funding', 0.0)) + amount
        pos['funding_ms'] = ts
    pos['funding_ms'] = max(int(pos.get('funding_ms', 0)), int(pos['entry_ms']))


def _close(pos, exit_px, why, bars, state):
    side = 1 if pos['side'] == 'LONG' else -1
    gross = (exit_px - pos['entry']) * side * pos['qty']
    qv = float(bars['v'].iloc[-1]) * float(bars['c'].iloc[-1])
    costs = execution_costs(pos['pair'], pos['entry'], exit_px,
                            pos['risk0'] / pos['entry'], qv,
                            float(state['equity']), RISK_PCT,
                            entry_is_maker=False,
                            exit_is_maker=(why == 'Take Profit'))
    nominal = float(costs.get('notional_usd') or pos['notional'])
    scale = pos['notional'] / nominal if nominal > 0 else 1.0
    cost = float(costs['cost_r']) * pos['risk0'] * pos['qty'] * scale
    net = gross - cost
    state['cash'] += net
    trade = {
        'id': pos['id'], 'pair': pos['pair'], 'side': pos['side'],
        'entry': pos['entry'], 'exit': round(exit_px, 8),
        'entry_time': pos['entry_time'], 'exit_time': _iso(),
        'qty': round(pos['qty'], 8), 'reason': why,
        'gross_pnl': round(gross, 4), 'cost': round(cost, 4),
        'funding': round(float(pos.get('funding', 0.0)), 4),
        'net_pnl': round(net + float(pos.get('funding', 0.0)), 4),
        'r': round((net + float(pos.get('funding', 0.0))) / max(1e-9, pos['risk_dollars']), 4),
        'bars': int(pos.get('bars_held', 0)),
        'regime_conf': pos.get('regime_conf'), 'adx': pos.get('adx'),
        'rsi': pos.get('rsi'), 'atr_pct': pos.get('atr_pct'),
        'vol_ratio': pos.get('vol_ratio'),
    }
    state['closed'].append(trade)
    state['positions'] = [p for p in state['positions'] if p['id'] != pos['id']]
    _event('close', trade)
    return trade


def _process_position(pos, d, final_i, state):
    start = int(pos.get('bar_index', -1))
    entry_bar = pd.Timestamp(pos['entry_bar'])
    for j in range(max(start, 0), final_i + 1):
        bar = d.iloc[j]
        if pd.Timestamp(bar['dt']) < entry_bar:
            continue
        o, h, l, c = float(bar['o']), float(bar['h']), float(bar['l']), float(bar['c'])
        side = 1 if pos['side'] == 'LONG' else -1
        exit_px = why = None
        if (o <= pos['stop']) if side == 1 else (o >= pos['stop']):
            exit_px, why = o, 'Stop Loss'
        elif (o >= pos['target']) if side == 1 else (o <= pos['target']):
            exit_px, why = o, 'Take Profit'
        elif (l <= pos['stop']) if side == 1 else (h >= pos['stop']):
            exit_px, why = pos['stop'], 'Stop Loss'
        elif (h >= pos['target']) if side == 1 else (l <= pos['target']):
            exit_px, why = pos['target'], 'Take Profit'
        if pd.Timestamp(bar['dt']) == entry_bar:
            pos['bars_held'] = max(1, int(pos.get('bars_held', 0)))
        else:
            pos['bars_held'] = int(pos.get('bars_held', 0)) + 1
        if exit_px is None and pos['bars_held'] >= MAX_BARS:
            exit_px, why = c, 'Time'
        if exit_px is not None:
            pos['bar_index'] = j
            _apply_funding(pos, d.iloc[max(0, j - 1):j + 1], state)
            return _close(pos, exit_px, why, d.iloc[max(0, j - 1):j + 1], state)
        # favourable/adverse excursion for reporting
        pos['mfe'] = max(float(pos.get('mfe', 0)), (h - pos['entry']) * side / pos['risk0'])
        pos['mae'] = max(float(pos.get('mae', 0)), (pos['entry'] - l) * side / pos['risk0'] * -1)
        pos['bar_index'] = j
        pos['last_bar'] = str(bar['dt'])
    _apply_funding(pos, d.iloc[final_i:final_i + 1], state)
    return None


def _enter(pair, d, i, sig, state):
    side_s, dist, _fixed, _mode = sig
    side = 1 if side_s == 'LONG' else -1
    entry = float(d['o'].iloc[i + 1])
    stop = entry - side * dist
    risk0 = abs(entry - stop)
    if risk0 <= 0:
        return None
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
        'id': f'{pair}:{d.dt.iloc[i + 1].isoformat()}', 'pair': pair,
        'side': side_s, 'entry': entry, 'stop': stop,
        'target': entry + side * 3.0 * risk0, 'risk0': risk0,
        'qty': qty, 'notional': notional, 'risk_dollars': risk_dollars,
        'entry_time': _iso(), 'entry_ms': int(d.ts.iloc[i + 1]),
        'entry_bar': str(d.dt.iloc[i + 1]), 'signal_bar': str(d.dt.iloc[i]),
        'bar_index': i + 1, 'bars_held': 0, 'funding': 0.0,
        'funding_ms': int(d.ts.iloc[i + 1]), 'mfe': 0.0, 'mae': 0.0,
        'regime_conf': float(d['_regime_conf'].iloc[i]) if '_regime_conf' in d else None,
        'adx': round(float(d['adx'].iloc[i]), 2), 'rsi': round(float(d['rsi'].iloc[i]), 2),
        'atr_pct': round(float(d['atr'].iloc[i]) / float(d['c'].iloc[i]), 5),
        'vol_ratio': round(float(d['vol_ratio'].iloc[i]), 3)
        if pd.notna(d['vol_ratio'].iloc[i]) else 1.0,
    }
    state['positions'].append(pos)
    _event('open', {k: pos[k] for k in ('id', 'pair', 'side', 'entry', 'stop', 'target',
                                        'qty', 'notional', 'risk_dollars')})
    return pos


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
    for pair in PAIRS:
        try:
            d = fetch_bars(pair)
        except Exception as e:
            errors.append(f'{pair}: fetch {type(e).__name__}')
            continue
        if len(d) < 220:
            errors.append(f'{pair}: short history')
            continue
        final_i = len(d) - 2
        prices[pair] = float(d['c'].iloc[final_i])
        # process any open position first
        had_position = any(p['pair'] == pair for p in state['positions'])
        pos = next((p for p in state['positions'] if p['pair'] == pair), None)
        if pos:
            _process_position(pos, d, final_i, state)
        # No second entry on the same pair in the cycle that closed a position.
        if had_position:
            state['last_bar'][pair] = str(d.dt.iloc[final_i])
            continue
        i = final_i
        if state['last_bar'].get(pair) == str(d.dt.iloc[i]):
            continue
        state['last_bar'][pair] = str(d.dt.iloc[i])
        regime, conf = classify(d, i)
        d['_regime_conf'] = [float('nan')] * len(d)
        d.loc[d.index[i], '_regime_conf'] = conf
        sig = _signal('trend_pullback', d, i, regime)
        key = f'{pair}:{d.dt.iloc[i].isoformat()}'
        if key in state['processed']:
            continue
        state['processed'].append(key)
        state['processed'] = state['processed'][-500:]
        if not sig:
            continue
        next_open = int(d.ts.iloc[i + 1]) if i + 1 < len(d) else None
        if next_open is None or (now().timestamp() * 1000 - next_open) > ENTRY_GRACE_SECONDS * 1000:
            _event('missed', {'pair': pair, 'signal_bar': str(d.dt.iloc[i]),
                              'reason': 'entry window missed'})
            continue
        if len(state['positions']) >= MAX_OPEN:
            _event('missed', {'pair': pair, 'signal_bar': str(d.dt.iloc[i]),
                              'reason': 'max_open'})
            continue
        _enter(pair, d, i, sig, state)
    _observe_equity(state, _mark(state, prices))
    state['errors'] = (state.get('errors', []) + errors)[-50:]
    _save_state(state)
    h = _health(state, 'ok' if not errors else 'degraded', '; '.join(errors) or None,
                cycle_start=started)
    print(json.dumps(h))
    fcntl.flock(lock, fcntl.LOCK_UN)
    lock.close()


def metrics():
    state = _load_state()
    closed = state.get('closed', [])
    pnl = [float(t['net_pnl']) for t in closed]
    wins = [x for x in pnl if x > 0]
    losses = [-x for x in pnl if x < 0]
    hist = pd.DataFrame(state.get('equity_history', []))
    monthly = {}
    if len(hist):
        hist['ts'] = pd.to_datetime(hist['ts'], utc=True)
        s = hist.set_index('ts')['equity'].resample('ME').last().dropna()
        if len(s):
            r = s.pct_change().dropna()
            monthly = {str(k.date()): round(float(v * 100), 3) for k, v in r.items()}
    pos_count = len(state.get('positions', []))
    return {
        'start_equity': state.get('start_equity'),
        'equity': state.get('equity'), 'cash': state.get('cash'),
        'open_positions': pos_count, 'closed_trades': len(closed),
        'win_rate_pct': round(len(wins) / len(pnl) * 100, 2) if pnl else None,
        'profit_factor': round(sum(wins) / sum(losses), 3) if losses else None,
        'net_pnl': round(sum(pnl), 2), 'return_pct': round(
            (float(state.get('equity', START_EQUITY)) / START_EQUITY - 1) * 100, 3),
        'max_drawdown_pct': round(float(state.get('max_dd_pct', 0.0)), 3),
        'monthly_returns_pct': monthly,
        'profitable_months': sum(1 for v in monthly.values() if v > 0),
        'losing_months': sum(1 for v in monthly.values() if v < 0),
        'flat_months': sum(1 for v in monthly.values() if v == 0),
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
        except Exception as e:
            state = _load_state()
            _health(state, 'error', f'{type(e).__name__}: {e}', started)
            print(f'cycle error: {type(e).__name__}: {e}')
        wait = max(5, args.interval - (time.time() - started))
        end = time.time() + wait
        while time.time() < end and not stop['flag']:
            time.sleep(1)


if __name__ == '__main__':
    main()
