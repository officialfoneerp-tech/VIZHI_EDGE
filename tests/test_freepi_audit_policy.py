"""Free Pi auditor policy tests — no network, no credentials.

The runner must:
  * use only the three server-verified `free_unlimited` allowlist ids below
    (never any other free_unlimited, never `free` credit models, never
    `premium_only`),
  * keep the auditor's preferred order (GLM 5.3 Flash, DeepSeek V4.1 Flash,
    Particle-1), and reject every other id (strict allowlist),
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
        {'id': 'particle', 'access': 'free', 'display_name': 'dup wrong class'},
    ]
}


class TestModelSelection:
    def test_only_three_allowlisted_free_unlimited_models(self):
        rows = fa.free_unlimited_models(CATALOG)
        ids = [r['id'] for r in rows]
        assert ids == ['glm-5.3-flash', 'deepseek-v4.1-flash', 'particle']
        assert 'hy4-flash' not in ids          # free, spends credits
        assert 'deepseek-v4-pro' not in ids     # premium
        assert 'glm-5.4' not in ids
        assert 'some-unlimited' not in ids      # extra free_unlimited rejected
        assert 'busy-unlimited' not in ids      # explicitly unavailable
        assert len(ids) == len(set(ids))        # wrong-class duplicate dropped

    def test_preferred_order_is_glm_deepseek_particle(self):
        rows = fa.free_unlimited_models(CATALOG)
        assert [r['id'] for r in rows] == [
            'glm-5.3-flash', 'deepseek-v4.1-flash', 'particle']

    def test_allowlisted_id_with_wrong_access_or_missing_is_not_selected(self):
        assert fa.free_unlimited_models({'models': [
            {'id': 'particle', 'access': 'free'},
            {'id': 'glm-5.3-flash', 'access': 'premium_only'}]}) == []
        assert fa.free_unlimited_models({'models': [
            {'id': 'particle', 'access': 'free_unlimited',
             'unavailable': True}]}) == []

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

    def test_provider_pickmodels_is_strict_allowlist(self):
        import subprocess
        provider = (ROOT / 'tools' / 'freepi_provider.mjs').resolve().as_uri()
        script = (
            "import {pickModels} from %r;\n"
            "const models = [\n"
            " {id:'particle',access:'free_unlimited'},\n"
            " {id:'glm-5.3-flash',access:'free_unlimited'},\n"
            " {id:'deepseek-v4.1-flash',access:'free_unlimited'},\n"
            " {id:'some-unlimited',access:'free_unlimited'},\n"
            " {id:'hy4-flash',access:'free'},\n"
            " {id:'deepseek-v4-pro',access:'premium_only'},\n"
            " {id:'particle',access:'free'}\n"
            "];\n"
            "console.log(JSON.stringify({\n"
            " all: pickModels(models).map(m=>m.id),\n"
            " only: pickModels(models,'particle').map(m=>m.id),\n"
            " bad: pickModels(models,'hy4-flash'),\n"
            " extra: pickModels(models,'some-unlimited')\n"
            "}));\n" % provider
        )
        out = subprocess.check_output(
            ['node', '--input-type=module', '-e', script], text=True)
        data = json.loads(out)
        assert data['all'] == [
            'glm-5.3-flash', 'deepseek-v4.1-flash', 'particle']
        assert data['only'] == ['particle']
        assert data['bad'] == [] and data['extra'] == []

    def test_chat_refuses_non_allowlisted_model_without_network(self, monkeypatch):
        def boom(*a, **k):
            raise AssertionError('network must not be called')
        monkeypatch.setattr(fa, '_http_json', boom)
        import pytest
        for bad in ('hy4-flash', 'deepseek-v4-pro', 'some-unlimited', None):
            with pytest.raises(ValueError):
                fa._chat(bad)

    def test_main_refuses_disallowed_request_before_any_call(
            self, tmp_path, monkeypatch):
        report = tmp_path / 'wt' / 'R.md'
        (tmp_path / 'wt').mkdir()
        prompt = tmp_path / 'prompt.md'
        prompt.write_text('audit')
        outdir = tmp_path / 'out'
        fake_cli = tmp_path / 'cli.js'
        fake_cli.write_text('// fake')
        monkeypatch.setattr(fa, 'PI_CLI', fake_cli)
        monkeypatch.setattr(fa, 'NODE', sys.executable)
        monkeypatch.setenv('FREEPI_SESSION_ID', 'test-session')
        monkeypatch.setattr(fa, 'fetch_catalog', lambda: CATALOG)
        called = []
        monkeypatch.setattr(fa, '_chat', lambda *a, **k: called.append(a))
        monkeypatch.setattr(fa, '_run', lambda *a, **k: called.append(a))
        rc = fa.main(['--worktree', str(tmp_path / 'wt'),
                      '--prompt-file', str(prompt), '--report', 'R.md',
                      '--outdir', str(outdir), '--round', 'strict',
                      '--models', 'hy4-flash,some-unlimited',
                      '--max-attempts', '3'])
        assert rc == 5 and called == []
        meta = json.loads((outdir / 'strict.meta.json').read_text())
        assert meta['policy'] == {
            'strict_allowlist': True,
            'allowed_models': ['glm-5.3-flash', 'deepseek-v4.1-flash',
                               'particle']}
        assert meta['disallowed_models'] == ['hy4-flash', 'some-unlimited']
        assert meta['candidates'] == [] and meta['attempts'] == []
        assert 'refusing non-allowlisted' in meta['error']


class TestMetaPrivacy:
    """The run meta must never carry the agent transcript (R6-2)."""

    def test_failed_attempt_meta_has_no_transcript(self, tmp_path, monkeypatch):
        import types

        report = tmp_path / 'wt' / 'R.md'
        (tmp_path / 'wt').mkdir()
        prompt = tmp_path / 'prompt.md'
        prompt.write_text('audit')
        outdir = tmp_path / 'out'
        fake_cli = tmp_path / 'cli.js'
        fake_cli.write_text('// fake')

        monkeypatch.setattr(fa, 'PI_CLI', fake_cli)
        monkeypatch.setattr(fa, 'NODE', sys.executable)
        monkeypatch.setattr(fa, 'fetch_catalog', lambda: {'models': [
            {'id': 'glm-5.3-flash', 'access': 'free_unlimited',
             'display_name': 'GLM 5.3 Flash'}]})
        monkeypatch.setattr(fa, '_chat', lambda *a, **k: {
            'ok': False, 'code': 'hourly_ceiling',
            'message': 'spare capacity busy', 'retry_after': 5})

        def fake_run(cmd, cwd, timeout, env, log):
            log.write('agent transcript with repository content')
            return types.SimpleNamespace(returncode=1, stdout='', stderr=''), 1.0

        monkeypatch.setattr(fa, '_run', fake_run)
        rc = fa.main(['--worktree', str(tmp_path / 'wt'),
                      '--prompt-file', str(prompt),
                      '--report', 'R.md', '--outdir', str(outdir),
                      '--round', 't', '--max-attempts', '1', '--sleep', '0'])
        assert rc == 4
        meta = json.loads((outdir / 't.meta.json').read_text())
        attempt = meta['attempts'][0]
        assert 'stdout_tail' not in attempt
        assert attempt['server_message'] == 'spare capacity busy'
        assert attempt['error_code'] == 'hourly_ceiling'
        assert attempt['model'] == 'glm-5.3-flash'
        assert attempt['access'] == 'free_unlimited'
        assert meta['catalog']['free_unlimited'][0]['id'] == 'glm-5.3-flash'
        assert 'model_used' not in meta
        assert meta['blocked']['code'] == 'hourly_ceiling'
        assert meta['blocked']['retried'] is False
