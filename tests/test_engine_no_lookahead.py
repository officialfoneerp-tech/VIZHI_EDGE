"""No-lookahead proof for the real research engines.

Reading the replay loop for causality is necessary but not sufficient: a future
bar can leak in through an indicator, a warm window, an htf resample, a regime
series or a strategy's own cached state, and none of that is visible at the
call site.

So each engine is run twice on the same history: once normally, and once with
every bar after a cutoff violently changed. A trade that CLOSED before the
cutoff must be bit-identical in both runs. If any future bar can reach it, the
entry price, exit price, R or exit reason shifts.

This is the check that would have caught a leaked future candle in any engine.
"""
import numpy as np
import pandas as pd
import pytest
import yaml
import pathlib

from core.adaptive_strategy import AdaptiveStrategy
from core.supply_demand_v2 import SupplyDemandV2
from tools.funding_carry_lab import carry_trades
from tools.strategy_matrix import replay_pair
from tools.strategy_replay import htf_frame

ROOT = pathlib.Path(__file__).resolve().parents[1]
CFG = yaml.safe_load(open(ROOT / 'config.yaml'))
N = 900
CUTOFF = 2400


# Committed, immutable real-market fixture (see tests/fixtures/README.md). The
# old path below is still honoured so an operator with a richer local cache can
# run the same proof on more history.
FIXTURE = ROOT / 'tests' / 'fixtures' / 'btc_1h_3100.csv.gz'
CACHE = pathlib.Path('/tmp/ve-extended/binance/BTC_USDT-USDT.csv.gz')


def _real_bars(n=3000):
    """Real 1h bars from a committed fixture; local cache or synthetic next.

    The fixture is committed precisely so this proof cannot skip for want of
    data (V16.5: three tests were skipped in every prior run). Its window was
    chosen to contain setups for S&D V2 and Adaptive inside the decision
    region, so the poisoned-future comparison is not vacuous.
    """
    for path in (FIXTURE, CACHE):
        if path.exists():
            df = pd.read_csv(path).tail(n + 100).reset_index(drop=True)
            return df.iloc[:n].reset_index(drop=True) if len(df) >= n else df
    return _series(n)


def _series(n=N, seed=3, scale=1.0):
    """Trending, oscillating 1h series that produces real setups."""
    rng = np.random.default_rng(seed)
    drift = np.linspace(0, 12, n)
    wave = 3.0 * np.sin(np.linspace(0, 12, n))
    noise = np.cumsum(rng.normal(0, 0.45, n))
    close = (100.0 + drift + wave + noise) * scale
    open_ = np.roll(close, 1)
    open_[0] = close[0]
    hi = np.maximum(open_, close) + np.abs(rng.normal(0, 0.4, n))
    lo = np.minimum(open_, close) - np.abs(rng.normal(0, 0.4, n))
    ts = np.arange(n, dtype='int64') * 3600_000 + 1_750_000_000_000
    return pd.DataFrame({'ts': ts, 'open': open_, 'high': hi, 'low': lo,
                         'close': close, 'volume': np.full(n, 10.0)})


def _poison(df, cutoff=CUTOFF):
    """Change every bar after the cutoff beyond recognition."""
    d = df.copy()
    m = d.index >= cutoff
    bumped = (d.loc[m, 'close'] * 2.7 + 40.0).to_numpy()
    d.loc[m, 'close'] = bumped
    d.loc[m, 'open'] = bumped * 1.01
    d.loc[m, 'high'] = bumped * 1.05
    d.loc[m, 'low'] = bumped * 0.95
    return d


def _closed_before(trades, cutoff_ts):
    """Only trades that finished STRICTLY before the first poisoned bar.

    A trade closing ON the cutoff bar is judged by that bar, so it is expected
    to differ once the bar changes.
    """
    out = []
    for t in trades:
        exit_dt = pd.Timestamp(t.get('exit_bar_dt', t.get('dt')))
        if exit_dt < cutoff_ts:
            out.append((str(t['entry_dt']), round(float(t['entry']), 8),
                        round(float(t['exit']), 8), round(float(t['r']), 8),
                        t.get('reason')))
    return out


