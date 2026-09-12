"""Momentum's real portfolio return.

Compounding leg-by-leg is wrong: the strategy holds `basket_size` legs at the
same time at equal weight, so a -42% leg is -21% of the book, not -42%. Group
the legs by the rebalance that closed them, average within the group, and
compound the periods.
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

with engine.connect() as c:
    rows = c.execute(text("""
        SELECT user_id, COALESCE(is_paper,0) paper, pair, amount, entry_price,
               pnl, exit_time
        FROM trades WHERE status='CLOSED' AND pnl IS NOT NULL
          AND COALESCE(strategy,'') = 'momentum'
        ORDER BY exit_time, id
    """)).fetchall()

for paper in (True, False):
    trs = [r for r in rows if bool(r.paper) is paper]
    if not trs:
        continue
    print("=" * 70)
    print(f"  MOMENTUM — {'PAPER' if paper else 'REAL MONEY'}")
    print("=" * 70)

    # Per account, because two accounts running the same basket at different
    # start times are two different equity paths, not one.
    for uid in sorted({r.user_id for r in trs}):
        mine = [r for r in trs if r.user_id == uid]
        # Legs closed within the same minute belong to one rebalance.
        periods = defaultdict(list)
        for r in mine:
            periods[str(r.exit_time)[:16]].append(r)

        eq = peak = 100.0
        worst = 0.0
        print(f"\n  user {uid} — {len(mine)} legs over {len(periods)} rebalances")
        for when in sorted(periods):
            legs = periods[when]
            rets = []
            for t in legs:
                notional = float(t.entry_price) * float(t.amount)
                rets.append(float(t.pnl) / notional if notional else 0.0)
            # Equal weight across the basket that was actually held.
            period_ret = sum(rets) / len(rets)
            eq *= (1 + period_ret)
            peak = max(peak, eq)
            worst = min(worst, (eq - peak) / peak * 100)
            legs_s = ", ".join(f"{t.pair.replace('/USDT','')} {r * 100:+.1f}%"
                               for t, r in zip(legs, rets))
            print(f"    {when}  {period_ret * 100:+6.2f}%  -> ${eq:7.2f}   ({legs_s})")
        print(f"    final ${eq:.2f}  ({eq - 100:+.2f}%), worst drawdown {worst:.1f}%")

print()
print("=" * 70)
print("  Backtest expectation, for reference")
print("=" * 70)
print("  $100 -> $574 in-sample / $100 -> $219 out-of-sample over 120 days")
print("  worst drawdown -74.5% in-sample / -29.4% out-of-sample")
print("  ~2 trades/day = ~1 rebalance/day, so 120 days is ~120 rebalances.")

