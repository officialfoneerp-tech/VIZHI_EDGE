#!/usr/bin/env python3
"""Lightweight 24h staging stability monitor with evidence + local alerts.

Every interval it records service state, heartbeat age, per-customer status
freshness, funding coverage/ledger integrity, process CPU/RSS, disk and any new
critical log lines. Evidence is append-only JSONL; alerts go to ALERTS.log.
It never trades, never restarts anything and never sends data off-host.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import staging_verify as sv  # noqa: E402

LOG = '/home/ubuntu/edge-staging/logs/bot.log'


def process_stats(name):
    p = subprocess.run(['systemctl', 'show', '-p', 'MainPID', name],
                       capture_output=True, text=True)
    pid = int((p.stdout.strip().split('=')[-1] or 0) or 0)
    out = {'pid': pid}
    if not pid:
        return out
    try:
        status = open(f'/proc/{pid}/status').read()
        out['rss_mb'] = round(int(re.search(r'VmRSS:\s+(\d+)', status).group(1))
                              / 1024, 1)
    except (OSError, AttributeError):
        pass
    total = 0.0
    try:
        for line in open(f'/proc/{pid}/stat'):
            pass
    except OSError:
        pass
    return out


def disk_usage():
    u = shutil.disk_usage('/home/ubuntu')
    return {'total_gb': round(u.total / 1e9, 1),
            'used_gb': round(u.used / 1e9, 1),
            'free_gb': round(u.free / 1e9, 1),
            'used_pct': round(100 * u.used / u.total, 1)}


def log_errors(since_text):
    try:
        text = open(LOG, encoding='utf-8', errors='replace').read()
    except OSError:
        return {'errors': 0, 'tracebacks': 0, 'bad_symbol': 0}
    tail = text[text.find(since_text):] if since_text and since_text in text \
        else text[-100000:]
    return {'errors': len(re.findall(r'\[ERROR\]', tail)),
            'tracebacks': tail.count('Traceback (most recent call last)'),
            'bad_symbol': len(re.findall(r'BadSymbol', tail))}


def sample(db, dashboard, since_text):
    v = sv.verify(db, dashboard=dashboard, since=since_text,
                  require_log_evidence=True)
    return {'ts': datetime.now(timezone.utc).isoformat(),
            'ok': v['ok'], 'critical': v['critical'],
            'heartbeat_age_s': v['checks']['heartbeat']['age_s'],
            'services': v['checks']['services'],
            'writers': len(v['checks']['writers']),
            'paper_only': v['checks']['paper_only']['ok'],
            'status_docs': v['checks']['customer_heartbeat'],
            'evaluations': v['checks']['strategy_evaluations'],
            'funding': v['checks']['funding_ledger'],
            'coverage': v['checks']['funding_coverage']['ok'],
            'dashboard': v['checks'].get('dashboard', {}).get('ok'),
            'resources': {n: process_stats(n) for n in
                          ('vizhi-staging-engine', 'vizhi-staging-web',
                           'vizhi-c2-paper')},
            'disk': disk_usage()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--staging-db', default=os.environ.get('STAGING_DB'))
    ap.add_argument('--dashboard',
                    default=sv.env_file().get('PUBLIC_URL')
                    or 'http://127.0.0.1:8500')
    ap.add_argument('--interval', type=int, default=900)
    ap.add_argument('--hours', type=float, default=24)
    ap.add_argument('--outdir', default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        'research/external_tech/evidence/stability'))
    ap.add_argument('--once', action='store_true')
    args = ap.parse_args()
    if not args.staging_db:
        ap.error('set STAGING_DB or --staging-db')
    os.makedirs(args.outdir, exist_ok=True)
    jsonl = os.path.join(args.outdir, 'monitor.jsonl')
    alerts = os.path.join(args.outdir, 'ALERTS.log')
    end = time.time() + args.hours * 3600
    since = (datetime.now(timezone.utc) - __import__('datetime').timedelta(
        seconds=args.interval)).strftime('%Y-%m-%d %H:%M:%S')
    n = 0
    while True:
        n += 1
        try:
            s = sample(args.staging_db, args.dashboard, since)
        except Exception as e:
            s = {'ts': datetime.now(timezone.utc).isoformat(), 'ok': False,
                 'error': f'{type(e).__name__}: {e}'}
        with open(jsonl, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(s) + '\n')
        if not s.get('ok'):
            line = (f"{s['ts']} ALERT critical={s.get('critical')} "
                    f"error={s.get('error')} heartbeat="
                    f"{s.get('heartbeat_age_s')}\n")
            with open(alerts, 'a', encoding='utf-8') as fh:
                fh.write(line)
            print(line.strip(), file=sys.stderr)
        print(f"[{n}] ok={s.get('ok')} hb={s.get('heartbeat_age_s')} "
              f"disk={s.get('disk', {}).get('used_pct')}%")
        # S24-4: each sample judges only its own interval, so historical
        # errors cannot mask a new one (or make a fixed one fail forever).
        try:
            nxt = datetime.fromisoformat(s['ts']) + __import__('datetime').timedelta(seconds=1)
            since = nxt.strftime('%Y-%m-%d %H:%M:%S')
        except Exception:
            since = (datetime.now(timezone.utc) - __import__('datetime').timedelta(
        seconds=args.interval)).strftime('%Y-%m-%d %H:%M:%S')
        if args.once or time.time() >= end:
            return 0 if s.get('ok') else 1
        time.sleep(args.interval)


if __name__ == '__main__':
    sys.exit(main())
