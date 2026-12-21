#!/usr/bin/env python3
"""V22 exact live-vs-frozen parity check for C2 and VOL forward paper books.

Uses fresh Binance public 4h/1m/funding data and the exact indicator/signal
functions imported from the frozen research code. No live state is modified.
"""
from __future__ import annotations
import importlib.util, json, sys
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd
import ta

ROOT = Path('/home/ubuntu/edge-v22')
EVID = ROOT / 'research/external_tech/evidence/v22'
DATA = Path('/tmp/ve-v22')
TF4 = 14_400_000
SNAP = json.load(open(EVID / 'forward_paper_snapshot.json'))

sys.path.insert(0, '/home/ubuntu/edge-research-v4')
sys.path.insert(0, '/home/ubuntu/edge-research-v4/tools')
from tools.research_v4.regime_framework import classify, _signal  # noqa: E402
from tools.research_v4.crypto_trend import _atr  # noqa: E402


def load_4h(pair):
    p = DATA / f"binance_{pair.split('/')[0].upper()}USDT_4h.csv"
    df = pd.read_csv(p).rename(columns={'open': 'o', 'high': 'h', 'low': 'l',
                                        'close': 'c', 'volume': 'v'})
    df['ts'] = df['ts'].astype('int64')
    df['dt'] = pd.to_datetime(df['ts'], unit='ms', utc=True)
    d = df.copy().reset_index(drop=True)
    d['dc20h'] = d['h'].rolling(20).max().shift(1)
    d['dc20l'] = d['l'].rolling(20).min().shift(1)
    d['ema20'] = d['c'].ewm(span=20, adjust=False).mean()
    d['ema50'] = d['c'].ewm(span=50, adjust=False).mean()
    d['ema200'] = d['c'].ewm(span=200, adjust=False).mean()
    d['rsi'] = ta.momentum.RSIIndicator(d['c'], window=14).rsi()
    d['adx'] = ta.trend.ADXIndicator(d['h'], d['l'], d['c'], window=14).adx()
    d['atr'] = _atr(d)
    d['vol_ratio'] = d['v'] / d['v'].rolling(20).mean()
    d['sma20'] = d['c'].rolling(20).mean()
    d['std20'] = d['c'].rolling(20).std()
    return d


def load_funding(pair):
    p = DATA / f"binance_{pair.split('/')[0].upper()}USDT_funding.json"
    return {int(k): float(v) for k, v in json.load(open(p)).items()}


def last_rate_at(fr, ms):
    cand = [(ts, r) for ts, r in fr.items() if ts <= ms]
    if not cand:
        return None, None
    ts, r = max(cand)
    return r, ts


def simulate_frozen(d, i, dist, max_bars, entry=None, stop=None, target=None):
    side = 1 if _signal('trend_pullback', d, i, classify(d, i)[0])[0] == 'LONG' else -1
    if entry is None:
        entry = float(d['o'].iloc[i + 1])
    if stop is None:
        stop = entry - side * dist
    if target is None:
        target = entry + side * 3.0 * abs(entry - stop)
    risk0 = abs(entry - stop)
    n = len(d)
    exit_px = exit_i = why = None
    for j in range(i + 1, n):
        op, hi, lo = (float(d['o'].iloc[j]), float(d['h'].iloc[j]),
                      float(d['l'].iloc[j]))
        if (op <= stop) if side == 1 else (op >= stop):
            exit_px, exit_i, why = op, j, 'Stop Loss'; break
        if (op >= target) if side == 1 else (op <= target):
            exit_px, exit_i, why = op, j, 'Take Profit'; break
        if (lo <= stop) if side == 1 else (hi >= stop):
            exit_px, exit_i, why = stop, j, 'Stop Loss'; break
        if (hi >= target) if side == 1 else (lo <= target):
            exit_px, exit_i, why = target, j, 'Take Profit'; break
        if j - i >= max_bars:
            exit_px, exit_i, why = float(d['c'].iloc[j]), j, 'Time'; break
    if exit_px is None:
        exit_i = n - 1
        exit_px, why = float(d['c'].iloc[exit_i]), 'End of Data'
    return {
        'side': 'LONG' if side == 1 else 'SHORT',
        'entry': entry, 'stop': stop, 'target': target, 'risk0': risk0,
        'exit': exit_px, 'exit_ms': int(d['ts'].iloc[exit_i]) + TF4,
        'reason': why, 'exit_bar_ts': int(d['ts'].iloc[exit_i]),
    }