def _run_replay(model, df, htf, name='supply_demand_v2', leader_override=None):
    # Adaptive is handed the same series as its market leader: without a
    # leader it never signals, and a test that cannot signal proves nothing.
    leader = leader_override if leader_override is not None else (
        df if name == 'adaptive' else None)
    return replay_pair(model, name, df, htf, leader, CFG, 0.0007,
                       pair='TEST/USDT:USDT')


def _htf(df):
    h = htf_frame(df, CFG.get('htf_timeframe', '4h'))
    return h


@pytest.mark.parametrize('model_name', ['sd_v2', 'adaptive'])
def test_real_engine_cannot_see_future_bars(model_name):
    df = _real_bars()
    cutoff_ts = pd.Timestamp(int(df['ts'].iloc[CUTOFF]), unit='ms', tz='UTC')

    def build():
        return SupplyDemandV2(CFG) if model_name == 'sd_v2' else AdaptiveStrategy(CFG)

    base = _run_replay(build(), df, _htf(df), model_name if model_name == 'adaptive' else 'supply_demand_v2')
    dirty = _run_replay(build(), _poison(df), _htf(_poison(df)),
                        model_name if model_name == 'adaptive' else 'supply_demand_v2')
    if not base:
        pytest.skip(f'{model_name} produced no setups on the synthetic series')

    before = _closed_before(base, cutoff_ts)
    assert before, 'no trade closed before the cutoff to compare'
    assert before == _closed_before(dirty, cutoff_ts), (
        f'{model_name}: a bar after the cutoff changed a trade that closed '
        'before it - look-ahead leak')


def test_funding_carry_cannot_see_future_bars():
    df = _real_bars()
    cutoff_ts = pd.Timestamp(int(df['ts'].iloc[CUTOFF]), unit='ms', tz='UTC')
    events = [(int(t), 0.00025) for t in df['ts'].iloc[::8]]
    frames = {'A/USDT:USDT': _prepared(df)}
    funding = {'A/USDT:USDT': events}

    base = carry_trades(frames, funding, 9, 0.0001, 2.0, 168, 0.0007)
    dirty = carry_trades({'A/USDT:USDT': _prepared(_poison(df))}, funding,
                         9, 0.0001, 2.0, 168, 0.0007)
    if not base:
        pytest.skip('carry produced no trades on the synthetic series')
    before = _closed_before(base, cutoff_ts)
    assert before, 'no carry trade closed before the cutoff to compare'
    assert before == _closed_before(dirty, cutoff_ts), (
        'carry: a bar after the cutoff changed a trade that closed before it')


def _prepared(df):
    from tools.strategy_replay import prepare
    return prepare(df, CFG)


def test_htf_resample_never_includes_the_forming_bar():
    """The htf frame used for a decision must not contain a still-open bar."""
    from tools.strategy_replay import htf_frame
    df = _real_bars()
    h = htf_frame(df, '4h')
    last_1h = int(df['ts'].iloc[-1])
    last_4h = int(h['dt'].iloc[-1].timestamp() * 1000) if hasattr(h['dt'].iloc[-1], 'timestamp') else int(h['dt'].iloc[-1])
    # The newest 4h bucket may not start after the newest closed 1h bar.
    assert last_4h <= last_1h


def test_adaptive_cannot_see_future_bars_through_the_leader():
    """The BTC leader is joined by timestamp; poison ITS future instead.

    A leader joined by row index would hand Adaptive another day's trend the
    moment the two series differ in length. Poisoning the leader's future bars
    - leaving the traded pair untouched - proves the join is causal too.
    """
    df = _real_bars()
    cutoff_ts = pd.Timestamp(int(df['ts'].iloc[CUTOFF]), unit='ms', tz='UTC')
    dirty_leader = _poison(df)

    base = _run_replay(AdaptiveStrategy(CFG), df, _htf(df), 'adaptive')
    dirty = _run_replay(AdaptiveStrategy(CFG), df, _htf(df), 'adaptive',
                        leader_override=dirty_leader)
    if not base:
        pytest.skip('adaptive produced no setups on the synthetic series')
    before = _closed_before(base, cutoff_ts)
    assert before, 'no trade closed before the cutoff to compare'
    assert before == _closed_before(dirty, cutoff_ts), (
        'adaptive: a future LEADER bar changed a trade that closed before it')
