"""Why is this account not trading? Read-only.

Reads what the engine already recorded — the entry gate that held each cycle,
the per-stage Adaptive rejection counts, plus `signal_events` and `trades`
from the window — and states one verdict per account and strategy:

    TRADING              trades were opened in the window
    BLOCKED_BY_GATE      a gate held every cycle (safety, lifecycle, risk...)
    SIGNAL_STARVATION    no setup was detected: the market offered none
    EXECUTION_REJECTION  setups were found and refused downstream

Usage:
    venv/bin/python tools/no_trade_diagnostics.py                 # all, 48h
    venv/bin/python tools/no_trade_diagnostics.py --user 3        # one account
    venv/bin/python tools/no_trade_diagnostics.py --hours 120     # 5 days
    venv/bin/python tools/no_trade_diagnostics.py --json out.json

Exit 0 when every reported verdict is TRADING, 1 otherwise, 2 when it cannot
run (no DATABASE_URL). Writes nothing to the database and places no order.
"""
import argparse
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.entry_diagnostics import STAGES, diagnose            # noqa: E402

STRATEGIES = ('adaptive', 'adaptive_baseline_v1', 'adaptive_conservative_v1',
              'supply_demand', 'supply_demand_v2', 'gold_oil')


def _db():
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    url = os.environ.get('DATABASE_URL')
    if not url:
        print('DATABASE_URL is not set in .env')
        return None
    from database.db_handler import DBHandler
    return DBHandler(url, read_only=True)


def _accounts(db):
    try:
        roster = db.list_trading_roster()
    except Exception as e:
        print(f'roster unreadable ({type(e).__name__})')
        return []
    return [(u['id'], u.get('email') or '', bool(u.get('paper_mode')))
            for u in roster]


def _print(reports, rows):
    by_user = {}
    for d in reports:
        by_user.setdefault(d['user_id'], []).append(d)
    for uid, email, paper in rows:
        verdicts = by_user.get(uid) or []
        print(f"\n=== user {uid} {email} [{'paper' if paper else 'live'}] ===")
        if not any(d['gate_cycles'] or d['signals']['detected']
                   or d['signals']['accepted'] or d['entries_opened']
                   or d['stage_counts'] for d in verdicts):
            print('  no evidence in this window (no signals, no gate blocks, '
                  'no entries) — the engine may not have been running')
            continue
        for d in verdicts:
            if not (d['gate_cycles'] or d['signals']['detected']
                    or d['signals']['accepted'] or d['entries_opened']
                    or d['stage_counts']):
                continue
            print(f"  {d['strategy']}: {d['verdict']} — {d['verdict_text']}")
            if d['gate_cycles']:
                print(f"    entry gate held {d['gate_cycles']}x:")
                for reason, n in d['gate_reasons'].items():
                    print(f"      {n:>5}x {reason}: {STAGES.get(reason, reason)}")
            s = d['signals']
            print(f"    signals: {s['detected']} detected, {s['accepted']} accepted, "
                  f"{s['rejected']} rejected; entries opened {d['entries_opened']}")
            for reason, n in s['rejection_reasons'].items():
                print(f"      {n:>5}x {reason}")
            if d['stage_counts']:
                print('    strategy stages: ' + ', '.join(
                    f'{k}={v}' for k, v in sorted(
                        d['stage_counts'].items(), key=lambda kv: -kv[1])))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--user', type=int, default=None)
    ap.add_argument('--hours', type=int, default=48)
    ap.add_argument('--json', default=None)
    args = ap.parse_args(argv)

    db = _db()
    if db is None:
        return 2
    rows = _accounts(db)
    if args.user is not None:
        rows = [r for r in rows if r[0] == args.user]
        if not rows:
            # Paper-forward books intentionally have no customer account row;
            # the operator still needs the same rejection evidence.
            rows = [(args.user, '(paper/off-roster)', True)]

    if not rows:
        print('no accounts on the trading roster - nothing to diagnose')
        return 1

    reports = []
    for uid, _email, _paper in rows:
        for strategy in STRATEGIES:
            reports.append(diagnose(db, uid, strategy, hours=args.hours))
    _print(reports, rows)
    if args.json:
        with open(args.json, 'w') as fh:
            json.dump(reports, fh, indent=1, sort_keys=True)
        print(f'\nwritten {args.json}')
    return 0 if all(d['verdict'] == 'TRADING' for d in reports) else 1


if __name__ == '__main__':
    sys.exit(main())
