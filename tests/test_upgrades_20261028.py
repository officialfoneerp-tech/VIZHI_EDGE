"""2026-10-28 upgrades: transient startup errors, setup-bar RVOL metadata."""
import inspect
import threading
import unittest
from unittest import mock

import ccxt

from core import supply_demand, supply_demand_pro
from core import user_runtime
from core.user_runtime import STARTUP_TRANSIENT_RETRIES, UserRuntime


def _runtime(error):
    rt = UserRuntime.__new__(UserRuntime)
    rt.user_id, rt.credentialless = 1, False
    rt.startup_preflight_complete, rt.startup_transient_failures = False, 0
    rt.health_status = 'READY'
    rt.paper = False          # a real-money runtime: the startup check applies
    rt.safe_calls = []
    rt._trigger_safe_mode = lambda reason, msg, notifier, db: rt.safe_calls.append(reason)

    def orphans(db):
        if rt.error is not None:
            raise rt.error
        return [], []
    rt.error = error
    rt._account_orphans = orphans
    # The orphan handler gained a `foreign=` argument (rows executed on a
    # DIFFERENT venue are set aside, not reported as orphans). The stub takes
    # any keyword so the test keeps exercising what it was written for - the
    # transient-retry contract - without pinning the handler's signature.
    rt._act_on_orphans = lambda *a, **k: None
    return rt


class StartupTransientErrors(unittest.TestCase):
    def test_rate_limit_is_retried_not_latched(self):
        rt = _runtime(ccxt.DDoSProtection('429 Too Many Requests'))
        rt.reconcile_startup(db=None)
        self.assertEqual(rt.safe_calls, [])
        self.assertFalse(rt.startup_preflight_complete)        # entries stay held
        rt.error = None                                        # next cycle the exchange answers
        rt.reconcile_startup(db=None)
        self.assertTrue(rt.startup_preflight_complete)
        self.assertEqual(rt.safe_calls, [])

    def test_persistent_network_failure_latches_safe(self):
        rt = _runtime(ccxt.NetworkError('timeout'))
        for _ in range(STARTUP_TRANSIENT_RETRIES):
            rt.reconcile_startup(db=None)
        self.assertEqual(rt.safe_calls, [])
        rt.reconcile_startup(db=None)
        self.assertEqual(rt.safe_calls, ['EXCHANGE_API_ERROR'])
        self.assertFalse(rt.startup_preflight_complete)

    def test_non_network_error_latches_at_once(self):
        rt = _runtime(ccxt.AuthenticationError('bad key'))
        rt.reconcile_startup(db=None)
        self.assertEqual(rt.safe_calls, ['EXCHANGE_API_ERROR'])


class SetupBarRvolKept(unittest.TestCase):
    def test_entry_paths_keep_strategy_rvol(self):
        for fn in (supply_demand.run_live, supply_demand.run_paper, supply_demand_pro.run_paper):
            src = inspect.getsource(fn)
            self.assertIn("if sig.get('rvol') is None:", src, fn.__qualname__)

