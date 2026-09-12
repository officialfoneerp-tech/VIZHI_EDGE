"""Which strategy is actually working?

Two things the per-account view cannot tell you:

  1. Paper accounts running the same strategy take the SAME signals. Their
     trades are copies of each other, not independent evidence, so adding
     them up inflates the sample without adding any information.
  2. An average R means nothing without the spread around it. With ~30
     trades and a per-trade spread near 1R, the standard error is ~0.18R —
     wide enough to swallow every result any of these tracks has produced.
"""
import os
import sys
from collections import defaultdict
from math import sqrt

sys.path.insert(0, ".")

for line in open(".env"):
    if "=" in line and not line.strip().startswith("#"):
        k, v = line.split("=", 1)
        os.environ[k.strip()] = v.strip().strip('"').strip("'")

from sqlalchemy import create_engine, text

url = [l.split("=", 1)[1].strip().strip('"').strip("'")
       for l in open(".env") if l.startswith("DATABASE_URL=")][0]
engine = create_engine(url)

BACKTEST = {
    'mean_reversion': ('NO EDGE — both OOS windows negative',
                       'in -0.000R / out -0.164R over 969+856 trades'),
    'momentum':       ('the only one that cleared every test',
                       '8/8 positive cells; $100->$574 in / $100->$219 out, DD -74.5%/-29.4%'),
    'supply_demand':  ('negative once fills had to trade past the order',
                       'honest baseline -0.106 in / -0.101 out; '
                       'with 4h trend + 1.0 ATR stop: +0.028 / +0.068'),
}

with engine.connect() as c:
    rows = c.execute(text("""
        SELECT id, user_id, COALESCE(strategy,'mean_reversion') st,
               COALESCE(is_paper,0) paper, pair, side, amount, entry_price,
               exit_price, stop_loss, pnl, exit_reason, entry_time, exit_time
        FROM trades WHERE status='CLOSED' AND pnl IS NOT NULL
        ORDER BY exit_time
    """)).fetchall()

print(f"{len(rows)} closed trades in the database\n")

# ---- deduplicate: same strategy, pair, side and entry price = one signal ----
signals = defaultdict(list)          # (st, paper, pair, side, entry) -> rows
for r in rows:
    key = (r.st, bool(r.paper), r.pair, r.side, round(float(r.entry_price), 10))
    signals[key].append(r)

print("=" * 78)
print("  ARE THE PAPER ACCOUNTS INDEPENDENT?")
print("=" * 78)
dupes = {k: v for k, v in signals.items() if len(v) > 1}
print(f"  distinct signals : {len(signals)}")
print(f"  signals taken by more than one account: {len(dupes)}")
for k, v in list(dupes.items())[:6]:
    users = sorted({x.user_id for x in v})
    print(f"    {k[2]:<14} {k[3]:<6} @ {k[4]:<12} taken by users {users}")
if dupes:
    extra = sum(len(v) - 1 for v in dupes.values())
    print(f"  -> {extra} of the {len(rows)} rows are COPIES of another account's "
          f"trade.\n     Counting them separately inflates the sample and proves nothing extra.")


def stats(trs):
    """Per-trade R where the original risk is recoverable, plus the spread."""
    pnls = [float(t.pnl) for t in trs]
    rs = []
    for t in trs:
        if t.stop_loss and t.amount and t.entry_price:
            risk = abs(float(t.entry_price) - float(t.stop_loss)) * float(t.amount)
            if risk > 0 and abs(float(t.pnl) / risk) < 10:
                rs.append(float(t.pnl) / risk)
    out = {'n': len(trs), 'wins': sum(1 for p in pnls if p > 0),
           'pnl': sum(pnls), 'rs': rs}
    out['win_rate'] = out['wins'] / len(trs) * 100 if trs else 0
    if rs:
        m = sum(rs) / len(rs)
        var = sum((x - m) ** 2 for x in rs) / (len(rs) - 1) if len(rs) > 1 else 0
        sd = sqrt(var)
        out['avg_r'] = m
        out['sd_r'] = sd
        out['se_r'] = sd / sqrt(len(rs)) if rs else None
    return out


print()
print("=" * 78)
print("  EACH STRATEGY, COUNTING EACH SIGNAL ONCE")
print("=" * 78)
by_strategy = defaultdict(list)
for k, v in signals.items():
    # One representative per signal — the first account to take it.
    by_strategy[(k[0], k[1])].append(sorted(v, key=lambda r: r.id)[0])

for (st, paper), trs in sorted(by_strategy.items()):
    s = stats(trs)
    label = f"{st}  {'PAPER' if paper else 'REAL MONEY'}"
    print(f"\n  {label}")
    print(f"    distinct trades : {s['n']}")
    print(f"    win rate        : {s['win_rate']:.1f}%  ({s['wins']}W / {s['n'] - s['wins']}L)")
    print(f"    net PnL         : ${s['pnl']:+.4f}")
    if s.get('avg_r') is not None:
        se = s['se_r']
        lo, hi = s['avg_r'] - 1.96 * se, s['avg_r'] + 1.96 * se
        verdict = ("cannot be told apart from zero"
                   if lo < 0 < hi else
                   "positive with 95% confidence" if lo > 0 else
                   "negative with 95% confidence")
        print(f"    avg R           : {s['avg_r']:+.3f}  (spread {s['sd_r']:.2f}, "
              f"n={len(s['rs'])})")
        print(f"    95% range       : {lo:+.3f} to {hi:+.3f}  -> {verdict}")
        need = int((1.96 * s['sd_r'] / 0.05) ** 2) if s['sd_r'] else 0
        print(f"    trades needed to resolve a 0.05R edge: ~{need:,}")
    else:
        print("    avg R           : n/a (no stop recorded — momentum has none)")

print()
print("=" * 78)
print("  DAY BY DAY, DISTINCT SIGNALS ONLY")
print("=" * 78)
by_day = defaultdict(lambda: defaultdict(lambda: [0, 0.0]))
for (st, paper), trs in by_strategy.items():
    for t in trs:
        if t.exit_time:
            d = str(t.exit_time)[:10]
            cell = by_day[d][(st, paper)]
            cell[0] += 1
            cell[1] += float(t.pnl)
for d in sorted(by_day)[-12:]:
    parts = [f"{st[:4]}{'P' if p else 'R'} {n}t ${v:+.2f}"
             for (st, p), (n, v) in sorted(by_day[d].items())]
    print(f"  {d}   " + "   ".join(parts))

print()
print("=" * 78)
print("  AGAINST WHAT THE BACKTEST SAID")
print("=" * 78)
for st, (verdict, detail) in BACKTEST.items():
    print(f"\n  {st}")
    print(f"    backtest : {verdict}")
    print(f"               {detail}")
    live = [(k, v) for k, v in by_strategy.items() if k[0] == st]
    for (s_, paper), trs in live:
        s = stats(trs)
        r = f"avg R {s['avg_r']:+.3f}" if s.get('avg_r') is not None else "no R"
        print(f"    live     : {'paper' if paper else 'REAL '} "
              f"{s['n']:>3} trades, {s['win_rate']:.0f}% win, "
              f"${s['pnl']:+.4f}, {r}")

