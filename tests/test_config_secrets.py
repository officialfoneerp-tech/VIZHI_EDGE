"""No dashboard password (or other credential) in tracked configuration.

The dashboard bootstrap password lives in the environment (DASHBOARD_PASSWORD,
read first by wsgi.py). A real value used to sit in the tracked config.yaml;
these tests keep it from coming back. They read what git will commit (the
index) rather than the working tree, so they prove the content of the commit.
"""
import pathlib
import re
import shutil
import subprocess

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
CONFIG_SUFFIXES = ('.yaml', '.yml', '.json', '.ini', '.toml', '.cfg')
SECRET_KEY = re.compile(r'(password|passwd|secret|token|api_?key|private_?key)$', re.I)
PLACEHOLDER = re.compile(r'^(|none|null|changeme|your[_-].*|<.*>|x+|\*+|example.*|placeholder.*)$', re.I)


def _git(*args):
    if not shutil.which('git') or not (ROOT / '.git').exists():
        pytest.skip('not a git checkout')
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, check=True).stdout


def _tracked_configs():
    names = _git('ls-files', '-z').decode('utf-8', 'replace').split('\0')
    return [n for n in names if n.endswith(CONFIG_SUFFIXES) and not n.startswith(('node_modules/', 'package'))]


def _indexed(path):
    return _git('show', f':{path}').decode('utf-8', 'replace')


def _secret_values(node, trail=()):
    """(key path, value) for every credential-named key with a real value."""
    if isinstance(node, dict):
        for k, v in node.items():
            key = str(k)
            if SECRET_KEY.search(key) and isinstance(v, (str, int)) and not PLACEHOLDER.match(str(v).strip()):
                yield '.'.join(trail + (key,)), str(v)
            yield from _secret_values(v, trail + (key,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _secret_values(v, trail + (str(i),))


def test_tracked_config_has_no_dashboard_password():
    cfg = yaml.safe_load(_indexed('config.yaml')) or {}
    assert 'dashboard_password' not in (cfg.get('system') or {}), \
        'config.yaml must not carry dashboard_password - set DASHBOARD_PASSWORD in .env'
    assert not re.search(r'^\s*dashboard_password\s*:', _indexed('config.yaml'), re.M)


@pytest.mark.parametrize('path', ['config.yaml', 'config.example.yaml'])
def test_tracked_config_files_hold_no_credentials(path):
    if path not in _tracked_configs():
        pytest.skip(f'{path} is not tracked')
    text = _indexed(path)
    found = [k for k, _ in _secret_values(yaml.safe_load(text) or {})]
    assert not found, f'{path} carries credential values at: {found}'


def test_no_tracked_config_file_holds_a_dashboard_password():
    value = re.compile(r'dashboard_password["\']?\s*[:=]\s*["\']?[^\s"\'#<]+')
    offenders = [p for p in _tracked_configs()
                 if any(value.search(line) for line in _indexed(p).splitlines()
                        if not line.lstrip().startswith(('#', ';', '//')))]      # comments document, not set
    assert not offenders, f'dashboard_password value in tracked files: {offenders}'


def test_example_config_documents_the_env_mechanism():
    text = _indexed('config.example.yaml')
    assert 'DASHBOARD_PASSWORD' in text
    assert not re.search(r'^\s*dashboard_password\s*:\s*\S', text, re.M)


def test_wsgi_reads_the_password_from_the_environment_first():
    src = (ROOT / 'wsgi.py').read_text(encoding='utf-8')
    assert "os.environ.get('DASHBOARD_PASSWORD')" in src
