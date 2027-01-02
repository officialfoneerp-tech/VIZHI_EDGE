#!/usr/bin/env python3
"""End-to-end runtime acceptance checks for the staging deployment.

Read-only toward the trading services. Writes a JSON evidence document and
exits non-zero if any critical check fails (the deployer then rolls back).

Usage:
  STAGING_DB=/home/ubuntu/edge/runtime/edge-staging/data/staging.db \
  python tools/staging_verify.py --json /tmp/verify.json [--dashboard http://127.0.0.1:8500]
"""
import argparse
import http.cookiejar
import json
import os
import time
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
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGING_ROOT = os.environ.get(
    'VIZHI_STAGING_ROOT', os.path.join(ROOT, 'runtime', 'edge-staging'))
BOT_LOG = os.environ.get(
    'VIZHI_BOT_LOG', os.path.join(STAGING_ROOT, 'logs', 'bot.log'))
DEFAULT_ENV_FILE = os.environ.get(
    'VIZHI_ENV_FILE', os.path.join(STAGING_ROOT, 'staging.env'))


def env_file(path=None):
    path = path or DEFAULT_ENV_FILE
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
    try:
        p = subprocess.run(['systemctl', 'is-active', name],
                           capture_output=True, text=True,
                           timeout=10)
    except (OSError, subprocess.SubprocessError):
        # An unresponsive D-Bus is a failed service-assertion, never a hang
        # that stalls the whole stability monitor sample.
        return False
    return (p.stdout or '').strip() == 'active'


def q(db, sql, args=()):
    con = sqlite3.connect(f'file:{db}?mode=ro', uri=True, timeout=10)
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


def age_within(age, limit=180):
    """Freshness test that keeps a 0.0-second age (same-tick write) fresh."""
    return age is not None and age <= limit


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


SETTLEMENT_DEADLINE_S = 120.0   # a boundary is pending, not missing, until then
SETTLEMENT_RETRY_S = 5.0
SETTLEMENT_WAIT_S = 150.0      # total budget shared by all books


def _reconcile_with_pending(dh, user_id, strategy, lookup, service,
                            deadline_s, retry_s, wait_until, now_ms=None):
    """Wait, bounded, for just-passed settlements to be booked.

    The venue publishes and the worker books a settlement a few seconds after
    the nominal boundary. A verifier that samples in that gap must observe the
    *pending* obligation, wait within an explicit deadline, and then decide.
    The first observation and every retry are preserved; if the deadline or
    the shared budget is exhausted with obligations still pending, the result
    fails closed.
    """
    attempts, initial_pending = [], None
    started = time.monotonic()
    while True:
        rec = dh.paper_funding_reconciliation(
            user_id, strategy, since_ms=0, instrument_lookup=lookup,
            funding_service=service,
            settlement_deadline_s=deadline_s, now_ms=now_ms)
        pending = int(rec.get('pending_count') or 0)
        attempts.append({'at': NOW().isoformat(), 'pending': pending,
                         'missing': int(rec.get('missing_count') or 0),
                         'reconciled': bool(rec.get('reconciled')),
                         'ok': bool(rec.get('ok'))})
        if initial_pending is None:
            initial_pending = pending
        if pending == 0:
            break
        age_s = float(rec.get('oldest_pending_age_s') or 0.0)
        remaining_deadline = float(deadline_s) - age_s
        remaining_budget = wait_until - time.monotonic()
        if remaining_deadline <= 0 or remaining_budget <= 0:
            break
        time.sleep(max(0.01, min(float(retry_s), remaining_deadline,
                                 remaining_budget)))
    rec['settle_attempts'] = attempts
    rec['initial_pending'] = int(initial_pending or 0)
    rec['settled_after_s'] = (round(time.monotonic() - started, 3)
                              if initial_pending else 0.0)
    if int(rec.get('pending_count') or 0) > 0:
        rec['pending_unresolved'] = True
        rec['pending_reason'] = (
            'settlement wait budget exhausted with pending obligations')
        rec['ok'] = False
        rec['reconciled'] = False
    else:
        rec['pending_unresolved'] = False
    return rec


