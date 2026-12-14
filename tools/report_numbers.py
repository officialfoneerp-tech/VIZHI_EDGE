#!/usr/bin/env python3
"""Print every number the final reports cite, from the committed evidence.

Usage: .venv/bin/python tools/report_numbers.py
No numbers are typed by hand: if a report disagrees with this output, the
report is wrong.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
E = ROOT / 'research/external_tech/evidence/strategy'


def _load(name):
    p = E / name
    return json.loads(p.read_text()) if p.exists() else None


def fmt(m, keys=('n', 'win', 'exp', 'pf', 'maxdd', 'tot')):
    if not m:
        return 'none'
    return ' '.join(f'{k}={m.get(k):.3f}' if isinstance(m.get(k), float)
                    else f'{k}={m.get(k)}' for k in keys if k in m)


def main():
    print('== crypto baselines (regenerated, complete funding) ==')
    for w in ('30d', '90d', '180d', '365d', '730d'):
        d = _load(f'win{w[1:] if w.endswith("d") else w}.json') or \
            _load({'30d': 'win30.json', '90d': 'win90.json',
                   '180d': 'win180.json', '365d': 'win365.json',
                   '730d': 'win730.json'}[w])
        if not d:
            print(f'{w}: pending')
            continue
        print(f'-- {w}: venue={d["venue"]} pairs={len(d["data"])} '
              f'ok={d["validation_ok"]} '
              f'funding_err={len(d["funding_errors"])}')
        for name, s in d['strategies'].items():
            print(f'   {name:22} {fmt(s["pooled"])}')
    print('\n== C2 variants ==')
    for fn, vname in (('c2.json', None), ('c2_variants.json', 'baseline'),
                      ('c2_variants.json', 'funding_tailwind'),
                      ('c2_variants.json', 'trail_1.5'),
                      ('c2_variants.json', 'funding_trail'),
                      ('c2_short_only.json', 'funding_short_only')):
        d = _load(fn)
        if not d:
            continue
        if vname is None:
            for w in ('30d', '90d', '365d'):
                print(f'   c2 replay {w:5} {fmt(d["windows"][w]["metrics"])}')
            continue
        v = d['variants'][vname]
        print(f'-- {vname}')
        for w in ('30d', '90d', '180d', '365d', '730d'):
            mc = v['windows'][w]['monte_carlo'] or {}
            print(f'   {w:5} {fmt(v["windows"][w]["metrics"])} '
                  f'P(E<=0)={mc.get("prob_exp_le_0")} '
                  f'DD95={mc.get("dd_p95")}')
        o = v['oos_365_vs_last90']
        print(f'   IS90-free holdout: in_sample {fmt(o["in_sample"])} | '
              f'out_of_sample {fmt(o["out_of_sample"])}')
    print('\n== Adaptive variants ==')
    d = _load('adaptive_variants_365.json')
    if d:
        for vname, v in d['variants'].items():
            print(f'-- {vname}: pooled {fmt(v["pooled"])}')
            o = v['oos']
            print(f'   IS {fmt(o["in_sample"])} | OOS {fmt(o["out_of_sample"])}')
            print(f'   folds: {[(f["fold"], f["n"], f["exp"]) for f in v["folds"]]}')
            mc = v['monte_carlo'] or {}
            print(f'   MC P(E<=0)={mc.get("prob_exp_le_0")} dd95={mc.get("dd_p95")}')
            print(f'   monthly positive={v["monthly"].get("positive_share")} '
                  f'months={v["monthly"].get("months")}')
    else:
        print('pending')
    print('\n== Gold qualification ==')
    d = _load('gold_qualification.json')
    if d:
        for k, v in d['instruments'].items():
            print(f'   {k:26} exec={fmt(v["executable"])} '
                  f'fund_unknown={v["funding_unknown_trades"]} '
                  f'2x={v["doubled_cost"].get("exp")}')
    print('\n== Feature conditioning ==')
    for st in ('supply_demand_v1', 'supply_demand_v2',
               'supply_demand_unified', 'adaptive_pro', 'c2'):
        d = _load(f'features_{st}_365.json')
        if d:
            print(f'   {st:22} base={d["baseline"]["all"]["exp"]:+.3f} '
                  f'OOS={d["baseline"]["oos"]["exp"]:+.3f} '
                  f'combos=' + ', '.join(
                      f'{k}:{c["all"].get("exp")}' for k, c in
                      d['combinations'].items()) +
                  f' sig={sum(1 for t in d["tests"] if t["q"] < 0.1)}')


if __name__ == '__main__':
    main()
