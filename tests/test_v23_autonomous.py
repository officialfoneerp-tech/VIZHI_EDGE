"""V23 autonomous research mode tests: native CLI driver, privacy/sandbox,
credit guard, runner validation/auto-reject and fresh-data spec."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tools'))
from tools import freepi_native as fn  # noqa: E402
from tools import vizhi_autonomous_runner as runner  # noqa: E402


def test_native_allowlist_and_bwrap_privacy(tmp_path, monkeypatch):
    wd = tmp_path / 'work'; wd.mkdir()
    rh = tmp_path / 'home'
    cmd = fn.build_bwrap_command(wd, rh, fn.PRIMARY_MODEL,
                                 {'fresh': str(tmp_path / 'data')})
    assert cmd[0] == fn.BWRAP
    assert '--clearenv' in cmd and '--unshare-pid' in cmd
    assert '--tmpfs' in cmd and '/home' in cmd and '/tmp' in cmd
    assert '/usr/bin/free-pi-cli' in cmd
    assert fn.PRIMARY_MODEL in cmd and '--new' in cmd
    # only allowlisted native models
    with pytest.raises(ValueError):
        fn.build_bwrap_command(wd, rh, 'deepseek-v4-pro')
    with pytest.raises(ValueError):
        fn.build_bwrap_command(wd, rh, 'particle')
    assert fn.PRIMARY_MODEL in fn.ALLOWED_MODELS
    assert fn.REVIEWER_MODEL in fn.ALLOWED_MODELS
    # no FreePI/OpenCode HTTP base or credentials env injected
    env_items = [cmd[i + 1] for i, x in enumerate(cmd[:-1]) if x == '--setenv']
    assert not any(k.startswith(('FREEPI_BASE_URL', 'FREEPI_TOKEN',
                                  'OPENAI_API_KEY', 'OPENCODE')) for k in env_items)
    assert 'OPENCLI' not in ' '.join(cmd).upper()


def test_prepare_runtime_home_copies_only_required_auth(tmp_path, monkeypatch):
    src = tmp_path / 'src_agent'; src.mkdir()
    (src / 'credentials.json').write_text('{"token":"dummy-secret-not-real"}')
    (src / 'consent.json').write_text('{"version":"4"}')
    (src / 'secret-vault.json').write_text('{"secret":"must-not-copy"}')
    (src / 'auth.json').write_text('{}')
    monkeypatch.setattr(fn, 'SOURCE_AGENT_DIR', src)
    # public binary dirs are optional in temp env
    monkeypatch.setattr(fn, 'Path', fn.Path)
    wd = tmp_path / 'work'; wd.mkdir()
    rh = tmp_path / 'home'
    fn.prepare_runtime_home(rh, wd, fn.PRIMARY_MODEL)
    agent = rh / '.free-pi' / 'agent'
    assert (agent / 'credentials.json').exists()
    assert not (agent / 'secret-vault.json').exists()
    assert not (agent / 'auth.json').exists()
    cfg = json.loads((rh / '.free-pi' / 'config.json').read_text())
    assert cfg['secretShield'] is True and cfg['autoUpdate'] is False
    trust = json.loads((agent / 'trust.json').read_text())
    assert trust[str(wd)] is True


def test_usage_parse_and_credit_guard():
    screen = """ account: @InDevBase (someone@example.com)
 tier: new
 4,000 / 4,000 credits left today · refills 7:00 PM ET
 credit: 0 credits remaining
 bonus: 1,000 credits remaining
 today tokens: 100 prompt / 20 completion
