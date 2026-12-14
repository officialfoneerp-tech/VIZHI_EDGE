#!/usr/bin/env python3
"""Research-only Adaptive Pro variants.

Production code is frozen: every variant is a subclass used by this harness
only, and nothing here is imported by the engine. The baseline is the shipped
`AdaptiveStrategy` with the shipped config, replayed through the same
`replay_pair` frame as every other qualification run, so a difference between
baseline and variant is attributable to the rule under test.

Variants
--------
strict_trend
    Require the pair's own 4h structure to agree with the shipped market
    filter: EMA50 above EMA200 and rising for a long, below and falling for a
    short, with the last closed 4h bar on the correct side. The shipped filter
    only reads BTC's ADX and 7-day direction; the corrected conditioning study
    showed the non-aligned bucket carried -0.525 R a trade against -0.242 R for
    the aligned bucket (the earlier -0.599 figure was pre-fix and is withdrawn).

funding_tailwind
    Only take a trade whose settled funding, from the trader's side, is not a
    cost: short when the last settled rate is >= +0.00005 (longs pay shorts),
    long when it is <= -0.00005. Funding is already charged as a cost; this
    asks whether it also carries information.

    .venv/bin/python tools/adaptive_variants.py --bars 8760 --pairs 10 \
        --variants baseline,strict_trend --json .../adaptive_variants_365.json
"""
import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from core.adaptive_strategy import AdaptiveStrategy          # noqa: E402
from mc_robustness import optimal_block_length, simulate     # noqa: E402
from strategy_matrix import replay_pair                      # noqa: E402
from strategy_qualification import (_funding_binance,        # noqa: E402
                                    funding_coverage)
from strategy_replay import DEFAULT_PAIRS, htf_frame, metrics  # noqa: E402

CACHE = Path('/tmp/ve-qual/binance')
FUNDING_MS = 8 * 3600 * 1000


def load_candles(pair, bars):
    path = CACHE / f"{pair.replace('/', '_').replace(':', '-')}_1h_{bars}.csv"
    if not path.exists():
        return None
    return pd.read_csv(path)


def trend_from_htf(htf_df):
    """The same causal read the strict variant uses: closed bars only."""
    if htf_df is None or len(htf_df) < 55:
        return None
    c = htf_df['close'].astype(float)
    e50 = c.ewm(span=50, adjust=False).mean()
    e200 = c.ewm(span=200, adjust=False).mean()
    price, s50, s200 = float(c.iloc[-1]), float(e50.iloc[-1]), float(e200.iloc[-1])
    slope = float(e50.iloc[-1] - e50.iloc[-13])
    if price > s50 > s200 and slope > 0:
        return 'UP'
    if price < s50 < s200 and slope < 0:
        return 'DOWN'
    return 'MIXED'


class StrictTrend(AdaptiveStrategy):
    def check_entry(self, user_id, pair, df, htf_df=None, is_paper=False):
        sig = super().check_entry(user_id, pair, df, htf_df=htf_df,
                                  is_paper=is_paper)
        if not sig:
            return sig
        t = trend_from_htf(htf_df)
        want = 'UP' if sig.get('side') == 'LONG' else 'DOWN'
        if t != want:
            return None
        return sig


class BtcStrict(AdaptiveStrategy):
    """Require BTC's own 4h structure to agree with the trade side.

    The shipped market filter reads BTC 4h ADX >= 35 and its 7-day direction;
    this adds the slower EMA50/EMA200 structure. The corrected conditioning
    study found the 20 trades whose slower BTC structure disagreed carried
    -0.379 R against +1.027 R for the 77 aligned trades (the earlier +0.16 /
    +1.03 figures were pre-fix and are withdrawn).
    """

    def prepare_market(self, user_id, market):
        super().prepare_market(user_id, market)
        try:
            m = (market or {}).get(self.mf_leader) or {}
            self._btc_trend = getattr(self, '_btc_trend', {})
            self._btc_trend[user_id] = trend_from_htf(m.get('htf'))
        except Exception:                                # noqa: BLE001
            self._btc_trend = getattr(self, '_btc_trend', {})
            self._btc_trend[user_id] = None

    def check_entry(self, user_id, pair, df, htf_df=None, is_paper=False):
        sig = super().check_entry(user_id, pair, df, htf_df=htf_df,
                                  is_paper=is_paper)
        if not sig:
            return sig
        t = (getattr(self, '_btc_trend', {}) or {}).get(user_id)
        want = 'UP' if sig.get('side') == 'LONG' else 'DOWN'
        if t != want:
            return None
        return sig


