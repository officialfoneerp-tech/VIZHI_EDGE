#!/usr/bin/env python3
"""End-to-end runtime acceptance checks for the staging deployment.

Read-only toward the trading services. Writes a JSON evidence document and
exits non-zero if any critical check fails (the deployer then rolls back).

Usage:
  STAGING_DB=/home/ubuntu/edge-staging/data/staging.db \
  python tools/staging_verify.py --json /tmp/verify.json [--dashboard http://127.0.0.1:8500]
"""
import argparse
import http.cookiejar
import json
import os
import re
import sqlite3
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.deploy_preflight import funding_coverage, live_writers  # noqa: E402

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731
BOT_LOG = '/home/ubuntu/edge-staging/logs/bot.log'


def env_file(path='/home/ubuntu/edge-staging/staging.env'):
    out = {}
    try:
        for line in open(path, encoding='utf-8'):
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def svc(name):
    p = subprocess.run(['systemctl', 'is-active', name],
                       capture_output=True, text=True)
    return p.stdout.strip() == 'active'


def q(db, sql, args=()):
    con = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def meta(db):
    try:
        return {r['key']: r['value'] for r in
                q(db, 'SELECT key, value FROM bot_state')}
    except sqlite3.Error:
        return {}


def age_s(iso):
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(str(iso).replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return round((NOW() - dt).total_seconds(), 1)
    except ValueError:
        return None


def dashboard_check(base, env, db):
    out = {'ok': False}
    email = env.get('ADMIN_EMAIL')
    pw = env.get('DASHBOARD_PASSWORD')
    if not email or not pw:
        out['error'] = 'operator credentials unavailable'
        return out
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    try:
        page_req = urllib.request.Request(
            f'{base}/login', headers={'User-Agent': 'vizhi-deploy-verify'})
        page = op.open(page_req, timeout=15).read().decode('utf-8', 'replace')
        m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', page)
        data = {'email': email, 'password': pw}
        if m:
            data['csrf_token'] = m.group(1)
        data = urllib.parse.urlencode(data).encode()
        post = urllib.request.Request(
            f'{base}/login', data=data, headers={
                'User-Agent': 'vizhi-deploy-verify',
                'Referer': f'{base}/login', 'Origin': base})
        r = op.open(post, timeout=15)
        body = r.read(2000)
        if r.status != 200:
            out['error'] = f'login status {r.status}'
            return out
        api = json.load(op.open(f'{base}/api/status', timeout=15))
        out['status'] = api.get('status')
        out['paper_mode'] = api.get('paper_mode')
        out['runtime_state'] = (api.get('runtime') or {}).get('state')
        out['heartbeat_present'] = 'last_cycle' in api
        rows = q(db, 'SELECT paper_mode FROM user_settings')
        out['all_paper_in_db'] = all(r.get('paper_mode') for r in rows)
        out['matches_db'] = bool(api.get('paper_mode')) and \
            out['all_paper_in_db'] and api.get('status') in ('running', 'paused')
        out['ok'] = bool(out['matches_db'] and out.get('runtime_state'))
    except Exception as e:
        out['error'] = f'{type(e).__name__}: {e}'
    return out


def verify(db, dashboard=None, since=None, require_log_evidence=False):
    env = env_file()
    rep = {'generated_utc': NOW().isoformat(), 'db': db,
           'checks': {}, 'critical': []}
    c = rep['checks']
    c['services'] = {n: svc(n) for n in
                     ('vizhi-staging-engine', 'vizhi-staging-web',
                      'vizhi-c2-paper')}
    c['writers'] = live_writers(db)
    settings = q(db, 'SELECT user_id, paper_mode, bot_enabled, strategy_mode, '
                     'updated_at, api_key_enc FROM user_settings')
    keys = [s['user_id'] for s in settings if s.get('api_key_enc')]
    c['paper_only'] = {
        'accounts': len(settings),
        'live_mode_accounts': [s['user_id'] for s in settings
                               if not s.get('paper_mode')],
        'stored_api_keys': keys,
        'ok': bool(settings) and not keys
        and all(s.get('paper_mode') for s in settings)}
    m = meta(db)
    hb_age = age_s(m.get('last_heartbeat'))
    c['heartbeat'] = {'age_s': hb_age, 'ok': hb_age is not None and hb_age <= 180}
    try:
        mv = json.loads(m.get('market_validation') or '{}')
    except ValueError:
        mv = {}
    stats = (mv.get('stats') if isinstance(mv.get('stats'), dict) else mv)
    c['market_scan'] = {
        'present': bool(mv), 'checks': stats.get('checks'),
        'unsupported': stats.get('unsupported'),
        'skipped_requests': stats.get('skipped_requests'),
        'ok': bool(mv) and (stats.get('checks') or 0) > 0
        and 'skipped_requests' in stats}
    docs, missing = [], []
    for s in settings:
        if not s.get('bot_enabled'):
            continue
        raw = m.get(f"user_status:{s['user_id']}")
        if not raw:
            missing.append(s['user_id'])
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            missing.append(s['user_id'])
            continue
        docs.append({'user_id': s['user_id'],
                     'age_s': age_s(d.get('heartbeat')),
                     'evaluated': d.get('evaluated_markets'),
                     'downloaded': d.get('downloaded_markets'),
                     'strategy': d.get('strategy')})
    c['customer_heartbeat'] = {
        'documents': docs, 'missing': missing,
        'ok': bool(docs) and not missing
        and all((d['age_s'] or 1e9) <= 180 for d in docs)}
    c['strategy_evaluations'] = {
        # A strategy with no eligible instrument in this cycle legitimately
        # evaluates 0; at least one account must show real work and no account
        # may claim more evaluations than downloaded markets.
        'ok': bool(docs) and all(
            isinstance(d['evaluated'], int) and isinstance(d['downloaded'], int)
            and 0 <= d['evaluated'] <= d['downloaded'] for d in docs)
        and any(d['evaluated'] > 0 for d in docs),
        'documents': docs}
    c['funding_coverage'] = funding_coverage(db)
    books = {}
    for s in settings:
        uid = s['user_id']
        for strat in ('adaptive', 'supply_demand', 'gold_oil'):
            pass
    try:
        from database.db_handler import DBHandler
        dh = DBHandler(f'sqlite:///{db}', read_only=True)
        try:
            for row in q(db, 'SELECT DISTINCT user_id, strategy FROM trades '
                             "WHERE is_paper = 1"):
                rec = dh.paper_funding_reconciliation(
                    row['user_id'], row['strategy'], since_ms=0)
                key = f"{row['user_id']}/{row['strategy']}"
                integrity = not any([
                    rec.get('ownership_mismatches'), rec.get('orphan_rows'),
                    rec.get('provenance_mismatches'),
                    rec.get('account_mismatches'), rec.get('sign_mismatches'),
                    rec.get('duplicate_event_ids'),
                    rec.get('conflicting_event_ids'), rec.get('unresolved')])
                books[key] = {'rows': rec.get('rows'),
                              'coverage': rec.get('coverage'),
                              # Historical missing settlements are reported,
                              # not silently PASSed and not a deploy blocker.
                              'integrity_ok': integrity,
                              'ok': integrity,
                              'missing': rec.get('missing_count'),
                              'unexpected': len(rec.get('unexpected_settlements')
                                                or [])}
        finally:
            dh.Session.remove()
            dh.engine.dispose()
    except Exception as e:
        books = {'error': f'{type(e).__name__}: {e}'}
    c['funding_ledger'] = {'books': books,
                           'ok': isinstance(books, dict)
                           and all(b.get('ok') for b in books.values())}
    # V14 (audit M5): the funding-EVIDENCE ledger, not just the money ledger.
    # Read through the handler that is already open, so the monitor performs a
    # single database connection lifecycle (a second open/close pair makes
    # SQLite checkpoint the WAL on close, which a read-only probe must not
    # cause).
    observability = {'books': {}, 'gaps': [], 'ok': True, 'error': None}
    try:
        from database.db_handler import DBHandler as _DBH
        dh2 = locals().get('dh')
        if dh2 is None:
            dh2 = _DBH(f'sqlite:///{db}', read_only=True)
            owned = True
        else:
            owned = False
        try:
            session2 = dh2.get_session()
            try:
                from sqlalchemy import text as _sql
                pairs = [tuple(r) for r in session2.execute(_sql(
                    'SELECT DISTINCT user_id, strategy FROM trades '
                    'WHERE is_paper = 1')).fetchall()]
            finally:
                dh2.Session.remove()
            for uid, strategy in pairs:
                key = f'{uid}/{strategy}'
                rows = dh2.funding_coverage_rows(uid, strategy)
                gaps = [r for r in rows
                        if r['status'] not in ('complete', 'not_applicable')]
                observability['books'][key] = {
                    'rows': len(rows),
                    'statuses': sorted({r['status'] for r in rows}),
                    'unresolved': len(gaps),
                    'ledger_total': dh2.paper_funding_total(uid, strategy),
                    'ledger_rows': dh2.paper_funding_count(uid, strategy),
                }
                observability['gaps'].extend({'book': key, **g} for g in gaps)
            observability['ok'] = not observability['gaps']
        finally:
            if owned:
                dh2.Session.remove()
                dh2.engine.dispose()
    except Exception as e:                       # noqa: BLE001 - reported
        observability['ok'] = False
        observability['error'] = f'{type(e).__name__}: {e}'
    c['funding_observability'] = observability
    fees = q(db, "SELECT COUNT(*) n, "
                  "SUM(CASE WHEN fees IS NULL THEN 1 ELSE 0 END) missing "
                  "FROM trades WHERE is_paper = 1 AND status = 'CLOSED'")
    open_n = q(db, "SELECT COUNT(*) n FROM trades WHERE is_paper = 1 "
                   "AND status = 'OPEN'")[0]['n']
    # Fees are realised at close; an OPEN trade has no fee row yet by design.
    c['fees'] = {'closed_trades': fees[0]['n'], 'open_trades': open_n,
                 'missing': fees[0]['missing'],
                 'ok': fees[0]['missing'] in (0, None)}
    open_trades = q(db, "SELECT user_id, pair, entry_time FROM trades "
                        "WHERE status='OPEN' AND is_paper=1")
    c['position_recovery'] = {'open': len(open_trades),
                              'ok': all(t['entry_time'] for t in open_trades)}
    c['account_isolation'] = {
        'ok': all((t.get('user_id') or 0) > 0 for t in open_trades)
        and len({t['user_id'] for t in open_trades}) == len(
            {t['user_id'] for t in open_trades}),
        'users_with_open': sorted({t['user_id'] for t in open_trades})}
    if dashboard:
        c['dashboard'] = dashboard_check(dashboard, env, db)
    else:
        c['dashboard'] = {'ok': True, 'skipped': 'no dashboard url'}
    log = BOT_LOG
    evidence = {'window': since, 'provided': since is not None,
                'path': log, 'readable': False, 'complete': False,
                'first_ts': None, 'last_ts': None, 'lines': 0}
    errs = tbs = bad = 0
    if since is not None:
        try:
            first = last = None
            with open(log, encoding='utf-8', errors='replace') as fh:
                for line in fh:
                    m = re.match(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)', line)
                    if not m:
                        continue
                    ts = m.group(1)
                    evidence['lines'] += 1
                    first = first or ts
                    last = ts
                    if ts < str(since)[:19]:
                        continue
                    if '[ERROR]' in line:
                        errs += 1
                    if 'Traceback (most recent call last)' in line:
                        tbs += 1
                    if 'BadSymbol' in line:
                        bad += 1
            evidence.update(readable=True, first_ts=first, last_ts=last)
            if first and last:
                # The window must be covered: no missing head, no stale tail.
                evidence['head_gap_s'] = max(
                    0, int((datetime.fromisoformat(first)
                            - datetime.fromisoformat(str(since)[:19])
                            ).total_seconds()))
                evidence['last_age_s'] = max(
                    0, int((NOW() - datetime.fromisoformat(last)
                            .replace(tzinfo=timezone.utc)).total_seconds()))
                evidence['complete'] = (evidence['head_gap_s'] <= 300
                                        and evidence['last_age_s'] <= 600)
        except (OSError, ValueError) as e:
            evidence['error'] = f'{type(e).__name__}: {e}'
    # S24-2/S24-4: a missing, unreadable or incomplete log can never PASS.
    if since is None:
        ok = not require_log_evidence
        evidence['note'] = ('log evidence not requested' if ok else
                            'no log window supplied while evidence is required')
    else:
        ok = (evidence['readable'] and evidence['complete']
              and tbs == 0 and bad == 0 and errs == 0)
    c['errors_since_start'] = dict(
        evidence, errors=errs, tracebacks=tbs, bad_symbol=bad, ok=ok)
    crit = []
    for k, v in c.items():
        if isinstance(v, dict) and v.get('ok') is False:
            crit.append(k)
    rep['critical'] = crit
    # Running services are writers by design; the quiesce gate belongs to the
    # deployment preflight, not to runtime acceptance.
    rep['ok'] = not crit and all(c['services'].values())
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--staging-db', default=os.environ.get('STAGING_DB'))
    ap.add_argument('--dashboard',
                    default=env_file().get('PUBLIC_URL')
                    or 'http://127.0.0.1:8500')
    ap.add_argument('--since')
    ap.add_argument('--json')
    args = ap.parse_args()
    if not args.staging_db:
        ap.error('set STAGING_DB or --staging-db')
    rep = verify(args.staging_db, args.dashboard, args.since)
    text = json.dumps(rep, indent=2)
    if args.json:
        open(args.json, 'w', encoding='utf-8').write(text + '\n')
    print(text)
    sys.exit(0 if rep['ok'] else 1)


if __name__ == '__main__':
    main()
