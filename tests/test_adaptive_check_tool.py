"""tools/adaptive_check.py: why Adaptive is not trading - read-only."""
import uuid

import numpy as np
import pandas as pd

from tools import adaptive_check


class _Ex:
    def __init__(self, trend):
        self.trend = trend

    def fetch_ohlcv(self, symbol, tf, limit=200):
        n = limit
        base = np.linspace(100, 100 + self.trend * n, n)
        wig = np.sin(np.arange(n)) * 0.3
        c = base + wig
        return pd.DataFrame({'timestamp': pd.date_range('2026-11-01', periods=n, freq='h'),
                             'open': c, 'high': c + 0.5, 'low': c - 0.5, 'close': c, 'volume': 1.0})


LOG = """2026-11-25 10:00:01,000 [INFO] [user 1][ADAPTIVE] ETH/USDT LONG setup not taken: BTC/USDT trend too weak (ADX 21.4 < 35)
2026-11-25 11:00:01,000 [INFO] [user 1][ADAPTIVE] SOL/USDT SHORT setup not taken: BTC/USDT trend too weak (ADX 19.0 < 35)
2026-11-25 12:00:01,000 [INFO] [user 1][ADAPTIVE] XRP/USDT SHORT setup not taken: against BTC/USDT's direction (LONG)
2026-11-25 12:00:02,000 [INFO] other line
"""


def test_report(env, tmp_path, capsys):
    tag = uuid.uuid4().hex[:8]
    email = f'ad{tag}@test.local'
    uid = env.db.create_user(email, 'password-x1', 'Ad')['user_id']
    env.db.update_user_settings(uid, paper_mode=True, strategy_mode='adaptive', bot_enabled=True)
    env.db.log_action(uid, 'set_strategy', 'switched to adaptive', None)
    env.db.log_action(uid, 'bot_start', None, None)
    (tmp_path / 'bot.log').write_text(LOG)
    cfg = {'adaptive': {'market_filter': {'min_leader_adx': 35}}, 'timeframe': '1h', 'htf_timeframe': '4h'}
    assert adaptive_check.main([], db=env.db, log_path=tmp_path / 'bot.log',
                               exchanges={'binance': _Ex(trend=0.5)}, config=cfg) == 0
    out = capsys.readouterr().out
    assert f'#{uid} ' in out and '@test.local' in out and email not in out
    assert 'Pro NO - Adaptive opens nothing [blocked: not Pro]' in out           # a user, not an admin
    switched = next(l for l in out.splitlines() if 'on Adaptive since' in l)
    assert 'before the audit log' not in switched and 'bot last started -' not in switched
    assert '2x BTC/USDT trend too weak (ADX # < #)' in out
    assert "1x against BTC/USDT's direction (LONG)" in out
    assert 'turned away (engine log): 3' in out
    line = next(l for l in out.splitlines() if l.startswith('  binance:'))
    assert 'needs 35' in line and '7-day direction LONG' in line


def test_a_strong_trend_reads_open_and_a_flat_one_closed():
    cfg = {'adaptive': {'market_filter': {'min_leader_adx': 35}}}
    adx, direction, need = adaptive_check.leader_reading(_Ex(trend=0.5), cfg)
    assert adx >= need and direction == 'LONG'
    adx, _d, need = adaptive_check.leader_reading(_Ex(trend=0.0), cfg)
    assert adx < need