def verify(db, dashboard=None, since=None, require_log_evidence=False,
           funding_kwargs=None, settlement_deadline_s=SETTLEMENT_DEADLINE_S,
           settlement_retry_s=SETTLEMENT_RETRY_S,
           settlement_wait_s=SETTLEMENT_WAIT_S):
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
    c['heartbeat'] = {'age_s': hb_age, 'ok': age_within(hb_age)}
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
        and all(age_within(d['age_s']) for d in docs)}
    c['strategy_evaluations'] = {
        # A strategy with no eligible instrument in this cycle legitimately
        # evaluates 0; at least one account must show real work and no account
        # may claim more evaluations than downloaded markets.
        'ok': bool(docs) and all(
            isinstance(d['evaluated'], int) and isinstance(d['downloaded'], int)
            and 0 <= d['evaluated'] <= d['downloaded'] for d in docs)
        and any(d['evaluated'] > 0 for d in docs),
        'documents': docs}
    funding_kwargs = dict(funding_kwargs or {})
    c['funding_coverage'] = funding_coverage(db, **{
        k: v for k, v in funding_kwargs.items()
        if k in ('instrument_lookup', 'since_hours')})
    # ------------------------------------------------------------------
    # Two DIFFERENT questions, answered separately (V14.1 audit A02/A10):
    #
    #   funding_migration  - is the schema / evidence source ready?
    #   funding_financial  - is the money actually reconciled?
    #
    # V13's verifier answered only the first and called it the second: a
    # reconciliation ERROR produced `ok: True` because every field it read was
    # absent, and missing/unexpected settlements were never consulted at all.
    # ------------------------------------------------------------------
    service = funding_kwargs.get('funding_service')
    lookup = funding_kwargs.get('instrument_lookup')
    try:
        from database.db_handler import DBHandler
        dh = DBHandler(f'sqlite:///{db}', read_only=True)
    except Exception as e:                       # noqa: BLE001 - reported
        dh = None
        c['funding_migration'] = {'ok': False,
                                  'error': f'{type(e).__name__}: {e}'}
        c['funding_financial'] = {'ok': False, 'books': {},
                                  'error': f'{type(e).__name__}: {e}'}
        c['funding_ledger'] = {'books': {}, 'ok': False,
                               'error': f'{type(e).__name__}: {e}'}
    if dh is not None:
        try:
            from core.funding_summary import COVERAGE_MAX_AGE_MS
            from sqlalchemy import inspect as _inspect
            insp = _inspect(dh.engine)
            tables = set(insp.get_table_names())
            need_tables = {'trades', 'paper_funding', 'funding_coverage'}
            missing_tables = sorted(need_tables - tables)
            cols = ({col['name'] for col in insp.get_columns('paper_funding')}
                    if 'paper_funding' in tables else set())
            need_cols = {'settlement_id', 'venue', 'venue_account',
                         'exchange_event_id', 'mark_source'}
            missing_cols = sorted(need_cols - cols)
            c['funding_migration'] = {
                'tables_missing': missing_tables,
                'columns_missing': missing_cols,
                'ok': not missing_tables and not missing_cols,
            }
            books, fin_books, evidence_books = {}, {}, {}
            wait_until = time.monotonic() + max(0.0, float(settlement_wait_s))
            for row in q(db, 'SELECT DISTINCT user_id, strategy FROM trades '
                             'WHERE is_paper = 1'):
                key = f"{row['user_id']}/{row['strategy']}"
                try:
                    rec = _reconcile_with_pending(
                        dh, row['user_id'], row['strategy'], lookup, service,
                        settlement_deadline_s, settlement_retry_s, wait_until)
                except Exception as e:           # noqa: BLE001 - reported
                    rec = {'error': f'{type(e).__name__}: {e}',
                           'ok': False, 'coverage': 'unresolved'}
                if rec.get('error'):
                    # An error is NEVER a pass (A02).
                    books[key] = {'error': rec['error'], 'ok': False,
                                  'rows': rec.get('rows')}
                    fin_books[key] = {'error': rec['error'], 'ok': False,
                                      'missing': None, 'unexpected': None}
                    continue
                integrity = not any([
                    rec.get('ownership_mismatches'), rec.get('orphan_rows'),
                    rec.get('provenance_mismatches'),
                    rec.get('account_mismatches'), rec.get('venue_mismatches'),
                    rec.get('sign_mismatches'),
                    rec.get('duplicate_event_ids'),
                    rec.get('conflicting_event_ids'), rec.get('unresolved')])
                missing = int(rec.get('missing_count') or 0)
                unexpected = len(rec.get('unexpected_settlements') or [])
                unresolved = len(rec.get('unresolved') or [])
                # B04: an empty coverage table is "missing evidence", not
                # "nothing to check". Instrument type decides whether funding
                # was ever applicable, never the absence of a row. Coverage is
                # checked per (venue, pair): one fresh row must not excuse a
                # second obligation with no row or an old one.
                from core.paper_funding import venue_for_exchange
                perp_scopes = sorted({
                    (venue_for_exchange(sch.get('venue')), sch['pair'])
                    for sch in (rec.get('schedule') or [])
                    if sch.get('interval_h') and sch.get('pair')})
                perp_pairs = sorted({pair for _, pair in perp_scopes})
                try:
                    cov_state = dh.funding_coverage_state(
                        row['user_id'], row['strategy'])
                except Exception as exc:         # noqa: BLE001 - reported
                    cov_state = {'rows': [], 'error':
                                 f'{type(exc).__name__}: {exc}'}
                cov_rows = cov_state.get('rows') or []
                cov_scopes = {
                    (venue_for_exchange(r.get('venue')), r.get('pair'))
                    for r in cov_rows}
                missing_scopes = [s for s in perp_scopes
                                  if s not in cov_scopes]
                relevant = [
                    r for r in cov_rows
                    if (venue_for_exchange(r.get('venue')), r.get('pair'))
                    in set(perp_scopes)]
                if cov_state.get('error'):
                    coverage_state = 'unreadable'
                elif not perp_scopes:
                    coverage_state = 'not_applicable'
                elif missing_scopes or not relevant:
                    coverage_state = 'missing'
                elif any(int(r.get('checked_ms') or 0) <
                         (int(time.time() * 1000) - COVERAGE_MAX_AGE_MS)
                         for r in relevant):
                    coverage_state = 'stale'
                else:
                    coverage_state = 'present'
                books[key] = {
                    'rows': rec.get('rows'),
                    'coverage': rec.get('coverage'),
                    'signed_total': rec.get('signed_total'),
                    'missing': missing,
                    'unexpected': unexpected,
                    # Ledger integrity: no foreign/orphan/dup/provenance row.
                    'integrity_ok': integrity,
                    'ok': integrity,
                }
                # Financial completeness: evidence resolved AND every expected
                # settlement booked AND nothing booked off-grid.
                fin_books[key] = {
                    'rows': rec.get('rows'),
                    'signed_total': rec.get('signed_total'),
                    'equity_delta_from_funding':
                        rec.get('equity_delta_from_funding'),
                    'coverage': rec.get('coverage'),
                    'mark_quality': rec.get('mark_quality'),
                    'mark_ledger': rec.get('mark_ledger'),
                    'coverage_state': coverage_state,
                    'coverage_rows': len(cov_rows),
                    'perp_pairs': perp_pairs,
                    'coverage_missing': [f'{pair}@{venue}'
                                         for venue, pair in missing_scopes],
                    'coverage_error': cov_state.get('error'),
                    'missing': missing,
                    'unexpected': unexpected,
                    'unresolved': unresolved,
                    'integrity_ok': integrity,
                    'reconciled': bool(rec.get('reconciled')),
                    # V16.3 settlement timing evidence.
                    'pending': (rec.get('pending_settlements') or [])[:5],
                    'pending_count': int(rec.get('pending_count') or 0),
                    'pending_initial': int(rec.get('initial_pending') or 0),
                    'pending_unresolved': bool(
                        rec.get('pending_unresolved')),
                    'oldest_pending_age_s': rec.get('oldest_pending_age_s'),
                    'settled_after_s': rec.get('settled_after_s'),
                    'settle_attempts': rec.get('settle_attempts') or [],
                    'settlement_deadline_s': rec.get('settlement_deadline_s'),
                    'last_settlement_ms': rec.get('last_settlement_ms'),
                    'next_boundary_ms': rec.get('next_boundary_ms'),
                    'ok': bool(integrity and rec.get('reconciled')
                               and not missing and not unexpected
                               and not unresolved
                               and not rec.get('pending_unresolved')
                               and coverage_state in ('present',
                                                      'not_applicable')
                               and rec.get('coverage') == 'complete'),
                }
                # Evidence freshness/completeness for this book's pairs.
                pairs = []
                for sch in rec.get('schedule') or []:
                    # A spot instrument has no funding evidence to be fresh;
                    # requiring it made a legitimate spot book permanently
                    # critical (F08).
                    if (sch.get('instrument') == 'spot'
                            or not sch.get('interval_h')):
                        continue
                    venue = sch.get('venue')
                    pair = sch.get('pair')
                    status, age = 'unknown', None
                    if service is not None and venue:
                        try:
                            cov = service.coverage(venue, pair)
                            status, age = cov.get('status'), cov.get('age_s')
                        except Exception:        # noqa: BLE001 - reported
                            status = 'error'
                    pairs.append({'pair': pair, 'venue': venue,
                                  'instrument': sch.get('instrument'),
                                  'interval_h': sch.get('interval_h'),
                                  'source': sch.get('source'),
                                  'evidence_status': status,
                                  'evidence_age_s': age})
                evidence_books[key] = {
                    'pairs': pairs,
                    'required': bool(pairs),
                    'ok': all(p['evidence_status'] in ('fresh', 'stale')
                              and p['interval_h'] for p in pairs),
                }
            c['funding_ledger'] = {
                'books': books,
                'ok': bool(books) and all(b.get('ok') for b in books.values())}
            c['funding_financial'] = {
                'books': fin_books,
                'ok': bool(fin_books) and all(b.get('ok')
                                              for b in fin_books.values()),
            }
            c['funding_evidence'] = {
                'books': evidence_books,
                'ok': (bool(evidence_books)
                       and all(b.get('ok') for b in evidence_books.values()))
                      if service is not None else None,
            }
            if service is None:
                # No evidence service provided: freshness is NOT asserted.
                # Keep `ok: None` so a caller (and the release gate) can
                # distinguish "not checked" from "checked and passed".
                c['funding_evidence']['not_asserted'] = True
        finally:
            try:
                dh.Session.remove()
                dh.engine.dispose()
            except Exception:
                pass
    # V14 (audit M5): the funding-EVIDENCE ledger stored by the booking
    # engine. Read through a single connection lifecycle.
    observability = {'books': {}, 'gaps': [], 'ok': True, 'error': None}
    try:
        from database.db_handler import DBHandler as _DBH
        dh2 = _DBH(f'sqlite:///{db}', read_only=True)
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
                        if r['status'] not in ('complete', 'not_applicable',
                                               'no_settlement')]
                observability['books'][key] = {
                    'rows': len(rows),
                    'statuses': sorted({r['status'] for r in rows}),
                    'unresolved': len(gaps),
                    # V16: a verified zero-settlement window is a pass, but
                    # it must be visible as such with its venue-declared
                    # cadence, not silently merged into "complete".
                    'verified_zero': len([r for r in rows
                                          if r.get('verified_zero')]),
                    'verified_zero_pairs': sorted(
                        {r['pair'] for r in rows if r.get('verified_zero')}),
                    'ledger_total': dh2.paper_funding_total(uid, strategy),
                    'ledger_rows': dh2.paper_funding_count(uid, strategy),
                }
                observability['gaps'].extend({'book': key, **g} for g in gaps)
            observability['ok'] = not observability['gaps']
        finally:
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
        # Not a tautology: every open paper row must have a real owner, and a
        # user may not have two OPEN rows for the same pair on the same venue
        # (that is the shape a cross-account mix-up produces).
        'ok': all((t.get('user_id') or 0) > 0 for t in open_trades)
        and len({(t['user_id'], t['pair']) for t in open_trades})
        == len(open_trades),
        'users_with_open': sorted({t['user_id'] for t in open_trades})}
    if dashboard:
        c['dashboard'] = dashboard_check(dashboard, env, db)
    else:
        c['dashboard'] = {'ok': None, 'skipped': 'no dashboard url'}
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
    # Running services are writers by design; the quiesce gate belongs to the
    # deployment preflight, not to runtime acceptance. A skipped dashboard or
    # an unasserted evidence check is NOT a pass (F09).
    checks_asserted = (c.get('dashboard', {}).get('ok') is True
                       and c.get('funding_evidence', {}).get('ok') is True)
    crit = []
    for k, v in c.items():
        if isinstance(v, dict) and v.get('ok') is False:
            crit.append(k)
    # V16: a down service and an unasserted check are failures with a cause.
    # The V15 samples carried `ok=False, critical=[]` for a service-down
    # sample, which made the failure impossible to attribute.
    if isinstance(c.get('services'), dict) and not all(
            c['services'].values()):
        crit.append('services')
    if not checks_asserted:
        crit.append('checks_not_asserted')
    rep['critical'] = crit
    rep['ok'] = (not crit and all(c['services'].values())
                 and checks_asserted)
    rep['checks_asserted'] = checks_asserted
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
    # A10: when run as the monitor/CLI, the freshness of the venue's own
    # settlement evidence is checked too (a service is passed, so
    # `funding_evidence` is a real verdict rather than "not asserted").
    funding_kwargs = {}
    if os.environ.get('VIZHI_SKIP_EVIDENCE') != '1':
        try:
            from core.funding_schedule import get_default_service
            funding_kwargs['funding_service'] = get_default_service()
        except Exception as e:                   # noqa: BLE001 - reported
            print(f'evidence service unavailable: {e}', file=sys.stderr)
    rep = verify(args.staging_db, args.dashboard, args.since,
                 funding_kwargs=funding_kwargs)
    text = json.dumps(rep, indent=2)
    if args.json:
        open(args.json, 'w', encoding='utf-8').write(text + '\n')
    print(text)
    sys.exit(0 if rep['ok'] else 1)


if __name__ == '__main__':
    main()
