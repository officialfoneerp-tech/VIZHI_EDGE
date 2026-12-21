"""Regime-aware Monte Carlo for realised trade streams (Phase 3).

The stationary bootstrap in `portfolio_bootstrap.py` keeps local clustering
through blocks but has no notion of a market regime: it can place a quiet
range day next to a crash day as easily as next to another quiet day. This
tool fits a 2-state Gaussian hidden Markov model to the daily P&L series and
then resamples **within the fitted regime**:

* states and transition probabilities come from the HMM (Baum-Welch, numpy
  only, no new dependency);
* each simulated day's state follows the fitted Markov chain, so losing
  regimes persist as they did historically;
* the day's R is drawn from the empirical distribution of days assigned to
  that state (Viterbi), so state-specific fat tails survive.

This is a deliberately small model: two states, Gaussian emissions, one series.
It is a risk-estimation experiment, not a trading strategy, and it is compared
with the stationary bootstrap on identical risk grids and seeds.

    .venv/bin/python tools/regime_mc.py --family h8 --risk 0.001,0.0025
    .venv/bin/python tools/regime_mc.py --validate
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

from mc_robustness import optimal_block_length, stationary_bootstrap_indices  # noqa: E402
from portfolio_bootstrap import FAMILIES, daily_r, load_family  # noqa: E402


def _log_gauss(x, mu, sd):
    sd = max(float(sd), 1e-9)
    return -0.5 * ((x - mu) / sd) ** 2 - math.log(sd) - 0.5 * math.log(2 * math.pi)


def fit_hmm(x, n_states=2, iters=200, tol=1e-9, seed=3):
    """Baum-Welch for a diagonal-Gaussian HMM (scaled forward-backward).

    Returns pi, A, mu, sigma and the Viterbi state path. Initialisation is by
    sorted quantiles so the fit is deterministic for a given series.
    """
    x = np.asarray(x, float)
    n = x.size
    if n_states == 2:
        # median split is a far better start than quantile levels: each state
        # begins with its own mean and sd instead of the pooled one
        med = np.median(x)
        lo, hi = x <= med, x > med
        mu = np.array([x[lo].mean() if lo.any() else -x.std(),
                       x[hi].mean() if hi.any() else x.std()], float)
        sd = np.array([max(x[lo].std(), 1e-6), max(x[hi].std(), 1e-6)], float)
    else:
        qs = np.quantile(x, np.linspace(0.1, 0.9, n_states))
        mu = np.array(qs, float)
        sd = np.full(n_states, max(float(x.std()), 1e-6))
    A = np.full((n_states, n_states), 0.1 / max(1, n_states - 1))
    np.fill_diagonal(A, 0.9)
    pi = np.full(n_states, 1.0 / n_states)
    prev = -np.inf
    for _ in range(iters):
        # emission likelihoods
        B = np.exp(np.array([_log_gauss(x, mu[k], sd[k])
                             for k in range(n_states)]).T)
        B = np.maximum(B, 1e-300)
        alpha = np.empty((n, n_states))
        c = np.empty(n)
        alpha[0] = pi * B[0]
        c[0] = alpha[0].sum()
        alpha[0] /= c[0]
        for t in range(1, n):
            alpha[t] = (alpha[t - 1] @ A) * B[t]
            c[t] = alpha[t].sum()
            alpha[t] /= c[t]
        beta = np.empty((n, n_states))
        beta[-1] = 1.0
        for t in range(n - 2, -1, -1):
            beta[t] = (A @ (B[t + 1] * beta[t + 1])) / c[t + 1]
        gamma = alpha * beta
        gamma /= gamma.sum(axis=1, keepdims=True)
        xi = np.empty((n - 1, n_states, n_states))
        for t in range(n - 1):
            xi[t] = (alpha[t][:, None] * A
                     * (B[t + 1] * beta[t + 1])[None, :]) / c[t + 1]
        pi = gamma[0] / gamma[0].sum()
        A = xi.sum(axis=0) / np.maximum(xi.sum(axis=(0, 2))[:, None], 1e-12)
        w = gamma.sum(axis=0)
        mu = (gamma * x[:, None]).sum(axis=0) / np.maximum(w, 1e-12)
        var = (gamma * (x[:, None] - mu) ** 2).sum(axis=0) / np.maximum(w, 1e-12)
        sd = np.sqrt(np.maximum(var, 1e-12))
        ll = float(np.log(c).sum())
        if abs(ll - prev) < tol:
            break
        prev = ll
    # Re-run the E-step with the FINAL parameters: the gamma left in the loop
    # belongs to the parameters one update earlier, which on a spurious split
    # can differ materially from the converged fit (defect found in V5 audit).
    B = np.exp(np.array([_log_gauss(x, mu[k], sd[k])
                         for k in range(n_states)]).T)
    B = np.maximum(B, 1e-300)
    alpha = np.empty((n, n_states))
    c = np.empty(n)
    alpha[0] = pi * B[0]
    c[0] = alpha[0].sum()
    alpha[0] /= c[0]
    for t in range(1, n):
        alpha[t] = (alpha[t - 1] @ A) * B[t]
        c[t] = alpha[t].sum()
        alpha[t] /= c[t]
    beta = np.empty((n, n_states))
    beta[-1] = 1.0
    for t in range(n - 2, -1, -1):
        beta[t] = (A @ (B[t + 1] * beta[t + 1])) / c[t + 1]
    gamma = alpha * beta
    gamma /= gamma.sum(axis=1, keepdims=True)
    # hard posterior assignment (not Viterbi): pooling days by their maximum
    # responsibility keeps each pool consistent with the fitted state mean
    states = gamma.argmax(axis=1)
    return {'pi': pi, 'A': A, 'mu': mu, 'sigma': sd,
            'loglik': float(np.log(c).sum()), 'states': states,
            'viterbi': viterbi(x, pi, A, mu, sd)}


def viterbi(x, pi, A, mu, sd):
    n, k = x.size, len(pi)
    B = np.array([_log_gauss(x, mu[j], sd[j]) for j in range(k)]).T
    delta = np.empty((n, k))
    psi = np.zeros((n, k), int)
    delta[0] = np.log(np.maximum(pi, 1e-12)) + B[0]
    logA = np.log(np.maximum(A, 1e-12))
    for t in range(1, n):
        cand = delta[t - 1][:, None] + logA
        psi[t] = cand.argmax(axis=0)
        delta[t] = cand.max(axis=0) + B[t]
    path = np.empty(n, int)
    path[-1] = int(delta[-1].argmax())
    for t in range(n - 2, -1, -1):
        path[t] = psi[t + 1, path[t + 1]]
    return path


def regime_bootstrap(daily, params, risk, runs=5000, dd_limit=0.10, seed=7,
                     return_samples=False, horizon=None):
    """Compound Markov-regime paths.

    The state of each simulated day follows the fitted chain (so bad regimes
    persist as they did); the day's R is drawn independently from the
    empirical distribution of days assigned to that state. Drawing within a
    state rather than from the pooled sample keeps state-specific fat tails
    while imposing the fitted persistence.
    """
    x = np.asarray(daily, float)
    n_hist = x.size
    k = len(params['pi'])
    day_state = np.asarray(params['states'], int)
    pools = [x[day_state == j] for j in range(k)]
    pools = [p if p.size else x for p in pools]
    A, pi = params['A'], params['pi']
    rng = np.random.default_rng(seed)
    n = int(horizon or n_hist)
    dd = np.empty(runs)
    term = np.empty(runs)
    chunk = max(1, min(runs, 1_000_000 // max(1, n)))
    done = 0
    while done < runs:
        size = min(chunk, runs - done)
        states = np.empty((size, n), int)
        states[:, 0] = rng.choice(k, size=size, p=pi)
        for t in range(1, n):
            cum = np.cumsum(A[states[:, t - 1]], axis=1)
            states[:, t] = (rng.random(size)[:, None] > cum).sum(
                axis=1).clip(0, k - 1)
        sampled = np.empty((size, n))
        for j in range(k):
            m = states == j
            drawn = rng.choice(pools[j], size=int(m.sum()))
            sampled[m] = drawn
        eq = np.cumprod(1.0 + risk * sampled, axis=1)
        eq = np.concatenate([np.ones((size, 1)), eq], axis=1)
        peak = np.maximum.accumulate(eq, axis=1)
        dd[done:done + size] = np.where(
            peak > 0, (peak - eq) / np.where(peak > 0, peak, 1.0),
            eq <= 0).max(axis=1)
        term[done:done + size] = eq[:, -1]
        done += size
    q = lambda a, p: float(np.quantile(a, p))  # noqa: E731
    out = {'runs': runs, 'risk_frac': risk, 'dd_p50': q(dd, .5),
           'dd_p95': q(dd, .95),
           'prob_dd_ge_limit': float((dd >= dd_limit).mean()),
           'term_p05': q(term, .05), 'term_p50': q(term, .5),
           'prob_terminal_below_start': float((term < 1).mean()),
           'sampler': 'regime-conditional iid'}
    if return_samples:
        out['_dd'] = dd
    return out


def stationary_compare(daily, risk, runs=5000, dd_limit=0.10, seed=7,
                       return_samples=False, horizon=None):
    x = np.asarray(daily, float)
    b = optimal_block_length(x)['stationary']
    rng = np.random.default_rng(seed)
    n = int(horizon or x.size)
    idx = stationary_bootstrap_indices(x.size, b, runs, rng)[:, :n]
    eq = np.cumprod(1.0 + risk * x[idx], axis=1)
    eq = np.concatenate([np.ones((runs, 1)), eq], axis=1)
    peak = np.maximum.accumulate(eq, axis=1)
    dd = np.where(peak > 0, (peak - eq) / np.where(peak > 0, peak, 1.0),
                  eq <= 0).max(axis=1)
    out = {'runs': runs, 'block': b, 'dd_p50': float(np.quantile(dd, .5)),
           'dd_p95': float(np.quantile(dd, .95)),
           'prob_dd_ge_limit': float((dd >= dd_limit).mean())}
    if return_samples:
        out['_dd'] = dd
    return out


def analyse(trades, risk_grid, runs=5000, dd_limit=0.10, symptom_cut=0.7):
    daily = daily_r(trades.sort_values('exit_dt'), 24).to_numpy()
    fit = fit_hmm(daily)
    k = len(fit['pi'])
    stats = {f'state{j}': {'days': int((fit['states'] == j).sum()),
                           'mu_r': float(fit['mu'][j]),
                           'sd_r': float(fit['sigma'][j]),
                           'prob_stay': float(fit['A'][j, j])}
             for j in range(k)}
    out = {'n_days': int(daily.size), 'fit': {
        'pi': fit['pi'].tolist(), 'A': fit['A'].tolist(),
        'mu': fit['mu'].tolist(), 'sigma': fit['sigma'].tolist(),
        'loglik': fit['loglik'], 'states': stats,
        'regime_share': [float((fit['states'] == j).mean()) for j in range(k)]},
        'levels': {}}
    # split diagnostic: fit on the first 70 % of days and check that the
    # simulation from that fit reproduces the realised second-half drawdown
    cut = int(daily.size * symptom_cut)
    fit_a = fit_hmm(daily[:cut])
    out['split_check'] = {
        'fit_days': cut, 'evaluated_days': int(daily.size - cut),
        'mu': fit_a['mu'].tolist(), 'sigma': fit_a['sigma'].tolist(),
        'A': fit_a['A'].tolist(), 'oos': {}}
    # out-of-sample calibration: models fitted on the first 70 % of days
    # simulate a path the length of the unseen 30 %, and the realised
    # unseen drawdown is placed in each model's distribution
    x_test = daily[cut:]
    for risk in risk_grid:
        eq_t = np.cumprod(1.0 + float(risk) * x_test)
        eq_t = np.concatenate([[1.0], eq_t])
        pk = np.maximum.accumulate(eq_t)
        hist = float(((pk - eq_t) / np.where(pk > 0, pk, 1.0)).max())
        st_samples = stationary_compare(
            daily[:cut], float(risk), runs, dd_limit, seed=31,
            return_samples=True, horizon=x_test.size)['_dd']
        rg_samples = regime_bootstrap(
            daily[:cut], fit_a, float(risk), runs, dd_limit, seed=31,
            return_samples=True, horizon=x_test.size)['_dd']
        out['split_check']['oos'][f'{risk:.4f}'] = {
            'historical_dd': hist,
            'stationary_percentile': float((st_samples <= hist).mean()),
            'regime_percentile': float((rg_samples <= hist).mean())}
    # full-sample comparison on the identical risk grid and seeds
    for risk in risk_grid:
        st = stationary_compare(daily, float(risk), runs, dd_limit,
                                return_samples=True)
        rg = regime_bootstrap(daily, fit, float(risk), runs, dd_limit,
                              return_samples=True)
        eq = np.cumprod(1.0 + float(risk) * daily)
        eq = np.concatenate([[1.0], eq])
        peak = np.maximum.accumulate(eq)
        hist_dd = float(((peak - eq) / np.where(peak > 0, peak, 1.0)).max())
        st_samples, rg_samples = st.pop('_dd'), rg.pop('_dd')
        st['historical_percentile'] = float((st_samples <= hist_dd).mean())
        rg['historical_percentile'] = float((rg_samples <= hist_dd).mean())
        out['levels'][f'{risk:.4f}'] = {
            'historical_dd': hist_dd,
            'stationary': st, 'regime': rg,
            'dd_p95_ratio_regime_over_stationary':
                rg['dd_p95'] / st['dd_p95'] if st['dd_p95'] else None,
            'calibration_error': {
                'stationary': abs(st['historical_percentile'] - 0.5),
                'regime': abs(rg['historical_percentile'] - 0.5)}}
    out['validation'] = {'definition':
                         'percentile of the one historical DD in each DD '
                         'distribution; 0.5 is perfect calibration, values '
                         'near 0 mean the model is too pessimistic'}
    return out


def validate(n=4000, seed=5):
    """Recover known 2-state parameters from a simulated series."""
    rng = np.random.default_rng(seed)
    A = np.array([[0.97, 0.03], [0.10, 0.90]])
    mu = np.array([0.35, -0.20])
    sd = np.array([0.6, 1.6])
    states = np.empty(n, int)
    states[0] = 0
    for t in range(1, n):
        states[t] = rng.choice(2, p=A[states[t - 1]])
    x = rng.normal(mu[states], sd[states])
    fit = fit_hmm(x)
    order = np.argsort(fit['mu'])          # fitted states low -> high
    true_order = np.argsort(mu)            # true states low -> high
    mu_hat = fit['mu'][order]
    sd_hat = fit['sigma'][order]
    mu_true = mu[true_order]
    sd_true = sd[true_order]
    mapped = np.array([true_order[list(order).index(j)] for j in range(2)])
    acc = float((mapped[fit['states']] == states).mean())
    return {'true': {'A': A.tolist(), 'mu': mu.tolist(), 'sd': sd.tolist()},
            'fit': {'A': fit['A'].tolist(), 'mu': fit['mu'].tolist(),
                    'sigma': fit['sigma'].tolist()},
            'state_accuracy': acc,
            'mu_abs_error': [float(abs(mu_hat[i] - mu_true[i]))
                             for i in range(2)],
            'sd_rel_error': [float(abs(sd_hat[i] - sd_true[i]) / sd_true[i])
                             for i in range(2)],
            'pass': bool(max(abs(mu_hat - mu_true)) < 0.15
                         and max(abs(sd_hat - sd_true) / sd_true) < 0.25
                         and acc > 0.80)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--family', default='h8', choices=list(FAMILIES))
    ap.add_argument('--risk', default='0.001,0.0025')
    ap.add_argument('--runs', type=int, default=5000)
    ap.add_argument('--dd-limit', type=float, default=0.10)
    ap.add_argument('--validate', action='store_true')
    ap.add_argument('--json', default='/tmp/ve/regime_mc.json')
    args = ap.parse_args(argv)
    if args.validate:
        v = validate()
        print(json.dumps(v, indent=1))
        if args.json:
            json.dump({'generated': datetime.now(timezone.utc).isoformat(),
                       'validation': v}, open(args.json, 'w'), indent=2)
        return 0 if v['pass'] else 1
    trades = load_family(args.family)
    out = analyse(trades, [float(x) for x in args.risk.split(',')],
                  args.runs, args.dd_limit)
    print(f"{args.family}: days={out['n_days']} "
          f"states={ {k: round(v['mu_r'], 3) for k, v in out['fit']['states'].items()} } "
          f"stay={[round(out['fit']['A'][i][i], 2) for i in range(2)]}")
    for k, v in out['levels'].items():
        print(f"  risk {float(k):.4f} stationary DD95={v['stationary']['dd_p95']:.3f} "
              f"P(DD>={args.dd_limit:.0%})={v['stationary']['prob_dd_ge_limit']:.3f} "
              f"| regime DD95={v['regime']['dd_p95']:.3f} "
              f"P={v['regime']['prob_dd_ge_limit']:.3f} "
              f"ratio={v['dd_p95_ratio_regime_over_stationary']:.2f} "
              f"| hist={v['historical_dd']:.3f} pct "
              f"st={v['stationary']['historical_percentile']:.2f} "
              f"rg={v['regime']['historical_percentile']:.2f}")
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump({'generated': datetime.now(timezone.utc).isoformat(),
                   'result': out}, open(args.json, 'w'), indent=2, default=float)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
