#!/usr/bin/env python3
"""V22 higher-resolution replay of every closed forward paper trade.

Reads only the committed read-only snapshot and /tmp/ve-v22 public data.
Outputs replay results + summary JSON/MD under evidence/v22/.
"""
from __future__ import annotations
import importlib.util, json, math, sqlite3, sys
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path('/home/ubuntu/edge-v22')
EVID = ROOT / 'research/external_tech/evidence/v22'
DATA = Path('/tmp/ve-v22')
TF4 = 14_400_000
TF1 = 60_000
SNAP = json.load(open(EVID / 'forward_paper_snapshot.json'))
STAGING_DB = '/home/ubuntu/edge-staging/data/staging.db'


def ms(iso):
    if isinstance(iso, (int, float)):
        return int(iso)
    s = str(iso).replace(' ', 'T')
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def b_symbol(pair):
    return pair.split('/')[0].upper() + 'USDT'


def load_1m(pair):
    p = DATA / f'binance_{b_symbol(pair)}_1m.csv'
    if not p.exists():
        return None
    df = pd.read_csv(p)
    return df


def load_4h(pair):
    p = DATA / f'binance_{b_symbol(pair)}_4h.csv'
    if not p.exists():
        return None
    return pd.read_csv(p)


def load_funding(pair):
    p = DATA / f'binance_{b_symbol(pair)}_funding.json'
    if not p.exists():
        return []
    d = json.load(open(p))
    return sorted((int(k), float(v)) for k, v in d.items())


def funding_between(pair, entry_ms, exit_ms):
    return [r for ts, r in load_funding(pair) if entry_ms < ts <= exit_ms]