def main():
    out = {'generated_utc': datetime.now(timezone.utc).isoformat(),
           'c2': {}, 'c2_filtered_events': {}, 'vol': []}

    # ---- C2 ----
    for book in ['c2_original', 'c2_ft', 'c2_short']:
        obj = SNAP[book]
        opens = {e['id']: e for e in obj['events'] if e.get('kind') == 'open'}
        rows = []
        for t in obj['closed']:
            pair = t['pair']
            d = load_4h(pair)
            sig_ts = int(t['entry_ms']) - TF4
            idx = d.index[d['ts'] == sig_ts]
            rec = {'id': t['id'], 'pair': pair, 'side': t['side'],
                   'live_entry_ms': int(t['entry_ms']), 'live_entry': float(t['entry']),
                   'live_exit_ms': int(t['exit_ms']), 'live_exit': float(t['exit']),
                   'live_reason': t['reason'], 'live_r': t['r'],
                   'live_bars': t.get('bars')}
            if not len(idx):
                rec['error'] = 'signal bar not in fresh data'
                rows.append(rec); continue
            i = int(idx[0])
            regime, conf = classify(d, i)
            sig = _signal('trend_pullback', d, i, regime)
            op = opens.get(t['id'], {})
            live_stop = float(op.get('stop')) if op else None
            live_target = float(op.get('target')) if op else None
            live_dist = abs(float(t['entry']) - live_stop) if live_stop else abs(float(t['risk_dollars']) / float(t['qty']))
            rec.update({
                'signal_bar_ts': sig_ts,
                'recomputed': {
                    'regime': regime, 'regime_conf': conf,
                    'adx': round(float(d['adx'].iloc[i]), 2),
                    'rsi': round(float(d['rsi'].iloc[i]), 2),
                    'atr_pct': round(float(d['atr'].iloc[i] / d['c'].iloc[i]), 5),
                    'vol_ratio': round(float(d['vol_ratio'].iloc[i]), 3),
                },
                'recorded_indicators': {
                    'regime_conf': t.get('regime_conf'), 'adx': t.get('adx'),
                    'rsi': t.get('rsi'), 'atr_pct': t.get('atr_pct'),
                    'vol_ratio': t.get('vol_ratio'),
                },
                'indicator_match': {
                    'adx': (t.get('adx') is not None and abs(float(t['adx']) - float(d['adx'].iloc[i])) < 0.006),
                    'rsi': (t.get('rsi') is not None and abs(float(t['rsi']) - float(d['rsi'].iloc[i])) < 0.006),
                    'atr_pct': (t.get('atr_pct') is not None and abs(float(t['atr_pct']) - float(d['atr'].iloc[i] / d['c'].iloc[i])) < 0.000006),
                    'vol_ratio': (t.get('vol_ratio') is not None and abs(float(t['vol_ratio']) - float(d['vol_ratio'].iloc[i])) < 0.0006),
                },
                'signal': list(sig) if sig else None,
                'signal_side_match': bool(sig and sig[0] == t['side']),
                'signal_dist_matches_live_risk0': bool(sig and abs(float(sig[1]) - live_dist) <= max(1e-8, 1e-5 * live_dist)),
                'live_dist': live_dist, 'live_stop': live_stop, 'live_target': live_target,
            })
            # funding gate at entry
            fr = load_funding(pair)
            rate, rate_ts = last_rate_at(fr, int(t['entry_ms']))
            side = 1 if t['side'] == 'LONG' else -1
            carry = None if rate is None else -side * rate
            gate_ok = True
            if book == 'c2_ft':
                gate_ok = carry is not None and carry >= 0.00005
            elif book == 'c2_short':
                gate_ok = t['side'] == 'SHORT' and carry is not None and carry >= 0.00005
            rec.update({'funding_rate_at_entry': rate, 'funding_rate_ts': rate_ts,
                        'carry_at_entry': carry, 'gate_allows_at_entry': bool(gate_ok)})
            # frozen simulation from next bar open
            if sig:
                sim = simulate_frozen(d, i, float(sig[1]), 30)
                sim_live_entry = simulate_frozen(d, i, float(sig[1]), 30,
                                                 entry=float(t['entry']), stop=live_stop,
                                                 target=live_target)
                rec['frozen_sim'] = {**sim,
                    'reason_match': sim['reason'] == t['reason'],
                    'exit_ms_match': abs(sim['exit_ms'] - int(t['exit_ms'])) <= TF4,
                    'entry_diff_bp': round((sim['entry'] - float(t['entry'])) / float(t['entry']) * 10000, 3),
                    'entry_diff_r': round((sim['entry'] - float(t['entry'])) * side / live_dist, 4),
                }
                rec['frozen_sim_live_entry'] = {**sim_live_entry,
                    'reason_match': sim_live_entry['reason'] == t['reason'],
                    'exit_ms_match': abs(sim_live_entry['exit_ms'] - int(t['exit_ms'])) <= TF4,
                }
                rec['live_exit_during_entry_bar'] = bool(int(t['exit_ms']) <= int(t['entry_ms']) + TF4)
                # Diagnose mismatch category
                if not rec['frozen_sim']['reason_match'] or not rec['frozen_sim']['exit_ms_match']:
                    if rec['frozen_sim_live_entry']['reason_match'] and rec['frozen_sim_live_entry']['exit_ms_match']:
                        rec['mismatch_cause'] = 'live_midbar_entry_price_shift'
                    elif rec['live_exit_during_entry_bar']:
                        rec['mismatch_cause'] = 'entry_bar_1m_after_fill_vs_4h_bar'
                    else:
                        rec['mismatch_cause'] = 'path_or_stop_level_divergence'
                else:
                    rec['mismatch_cause'] = None
            rows.append(rec)
        out['c2'][book] = rows

        # filtered events parity
        frows = []
        for e in obj['events']:
            if e.get('kind') != 'filtered':
                continue
            pair = e['pair']
            fr = load_funding(pair)
            sb = datetime.fromisoformat(e['signal_bar']).replace(tzinfo=timezone.utc)
            entry_ms = int(sb.timestamp() * 1000) + TF4
            rate, rts = last_rate_at(fr, entry_ms)
            side = 1 if e['side'] == 'LONG' else -1
            carry = -side * rate if rate is not None else None
            allowed = carry is not None and carry >= 0.00005 and (book != 'c2_short' or e['side'] == 'SHORT')
            frows.append({'signal_bar': e['signal_bar'], 'pair': pair, 'side': e['side'],
                          'recorded_rate': e.get('rate'), 'recorded_carry': e.get('carry'),
                          'recomputed_rate': rate, 'recomputed_carry': carry,
                          'rate_match': rate is not None and abs(rate - float(e.get('rate'))) < 1e-9,
                          'carry_match': carry is not None and abs(carry - float(e.get('carry'))) < 1e-9,
                          'recomputed_allows': bool(allowed)})
        out['c2_filtered_events'][book] = frows

    # ---- VOL ----
    spec = importlib.util.spec_from_file_location(
        'vol_engine', '/home/ubuntu/edge-vol-funding/tools/research_v4/vol_funding_paper_engine.py')
    vol = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vol)
    vobj = SNAP['vol_funding']
    vopens = {e['id']: e for e in vobj['events'] if e.get('kind') == 'open'}
    for t in vobj['closed']:
        pair = t['pair']
        df = pd.read_csv(DATA / f"binance_{pair.split('/')[0].upper()}USDT_4h.csv").rename(
            columns={'open': 'o', 'high': 'h', 'low': 'l', 'close': 'c', 'volume': 'v'})
        df['ts'] = df['ts'].astype('int64')
        df['dt'] = pd.to_datetime(df['ts'], unit='ms', utc=True)
        dd = vol.add_indicators(df)
        sig_ts = int(t.get('signal_bar_ms') or (int(t['entry_ms']) - TF4))
        idx = dd.index[dd['ts'] == sig_ts]
        rec = {'id': t['id'], 'pair': pair, 'side': t['side'],
               'signal_bar_ts': sig_ts, 'live_entry': t['entry'], 'live_exit': t['exit'],
               'live_reason': t['reason'], 'live_r': t['r'],
               'recorded_atr_pct_rank': t.get('atr_pct_rank'),
               'recorded_atr_pct': t.get('atr_pct')}
        if len(idx):
            i = int(idx[0])
            sig = vol.signal_at(dd, i)
            rec.update({'recomputed': {
                'atr_pct_rank': round(float(dd['atr_pct_rank'].iloc[i]), 4),
                'atr_pct': round(float(dd['atr'].iloc[i] / dd['c'].iloc[i]), 5)},
                'signal': list(sig) if sig else None,
                'signal_side_match': bool(sig and sig[0] == t['side']),
                'signal_dist_match': bool(sig and abs(float(sig[1]) - abs(float(t['entry']) - float(vopens[t['id']]['stop']))) < 1e-4)})
            if sig:
                # simulate frozen 4h exit with VOL max bars 20 and 3R target
                side = 1 if t['side'] == 'LONG' else -1
                entry = float(dd['o'].iloc[i + 1])
                stop = entry - side * float(sig[1])
                target = entry + side * float(sig[2]) * abs(entry - stop)
                n = len(dd)
                ex = None
                for j in range(i + 1, n):
                    op, hi, lo = float(dd['o'].iloc[j]), float(dd['h'].iloc[j]), float(dd['l'].iloc[j])
                    if (op <= stop) if side == 1 else (op >= stop):
                        ex = (op, j, 'Stop Loss'); break
                    if (op >= target) if side == 1 else (op <= target):
                        ex = (op, j, 'Take Profit'); break
                    if (lo <= stop) if side == 1 else (hi >= stop):
                        ex = (stop, j, 'Stop Loss'); break
                    if (hi >= target) if side == 1 else (lo <= target):
                        ex = (target, j, 'Take Profit'); break
                    if j - i >= 20:
                        ex = (float(dd['c'].iloc[j]), j, 'Time'); break
                if ex:
                    rec['frozen_sim'] = {'entry': entry, 'stop': stop, 'target': target,
                                         'exit': ex[0], 'reason': ex[2],
                                         'exit_ms': int(dd['ts'].iloc[ex[1]]) + TF4,
                                         'reason_match': ex[2] == t['reason'],
                                         'exit_ms_match': abs(int(dd['ts'].iloc[ex[1]]) + TF4 - int(t['exit_ms'])) <= TF4}
                # simulate with live entry/stop/target on 4h bars
                lstop = float(vopens[t['id']]['stop']); ltarget = float(vopens[t['id']]['target'])
                exl = None
                for j in range(i + 1, n):
                    op, hi, lo = float(dd['o'].iloc[j]), float(dd['h'].iloc[j]), float(dd['l'].iloc[j])
                    if (op <= lstop) if side == 1 else (op >= lstop):
                        exl = (op, j, 'Stop Loss'); break
                    if (op >= ltarget) if side == 1 else (op <= ltarget):
                        exl = (op, j, 'Take Profit'); break
                    if (lo <= lstop) if side == 1 else (hi >= lstop):
                        exl = (lstop, j, 'Stop Loss'); break
                    if (hi >= ltarget) if side == 1 else (lo <= ltarget):
                        exl = (ltarget, j, 'Take Profit'); break
                    if j - i >= 20:
                        exl = (float(dd['c'].iloc[j]), j, 'Time'); break
                if exl:
                    rec['frozen_sim_live_entry'] = {'exit': exl[0], 'reason': exl[2],
                                                    'exit_ms': int(dd['ts'].iloc[exl[1]]) + TF4,
                                                    'reason_match': exl[2] == t['reason'],
                                                    'exit_ms_match': abs(int(dd['ts'].iloc[exl[1]]) + TF4 - int(t['exit_ms'])) <= TF4}
        fr = load_funding(pair)
        rate, rts = last_rate_at(fr, int(t['entry_ms']))
        side = 1 if t['side'] == 'LONG' else -1
        carry = -side * rate if rate is not None else None
        rec.update({'funding_rate_at_entry': rate, 'carry_at_entry': carry,
                    'recorded_rate': t.get('funding_rate_entry'),
                    'recorded_carry': t.get('carry_entry'),
                    'gate_allows_at_entry': bool(carry is not None and carry >= 0.00005)})
        out['vol'].append(rec)

    (EVID / 'forward_parity_v22.json').write_text(json.dumps(out, indent=2, default=str) + '\n')

    # markdown summary
    lines = ['# V22 Live Paper vs Frozen Simulator Parity', '',
             f"Generated {out['generated_utc']}. Fresh public Binance USD-M 4h/funding data; "
             "exact frozen indicator/signal functions from `regime_framework` and "
             "`vol_funding_paper_engine`.", '']
    for book in ['c2_original', 'c2_ft', 'c2_short']:
        rows = out['c2'][book]
        n = len(rows)
        lines += [f'## {book} ({n} closed trades)', '',
                  '| Metric | Count |', '|---|---|',
                  f"| Indicator values match live record | {sum(1 for r in rows if all(r.get('indicator_match', {}).values()))}/{n} |",
                  f"| Frozen signal generated at same signal bar and side | {sum(1 for r in rows if r.get('signal_side_match'))}/{n} |",
                  f"| Signal ATR distance matches live risk0 | {sum(1 for r in rows if r.get('signal_dist_matches_live_risk0'))}/{n} |",
                  f"| Funding gate allows at entry | {sum(1 for r in rows if r.get('gate_allows_at_entry'))}/{n} |",
                  f"| Frozen next-open simulator exit reason matches live | {sum(1 for r in rows if r.get('frozen_sim', {}).get('reason_match'))}/{n} |",
                  f"| Frozen next-open simulator exit bar within 4h | {sum(1 for r in rows if r.get('frozen_sim', {}).get('exit_ms_match'))}/{n} |",
                  f"| Frozen exit matches when using live entry price/levels | {sum(1 for r in rows if r.get('frozen_sim_live_entry', {}).get('reason_match'))}/{n} |",
                  '']
        mism = [r for r in rows if r.get('frozen_sim') and not (r['frozen_sim']['reason_match'] and r['frozen_sim']['exit_ms_match'])]
        if mism:
            lines += ['| Trade | Live reason/exit | Frozen next-open reason/exit | Frozen live-entry reason/exit | Cause | Entry diff (R) |',
                      '|---|---|---|---|---|---|']
            for r in mism:
                fs = r['frozen_sim']; fl = r.get('frozen_sim_live_entry', {})
                lines.append(f"| {r['id']} | {r['live_reason']} {r['live_exit']} | {fs['reason']} {round(fs['exit'], 6)} | "
                             f"{fl.get('reason')} {round(fl.get('exit', 0), 6)} | {r.get('mismatch_cause')} | {fs.get('entry_diff_r')} |")
            lines.append('')
        frows = out['c2_filtered_events'][book]
        if frows:
            lines += [f"Filtered events: {len(frows)}; funding rate recomputation matches {sum(1 for f in frows if f['rate_match'])}/{len(frows)}; "
                      f"all rejected by gate {sum(1 for f in frows if not f['recomputed_allows'])}/{len(frows)}.", '']
    lines += ['## vol_funding', '',
              '| Trade | Signal side match | Dist match | Frozen sim reason/exit | Frozen live-entry reason/exit | Funding gate |',
              '|---|---|---|---|---|---|']
    for r in out['vol']:
        fs = r.get('frozen_sim', {}); fl = r.get('frozen_sim_live_entry', {})
        lines.append(f"| {r['id']} | {r.get('signal_side_match')} | {r.get('signal_dist_match')} | "
                     f"{fs.get('reason')} {fs.get('exit_ms')} (match {fs.get('reason_match')}/{fs.get('exit_ms_match')}) | "
                     f"{fl.get('reason')} {fl.get('exit_ms')} (match {fl.get('reason_match')}/{fl.get('exit_ms_match')}) | "
                     f"{r.get('gate_allows_at_entry')} |")
    (EVID / 'FORWARD_PARITY_V22.md').write_text('\n'.join(lines) + '\n')

    # console summary
    for book in ['c2_original', 'c2_ft', 'c2_short']:
        rows = out['c2'][book]
        print(book, 'n', len(rows),
              'ind', sum(1 for r in rows if all(r.get('indicator_match', {}).values())),
              'sig', sum(1 for r in rows if r.get('signal_side_match')),
              'dist', sum(1 for r in rows if r.get('signal_dist_matches_live_risk0')),
              'gate', sum(1 for r in rows if r.get('gate_allows_at_entry')),
              'sim_reason', sum(1 for r in rows if r.get('frozen_sim', {}).get('reason_match')),
              'sim_time', sum(1 for r in rows if r.get('frozen_sim', {}).get('exit_ms_match')),
              'liveentry_reason', sum(1 for r in rows if r.get('frozen_sim_live_entry', {}).get('reason_match')),
              'causes', {c: sum(1 for r in rows if r.get('mismatch_cause') == c) for c in set(r.get('mismatch_cause') for r in rows)})
    print('vol', [(r['id'], r.get('signal_side_match'), r.get('signal_dist_match'),
                   r.get('frozen_sim', {}).get('reason'), r.get('frozen_sim', {}).get('reason_match'),
                   r.get('gate_allows_at_entry')) for r in out['vol']])


if __name__ == '__main__':
    main()