"""
    p = fn.parse_usage(screen)
    assert p['free_left_today'] == 4000 and p['credit_remaining'] == 0
    assert p['bonus_remaining'] == 1000
    assert 'someone@example.com' not in p['account']
    after = dict(p)
    assert fn.usage_unchanged(p, after) is True
    after['bonus_remaining'] = 999
    assert fn.usage_unchanged(p, after) is False
    after = dict(p); after['credit_remaining'] = 1
    assert fn.usage_unchanged(p, after) is False
    after = dict(p); after['free_left_today'] = 3999
    assert fn.usage_unchanged(p, after) is False
    assert 'someone@example.com' not in fn.sanitize(screen)


def test_hash_tree_ignores_python_caches(tmp_path):
    root = tmp_path / 'wt'; root.mkdir()
    (root / 'a.py').write_text('x')
    (root / 'core').mkdir(); (root / 'core' / 's.py').write_text('y')
    (root / 'core' / '__pycache__').mkdir()
    (root / 'core' / '__pycache__' / 's.cpython-312.pyc').write_bytes(b'cache')
    h1 = runner._hash_tree(root)
    (root / 'core' / '__pycache__' / 's.cpython-312.pyc').write_bytes(b'changed')
    (root / '.pytest_cache').mkdir(); (root / '.pytest_cache' / 'x').write_text('c')
    h2 = runner._hash_tree(root)
    assert h1 == h2 and 'core/s.py' in h1
    # pycache creation during review must not look like a source change
    sandbox = tmp_path / 'sb'; sandbox.mkdir()
    (sandbox / 'core').mkdir(); (sandbox / 'core' / 's.py').write_text('y')
    before = runner._hash_tree(sandbox)
    (sandbox / 'core' / '__pycache__').mkdir()
    (sandbox / 'core' / '__pycache__' / 's.cpython-312.pyc').write_bytes(b'cache')
    res = runner.copy_back_changes(sandbox, root, before,
                                   exact_allowed={'research/x.md'})
    assert res['ok'] is True and res['changed'] == []


def test_runner_copy_back_scope_and_protected_files(tmp_path):
    wt = tmp_path / 'wt'; wt.mkdir()
    (wt / 'pre.md').write_text('original')
    (wt / 'core').mkdir(); (wt / 'core' / 'strategy.py').write_text('x')
    sandbox = tmp_path / 'sb'; sandbox.mkdir()
    (sandbox / 'pre.md').write_text('original')
    (sandbox / 'core').mkdir(); (sandbox / 'core' / 'strategy.py').write_text('x')
    before = runner._hash_tree(sandbox)
    (sandbox / 'core' / 'strategy.py').write_text('changed')
    # forbidden strategy edit rejected
    res = runner.copy_back_changes(sandbox, wt, before,
                                   allowed_prefixes=['research/external_tech/evidence/v24/T1/'],
                                   forbidden_prefixes=['core/', 'config.yaml'])
    assert res['ok'] is False
    # allowed research edit accepted
    sandbox2 = tmp_path / 'sb2'; sandbox2.mkdir()
    (sandbox2 / 'pre.md').write_text('original')
    before2 = runner._hash_tree(sandbox2)
    (sandbox2 / 'research' / 'external_tech' / 'evidence' / 'v24' / 'T1').mkdir(parents=True)
    (sandbox2 / 'research' / 'external_tech' / 'evidence' / 'v24' / 'T1' / 'x.md').write_text('ok')
    res2 = runner.copy_back_changes(sandbox2, wt, before2,
                                    allowed_prefixes=['research/external_tech/evidence/v24/T1/'],
                                    forbidden_prefixes=['core/'])
    assert res2['ok'] is True and (wt / 'research/external_tech/evidence/v24/T1/x.md').exists()
    # protected pre-registration cannot be changed
    before3 = runner._hash_tree(sandbox2)
    (sandbox2 / 'pre.md').write_text('tampered')
    res3 = runner.copy_back_changes(sandbox2, wt, before3,
                                    allowed_prefixes=['research/external_tech/evidence/v24/T1/'],
                                    protected_hashes={'pre.md': runner.hashlib.sha256(b'original').hexdigest()})
    assert res3['ok'] is False


def test_prereg_and_result_and_review_validation(tmp_path):
    wt = tmp_path / 'wt'; wt.mkdir()
    paths = runner._task_paths('T1')
    p = wt / paths['prereg']; p.parent.mkdir(parents=True)
    body = ("# V24-T1 pre-registration\n\n" + '\n'.join(
        f"## {s}\ncontent\n" for s in runner.REQUIRED_TEMPLATE_SECTIONS) +
        "\nFresh unseen data, expectancy, profit factor, drawdown gates; research-only; no strategy change.\n" * 15)
    p.write_text(body)
    v = runner.validate_prereg('T1', wt)
    assert v['ok'] is True and len(v['sha256']) == 64
    # result validates only when all gates true and hashes match
    manifest = 'a' * 64
    res = {
        'trial_id': 'V24-T1', 'pre_registration_sha256': v['sha256'],
        'fresh_manifest_sha256': manifest, 'verdict': 'PASS',
        'gates': {'expectancy_positive': True, 'pf_ge_1_10': True,
                  'maxdd_no_worse': True},
        'reproduction_command': '/home/ubuntu/edge/.venv/bin/python tools/v24_t1.py',
        'metrics': {'candidate': {'n': 100, 'expectancy_r': 0.2},
                    'baseline': {'n': 100, 'expectancy_r': 0.1}},
    }
    rp = wt / paths['result']; rp.write_text(json.dumps(res))
    assert runner.validate_result('T1', wt, v['sha256'], manifest)['ok'] is True
    res['gates']['maxdd_no_worse'] = False
    rp.write_text(json.dumps(res))
    assert runner.validate_result('T1', wt, v['sha256'], manifest)['ok'] is False
    # structured gate dicts and 'command' alias must be accepted
    res2 = dict(res)
    res2['gates'] = {'data_quality': {'passed': True, 'value': 1},
                     'arm_c2_return': {'passed': True, 'value': 'ok'}}
    res2['verdict'] = 'PASS'
    res2['command'] = res2.pop('reproduction_command')
    rp.write_text(json.dumps(res2))
    v2 = runner.validate_result('T1', wt, v['sha256'], manifest)
    assert v2['ok'] is True
    res2['gates']['arm_c2_return'] = {'passed': False, 'value': 'fail'}
    rp.write_text(json.dumps(res2))
    v3 = runner.validate_result('T1', wt, v['sha256'], manifest)
    assert v3['ok'] is False and v3['failed_gates'] == ['arm_c2_return']
    # review verdict parsing
    rpath = wt / paths['review_final']; rpath.write_text(
        "## Review\nVERDICT: PASS\nINDEPENDENT_REPRODUCTION: PASS\n")
    rv = runner.validate_review_file('T1', wt, 'final')
    assert rv['ok'] is True and rv['verdict'] == 'PASS'
    rpath.write_text("VERDICT: REJECT\nINDEPENDENT_REPRODUCTION: FAIL\n")
    assert runner.validate_review_file('T1', wt, 'final')['ok'] is False
    # markdown heading/bold verdict forms must parse
    rpath.write_text("## VERDICT: PASS\n**INDEPENDENT_REPRODUCTION: PASS**\n")
    rv_heading = runner.validate_review_file('T1', wt, 'final')
    assert rv_heading['ok'] is True and rv_heading['verdict'] == 'PASS'
    # pre-registration PASS with required changes must trigger revision, not commit
    pre_review = wt / runner._task_paths('T1')['review']
    pre_review.write_text("VERDICT: PASS\nTwo items below are **required changes that must be completed before** commit.\n")
    rv2 = runner.validate_review_file('T1', wt, 'prereg')
    assert rv2['ok'] is False and rv2['required_change'] is True
    pre_review.write_text("VERDICT: PASS\nNo required changes. Ready to commit.\n")
    rv3 = runner.validate_review_file('T1', wt, 'prereg')
    assert rv3['ok'] is True and rv3['required_change'] is False


def test_init_runner_preserves_safety_pause(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, 'STATE_ROOT', tmp_path)
    monkeypatch.setattr(runner, 'STATE_FILE', tmp_path / 'state.json')
    monkeypatch.setattr(runner, 'REPORT_DIR', tmp_path / 'reports')
    monkeypatch.setattr(runner, 'PROGRESS_MD', tmp_path / 'reports' / 'p.md')
    monkeypatch.setattr(runner, 'PROGRESS_JSON', tmp_path / 'reports' / 'p.json')
    monkeypatch.setattr(runner, 'ALERTS_MD', tmp_path / 'reports' / 'a.md')
    st = runner.default_state()
    st['status'] = 'paused_credit_violation'
    runner.save_state(st)
    st2 = runner.init_runner(300)
    assert st2['status'] == 'paused_credit_violation'
    st3 = runner.default_state(); st3['status'] = 'candidate_pending_owner'
    runner.save_state(st3)
    assert runner.init_runner(300)['status'] == 'candidate_pending_owner'
    st4 = runner.default_state(); st4['status'] = 'running'
    runner.save_state(st4)
    assert runner.init_runner(300)['status'] == 'running'


def test_resume_overlay_restores_only_allowed_partial_files(tmp_path):
    wt = tmp_path / 'wt'; wt.mkdir()
    task = 'T3'
    paths = runner._task_paths(task)
    for rel in ('tools/v24_t3_core.py', 'tests/test_v24_t3.py',
                paths['prereg'], paths['manifest']):
        p = wt / rel; p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('clean\n')
    sandbox = tmp_path / 'fresh'; sandbox.mkdir()
    for rel in ('tools/v24_t3_core.py', 'tests/test_v24_t3.py',
                paths['prereg'], paths['manifest']):
        p = sandbox / rel; p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('clean\n')
    (sandbox / 'TASK.md').write_text('fresh task\n')
    before = runner._hash_tree(sandbox)
    preserved = tmp_path / 'preserved'; preserved.mkdir()
    (preserved / 'TASK.md').write_text('old task\n')
    (preserved / 'tools').mkdir()
    (preserved / 'tools' / 'v24_t3_core.py').write_text('partial\n')
    (preserved / 'tools' / 'v22_other.py').write_text('outside prefix\n')
    (preserved / 'tests').mkdir()
    (preserved / 'tests' / 'test_v24_t3.py').write_text('partial test\n')
    (preserved / 'core').mkdir()
    (preserved / 'core' / 'strategy.py').write_text('tamper\n')
    res_dir = preserved / 'research/external_tech/evidence/v24/T3'; res_dir.mkdir(parents=True)
    (res_dir / 'result.json').write_text('{"partial": true}\n')
    (res_dir / 'T3_PREREGISTRATION.md').write_text('tampered prereg\n')
    (res_dir / 'DATA_MANIFEST_T3.json').write_text('tampered manifest\n')
    ov = runner.overlay_resume_files(sandbox, preserved, task)
    assert ov['ok'] is True
    assert 'tools/v24_t3_core.py' in ov['copied']
    assert 'tests/test_v24_t3.py' in ov['copied']
    assert 'research/external_tech/evidence/v24/T3/result.json' in ov['copied']
    assert (sandbox / 'tools/v24_t3_core.py').read_text() == 'partial\n'
    assert (sandbox / 'tools/v22_other.py').exists() is False
    assert (sandbox / 'core/strategy.py').exists() is False
    assert (sandbox / 'TASK.md').read_text() == 'fresh task\n'
    assert (sandbox / paths['prereg']).read_text() == 'clean\n'
    assert (sandbox / paths['manifest']).read_text() == 'clean\n'
    assert 'core/' not in ov['copied'] and 'TASK.md' not in ov['copied']
    cb = runner.copy_back_changes(
        sandbox, wt, before,
        allowed_prefixes=['tools/v24_', 'tests/test_v24_',
                          f'research/external_tech/evidence/v24/{task}/'],
        forbidden_prefixes=['core/', 'config.yaml', '.env', 'data/', 'docs/recovery/',
                            'tools/v22_', 'tools/p23_', 'tools/freepi_'],
        protected_hashes={paths['prereg']: runner.hashlib.sha256(b'clean\n').hexdigest(),
                          paths['manifest']: runner.hashlib.sha256(b'clean\n').hexdigest()})
    assert cb['ok'] is True
    assert (wt / 'tools/v24_t3_core.py').read_text() == 'partial\n'
    assert (wt / res_dir.relative_to(preserved) / 'result.json').read_text() == '{"partial": true}\n'
    assert (wt / paths['prereg']).read_text() == 'clean\n'


def test_run_native_stage_requires_marker_on_resume(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, 'STATE_ROOT', tmp_path)
    calls = []

    class FakeSession:
        def __init__(self, sandbox, runtime_home, **kwargs):
            calls.append(('init', str(sandbox), kwargs.get('model')))
        def start(self, timeout=60):
            calls.append(('start', timeout))
        def usage(self):
            return {'free_left_today': 3885, 'free_allowance_today': 4000,
                    'credit_remaining': 0, 'bonus_remaining': 1000}
        def prompt(self, prompt, timeout=1800, report_path=None, idle_quiet=10.0):
            calls.append(('prompt', report_path, timeout))
            return {'ok': True}
        def capture(self, history=0):
            return ''
        def close(self):
            calls.append(('close',))

    monkeypatch.setattr(runner.native, 'NativeCliSession', FakeSession)
    sandbox = tmp_path / 'sandbox'; sandbox.mkdir()
    out = runner._run_native_stage(
        'T3', 'implementation', sandbox, tmp_path / 'home',
        runner.native.PRIMARY_MODEL, 30, report_path='/tmp/result.json',
        require_marker=True)
    assert out['ok'] is True and out['credit_ok'] is True
    assert ('prompt', None, 30) in calls
    calls.clear()
    out2 = runner._run_native_stage(
        'T3', 'implementation', sandbox, tmp_path / 'home',
        runner.native.PRIMARY_MODEL, 30, report_path='/tmp/result.json',
        require_marker=False)
    assert out2['ok'] is True
    assert ('prompt', '/tmp/result.json', 30) in calls


def test_validate_result_accepts_legacy_pass_key_and_manifest_file_hash(tmp_path):
    wt = tmp_path / 'wt'; wt.mkdir()
    paths = runner._task_paths('T1')
    p = wt / paths['prereg']; p.parent.mkdir(parents=True)
    body = ("# V24-T1 pre-registration\n\n" + '\n'.join(
        f"## {s}\ncontent\n" for s in runner.REQUIRED_TEMPLATE_SECTIONS) +
        "\nFresh unseen data, expectancy, profit factor, drawdown gates; research-only; no strategy change.\n" * 15)
    p.write_text(body)
    v = runner.validate_prereg('T1', wt)
    assert v['ok'] is True
    canonical = 'c' * 64
    manifest = wt / paths['manifest']; manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text('{"ok": true, "manifest_sha256": "' + canonical + '"}\n')
    file_sha = runner.hashlib.sha256(manifest.read_bytes()).hexdigest()
    res = {
        'trial_id': 'V24-T1', 'pre_registration_sha256': v['sha256'],
        'fresh_manifest_sha256': file_sha,  # legacy file-hash representation
        'verdict': 'PASS',
        'gates': {'G1': {'pass': True}, 'G2': {'pass': False, 'value': 1}},
        'reproduction_command': 'python tools/v24_t1.py',
        'metrics': {'candidate': {'n': 10}},
    }
    rp = wt / paths['result']; rp.write_text(json.dumps(res))
    bad = runner.validate_result('T1', wt, v['sha256'], canonical)
    assert bad['ok'] is False and bad['failed_gates'] == ['G2']
    assert 'fresh_manifest_sha256 mismatch' not in bad['problems']
    res['gates']['G2']['pass'] = True
    rp.write_text(json.dumps(res))
    good = runner.validate_result('T1', wt, v['sha256'], canonical)
    assert good['ok'] is True and good['manifest_hash_alias'] is True


def test_fresh_data_spec_groups_disjoint_and_unseen():
    spec = json.loads((ROOT / 'research/external_tech/evidence/v24/FRESH_DATA_SPEC.json').read_text())
    p23 = {'BTC', 'ETH', 'SOL', 'XRP', 'DOGE', 'ADA', 'BNB', 'LTC', 'AVAX',
           'LINK', 'DOT', 'BCH', 'TRX', 'NEAR', 'APT', 'ARB', 'OP', 'SUI',
           'INJ', 'ATOM'}
    seen = set()
    for t in ('T1', 'T2', 'T3', 'T4'):
        pairs = [p.split('/')[0] for p in spec['tasks'][t]['pairs']]
        assert len(pairs) == 8
        assert not (set(pairs) & p23)
        assert not (set(pairs) & seen)
        seen |= set(pairs)
    assert spec['costs']['fee_per_side_bps'] == 7.0
    assert spec['cutoff_utc'] == '2026-12-15T00:00:00Z'
    # BTC 4h context-only series authorized for causal regime guard
    ctx = spec.get('context_only') or []
    assert any(c['pair'] == 'BTC/USDT:USDT' and c['timeframe'] == '4h' for c in ctx)
    assert runner._task_paths('T1')['manifest'].endswith('DATA_MANIFEST_T1.json')
