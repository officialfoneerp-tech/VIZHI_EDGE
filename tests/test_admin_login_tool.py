"""tools/admin_login.py: says why the owner cannot sign in, and makes the
admin password the owner's chosen one without ever printing it."""
import io
import uuid

from sqlalchemy import text


def _admin(env):
    email = f'adm{uuid.uuid4().hex[:8]}@test.local'
    uid = env.db.create_user(email, 'original-pass-1', 'Owner', role='admin')['user_id']
    return email, uid


def _envfile(env, tmp_path, email, dash_pw=''):
    f = tmp_path / '.env'
    f.write_text(f'ADMIN_EMAIL={email}\nDATABASE_URL={env.db.engine.url.render_as_string(hide_password=False)}\n'
                 f'DASHBOARD_PASSWORD={dash_pw}\n')
    return f


def run(env_file, stdin=None, set_=False, capsys=None):
    from tools import admin_login
    rc = admin_login.main(['--set-from-stdin'] if set_ else [], stdin=io.StringIO(stdin) if stdin is not None else None,
                          env_path=env_file)
    return rc, capsys.readouterr().out


def test_report_says_whether_env_password_signs_in(env, tmp_path, capsys):
    email, _ = _admin(env)
    rc, out = run(_envfile(env, tmp_path, email, 'original-pass-1'), capsys=capsys)
    assert rc == 0 and 'signs in: yes' in out and 'original-pass-1' not in out
    rc, out = run(_envfile(env, tmp_path, email, 'something-else'), capsys=capsys)
    assert 'signs in: no' in out


def test_the_secret_becomes_the_password_and_is_never_printed(env, tmp_path, capsys):
    email, uid = _admin(env)
    secret = 'My-Chosen Pass#42'
    rc, out = run(_envfile(env, tmp_path, email), stdin=secret + ' \n', set_=True, capsys=capsys)
    assert rc == 0 and 'is now the ADMIN_PASSWORD secret' in out and 'had spaces or line breaks' in out
    assert secret not in out
    assert env.db.verify_login(email, secret)['id'] == uid            # trimmed copy signs in
    assert env.db.verify_login(email, 'original-pass-1') is None
    rc, out = run(_envfile(env, tmp_path, email), stdin=secret, set_=True, capsys=capsys)
    assert rc == 0 and 'already signs in' in out


def test_failed_attempts_are_listed_with_the_address_masked(env, tmp_path, capsys):
    email, _ = _admin(env)
    env.db.log_action(None, 'login_failed', 'someone.else@gmail.com', '203.0.113.77')
    rc, out = run(_envfile(env, tmp_path, email), capsys=capsys)
    assert 'login_failed' in out and 'som…@gmail.com' in out and '203.0.113.x' in out
    assert 'someone.else@gmail.com' not in out and '203.0.113.77' not in out


def test_a_short_password_is_refused(env, tmp_path, capsys):
    email, _ = _admin(env)
    rc, out = run(_envfile(env, tmp_path, email), stdin='short', set_=True, capsys=capsys)
    assert rc == 2 and env.db.verify_login(email, 'original-pass-1')


def test_ci_task_passes_the_password_on_a_pipe_only():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / 'deploy/ci_server.sh').read_text()
    block = src[src.index('admin-login)'):src.index('telegram-owner)')]
    assert "printf '%s' \"$pw\" | venv/bin/python -B tools/admin_login.py --set-from-stdin" in block
    assert 'unset pw' in block and '| scrub' in block
