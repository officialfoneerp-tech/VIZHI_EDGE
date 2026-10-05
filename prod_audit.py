#!/usr/bin/env python3
"""Post-cleanup production readiness audit — READ ONLY."""
import os, yaml, json
from sqlalchemy import text
from database.db_handler import DBHandler
from core.exchange_handler import ExchangeHandler
from core.config_writer import ConfigWriter
from dotenv import load_dotenv

load_dotenv('.env')
db  = DBHandler(os.environ.get('DATABASE_URL'))
cfg = yaml.safe_load(open('config.yaml'))
cw  = ConfigWriter()

print("=" * 70)
print("SECTION A: RUNTIME CONFIG")
print("=" * 70)
print(f"dry_run          : {cfg.get('dry_run')}")
st1 = db.get_user_settings(1)
st21 = db.get_user_settings(21)
st23 = db.get_user_settings(23)
print(f"U1  paper_mode   : {bool(st1.get('paper_mode'))}")
print(f"U21 paper_mode   : {bool(st21.get('paper_mode'))}")
print(f"U23 paper_mode   : {bool(st23.get('paper_mode'))}")
print(f"U1  health_status: {st1.get('health_status')} / {st1.get('safe_mode_reason')}")

print()
print("=" * 70)
print("SECTION B: SYNTHETIC ARTIFACT CHECK")
print("=" * 70)
with db.get_session() as s:
    t_live = s.execute(text("SELECT id, pair, status, is_paper FROM trades WHERE user_id=1 AND is_paper=0")).fetchall()
    print(f"User 1 live trades remaining: {len(t_live)}")
    for r in t_live:
        print(f"  WARN: id={r.id} {r.pair} status={r.status} is_paper={r.is_paper}")

    se_post = s.execute(text("SELECT COUNT(*) FROM signal_events WHERE user_id=1 AND timestamp >= '2026-09-27 18:00:00'")).scalar()
    print(f"User 1 signal_events after 18:00 UTC Sep 27: {se_post}")

    sh_post = s.execute(text("SELECT COUNT(*) FROM shadow_signals WHERE user_id=1 AND generation_candle_timestamp >= '2026-09-27 18:00:00'")).scalar()
    print(f"User 1 shadow_signals after 18:00 UTC Sep 27: {sh_post}")

    print(f"\nTotal trades: {s.execute(text('SELECT COUNT(*) FROM trades')).scalar()}")
    print(f"Total signal_events: {s.execute(text('SELECT COUNT(*) FROM signal_events')).scalar()}")
    print(f"Total shadow_signals: {s.execute(text('SELECT COUNT(*) FROM shadow_signals')).scalar()}")

print()
print("=" * 70)
print("SECTION C: COHORT 220-239")
print("=" * 70)
with db.get_session() as s:
    cohort = s.execute(text(
        "SELECT id, symbol, signal_status, trade_id, timestamp "
        "FROM signal_events WHERE id BETWEEN 220 AND 239 ORDER BY id"
    )).fetchall()
    resolved = 0
    for c in cohort:
        status_label = "RESOLVED" if c.signal_status in ('ACCEPTED','REJECTED') else "OPEN"
        if status_label == "RESOLVED":
            resolved += 1
        print(f"  id={c.id} {c.symbol:15s} status={c.signal_status:10s} trade_id={c.trade_id} ts={c.timestamp}")
    print(f"\nCohort total: {len(cohort)}, resolved: {resolved}, open: {len(cohort) - resolved}")

print()
print("=" * 70)
print("SECTION D: EXCHANGE STATE")
print("=" * 70)
try:
    ex = ExchangeHandler(cfg,
                         api_key=cw.decrypt_secret(st1.get('api_key_enc')),
                         api_secret=cw.decrypt_secret(st1.get('api_secret_enc')),
                         user_id=1)
    bal = ex.exchange.fetch_balance()
    info = bal.get('info', {})
    print(f"totalWalletBalance : {info.get('totalWalletBalance')}")
    print(f"availableBalance   : {info.get('availableBalance')}")
    pos = ex.fetch_positions_cached(0)
    active = [p for p in pos if float(p.get('contracts', 0) or 0) != 0]
    print(f"Active positions   : {len(active)}")
    for p in active:
        print(f"  {p['symbol']} {p['side']} {p['contracts']} contracts")
    oo = ex.exchange.fetch_open_orders()
    print(f"Open orders        : {len(oo)}")
    for o in oo:
        print(f"  {o['symbol']} {o['side']} {o['type']} {o['amount']} @ {o['price']}")
except Exception as e:
    print(f"Exchange error: {e}")

print()
print("=" * 70)
print("SECTION E: RECENT LOGS (last 200 lines)")
print("=" * 70)
import subprocess
result = subprocess.run(
    ['sudo', 'journalctl', '-u', 'tradingbot', '-n', '200', '--no-pager'],
    capture_output=True, text=True
)
lines = result.stdout.strip().split('\n')
err_429 = [l for l in lines if '429' in l]
err_auth = [l for l in lines if '401' in l or '403' in l or 'AuthenticationError' in l]
err_order = [l for l in lines if 'order' in l.lower() and ('error' in l.lower() or 'fail' in l.lower() or 'reject' in l.lower())]
err_exc = [l for l in lines if 'Traceback' in l or 'Exception' in l or 'ERROR' in l]
v335 = [l for l in lines if 'V3.3.5' in l]
restart = [l for l in lines if 'Started Crypto Trading Bot' in l]

print(f"429 rate-limit errors : {len(err_429)}")
for e in err_429[-3:]:
    print(f"  {e.strip()}")
print(f"Auth errors           : {len(err_auth)}")
for e in err_auth[-3:]:
    print(f"  {e.strip()}")
print(f"Order errors          : {len(err_order)}")
for e in err_order[-3:]:
    print(f"  {e.strip()}")
print(f"Exceptions/ERRORs     : {len(err_exc)}")
for e in err_exc[-5:]:
    print(f"  {e.strip()}")
print(f"V3.3.5 log entries    : {len(v335)}")
for e in v335[-5:]:
    print(f"  {e.strip()}")
print(f"Service restarts      : {len(restart)}")
for e in restart[-3:]:
    print(f"  {e.strip()}")

# Check for double evaluation evidence
double_check = [l for l in lines if 'Phase B Check Entry Time' in l]
print(f"\nPhase B Check Entry lines: {len(double_check)}")
print("Last 10:")
for e in double_check[-10:]:
    print(f"  {e.strip()}")
