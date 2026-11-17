"""The GitHub 'Server' workflow: started by hand only, never copies secrets
or the server's own files over, and keeps passwords out of the log."""
import pathlib
import re
import subprocess

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_workflow_runs_only_by_hand_with_the_known_tasks():
    wf = yaml.safe_load((ROOT / '.github/workflows/server.yml').read_text())
    on = wf[True]                                   # YAML reads the key `on` as True
    assert list(on) == ['workflow_dispatch']        # never on push: a deploy is a decision
    tasks = on['workflow_dispatch']['inputs']['task']['options']
    assert tasks == ['check', 'retire-report', 'retire-apply', 'install', 'update', 'status']
    assert wf['permissions'] == {'contents': 'read'}


def test_code_copy_never_touches_server_secrets_or_data():
    src = (ROOT / 'deploy/ci_server.sh').read_text()
    for kept in ('.env', '.encryption.key', '.session_key', 'database/*.db*', 'logs/', 'venv/', 'config.yaml'):
        assert f"--exclude {kept}" in src or f"--exclude '{kept}'" in src, kept
    assert '--ignore-existing' in src                # config.yaml only on a first install


def test_password_lines_are_scrubbed_from_the_log():
    src = (ROOT / 'deploy/ci_server.sh').read_text()
    m = re.search(r"scrub\(\) \{ sed -E '([^']*)'; \}", src)
    out = subprocess.run(['sed', '-E', m.group(1)], input='  Password: abc123XYZ\nDASHBOARD_PASSWORD=zzz\n'
                         'DATABASE_URL=mysql+pymysql://vizhi_edge:s3cret@127.0.0.1:3306/vizhi_edge\nok\n',
                         capture_output=True, text=True).stdout
    for leak in ('abc123XYZ', 'zzz', 's3cret'):
        assert leak not in out
    assert out.strip().endswith('ok')


def test_scripts_parse():
    for f in ('deploy/ci_server.sh', 'deploy/retire_old.sh', 'deploy/update.sh', 'deploy/install.sh',
              'deploy/preflight.sh'):
        assert subprocess.run(['bash', '-n', str(ROOT / f)]).returncode == 0, f
