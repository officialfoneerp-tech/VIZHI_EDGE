#!/usr/bin/env python3
"""V20 C2 drawdown investigation (read-only, descriptive, no rule change).

Reads the live C2 paper state/events and the committed 730-day baseline trade
stream; compares the current drawdown with historical and unseen behaviour.

    /usr/bin/python3 tools/v20_c2_drawdown.py \
      --json research/external_tech/evidence/v20/c2_drawdown_investigation.json \
      --md research/external_tech/evidence/v20/c2_drawdown_investigation.md
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
STATE = Path('/home/ubuntu/c2-paper/state.json')
EVENTS = Path('/home/ubuntu/c2-paper/events.jsonl')
BASELINE = ROOT / 'research/external_tech/evidence/strategy/c2_variants.json'
UNSEEN = ROOT / 'research/external_tech/evidence/v20/c2_unseen_validation.json'
BOOKS = {
    'c2_funding_tailwind': Path('/home/ubuntu/c2-ft-paper/state.json'),
    'c2_short_only': Path('/home/ubuntu/c2-short-paper/state.json'),
    'vol_funding_tailwind': Path('/home/ubuntu/vol-fund-paper/state.json'),
}


def _ts(x):
    return pd.Timestamp(x)


def streak_stats(r_values):
    r = np.asarray(r_values, dtype=float)
    max_streak = cur = 0
    runs = []
    for x in r:
        if x < 0:
            cur += 1
        else:
            if cur:
                runs.append(cur)
            cur = 0
    if cur:
        runs.append(cur)
    max_streak = max(runs) if runs else 0
    return {
        'max_losing_streak': int(max_streak),
        'runs_ge_6': int(sum(1 for x in runs if x >= 6)),
        'runs_ge_8': int(sum(1 for x in runs if x >= 8)),
        'runs_ge_9': int(sum(1 for x in runs if x >= 9)),
        'run_lengths': sorted(runs, reverse=True)[:10],
        'n_losses': int((r < 0).sum()),
        'n_wins': int((r > 0).sum()),
        'win_rate_pct': round(float((r > 0).mean() * 100), 1) if len(r) else None,
    }


def rolling_worst(rows, days):
    """Worst cumulative R over any trailing `days` window by exit time."""
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df['exit'] = pd.to_datetime(df['exit_available_dt'], utc=True)
    df = df.sort_values('exit').reset_index(drop=True)
    r = df['r'].to_numpy(dtype=float)
    t = df['exit'].to_numpy(dtype='datetime64[ns]')
    worst = 0.0
    worst_end = None
    j = 0
    cum = 0.0
    # simple two-pointer on sorted exits; sum trades with exit in [t_i, t_i+days]
    for i in range(len(df)):
        if j < i:
            j = i
            cum = 0.0
        while j < len(df) and (t[j] - t[i]) / np.timedelta64(1, 'D') <= days:
            cum += r[j]
            j += 1
        if cum < worst:
            worst = cum
            worst_end = str(df['exit'].iloc[j - 1])
        cum -= r[i]
    return {'worst_sum_r': round(float(worst), 2), 'end': worst_end}


def max_drawdown_r(r_values):
    r = np.asarray(r_values, dtype=float)
    if not len(r):
        return 0.0
    eq = np.cumsum(r)
    dd = eq - np.maximum.accumulate(eq)
    return float(dd.min())


def summarize_trades(trades, label):
    r = [float(t['r']) for t in trades]
    return {
        'label': label,
        'n': len(trades),
        'win_pct': round(float((np.array(r) > 0).mean() * 100), 1) if r else None,
        'exp_r': round(float(np.mean(r)), 4) if r else None,
        'tot_r': round(float(np.sum(r)), 2),
        'maxdd_r': round(max_drawdown_r(r), 2),
        'streaks': streak_stats(r),
        'worst_3d': rolling_worst(trades, 3),
        'worst_7d': rolling_worst(trades, 7),
    }


def live_analysis():
    s = json.loads(STATE.read_text())
    eh = s.get('equity_history', [])
    peak_val, peak_idx = -1e18, 0
    for i, e in enumerate(eh):
        if float(e['equity']) > peak_val:
            peak_val, peak_idx = float(e['equity']), i
    peak_ts = _ts(eh[peak_idx]['ts'])
    after = eh[peak_idx:]
    trough_idx = min(range(len(after)), key=lambda i: float(after[i]['equity']))
    trough_val = float(after[trough_idx]['equity'])
    trough_ts = _ts(after[trough_idx]['ts'])
    last_ts = _ts(eh[-1]['ts'])
    current = float(s['equity'])
    closed = sorted(s.get('closed', []), key=lambda t: _ts(t['exit_time']))
    for t in closed:
        t['_exit'] = _ts(t['exit_time'])
        t['_entry'] = _ts(t['entry_time'])
    dd_trades = [t for t in closed if t['_exit'] > peak_ts]
    dd_pnl = sum(float(t['net_pnl']) for t in dd_trades)
    dd_r = sum(float(t['r']) for t in dd_trades)
    avg_risk = (sum(float(t.get('risk_dollars', 0)) for t in dd_trades) /
                len(dd_trades)) if dd_trades else None
    streaks = streak_stats([float(t['r']) for t in closed])
    by_pair = {}
    for t in dd_trades:
        k = t['pair']
        by_pair.setdefault(k, {'n': 0, 'net_pnl': 0.0, 'r': 0.0, 'funding': 0.0,
                               'fees': 0.0, 'wins': 0, 'losses': 0})
        b = by_pair[k]
        b['n'] += 1
        b['net_pnl'] += float(t['net_pnl'])
        b['r'] += float(t['r'])
        b['funding'] += float(t.get('funding', 0.0))
        b['fees'] += float(t.get('cost', 0.0))
        b['wins' if float(t['r']) > 0 else 'losses'] += 1
    for b in by_pair.values():
        b['net_pnl'] = round(b['net_pnl'], 4)
        b['r'] = round(b['r'], 4)
        b['funding'] = round(b['funding'], 4)
        b['fees'] = round(b['fees'], 4)
    reasons = Counter(str(t.get('reason', '')).strip() for t in dd_trades)
    sides = Counter(str(t.get('side')) for t in dd_trades)
    by_entry = sorted(closed, key=lambda t: t['_entry'])
    trailing_stops = 0
    for t in reversed(by_entry):
        if str(t.get('reason', '')).strip() == 'Stop Loss':
            trailing_stops += 1
        else:
            break
    # adverse move % for shorts (positive = price moved against the short)
    moves = []
    for t in dd_trades:
        if str(t.get('side')) == 'SHORT':
            moves.append((float(t['exit']) / float(t['entry']) - 1) * 100)
    return {
        'state_path': str(STATE),
        'as_of': eh[-1]['ts'],
        'cycles': s.get('cycles'),
        'equity': current,
        'peak_equity': round(peak_val, 4),
        'peak_ts': str(peak_ts),
        'trough_equity': round(trough_val, 4),
        'trough_ts': str(trough_ts),
        'drawdown_dollars_peak_to_trough': round(peak_val - trough_val, 4),
        'drawdown_pct_peak_to_trough': round((peak_val - trough_val) / peak_val * 100, 3),
        'current_drawdown_dollars': round(peak_val - current, 4),
        'current_drawdown_pct': round((peak_val - current) / peak_val * 100, 3),
        'max_dd_pct_state': s.get('max_dd_pct'),
        'peak_to_trough_days': round((trough_ts - peak_ts).total_seconds() / 86400, 3),
        'trough_to_as_of_days': round((last_ts - trough_ts).total_seconds() / 86400, 3),
        'recovered': bool(current >= peak_val),
        'open_positions': len(s.get('positions', [])),
        'closed_trades_total': len(closed),
        'closed_trades_since_peak': len(dd_trades),
        'drawdown_trades_pnl': round(dd_pnl, 4),
        'drawdown_trades_r': round(dd_r, 4),
        'avg_risk_dollars_in_drawdown': round(avg_risk, 4) if avg_risk else None,
        'drawdown_trades': [
            {'pair': t['pair'], 'side': t['side'], 'entry_time': t['entry_time'],
             'exit_time': t['exit_time'], 'r': round(float(t['r']), 4),
             'net_pnl': round(float(t['net_pnl']), 4),
             'funding': round(float(t.get('funding', 0.0)), 4),
             'fee': round(float(t.get('cost', 0.0)), 4),
             'reason': str(t.get('reason', '')).strip(), 'bars': t.get('bars'),
             'adverse_move_pct': round((float(t['exit']) / float(t['entry']) - 1) * 100, 2)
             if str(t.get('side')) == 'SHORT' else None}
            for t in dd_trades],
        'drawdown_by_pair': by_pair,
        'drawdown_reasons': dict(reasons),
        'drawdown_sides': dict(sides),
        'drawdown_stop_loss_count': int(sum(
            1 for t in dd_trades if str(t.get('reason', '')).strip() == 'Stop Loss')),
        'drawdown_time_exit_count': int(sum(
            1 for t in dd_trades if str(t.get('reason', '')).strip() == 'Time')),
        'consecutive_stop_loss_entries_at_tail': int(trailing_stops),
        'mark_to_market_note': (
            'peak_equity is marked with open-position unrealised P&L; the '
            'realised P&L of trades closed after the peak is '
            'drawdown_trades_pnl, while the balance of the peak-to-trough '
            'move is mark-to-market giveback of unrealised gains'),
        'short_adverse_move_pct': {
            'min': round(min(moves), 2) if moves else None,
            'max': round(max(moves), 2) if moves else None,
            'mean': round(float(np.mean(moves)), 2) if moves else None,
        },
        'streaks_live_all_closed': streaks,
        'streaks_live_since_peak': streak_stats([float(t['r']) for t in dd_trades]),
        'events_tail': [json.loads(l) for l in EVENTS.read_text().splitlines()[-3:]]
        if EVENTS.exists() else [],
    }


def historical_analysis():
    d = json.loads(BASELINE.read_text())
    base = d['variants']['baseline']['trades']
    base_sorted = sorted(base, key=lambda t: (str(t.get('exit_available_dt', t['dt'])), str(t['entry_dt'])))
    out = {'source': str(BASELINE), 'baseline_730d': summarize_trades(base_sorted, 'c2_baseline_730d')}
    # 365-day subset by entry_dt
    cut = pd.Timestamp('2025-12-14', tz='UTC')
    sub365 = [t for t in base_sorted if _ts(t['entry_dt']) >= cut]
    out['baseline_365d'] = summarize_trades(sub365, 'c2_baseline_365d')
    # unseen baseline if available
    if UNSEEN.exists():
        u = json.loads(UNSEEN.read_text())['trials']['V20-C2-E1']['trades']
        u_sorted = sorted(u, key=lambda t: (str(t.get('exit_available_dt', t['dt'])), str(t['entry_dt'])))
        out['unseen_baseline'] = summarize_trades(u_sorted, 'c2_unseen_baseline')
    return out


def other_books():
    out = {}
    for name, path in BOOKS.items():
        if not path.exists():
            continue
        s = json.loads(path.read_text())
        closed = s.get('closed', [])
        out[name] = {
            'equity': s.get('equity'), 'start_equity': s.get('start_equity'),
            'peak': s.get('peak'), 'max_dd_pct': s.get('max_dd_pct'),
            'closed_trades': len(closed),
            'closed_r': round(sum(float(t['r']) for t in closed), 4),
            'closed_net_pnl': round(sum(float(t['net_pnl']) for t in closed), 4),
            'closed_funding': round(sum(float(t.get('funding', 0.0)) for t in closed), 4),
            'closed_fees': round(sum(float(t.get('cost', 0.0)) for t in closed), 4),
            'all_stop_losses': all(str(t.get('reason', '')).strip() == 'Stop Loss' for t in closed) if closed else None,
            'sides': dict(Counter(str(t.get('side')) for t in closed)),
        }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    ap.add_argument('--md', required=True)
    args = ap.parse_args(argv)
    live = live_analysis()
    hist = historical_analysis()
    others = other_books()
    out = {
        'tool': 'tools/v20_c2_drawdown.py',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'note': 'descriptive investigation only; no rule, filter or risk limit changed',
        'live_c2': live,
        'historical': hist,
        'other_books': others,
    }
    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    l = live
    hb = hist['baseline_730d']
    hu = hist.get('unseen_baseline', {})
    lines = [
        '# V20 C2 drawdown investigation',
        '',
        f"Generated: {out['generated_utc']}",
        '',
        'Descriptive, read-only; **no rule, filter, risk limit or service changed**.',
        '',
        '## Live C2 original',
        '',
        f"- Peak: **{l['peak_equity']}** at {l['peak_ts']}",
        f"- Trough: **{l['trough_equity']}** at {l['trough_ts']}",
        f"- Drawdown peak→trough: **{l['drawdown_dollars_peak_to_trough']} USD ({l['drawdown_pct_peak_to_trough']}%)**; current: {l['current_drawdown_dollars']} USD ({l['current_drawdown_pct']}%), recovered={l['recovered']}",
        f"- Peak→trough duration: {l['peak_to_trough_days']} days; trough→as-of {l['trough_to_as_of_days']} days",
        f"- Closed trades since peak: {l['closed_trades_since_peak']} (sum {l['drawdown_trades_pnl']} USD / {l['drawdown_trades_r']} R); reasons={l['drawdown_reasons']}; sides={l['drawdown_sides']}",
        f"- Stop-loss exits since peak: {l['drawdown_stop_loss_count']}; time exits: {l['drawdown_time_exit_count']}; trailing consecutive stop-loss entries by entry order: {l['consecutive_stop_loss_entries_at_tail']}",
        f"- Note: {l['mark_to_market_note']}",
        f"- Short adverse move (exit/entry-1): {l['short_adverse_move_pct']}",
        f"- Losing streaks (all live closed): {l['streaks_live_all_closed']}",
        '',
        '## Historical / unseen context',
        '',
        f"- 730d baseline: n={hb['n']} exp={hb['exp_r']}R maxDD={hb['maxdd_r']}R max losing streak={hb['streaks']['max_losing_streak']} runs>=9={hb['streaks']['runs_ge_9']} worst3d={hb['worst_3d']} worst7d={hb['worst_7d']}",
        f"- 365d baseline: n={hist['baseline_365d']['n']} exp={hist['baseline_365d']['exp_r']}R maxDD={hist['baseline_365d']['maxdd_r']}R",
    ]
    if hu:
        lines.append(
            f"- Unseen pre-2024 baseline: n={hu['n']} exp={hu['exp_r']}R maxDD={hu['maxdd_r']}R max losing streak={hu['streaks']['max_losing_streak']} worst3d={hu['worst_3d']} worst7d={hu['worst_7d']}")
    lines += ['', '## Other JSON paper books (closed trades only)', '']
    for name, b in others.items():
        lines.append(f"- {name}: equity={b['equity']} closed={b['closed_trades']} R={b['closed_r']} pnl={b['closed_net_pnl']} funding={b['closed_funding']} fees={b['closed_fees']} all_stops={b['all_stop_losses']} sides={b['sides']}")
    Path(args.md).write_text('\n'.join(lines) + '\n')
    print('\n'.join(lines[:20]))
    print('written', args.json, args.md)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
