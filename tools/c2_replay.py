#!/usr/bin/env python3
"""C2 (frozen EMA20 trend-pullback) replay, 30/90/365 days.

C2 is not part of `core/`: the rule that the live paper book executes lives in
the separate research repository (`edge-research-v4`,
`tools/research_v4/regime_framework.py`). A replay must use *that* code, not a
copy, or it would not be evidence about C2. This tool therefore imports the
frozen simulator from `C2_RESEARCH_REPO` and records that repository's commit
in the output, so the numbers can be reproduced.

Costs are the simulator's own: commission + spread + impact
(`execution_costs`) and settled Binance funding (`funding_cost_r`). Entry is
the next 4 h open after a closed bar; exits use stop/target/time with the
stop checked first.

Run:
    C2_RESEARCH_REPO=/home/ubuntu/edge-research-v4 \
    .venv/bin/python tools/c2_replay.py --json .../c2.json
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from mc_robustness import optimal_block_length, simulate  # noqa: E402
from strategy_replay import metrics                          # noqa: E402

DEFAULT_REPO = '/home/ubuntu/edge-research-v4'


def _git(repo, *args):
    try:
        return subprocess.run(['git', '-C', repo, *args], capture_output=True,
                              text=True, timeout=20).stdout.strip()
    except Exception:                                  # noqa: BLE001
        return None


def _mc(r_values, runs):
    r = np.asarray([float(x) for x in r_values], dtype=float)
    if r.size < 10:
        return {'n': int(r.size), 'skipped': 'fewer than 10 trades'}
    block = optimal_block_length(r)
    res = simulate(r, runs=runs, block=block['stationary'],
                   scheme='stationary', risk_frac=0.01, dd_limit=0.15)
    return {'n': int(r.size), 'optimal_block': block,
            'risk_frac': 0.01, 'dd_limit': 0.15, **res.as_dict()}


def _pool(rows):
    if not rows:
        return None
    # C2 trades carry entry/exit timestamps but not a bar count; derive it so
    # the shared metrics() contract (and the report's holding time) holds.
    for row in rows:
        if 'bars' not in row:
            try:
                row['bars'] = int(
                    (datetime.fromisoformat(str(row['exit_available_dt']))
                     - datetime.fromisoformat(str(row['entry_dt'])))
                    .total_seconds() // (4 * 3600))
            except (KeyError, TypeError, ValueError):
                row['bars'] = 0
    m = metrics(rows)
    m['cost_mean_r'] = float(np.mean([r.get('cost_r') or 0 for r in rows]))
    m['funding_mean_r'] = float(np.mean([r.get('funding_r') or 0 for r in rows]))
    m['gross_exp'] = float(np.mean([r.get('r_gross') or 0 for r in rows]))
    return m


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--repo', default=os.environ.get('C2_RESEARCH_REPO',
                                                     DEFAULT_REPO))
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--runs', type=int, default=2000)
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    if not Path(args.repo, 'tools/research_v4/regime_framework.py').is_file():
        print(f'C2 research repo not found at {args.repo}', file=sys.stderr)
        return 3
    sys.path.insert(0, args.repo)
    sys.path.insert(0, str(Path(args.repo, 'tools')))

    from tools.research_v4.regime_framework import simulate_pair  # noqa: E402
    from tools.strategy_replay import DEFAULT_PAIRS               # noqa: E402

    pairs = DEFAULT_PAIRS[:args.pairs]
    now = datetime.now(timezone.utc)
    edges = {'30d': now - timedelta(days=30),
             '90d': now - timedelta(days=90),
             '365d': now - timedelta(days=365)}
    out = {'generated_utc': now.isoformat(), 'tool': 'tools/c2_replay.py',
           'rule': 'C2 trend_pullback frozen (EMA20 pullback, 1.5 ATR stop, '
                   '3R target, 30 bars)',
           'research_repo': args.repo,
           'research_repo_commit': _git(args.repo, 'rev-parse', 'HEAD'),
           'research_repo_dirty': bool(_git(args.repo, 'status', '--porcelain')),
           'pairs': pairs, 'windows': {}, 'pair_errors': {},
           'trades': []}
    all_rows = []
    for pair in pairs:
        try:
            rows = simulate_pair(pair, 'trend_pullback')
        except Exception as exc:                        # noqa: BLE001
            out['pair_errors'][pair] = f'{type(exc).__name__}: {str(exc)[:160]}'
            print(f'{pair}: replay failed {type(exc).__name__}', flush=True)
            continue
        for row in rows:
            row['pair'] = pair
        all_rows.extend(rows)
        print(f'{pair}: {len(rows)} trades', flush=True)
    all_rows.sort(key=lambda r: (str(r.get('entry_dt')), str(r.get('pair'))))
    out['trades'] = all_rows
    for name, edge in edges.items():
        subset = [r for r in all_rows
                  if datetime.fromisoformat(str(r['entry_dt'])) >= edge]
        out['windows'][name] = {
            'start_utc': edge.isoformat(),
            'metrics': _pool(subset),
            'monte_carlo': _mc([r['r'] for r in subset], args.runs)}
    out['all_time'] = {'metrics': _pool(all_rows),
                       'monte_carlo': _mc([r['r'] for r in all_rows],
                                          args.runs)}
    # Out-of-sample block: the last 90 days of the 365-day window.
    in_sample = [r for r in all_rows
                 if datetime.fromisoformat(str(r['entry_dt'])) < edges['90d']]
    oos = [r for r in all_rows
           if datetime.fromisoformat(str(r['entry_dt'])) >= edges['90d']]
    out['oos_365_vs_last90'] = {'in_sample': _pool(in_sample),
                                'out_of_sample': _pool(oos)}
    path = Path(args.json)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, default=str) + '\n')
    for name, item in out['windows'].items():
        m = item['metrics'] or {}
        print(f"{name:5} n={m.get('n', 0):4d} win={m.get('win', 0):5.1f}% "
              f"exp={m.get('exp', 0):+.3f}R pf={m.get('pf', 0):5.2f}")
    print('written', path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
