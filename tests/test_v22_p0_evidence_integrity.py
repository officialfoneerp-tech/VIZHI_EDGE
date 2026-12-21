"""V22 P0-3/P0-5: staging evidence labels and mark observability.

Staging is Binance Futures testnet operations/smoke-test evidence only (V22
D-V22-03 Option A).  Open positions must show a real mark or an explicit
unavailable reason, and an explicitly unavailable valuation must never be
reported as financially complete.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import funding_summary as fsum  # noqa: E402
from database.db_handler import DBHandler  # noqa: E402
from tools import daily_paper_report as dpr  # noqa: E402
from tools import paper_report_collector as coll  # noqa: E402


def _staging_db(path):
    h = DBHandler(f'sqlite:///{path}')
    uid = h.create_user('v22@test.local', 'password-a1', 'V')['user_id']
    h.update_user_settings(uid, paper_mode=True, strategy_mode='adaptive',
                           bot_enabled=True)
    h.log_trade({'user_id': uid, 'pair': 'XAU/USDT', 'side': 'SHORT',
                 'entry_price': 3700.0, 'amount': 0.01, 'stop_loss': 3800.0,
                 'take_profit': 3500.0, 'strategy': 'gold_oil',
                 'is_paper': True, 'status': 'OPEN', 'exchange': 'binance'})
    h.Session.remove()
    return uid


def test_open_position_without_mark_is_explicitly_unavailable(tmp_path):
    db = tmp_path / 's.db'
    uid = _staging_db(db)
    h = DBHandler(f'sqlite:///{db}')
    doc = fsum.book_financials(h, uid, 'gold_oil', 1000.0, marks={})
    assert doc['valuation'] == 'unavailable'
    assert doc['unrealised_pnl'] is None
    assert doc['equity_mtm'] is None
    pos = doc['open_book'][0]
    assert pos['mark_status'] == 'unavailable'
    assert pos['mark_price'] is None
    assert pos['unavailable_reason'] == 'no mark supplied'
    assert doc['unavailable_reasons'][0]['pair'] == 'XAU/USDT'
    assert doc['mark_status'] == 'unavailable'


def test_open_position_with_mark_records_mark_provenance(tmp_path):
    db = tmp_path / 's.db'
    uid = _staging_db(db)
    h = DBHandler(f'sqlite:///{db}')
    doc = fsum.book_financials(
        h, uid, 'gold_oil', 1000.0,
        marks={('binance-usdm', 'XAU/USDT'): 3600.0})
    pos = doc['open_book'][0]
    assert pos['mark_status'] == 'ok'
    assert pos['mark_price'] == pytest.approx(3600.0)
    assert pos['mark_source'] == 'venue:binance-usdm'
    assert pos['unavailable_reason'] is None
    assert doc['unavailable_reasons'] == []
    assert doc['unrealised_pnl'] == pytest.approx(1.0)


def test_daily_report_labels_staging_and_never_calls_unavailable_complete(tmp_path):
    db = tmp_path / 's.db'
    uid = _staging_db(db)
    rep = dpr.report(str(db), str(tmp_path / 'none.json'),
                     start_equity_by_strategy={'gold_oil': 1000.0})
    book = next(b for b in rep['books']
                if b['source'] == 'staging' and b['strategy'] == 'gold_oil')
    assert book['evidence_class'] == 'staging_ops_testnet_only'
    assert book['strategy_evidence'] is False
    assert book['valuation'] == 'unavailable'
    assert book['open_book'][0]['mark_status'] == 'unavailable'
    assert 'staging' in rep['staging_evidence_policy'].lower()
    fv = rep['financial_validity']
    assert fv['status'] != 'complete'
    assert fv['complete'] is False
    assert fv['valuation_status'] in ('unavailable', 'partial')
    assert fv['explicit_unavailable']
    assert any(r['pair'] == 'XAU/USDT' for r in fv['explicit_unavailable'])
    md = dpr.markdown(rep)
    assert 'ops/testnet-only' in md or 'testnet' in md
    assert 'unavailable: no mark supplied' in md
    assert 'gold_oil' in md


def test_collector_validity_keeps_explicit_unavailable_out_of_complete():
    rep = {'books': [{
        'source': 'staging', 'user_id': 2, 'strategy': 'gold_oil',
        'equity': 1000.0, 'funding': 0.0, 'fees': 0.0,
        'unrealised_pnl': None, 'equity_mtm': None,
        'valuation': 'unavailable',
        'unavailable_reasons': [{'pair': 'XAU/USDT',
                                 'venue': 'binance-usdm',
                                 'reason': 'no mark supplied'}],
    }]}
    verdict = coll.financial_validity(rep)
    assert verdict['status'] != 'complete'
    assert verdict['complete'] is False
    assert verdict['valuation_status'] == 'unavailable'
    assert verdict['explicit_unavailable']
    assert verdict['problems'] == []


def test_collector_validity_marks_unexplained_missing_as_problem():
    rep = {'books': [{
        'source': 'staging', 'user_id': 2, 'strategy': 'gold_oil',
        'equity': 1000.0, 'funding': None, 'fees': 0.0,
        'unrealised_pnl': None, 'equity_mtm': None,
    }]}
    verdict = coll.financial_validity(rep)
    assert verdict['status'] == 'partial'
    assert verdict['complete'] is False
    assert any('funding' in p for p in verdict['problems'])
