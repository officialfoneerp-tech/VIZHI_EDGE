"""Analysis of V4 trade records: windows, regimes, concentration, quality, gates.

Every number the deliverables quote comes from here, computed from the stored
per-trade records. Nothing is re-simulated, so a table can always be traced to
the JSON that produced it.
"""
from __future__ import annotations

import math
import os
import random
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4.windows import WINDOWS, window_of  # noqa: E402


def _ts(value):
    t = pd.Timestamp(value)
    return t.tz_localize('UTC') if t.tzinfo is None else t.tz_convert('UTC')


def metrics(trades):
    if not trades:
        return None
    r = pd.Series([float(t['r']) for t in trades])
    eq = r.cumsum()
    dd = float((eq - eq.cummax()).min())
    neg = abs(float(r[r < 0].sum()))
    pos = float(r[r > 0].sum())
    return {'n': int(len(r)), 'win_pct': round(float((r > 0).mean() * 100), 2),
            'expectancy_r': round(float(r.mean()), 4),
            'total_r': round(float(r.sum()), 3),
            'pf': round(pos / neg, 4) if neg else None,
            'maxdd_r': round(dd, 3),
            'avg_bars': round(float(pd.Series([t['bars'] for t in trades]).mean()), 2)
            if all('bars' in t for t in trades) else None}


def in_window(trades, name):
    a, b = WINDOWS[name]
    lo, hi = pd.Timestamp(a), pd.Timestamp(b)
    return [t for t in trades if lo <= _ts(t['entry_dt']) < hi]


def between(trades, start, end):
    lo, hi = pd.Timestamp(start), pd.Timestamp(end)
    return [t for t in trades if lo <= _ts(t['entry_dt']) < hi]


def funded(trades):
    return [t for t in trades if t.get('funding_complete', True)]


def halves(trades):
    ordered = sorted(trades, key=lambda t: _ts(t['entry_dt']))
    mid = len(ordered) // 2
    return ordered[:mid], ordered[mid:]


def by_pair(trades):
    out = {}
    for t in trades:
        out.setdefault(t['pair'], []).append(t)
    return {p: metrics(v) for p, v in sorted(out.items())}


def concentration(trades):
    """Total R, and total R with the two best pairs removed. A strategy whose
    edge lives in two instruments is not a portfolio edge."""
    per = {}
    for t in trades:
        per[t['pair']] = per.get(t['pair'], 0.0) + float(t['r'])
    ranked = sorted(per.items(), key=lambda kv: kv[1])
    drop = [p for p, _ in ranked[-2:]] if len(ranked) > 2 else []
    rest = [t for t in trades if t['pair'] not in drop]
    return {'total_r': round(sum(per.values()), 3),
            'best_two': {p: round(v, 3) for p, v in ranked[-2:]},
            'total_r_without_top2': round(sum(float(t['r']) for t in rest), 3),
            'n_without_top2': len(rest),
            'pairs_positive': sum(1 for v in per.values() if v > 0),
            'pairs_total': len(per),
            'per_pair': {p: round(v, 3) for p, v in sorted(per.items())}}


def regime_table(trades, btc_daily=None):
    """Group by the causal regime label the replay recorded, and by month."""
    out = {'by_regime': {}, 'by_month': {}}
    for t in trades:
        reg = t.get('regime') or 'flat'
        out['by_regime'].setdefault(reg, []).append(t)
    out['by_regime'] = {k: metrics(v) for k, v in out['by_regime'].items()}
    for t in trades:
        key = str(_ts(t['entry_dt']).to_period('M'))
        out['by_month'].setdefault(key, []).append(t)
    out['by_month'] = {k: {'n': len(v),
                           'total_r': round(sum(float(x['r']) for x in v), 2)}
                       for k, v in sorted(out['by_month'].items())}
    return out


def bootstrap_ci(trades, n=2000, seed=7):
    """Percentile bootstrap of mean R per trade. Deterministic seed."""
    if not trades:
        return None
    r = [float(t['r']) for t in trades]
    rng = random.Random(seed)
    means = []
    for _ in range(n):
        means.append(sum(rng.choice(r) for _ in r) / len(r))
    means.sort()
    return {'mean': round(sum(r) / len(r), 4),
            'ci95_low': round(means[int(0.025 * n)], 4),
            'ci95_high': round(means[int(0.975 * n)], 4),
            'p_positive': round(sum(1 for m in means if m > 0) / n, 3)}


