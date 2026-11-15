"""2026-10-28 upgrades: transient startup errors, setup-bar RVOL metadata, AI report retry."""
import inspect
import threading
import unittest
from unittest import mock

import ccxt

from core import ai_analyst, supply_demand, supply_demand_pro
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
    rt._act_on_orphans = lambda *a: None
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


class _Inline:
    def __init__(self, target, daemon=None):
        self.target = target

    def start(self):
        self.target()


class AiReportRetry(unittest.TestCase):
    def test_retries_then_sends(self):
        calls = {'n': 0}

        def flaky(db):
            calls['n'] += 1
            if calls['n'] < 3:
                raise RuntimeError('503 UNAVAILABLE')
            return 'report body'
        notifier = mock.Mock()
        with mock.patch.object(ai_analyst, 'generate_insights', flaky), \
             mock.patch.object(ai_analyst, 'AI_REPORT_RETRY_S', 0), \
             mock.patch.object(ai_analyst.threading, 'Thread', _Inline):
            ai_analyst.trigger_ai_report_background(None, notifier)
        self.assertEqual(calls['n'], 3)
        notifier.send_message.assert_called_once()
        self.assertIn('report body', notifier.send_message.call_args[0][0])

    def test_gives_up_after_last_attempt(self):
        notifier = mock.Mock()
        with mock.patch.object(ai_analyst, 'generate_insights', side_effect=RuntimeError('503')), \
             mock.patch.object(ai_analyst, 'AI_REPORT_RETRY_S', 0), \
             mock.patch.object(ai_analyst.threading, 'Thread', _Inline):
            ai_analyst.trigger_ai_report_background(None, notifier)
        notifier.send_message.assert_called_once()
        self.assertIn('failed', notifier.send_message.call_args[0][0])


if __name__ == '__main__':
    unittest.main()
