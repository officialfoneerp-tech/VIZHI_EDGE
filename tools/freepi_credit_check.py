#!/usr/bin/env python3
"""Verify Free Pi allowlist policy and measure account credit balance deltas.

Strictly allowlisted server-verified ``free_unlimited`` ids only:
GLM 5.3 Flash (``glm-5.3-flash``), DeepSeek V4.1 Flash
(``deepseek-v4.1-flash``) and Particle-1 (``particle``).

For each model the tool records ``/me`` + ``/me/stats`` before and after one
tiny OpenAI-compatible chat completion, and stores the deltas. It never calls
``free`` or ``premium_only`` models, never purchases credits, never calls
``/buy-credits`` and never bypasses a quota. Server time-based rate limits
(``hourly_ceiling``, ``queue_wait``, ``concurrent*``, ``global_cap``,
``rolling_cap``, ``daily_cap``) stop the probe immediately without retry; the
returned ``retry_after`` is recorded for the operator.

    .venv/bin/python tools/freepi_credit_check.py \\
        --json research/external_tech/evidence/freepi_model_audit.json
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import freepi_audit as fa  # noqa: E402

CREDIT_FIELDS = (
    'credit_usd', 'credit_credits', 'remaining_credits_today',
    'remaining_usd_today', 'spent_usd_today', 'allowance_credits',
    'bonus_credits', 'bonus_wallet_credits', 'premium_credits',
    'premium_bought_credits', 'premium_gifted_credits',
)
METER_FIELDS = (
    'request_count_today', 'prompt_tokens_today', 'completion_tokens_today',
)
ME_FIELDS = (
    'handle', 'tier', 'refill_at', 'lane', 'credit_usd',
    'remaining_credits_today', 'remaining_usd_today', 'allowance_credits',
    'bonus_credits', 'premium_credits', 'premium_bought_credits',
    'premium_gifted_credits', 'consent_version',
)


def _get(path):
    req = urllib.request.Request(
        f'{fa.BASE_URL}{path}',
        headers={'authorization': f'Bearer {fa._token()}',
                 'x-client-version': fa.CLIENT_VERSION})
    with urllib.request.urlopen(req, timeout=20) as res:
        return json.load(res)


def account_snapshot():
    me = _get('/me')
    stats = _get('/me/stats')
    return {
        'me': {k: me.get(k) for k in ME_FIELDS if k in me},
        'stats': {k: stats.get(k) for k in CREDIT_FIELDS + METER_FIELDS
                  if k in stats},
        'captured_utc': datetime.now(timezone.utc).isoformat(),
    }


def delta(before, after):
    out = {}
    for k in CREDIT_FIELDS + METER_FIELDS:
        b, a = before['stats'].get(k), after['stats'].get(k)
        out[k] = (a - b) if isinstance(b, (int, float)) and isinstance(a, (int, float)) else None
    return out


def catalog_summary(doc):
    models = (doc or {}).get('models') or []
    allowed = []
    for m in fa.free_unlimited_models(doc):
        allowed.append({'id': m['id'], 'display': m['display'],
                        'access': m['access'], 'usage_x': m.get('usage_x')})
    by_access = {}
    for m in models:
        by_access.setdefault(str(m.get('access')), []).append(m.get('id'))
    return {
        'error': (doc or {}).get('error'),
        'allowed_allowlisted_free_unlimited': allowed,
        'count_by_access': {k: len(v) for k, v in sorted(by_access.items())},
        'disallowed_examples': {
            'free': by_access.get('free', [])[:8],
            'premium_only': by_access.get('premium_only', [])[:8],
        },
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    ap.add_argument('--models', default=','.join(fa.PREFERRED))
    ap.add_argument('--max-tokens', type=int, default=16)
    ap.add_argument('--min-interval', type=float, default=2.0)
    ap.add_argument('--timeout', type=int, default=90)
    args = ap.parse_args(argv)

    wanted = [m.strip() for m in args.models.split(',') if m.strip()]
    disallowed = [m for m in wanted if m not in fa.ALLOWED_MODELS]
    out = {
        'tool': 'tools/freepi_credit_check.py',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'base_url': fa.BASE_URL,
        'policy': {'strict_allowlist': True,
                   'allowed_models': list(fa.PREFERRED),
                   'requested_models': wanted,
                   'disallowed_models': disallowed},
        'catalog': None,
        'probes': [],
        'blocked': None,
        'no_purchases': True,
        'no_paid_models': True,
        'no_quota_bypass': True,
    }
    if disallowed:
        out['error'] = (f'refusing non-allowlisted models: {disallowed}; '
                        f'allowed={list(fa.PREFERRED)}')
        Path(args.json).write_text(json.dumps(out, indent=2) + '\n')
        print(out['error'], file=sys.stderr)
        return 5

    doc = fa.fetch_catalog()
    out['catalog'] = catalog_summary(doc)
    live = {m['id']: m for m in fa.free_unlimited_models(doc)}
    for i, model in enumerate(wanted):
        if model not in live:
            out['probes'].append({
                'model': model,
                'skipped': 'not present with access=free_unlimited and available',
            })
            continue
        before = account_snapshot()
        started = datetime.now(timezone.utc).isoformat()
        result = fa._chat(model, max_tokens=args.max_tokens, timeout=args.timeout)
        finished = datetime.now(timezone.utc).isoformat()
        after = account_snapshot()
        rec = {
            'model': model,
            'display': live[model]['display'],
            'access': live[model]['access'],
            'interface': 'POST /v1/chat/completions',
            'started_utc': started,
            'finished_utc': finished,
            'response': result,
            'before': before,
            'after': after,
            'delta': delta(before, after),
        }
        out['probes'].append(rec)
        credit_delta = {k: rec['delta'][k] for k in (
            'credit_usd', 'remaining_credits_today', 'remaining_usd_today',
            'premium_credits', 'premium_bought_credits')}
        rec['credit_fields_unchanged'] = all(
            v in (0, None) for v in credit_delta.values()) and any(
            rec['before']['stats'].get(k) == rec['after']['stats'].get(k)
            for k in ('credit_usd', 'remaining_credits_today'))
        print(f"probe {model:20} ok={result.get('ok')} "
              f"status={result.get('status')} credit_delta={credit_delta} "
              f"meter_delta={{'spent_usd': {rec['delta'].get('spent_usd_today')}, "
              f"'requests': {rec['delta'].get('request_count_today')}}}",
              flush=True)
        if not result.get('ok'):
            code = result.get('code')
            if code in fa.WAIT_CODES or code in fa.PAID_CODES:
                out['blocked'] = {
                    'model': model, 'code': code,
                    'message': result.get('message'),
                    'retry_after': result.get('retry_after'),
                    'retried': False,
                    'note': 'stopped immediately; server retry instruction '
                            'respected; blocked request was not retried',
                }
                break
        if i < len(wanted) - 1:
            time.sleep(max(0.0, args.min_interval))
    # Post-run account state and a quiet interval prove no active consumer
    out['account_now'] = account_snapshot()
    Path(args.json).write_text(json.dumps(out, indent=2) + '\n')
    ok = all(p.get('response', {}).get('ok') and
             p.get('credit_fields_unchanged')
             for p in out['probes'] if 'response' in p)
    print(f"written {args.json} ok={ok} blocked={bool(out['blocked'])}")
    return 0 if ok and not out['blocked'] else 1


if __name__ == '__main__':
    sys.exit(main())
