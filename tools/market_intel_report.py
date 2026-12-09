"""Read-only strategy performance / degradation report from the trade book.

Uses the shared `core.market_intelligence.strategy_performance()` logic on
real closed trades. It never writes, never places an order and never changes a
strategy's frozen baseline.

    .venv/bin/python tools/market_intel_report.py --db sqlite:///database/tradingbot.db --user 1
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.market_intelligence import strategy_performance  # noqa: E402
from database.db_handler import DBHandler  # noqa: E402

DEFAULT_STRATEGIES = ('supply_demand', 'supply_demand_v2', 'adaptive',
                      'gold_oil', 'supply_demand_unified',
                      'adaptive_baseline_v1', 'adaptive_conservative_v1')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=os.environ.get('DATABASE_URL',
                                                   'sqlite:///database/tradingbot.db'))
    ap.add_argument('--user', type=int, default=1)
    ap.add_argument('--strategies', default=','.join(DEFAULT_STRATEGIES))
    ap.add_argument('--min-trades', type=int, default=20)
    ap.add_argument('--json', default=None)
    args = ap.parse_args()
    db = DBHandler(args.db, read_only=True)
    out = {'user_id': args.user, 'db': args.db, 'paper': {}, 'live': {}}
    for mode, paper in (('paper', True), ('live', False)):
        for strategy in [s.strip() for s in args.strategies.split(',') if s.strip()]:
            try:
                rows = db.strategy_trades(args.user, strategy, paper=paper, limit=1000)
            except Exception as e:
                out[mode][strategy] = {'status': 'ERROR',
                                       'reason': f'{type(e).__name__}: {str(e)[:120]}'}
                continue
            rs = [t.get('r_multiple') for t in rows if t.get('r_multiple') is not None]
            p = strategy_performance(rs, min_trades=args.min_trades)
            p['pairs'] = len({t.get('pair') for t in rows})
            p['last_exit'] = rows[0].get('exit_time') if rows else None
            out[mode][strategy] = p
    for mode in ('paper', 'live'):
        print(f'\n== {mode.upper()} ==')
        for name, p in out[mode].items():
            if p.get('n') is None:
                print(f'{name:28} {p.get("status")} {p.get("reason", "")}')
                continue
            print(f"{name:28} n={p.get('n'):4} win={p.get('win_rate')}% "
                  f"exp={p.get('expectancy')} pf={p.get('pf')} "
                  f"status={p.get('status')} ({p.get('reason')})")
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(out, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
