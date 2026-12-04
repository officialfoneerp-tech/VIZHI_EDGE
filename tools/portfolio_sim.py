"""Capital-constrained portfolio simulator on real strategy trade streams.

Uses the real risk interfaces from `core.supply_demand`:
  * `slots_within_total_risk` for concurrent positions;
  * `fit_notional_to_margin` for margin cap / exchange minimum;
  * same-side cap from the shipped rule (half slots, at least 2);
  * per-trade risk % and $10-style wallet from config.

Input is the funded historical trade JSON produced by `strategy_matrix.py`
(entry/exit timestamps, R, risk0, side, pair). A trade is skipped when the
portfolio has no slot, no available margin for a valid size, or the same-side
cap is full. Existing positions are never forced closed to make room.

    .venv/bin/python tools/portfolio_sim.py \
      --trades docs/recovery/backtest_crypto_20pairs_funding.json \
      --strategies adaptive,supply_demand --start-equity 100 --json /tmp/ve/portfolio.json
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from core.supply_demand import (fit_notional_to_margin, slots_within_total_risk)  # noqa: E402
from strategy_matrix import metrics                                            # noqa: E402


def simulate(trades, start_equity=100.0, risk_pct=2.0, max_open=5,
             leverage=10.0, max_total_stop_risk_pct=10.0, max_margin_per_trade_pct=30.0,
             min_notional=5.0, same_side=None, block_same_pair=True):
    slots = slots_within_total_risk(max_open, risk_pct, max_total_stop_risk_pct)
    side_cap = (max(2, (slots + 1) // 2) if same_side is None
                else int(same_side))
    if side_cap <= 0:
        side_cap = slots
    ev = sorted(trades, key=lambda t: (str(t['entry_dt']), str(t['pair'])))
    open_pos, closed, rejected = [], [], {'slot': 0, 'margin': 0, 'same_side': 0,
                                           'same_pair': 0, 'invalid': 0}
    equity = float(start_equity)
    peak = equity
    maxdd = 0.0

    def close_until(ts):
        nonlocal equity, peak, maxdd
        still = []
        for p in open_pos:
            if str(p['exit_dt']) <= ts:
                pnl = p['r'] * p['risk_dollars']
                equity += pnl
                peak = max(peak, equity)
                maxdd = min(maxdd, equity - peak)
                closed.append({**p, 'pnl': pnl, 'equity_after': equity})
            else:
                still.append(p)
        open_pos[:] = still

    for t in ev:
        close_until(str(t['entry_dt']))
        if len(open_pos) >= slots:
            rejected['slot'] += 1
            continue
        side = str(t['side']).upper()
        if side_cap and sum(1 for p in open_pos if p['side'] == side) >= side_cap:
            rejected['same_side'] += 1
            continue
        if block_same_pair and any(p['pair'] == t['pair'] for p in open_pos):
            rejected['same_pair'] += 1
            continue
        entry, risk0 = float(t['entry']), float(t['risk0'])
        if not (entry > 0 and risk0 > 0):
            rejected['invalid'] += 1
            continue
        risk_dollars = equity * risk_pct / 100.0
        size = risk_dollars / risk0
        notional = entry * size
        used_margin = sum(p['notional'] / leverage for p in open_pos)
        available = max(0.0, equity - used_margin)
        margin_limit = available * max_margin_per_trade_pct / 100.0
        fit = fit_notional_to_margin(notional, leverage, margin_limit, min_notional)
        if fit is None:
            rejected['margin'] += 1
            continue
        size *= fit / notional
        risk_dollars = size * risk0
        notional = fit
        open_pos.append({'pair': t['pair'], 'strategy': t.get('strategy'),
                         'side': side, 'entry': entry, 'exit_dt': str(t['dt']),
                         'r': float(t['r']), 'risk_dollars': risk_dollars,
                         'notional': notional, 'margin': notional / leverage})
    close_until('9999')
    m = metrics([{'r': p['pnl'] / p['risk_dollars'] if p['risk_dollars'] else 0.0,
                  'side': p['side'], 'pair': p['pair'], 'dt': p['exit_dt'],
                  'bars': 0, 'be': False, 'regime': None}
                 for p in closed])
    pnls = [p['pnl'] for p in closed]
    wins = [x for x in pnls if x > 0]
    loss = -sum(x for x in pnls if x < 0)
    max_streak = cur = 0
    for x in pnls:
        cur = cur + 1 if x < 0 else 0
        max_streak = max(max_streak, cur)
    dollar = {'n': len(pnls),
              'win_pct': round(100.0 * len(wins) / len(pnls), 3) if pnls else 0.0,
              'net_pnl': round(sum(pnls), 4),
              'pf': round(sum(wins) / loss, 4) if loss else None,
              'avg_win': round(sum(wins) / len(wins), 4) if wins else None,
              'avg_loss': round(-loss / (len(pnls) - len(wins)), 4)
              if len(pnls) > len(wins) else None,
              'max_consecutive_losses': max_streak}
    return {'start_equity': start_equity, 'final_equity': round(equity, 4),
            'return_pct': round((equity / start_equity - 1) * 100, 3),
            'max_drawdown_pct': round(maxdd / peak * 100, 3) if peak else 0.0,
            'maxdd_dollars': round(maxdd, 4), 'slots': slots, 'side_cap': side_cap,
            'closed': len(closed), 'rejected': rejected, 'metrics_r': m,
            'dollar_metrics': dollar,
            'trades': closed}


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
    print(f'{len(all_tr)} trades from {names}')
    out = simulate(all_tr, args.start_equity, args.risk_percent, args.max_open,
                   args.leverage, args.max_total_stop_risk_pct,
                   args.max_margin_per_trade_pct, args.min_notional,
                   args.same_side, not args.allow_same_pair)
    out.update({'generated': datetime.now(timezone.utc).isoformat(),
                'source': args.trades, 'strategies': names,
                'config': {'risk_pct': args.risk_percent, 'max_open': args.max_open,
                           'leverage': args.leverage,
                           'max_total_stop_risk_pct': args.max_total_stop_risk_pct,
                           'max_margin_per_trade_pct': args.max_margin_per_trade_pct,
                           'min_notional': args.min_notional}})
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    summary = {k: v for k, v in out.items() if k not in ('trades',)}
    print(json.dumps(summary, indent=2))
    print(f"PORTFOLIO {','.join(names)}: final={out['final_equity']:.2f} "
          f"return={out['return_pct']:+.2f}% maxDD={out['max_drawdown_pct']:.2f}% "
          f"trades={out['closed']} rejected={out['rejected']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
