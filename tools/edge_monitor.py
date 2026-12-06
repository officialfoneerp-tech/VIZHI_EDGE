"""Sequential edge-decay monitor (SPRT / CUSUM) for paper-forward streams.

The shipped degradation rule (`core.market_intelligence.strategy_performance`)
is a point estimate over the whole sample: it says DEGRADED once realised
expectancy is non-positive or below half the baseline. On a 300-trade stream
that can take hundreds of trades to fire, and it has no false-alarm control.

This tool applies the classical sequential tests instead:

* **Wald SPRT** on the per-trade R (normal, baseline mean/sd fitted on the
  training prefix): H0 edge intact vs H1 edge gone (mu = 0), with explicit
  type-I (alpha) and type-II (beta) errors.
* **Page CUSUM** for a downward mean shift, threshold calibrated by simulation
  to a target average run length under H0 (trades before a false alarm).
* A **Bernoulli SPRT** on win/loss as a distribution-free cross-check.

Both are calibrated on the first `--split` fraction of the stream and then run
strictly forward on the rest, so the reported alerts are out-of-sample within
the book. The tool is read-only: it changes no strategy and places no order.

    .venv/bin/python tools/edge_monitor.py --family adaptive
    .venv/bin/python tools/edge_monitor.py --trades <file> --strategy h8
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from portfolio_bootstrap import FAMILIES, load_family  # noqa: E402


# --------------------------------------------------------------------------
# models
# --------------------------------------------------------------------------

def fit_baseline(r: np.ndarray) -> dict:
    r = np.asarray(r, float)
    r = r[np.isfinite(r)]
    if r.size < 10:
        raise ValueError('need at least 10 baseline trades')
    sd = float(r.std(ddof=1))
    return {'n': int(r.size), 'mu': float(r.mean()),
            'sigma': max(sd, 1e-9), 'win_rate': float((r > 0).mean()),
            'pf': _pf(r)}


def _pf(r):
    w = float(r[r > 0].sum())
    l = float(-r[r < 0].sum())
    return w / l if l > 0 else float('inf')


def sprt_normal(r, mu0, mu1, sigma, alpha=0.05, beta=0.10):
    """Wald SPRT for a normal mean shift mu0 -> mu1 (per-trade R).

    LLR increment for H1 vs H0 on N(mu, sigma^2):
        (mu1-mu0)/sigma^2 * (r - (mu1+mu0)/2)
    H1 is 'edge decayed' (mu1 < mu0), so a rising LLR is bad news.
    """
    A = math.log((1 - beta) / alpha)          # accept H1
    B = math.log(beta / (1 - alpha))          # accept H0
    llr = 0.0
    path = []
    alerts = []
    for i, x in enumerate(r):
        llr += (mu1 - mu0) / sigma ** 2 * (x - (mu1 + mu0) / 2.0)
        path.append(llr)
        if llr >= A:
            alerts.append({'i': i, 'llr': llr, 'decision': 'DECAY'})
            break
        if llr <= B:
            alerts.append({'i': i, 'llr': llr, 'decision': 'INTACT'})
            break
    return {'alerts': alerts, 'llr': path, 'A': A, 'B': B}


def sprt_bernoulli(r, p0, p1, alpha=0.05, beta=0.10):
    """Distribution-free win/loss SPRT (H1: win rate dropped to p1)."""
    A = math.log((1 - beta) / alpha)
    B = math.log(beta / (1 - alpha))
    llr = 0.0
    alerts = []
    for i, x in enumerate(r):
        if x > 0:
            llr += math.log(p1 / p0)
        else:
            llr += math.log((1 - p1) / (1 - p0))
        if llr >= A:
            alerts.append({'i': i, 'llr': llr, 'decision': 'DECAY'})
            break
        if llr <= B:
            alerts.append({'i': i, 'llr': llr, 'decision': 'INTACT'})
            break
    return {'alerts': alerts}


def _phi(z):
    """Standard normal CDF (Abramowitz-Stegun 7.1.26, |error| < 1.5e-7)."""
    z = float(z)
    t = 1.0 / (1.0 + 0.3275911 * abs(z) / math.sqrt(2.0))
    poly = t * (0.254829592 + t * (-0.284496736 + t * (
        1.421413741 + t * (-1.453152027 + t * 1.061405429))))
    erfc = poly * math.exp(-z * z / 2.0)
    cdf = 1.0 - 0.5 * erfc
    return cdf if z >= 0 else 1.0 - cdf


def bayes_monitor(r, mu0, sigma, mu1, prior_sd=None, threshold=0.95):
    """Sequential P(mu <= mu1 | data) under a normal-normal posterior.

    Prior mu ~ N(mu0, prior_sd^2) (default prior_sd = sigma, one R of
    uncertainty around the frozen baseline), known sigma. This is a
    probability statement an operator can read directly, and it has better
    power than the SPRT when the target shift is a full decay to mu1 (the
    SPRT is tuned for a specific alternative and is deliberately slow).
    Alert when the posterior probability of decay reaches `threshold`.
    """
    prior_sd = float(prior_sd or sigma)
    prec0 = 1.0 / prior_sd ** 2
    prec = 1.0 / sigma ** 2
    s = 0.0
    path = []
    alerts = []
    for i, x in enumerate(r):
        s += x
        n = i + 1
        post_prec = prec0 + n * prec
        post_mean = (mu0 * prec0 + s * prec) / post_prec
        p = _phi((mu1 - post_mean) * math.sqrt(post_prec))
        path.append(p)
        if p >= threshold:
            alerts.append({'i': i, 'p_decay': p, 'decision': 'DECAY'})
            break
    return {'alerts': alerts, 'p_decay': path, 'prior_sd': prior_sd,
            'threshold': threshold}


def calibrate_bayes(mu0, sigma, mu1, target_arl=1000, reps=600, n=2000,
                    seed=17):
    """Smallest posterior threshold whose median H0 run length reaches ARL."""
    rng = np.random.default_rng(seed)
    best = None
    for th in (0.90, 0.95, 0.975, 0.99, 0.995, 0.999):
        runs = []
        for _ in range(reps):
            x = rng.normal(mu0, sigma, n)
            a = bayes_monitor(x, mu0, sigma, mu1, threshold=th)['alerts']
            runs.append(a[0]['i'] + 1 if a else n + 1)
        med = float(np.median(runs))
        best = {'threshold': th, 'median_run_length_h0': med, 'reps': reps,
                'n': n}
        if med >= target_arl:
            return best
    return {**best, 'note': 'grid exhausted'}


def calibrate_cusum_fa(mu0, sigma, mu1, target_fa=0.05, n=600, reps=800,
                       seed=19):
    """Smallest h whose simulated H0 false-alarm rate within n is <= target."""
    rng = np.random.default_rng(seed)
    best = None
    for h in (10, 15, 20, 25, 30, 40, 50, 60, 80, 100, 130):
        fired = 0
        for _ in range(reps):
            x = rng.normal(mu0, sigma, n)
            a = cusum(x, mu0, mu1, h)['alerts']
            fired += bool(a)
        best = {'h': h, 'false_alarm_rate_n': fired / reps, 'n': n,
                'reps': reps, 'target_fa': target_fa}
        if fired / reps <= target_fa:
            return best
    return {**best, 'note': 'grid exhausted'}


def calibrate_bayes_fa(mu0, sigma, mu1, target_fa=0.05, n=600, reps=800,
                       seed=23):
    """Largest posterior threshold with simulated H0 FA within n <= target."""
    rng = np.random.default_rng(seed)
    best = None
    for th in (0.99, 0.995, 0.999, 0.9995, 0.9999):
        fired = 0
        for _ in range(reps):
            x = rng.normal(mu0, sigma, n)
            a = bayes_monitor(x, mu0, sigma, mu1, threshold=th)['alerts']
            fired += bool(a)
        best = {'threshold': th, 'false_alarm_rate_n': fired / reps, 'n': n,
                'reps': reps, 'target_fa': target_fa}
        if fired / reps <= target_fa:
            return best
    return {**best, 'note': 'grid exhausted'}


def cusum(r, mu0, mu1, h):
    """Page CUSUM for a downward shift from mu0 towards mu1."""
    k = (mu0 + mu1) / 2.0
    s = 0.0
    alerts = []
    for i, x in enumerate(r):
        s = max(0.0, s + (k - x))
        if s >= h:
            alerts.append({'i': i, 's': s, 'decision': 'DECAY'})
            s = 0.0
            break
    return {'alerts': alerts, 'h': h, 'k': k}


def calibrate_cusum(mu0, sigma, mu1, target_arl=1000, reps=800, n=2000,
                    seed=7):
    """Smallest h whose MEDIAN in-control run length reaches `target_arl`.

    The median (not the mean) is the estimated ARL because a heavy right tail
    makes the sample mean unstable at these reps; the field is named
    `median_run_length_h0` for exactly that reason.
    """
    rng = np.random.default_rng(seed)
    best = None
    for h in (5, 8, 10, 12, 15, 20, 25, 30, 40, 60):
        runs = []
        for _ in range(reps):
            x = rng.normal(mu0, sigma, n)
            a = cusum(x, mu0, mu1, h)['alerts']
            runs.append(a[0]['i'] + 1 if a else n + 1)
        med = float(np.median(runs))
        best = {'h': h, 'median_run_length_h0': med, 'reps': reps, 'n': n}
        if med >= target_arl:
            return best
    return {**best, 'note': 'grid exhausted'}


def detection_delay(mu0, mu1, sigma, method, n=600, reps=1000, seed=11,
                    alpha=0.05, beta=0.10, h=10, p0=None, p1=None):
    """Trades to alert when the truth is mu1 (H1).

    Returns the detection probability within `n` trades, the median delay
    among detected streams (uncensored) and the censored-at-n median. The old
    version returned only the censored median, which mixes "slow" with "never"
    and overstates the delay of a test that simply lacks power (defect D4).
    """
    rng = np.random.default_rng(seed)
    delays = []
    for _ in range(reps):
        x = rng.normal(mu1, sigma, n)
        if method == 'sprt':
            a = sprt_normal(x, mu0, mu1, sigma, alpha, beta)['alerts']
        elif method == 'cusum':
            a = cusum(x, mu0, mu1, h)['alerts']
        elif method == 'bayes':
            a = bayes_monitor(x, mu0, sigma, mu1, threshold=h)['alerts']
        else:
            a = sprt_bernoulli(x, p0, p1, alpha, beta)['alerts']
        delays.append(a[0]['i'] + 1 if a else None)
    det = np.array([d for d in delays if d is not None], float)
    cens = np.array([d if d is not None else n + 1 for d in delays], float)
    return {'detection_probability': float(det.size / reps),
            'median_delay_detected': float(np.median(det)) if det.size else None,
            'median_delay_censored': float(np.median(cens)),
            'n': int(n), 'reps': int(reps)}


def false_alarm_rate(mu0, sigma, method, n=600, reps=1000, seed=13,
                     alpha=0.05, beta=0.10, h=10, p0=None, p1=None, mu1=None):
    """Share of H0 streams that fire within n trades."""
    rng = np.random.default_rng(seed)
    fired = 0
    for _ in range(reps):
        x = rng.normal(mu0, sigma, n)
        if method == 'sprt':
            if mu1 is None:
                raise ValueError('sprt false-alarm simulation needs mu1=0')
            a = sprt_normal(x, mu0, mu1, sigma, alpha, beta)['alerts']
        elif method == 'cusum':
            a = cusum(x, mu0, float(mu1 or 0.0), h)['alerts']
        elif method == 'bayes':
            a = bayes_monitor(x, mu0, sigma, float(mu1 or 0.0),
                              threshold=h)['alerts']
        else:
            a = sprt_bernoulli(x, p0, p1, alpha, beta)['alerts']
        fired += bool(a and a[0]['decision'] == 'DECAY')
    return fired / reps


def shipped_rule_delay(r, baseline, start=0):
    """First ABSOLUTE index (>= start) where the existing rule says DEGRADED."""
    from core.market_intelligence import strategy_performance
    for i in range(start, len(r) + 1):
        v = strategy_performance(r[:i], baseline_expectancy=baseline,
                                 min_trades=20)
        if v['status'] == 'DEGRADED':
            return i
    return len(r) + 1


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def run_stream(r, label, split=0.7, alpha=0.05, beta=0.10, target_arl=1000,
               cutoff=None, baseline_r=None):
    """Fit on `r` before `cutoff` (or the first `split` fraction), then monitor.

    A monitor needs a POSITIVE baseline: if the training prefix has no edge,
    'decay' has no meaning and the result says so instead of producing alerts.
    """
    r = np.asarray(r, float)
    r = r[np.isfinite(r)]
    if cutoff is not None:
        cut = max(0, min(int(cutoff), r.size))
    else:
        cut = max(10, int(len(r) * split))
    train, test = (baseline_r if baseline_r is not None else r[:cut]), r[cut:]
    b = fit_baseline(train)
    mu0, sigma = b['mu'], b['sigma']
    mu1 = 0.0
    p0 = b['win_rate']
    p1 = max(0.01, p0 * 0.6)
    if mu0 <= 0:
        return {'label': label, 'n': int(r.size), 'train_n': int(train.size),
                'test_n': int(test.size), 'baseline': b,
                'applicable': False,
                'reason': 'training prefix has non-positive expectancy; a decay '
                          'monitor needs a frozen positive baseline',
                'sprt_normal': {'alerts': []}, 'cusum': {'alerts': []},
                'bayes': {'alerts': []}, 'sprt_win': {'alerts': []}}
    sp = sprt_normal(test, mu0, mu1, sigma, alpha, beta)
    # Both tuned monitors are calibrated by SIMULATED false-alarm rate at the
    # monitoring horizon (600 trades), not by median run length: a matched
    # false-alarm budget is the only fair basis for comparing power.
    cu = calibrate_cusum_fa(mu0, sigma, mu1, target_fa=0.05)
    cu_run = cusum(test, mu0, mu1, cu['h'])
    by = calibrate_bayes_fa(mu0, sigma, mu1, target_fa=0.05)
    by_run = bayes_monitor(test, mu0, sigma, mu1, threshold=by['threshold'])
    bs = sprt_bernoulli(test, p0, p1, alpha, beta)
    return {
        'label': label, 'n': int(r.size), 'train_n': int(train.size),
        'test_n': int(test.size), 'baseline': b, 'mu1': mu1,
        'applicable': True,
        'sprt_normal': {'alerts': sp['alerts'],
                        'test_expectancy': float(test.mean()) if test.size else None},
        'cusum': {'alerts': cu_run['alerts'], 'calibration': cu,
                  'params': {'k': cu_run['k'], 'h': cu_run['h']}},
        'bayes': {'alerts': by_run['alerts'], 'calibration': by,
                  'params': {'threshold': by['threshold'],
                             'prior_sd': by_run['prior_sd']}},
        'sprt_win': {'p0': p0, 'p1': p1, 'alerts': bs['alerts']},
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--family', default=None,
                    help='V4 family: ' + ', '.join(FAMILIES))
    ap.add_argument('--trades', default=None)
    ap.add_argument('--strategy', default=None)
    ap.add_argument('--split', type=float, default=0.7)
    ap.add_argument('--baseline-end', default=None,
                    help='ISO date: fit the baseline on trades before it')
    ap.add_argument('--baseline-family', default=None,
                    help='fit the baseline on another V4 family (e.g. c2_dev)')
    ap.add_argument('--target-arl', type=int, default=1000)
    ap.add_argument('--json', default='/tmp/ve/edge_monitor.json')
    args = ap.parse_args(argv)

    cutoff = None
    baseline_r = None
    if args.family:
        t = load_family(args.family)
        # sequential monitoring consumes outcomes in the order they become
        # KNOWN (exit), not the order they were entered (defect D4/D2)
        t = t.sort_values('exit_dt').reset_index(drop=True)
        if args.baseline_end:
            import pandas as pd
            # a trade entered before the cutoff but closed after it is not
            # known at the cutoff: fit on REALISED (exit) trades only. The
            # rows are reordered so the baseline is a real prefix of `r`.
            mask = (t['exit_dt'] < pd.Timestamp(
                args.baseline_end, tz='UTC')).to_numpy()
            t = pd.concat([t[mask], t[~mask]], ignore_index=True)
            cutoff = int(mask.sum())
        r = t['r'].to_numpy(float)
        label = args.family
        if args.baseline_family:
            bt = load_family(args.baseline_family).sort_values('entry_dt')
            baseline_r = bt['r'].to_numpy(float)
            cutoff = 0
    elif args.trades:
        d = json.load(open(args.trades))
        name = args.strategy or list(d['strategies'])[0]
        tr = sorted(d['strategies'][name]['trades'],
                    key=lambda x: (str(x.get('dt')), str(x.get('pair'))))
        r = np.array([x['r'] for x in tr], float)
        label = name
    else:
        print('give --family or --trades'); return 2

    out = run_stream(r, label, args.split, target_arl=args.target_arl,
                     cutoff=cutoff, baseline_r=baseline_r)

    # benchmark the shipped rule on the same out-of-sample segment
    b = out['baseline']
    start = 0 if baseline_r is not None else out['train_n']
    ship = shipped_rule_delay(r, b['mu'], start=start)
    out['shipped_rule_first_degraded_index_abs'] = int(ship)
    out['shipped_rule_delay_trades'] = int(max(0, ship - start))
    fa = out['sprt_normal']['alerts']
    ca = out['cusum']['alerts']
    ba = out['bayes']['alerts']
    wa = out['sprt_win']['alerts']
    print(f"{label}: baseline n={b['n']} mu={b['mu']:+.4f}R "
          f"sd={b['sigma']:.3f} win={b['win_rate']:.1%} "
          f"applicable={out['applicable']}")
    if out['applicable']:
        print(f"  out-of-sample n={out['test_n']} "
              f"exp={out['sprt_normal'].get('test_expectancy', float('nan')):+.4f}R")
        print(f"  SPRT(R): {fa[:1] or 'no alert'} | CUSUM: {ca[:1] or 'no alert'} "
              f"| Bayes: {ba[:1] or 'no alert'} | SPRT(win): {wa[:1] or 'no alert'} | "
              f"shipped rule after {out['shipped_rule_delay_trades']} trades")
    else:
        print('  ' + out['reason'])
    if not out['applicable']:
        if args.json:
            os.makedirs(os.path.dirname(args.json), exist_ok=True)
            json.dump({'generated': datetime.now(timezone.utc).isoformat(),
                       'result': out}, open(args.json, 'w'), indent=2,
                      default=float)
            print('written', args.json)
        return 0
    out['benchmark'] = {
        'shipped_rule_has_false_alarm_control': False,
        'sprt_alpha': 0.05, 'sprt_beta': 0.10,
        'cusum_target_fa_n600': 0.05, 'bayes_target_fa_n600': 0.05,
        'simulated': {
            'sprt_false_alarm_rate_n600': false_alarm_rate(
                b['mu'], b['sigma'], 'sprt', mu1=0.0),
            'cusum_false_alarm_rate_n600': false_alarm_rate(
                b['mu'], b['sigma'], 'cusum', h=out['cusum']['params']['h'],
                mu1=0.0),
            'sprt_detection_h1': detection_delay(
                b['mu'], 0.0, b['sigma'], 'sprt'),
            'cusum_detection_h1': detection_delay(
                b['mu'], 0.0, b['sigma'], 'cusum',
                h=out['cusum']['params']['h']),
            'bayes_false_alarm_rate_n600': false_alarm_rate(
                b['mu'], b['sigma'], 'bayes', h=out['bayes']['params']['threshold'],
                mu1=0.0),
            'bayes_detection_h1': detection_delay(
                b['mu'], 0.0, b['sigma'], 'bayes',
                h=out['bayes']['params']['threshold']),
        },
    }
    sim = out['benchmark']['simulated']
    sd, cd, bd = (sim['sprt_detection_h1'], sim['cusum_detection_h1'],
                  sim['bayes_detection_h1'])
    print(f"  H0 false alarm (600): SPRT {sim['sprt_false_alarm_rate_n600']:.3f} "
          f"CUSUM {sim['cusum_false_alarm_rate_n600']:.3f} "
          f"Bayes {sim['bayes_false_alarm_rate_n600']:.3f}; "
          f"detect@mu=0: SPRT {sd['detection_probability']:.2f} "
          f"CUSUM {cd['detection_probability']:.2f} "
          f"Bayes {bd['detection_probability']:.2f} "
          f"(median {bd['median_delay_detected'] or 0:.0f})")
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump({'generated': datetime.now(timezone.utc).isoformat(),
                   'result': out}, open(args.json, 'w'), indent=2, default=float)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