def quality(trades):
    """Entry and exit quality telemetry, only over trades that carry it."""
    rows = [t for t in trades if 'mfe_r' in t]
    if not rows:
        return None
    mfe = pd.Series([float(t['mfe_r']) for t in rows])
    mae = pd.Series([float(t['mae_r']) for t in rows])
    cap = [float(t['captured_frac']) for t in rows if t.get('captured_frac') is not None]
    by_reason = {}
    for t in rows:
        by_reason.setdefault(t.get('reason'), []).append(float(t['r']))
    return {
        'n': len(rows),
        'mfe_mean_r': round(float(mfe.mean()), 3),
        'mae_mean_r': round(float(mae.mean()), 3),
        'hit_1r_pct': round(float(sum(1 for t in rows if t.get('hit_1r')) / len(rows) * 100), 2),
        'mean_captured_frac': round(float(sum(cap) / len(cap)), 3) if cap else None,
        'by_reason': {k: {'n': len(v), 'total_r': round(sum(v), 2)}
                      for k, v in sorted(by_reason.items(), key=lambda kv: -len(kv[1]))},
        'cost_r_mean': round(float(pd.Series([float(t.get('cost_r', 0)) for t in rows]).mean()), 4),
        'funding_r_mean': round(float(pd.Series([float(t.get('funding_r', 0)) for t in rows]).mean()), 4),
        'gross_exp_r': round(float(pd.Series([float(t.get('r_gross', t['r'])) for t in rows]).mean()), 4),
    }


def gate_report(validation_trades, stress_trades=None, holdout_trades=None,
                gate_trades=None, portfolio=None, min_n=30):
    """Evaluate the frozen gates. Returns per-gate status, never a single score.

    A gate whose input was not supplied is `None` (NOT EVALUATED) rather than
    False: conflating "failed" with "not measured" was an inconsistency in the
    first V4 report and is fixed here. `verdict` is PASS only when every gate
    was evaluated and passed; otherwise FAIL, or INSUFFICIENT_EVIDENCE when the
    sample is too small to judge at all.
    """
    v = validation_trades or []
    m = metrics(v) or {}
    h1, h2 = halves(v)
    mh1, mh2 = metrics(h1) or {}, metrics(h2) or {}
    conc = concentration(v) if v else {}

    def _stress_pf(trades):
        if not trades:
            return None
        mm = metrics(trades) or {}
        return mm.get('pf')

    stress_pf = _stress_pf(stress_trades) if stress_trades is not None else None
    holdout_m = metrics(holdout_trades) if holdout_trades is not None else None
    gate_m = metrics(gate_trades) if gate_trades is not None else None
    portfolio_dd = None
    if portfolio and portfolio.get('max_drawdown_pct') is not None:
        portfolio_dd = float(portfolio['max_drawdown_pct'])

    gates = {
        'expectancy_positive': (m.get('expectancy_r') or 0) > 0,
        'pf_ge_1_5': (m.get('pf') or 0) >= 1.5,
        'maxdd_le_10pct': None if portfolio_dd is None else portfolio_dd <= 10.0,
        'both_halves_positive': (mh1.get('total_r') or 0) > 0 and (mh2.get('total_r') or 0) > 0,
        'survives_2x_cost': None if stress_pf is None else stress_pf >= 1.5,
        'not_top2_dependent': (conc.get('total_r_without_top2') or 0) > 0,
        'n_ge_min': (m.get('n') or 0) >= min_n,
        'holdout_same_sign': None if holdout_m is None else (holdout_m.get('total_r') or 0) > 0,
        'gate_venue_same_sign': None if gate_m is None else (gate_m.get('total_r') or 0) > 0,
    }
    failed = [k for k, ok in gates.items() if ok is False]
    not_evaluated = [k for k, ok in gates.items() if ok is None]
    counts = {'passed': sum(1 for ok in gates.values() if ok is True),
              'failed': len(failed), 'not_evaluated': len(not_evaluated)}
    if (m.get('n') or 0) < min_n:
        verdict = 'INSUFFICIENT_EVIDENCE'
    elif failed:
        verdict = 'FAIL'
    elif not_evaluated:
        verdict = 'PASS_PARTIAL'
    else:
        verdict = 'PASS'
    return {'verdict': verdict, 'failed': failed, 'not_evaluated': not_evaluated,
            'counts': counts, 'gates': gates, 'stress_pf_2x': stress_pf,
            'validation': m, 'halves': {'first': mh1, 'second': mh2},
            'concentration': conc,
            'portfolio': portfolio,
            'bootstrap': bootstrap_ci(v) if v else None}