class FundingTailwind(AdaptiveStrategy):
    funding = {}

    def check_entry(self, user_id, pair, df, htf_df=None, is_paper=False):
        sig = super().check_entry(user_id, pair, df, htf_df=htf_df,
                                  is_paper=is_paper)
        if not sig:
            return sig
        rows = self.funding.get(pair) or []
        if not rows or 'timestamp' not in df:
            return None
        entry_ms = int(pd.Timestamp(df['timestamp'].iloc[-1]).timestamp()
                       * 1000) + 3600 * 1000
        last = None
        for ts, rate in rows:
            if ts <= entry_ms:
                last = rate
            else:
                break
        if last is None:
            return None
        side = 1 if sig.get('side') == 'LONG' else -1
        carry = -side * float(last)          # positive = paid to hold this side
        if carry < 0.00005:
            return None
        return sig


VARIANTS = {'baseline': AdaptiveStrategy, 'strict_trend': StrictTrend,
            'btc_strict': BtcStrict, 'funding_tailwind': FundingTailwind}


def monthly(trades):
    if not trades:
        return {'months': 0, 'monthly_r': {}, 'positive_share': None}
    df = pd.DataFrame(trades)
    df['month'] = pd.to_datetime(df['dt'], utc=True).dt.strftime('%Y-%m')
    g = df.groupby('month')['r'].agg(['sum', 'count'])
    return {'months': int(len(g)),
            'monthly_r': {m: {'r': round(float(row['sum']), 3),
                              'n': int(row['count'])}
                          for m, row in g.iterrows()},
            'positive_share': round(float((g['sum'] > 0).mean()), 3)}


def mc(r_values, runs=2000, risk=0.01, dd_limit=0.15):
    r = np.asarray(r_values, dtype=float)
    if len(r) < 10:
        return {'n': len(r), 'skipped': 'fewer than 10 trades'}
    block = optimal_block_length(r)
    res = simulate(r, runs=runs, block=block['stationary'],
                   scheme='stationary', risk_frac=risk, dd_limit=dd_limit)
    return {'n': int(len(r)), 'block': block, 'risk_frac': risk,
            'dd_limit': dd_limit, **res.as_dict()}


