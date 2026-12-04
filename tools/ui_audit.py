"""Browser UI audit — a throwaway SQLite account, real rendered screenshots.

Seeds an isolated database (admin + a paper subscriber + an ordinary user),
serves the real Flask app on 127.0.0.1, signs in through the real login form
and captures every page at desktop and mobile widths with Playwright.

Nothing touches the production database, .env, an exchange key or an order.

Run:
    PYTHONPATH=.venv/lib/python3.12/site-packages .venv/bin/python tools/ui_audit.py
"""
import argparse
import json
import os
import pathlib
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TMP = pathlib.Path(tempfile.mkdtemp(prefix='vizhi_ui_'))
os.environ['SESSION_KEY_PATH'] = str(TMP / '.session_key')
os.environ['ADMIN_EMAIL'] = 'admin@test.local'
os.environ.pop('DATABASE_URL', None)

CONFIG = """\
dry_run: true
use_testnet: false
exchange: binance
market_type: futures
timeframe: 1h
htf_timeframe: 4h
trading_pairs: [BTC/USDT, ETH/USDT, SOL/USDT]
strategy:
  strategy_mode: supply_demand
  ema_short_period: 9
  ema_long_period: 21
  rsi_period: 14
  volume_ma_period: 20
  atr_period: 14
  adx_period: 14
  macd_fast: 12
  macd_slow: 26
  macd_signal: 9
supply_demand:
  paper_start_equity: 250
  risk_percent: 2.0
  swing_len: 15
  min_zone_distance: 44
  zone_height_atr: 1.0
  stop_buffer_atr: 1.0
  tp_atr_mult: 2.5
  trend_filter: true
  trend_ema: 50
  entry_fill_or_cancel: true
  cooldown_bars_after_exit: 3
  max_fills_per_zone: 1
  max_open_trades: 3
  long_only: false
  entry_at: mid
adaptive:
  risk_percent: 1.0
  paper_start_equity: 250
  market_filter:
    enabled: true
    leader: BTC/USDT
    min_leader_adx: 35
gold_oil:
  enabled: true
  pairs: [XAU/USDT, CL/USDT]
  timeframe: 4h
  sl_pct: 3.0
  tp_pct: 6.0
  paper_only: true
risk:
  risk_per_trade_percent: 2.0
  max_open_trades: 3
  daily_loss_limit_percent: 10.0
  max_margin_usage_percent: 20
  max_margin_per_trade_pct: 10
  stop_loss_atr_multiplier: 1.5
  take_profit_atr_multiplier: 3.0
  min_trade_value: 5
  use_trailing_stop: false
  leverage:
    default: 10
system:
  dashboard_password: adminpass123
  server_ip: 203.0.113.10
payment:
  amount_usd: 20
  methods:
    - {label: USDT TRC20, address: TTestAddressForUiOnly}
hosting:
  provider: Tencent Cloud
  location: Singapore
"""
(TMP / 'config.yaml').write_text(CONFIG)
os.chdir(TMP)


def seed(db):
    from dashboard import accounts as acct
    from dashboard import app as appmod
    a = db.create_user('alice@test.local', 'password-a1', 'Alice')
    b = db.create_user('bob@test.local', 'password-b1', 'Bob')
    alice, bob = a['user_id'], b['user_id']
    acct.complete_verification(db, alice)
    acct.complete_verification(db, bob)
    db.update_user_settings(alice, paper_mode=True, strategy_mode='supply_demand',
                            bot_enabled=True, max_open_trades=3, risk_per_trade_percent=2.0)
    db.update_user_settings(bob, paper_mode=True, strategy_mode='adaptive',
                            bot_enabled=False)
    db.set_meta(f'legal_accepted:{alice}', appmod.LEGAL_VERSION)
    db.set_meta(f'legal_accepted:{bob}', appmod.LEGAL_VERSION)

    for i, (pair, side, entry, stop, tp, status) in enumerate([
            ('BTC/USDT', 'LONG', 60000.0, 58200.0, 64500.0, 'OPEN'),
            ('ETH/USDT', 'SHORT', 3000.0, 3100.0, 2750.0, 'PENDING'),
            ('SOL/USDT', 'LONG', 150.0, 144.0, 168.0, 'OPEN')]):
        row = db.create_pending({'user_id': alice, 'pair': pair, 'side': side,
                                 'amount': 0.01, 'entry_price': entry,
                                 'stop_loss': stop, 'take_profit': tp,
                                 'entry_atr': entry * 0.01, 'strategy': 'supply_demand',
                                 'is_paper': True, 'zone_key': f'ui{i}',
                                 'entry_reason': 'UI audit seed: 4h with-trend zone',
                                 'market_regime': 'UP'})
        if status == 'OPEN':
            db.promote_pending(row['id'], entry, 0.01)
    for i, pnl in enumerate([12.5, -8.0, 20.0, -6.0, 15.0]):
        row = db.log_trade({'user_id': alice, 'pair': ['BTC/USDT', 'ETH/USDT', 'SOL/USDT'][i % 3],
                            'side': 'LONG', 'amount': 0.01, 'entry_price': 100.0,
                            'stop_loss': 95.0, 'take_profit': 112.5,
                            'strategy': 'supply_demand', 'is_paper': True,
                            'entry_atr': 1.5, 'zone_key': f'closed{i}',
                            'entry_reason': 'UI audit seed: closed trade',
                            'market_regime': 'UP'})
        db.close_trade(row['id'], 100.0 + pnl / 0.01, pnl, 'Take Profit' if pnl > 0 else 'Stop Loss')
    db.log_signal_event({'user_id': alice, 'symbol': 'BTC/USDT', 'side': 'LONG',
                         'strategy': 'supply_demand', 'timeframe': '1h',
                         'entry_price': 60000.0, 'stop_loss': 58200.0,
                         'take_profit': 64500.0, 'rvol': 1.8, 'zone_low': 59500.0,
                         'zone_high': 60500.0, 'signal_status': 'DETECTED',
                         'entry_reason': 'UI audit seed: signal',
                         'market_regime': 'UP',
                         'source_candle_time': '2026-12-04T00:00:00+00:00'})
    db.set_meta('last_cycle', '2026-12-04T03:00:00+00:00')
    db.set_meta('last_market_update', '2026-12-04T03:00:00+00:00')
    db.set_meta('pair_count', '3')
    db.set_meta('dry_run', 'True')
    return alice, bob


