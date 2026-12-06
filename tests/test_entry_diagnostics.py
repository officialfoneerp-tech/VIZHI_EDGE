"""Diagnostics must never turn a database fault into SIGNAL_STARVATION."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import entry_diagnostics as ed  # noqa: E402


class _BrokenDB:
    def get_meta(self, key):
        return None

    def set_meta(self, key, value):
        pass

    def get_session(self):
        raise RuntimeError('database is down')

    class Session:
        @staticmethod
        def remove():
            pass


class _EmptyDB:
    def get_meta(self, key):
        return None

    def set_meta(self, key, value):
        pass

    def get_session(self):
        return self

    def query(self, *args, **kwargs):
        return self

    def filter(self, *args, **kwargs):
        return self

    def count(self):
        return 0

    def all(self):
        return []

    class Session:
        @staticmethod
        def remove():
            pass


def test_failed_signal_read_is_unverified_not_starvation():
    out = ed.diagnose(_BrokenDB(), 1, 'adaptive')
    assert out['verdict'] == ed.UNKNOWN
    assert out['data_complete'] is False
    assert out['read_errors']
    assert out['verdict'] != ed.STARVATION


def test_successful_empty_read_is_starvation():
    out = ed.diagnose(_EmptyDB(), 1, 'adaptive')
    assert out['verdict'] == ed.STARVATION
    assert out['data_complete'] is True
    assert out['read_errors'] == []


def test_classify_never_starves_on_none_or_error():
    assert ed.classify({}, None, None, None, None) == ed.UNKNOWN
    assert ed.classify({}, 0, 0, 0, 0, read_errors=['trades: down']) == ed.UNKNOWN


class _BrokenMetaDB(_EmptyDB):
    def get_meta(self, key):
        raise RuntimeError('meta read failed')


def test_failed_block_read_is_unverified():
    out = ed.diagnose(_BrokenMetaDB(), 1, 'adaptive')
    assert out['verdict'] == ed.UNKNOWN
    assert out['data_complete'] is False
    assert any('entry_blocks' in e for e in out['read_errors'])
