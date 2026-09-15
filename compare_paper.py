"""Does the paper run agree with the backtest that justified it?

This is the point of the whole exercise. A backtest can be wrong in ways no
amount of re-running it will reveal — a fill assumption, a lookahead, a data
artefact. Forward paper trading on live prices is the only thing that can
catch that, and it only settles anything if someone actually compares the two.

For each paper track it prints the live record next to the backtest
expectation for that strategy, and says plainly whether the sample is big
enough to mean anything yet.

    ./venv/bin/python compare_paper.py
    ./venv/bin/python compare_paper.py --user 17
"""
import os
import sys

import yaml
from dotenv import load_dotenv

load_dotenv()

from sqlalchemy import text
from database.db_handler import DBHandler

# What each strategy's backtest said, so the comparison is against a number
# that was written down BEFORE the paper run started rather than one recalled
# to fit whatever the paper run happens to show.
EXPECTATION = {
    'momentum': {
        'label': 'Cross-sectional momentum (72h rank / 24h hold / top2)',
        'win_rate': 50.0,          # in-sample 48.3%, out-of-sample 50.0%
        'avg_r': None,             # portfolio strategy — R is not its unit
        'note': ('backtest: $100 -> $574 in-sample, $100 -> $219 out-of-sample '
                 'over 120 days, worst drawdown -74.5% / -29.4%'),
        'per_day': 2.0,            # one rebalance a day, 2 legs
    },
    'supply_demand': {
        # Updated 2026-08-29. The deployed config gained a 4h trend filter and
        # a 1.0 ATR stop buffer on 2026-08-27, which is a different strategy
        # from the one the previous figures described (mid-zone limit, 0.5 ATR,
        # no trend filter: -0.106 / -0.101). Measuring a live run against the
        # expectation of a configuration it is no longer running defeats the
        # whole point of writing the expectation down in advance.
        'label': 'Supply & Demand zones (mid-zone limit, 1.0 ATR stop, 4h trend filter)',
        'win_rate': 46.0,          # the stop-width sweep lifted 21% -> 46%
        'avg_r': +0.05,            # +0.028 in-sample / +0.068 out-of-sample
        'note': ('backtest +0.028 in-sample / +0.068 out-of-sample WITH good '
                 'fills, but -0.031 / -0.003 at a 0.25 ATR fill margin — the '
                 'forward run exists to settle which of those it gets. Trades '
                 'entered before 2026-08-27 ran the older config (-0.106 / '
                 '-0.101) and are not comparable to this line.'),
        'per_day': 3.0,
    },
    'mean_reversion': {
        'label': 'Mean reversion (RSI extremes, ADX<=30)',
        'win_rate': 45.5,
        'avg_r': -0.10,
        'note': 'backtest: no edge — -0.000 in-sample, -0.164 out-of-sample',
        'per_day': 1.0,
    },
}


def verdict(n, live, expected, unit):
    """Say what the numbers do and do not support. The sample size gate comes
    first because with a handful of trades every other statement is noise."""
    if n < 20:
        return (f'  VERDICT: {n} trades is not a sample. Nothing here confirms '
                f'or refutes the backtest yet — 20 is the floor, 30 is better.')
    if expected is None:
        return '  VERDICT: no per-trade expectation recorded for this strategy.'
    gap = live - expected
    if abs(gap) <= abs(expected) * 0.5 + 0.05:
        return (f'  VERDICT: live {unit} {live:+.3f} is in line with the '
                f'backtest {expected:+.3f}. The backtest is holding up.')
    if gap > 0:
        return (f'  VERDICT: live {unit} {live:+.3f} is BETTER than the '
                f'backtest {expected:+.3f}. Treat with suspicion — check for a '
                f'lucky streak before believing it.')
    return (f'  VERDICT: live {unit} {live:+.3f} is WORSE than the backtest '
            f'{expected:+.3f}. Something the backtest assumed is not true in '
            f'the market — fills, spread or slippage are the usual causes.')


def main():
    only = None
    if '--user' in sys.argv:
        only = int(sys.argv[sys.argv.index('--user') + 1])

    cfg = yaml.safe_load(open('config.yaml'))
    db = DBHandler(os.environ['DATABASE_URL'])
    s = db.get_session()

    rows = s.execute(text("""
        SELECT DISTINCT t.user_id, t.strategy, u.email
        FROM trades t JOIN users u ON u.id = t.user_id
        WHERE t.is_paper = 1
        ORDER BY t.user_id
    """)).fetchall()
    if only is not None:
        rows = [r for r in rows if r[0] == only]
    if not rows:
        print('No paper trades recorded yet.')
        return

    print('=' * 78)
    print('  PAPER RUN vs BACKTEST')
    print('=' * 78)

    for uid, strategy, email in rows:
        exp = EXPECTATION.get(strategy, {})
        start = float((cfg.get(strategy) or {}).get('paper_start_equity', 100.0))
        trades = s.execute(text("""
            SELECT pnl, entry_price, stop_loss, amount, exit_time, entry_time
            FROM trades
            WHERE user_id = :u AND strategy = :s AND is_paper = 1
              AND status = 'CLOSED'
            ORDER BY id
        """), {'u': uid, 's': strategy}).fetchall()

        print(f'\nuser {uid} — {email}')
        print(f'  strategy : {exp.get("label", strategy)}')
        print(f'  backtest : {exp.get("note", "no expectation recorded")}')

        n = len(trades)
        if not n:
            print('  live     : no closed trades yet')
            continue

        pnl = sum(float(t[0] or 0) for t in trades)
        wins = sum(1 for t in trades if (t[0] or 0) > 0)
        wr = wins / n * 100

        # R only means something where the strategy sets a stop
        rs = []
        for p, entry, sl, amt, _, _ in trades:
            if sl and amt and entry:
                risk = abs(float(entry) - float(sl)) * float(amt)
                if risk > 0:
                    rs.append(float(p or 0) / risk)
        avg_r = sum(rs) / len(rs) if rs else None

        days = 0
        if trades[0][5] and trades[-1][4]:
            days = max(1, (trades[-1][4] - trades[0][5]).days or 1)

        equity = db.paper_momentum_equity(uid, start, strategy=strategy)
        print(f'  live     : {n} closed, {wins} wins ({wr:.1f}%), '
              f'${pnl:+.4f}, equity ${equity:.2f} '
              f'({(equity / start - 1) * 100:+.2f}%)')
        if avg_r is not None:
            print(f'             avg R {avg_r:+.3f} over {len(rs)} bracketed trades')
        if days:
            print(f'             {n / days:.1f} trades/day over {days} day(s)'
                  + (f', backtest expected ~{exp["per_day"]:.1f}/day'
                     if exp.get('per_day') else ''))

        if exp.get('win_rate') is not None:
            print(f'  win rate : live {wr:.1f}% vs backtest {exp["win_rate"]:.1f}%')

        if avg_r is not None and exp.get('avg_r') is not None:
            print(verdict(n, avg_r, exp['avg_r'], 'avg R'))
        elif exp.get('win_rate') is not None:
            print(verdict(n, wr / 100, exp['win_rate'] / 100, 'win rate'))
        else:
            print(verdict(n, 0, None, ''))

    print('\n' + '=' * 78)
    print('  A paper run only earns a real-money decision once a track has '
          '20-30 closed')
    print('  trades AND its numbers sit near what the backtest predicted. '
          'Either half')
    print('  missing means the answer is still "not yet".')
    db.Session.remove()


if __name__ == '__main__':
    main()