def metrics(page):
    return page.evaluate("""() => ({
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth,
        scrollHeight: document.documentElement.scrollHeight,
        bodyText: document.body.innerText.slice(0, 4000),
        title: document.title,
        buttons: [...document.querySelectorAll('button,a.btn,input[type=submit]')]
                 .filter(e => e.offsetParent !== null).length,
        placeholders: (document.body.innerText.match(/NEW_VPS_IP|CHANGE_ME|None|undefined|NaN/g) || []).slice(0, 8),
    })""")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(ROOT / 'docs/recovery/screenshots'))
    ap.add_argument('--port', type=int, default=5099)
    args = ap.parse_args()
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    from werkzeug.serving import make_server
    from database.db_handler import DBHandler
    from dashboard import app as appmod

    db = DBHandler(f"sqlite:///{(TMP / 'ui.db').as_posix()}")
    appmod.wire(db=db, password='adminpass123', exchange=None)
    alice, bob = seed(db)
    appmod.app.config.update(TESTING=True, WTF_CSRF_ENABLED=True)

    server = make_server('127.0.0.1', args.port, appmod.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    time.sleep(0.7)
    base = f'http://127.0.0.1:{args.port}'

    from playwright.sync_api import sync_playwright
    report = {'pages': [], 'console': [], 'base': base}
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for label, vp in (('desktop', {'width': 1440, 'height': 900}),
                          ('mobile', {'width': 390, 'height': 844})):
            ctx = browser.new_context(viewport=vp, device_scale_factor=1)
            page = ctx.new_page()
            page.on('console', lambda msg: report['console'].append(
                {'page': page.url, 'type': msg.type, 'text': msg.text[:300]})
                if msg.type in ('error', 'warning') else None)
            page.on('response', lambda resp: report.setdefault('bad_responses', []).append(
                {'page': page.url, 'status': resp.status, 'url': resp.url})
                if resp.status >= 400 else None)
            page.goto(base + '/login', wait_until='networkidle')
            page.fill('input[name=email]', 'alice@test.local')
            page.fill('input[name=password]', 'password-a1')
            page.click('button[type=submit]')
            page.wait_for_load_state('networkidle')
            routes = ['/', '/mybot', '/settings', '/billing', '/reports', '/welcome',
                      '/terms', '/privacy', '/risk']
            for route in routes:
                page.goto(base + route, wait_until='networkidle')
                page.wait_for_timeout(400)
                m = metrics(page)
                m.update({'label': label, 'route': route, 'url': page.url,
                          'http_status': page.evaluate(
                              "() => performance.getEntriesByType('navigation')[0]?.responseStatus || 0")})
                report['pages'].append(m)
                safe = route.strip('/').replace('/', '-') or 'dashboard'
                page.screenshot(path=str(out / f'{label}-{safe}.png'), full_page=True)
            # Signed-in admin pages, separate context.
            actx = browser.new_context(viewport=vp)
            apage = actx.new_page()
            apage.goto(base + '/login', wait_until='networkidle')
            apage.fill('input[name=email]', 'admin@test.local')
            apage.fill('input[name=password]', 'adminpass123')
            apage.click('button[type=submit]')
            apage.wait_for_load_state('networkidle')
            for route in ['/admin', '/admin/accounts', '/monitor', '/lab']:
                apage.goto(base + route, wait_until='networkidle')
                apage.wait_for_timeout(400)
                m = metrics(apage)
                m.update({'label': label, 'route': route, 'url': apage.url,
                          'http_status': apage.evaluate(
                              "() => performance.getEntriesByType('navigation')[0]?.responseStatus || 0")})
                report['pages'].append(m)
                safe = route.strip('/').replace('/', '-')
                apage.screenshot(path=str(out / f'{label}-{safe}.png'), full_page=True)
            ctx.close()
            actx.close()
        browser.close()
    server.shutdown()

    problems = []
    for p in report['pages']:
        if p['scrollWidth'] > p['innerWidth'] + 2:
            problems.append(f"{p['label']} {p['route']}: horizontal overflow "
                            f"{p['scrollWidth']}>{p['innerWidth']}")
        if p['placeholders']:
            problems.append(f"{p['label']} {p['route']}: placeholder text {p['placeholders']}")
        if 'login' in p['url'] and p['route'] not in ('/terms', '/privacy', '/risk'):
            problems.append(f"{p['label']} {p['route']}: redirected to login ({p['url']})")
    report['problems'] = problems
    (out / 'ui_audit.json').write_text(json.dumps(report, indent=2))
    print(f'screenshots: {out}')
    print(f"pages={len(report['pages'])} console={len(report['console'])} problems={len(problems)}")
    for p in problems:
        print('  PROBLEM', p)
    for c in report['console'][:10]:
        print('  CONSOLE', c)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
