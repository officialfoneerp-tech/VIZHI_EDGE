"""Free Pi auditor policy tests — no network, no credentials.

The runner must:
  * use only `free_unlimited` models from the server catalog (never `free`
    credit models, never `premium_only`),
  * keep the auditor's preferred order (GLM 5.3 Flash, DeepSeek V4.1 Flash,
    Particle-1), then any other free-unlimited model,
  * reuse one stable session id instead of minting one per process,
  * respect server retry hints and never treat a zero credit balance as a
    reason to refuse a verified unlimited model.
"""
import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'freepi_audit_tool', ROOT / 'tools' / 'freepi_audit.py')
fa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fa)


CATALOG = {
    'models': [
        {'id': 'particle', 'access': 'free_unlimited',
         'display_name': 'Particle-1'},
        {'id': 'deepseek-v4.1-flash', 'access': 'free_unlimited',
         'display_name': 'DeepSeek V4.1 Flash'},
        {'id': 'glm-5.3-flash', 'access': 'free_unlimited',
         'display_name': 'GLM 5.3 Flash'},
        {'id': 'hy4-flash', 'access': 'free', 'usage_x': '0.2'},
        {'id': 'solar-mini-4', 'access': 'free', 'usage_x': '0.3'},
        {'id': 'deepseek-v4-pro', 'access': 'premium_only', 'usage_x': '5.9'},
        {'id': 'glm-5.4', 'access': 'premium_only', 'usage_x': '9.2'},
        {'id': 'some-unlimited', 'access': 'free_unlimited',
         'display_name': 'Some Unlimited'},
        {'id': 'busy-unlimited', 'access': 'free_unlimited',
         'unavailable': True},
    ]
}


class TestModelSelection:
    def test_only_free_unlimited_models(self):
        rows = fa.free_unlimited_models(CATALOG)
        ids = [r['id'] for r in rows]
        assert 'hy4-flash' not in ids          # free, spends credits
        assert 'deepseek-v4-pro' not in ids     # premium
        assert 'glm-5.4' not in ids
        assert 'busy-unlimited' not in ids      # explicitly unavailable

    def test_preferred_order_is_glm_deepseek_particle(self):
        rows = fa.free_unlimited_models(CATALOG)
        assert [r['id'] for r in rows[:3]] == [
            'glm-5.3-flash', 'deepseek-v4.1-flash', 'particle']

    def test_other_free_unlimited_models_follow(self):
        rows = fa.free_unlimited_models(CATALOG)
        assert 'some-unlimited' in [r['id'] for r in rows]
        assert [r['id'] for r in rows].index('some-unlimited') >= 3

    def test_empty_catalog_is_not_a_credit_fallback(self):
        assert fa.free_unlimited_models({'models': [
            {'id': 'deepseek-v4-pro', 'access': 'premium_only'}]}) == []
        assert fa.free_unlimited_models(None) == []


class TestEnvelope:
    def test_flat_error(self):
        code, msg, retry = fa._envelope(json.dumps(
            {'code': 'hourly_ceiling', 'message': 'busy', 'retry_after': 90}))
        assert (code, msg, retry) == ('hourly_ceiling', 'busy', 90)

    def test_nested_error(self):
        code, msg, _ = fa._envelope(json.dumps(
            {'error': {'code': 'concurrent_session', 'message': '4 slots'}}))
        assert code == 'concurrent_session' and msg == '4 slots'

    def test_plain_text_is_not_fatal(self):
        code, msg, retry = fa._envelope('gateway timeout')
        assert code == 'unknown' and retry is None
        assert 'gateway timeout' in msg


class TestRetryPolicy:
    def test_retry_after_is_honoured(self):
        assert fa._sleep_for({'retry_after': 30}) == 30.0

    def test_missing_hint_uses_default(self):
        assert fa._sleep_for({}, default=90) == 90.0

    def test_wait_is_bounded(self):
        assert fa._sleep_for({'retry_after': 99999}, cap=300) == 300.0
        assert fa._sleep_for({'retry_after': 1}) >= 5.0


class TestStableSession:
    def test_same_id_across_calls(self, tmp_path, monkeypatch):
        monkeypatch.delenv('FREEPI_SESSION_ID', raising=False)
        monkeypatch.setenv('FREEPI_SESSION_FILE', str(tmp_path / 'sess'))
        first = fa.stable_session_id()
        second = fa.stable_session_id()
        assert first == second and len(first) >= 32
        assert oct(os.stat(tmp_path / 'sess').st_mode)[-3:] == '600'

    def test_env_override_wins(self, monkeypatch):
        monkeypatch.setenv('FREEPI_SESSION_ID', 'fixed-session')
        assert fa.stable_session_id() == 'fixed-session'

    def test_provider_uses_the_same_file(self):
        provider = (ROOT / 'tools' / 'freepi_provider.mjs').read_text()
        assert 'vizhi-audit-session' in provider
        assert 'randomUUID()' in provider
        # The random uuid may only appear when creating the file once.
        assert provider.count('randomUUID()') == 1