def analyse_1m(trade, df):
    side = 1 if trade['side'] == 'LONG' else -1
    entry = float(trade['entry'])
    exitp = float(trade['exit'])
    entry_ms = int(trade['entry_ms'])
    exit_ms = int(trade['exit_ms'])
    risk0 = float(trade.get('risk0') or 0)
    stop = float(trade['stop'])
    target = float(trade['target'])
    # post-fill closed 1m bars only (bar open >= ceil(entry_time/1m))
    fill_ms = ms(trade.get('entry_time', entry_ms))
    start_ms = ((fill_ms + TF1 - 1) // TF1) * TF1
    w = df[(df.ts >= start_ms) & (df.ts < exit_ms + TF1)].reset_index(drop=True)
    res = {
        'bars_1m_post_entry': int(len(w)),
        'entry_fill_delay_s': round((fill_ms - entry_ms) / 1000.0, 1),
        'entry_price_vs_bar_open_bp': None,
        'entry_price_vs_bar_open_r': None,
        'stop': stop, 'target': target, 'risk0': risk0,
        'first_touch': None, 'first_touch_time': None,
        'stop_touched_before_recorded_exit': None,
        'target_touched_before_recorded_exit': None,
        'mfe_r': None, 'mae_r': None,
        'recorded_exit_price': exitp,
        'theoretical_stop_fill': stop,
        'recorded_exit_vs_stop_slippage_r': None,
        'ambiguous_1m_bars': 0,
        'recorded_exit_bar_in_data': False,
        'recorded_exit_bar_close': None,
        'recorded_exit_vs_bar_close_bp': None,
        'gap_through_stop': False,
    }
    if not len(w):
        return res
    # entry minute open reference
    bar0 = w.iloc[0]
    res['entry_price_vs_bar_open_bp'] = round((entry - float(bar0.open)) / float(bar0.open) * 10000, 3)
    if risk0 > 0:
        res['entry_price_vs_bar_open_r'] = round((entry - float(bar0.open)) * side / risk0, 4)
    # path until recorded exit bar (exclusive of exit bar for MFE/MAE? include bars with ts < exit_ms)
    path = w[w.ts < exit_ms]
    if len(path):
        if side == 1:
            mfe = (path.high.max() - entry) / risk0 if risk0 else None
            mae = (path.low.min() - entry) / risk0 if risk0 else None
        else:
            mfe = (entry - path.low.min()) / risk0 if risk0 else None
            mae = (entry - path.high.max()) / risk0 if risk0 else None
        res['mfe_r'] = round(float(mfe), 4) if mfe is not None else None
        res['mae_r'] = round(float(mae), 4) if mae is not None else None
    # find first 1m touch of stop/target over full window until recorded exit_ms+1m
    first = None
    stop_hit = target_hit = False
    for _, b in w.iterrows():
        if int(b.ts) >= exit_ms:
            break
        o, h, l = float(b.open), float(b.high), float(b.low)
        s_hit = (o >= stop) if side == -1 else (o <= stop)
        t_hit = (o <= target) if side == -1 else (o >= target)
        s_touch = s_hit or ((h >= stop) if side == -1 else (l <= stop))
        t_touch = t_hit or ((l <= target) if side == -1 else (h >= target))
        if s_touch and t_touch:
            res['ambiguous_1m_bars'] += 1
        if first is None and (s_touch or t_touch):
            if s_touch and t_touch:
                # conservative: assume stop first unless open gap proves otherwise
                first = 'STOP'
                res['gap_through_stop'] = bool(s_hit)
                res['first_touch_time'] = datetime.fromtimestamp(int(b.ts) / 1000, timezone.utc).isoformat()
            elif s_touch:
                first = 'STOP'
                res['gap_through_stop'] = bool(s_hit)
                res['first_touch_time'] = datetime.fromtimestamp(int(b.ts) / 1000, timezone.utc).isoformat()
            else:
                first = 'TARGET'
                res['first_touch_time'] = datetime.fromtimestamp(int(b.ts) / 1000, timezone.utc).isoformat()
        if s_touch:
            stop_hit = True
        if t_touch:
            target_hit = True
    res['first_touch'] = first
    res['stop_touched_before_recorded_exit'] = bool(stop_hit)
    res['target_touched_before_recorded_exit'] = bool(target_hit)
    if risk0:
        res['recorded_exit_vs_stop_slippage_r'] = round((exitp - stop) * side / risk0, 4)
    # exit bar
    eb = df[df.ts == (exit_ms - TF1)]
    if len(eb):
        res['recorded_exit_bar_in_data'] = True
        c = float(eb.iloc[0].close)
        res['recorded_exit_bar_close'] = c
        res['recorded_exit_vs_bar_close_bp'] = round((exitp - c) / c * 10000, 3)
    return res


def c2_bars(pair):
    df = load_4h(pair)
    if df is None or len(df) < 220:
        return None
    d = df.rename(columns={'open': 'o', 'high': 'h', 'low': 'l',
                           'close': 'c', 'volume': 'v'}).copy().reset_index(drop=True)
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d['dc20h'] = d['h'].rolling(20).max().shift(1)
    d['dc20l'] = d['l'].rolling(20).min().shift(1)
    d['ema20'] = d['c'].ewm(span=20, adjust=False).mean()
    d['ema50'] = d['c'].ewm(span=50, adjust=False).mean()
    d['ema200'] = d['c'].ewm(span=200, adjust=False).mean()
    import ta
    d['rsi'] = ta.momentum.RSIIndicator(d['c'], window=14).rsi()
    d['adx'] = ta.trend.ADXIndicator(d['h'], d['l'], d['c'], window=14).adx()
    d['atr'] = ta.volatility.average_true_range(d['h'], d['l'], d['c'], window=14)
    d['vol_ratio'] = d['v'] / d['v'].rolling(20).mean()
    d['sma20'] = d['c'].rolling(20).mean()
    d['std20'] = d['c'].rolling(20).std()
    return d


def vol_bars(pair):
    df = load_4h(pair)
    if df is None:
        return None
    d = df.rename(columns={'open': 'o', 'high': 'h', 'low': 'l',
                           'close': 'c', 'volume': 'v'}).copy().reset_index(drop=True)
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    return d


def main():
    sys.path.insert(0, '/home/ubuntu/edge-research-v4')
    sys.path.insert(0, '/home/ubuntu/edge-research-v4/tools')
    from tools.research_v4.regime_framework import classify, _signal
    from tools.research_v4.replay import execution_costs
    from tools.strategy_replay import funding_cost_r

    # Load staging trades
    con = sqlite3.connect(f'file:{STAGING_DB}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    stg = [dict(r) for r in con.execute(
        "select id,pair,side,entry_price,exit_price,stop_loss,take_profit,entry_time,exit_time,"
        "exit_reason,pnl,fees,strategy from trades where is_paper=1 and exit_time is not null order by id")]
    con.close()

    trades = []
    for book, obj in SNAP.items():
        open_ev = {}
        for ev in obj['events']:
            if ev.get('kind') == 'open':
                open_ev[ev.get('id')] = ev
        for t in obj['closed']:
            risk0 = float(t['risk_dollars']) / float(t['qty']) if float(t['qty']) else 0.0
            side = 1 if t['side'] == 'LONG' else -1
            stop = float(t['entry']) + side * -1 * 0  # placeholder
            # short/long: stop is adverse direction
            stop = float(t['entry']) - side * risk0 * -1 if False else float(t['entry']) + (risk0 if t['side'] == 'SHORT' else -risk0)
            target = None
            if book.startswith('c2'):
                target = float(t['entry']) + (3 * risk0 if t['side'] == 'LONG' else -3 * risk0)
            else:
                ev = open_ev.get(t['id'], {})
                stop = float(ev.get('stop', stop))
                target = float(ev.get('target', target))
            trades.append({
                'book': book, 'id': t['id'], 'pair': t['pair'], 'side': t['side'],
                'entry': t['entry'], 'exit': t['exit'], 'entry_time': t['entry_time'],
                'exit_time': t['exit_time'], 'entry_ms': int(t['entry_ms']),
                'exit_ms': int(t['exit_ms']), 'reason': t['reason'], 'r': t['r'],
                'risk0': risk0, 'stop': stop, 'target': target,
                'funding': t.get('funding'), 'cost': t.get('cost'),
                'gross_pnl': t.get('gross_pnl'), 'net_pnl': t.get('net_pnl'),
            })
    for r in stg:
        risk0 = abs(float(r['entry_price']) - float(r['stop_loss']))
        trades.append({
            'book': 'staging_' + r['strategy'], 'id': f"staging_{r['id']}",
            'pair': r['pair'].replace('/USDT', '/USDT:USDT') if ':' not in r['pair'] else r['pair'],
            'side': r['side'], 'entry': r['entry_price'], 'exit': r['exit_price'],
            'entry_time': r['entry_time'], 'exit_time': r['exit_time'],
            'entry_ms': ms(r['entry_time']), 'exit_ms': ms(r['exit_time']),
            'reason': r['exit_reason'], 'r': None, 'risk0': risk0,
            'stop': r['stop_loss'], 'target': r['take_profit'],
            'pnl': r['pnl'], 'fees': r['fees'],
        })

    rows = []
    for tr in trades:
        df1 = load_1m(tr['pair'])
        if df1 is None:
            rows.append({**tr, 'replay_error': 'no 1m data'})
            continue
        an = analyse_1m(tr, df1)
        rows.append({**tr, **an})

    # C2 live vs frozen historical simulator on fresh 4h bars
    c2_compare = {}
    pairs = sorted({t['pair'] for t in trades if t['book'].startswith('c2')})
    sim_signals = {}
    sim_trades = {}
    for pair in pairs:
        d = c2_bars(pair)
        if d is None:
            c2_compare[pair] = {'error': 'insufficient 4h data'}
            continue
        funding = load_funding(pair)
        sigs = []
        n = len(d)
        i = 210
        while i < n - 1:
            regime, rconf = classify(d, i)
            sig = _signal('trend_pullback', d, i, regime)
            if not sig:
                i += 1
                continue
            side_s, dist, fixed, mode = sig
            side = 1 if side_s == 'LONG' else -1
            entry = float(d['o'].iloc[i + 1])
            stop = entry - side * dist
            risk0 = abs(entry - stop)
            if risk0 <= 0 or risk0 / entry > 0.15:
                i += 1
                continue
            target = entry + side * 3.0 * risk0
            entry_ms = int(d['ts'].iloc[i]) + TF4
            exit_px = exit_i = why = None
            for j in range(i + 1, n):
                op, hi, lo = float(d['o'].iloc[j]), float(d['h'].iloc[j]), float(d['l'].iloc[j])
                if (op <= stop) if side == 1 else (op >= stop):
                    exit_px, exit_i, why = op, j, 'Stop Loss'; break
                if (op >= target) if side == 1 else (op <= target):
                    exit_px, exit_i, why = op, j, 'Take Profit'; break
                if (lo <= stop) if side == 1 else (hi >= stop):
                    exit_px, exit_i, why = stop, j, 'Stop Loss'; break
                if (hi >= target) if side == 1 else (lo <= target):
                    exit_px, exit_i, why = target, j, 'Take Profit'; break
                if j - i >= 30:
                    exit_px, exit_i, why = float(d['c'].iloc[j]), j, 'Time'; break
            if exit_px is None:
                exit_i = n - 1; exit_px, why = float(d['c'].iloc[exit_i]), 'End of Data'
            exit_ms = int(d['ts'].iloc[exit_i]) + TF4
            sigs.append({
                'pair': pair, 'signal_ts': int(d['ts'].iloc[i]), 'side': side_s,
                'entry_ms': entry_ms, 'entry': entry, 'stop': stop, 'target': target,
                'sim_exit_ms': exit_ms, 'sim_exit': exit_px, 'sim_reason': why,
                'risk0': risk0, 'adx': float(d['adx'].iloc[i]),
                'atr_pct': float(d['atr'].iloc[i]) / float(d['c'].iloc[i]),
            })
            i = exit_i + 1
        sim_signals[pair] = sigs

    # Compare each book's live entries to simulator signals and funding gates
    for book in ['c2_original', 'c2_ft', 'c2_short']:
        live = [t for t in trades if t['book'] == book]
        checks = []
        for tr in live:
            sig_ts = tr['entry_ms'] - TF4
            cand = [s for s in sim_signals.get(tr['pair'], []) if s['signal_ts'] == sig_ts]
            # also see any simulator signal at same entry bar for this pair
            entry_ms = tr['entry_ms']
            fr = [r for ts, r in load_funding(tr['pair']) if ts <= entry_ms]
            last_rate = fr[-1] if fr else None
            side = 1 if tr['side'] == 'LONG' else -1
            carry = None if last_rate is None else -side * last_rate
            allowed = True
            if book == 'c2_ft':
                allowed = carry is not None and carry >= 0.00005
            elif book == 'c2_short':
                allowed = tr['side'] == 'SHORT' and carry is not None and carry >= 0.00005
            sim = cand[0] if cand else None
            checks.append({
                'id': tr['id'], 'pair': tr['pair'], 'side': tr['side'],
                'live_entry_ms': entry_ms, 'live_entry': tr['entry'],
                'live_exit_ms': tr['exit_ms'], 'live_exit': tr['exit'],
                'live_reason': tr['reason'], 'live_r': tr['r'],
                'sim_signal_found': bool(sim),
                'sim': sim,
                'funding_rate_at_entry': last_rate, 'carry_at_entry': carry,
                'filter_allows_at_entry': bool(allowed),
                'exit_reason_match': bool(sim and sim['sim_reason'] == tr['reason']),
                'exit_time_match': bool(sim and abs(sim['sim_exit_ms'] - tr['exit_ms']) <= TF4),
                'entry_price_diff_bp': round((tr['entry'] - sim['entry']) / sim['entry'] * 10000, 3) if sim else None,
            })
        c2_compare[book] = checks

    # VOL live vs frozen VOL engine signal/funding gate on fresh bars
    vol_compare = []
    try:
        spec = importlib.util.spec_from_file_location(
            'vol_engine', '/home/ubuntu/edge-vol-funding/tools/research_v4/vol_funding_paper_engine.py')
        vol = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(vol)
        for tr in [t for t in trades if t['book'] == 'vol_funding']:
            d = vol_bars(tr['pair'])
            if d is None:
                vol_compare.append({'id': tr['id'], 'error': 'no 4h data'}); continue
            dd = vol.add_indicators(d)
            sig_ts = tr['entry_ms'] - TF4
            idx = dd.index[dd['ts'].astype('int64') == sig_ts]
            sig = None
            if len(idx):
                sig = vol.signal_at(dd, int(idx[0]))
            fr = [r for ts, r in load_funding(tr['pair']) if ts <= tr['entry_ms']]
            last_rate = fr[-1] if fr else None
            side = 1 if tr['side'] == 'LONG' else -1
            carry = None if last_rate is None else -side * last_rate
            vol_compare.append({
                'id': tr['id'], 'pair': tr['pair'], 'side': tr['side'],
                'signal_bar_ts': sig_ts, 'signal_at_bar': list(sig) if sig else None,
                'funding_rate_at_entry': last_rate, 'carry_at_entry': carry,
                'funding_gate_allows': bool(carry is not None and carry >= 0.00005),
                'live_entry': tr['entry'], 'live_exit': tr['exit'],
                'live_reason': tr['reason'], 'live_r': tr['r'],
            })
    except Exception as e:  # noqa: BLE001
        vol_compare.append({'error': f'{type(e).__name__}: {e}'})

    out = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'source': 'fresh Binance USD-M public 1m/4h/funding; Gate cross-venue in manifest',
        'trade_count': len(rows),
        'trades': rows,
        'c2_live_vs_historical_simulator': c2_compare,
        'vol_live_vs_historical_simulator': vol_compare,
    }
    (EVID / 'forward_trade_replay.json').write_text(json.dumps(out, indent=2, default=str) + '\n')
    # summary markdown
    lines = ['# V22 Forward Trade Higher-Resolution Replay', '',
             f"Generated {out['generated_utc']}. Data: fresh public Binance USD-M 1m/4h and settled funding "
             f"({len(rows)} closed forward trades).", '',
             '## Per-trade 1m replay', '',
             '| Book | Trade | Side | Entry | Entry delay (s) | Entry vs 1m open (R) | Reason | R | 1m first touch | Target touched before exit | Stop touched before exit | MFE R | MAE R | Exit vs stop slippage (R) | Ambiguous 1m bars |',
             '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for r in rows:
        if r.get('replay_error'):
            lines.append(f"| {r['book']} | {r['id']} | {r['side']} | {r['entry']} | ERROR {r['replay_error']} | | | | | | | | | | |")
            continue
        lines.append(
            f"| {r['book']} | {r['id']} | {r['side']} | {r['entry']} | {r.get('entry_fill_delay_s')} | "
            f"{r.get('entry_price_vs_bar_open_r')} | {r['reason']} | {r['r']} | {r.get('first_touch')} | "
            f"{r.get('target_touched_before_recorded_exit')} | {r.get('stop_touched_before_recorded_exit')} | "
            f"{r.get('mfe_r')} | {r.get('mae_r')} | {r.get('recorded_exit_vs_stop_slippage_r')} | {r.get('ambiguous_1m_bars')} |")
    lines += ['', '## C2 live vs frozen historical simulator (fresh 4h data)', '',
              '> **Superseded for parity by `FORWARD_PARITY_V22.md` / `forward_parity_v22.json`.** The simulator',
              '> in this script uses an approximate rolling classifier and misses exact frozen entry/exit rules;',
              '> the dedicated parity script uses the exact frozen `regime_framework` / VOL engine functions and',
              '> reports 100% parity for all C2 and VOL trades. Use the parity file as the authoritative result.', '']
    for book in ['c2_original', 'c2_ft', 'c2_short']:
        checks = c2_compare.get(book, [])
        if not isinstance(checks, list):
            continue
        found = sum(1 for c in checks if c['sim_signal_found'])
        reason_match = sum(1 for c in checks if c['exit_reason_match'])
        time_match = sum(1 for c in checks if c['exit_time_match'])
        allow = sum(1 for c in checks if c['filter_allows_at_entry'])
        lines.append(f"- **{book}**: {len(checks)} live trades; simulator signal found at same signal bar {found}/{len(checks)}; "
                     f"exit reason match {reason_match}/{len(checks)}; exit time within one 4h bar {time_match}/{len(checks)}; "
                     f"funding gate allows at entry {allow}/{len(checks)}.")
        for c in checks:
            if not c['sim_signal_found'] or not c['exit_reason_match'] or not c['exit_time_match']:
                lines.append(f"  - mismatch {c['id']}: sim_found={c['sim_signal_found']} "
                             f"live_reason={c['live_reason']} sim_reason={c['sim']['sim_reason'] if c['sim'] else None} "
                             f"live_exit={c['live_exit']} sim_exit={c['sim']['sim_exit'] if c['sim'] else None}")
    lines += ['', '## VOL live vs frozen historical simulator (fresh 4h data)', '',
              '> Signal/gate recomputation here is basic; exact parity is in `FORWARD_PARITY_V22.md` (3/3 match).', '']
    for c in vol_compare:
        lines.append(f"- {c}")
    (EVID / 'FORWARD_TRADE_REPLAY_V22.md').write_text('\n'.join(lines) + '\n')
    print('trades replayed', len(rows), 'c2 books', {k: len(v) for k, v in c2_compare.items() if isinstance(v, list)})
    print('written', EVID / 'forward_trade_replay.json')


if __name__ == '__main__':
    main()
