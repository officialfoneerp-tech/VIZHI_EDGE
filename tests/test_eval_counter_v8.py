"""V9: evaluation counting must not count the downloaded dataset."""
from core.eval_counter import EvalCounter


def test_500_downloaded_20_evaluated_reports_exactly_20():
    market = {f'P{i}/USDT': {'df': i, 'price': i} for i in range(500)}
    seen = set()
    wrapped = EvalCounter(market, seen)
    assert seen == set()                     # downloading is not evaluation
    for i in range(20):
        wrapped[f'P{i}/USDT']['df']
    assert len(seen) == 20
    assert seen == {f'P{i}/USDT' for i in range(20)}


def test_membership_and_iteration_are_not_evaluations():
    market = {'A/USDT': {'df': 1}, 'B/USDT': {'df': 2}}
    seen = set()
    wrapped = EvalCounter(market, seen)
    assert 'A/USDT' in wrapped               # membership check
    for pair in wrapped:                     # key iteration
        pass
    for pair, _m in wrapped.items():         # dataset iteration alone
        pass
    assert seen == set()


def test_access_through_get_and_value_reads_counts_once():
    market = {'A/USDT': {'df': 1}, 'B/USDT': {'df': 2}}
    seen = set()
    wrapped = EvalCounter(market, seen)
    wrapped.get('A/USDT')['df']
    wrapped['A/USDT']['df']
    assert seen == {'A/USDT'}
