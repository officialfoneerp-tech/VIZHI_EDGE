"""How often does an account trade, and why not more? Read-only.

    venv/bin/python tools/trade_activity.py --account sri            # last 72 h
    venv/bin/python tools/trade_activity.py --account sri --hours 24

For the account and, to compare, the admin account: every trade opened in
the window plus any still open or resting (time, pair, side, strategy,
paper/real, status, entry, exit, P&L, exit reason), a summary, and from the
engine log how many entry checks found a candidate. Emails are masked.
Nothing is changed.

Exit 0: report printed. 2: cannot run.
"""
import argparse
import datetime
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CANDIDATES = re.compile(r'^(\S+ \S+) \[INFO\] \[user (\d+)\] V[\d.]+ raw candidates: (\d+)')


def mask(email):
    name, _, dom = (email or '').partition('@')
    return f'{name[:3]}…@{dom}' if dom else (email or '-')


def candidate_counts(log, since):
    """{user id: [entry checks, checks with a candidate, candidates]} since `since` (naive UTC)."""
    import gzip
    from tools.pair_check import log_files
    out = {}
    stamp = since.strftime('%Y-%m-%d %H:%M:%S')
    for f in log_files(log):
        with (gzip.open(f, 'rb') if f.suffix == '.gz' else open(f, 'rb')) as fh:
            for raw in fh:
                if b'raw candidates' not in raw:
                    continue
                m = CANDIDATES.match(raw.decode('utf-8', 'replace'))
                if not m or m.group(1) < stamp:
                    continue
                row = out.setdefault(int(m.group(2)), [0, 0, 0])
                n = int(m.group(3))
                row[0] += 1
                row[1] += n > 0
                row[2] += n
    return out


def _fmt(v, nd=6):
    return '-' if v is None else f'{v:.{nd}g}'


def report(db, uid, label, since, counts):
    from sqlalchemy import text
    with db.engine.connect() as c:
        st = c.execute(text('SELECT strategy_mode, paper_mode, bot_enabled FROM user_settings WHERE user_id = :u'),
                       {'u': uid}).fetchone()
        rows = c.execute(text(
            "SELECT entry_time, pair, side, strategy, is_paper, status, entry_price, exit_price, pnl, exit_reason "
            "FROM trades WHERE user_id = :u AND (entry_time >= :s OR status IN ('OPEN', 'PENDING')) "
            "ORDER BY entry_time"), {'u': uid, 's': since.strftime('%Y-%m-%d %H:%M:%S')}).fetchall()
    mode = '-' if not st else f'{st[0]}, {"paper" if st[1] else "REAL MONEY"}, bot {"running" if st[2] else "stopped"}'
    print(f'== {label} (#{uid}): {mode}')
    for t in rows:
        when = t[0].strftime('%m-%d %H:%M') if hasattr(t[0], 'strftime') else str(t[0])[5:16]
        print(f'  {when}  {t[1]:<14} {t[2]:<5} {t[3] or "-":<16} {"paper" if t[4] else "REAL ":<5} {t[5]:<9} '
              f'entry {_fmt(t[6])} exit {_fmt(t[7])} pnl {_fmt(t[8], 4)} {t[9] or ""}')
    closed = [t for t in rows if t[5] == 'CLOSED']
    wins = sum(1 for t in closed if (t[8] or 0) > 0)
    print(f'  summary: {len(rows)} trade(s); closed {len(closed)} ({wins} won, {len(closed) - wins} lost, '
          f'P&L {sum(t[8] or 0 for t in closed):.4f} USDT); open {sum(t[5] == "OPEN" for t in rows)}, '
          f'resting {sum(t[5] == "PENDING" for t in rows)}')
    n = counts.get(uid)
    print(f'  entry checks in the engine log: {n[0]}, with a candidate {n[1]}, candidates {n[2]}' if n
          else '  entry checks in the engine log: none found')


def main(argv=None, db=None, log_path=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--account', required=True)
    ap.add_argument('--hours', type=int, default=72)
    args = ap.parse_args(argv)
    query = args.account.strip().lower()
    if len(query) < 2:
        print('--account needs at least 2 characters')
        return 2
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    admin_email = (os.environ.get('ADMIN_EMAIL') or 'sk@vizhi.me').strip().lower()
    if db is None:
        url = os.environ.get('DATABASE_URL')
        if not url:
            print('DATABASE_URL is not set in .env')
            return 2
        from database.db_handler import DBHandler
        db = DBHandler(url, read_only=True)
    from sqlalchemy import text
    with db.engine.connect() as c:
        rows = c.execute(text("SELECT id, email FROM users WHERE LOWER(email) LIKE :q "
                              "OR LOWER(COALESCE(name, '')) LIKE :q"), {'q': f'%{query}%'}).fetchall()
        admin = c.execute(text('SELECT id, email FROM users WHERE LOWER(email) = :e'), {'e': admin_email}).fetchone()
    if len(rows) != 1:
        print(f'{len(rows)} accounts match "{args.account}" - need exactly one.')
        return 2
    since = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(hours=args.hours)
    print(f'Window: the last {args.hours} h (since {since:%Y-%m-%d %H:%M} UTC)')
    counts = candidate_counts(log_path or ROOT / 'logs/bot.log', since)
    report(db, rows[0][0], mask(rows[0][1]), since, counts)
    if admin and admin[0] != rows[0][0]:
        report(db, admin[0], f'admin {mask(admin[1])}', since, counts)
    return 0


if __name__ == '__main__':
    sys.exit(main())
