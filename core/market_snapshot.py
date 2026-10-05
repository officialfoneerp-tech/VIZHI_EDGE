"""Pair-universe snapshot shared between the engine and the dashboard.

The engine (main.py, tradingbot.service) and the dashboard (wsgi.py,
signaldeck-web) are separate processes, so the dashboard cannot read the
engine's PairManager from memory. Instead the engine publishes a small
snapshot of it into the existing `bot_state` key/value table once per cycle,
next to the heartbeat, and the dashboard reads it back. The engine's
PairManager stays the only source of market data — the web process never
fetches its own copy.

`bot_state.value` is VARCHAR(255), so the snapshot is split into short rows:

    pairs_meta      {"t": iso, "mode": "auto", "eligible": 214, "scanned": 590}
    pairs_top_01    ["BTC/USDT", 64210.5, 1.23, 18234567890.0]
    ...
    pairs_top_10    (top pairs by 24h quote volume; "" when unused)
"""
import json
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

TOP_N = 10
META_KEY = 'pairs_meta'
TOP_KEYS = [f'pairs_top_{i:02d}' for i in range(1, TOP_N + 1)]
_MAX_LEN = 255


def _row(p):
    """Compact row for one pair, or None if it has no usable price."""
    try:
        price = float(p.get('price') or 0)
    except (TypeError, ValueError):
        return None
    if price <= 0 or not p.get('symbol'):
        return None
    row = json.dumps([str(p['symbol']), price,
                      round(float(p.get('change_pct') or 0), 4),
                      round(float(p.get('volume_24h') or 0), 2)],
                     separators=(',', ':'))
    return row if len(row) <= _MAX_LEN else None


def publish_pair_snapshot(db, pair_manager, active_pairs):
    """Engine side. Never raises: a failure here must not touch trading."""
    try:
        active = list(active_pairs or [])
        cache = list(getattr(pair_manager, '_cache', None) or [])
        rejected = pair_manager.get_rejection_log() if hasattr(pair_manager, 'get_rejection_log') else []
        mode = getattr(pair_manager, 'mode', 'auto')
        scanned = len(cache) + len(rejected or []) if mode != 'manual' else len(active)

        # PairManager already ranks its cache by 24h volume, highest first.
        rows = [r for r in (_row(p) for p in active) if r][:TOP_N]
        items = {
            META_KEY: json.dumps({
                't': datetime.now(timezone.utc).isoformat(),
                'mode': mode,
                'eligible': len(active),
                'scanned': scanned,
            }, separators=(',', ':')),
        }
        for i, key in enumerate(TOP_KEYS):
            items[key] = rows[i] if i < len(rows) else ''   # clear rows the universe shrank past
        db.set_meta_many(items)
    except Exception as e:
        logger.warning(f"pair snapshot not published: {e}")


def read_pair_snapshot(db):
    """Dashboard side. Returns None until the engine has published once:

        {'updated_at': iso, 'mode': str, 'eligible': int, 'scanned': int,
         'top': [{'symbol', 'price', 'change_pct', 'volume_24h'}, ...]}
    """
    values = db.get_meta_many([META_KEY] + TOP_KEYS)
    raw_meta = values.get(META_KEY)
    if not raw_meta:
        return None
    try:
        meta = json.loads(raw_meta)
    except ValueError:
        logger.warning("pair snapshot meta row is not valid JSON")
        return None
    top = []
    for key in TOP_KEYS:
        raw = values.get(key)
        if not raw:
            continue
        try:
            sym, price, chg, vol = json.loads(raw)
        except (ValueError, TypeError):
            continue
        top.append({'symbol': sym, 'price': price, 'change_pct': chg, 'volume_24h': vol})
    return {
        'updated_at': meta.get('t'),
        'mode': meta.get('mode'),
        'eligible': int(meta.get('eligible') or 0),
        'scanned': int(meta.get('scanned') or 0),
        'top': top,
    }
