#!/usr/bin/env python3
"""Collect the daily paper performance report for seven days."""
import argparse, os, subprocess, sys, time
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--days', type=float, default=7)
    ap.add_argument('--interval', type=int, default=6 * 3600)
    ap.add_argument('--db', default=os.environ.get('STAGING_DB'))
    ap.add_argument('--outdir', default=os.path.join(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))),
        'research/external_tech/evidence/reports7d'))
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    end = time.time() + args.days * 86400
    tool = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), 'tools/daily_paper_report.py')
    while True:
        r = subprocess.run([sys.executable, tool, '--staging-db', args.db,
                            '--outdir', args.outdir],
                           capture_output=True, text=True)
        with open(os.path.join(args.outdir, 'collector.log'), 'a') as fh:
            fh.write(f"{datetime.now(timezone.utc).isoformat()} rc={r.returncode}\n")
            if r.returncode:
                fh.write((r.stdout + r.stderr)[-1000:] + '\n')
        if time.time() >= end:
            return 0 if r.returncode == 0 else 1
        time.sleep(args.interval)

if __name__ == '__main__':
    sys.exit(main())
