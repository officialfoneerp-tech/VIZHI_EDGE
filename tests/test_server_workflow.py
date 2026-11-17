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


# The server already serves other sites (one of them nginx's default server).
# install.sh must leave our catch-all out then, or nginx refuses to start and
# every site on the box goes down with it.
_OTHER_DEFAULT = 'server { listen 80 default_server; listen [::]:80 default_server; server_name _; return 444; }\n'
_DEFAULT_RE = r'listen[[:space:]]+([^;]*:)?80[[:space:]][^;]*default_server'


def _ours(drop_catch_all):
    conf = (ROOT / 'deploy/nginx.conf').read_text()
    conf = conf.replace('__APP_DIR__', '/srv/x').replace('__APP_HOST__', 'app.vizhi.me') \
               .replace('__SITE_HOST__', 'vizhi.me')
    if drop_catch_all:
        conf = subprocess.run(['sed', '/^# BEGIN catch-all/,/^# END catch-all/d'], input=conf,
                              capture_output=True, text=True, check=True).stdout
    return conf


def test_install_spots_another_default_server_only_on_port_80():
    hits = subprocess.run(['grep', '-cE', _DEFAULT_RE], capture_output=True, text=True,
                          input='listen 80 default_server;\nlisten [::]:80 default_server;\n'
                                'listen 443 ssl default_server;\nlisten 8080 default_server;\nlisten 80;\n').stdout
    assert hits.strip() == '2'
    assert _DEFAULT_RE in (ROOT / 'deploy/install.sh').read_text()


def test_install_reads_nginx_folders_with_sudo():
    """On the live server the login user could not see into /etc/nginx/conf.d,
    so a plain [ -f ] missed the old file and a plain grep missed sites."""
    src = (ROOT / 'deploy/install.sh').read_text()
    nginx_part = src[src.index('NGX_NEW="$(mktemp)"'):src.index('if ! sudo nginx -t')]
    assert not re.search(r'\[ -f /etc/nginx|\[ -f "\$CF_', nginx_part)
    assert 'sudo test -f "$CF_OLD"' in nginx_part and 'sudo sh -c "grep -lE' in nginx_part


def test_dropping_our_catch_all_keeps_both_vizhi_hosts():
    conf = _ours(drop_catch_all=True)
    assert 'default_server' not in conf and 'return 444' not in conf
    assert 'server_name app.vizhi.me;' in conf and 'server_name vizhi.me;' in conf


def _nginx_t(tmp_path, sites):
    import shutil
    import pytest
    if not shutil.which('nginx'):
        pytest.skip('nginx not installed')
    (tmp_path / 'sites').mkdir()
    for name, body in sites.items():
        # nginx -t opens each listen socket; test machines may have no IPv6.
        # The IPv4 lines carry the same default_server flags.
        body = body.replace('listen [::]:80 default_server; ', '')
        body = '\n'.join(l for l in body.splitlines() if '[::]' not in l) + '\n'
        (tmp_path / 'sites' / name).write_text(body)
    main = tmp_path / 'nginx.conf'
    main.write_text(f'pid {tmp_path}/nginx.pid; error_log {tmp_path}/error.log;\n'
                    'events {}\n'
                    f'http {{ access_log off; client_body_temp_path {tmp_path}/b; proxy_temp_path {tmp_path}/p;'
                    f' fastcgi_temp_path {tmp_path}/f; uwsgi_temp_path {tmp_path}/u; scgi_temp_path {tmp_path}/s;'
                    f' include {tmp_path}/sites/*; }}\n')
    return subprocess.run(['nginx', '-t', '-p', str(tmp_path), '-c', str(main)],
                          capture_output=True, text=True)


def test_two_default_servers_break_nginx_so_ours_must_go(tmp_path):
    bad = _nginx_t(tmp_path, {'zz-unknown-host.conf': _OTHER_DEFAULT, 'vizhi-edge': _ours(False)})
    assert bad.returncode != 0 and 'duplicate default server' in bad.stderr


def test_our_config_without_the_catch_all_passes_next_to_another_default(tmp_path):
    ok = _nginx_t(tmp_path, {'zz-unknown-host.conf': _OTHER_DEFAULT, 'vizhi-edge': _ours(True)})
    assert ok.returncode == 0, ok.stderr


def test_our_full_config_passes_on_a_server_with_no_other_site(tmp_path):
    ok = _nginx_t(tmp_path, {'vizhi-edge': _ours(False)})
    assert ok.returncode == 0, ok.stderr


def test_a_failed_nginx_test_puts_the_old_config_back_before_stopping():
    src = (ROOT / 'deploy/install.sh').read_text()
    block = src[src.index('if ! sudo nginx -t; then'):src.index('sudo systemctl daemon-reload')]
    assert 'exit 1' in block and 'sites-enabled/vizhi-edge' in block and '"$CF_HAD" = 1' in block
    assert src.index('if ! sudo nginx -t') < src.index('sudo systemctl reload nginx')


def test_retire_never_removes_a_site_just_for_being_the_default():
    src = (ROOT / 'deploy/retire_old.sh').read_text()
    assert 'grep -qE "blackmonster|signaldeck|127\\.0\\.0\\.1:5000" "$f"' in src


def test_cloudflare_ip_rules_reach_only_our_dashboard(tmp_path):
    """In conf.d they applied to every site on the server (foneerp too)."""
    src = (ROOT / 'deploy/install.sh').read_text()
    assert 'CF_CONF=/etc/nginx/snippets/vizhi-cloudflare-ip.conf' in src
    assert 'conf.d/vizhi-cloudflare-ip.conf' not in src.replace('CF_OLD=/etc/nginx/conf.d/vizhi-cloudflare-ip.conf', '')
    conf = _ours(False)
    app = conf[conf.index('server_name app.vizhi.me;'):]
    app = app[:app.index('\n}')]
    assert 'include /etc/nginx/snippets/vizhi-cloudflare-ip*.conf;' in app
    assert conf.count('vizhi-cloudflare-ip*.conf') == 1
    # with the snippet present, the rules are valid inside a server block
    snip = tmp_path / 'cf.conf'
    snip.write_text('set_real_ip_from 173.245.48.0/20;\nset_real_ip_from 2400:cb00::/32;\n'
                    'real_ip_header CF-Connecting-IP;\n')
    body = _ours(False).replace('/etc/nginx/snippets/vizhi-cloudflare-ip*.conf', str(snip))
    ok = _nginx_t(tmp_path, {'vizhi-edge': body})
    assert ok.returncode == 0, ok.stderr
