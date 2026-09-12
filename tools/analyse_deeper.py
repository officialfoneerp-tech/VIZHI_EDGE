"""Two follow-ups the R-based view cannot answer.

1. Momentum has no stop, so R is undefined for it. Judge it on return per
   trade instead, and on the equity path — its backtested drawdown is -74%,
   which is a property no win-rate figure shows.
2. Supply & demand runs on real money AND on paper at the same time. The
   paper book fills at its own assumption; the real book has to trade past a
   resting order. That difference is the entire reason the paper run exists,
   so compare the two directly.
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
        SELECT id, user_id, COALESCE(strategy,'mean_reversion') st,
               COALESCE(is_paper,0) paper, pair, side, amount, entry_price,
               exit_price, stop_loss, take_profit, pnl, exit_reason,
               entry_time, exit_time
        FROM trades WHERE status='CLOSED' AND pnl IS NOT NULL
        ORDER BY exit_time, id
    """)).fetchall()

# One row per distinct signal.
seen, uniq = set(), []
for r in rows:
    k = (r.st, bool(r.paper), r.pair, r.side, round(float(r.entry_price), 10))
    if k not in seen:
        seen.add(k)
        uniq.append(r)


def ci(xs):
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    sd = sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))
    se = sd / sqrt(len(xs))
    return m, sd, m - 1.96 * se, m + 1.96 * se


print("=" * 78)
print("  MOMENTUM — judged on return per trade, since it has no stop")
print("=" * 78)
for paper in (True, False):
    trs = [r for r in uniq if r.st == 'momentum' and bool(r.paper) is paper]
    if not trs:
        continue
    rets = []
    for t in trs:
        notional = float(t.entry_price) * float(t.amount)
        if notional:
            rets.append(float(t.pnl) / notional * 100)
    print(f"\n  {'PAPER' if paper else 'REAL MONEY'} — {len(trs)} trades")
    if rets:
        m, sd, lo, hi = ci(rets)
        print(f"    return per trade : {m:+.2f}%  (spread {sd:.2f}pp)")
        print(f"    95% range        : {lo:+.2f}% to {hi:+.2f}%"
              f"  -> {'cannot be told apart from zero' if lo < 0 < hi else 'clear of zero'}")
        print(f"    best / worst     : {max(rets):+.2f}% / {min(rets):+.2f}%")
    # Equity path — the drawdown is what a person has to sit through.
    eq = peak = 100.0
    worst = 0.0
    for t in sorted(trs, key=lambda x: (x.exit_time or '', x.id)):
        notional = float(t.entry_price) * float(t.amount)
        eq *= (1 + (float(t.pnl) / notional if notional else 0))
        peak = max(peak, eq)
        worst = min(worst, (eq - peak) / peak * 100)
    print(f"    $100 compounded  : ${eq:.2f}")
    print(f"    worst drawdown   : {worst:.1f}%   (backtest said -74.5% / -29.4%)")

print()
print("=" * 78)
print("  SUPPLY & DEMAND — real fills vs simulated fills")
print("  (this comparison is the entire point of running it on paper)")
print("=" * 78)
for paper in (False, True):
    trs = [r for r in uniq if r.st == 'supply_demand' and bool(r.paper) is paper]
    if not trs:
        continue
    reasons = defaultdict(int)
    rs = []
    for t in trs:
        reasons[t.exit_reason or '?'] += 1
        if t.stop_loss and t.amount:
            risk = abs(float(t.entry_price) - float(t.stop_loss)) * float(t.amount)
            if risk > 0 and abs(float(t.pnl) / risk) < 10:
                rs.append(float(t.pnl) / risk)
    print(f"\n  {'PAPER' if paper else 'REAL MONEY'} — {len(trs)} trades")
    print(f"    exits: {dict(reasons)}")
    if rs:
        m, sd, lo, hi = ci(rs) or (sum(rs) / len(rs), 0, 0, 0)
        print(f"    avg R: {m:+.3f}   95% range {lo:+.3f} to {hi:+.3f}")
    wins = sum(1 for t in trs if float(t.pnl) > 0)
    print(f"    win rate: {wins / len(trs) * 100:.1f}%")

print()
print("  Same pairs traded on BOTH books, real vs simulated on the same signal:")
real = {(r.pair, r.side): r for r in uniq
        if r.st == 'supply_demand' and not r.paper}
pap = {(r.pair, r.side): r for r in uniq
       if r.st == 'supply_demand' and r.paper}
both = set(real) & set(pap)
if not both:
    print("    none — the real account and the paper accounts have not yet "
          "taken the same setup, so the fill assumption is still untested "
          "head to head.")
for k in both:
    a, b = real[k], pap[k]
    print(f"    {k[0]:<14} {k[1]:<6} real entry {a.entry_price} -> {a.exit_reason}"
          f"   | paper entry {b.entry_price} -> {b.exit_reason}")

print()
print("=" * 78)
print("  HOW LONG HAS EACH STRATEGY ACTUALLY RUN?")
print("=" * 78)
for st in ('mean_reversion', 'momentum', 'supply_demand'):
    for paper in (False, True):
        trs = [r for r in uniq if r.st == st and bool(r.paper) is paper]
        if not trs:
            continue
        times = sorted(str(t.exit_time)[:10] for t in trs if t.exit_time)
        print(f"  {st:<16}{'paper' if paper else 'REAL ':<7}"
              f"{len(trs):>3} trades   {times[0]} -> {times[-1]}"
              f"   ({len(set(times))} distinct days)")