def run_variant(name, model_cls, data, cfg, funding, fee, folds=3, runs=2000):
    model = model_cls(cfg)
    trades = []
    per_pair = {}
    for pair, raw in data.items():
        if isinstance(model, FundingTailwind):
            # replay_pair calls check_entry with the literal pair label 'PAIR';
            # keying by the real pair name meant the filter never found a rate
            # and rejected every signal (the n=0 bug). Bind per pair.
            model.funding = {'PAIR': funding.get(pair) or []}
        htf = htf_frame(raw, cfg.get('htf_timeframe', '4h'))
        leader = data.get('BTC/USDT:USDT')
        tr = replay_pair(model, 'adaptive', raw, htf, leader, cfg, fee,
                         pair=pair)
        fund = funding.get(pair) or []
        for t in tr:
            if fund:
                from strategy_replay import funding_cost_r
                fr = funding_cost_r(
                    t['side'], float(t['entry']), float(t['risk0']),
                    int(pd.Timestamp(t['entry_dt']).timestamp() * 1000),
                    int(pd.Timestamp(t.get('exit_available_dt',
                                           t['dt'])).timestamp() * 1000), fund)
                t['r'] = float(t['r']) - fr
                t['funding_r'] = fr
        trades.extend(tr)
        per_pair[pair] = metrics(tr)
    trades.sort(key=lambda t: (str(t['dt']), str(t.get('pair'))))
    m = metrics(trades)
    # Calendar split: the last 30 % of the window is out of sample.
    if trades:
        start = pd.Timestamp(min(t['entry_dt'] for t in trades))
        end = pd.Timestamp(max(t['dt'] for t in trades))
        cut = start + (end - start) * 0.7
        ins = [t for t in trades if pd.Timestamp(t['entry_dt']) < cut]
        oos = [t for t in trades if pd.Timestamp(t['entry_dt']) >= cut]
    else:
        cut, ins, oos = None, [], []
    # Contiguous walk-forward folds.
    fold_stats = []
    if trades and folds > 1:
        start = pd.Timestamp(min(t['entry_dt'] for t in trades))
        end = pd.Timestamp(max(t['dt'] for t in trades))
        edges = [start + (end - start) * i / folds for i in range(folds + 1)]
        for i in range(folds):
            seg = [t for t in trades
                   if edges[i] <= pd.Timestamp(t['entry_dt']) < edges[i + 1]]
            fm = metrics(seg)
            fold_stats.append({'fold': i + 1,
                               'start': str(edges[i]), 'end': str(edges[i + 1]),
                               'n': fm['n'] if fm else 0,
                               'exp': round(fm['exp'], 4) if fm else None,
                               'pf': round(fm['pf'], 3) if fm else None,
                               'tot': round(fm['tot'], 2) if fm else None})
    return {'variant': name, 'pooled': m, 'per_pair': per_pair,
            'oos': {'cutoff': str(cut), 'in_sample': metrics(ins),
                    'out_of_sample': metrics(oos)},
            'monthly': monthly(trades),
            'folds': fold_stats,
            'monte_carlo': mc([t['r'] for t in trades], runs=runs),
            'trades': trades}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--bars', type=int, default=8760)
    ap.add_argument('--pairs', type=int, default=10)
    ap.add_argument('--fee', type=float, default=0.0007)
    ap.add_argument('--folds', type=int, default=3)
    ap.add_argument('--runs', type=int, default=2000)
    ap.add_argument('--variants', default='baseline,strict_trend')
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    import yaml
    cfg = yaml.safe_load(open(ROOT / 'config.yaml'))
    pairs = DEFAULT_PAIRS[:args.pairs]
    data = {}
    funding = {}
    for pair in pairs:
        raw = load_candles(pair, args.bars)
        if raw is None or len(raw) < 400:
            print(f'{pair}: candles missing, skipped', flush=True)
            continue
        start = int(raw['ts'].iloc[0])
        end = int(raw['ts'].iloc[-1])
        fund = _funding_binance(pair, start, end)
        cov = funding_coverage(fund, start, end)
        if not cov['ok']:
            print(f'{pair}: funding coverage {cov["coverage"]:.1%}, skipped',
                  flush=True)
            continue
        data[pair] = raw
        funding[pair] = fund
    out = {'tool': 'tools/adaptive_variants.py',
           'generated_utc': datetime.now(timezone.utc).isoformat(),
           'bars': args.bars, 'pairs': list(data), 'fee': args.fee,
           'folds': args.folds, 'variants': {}}
    for name in [v.strip() for v in args.variants.split(',') if v.strip()]:
        if name not in VARIANTS:
            print(f'unknown variant {name}', file=sys.stderr)
            return 2
        res = run_variant(name, VARIANTS[name], data, cfg, funding, args.fee,
                          args.folds, args.runs)
        out['variants'][name] = res
        m = res['pooled'] or {}
        o = res['oos']['out_of_sample'] or {}
        print(f"{name:18} n={m.get('n', 0):4d} exp={m.get('exp', 0):+.3f}R "
              f"pf={m.get('pf', 0):5.2f} OOS n={o.get('n', 0):3d} "
              f"exp={o.get('exp', 0):+.3f}R", flush=True)
    path = Path(args.json)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, default=str) + '\n')
    print('written', path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
