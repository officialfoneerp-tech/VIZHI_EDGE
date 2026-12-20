#!/usr/bin/env python3
"""V21 pre-registered portfolio exposure trials (V21-T3 / V21-T4).

Research-only, fixed rules from
`research/external_tech/evidence/v21/V21_PREREGISTRATION.md`. No strategy,
risk limit, config, paper account or production service is changed.

Combined book on 20 Binance USD-M pairs per panel:
  * `c2_ft`: frozen C2 trend_pullback + funding-tailwind gate;
  * `vol_funding`: frozen V19 gate-first VOL_EXPANSION_4H + funding tailwind.
Each panel is simulated fresh at 1000 equity with the fixed conventions
(start equity 1000, risk 0.5%/trade, max_open 5, leverage 10, max total stop
risk 10%, max margin 30%/trade, min notional 5, one position per pair, default
same-side cap 3, no drawdown/daily halt, MTM on closed 4h candles with
bar_seconds=14400, complete data required).

T3 overlay: correlation_limit=0.8, correlation_window=30 closed 4h bars.
T4 overlay: same_side=1.
Reject at the first failed stage (dev -> holdout -> unseen); no rescue tuning.

    /home/ubuntu/edge/.venv/bin/python tools/v21_portfolio.py \
      --json research/external_tech/evidence/v21/portfolio_trials.json
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT))

import v21_breadth as vb  # noqa: E402
import portfolio_sim as ps  # noqa: E402 (local V19 copy with causal guards)

START_EQUITY = 1000.0
RISK_PCT = 0.5
MAX_OPEN = 5
LEVERAGE = 10.0
MAX_TOTAL_STOP_RISK_PCT = 10.0
MAX_MARGIN_PER_TRADE_PCT = 30.0
MIN_NOTIONAL = 5.0
BAR_SECONDS = 14400
CORRELATION_LIMIT = 0.8
CORRELATION_WINDOW = 30
SAME_SIDE_T4 = 1


def build_candles(ctx):
    """Closed 4h candles keyed by open ts + close for MTM marks."""
    out = {}
    for p in vb.PAIRS20:
        d = ctx['aligned'][p]
        out[p] = pd.DataFrame({
            'ts': d['ts'].astype('int64').to_numpy(),
            'close': d['c'].astype(float).to_numpy(),
        })
    return out


def _combine(streams, panel_trades):
    rows = []
    for book, trades in panel_trades.items():
        for t in trades:
            rows.append({**t, 'strategy': book})
    return rows


def split_panel(trades, panel):
    out = []
    for t in trades:
        ts = pd.Timestamp(t['entry_dt'])
        if ts.tzinfo is None:
            ts = ts.tz_localize('UTC')
        if panel == 'dev':
            if vb.DEV_START <= ts < vb.HOLD_START:
                out.append(t)
        elif panel == 'holdout':
            if ts >= vb.HOLD_START:
                out.append(t)
        elif panel == 'unseen':
            out.append(t)
        else:
            raise ValueError(panel)
    return out


def build_panel_streams(c730, cunseen, log=print):
    c2ft_730 = vb._run_stream(c730['c2_frames'], c730['funding'], vb.PAIRS20,
                              vb.replay_c2_pair, variant='funding_tailwind')
    vol_730 = vb._run_stream(c730['vol_frames'], c730['vol_funding'],
                             vb.PAIRS20, vb.replay_vol_pair, variant=None)
    c2ft_un = vb._run_stream(cunseen['c2_frames'], cunseen['funding'],
                             vb.PAIRS20, vb.replay_c2_pair,
                             variant='funding_tailwind')
    vol_un = vb._run_stream(cunseen['vol_frames'], cunseen['funding'],
                            vb.PAIRS20, vb.replay_vol_pair, variant=None)
    log('portfolio streams: c2_ft 730d', len(c2ft_730), 'vol_funding 730d',
        len(vol_730), 'c2_ft unseen', len(c2ft_un), 'vol_funding unseen',
        len(vol_un))
    return {
        'dev': {'c2_ft': split_panel(c2ft_730, 'dev'),
                'vol_funding': split_panel(vol_730, 'dev')},
        'holdout': {'c2_ft': split_panel(c2ft_730, 'holdout'),
                    'vol_funding': split_panel(vol_730, 'holdout')},
        'unseen': {'c2_ft': c2ft_un, 'vol_funding': vol_un},
    }


def _monthly_from_curve(curve, start_equity=START_EQUITY):
    if not curve:
        return {'months': 0, 'monthly_returns_pct': {},
                'positive_months': 0, 'losing_months': 0,
                'flat_months': 0, 'positive_share': None,
                'worst_month_pct': None, 'best_month_pct': None}
    df = pd.DataFrame(curve)
    df['dt'] = pd.to_datetime(df['dt'], utc=True, format='mixed')
    m = df.set_index('dt')['equity'].resample('ME').last().dropna()
    if not len(m):
        return {'months': 0, 'monthly_returns_pct': {},
                'positive_months': 0, 'losing_months': 0,
                'flat_months': 0, 'positive_share': None,
                'worst_month_pct': None, 'best_month_pct': None}
    ret = m.pct_change()
    ret.iloc[0] = m.iloc[0] / float(start_equity) - 1.0
    ret = ret.fillna(0.0)
    rounded = {str(k.date()): round(float(v * 100), 2)
               for k, v in ret.items()}
    pos = sum(1 for v in ret if v > 1e-12)
    neg = sum(1 for v in ret if v < -1e-12)
    flat = int(len(ret)) - pos - neg
    return {
        'months': int(len(ret)),
        'positive_months': int(pos),
        'losing_months': int(neg),
        'flat_months': int(flat),
        'positive_share': round(pos / len(ret), 3) if len(ret) else None,
        'worst_month_pct': round(float(ret.min() * 100), 2) if len(ret) else None,
        'best_month_pct': round(float(ret.max() * 100), 2) if len(ret) else None,
        'monthly_returns_pct': rounded,
    }


def _trade_stats(closed):
    if not closed:
        return {'n': 0}
    closed = sorted(closed, key=lambda t: (
        str(t.get('exit_available_dt', t.get('dt', ''))),
        str(t.get('pair', ''))))
    r = np.asarray([float(t['r']) for t in closed], dtype=float)
    wins, losses = r[r > 0], -r[r < 0]
    eq = np.cumsum(r)
    dd = float((eq - np.maximum.accumulate(eq)).min()) if len(eq) else 0.0
    cur = best = 0
    for x in r:
        if x < 0:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    sides = {}
    for t in closed:
        s = str(t.get('side', '')).upper()
        sides[s] = sides.get(s, 0) + 1
    books = {}
    for t in closed:
        b = str(t.get('strategy', ''))
        books[b] = books.get(b, 0) + 1
    return {
        'n': int(len(r)),
        'win_pct': round(float((r > 0).mean() * 100), 1),
        'exp_r': round(float(r.mean()), 4),
        'pf_r': round(float(wins.sum() / losses.sum()), 3)
        if losses.sum() > 0 else None,
        'total_r': round(float(r.sum()), 2),
        'maxdd_r': round(dd, 2),
        'max_losing_streak': int(best),
        'long_share': round(sides.get('LONG', 0) / len(closed), 3)
        if closed else None,
        'short_share': round(sides.get('SHORT', 0) / len(closed), 3)
        if closed else None,
        'by_side': sides,
        'by_book': books,
    }


def summarize(res, start_equity=START_EQUITY):
    curve = res.get('equity_curve') or []
    trades = res.get('trades') or []
    monthly = _monthly_from_curve(curve, start_equity)
    tr = _trade_stats(trades)
    ret = float(res.get('return_pct', 0.0))
    dd = float(res.get('max_drawdown_pct', 0.0))
    reasons = {}
    for t in trades:
        why = str(t.get('reason', 'unknown'))
        reasons[why] = reasons.get(why, 0) + 1
    return {
        'validation_ok': bool(res.get('validation_ok')),
        'mtm': bool(res.get('mtm')),
        'closed': int(res.get('closed', 0)),
        'start_equity': float(res.get('start_equity', start_equity)),
        'final_equity': float(res.get('final_equity', 0.0)),
        'return_pct': round(ret, 3),
        'max_drawdown_pct': round(dd, 3),
        'maxdd_dollars': round(float(res.get('maxdd_dollars', 0.0)), 4),
        'return_over_dd': round(ret / dd, 4) if dd > 0 else None,
        'rejected': res.get('rejected'),
        'slots': res.get('slots'),
        'side_cap': res.get('side_cap'),
        'dollar_metrics': res.get('dollar_metrics'),
        'trade_r_stats': tr,
        'exit_reasons': reasons,
        'monthly': monthly,
        'data_errors': res.get('data_errors') or [],
    }


def run_case(panel_trades, candles, *, correlation_limit=None,
             same_side=None):
    rows = _combine(None, panel_trades)
    rows.sort(key=lambda t: (pd.Timestamp(t['entry_dt']), t['pair'],
                             str(t.get('strategy', ''))))
    res = ps.simulate(
        rows,
        start_equity=START_EQUITY,
        risk_pct=RISK_PCT,
        max_open=MAX_OPEN,
        leverage=LEVERAGE,
        max_total_stop_risk_pct=MAX_TOTAL_STOP_RISK_PCT,
        max_margin_per_trade_pct=MAX_MARGIN_PER_TRADE_PCT,
        min_notional=MIN_NOTIONAL,
        same_side=same_side,
        block_same_pair=True,
        candles=candles,
        max_drawdown_percent=0.0,
        daily_loss_limit_percent=0.0,
        bar_seconds=BAR_SECONDS,
        require_complete_data=True,
        correlation_limit=correlation_limit,
        correlation_window=CORRELATION_WINDOW,
    )
    return summarize(res), res


def portfolio_gate(base, cand):
    b_ret = float(base.get('return_pct', 0.0))
    c_ret = float(cand.get('return_pct', 0.0))
    b_dd = float(base.get('max_drawdown_pct', 0.0))
    c_dd = float(cand.get('max_drawdown_pct', 0.0))
    retention = (c_ret >= 0.90 * b_ret) if b_ret > 0 else (c_ret > b_ret)
    ratio_ok = (b_dd > 0 and c_dd > 0
                and (c_ret / c_dd) > (b_ret / b_dd))
    return {
        'validation_ok': bool(cand.get('validation_ok')),
        'maxdd_reduction_ge_0_10pp': bool(c_dd <= b_dd - 0.10),
        'return_retention': bool(retention),
        'return_over_dd_improves': bool(ratio_ok),
    }


def _summary_for_evidence(base, cand, base_raw, cand_raw):
    """Keep compact fields; full equity curves stay out of committed JSON."""
    return {
        'baseline': base,
        'candidate': cand,
        'gate': portfolio_gate(base, cand),
        'baseline_rejected': base_raw.get('rejected'),
        'candidate_rejected': cand_raw.get('rejected'),
    }


def run_trials(c730, cunseen, log=print):
    parity = vb.parity_checks(c730, cunseen, log=log)
    audit730 = vb.audit_context(c730, '730d', vb.PAIRS20)
    audit_un = vb.audit_context(cunseen, 'unseen', vb.PAIRS20)
    log('audits ok', audit730['all_funding_ok'], audit_un['all_funding_ok'])

    streams = build_panel_streams(c730, cunseen, log=log)
    candles730 = build_candles(c730)
    candles_un = build_candles(cunseen)
    candles_by_panel = {'dev': candles730, 'holdout': candles730,
                        'unseen': candles_un}

    trials = {}
    specs = {
        'V21-T3': {'overlay': 'correlation_limit=0.8, correlation_window=30',
                   'kwargs': {'correlation_limit': CORRELATION_LIMIT}},
        'V21-T4': {'overlay': 'same_side=1', 'kwargs': {'same_side': SAME_SIDE_T4}},
    }
    stage_order = ['dev', 'holdout', 'unseen']
    for tid in ('V21-T3', 'V21-T4'):
        item = {
            'trial_id': tid,
            'rule': ('combined c2_ft + vol_funding 20-pair book; '
                     + specs[tid]['overlay']),
            'spec': specs[tid],
            'stages': {s: None for s in stage_order},
            'gates': {},
            'verdict': None,
        }
        for stage in stage_order:
            pt = streams[stage]
            cand_sum, cand_raw = run_case(pt, candles_by_panel[stage],
                                          **specs[tid]['kwargs'])
            base_sum, base_raw = run_case(pt, candles_by_panel[stage],
                                          correlation_limit=None,
                                          same_side=None)
            item['stages'][stage] = _summary_for_evidence(
                base_sum, cand_sum, base_raw, cand_raw)
            g = item['stages'][stage]['gate']
            passed = all(g.values())
            item['gates'][f'{stage}_passed'] = bool(passed)
            log(tid, stage, 'base', {k: base_sum[k] for k in
                                     ('closed', 'return_pct', 'max_drawdown_pct',
                                      'validation_ok')},
                'cand', {k: cand_sum[k] for k in
                         ('closed', 'return_pct', 'max_drawdown_pct',
                          'validation_ok')}, 'gate', g)
            if not passed:
                item['verdict'] = ('REJECTED_AT_DEV' if stage == 'dev' else
                                   'REJECTED_AT_HOLDOUT' if stage == 'holdout'
                                   else 'REJECTED_AT_UNSEEN')
                break
        else:
            item['verdict'] = 'PASS_PORTFOLIO_CANDIDATE'
        trials[tid] = item

    out = {
        'tool': 'tools/v21_portfolio.py',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'preregistration': 'research/external_tech/evidence/v21/V21_PREREGISTRATION.md',
        'parameters': {
            'start_equity': START_EQUITY, 'risk_pct': RISK_PCT,
            'max_open': MAX_OPEN, 'leverage': LEVERAGE,
            'max_total_stop_risk_pct': MAX_TOTAL_STOP_RISK_PCT,
            'max_margin_per_trade_pct': MAX_MARGIN_PER_TRADE_PCT,
            'min_notional': MIN_NOTIONAL, 'block_same_pair': True,
            'default_same_side_cap': 3, 'max_drawdown_percent': 0.0,
            'daily_loss_limit_percent': 0.0, 'bar_seconds': BAR_SECONDS,
            'require_complete_data': True,
            'correlation_limit': CORRELATION_LIMIT,
            'correlation_window': CORRELATION_WINDOW,
            'same_side_t4': SAME_SIDE_T4,
            'panels': {
                'dev': [str(vb.DEV_START), str(vb.HOLD_START) + ')'],
                'holdout': [str(vb.HOLD_START), 'end of 730d cache'],
                'unseen': 'all 20 pairs, pre-2024-12-14',
            },
        },
        'data': {
            '730d': {'pairs': len(vb.PAIRS20),
                     'all_funding_ok': audit730['all_funding_ok']},
            'unseen': {'pairs': len(vb.PAIRS20),
                       'all_funding_ok': audit_un['all_funding_ok'],
                       'overlap_bars': audit_un['overlap_bars']},
        },
        'adapter_validation': parity,
        'stream_sizes': {
            s: {b: len(v) for b, v in streams[s].items()} for s in stage_order
        },
        'trials': trials,
    }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    c730 = vb.load_730d_context(vb.PAIRS20)
    cunseen = vb.load_unseen_context(vb.PAIRS20)
    out = run_trials(c730, cunseen)
    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    print('written', args.json)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
