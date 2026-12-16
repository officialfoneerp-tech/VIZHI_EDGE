#!/usr/bin/env python3
"""V19 page-by-page Playwright CLI QA against the isolated QA environment.

Uses ONLY the official `playwright-cli` command (not browser MCP):
  - disposable accounts + synthetic trades/signals in /tmp/vizhi-v19-qa
  - desktop + mobile screenshots, action traces, console and network checks
  - arithmetic assertions against seeded expectations and API payloads
  - form validation, successful saves/submits, modal/cancel, nav and charts

    /usr/bin/python3 tools/v19_playwright_qa.py \
      --base http://127.0.0.1:8619 \
      --out research/external_tech/evidence/v19/playwright_qa
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = 'http://127.0.0.1:8619'
OUT = ROOT / 'research/external_tech/evidence/v19/playwright_qa'
SCREEN = OUT / 'screenshots'
TRACES = OUT / 'traces'
SNAPS = OUT / 'snapshots'
ACC = {
    'alice': ('qa-alice@vizhi.test', 'QaAlice-2026!'),
    'bob': ('qa-bob@vizhi.test', 'QaBob-2026!'),
    'dave': ('qa-dave@vizhi.test', 'QaDave-2026!'),
    'admin': ('qa-admin@vizhi.test', 'QaAdmin-2026!'),
    'carol': ('qa-carol@vizhi.test', 'QaCarol-2026!'),
}
PROBLEMS = []
EVIDENCE = []
CURRENT_SESSION = None
TRACE = False


def problem(code, detail, severity='defect', **extra):
    item = {'code': code, 'severity': severity, 'detail': detail, **extra}
    PROBLEMS.append(item)
    print('  PROBLEM', code, detail, flush=True)


def check(cond, code, detail, **extra):
    if not cond:
        problem(code, detail, **extra)
    return bool(cond)


def cli(*args, timeout=120, check_rc=False, session=None):
    s = session or CURRENT_SESSION
    cmd = ['playwright-cli', f'-s={s}', *map(str, args), '--json']
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                       timeout=timeout)
    out = r.stdout.strip()
    try:
        data = json.loads(out) if out else {}
    except Exception:
        data = {'raw': out, 'stderr': r.stderr, 'rc': r.returncode}
    if check_rc and r.returncode != 0:
        raise RuntimeError(f'playwright-cli failed {cmd}: {out[-500:]} {r.stderr[-300:]}')
    return data


def walk(n):
    if isinstance(n, dict):
        if 'role' in n or 'ref' in n:
            yield n
        for c in n.get('children', []) or []:
            yield from walk(c)
    elif isinstance(n, list):
        for c in n:
            yield from walk(c)


def snap_nodes(session=None):
    d = cli('snapshot', session=session)
    if d.get('isError'):
        return []
    return list(walk(d.get('snapshot', d)))


def node_text(n):
    parts = []
    for k in ('name', 'text'):
        if n.get(k):
            parts.append(str(n[k]))
    for c in n.get('children', []) or []:
        if isinstance(c, dict):
            if c.get('text'):
                parts.append(str(c['text']))
        elif c:
            parts.append(str(c))
    return ' '.join(parts)


def find_node(role=None, contains=None, exact=None, nodes=None, session=None,
              index=0, href=None):
    nodes = nodes if nodes is not None else snap_nodes(session)
    found = []
    for n in nodes:
        if role and n.get('role') != role:
            continue
        if href is not None and n.get('url') != href:
            continue
        txt = node_text(n)
        nm = str(n.get('name') or n.get('text') or '')
        if exact is not None and exact.lower() not in nm.lower():
            continue
        if contains is not None and contains.lower() not in txt.lower():
            continue
        if n.get('ref'):
            found.append(n)
    return found[index] if len(found) > index else None


def fill_node(role='textbox', contains=None, text='', exact=None, index=0,
              session=None):
    nodes = snap_nodes(session)
    n = find_node(role=role, contains=contains, exact=exact, nodes=nodes,
                  session=session, index=index)
    if not n and role in ('spinbutton', 'textbox'):
        alt = 'textbox' if role == 'spinbutton' else 'spinbutton'
        n = find_node(role=alt, contains=contains, exact=exact, nodes=nodes,
                      session=session, index=index)
    if not n:
        raise RuntimeError(f'fill: no {role} containing {contains or exact!r}')
    cli('fill', n['ref'], text, session=session)
    return n


def click_node(role=None, contains=None, exact=None, index=0, session=None,
               href=None, nodes=None):
    nodes = nodes if nodes is not None else snap_nodes(session)
    n = find_node(role=role, contains=contains, exact=exact, nodes=nodes,
                  session=session, index=index, href=href)
    if not n:
        raise RuntimeError(f'click: no {role} containing {contains or exact!r}')
    cli('click', n['ref'], session=session)
    return n


def select_node(contains=None, value='', session=None):
    nodes = snap_nodes(session)
    n = find_node(role='combobox', contains=contains, nodes=nodes, session=session)
    if not n:
        raise RuntimeError(f'select: no combobox containing {contains!r}')
    cli('select', n['ref'], value, session=session)
    return n


def check_node(contains=None, exact=None, session=None, index=0):
    nodes = snap_nodes(session)
    n = find_node(role='checkbox', contains=contains, exact=exact,
                  nodes=nodes, session=session, index=index)
    if not n:
        raise RuntimeError(f'check: no checkbox containing {contains or exact!r}')
    cli('check', n['ref'], session=session)
    return n


def evaljs(js, session=None):
    d = cli('eval', js, session=session)
    if d.get('isError'):
        raise RuntimeError(f'eval error: {d}')
    res = d.get('result')
    if isinstance(res, str):
        try:
            return json.loads(res)
        except Exception:
            return res
    return res


def page_fetch(path, session=None, method='GET', body=None):
    opts = f"{{method:'{method}', credentials:'same-origin'"
    if body is not None:
        opts += ", headers:{'Content-Type':'application/json'," \
                "'X-CSRFToken':(document.querySelector('meta[name=csrf-token]')||{content:''}).content}," \
                f" body: JSON.stringify({json.dumps(body)})"
    opts += '}'
    js = f"(async () => {{ const r = await fetch({json.dumps(path)}, {opts}); " \
         "let b=null; try { b=await r.json(); } catch(e) { b=await r.text(); } " \
         "return {status:r.status, body:b}; })()"
    return evaljs(js, session=session)


def clear_lists(session=None):
    cli('console', '--clear', session=session)
    cli('requests', '--clear', session=session)


def goto(path, session=None, wait=1.8):
    clear_lists(session)
    cli('goto', BASE + path, session=session)
    time.sleep(wait)


def open_session(name, mobile=False, trace=False):
    global CURRENT_SESSION
    CURRENT_SESSION = name
    cli('close', session=name)
    d = cli('open', BASE + '/login', '--browser=chromium', session=name)
    if d.get('isError'):
        raise RuntimeError(f'open failed: {d}')
    if mobile:
        cli('resize', 390, 844, session=name)
    if trace:
        cli('tracing-start', session=name)
    return name


def parse_console(session=None):
    res = cli('console', '--all', session=session).get('result', '')
    m = re.search(r'Errors:\s*(\d+),\s*Warnings:\s*(\d+)', res)
    errors = int(m.group(1)) if m else 0
    warnings = int(m.group(2)) if m else 0
    details = [l.strip() for l in str(res).splitlines()
               if '[ERROR]' in l or '[WARNING]' in l]
    return {'errors': errors, 'warnings': warnings,
            'detail': details[:10], 'raw': str(res)[:1200]}


def parse_requests(session=None):
    res = str(cli('requests', '--all', session=session).get('result', ''))
    rows = []
    for line in res.splitlines():
        m = re.search(r'(\d+)\. \[([A-Z]+)\] (\S+) => \[(\d+)\]', line)
        if m:
            rows.append({'n': int(m.group(1)), 'method': m.group(2),
                         'url': m.group(3), 'status': int(m.group(4))})
    return rows


def shot(name, session=None, mobile=False):
    path = SCREEN / name
    d = cli('screenshot', '--filename', str(path), '--full-page',
            session=session)
    if d.get('isError'):
        problem('SCREENSHOT', f'{name}: {d}', severity='low')
    return str(path.relative_to(ROOT))


def record_page(label, route, session, *, screenshot=True, expect_errors=0,
                mobile=False, allow_http=()):
    time.sleep(1.0)
    m = evaljs("""() => ({url: location.href, title: document.title,
        sw: document.documentElement.scrollWidth,
        iw: window.innerWidth,
        text: document.body.innerText.slice(0, 12000),
        badPlaceholders: (document.body.innerText.match(/undefined|NaN|NEW_VPS_IP|CHANGE_ME/g)||[]).slice(0,10)})""",
               session=session)
    con = parse_console(session)
    reqs = parse_requests(session)
    badreq = [r for r in reqs if r['status'] >= 400 and r['status'] not in allow_http]
    img = shot(screenshot_name(label, mobile=mobile), session=session)
    ev = {'label': label, 'route': route, 'role_session': session,
          'url': m.get('url'), 'title': m.get('title'),
          'overflow': (m.get('sw', 0) > m.get('iw', 0) + 2),
          'scroll_width': m.get('sw'), 'inner_width': m.get('iw'),
          'console_errors': con['errors'], 'console_warnings': con['warnings'],
          'console_detail': con['detail'], 'bad_responses': badreq,
          'api_requests': reqs, 'screenshot': img,
          'bad_placeholders': m.get('badPlaceholders'),
          'text_excerpt': m.get('text', '')[:600]}
    EVIDENCE.append(ev)
    if m.get('sw', 0) > m.get('iw', 0) + 2:
        problem('OVERFLOW', f'{label} {route}: scrollWidth {m.get("sw")} > innerWidth {m.get("iw")}',
                route=route, label=label)
    if con['errors'] > expect_errors:
        problem('CONSOLE_ERROR', f'{label} {route}: {con["errors"]} console error(s): {con["detail"]}',
                route=route, label=label, severity='high')
    if badreq:
        problem('HTTP_ERROR', f'{label} {route}: non-2xx API requests: {badreq}',
                route=route, label=label, severity='high')
    if m.get('badPlaceholders'):
        problem('PLACEHOLDER', f'{label} {route}: visible {m["badPlaceholders"]}',
                route=route, label=label)
    print(f'  page {label:34} {route:28} overflow={ev["overflow"]} '
          f'console={con["errors"]}/{con["warnings"]} badreq={len(badreq)}', flush=True)
    return ev


def screenshot_name(label, mobile=False):
    s = re.sub(r'[^A-Za-z0-9_-]+', '-', label).strip('-')
    return f'{"mobile" if mobile else "desktop"}-{s}.png'


def login_session(session, email, password, mobile=False):
    global CURRENT_SESSION
    CURRENT_SESSION = session
    cli('console', '--clear', session=session)
    cli('requests', '--clear', session=session)
    if mobile:
        # already mobile-sized
        pass
    d = evaljs("() => location.pathname", session=session)
    if d != '/login':
        cli('goto', BASE + '/login', session=session)
        time.sleep(1.2)
    fill_node('textbox', contains='Email', text=email, session=session)
    fill_node('textbox', contains='Password', text=password, session=session)
    click_node('button', contains='Sign in', session=session)
    time.sleep(2.5)
    url = evaljs("() => location.href", session=session)
    return url


def textof(sel, session=None):
    return evaljs(f"() => (document.querySelector({json.dumps(sel)})||{{}}).innerText || ''",
                  session=session)


def wait_text(sel, expected, session=None, timeout=8):
    end = time.time() + timeout
    last = ''
    while time.time() < end:
        last = textof(sel, session=session)
        if expected in last:
            return last
        time.sleep(0.4)
    return last



def click_selector(selector, session=None, wait=1.6):
    clear_lists(session)
    d = cli('click', selector, session=session)
    if d.get('isError'):
        raise RuntimeError(f'click selector {selector} failed: {d}')
    time.sleep(wait)
    return d


def sidetrack(session, href, expected_path, selector=None):
    """Click the visible nav link, assert navigation, then reload clean for
    page evidence. Uses a CSS selector so a hidden mobile-sheet duplicate
    cannot be the clicked element."""
    clear_lists(session)
    sel = selector or f'aside a[href="{href}"]'
    d = cli('click', sel, session=session)
    if d.get('isError'):
        raise RuntimeError(f'nav click {sel} failed: {d}')
    time.sleep(1.6)
    path = evaljs("() => location.pathname", session=session)
    check(path == expected_path, 'NAV_' + expected_path.strip('/').replace('/','_').upper() or 'NAV',
          f'nav {sel} went to {path!r}, expected {expected_path!r}')
    goto(expected_path, session=session)
    return path

def stop_trace_pack(session, name):
    if not TRACE:
        return
    res = cli('tracing-stop', session=session)
    time.sleep(0.5)
    traces = ROOT / '.playwright-cli/traces'
    if traces.exists():
        tar = TRACES / f'{name}-traces.tar.gz'
        with tarfile.open(tar, 'w:gz') as tf:
            tf.add(traces, arcname='traces')
        print('  trace packed', tar.relative_to(ROOT), 'stop=', str(res.get('result'))[:120],
              flush=True)


# ---------------------------------------------------------------------------
# Suites
# ---------------------------------------------------------------------------

def suite_public():
    print('\n=== PUBLIC / AUTH ===', flush=True)
    s = 'qa_public'
    open_session(s)
    goto('/login', session=s)
    record_page('public-login', '/login', s)
    # password visibility toggle
    click_node('button', contains='Toggle password view', session=s)
    typ = evaljs("() => document.getElementById('password').type", session=s)
    click_node('button', contains='Toggle password view', session=s)
    typ2 = evaljs("() => document.getElementById('password').type", session=s)
    check(typ == 'text' and typ2 == 'password', 'LOGIN_TOGGLE',
          f'password toggle type {typ}->{typ2}')
    # invalid login
    fill_node('textbox', contains='Email', text='nobody@vizhi.test', session=s)
    fill_node('textbox', contains='Password', text='wrongpass123', session=s)
    click_node('button', contains='Sign in', session=s)
    time.sleep(1.0)
    err = textof('.auth-error', session=s)
    check('incorrect' in err.lower(), 'LOGIN_INVALID',
          f'invalid login error not shown: {err!r}')
    shot('public-login-invalid.png', session=s)
    # forgot password
    goto('/forgot-password', session=s)
    record_page('public-forgot-password', '/forgot-password', s)
    fill_node('textbox', contains='Email', text='qa-nobody@vizhi.test', session=s)
    buttons = [n for n in snap_nodes(s) if n.get('role') == 'button' and n.get('ref')]
    if buttons:
        cli('click', buttons[0]['ref'], session=s)
        time.sleep(1)
        body = evaljs("() => document.body.innerText", session=s)
        check('reset' in body.lower(), 'FORGOT_SUBMIT',
              'forgot-password submit did not show reset notice')
    else:
        problem('FORGOT_BUTTON', 'no submit button found on forgot-password')
    # legal pages
    for route, label in (('/terms', 'public-terms'), ('/privacy', 'public-privacy'),
                         ('/risk', 'public-risk')):
        goto(route, session=s)
        record_page(label, route, s)
        body = evaljs("() => document.body.innerText", session=s)
        check(len(body) > 200, 'LEGAL_CONTENT', f'{route} content too short')
    # register a disposable account
    goto('/register', session=s)
    record_page('public-register', '/register', s, screenshot=True)
    email = f'qa-new-{int(time.time())}@vizhi.test'
    fill_node('textbox', contains='Name', text='QA New', session=s)
    fill_node('textbox', contains='Email', text=email, session=s)
    fill_node('textbox', contains='Password', text='QaNewPass-2026!', session=s)
    nodes = snap_nodes(s)
    checks = [n for n in nodes if n.get('role') == 'checkbox']
    for n in checks:
        cli('check', n['ref'], session=s)
    click_node('button', contains='Create account', session=s)
    time.sleep(2.5)
    url = evaljs("() => location.href", session=s)
    check(url.endswith('/welcome'), 'REGISTER_FLOW',
          f'register did not reach /welcome: {url}')
    record_page('public-welcome', '/welcome', s)
    body = evaljs("() => document.body.innerText", session=s)
    check('Your account is ready' in body and email in body, 'REGISTER_WELCOME',
          f'welcome page missing credentials: {body[:200]}')
    # invalid reset token
    goto('/reset-password?token=bogus-token', session=s)
    body = evaljs("() => document.body.innerText", session=s)
    check('expired or has already been used' in body, 'RESET_INVALID',
          f'invalid reset token message missing: {body[:250]}')
    record_page('public-reset-invalid', '/reset-password', s, expect_errors=1, allow_http=(400,))
    cli('close', session=s)


def suite_carol_verify():
    print('\n=== CAROL VERIFY EMAIL ===', flush=True)
    s = 'qa_carol'
    open_session(s)
    login_session(s, *ACC['carol'])
    clear_lists(s)
    cli('goto', BASE + '/verify-email', session=s)
    time.sleep(1.5)
    record_page('carol-verify-email', '/verify-email', s)
    body = evaljs("() => document.body.innerText", session=s)
    check('verify' in body.lower() or 'confirm' in body.lower(),
          'VERIFY_PAGE', f'verify email page text: {body[:200]}')
    # resend link if present
    nodes = snap_nodes(s)
    btn = find_node('button', contains='Send the link again', nodes=nodes, session=s)
    if btn:
        cli('click', btn['ref'], session=s)
        time.sleep(1.5)
        record_page('carol-verify-email-resend', '/verify-email', s)
    else:
        problem('VERIFY_RESEND', 'no resend control found on /verify-email', severity='low')
    cli('close', session=s)


def suite_alice():
    print('\n=== ALICE (paper subscriber) ===', flush=True)
    s = 'qa_alice'
    open_session(s)
    login_session(s, *ACC['alice'])
    start = time.time()
    if TRACE:
        cli('tracing-start', session=s)
    goto('/', session=s)
    ev = record_page('alice-dashboard', '/', s)
    time.sleep(2.0)
    api_pap = page_fetch('/api/my_paper', session=s)['body']
    exp = {'equity_mtm': 1020.5, 'equity_realised': 1015.5, 'pnl': 15.5,
           'today_pnl': 7.5, 'unrealised': 5.0, 'closed': 3, 'wins': 2,
           'win_rate': 66.7}
    for k, v in exp.items():
        check(isinstance(api_pap, dict) and abs(float(api_pap.get(k, -999)) - v) < 0.01,
              'ALICE_API_VALUE', f'/api/my_paper {k}={api_pap.get(k)} expected {v}')
    check(len(api_pap.get('open', [])) == 2, 'ALICE_OPEN_COUNT',
          f'open count {len(api_pap.get("open", []))} expected 2')
    text = evaljs("() => document.body.innerText", session=s)
    dom_checks = {
        'EQUITY': '$1,020.50', 'TODAY': '+$7.50', 'OPEN': '+$5.00',
        'WIN': '67%', 'REALISED': 'Realised $1,015.50',
        'SIGNAL_REJECTED': 'Skipped: enough trades in this direction',
        'OPEN_POSITIONS': '2 / 3', 'FUNDING': 'Funding $0.00',
        'FEES': 'Fees $0.30', 'MARKET': 'Top 10 by 24h volume',
    }
    for k, needle in dom_checks.items():
        check(needle in text, f'ALICE_DASH_{k}', f'missing {needle!r} on dashboard')
    # explicit calculation consistency: displayed Equity (mtm) vs Since start
    summary = textof('#eqSummary', session=s)
    since_m = re.search(r'Since start\s*([+-]?\d+\.\d+)%', summary)
    shown_eq_m = re.search(r'Equity\s*\$([0-9,]+\.\d\d)', summary)
    if since_m and shown_eq_m:
        shown_eq = float(shown_eq_m.group(1).replace(',', ''))
        exp_pct = round((shown_eq / 1000.0 - 1) * 100, 2)
        got_pct = float(since_m.group(1))
        check(abs(got_pct - exp_pct) <= 0.011, 'EQUITY_RETURN_MISMATCH',
              f'dashboard chart summary shows Equity ${shown_eq:.2f} but Since start '
              f'{got_pct:+.2f}% (expected {exp_pct:+.2f}% from shown Equity)',
              expected=exp_pct, actual=got_pct)
    else:
        problem('EQUITY_RETURN_PARSE', f'could not parse equity summary: {summary!r}',
                severity='low')
    # chart canvas + range toggles
    canvas = evaljs("""() => { const c=document.getElementById('eqChart');
        const r=c?c.getBoundingClientRect():{width:0,height:0};
        return {w:r.width,h:r.height,chart: typeof Chart, text:document.getElementById('eqSummary').innerText}; }""",
                    session=s)
    check(canvas.get('w', 0) > 50 and canvas.get('h', 0) > 20 and canvas.get('chart') == 'function',
          'ALICE_CHART', f'equity chart not rendered: {canvas}')
    for rng in ('7D', '30D', 'All', '30D'):
        btn = find_node('button', exact=rng, nodes=snap_nodes(s), session=s)
        if btn:
            cli('click', btn['ref'], session=s)
            time.sleep(0.4)
            pressed = evaljs(f"() => (document.querySelector('#cardEq button[data-range=\"{ {'7D':7,'30D':30,'All':0}[rng] }\"]')||{{}}).getAttribute('aria-pressed')", session=s)
            if rng == '30D':
                check(pressed == 'true', 'RANGE_TOGGLE', f'range {rng} pressed={pressed}')
        else:
            problem('RANGE_BUTTON', f'range button {rng} missing', severity='low')
    # close-all modal cancel (must not close positions)
    try:
        click_node('button', contains='Close all', session=s)
        time.sleep(0.5)
        modal_text = evaljs("() => document.body.innerText", session=s)
        check('Close every' in modal_text or 'Close all' in modal_text,
              'CLOSE_ALL_MODAL', 'close-all confirmation modal missing')
        cancel = find_node('button', exact='Cancel', nodes=snap_nodes(s), session=s) or \
                 find_node('button', contains='Cancel', nodes=snap_nodes(s), session=s)
        if cancel:
            cli('click', cancel['ref'], session=s)
            time.sleep(0.5)
        else:
            # inspect buttons
            btns = [(n.get('name'), n.get('text'), n.get('ref')) for n in snap_nodes(s) if n.get('role') == 'button']
            problem('CLOSE_ALL_CANCEL', f'no Cancel button in close-all modal: {btns}', severity='low')
        api_after = page_fetch('/api/my_paper', session=s)['body']
        check(len(api_after.get('open', [])) == 2, 'CLOSE_ALL_CANCEL_DATA',
              f'cancel close-all changed open positions: {len(api_after.get("open", []))}')
    except Exception as e:
        problem('CLOSE_ALL_INTERACTION', f'close-all cancel flow failed: {e}')
    # reference chart expand (external TradingView; record if CDN fails)
    try:
        det = evaljs("() => { const d=document.getElementById('refDetails'); if(d) d.querySelector('summary').click(); return true; }", session=s)
        time.sleep(2.0)
        tv = evaljs("""() => { const e=document.getElementById('tvChart');
            return {children:e?e.children.length:0, text:e?e.innerText.slice(0,200):'',
                    scriptLoaded: typeof TradingView}; }""", session=s)
        EVIDENCE.append({'label': 'reference-chart-expand', 'route': '/',
                         'result': tv})
        time.sleep(1.5)
        cli('console', '--clear', session=s)
        cli('requests', '--clear', session=s)
    except Exception as e:
        problem('REFERENCE_CHART', f'reference chart expand failed: {e}', severity='low')
    # nav by clicking actual sidebar link to Reports
    try:
        sidetrack(s, '/reports', '/reports')
    except Exception as e:
        problem('NAV_REPORTS', f'nav Reports click failed: {e}')
    if '/reports' not in evaljs("() => location.pathname", session=s):
        goto('/reports', session=s)
    record_page('alice-reports', '/reports', s)
    body = evaljs("() => document.body.innerText", session=s)
    check('live (real-money) trades only' in body, 'REPORTS_PAPER_NOTE',
          'paper-only note missing on Reports')
    try:
        click_node('button', contains='Lifetime report', session=s)
        time.sleep(0.7)
        modal = evaljs("() => (document.getElementById('fullReportModal')||{}).style.display", session=s)
        check(modal == 'flex', 'REPORTS_MODAL', f'lifetime report modal display={modal}')
        cli('click', '#btnFullReportClose', session=s)
        time.sleep(0.4)
        modal2 = evaljs("() => (document.getElementById('fullReportModal')||{}).style.display", session=s)
        check(modal2 == 'none', 'REPORTS_MODAL_CLOSE', f'lifetime modal not closed: display={modal2}')
    except Exception as e:
        problem('REPORTS_MODAL', f'reports modal flow failed: {e}')
    # sidebar Settings
    try:
        sidetrack(s, '/settings', '/settings')
    except Exception as e:
        problem('NAV_SETTINGS', f'nav Settings click failed: {e}')
    if '/settings' not in evaljs("() => location.pathname", session=s):
        goto('/settings', session=s)
    record_page('alice-settings', '/settings', s)
    # save valid risk limits and restore
    try:
        fill_node('spinbutton', contains='Risk per trade', text='2.5', session=s)
        fill_node('spinbutton', contains='Max open trades', text='4', session=s)
        fill_node('spinbutton', contains='Daily loss limit', text='12', session=s)
        click_node('button', contains='Save limits', session=s)
        time.sleep(1.0)
        msg = textof('#riskMsg', session=s)
        check('saved' in msg.lower(), 'SETTINGS_RISK_MSG',
              f'risk save message: {msg!r}')
        api = page_fetch('/api/my_bot', session=s)['body']
        check(abs(float(api.get('risk_per_trade_percent', 0)) - 2.5) < 0.01 and
              int(api.get('max_open_trades', 0)) == 4 and
              abs(float(api.get('daily_loss_limit_percent', 0)) - 12) < 0.01,
              'SETTINGS_RISK_SAVE', f'risk values after save: {api}')
        # reload and confirm DOM values persisted
        goto('/settings', session=s)
        vals = evaljs("() => ({r:document.getElementById('rRisk').value,m:document.getElementById('rMax').value,d:document.getElementById('rDll').value})", session=s)
        check(vals == {'r': '2.5', 'm': '4', 'd': '12'}, 'SETTINGS_RISK_RELOAD',
              f'risk values after reload: {vals}')
        fill_node('spinbutton', contains='Risk per trade', text='2', session=s)
        fill_node('spinbutton', contains='Max open trades', text='3', session=s)
        fill_node('spinbutton', contains='Daily loss limit', text='10', session=s)
        click_node('button', contains='Save limits', session=s)
        time.sleep(0.8)
    except Exception as e:
        problem('SETTINGS_RISK_INTERACTION', f'risk form flow failed: {e}', severity='high')
    # telegram unconfigured state
    tg = evaljs("() => { const m=document.getElementById('tgMsg'), b=document.getElementById('tgBtn'); return {msg:m?m.innerText:'', hidden:m?m.className.includes('hidden'):true, btn:b?b.style.display:''}; }", session=s)
    EVIDENCE.append({'label': 'settings-telegram-state', 'route': '/settings', 'tg': tg})
    # wrong current password must fail
    try:
        fill_node('textbox', contains='Current password', text='wrong-current-1', session=s)
        fill_node('textbox', contains='New password', text='WhateverPass-2026', session=s)
        click_node('button', contains='Update password', session=s)
        time.sleep(1.0)
        pw_msg = textof('#pwMsg', session=s)
        check('not correct' in pw_msg.lower(), 'CHANGE_PW_WRONG',
              f'wrong current password message: {pw_msg!r}')
        time.sleep(1.5)
        clear_lists(s)
    except Exception as e:
        problem('CHANGE_PW_INTERACTION', f'password form failed: {e}', severity='medium')
    # Mybot via nav
    try:
        sidetrack(s, '/mybot', '/mybot')
    except Exception as e:
        problem('NAV_MYBOT', f'nav Mybot click failed: {e}')
    if '/mybot' not in evaljs("() => location.pathname", session=s):
        goto('/mybot', session=s)
    record_page('alice-mybot', '/mybot', s)
    body = evaljs("() => document.body.innerText", session=s)
    check('Bot is running — paper mode' in body, 'MYBOT_RUNNING_STATE',
          'mybot does not show running paper state')
    check('Scanned 3 pairs for supply_demand' in body or 'Scanned 3 pairs for adaptive' in body,
          'MYBOT_SCAN_CONTEXT', 'mybot runtime scan context missing')
    # mode refusal for paper-only strategy
    try:
        # click modeReal by its visible card text
        nodes = snap_nodes(s)
        real = find_node('button', contains='Trade your own account', nodes=nodes, session=s)
        if real:
            cli('click', real['ref'], session=s)
            time.sleep(0.6)
            mm = textof('#modeMsg', session=s)
            dbg = evaljs("() => ({cls:document.getElementById('modeReal').className, dis:document.getElementById('modeReal').getAttribute('aria-disabled'), note:document.getElementById('realOffNote').innerText, msg:document.getElementById('modeMsg').innerText})", session=s)
            check('runs on paper only' in mm or 'paper only' in dbg.get('note','').lower(), 'MYBOT_MODE_REFUSAL',
                  f'mode refusal message: {mm!r} dbg={dbg}')
        else:
            problem('MYBOT_MODE_CARD', 'real-money mode card not found', severity='low')
    except Exception as e:
        problem('MYBOT_MODE_INTERACTION', f'mode refusal flow failed: {e}')
    # API key empty validation
    try:
        click_node('button', contains='Connect & verify', session=s)
        time.sleep(0.6)
        am = textof('#apiMsg', session=s)
        check('both' in am.lower() or 'secret' in am.lower(), 'MYBOT_API_VALIDATION',
              f'empty API validation message: {am!r}')
    except Exception as e:
        problem('MYBOT_API_INTERACTION', f'API form validation failed: {e}')
    # exchange picker
    try:
        btn = find_node('button', contains='Gate.io', nodes=snap_nodes(s), session=s)
        if btn:
            cli('click', btn['ref'], session=s)
            time.sleep(0.8)
            am = textof('#apiMsg', session=s)
            check('selected' in am.lower(), 'MYBOT_EXCHANGE_PICK',
                  f'exchange picker message: {am!r}')
            # switch back to Binance
            btn2 = find_node('button', contains='Binance', nodes=snap_nodes(s), session=s)
            if btn2:
                cli('click', btn2['ref'], session=s)
                time.sleep(0.8)
        else:
            problem('MYBOT_EXCHANGE_BTN', 'exchange choice buttons missing', severity='low')
    except Exception as e:
        problem('MYBOT_EXCHANGE_INTERACTION', f'exchange picker failed: {e}')
    # chart canvas and timeframe select
    try:
        chart = evaljs("() => { const c=document.getElementById('tvChart'); return {children:c?c.children.length:0,w:c?c.clientWidth:0,h:c?c.clientHeight:0}; }", session=s)
        check(chart.get('children', 0) > 0 and chart.get('w', 0) > 50,
              'MYBOT_CHART', f'TV chart not rendered: {chart}')
        meta = evaljs("() => [...document.querySelectorAll('#chartPanel select')].map(s=>({id:s.id,value:s.value,opts:[...s.options].map(o=>o.value)}))", session=s)
        EVIDENCE.append({'label':'mybot-chart-selects','meta':meta})
        combos = [n for n in snap_nodes(s) if n.get('role') == 'combobox']
        tf_idx = next((i for i, c in enumerate(meta) if c.get('id') == 'chartTf'), 1)
        if len(combos) > tf_idx:
            cli('requests', '--clear', session=s)
            cli('select', combos[tf_idx]['ref'], '4h', session=s)
            time.sleep(2.0)
            reqs = parse_requests(session=s)
            check(any('tf=4h' in r['url'] and r['status'] == 200 for r in reqs),
                  'MYBOT_CHART_TF', f'4h chart request missing: {reqs[-5:]} meta={meta}')
        else:
            problem('MYBOT_CHART_SELECT', f'chart selectors missing: {len(combos)} meta={meta}', severity='low')
    except Exception as e:
        problem('MYBOT_CHART_INTERACTION', f'chart interaction failed: {e}')
    # bot stop then start
    try:
        click_node('button', contains='Stop my bot', session=s)
        time.sleep(1.2)
        rm = textof('#runMsg', session=s)
        title = textof('#runTitle', session=s)
        check('stopped' in rm.lower() or 'stopped' in title.lower(),
              'MYBOT_STOP', f'stop bot: msg={rm!r} title={title!r}')
        click_node('button', contains='Start my bot', session=s)
        time.sleep(1.2)
        rm2 = textof('#runMsg', session=s)
        title2 = textof('#runTitle', session=s)
        check('started' in rm2.lower() or 'running' in title2.lower(),
              'MYBOT_START', f'start bot: msg={rm2!r} title={title2!r}')
        api = page_fetch('/api/my_bot', session=s)['body']
        check(api.get('bot_enabled') is True, 'MYBOT_BOT_ENABLED',
              f'bot_enabled after start: {api.get("bot_enabled")}')
    except Exception as e:
        problem('MYBOT_BOT_TOGGLE', f'bot toggle failed: {e}', severity='high')
    # billing via nav
    try:
        sidetrack(s, '/billing', '/billing')
    except Exception as e:
        problem('NAV_BILLING', f'nav Billing click failed: {e}')
    if '/billing' not in evaljs("() => location.pathname", session=s):
        goto('/billing', session=s)
    record_page('alice-billing', '/billing', s)
    body = evaljs("() => document.body.innerText", session=s)
    check('QA-PAY-ID-7788' in body and '0xQATestBnbAddressOnly1234567890' in body,
          'BILLING_OPTIONS', 'billing payment destinations not displayed')
    # invalid payment ref client validation
    try:
        fill_node('textbox', contains='Transaction ID', text='abc', session=s)
        click_node('button', contains='Submit payment', session=s)
        time.sleep(0.4)
        pm = textof('#payMsg', session=s)
        val = evaljs("() => { const e=document.getElementById('payRef'); return {valid:e?e.validity.valid:null, vmsg:e?e.validationMessage:''}; }", session=s)
        EVIDENCE.append({'label':'billing-bad-ref','payMsg':pm,'validation':val})
        check('transaction' in pm.lower() or 'paste' in pm.lower() or 'id' in pm.lower() or val.get('valid') is False,
              'BILLING_BAD_REF', f'invalid payment ref feedback missing: pm={pm!r} val={val}')
        fill_node('textbox', contains='Transaction ID', text='QA-ALICE-PAY-001', session=s)
        click_node('button', contains='Submit payment', session=s)
        time.sleep(3.0)
        body2 = evaljs("() => document.body.innerText", session=s)
        EVIDENCE.append({'label': 'billing-after-submit', 'route': '/billing',
                         'text': body2})
        check('pending' in body2.lower() or 'qa-alice-pay-001' in body2.lower(),
              'BILLING_PAYMENT_SUBMIT',
              f'valid payment submission not visible as pending in history: {body2[-500:]!r}')
        record_page('alice-billing-submitted', '/billing', s)
    except Exception as e:
        problem('BILLING_PAYMENT_INTERACTION', f'payment form failed: {e}', severity='high')
    # invalid promo redeem (if present)
    try:
        promo = evaljs("() => !!document.getElementById('promoCode')", session=s)
        if promo:
            fill_node('textbox', contains='PROMO', text='BADCODE', session=s) if find_node('textbox', contains='PROMO', nodes=snap_nodes(s), session=s) else fill_node('textbox', contains='code', text='BADCODE', session=s)
            click_node('button', contains='Redeem', session=s)
            time.sleep(0.8)
            rm = textof('#redeemMsg', session=s)
            EVIDENCE.append({'label': 'billing-promo-invalid', 'route': '/billing', 'msg': rm})
            check(len(rm) > 0, 'BILLING_PROMO_MSG', 'no feedback for invalid promo code')
        else:
            EVIDENCE.append({'label': 'billing-promo-absent', 'route': '/billing'})
    except Exception as e:
        problem('BILLING_PROMO_INTERACTION', f'promo flow failed: {e}', severity='low')
    stop_trace_pack(s, 'alice-desktop')
    cli('close', session=s)


def suite_dave():
    print('\n=== DAVE (real-mode reports) ===', flush=True)
    s = 'qa_dave'
    open_session(s)
    login_session(s, *ACC['dave'])
    if TRACE:
        cli('tracing-start', session=s)
    goto('/', session=s)
    record_page('dave-dashboard', '/', s)
    daily = page_fetch('/api/daily_report', session=s)['body']
    full = page_fetch('/api/full_report', session=s)['body']
    pairs = page_fetch('/api/pair_breakdown', session=s)['body']
    check(isinstance(daily, list) and len(daily) == 3, 'DAVE_DAILY_API',
          f'daily report count {len(daily) if isinstance(daily,list) else daily}')
    if isinstance(daily, list):
        m = {d['date'][5:]: d for d in daily}
        exp = {'12-16': 6.0, '12-15': 6.0, '12-14': 3.0}
        for suffix, val in exp.items():
            found = next((d for d in daily if d['date'].endswith(suffix)), None)
            if found:
                check(abs(float(found['daily_pnl']) - val) < 0.01,
                      'DAVE_DAILY_VALUE', f'{suffix} daily_pnl {found["daily_pnl"]} expected {val}')
    check(isinstance(full, dict) and int(full.get('total_trades', 0)) == 4 and
          abs(float(full.get('total_pnl', 0)) - 15.0) < 0.01 and
          abs(float(full.get('win_rate', 0)) - 75.0) < 0.01,
          'DAVE_FULL_API', f'full report: {full}')
    check(isinstance(pairs, list) and len(pairs) == 4, 'DAVE_PAIR_API',
          f'pair breakdown count {len(pairs) if isinstance(pairs,list) else pairs}')
    rest = page_fetch('/api/resting_orders', session=s)['body']
    check(len(rest.get('orders', [])) == 1, 'DAVE_RESTING_API',
          f'resting orders: {rest}')
    text = evaljs("() => document.body.innerText", session=s)
    check('+$6.00' in text and '50%' in text, 'DAVE_DASH_VALUES',
          'today P&L/win rate not shown as seeded')
    # resting orders UI message
    check('No exchange connected' in text or 'resting' in text.lower(),
          'DAVE_RESTING_UI', 'resting orders UI missing')
    try:
        click_node('link', exact='Reports', nodes=snap_nodes(s), session=s)
        time.sleep(1.8)
    except Exception as e:
        problem('DAVE_NAV_REPORTS', f'Reports nav failed: {e}', severity='low')
    if '/reports' not in str(evaljs("() => location.pathname", session=s)):
        goto('/reports', session=s)
    record_page('dave-reports', '/reports', s)
    table = evaljs("() => ({rows: document.querySelectorAll('#dailyTableBody tr').length, text:document.getElementById('dailyTableBody').innerText})", session=s)
    check(table.get('rows') == 3, 'DAVE_REPORTS_ROWS',
          f'reports daily rows {table.get("rows")}')
    for v in ('+$6.00', '+$3.00', '50.0%'):
        check(v in table.get('text', ''), 'DAVE_REPORTS_VALUES',
              f'missing {v} in reports table: {table.get("text")}')
    charts = evaljs("""() => ['pnlChart','winRateChart','pairChart'].map(id=>{const c=document.getElementById(id); const r=c?c.getBoundingClientRect():{width:0,height:0}; return {id,w:r.width,h:r.height};})""", session=s)
    for c in charts:
        check(c['w'] > 50 and c['h'] > 20, 'DAVE_REPORT_CHART',
              f'report chart {c}')
    try:
        click_node('button', contains='Lifetime report', session=s)
        time.sleep(0.8)
        content = textof('#fullReportContent', session=s)
        check('4' in content and '+$15.00' in content and '75.0' in content,
              'DAVE_LIFETIME_MODAL', f'lifetime report content: {content[:300]}')
        record_page('dave-reports-modal', '/reports', s)
        cli('click', '#btnFullReportClose', session=s)
        time.sleep(0.4)
    except Exception as e:
        problem('DAVE_REPORTS_MODAL', f'lifetime modal failed: {e}')
    # billing + live request flow
    goto('/billing', session=s)
    record_page('dave-billing', '/billing', s)
    try:
        # choose exchange and request live
        combos = [n for n in snap_nodes(s) if n.get('role') == 'combobox']
        if combos:
            cli('select', combos[0]['ref'], 'binance', session=s)
            time.sleep(0.4)
        req = find_node('button', contains='Request Live approval', nodes=snap_nodes(s), session=s)
        if req:
            clear_lists(s)
            cli('click', '#btnRequestLive', session=s)
            time.sleep(2.0)
            lm = textof('#liveMsg', session=s)
            body2 = evaljs("() => document.body.innerText", session=s)
            EVIDENCE.append({'label': 'dave-live-request', 'msg': lm,
                             'body_tail': body2[-600:]})
            check(len(lm) > 0 or 'waiting for approval' in body2.lower(),
                  'DAVE_LIVE_REQUEST_MSG', f'live request feedback missing: lm={lm!r}')
            record_page('dave-billing-live-requested', '/billing', s)
        else:
            problem('DAVE_LIVE_REQUEST_BTN', 'Request live button missing', severity='low')
    except Exception as e:
        problem('DAVE_LIVE_REQUEST_INTERACTION', f'live request failed: {e}')
    stop_trace_pack(s, 'dave-desktop')
    cli('close', session=s)


def suite_bob_mobile():
    print('\n=== BOB (mobile) ===', flush=True)
    s = 'qa_mobile'
    open_session(s, mobile=True)
    login_session(s, *ACC['bob'])
    if TRACE:
        cli('tracing-start', session=s)
    goto('/', session=s)
    record_page('bob-dashboard', '/', s, mobile=True)
    # mobile bottom nav present
    nav = evaljs("() => ({tabs:[...document.querySelectorAll('nav[aria-label=\"Main navigation\"] a,nav[aria-label=\"Main navigation\"] button')].map(e=>e.innerText.trim()), w:innerWidth})", session=s)
    check(any('Home' in x for x in nav.get('tabs', [])) and any('More' in x for x in nav.get('tabs', [])),
          'MOBILE_NAV', f'mobile bottom nav missing: {nav}')
    # More sheet
    try:
        more = find_node('button', contains='More', nodes=snap_nodes(s), session=s)
        if more:
            cli('click', more['ref'], session=s)
            time.sleep(0.5)
            sheet = evaljs("() => { const e=document.getElementById('veMoreSheet'); return {cls:e?e.className:'', visible:e?!!e.offsetParent:false}; }", session=s)
            check(sheet.get('visible') or 'open' in sheet.get('cls', ''),
                  'MOBILE_MORE_SHEET', f'More sheet not visible: {sheet}')
            shot('mobile-bob-more-sheet.png', session=s, mobile=True)
            # click Settings link in sheet
            click_node('link', contains='Settings', nodes=snap_nodes(s), session=s)
            time.sleep(1.5)
            check('/settings' in evaljs("() => location.pathname", session=s),
                  'MOBILE_MORE_NAV', 'More sheet Settings did not navigate')
        else:
            problem('MOBILE_MORE_BTN', 'mobile More button not found')
    except Exception as e:
        problem('MOBILE_MORE_INTERACTION', f'More sheet interaction failed: {e}')
    record_page('bob-settings', '/settings', s, mobile=True)
    # bottom Bot tab
    try:
        bot = find_node('link', contains='Bot', nodes=snap_nodes(s), session=s)
        if bot:
            cli('click', bot['ref'], session=s)
            time.sleep(1.8)
            check('/mybot' in evaljs("() => location.pathname", session=s),
                  'MOBILE_BOT_NAV', 'bottom Bot tab did not navigate')
    except Exception as e:
        problem('MOBILE_BOT_NAV', f'mobile nav Bot failed: {e}')
    record_page('bob-mybot', '/mybot', s, mobile=True)
    body = evaljs("() => document.body.innerText", session=s)
    check('ADAPTIVE' in body.upper() or 'Adaptive' in body, 'BOB_ADAPTIVE_CARD',
          'adaptive strategy info missing on mobile mybot')
    # reports and billing mobile
    for route, label in (('/reports', 'bob-reports'), ('/billing', 'bob-billing')):
        goto(route, session=s)
        record_page(label, route, s, mobile=True)
    # back to dashboard and status sheet click
    goto('/', session=s)
    try:
        el = evaljs("() => !!document.querySelector('button[data-status-headline]')", session=s)
        if el:
            cli('click', 'button[data-status-headline]', session=s)
            time.sleep(0.5)
            sheet = evaljs("() => { const e=document.getElementById('veStatusSheet'); return {visible:e?!!e.offsetParent:false,cls:e?e.className:''}; }", session=s)
            check(sheet.get('visible') or 'open' in sheet.get('cls', ''),
                  'MOBILE_STATUS_SHEET', f'status sheet not visible: {sheet}')
            shot('mobile-bob-status-sheet.png', session=s, mobile=True)
            closeb = find_node('button', exact='close', nodes=snap_nodes(s), session=s)
            if closeb:
                cli('click', closeb['ref'], session=s)
                time.sleep(0.3)
        else:
            problem('MOBILE_STATUS_BTN', 'mobile status button not found', severity='low')
    except Exception as e:
        problem('MOBILE_STATUS_INTERACTION', f'status sheet failed: {e}')
    stop_trace_pack(s, 'bob-mobile')
    cli('close', session=s)


def suite_admin():
    print('\n=== ADMIN (desktop + mobile) ===', flush=True)
    s = 'qa_admin'
    open_session(s)
    login_session(s, *ACC['admin'])
    if TRACE:
        cli('tracing-start', session=s)
    goto('/monitor', session=s)
    record_page('admin-monitor', '/monitor', s)
    time.sleep(1.5)
    body = evaljs("() => document.body.innerText", session=s)
    check('engine & safety' in body.lower() or 'engine' in body.lower(), 'MONITOR_TITLE',
          'monitor page missing engine sections')
    check('qa-alice@vizhi.test' in body or 'Signal' in body, 'MONITOR_SIGNALS',
          'monitor page missing account signals')
    goto('/admin', session=s)
    record_page('admin-admin', '/admin', s)
    body = evaljs("() => document.body.innerText", session=s)
    check('Users' in body or 'Platform' in body, 'ADMIN_PAGE',
          'admin page missing stats/controls')
    # platform pause modal cancel
    try:
        click_node('button', contains='Pause platform trading', session=s)
        time.sleep(0.5)
        modal = evaljs("() => document.body.innerText", session=s)
        check('Pause platform trading?' in modal, 'ADMIN_PAUSE_MODAL',
              'pause confirmation modal missing')
        # click cancel; modal button likely 'Cancel'
        cancel = find_node('button', exact='Cancel', nodes=snap_nodes(s), session=s) or \
                 find_node('button', contains='Cancel', nodes=snap_nodes(s), session=s)
        if cancel:
            cli('click', cancel['ref'], session=s)
            time.sleep(0.5)
        else:
            problem('ADMIN_PAUSE_CANCEL', 'pause modal cancel button missing', severity='low')
    except Exception as e:
        problem('ADMIN_PAUSE_INTERACTION', f'pause modal flow failed: {e}')
    goto('/admin/accounts', session=s)
    record_page('admin-accounts', '/admin/accounts', s)
    body = evaljs("() => document.body.innerText", session=s)
    check('qa-alice@vizhi.test' in body and 'qa-carol@vizhi.test' in body,
          'ADMIN_ACCOUNTS_USERS', 'admin accounts page missing seeded users')
    # confirm payment created by Alice (first Confirm button)
    try:
        nodes = snap_nodes(s)
        confirm = find_node('button', contains='Confirm', nodes=nodes, session=s)
        if confirm:
            cli('click', confirm['ref'], session=s)
            time.sleep(2.0)
            body2 = evaljs("() => document.body.innerText", session=s)
            check('QA-ALICE-PAY-001' not in body2, 'ADMIN_CONFIRM_PAYMENT',
                  'pending payment still listed after confirm')
            record_page('admin-accounts-after-confirm', '/admin/accounts', s)
        else:
            problem('ADMIN_CONFIRM_PAYMENT', 'no Confirm payment button found')
    except Exception as e:
        problem('ADMIN_CONFIRM_INTERACTION', f'confirm payment failed: {e}')
    # approve Dave live request if present
    try:
        nodes = snap_nodes(s)
        approve = find_node('button', contains='Approve Live', nodes=nodes, session=s)
        if approve:
            cli('click', approve['ref'], session=s)
            time.sleep(2.0)
            body3 = evaljs("() => document.body.innerText", session=s)
            check('qa-dave@vizhi.test' not in body3 or 'LIVE_REQUESTED' not in body3,
                  'ADMIN_APPROVE_LIVE', 'Dave live request not cleared after approve')
            record_page('admin-accounts-after-live', '/admin/accounts', s)
        else:
            problem('ADMIN_APPROVE_LIVE', 'no Approve Live button found (live request did not reach admin?)',
                    severity='medium')
    except Exception as e:
        problem('ADMIN_APPROVE_LIVE_INTERACTION', f'approve live failed: {e}')
    # mark Carol verified via row button if findable by tree
    try:
        clear_lists(s)
        # Carol uid is 5 in the deterministic seed; click her visible Mark
        # email verified button via selector so the exact row is deterministic.
        exists = evaljs("() => !!document.querySelector('button[data-decide=\"verify\"][data-id=\"5\"]')", session=s)
        if not exists:
            # fallback: click first visible verify button by its selector
            exists = evaljs("() => !!document.querySelector('button[data-decide=\"verify\"]')", session=s)
        if exists:
            cli('click', 'button[data-decide="verify"][data-id="5"]' if evaljs("() => !!document.querySelector('button[data-decide=\"verify\"][data-id=\"5\"]')", session=s) else 'button[data-decide="verify"]', session=s)
            time.sleep(2.0)
            still = evaljs("() => !!document.querySelector('button[data-decide=\"verify\"][data-id=\"5\"]')", session=s)
            check(not still, 'ADMIN_VERIFY_EMAIL', 'Carol verify button still present after action; UI call likely failed')
            record_page('admin-accounts-after-verify', '/admin/accounts', s)
        else:
            EVIDENCE.append({'label': 'admin-accounts-verify-buttons', 'count': 0})
    except Exception as e:
        problem('ADMIN_VERIFY_EMAIL', f'verify button failed: {e}', severity='low')
    goto('/admin/terminal', session=s)
    record_page('admin-terminal', '/admin/terminal', s)
    body = evaljs("() => document.body.innerText", session=s)
    check('Terminal' in body and 'Platform trading' in body, 'ADMIN_TERMINAL',
          'terminal page content missing')
    goto('/lab', session=s)
    record_page('admin-lab', '/lab', s)
    time.sleep(1.2)
    body = evaljs("() => document.body.innerText", session=s)
    check('Strategy Lab' in body and 'Backtest results' in body, 'ADMIN_LAB',
          'lab page content missing')
    goto('/settings', session=s)
    record_page('admin-settings', '/settings', s)
    body = evaljs("() => document.body.innerText", session=s)
    check('global configuration' in body.lower(), 'ADMIN_SETTINGS',
          'admin global configuration form missing')
    try:
        fill_node('textbox', contains='Ping Binance', text='BTC/USDT', session=s) if find_node('textbox', contains='Ping Binance', nodes=snap_nodes(s), session=s) else fill_node('textbox', contains='e.g. BTC/USDT', text='BTC/USDT', session=s)
        click_node('button', exact='Check', nodes=snap_nodes(s), session=s)
        time.sleep(1.0)
        pr = textof('#priceResult', session=s)
        check('64,000' in pr or '64000' in pr or '$64000' in pr, 'ADMIN_PRICE_CHECK',
              f'price check result: {pr!r}')
        # save global settings and verify banner + config file
        fill_node('spinbutton', contains='Max Margin Usage', text='21', session=s)
        click_node('button', contains='Save Settings', session=s)
        time.sleep(1.2)
        banner = evaljs("() => { const e=document.getElementById('saveBanner'); return {cls:e?e.className:'', text:e?e.innerText:''}; }", session=s)
        check('saved' in banner.get('text', '').lower() or 've-alert-success' in banner.get('cls', ''),
              'ADMIN_SAVE_SETTINGS', f'save banner: {banner}')
        cfg = Path('/tmp/vizhi-v19-qa/config.yaml').read_text()
        check('max_margin_usage_percent: 21' in cfg, 'ADMIN_SAVE_CONFIG',
              'config.yaml did not persist max_margin_usage_percent: 21')
        fill_node('spinbutton', contains='Max Margin Usage', text='20', session=s)
        click_node('button', contains='Save Settings', session=s)
        time.sleep(1.0)
    except Exception as e:
        problem('ADMIN_SETTINGS_INTERACTION', f'admin settings flow failed: {e}', severity='medium')
    # admin mobile passes
    cli('resize', 390, 844, session=s)
    for route, label in (('/monitor', 'admin-monitor'), ('/admin', 'admin-admin'),
                         ('/admin/accounts', 'admin-accounts'),
                         ('/admin/terminal', 'admin-terminal'),
                         ('/lab', 'admin-lab'), ('/settings', 'admin-settings')):
        goto(route, session=s)
        record_page(label, route, s, mobile=True)
    stop_trace_pack(s, 'admin')
    cli('close', session=s)


def main():
    global BASE, OUT, SCREEN, TRACES, SNAPS, TRACE
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default=BASE)
    ap.add_argument('--out', default=str(OUT))
    ap.add_argument('--trace', action='store_true', default=False)
    args = ap.parse_args()
    BASE = args.base.rstrip('/')
    OUT = Path(args.out)
    if not OUT.is_absolute():
        OUT = ROOT / OUT
    SCREEN, TRACES, SNAPS = OUT / 'screenshots', OUT / 'traces', OUT / 'snapshots'
    for d in (SCREEN, TRACES, SNAPS):
        d.mkdir(parents=True, exist_ok=True)
    TRACE = bool(args.trace)
    if TRACE:
        os.environ['QA_TRACE'] = '1'
    started = datetime.now(timezone.utc).isoformat()
    print('QA start', BASE, started, flush=True)
    # ensure clean CLI traces dir is not deleted but new sessions pack it
    global CURRENT_SESSION
    try:
        suite_public()
        suite_carol_verify()
        suite_alice()
        suite_dave()
        suite_bob_mobile()
        suite_admin()
    except Exception as e:
        problem('RUNNER_ABORT', f'unhandled QA runner error: {type(e).__name__}: {e}',
                severity='high')
        import traceback
        traceback.print_exc()
    finally:
        try:
            cli('close-all')
        except Exception:
            pass
    summary = {
        'tool': 'tools/v19_playwright_qa.py',
        'started_utc': started,
        'finished_utc': datetime.now(timezone.utc).isoformat(),
        'base_url': BASE,
        'cli': 'playwright-cli 0.1.26 (official Microsoft @playwright/cli, browser chromium)',
        'pages': EVIDENCE,
        'problems': PROBLEMS,
        'counts': {
            'pages_recorded': len(EVIDENCE),
            'problems': len(PROBLEMS),
            'defects': sum(1 for p in PROBLEMS if p['severity'] in ('defect','high','medium')),
        },
    }
    (OUT / 'qa_evidence.json').write_text(json.dumps(summary, indent=2, default=str) + '\n')
    print(json.dumps(summary['counts'], indent=2), flush=True)
    for p in PROBLEMS:
        print(' *', p['severity'], p['code'], p['detail'][:300], flush=True)
    return 1 if PROBLEMS else 0


if __name__ == '__main__':
    raise SystemExit(main())
