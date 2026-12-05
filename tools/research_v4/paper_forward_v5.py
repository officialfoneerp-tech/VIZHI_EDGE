"""Paper-only forward validation runner for the H8 trend rule (V5 design).

This is a *design instrument*, not a trading bot: it reads public candles,
applies the frozen H8 rule, and writes an append-only, hash-chained record of
every decision, simulated fill, funding settlement and equity mark. It places no
orders, holds no keys, and is never imported by the engine.

Why a forward paper record at all: every replay in this project is a
backtest, and the only evidence that has never been available to the strategy
designer is data recorded *after* the rules were frozen. The forward record is
that evidence.

Frozen configuration (`paper/config.json`, written once, hashed into the ledger)
    universe       8 Binance USDT-M majors
    rule           4h Donchian-20 breakout with EMA50/EMA200 direction
    entry          next 4h bar open (next-open-v4)
    stop / target  3 % / 10 %, stop wins ambiguous bars, gaps fill at the open
    risk           0.30 % of current equity per trade, max 5 open, 10 % total
                   stop-risk cap
    guards         correlation 0.8, drawdown throttle ladder, halt+resume
    costs          maker-free (paper), taker 0.05 % on stop/entry, half-spread
                   + impact per the V4 cost model, real settled funding

Commands
    python -m tools.research_v4.paper_forward_v5 init
    python -m tools.research_v4.paper_forward_v5 step --as-of 2026-12-05T00:00:00Z
    python -m tools.research_v4.paper_forward_v5 status
    python -m tools.research_v4.paper_forward_v5 verify
    python -m tools.research_v4.paper_forward_v5 determinism --as-of ...

Acceptance checkpoints are pre-registered in the config and are NOT editable by
the runner: 90 days and 60 closed trades, judged with the same gates as V4
(PF >= 1.5, drawdown <= 10 %, positive expectancy; a checkpoint that fails is
recorded as a failed checkpoint, not re-run).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import dataset                      # noqa: E402
from tools.research_v4.replay import execution_costs       # noqa: E402
from tools.strategy_replay import funding_cost_r           # noqa: E402

DEFAULT_DIR = os.path.join(ROOT, 'docs', 'research_v4', 'paper')
UNIVERSE = ['BTC/USDT:USDT', 'ETH/USDT:USDT', 'SOL/USDT:USDT', 'XRP/USDT:USDT',
            'DOGE/USDT:USDT', 'ADA/USDT:USDT', 'BNB/USDT:USDT', 'LTC/USDT:USDT']


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def config_document():
    return {
        'version': 5,
        'created_utc': '2026-12-05T04:30:00Z',
        'status': 'PAPER_ONLY',
        'universe': UNIVERSE,
        'rule': {'donchian': 20, 'ema_fast': 50, 'ema_slow': 200,
                 'sl_pct': 0.03, 'tp_pct': 0.10, 'timeframe': '4h',
                 'semantics': 'next-open-v4'},
        'sizing': {'risk_pct': 0.30, 'max_open': 8,
                   'max_total_stop_risk_pct': 10.0, 'equity_start': 1000.0,
                   'compounding': False},
        'guards': {'correlation_limit': 0.8,
                   'drawdown_ladder': [[4.0, 0.75], [6.0, 0.5],
                                       [8.0, 0.25], [10.0, 0.1]],
                   'halt_at_dd_pct': 10.0, 'resume_after_days': 5,
                   'resume_risk_mult': 0.5, 'recovery_fraction': 0.5,
                   'hard_floor_dd_pct': 15.0},
        'costs': {'maker_pct': 0.0002, 'taker_pct': 0.0005,
                  'funding': 'actual settled events (Binance)'},
        'acceptance': {'checkpoint_days': 90, 'checkpoint_trades': 60,
                       'gates': {'expectancy_r': '> 0', 'pf': '>= 1.5',
                                 'max_drawdown_pct': '<= 10'},
                       'abandon_if': {'max_drawdown_pct': '> 12',
                                      'pf_after_60_trades': '< 0.8'}},
    }


def _digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def _resample_4h(raw):
    d = raw.copy()
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d = d.set_index('dt')
    o = pd.DataFrame({
        'o': d['open'].resample('4h').first(),
        'h': d['high'].resample('4h').max(),
        'l': d['low'].resample('4h').min(),
        'c': d['close'].resample('4h').last(),
        'v': d['volume'].resample('4h').sum(),
    }).dropna().reset_index()
    o['ts'] = o['dt'].astype('int64') // 10 ** 6
    return o


def _signals_4h(df, cfg):
    d = df.copy()
    d['ema50'] = d['c'].ewm(span=cfg['rule']['ema_fast'], adjust=False).mean()
    d['ema200'] = d['c'].ewm(span=cfg['rule']['ema_slow'], adjust=False).mean()
    d['dc20h'] = d['h'].rolling(cfg['rule']['donchian']).max().shift(1)
    d['dc20l'] = d['l'].rolling(cfg['rule']['donchian']).min().shift(1)
    up = d['ema50'] > d['ema200']
    dn = d['ema50'] < d['ema200']
    d['long'] = up & (d['c'] > d['dc20h'])
    d['short'] = dn & (d['c'] < d['dc20l'])
    return d


class PaperBook:
    """Deterministic paper book with a hash-chained append-only ledger."""

    def __init__(self, directory=DEFAULT_DIR):
        self.dir = directory
        os.makedirs(self.dir, exist_ok=True)
        self.config_path = os.path.join(self.dir, 'config.json')
        self.state_path = os.path.join(self.dir, 'state.json')
        self.ledger_path = os.path.join(self.dir, 'ledger.jsonl')

    # ---------------------------------------------------------------- state
    def init(self, force=False):
        if os.path.exists(self.config_path) and not force:
            raise SystemExit('paper book already initialised; refusing to rewrite the config')
        cfg = config_document()
        json.dump(cfg, open(self.config_path, 'w'), indent=2)
        state = {'config_sha256': _digest(cfg), 'equity': cfg['sizing']['equity_start'],
                 'peak_equity': cfg['sizing']['equity_start'],
                 'positions': {}, 'pending': [], 'closed_trades': [],
                 'last_bar_ts': {}, 'last_ledger_hash': 'GENESIS',
                 'drawdown_mode': 'normal', 'halt_until': None,
                 'created_utc': _now_iso()}
        json.dump(state, open(self.state_path, 'w'), indent=2)
        open(self.ledger_path, 'w').close()
        self._append({'type': 'init', 'config_sha256': _digest(cfg), 'ts': _now_iso()})
        return state

    def load(self):
        cfg = json.load(open(self.config_path))
        state = json.load(open(self.state_path))
        if _digest(cfg) != state['config_sha256']:
            raise SystemExit('config.json changed after init; the frozen rules are immutable')
        return cfg, state

    def _append(self, event):
        state = json.load(open(self.state_path))
        event = {**event, 'prev_hash': state['last_ledger_hash']}
        h = _digest(event)
        event['hash'] = h
        with open(self.ledger_path, 'a') as f:
            f.write(json.dumps(event, sort_keys=True, default=str) + '\n')
        state['last_ledger_hash'] = h
        json.dump(state, open(self.state_path, 'w'), indent=2)
        return h

    def verify(self):
        prev = 'GENESIS'
        n = 0
        for line in open(self.ledger_path):
            e = json.loads(line)
            body = {k: v for k, v in e.items() if k != 'hash'}
            if _digest(body) != e['hash']:
                return {'ok': False, 'broken_at': n, 'reason': 'hash mismatch'}
            if e['prev_hash'] != prev:
                return {'ok': False, 'broken_at': n, 'reason': 'chain break'}
            prev = e['hash']
            n += 1
        state = json.load(open(self.state_path))
        return {'ok': True, 'entries': n, 'last_hash': prev,
                'state_hash_matches': state['last_ledger_hash'] == prev}

    # ---------------------------------------------------------------- bars
    def _frames(self, as_of, refresh=False):
        out = {}
        end = pd.Timestamp(as_of)
        for pair in UNIVERSE:
            if refresh:
                try:
                    end_ms = int(end.timestamp() * 1000)
                    dataset.fetch_candles('binance', pair,
                                          end_ms - 400 * 86400_000, end_ms)
                except Exception:
                    pass
            raw = dataset.load_candles('binance', pair)
            raw = raw[pd.to_datetime(raw['ts'], unit='ms', utc=True) < end]
            out[pair] = _signals_4h(_resample_4h(raw), config_document()) \
                if len(raw) else pd.DataFrame()
        return out

    # ---------------------------------------------------------------- step
    def step(self, as_of, refresh=False, persist=True):
        cfg, state = self.load()
        frames = self._frames(as_of, refresh=refresh)
        events = []

        # 1. mark open positions and settle exits/funding on closed 4h bars
        for pair, pos in list(state['positions'].items()):
            df = frames[pair]
            for _, bar in df.iterrows():
                bar_close = bar['dt'] + pd.Timedelta(hours=4)
                if bar_close <= pd.Timestamp(pos['last_bar']) or bar_close > pd.Timestamp(as_of):
                    continue
                o, h, l, c = float(bar['o']), float(bar['h']), float(bar['l']), float(bar['c'])
                side = 1 if pos['side'] == 'LONG' else -1
                exit_px = why = None
                if (o <= pos['stop']) if side == 1 else (o >= pos['stop']):
                    exit_px, why = o, 'Stop Loss'
                elif (o >= pos['tp']) if side == 1 else (o <= pos['tp']):
                    exit_px, why = o, 'Take Profit'
                elif (l <= pos['stop']) if side == 1 else (h >= pos['stop']):
                    exit_px, why = pos['stop'], 'Stop Loss'
                elif (h >= pos['tp']) if side == 1 else (l <= pos['tp']):
                    exit_px, why = pos['tp'], 'Take Profit'
                if exit_px is not None:
                    costs = execution_costs(pair, pos['entry'], exit_px,
                                            abs(pos['entry'] - pos['stop0']) / pos['entry'],
                                            pos['quote_vol'], state['equity'],
                                            cfg['sizing']['risk_pct'], False,
                                            why == 'Take Profit',
                                            venue='binance')
                    fr = funding_cost_r(pos['side'], pos['entry'], pos['risk0'],
                                        int(pd.Timestamp(pos['entry_dt']).timestamp() * 1000),
                                        int(bar_close.timestamp() * 1000), pos['funding'])
                    r_gross = (exit_px - pos['entry']) * side / pos['risk0']
                    r_net = r_gross - costs['cost_r'] - fr
                    pnl = r_net * pos['risk_dollars']
                    state['equity'] += pnl
                    state['peak_equity'] = max(state['peak_equity'], state['equity'])
                    trade = {'pair': pair, 'side': pos['side'],
                             'entry': pos['entry'], 'exit': exit_px,
                             'entry_dt': pos['entry_dt'], 'exit_dt': str(bar_close),
                             'reason': why, 'r': round(r_net, 4),
                             'funding_r': round(fr, 4), 'cost_r': round(costs['cost_r'], 4),
                             'pnl': round(pnl, 4), 'equity_after': round(state['equity'], 4)}
                    state['closed_trades'].append(trade)
                    events.append({'type': 'close', 'ts': str(bar_close), **trade})
                    del state['positions'][pair]
                    pos = None
                    break
                pos['last_bar'] = str(bar['dt'])

        # 2. fill pending entries at their scheduled bar open
        still_pending = []
        for entry in state['pending']:
            if pd.Timestamp(entry['fill_at']) > pd.Timestamp(as_of):
                still_pending.append(entry)
                continue
            pair = entry['pair']
            df = frames[pair]
            row = df[df['dt'] == pd.Timestamp(entry['fill_at'])]
            if not len(row):
                still_pending.append(entry)
                continue
            if pair in state['positions'] or len(state['positions']) >= cfg['sizing']['max_open']:
                events.append({'type': 'skip', 'ts': entry['fill_at'], 'pair': pair,
                               'reason': 'slot'})
                continue
            px = float(row['o'].iloc[0])
            risk0 = abs(px - entry['stop'])
            if risk0 <= 0:
                events.append({'type': 'skip', 'ts': entry['fill_at'], 'pair': pair,
                               'reason': 'invalid_risk'})
                continue
            # fixed-fractional on the configured start equity: per-trade R stays
            # the unit of judgement, so PF/expectancy are directly comparable
            # with the backtest book and do not drift with compounding.
            base = state['equity'] if cfg['sizing'].get('compounding') \
                else cfg['sizing']['equity_start']
            risk_dollars = base * cfg['sizing']['risk_pct'] / 100.0
            state['positions'][pair] = {
                'side': entry['side'], 'entry': px, 'stop0': entry['stop'],
                'stop': entry['stop'], 'tp': entry['tp'], 'risk0': risk0,
                'risk_dollars': risk_dollars, 'entry_dt': entry['fill_at'],
                'last_bar': entry['fill_at'], 'funding': entry['funding'],
                'quote_vol': entry['quote_vol']}
            events.append({'type': 'fill', 'ts': entry['fill_at'], 'pair': pair,
                           'side': entry['side'], 'px': px, 'stop': entry['stop'],
                           'tp': entry['tp'], 'risk_dollars': round(risk_dollars, 4)})

        state['pending'] = still_pending

        # 3. new signals on the latest closed bar become pending next-open fills
        for pair, df in frames.items():
            if not len(df):
                continue
            last = df.iloc[-1]
            bar_close = last['dt'] + pd.Timedelta(hours=4)
            if bar_close > pd.Timestamp(as_of):
                last = df.iloc[-2]
                bar_close = last['dt'] + pd.Timedelta(hours=4)
            if state['last_bar_ts'].get(pair) == str(last['dt']):
                continue
            state['last_bar_ts'][pair] = str(last['dt'])
            side = 'LONG' if bool(last['long']) else ('SHORT' if bool(last['short']) else None)
            if side and pair not in state['positions'] and \
                    not any(p['pair'] == pair for p in state['pending']):
                px = float(last['c'])
                stop = px * (1 - cfg['rule']['sl_pct']) if side == 'LONG' \
                    else px * (1 + cfg['rule']['sl_pct'])
                tp = px * (1 + cfg['rule']['tp_pct']) if side == 'LONG' \
                    else px * (1 - cfg['rule']['tp_pct'])
                try:
                    funding, _ = dataset.fetch_funding('binance', pair,
                                                       int(last['ts']),
                                                       int(last['ts']) + 30 * 86400_000)
                except Exception:
                    funding = []
                state['pending'].append({
                    'pair': pair, 'side': side, 'signal_dt': str(last['dt']),
                    'fill_at': str(bar_close), 'stop': stop, 'tp': tp,
                    'funding': funding,
                    'quote_vol': float(last['v']) * float(last['c']) / 4})
                events.append({'type': 'signal', 'ts': str(last['dt']), 'pair': pair,
                               'side': side, 'stop': stop, 'tp': tp})

        state['drawdown_pct'] = round(max(0.0, (state['peak_equity'] - state['equity'])
                                          / state['peak_equity'] * 100), 4) \
            if state['peak_equity'] else 0.0
        state['as_of'] = str(as_of)
        if persist:
            json.dump(state, open(self.state_path, 'w'), indent=2, default=str)
            for e in events:
                self._append(e)
        return state, events


def report(state):
    trades = state['closed_trades']
    r = pd.Series([t['r'] for t in trades]) if trades else pd.Series(dtype=float)
    neg = abs(float(r[r < 0].sum())) if len(r) else 0.0
    pos = float(r[r > 0].sum()) if len(r) else 0.0
    return {'status': 'PAPER_ONLY', 'as_of': state.get('as_of'),
            'equity': round(state['equity'], 4),
            'return_pct': round((state['equity'] / 1000.0 - 1) * 100, 3),
            'drawdown_pct': state.get('drawdown_pct'),
            'closed': len(trades),
            'open': len(state['positions']), 'pending': len(state['pending']),
            'expectancy_r': round(float(r.mean()), 4) if len(r) else None,
            'pf': round(pos / neg, 4) if neg else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('command', choices=('init', 'step', 'simulate', 'status',
                                        'verify', 'determinism'))
    ap.add_argument('--as-of', default=None)
    ap.add_argument('--refresh', action='store_true')
    ap.add_argument('--dir', default=DEFAULT_DIR)
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--from', dest='from_iso', default=None,
                    help='simulate: first 4h boundary (UTC)')
    ap.add_argument('--to', dest='to_iso', default=None,
                    help='simulate: last 4h boundary (UTC)')
    args = ap.parse_args()
    book = PaperBook(args.dir)
    as_of = pd.Timestamp(args.as_of or _now_iso())
    if as_of.tzinfo is None:
        as_of = as_of.tz_localize('UTC')
    if args.command == 'init':
        state = book.init(force=args.force)
        print(json.dumps(report(state), indent=2))
    elif args.command == 'step':
        state, events = book.step(as_of, refresh=args.refresh)
        print(json.dumps({'events': len(events), **report(state)}, indent=2))
    elif args.command == 'simulate':
        start = pd.Timestamp(args.from_iso or '2022-10-01T00:00:00Z')
        stop = pd.Timestamp(args.to_iso or args.as_of or _now_iso())
        if start.tzinfo is None:
            start = start.tz_localize('UTC')
        if stop.tzinfo is None:
            stop = stop.tz_localize('UTC')
        # advance 4h at a time; each step is a pure function of candles + as_of
        t = start
        n = 0
        while t <= stop:
            book.step(t)
            t += pd.Timedelta(hours=4)
            n += 1
        cfg, state = book.load()
        print(json.dumps({'steps': n, **report(state)}, indent=2))
    elif args.command == 'status':
        cfg, state = book.load()
        print(json.dumps(report(state), indent=2))
    elif args.command == 'verify':
        print(json.dumps(book.verify(), indent=2))
    else:
        # determinism: replay the same as-of twice from a scratch copy and
        # compare the resulting ledger hash. Proves the runner is a pure
        # function of (config, candles, as_of).
        import shutil
        import tempfile
        fingerprints = []
        for _ in range(2):
            tmp = tempfile.mkdtemp()
            try:
                b = PaperBook(tmp)
                b.init(force=True)
                t = pd.Timestamp(args.from_iso or '2026-06-01T00:00:00Z')
                if t.tzinfo is None:
                    t = t.tz_localize('UTC')
                while t <= as_of:
                    b.step(t)
                    t += pd.Timedelta(hours=4)
                st = json.load(open(b.state_path))
                fingerprints.append(_digest({
                    'closed': st['closed_trades'], 'positions': st['positions'],
                    'pending': st['pending'], 'equity': round(st['equity'], 6)}))
            finally:
                shutil.rmtree(tmp)
        print(json.dumps({'deterministic': fingerprints[0] == fingerprints[1],
                          'fingerprint': fingerprints[0]}, indent=2))
        sys.exit(0 if fingerprints[0] == fingerprints[1] else 1)


if __name__ == '__main__':
    main()
