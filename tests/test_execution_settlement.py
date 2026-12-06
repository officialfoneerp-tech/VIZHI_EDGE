from decimal import Decimal
import pytest

from core.execution_settlement import (Execution, IncompleteSettlement,
                                       executions, funding_events,
                                       require_funding, summarize)


def _fill(eid, oid, ts, side, qty, price, fee, quote='USDT'):
    return {'id': eid, 'order': oid, 'timestamp': ts, 'side': side,
            'amount': qty, 'price': price,
            'fee': {'cost': fee, 'currency': quote},
            'info': {'qty': qty, 'price': price}}


def test_summarize_uses_all_fills_and_actual_fees():
    fills = executions([
        _fill('1', 'entry', 10, 'buy', '2', '100', '0.1'),
        _fill('2', 'exit', 20, 'sell', '1', '110', '0.1'),
        _fill('3', 'exit', 21, 'sell', '1', '95', '0.1'),
    ], {'entry', 'exit'}, 'USDT')
    px, gross, fees, opened, closed = summarize(fills, 'LONG')
    assert px == Decimal(102.5)
    assert gross == Decimal(5)
    assert fees == Decimal('0.3')
    assert (opened, closed) == (10, 21)


def test_unassigned_or_incomplete_fill_is_rejected():
    rows = [_fill('1', 'other', 10, 'buy', '1', '100', '0.1')]
    assert executions(rows, {'entry'}, 'USDT') == []
    bad = _fill('1', 'entry', 10, 'buy', '1', '100', '0.1')
    bad.pop('side')
    with pytest.raises(IncompleteSettlement):
        executions([bad], {'entry'}, 'USDT')


def test_non_settlement_currency_fee_is_rejected():
    row = _fill('1', 'entry', 10, 'buy', '1', '100', '0.1', quote='BNB')
    with pytest.raises(IncompleteSettlement):
        executions([row], {'entry'}, 'USDT')


def test_open_and_close_quantities_must_reconcile():
    fills = executions([
        _fill('1', 'entry', 10, 'buy', '2', '100', '0.1'),
        _fill('2', 'exit', 20, 'sell', '1', '110', '0.1'),
    ], {'entry', 'exit'}, 'USDT')
    with pytest.raises(IncompleteSettlement):
        summarize(fills, 'LONG')


def test_funding_events_scope_symbol_time_and_currency():
    rows = [
        {'id': 'f1', 'symbol': 'BTC/USDT', 'timestamp': 15, 'currency': 'USDT',
         'amount': -3, 'info': {'income': '-3'}},
        {'id': 'f2', 'symbol': 'ETH/USDT', 'timestamp': 16, 'currency': 'USDT',
         'amount': -9, 'info': {'income': '-9'}},
    ]
    cash = funding_events(rows, 'BTC/USDT', 10, 20, 'USDT')
    assert cash == {'f1': (15, Decimal('-3'))}


def test_scheduled_funding_requires_exactly_one_cash_posting():
    fills = [Execution('1', 'e', 10, 'buy', Decimal(1), Decimal(100), Decimal(0))]
    schedule = [{'timestamp': 15, 'fundingRate': '0.001'}]
    with pytest.raises(IncompleteSettlement):
        require_funding(schedule, {}, fills, 'LONG', 10, 20)
    require_funding(schedule, {'f': (15, Decimal('-1'))}, fills, 'LONG', 10, 20)
