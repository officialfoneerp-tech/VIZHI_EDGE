"""The GitHub 'Server' workflow: started by hand only, never copies secrets
or the server's own files over, and keeps passwords out of the log."""
import pathlib
import re
import subprocess

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_workflow_runs_only_by_hand_with_the_known_tasks():
    wf = yaml.safe_load((ROOT / '.github/workflows/server.yml').read_text())
    on = wf[True]                                   # YAML reads the key `on` as True
    assert list(on) == ['workflow_dispatch']        # never on push: a deploy is a decision
    tasks = on['workflow_dispatch']['inputs']['task']['options']
    assert tasks == ['check', 'retire-report', 'retire-apply', 'install', 'update', 'status',
                     'telegram-owner', 'https', 'admin-login', 'admin-strategy', 'live-check', 'live-start',
                     'security', 'fail2ban', 'harden', 'ssh-key-install', 'ssh-password-off',
                     'reboot', 'tools-sync', 'pair-check', 'trade-activity', 'gate-universe', 'adaptive-check']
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
               .replace('__SITE_HOST__', 'vizhi.me') \
               .replace('__WWW_HOST__', 'www.vizhi.me')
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
    """On the live server /etc/nginx is closed (drwx------): a plain [ -f ] or
    grep by the login user sees nothing there."""
    src = (ROOT / 'deploy/install.sh').read_text()
    part = src[src.index('# nginx. /etc/nginx may be closed'):src.index('sudo systemctl daemon-reload')]
    assert not re.search(r'\[ -[fe] [^]]*nginx|\[ -[fe] "\$(NGX|CF)', part)
    assert 'sudo test -e "$f"' in part and 'sudo sh -c "grep -lE' in part
    # root may not open a file another user owns in /tmp (fs.protected_regular):
    # the copy goes through this user's own redirection
    assert 'sudo tar -cPf - $ngx_have > "$NGX_SNAP"' in part and 'sudo tar -xPf - < "$NGX_SNAP"' in part
    assert not re.search(r'sudo (tar|cp|tee)[^|<>\n]*"\$(NGX_SNAP|NGX_NEW|NGX_PREV)', part)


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
    import os
    cmd = ['nginx', '-t', '-p', str(tmp_path), '-c', str(main)]
    if os.geteuid() != 0:
        # Binding :80 needs root. If passwordless sudo is available use it;
        # otherwise skip (a config that cannot bind says nothing about syntax).
        r = subprocess.run(['sudo', '-n'] + cmd, capture_output=True, text=True)
        if r.returncode == 0 or 'a password is required' not in r.stderr:
            return r
        import pytest
        pytest.skip('nginx needs root to bind port 80 (no passwordless sudo)')
    return subprocess.run(cmd, capture_output=True, text=True)


def test_two_default_servers_break_nginx_so_ours_must_go(tmp_path):
    bad = _nginx_t(tmp_path, {'zz-unknown-host.conf': _OTHER_DEFAULT, 'vizhi-edge': _ours(False)})
    assert bad.returncode != 0 and 'duplicate default server' in bad.stderr


def test_our_config_without_the_catch_all_passes_next_to_another_default(tmp_path):
    ok = _nginx_t(tmp_path, {'zz-unknown-host.conf': _OTHER_DEFAULT, 'vizhi-edge': _ours(True)})
    assert ok.returncode == 0, ok.stderr


def test_our_full_config_passes_on_a_server_with_no_other_site(tmp_path):
    ok = _nginx_t(tmp_path, {'vizhi-edge': _ours(False)})
    assert ok.returncode == 0, ok.stderr


def test_nginx_is_checked_before_it_is_reloaded():
    src = (ROOT / 'deploy/install.sh').read_text()
    assert src.index('sudo nginx -t || ngx_give_up') < src.index('sudo systemctl reload nginx')
    assert src.index('grep -qF "server_name $APP_HOST;"') < src.index('sudo systemctl reload nginx')


def test_retire_never_removes_a_site_just_for_being_the_default():
    src = (ROOT / 'deploy/retire_old.sh').read_text()
    assert 'grep -qE "blackmonster|signaldeck|127\\.0\\.0\\.1:5000" "$f"' in src


def test_cloudflare_ip_rules_reach_only_our_dashboard(tmp_path):
    """In conf.d they applied to every site on the server (foneerp too)."""
    src = (ROOT / 'deploy/install.sh').read_text()
    assert 'CF_CONF=/etc/nginx/snippets/vizhi-cloudflare-ip.conf' in src
    # the old global copy is only ever removed (or put back on a failure)
    for line in src.splitlines():
        if 'conf.d/vizhi-cloudflare-ip.conf' in line:
            assert 'tee' not in line and '>' not in line, line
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



# The whole nginx section of install.sh, run for real against a throwaway
# nginx tree for each kind of server it can meet.
def _sim(tmp_path, scenario):
    import shutil
    import pytest
    if not shutil.which('nginx'):
        pytest.skip('nginx not installed')
    r = subprocess.run(['bash', str(ROOT / 'tests/nginx_sim.sh'), str(ROOT), str(tmp_path / 'w'), scenario],
                       capture_output=True, text=True, timeout=60)
    out = r.stdout + r.stderr
    if 'a password is required' in out:
        import pytest
        pytest.skip('nginx needs root to bind port 80 (no passwordless sudo)')
    return out


def _section(out, title):
    return out.split(f'--- {title}:')[1].split('---')[0]


def test_sim_live_server_loads_our_site_and_keeps_the_other_default(tmp_path):
    out = _sim(tmp_path, 'live')
    assert 'SECTION OK' in out and 'exit 0' in out
    assert 'zz-unknown-host.conf is already the default server - kept; ours left out' in out
    files = _section(out, 'files now')
    assert './sites-enabled/vizhi-edge.conf' in files and './sites-enabled/zz-unknown-host.conf' in files
    assert './sites-enabled/vizhi-edge\n' not in files and 'conf.d' not in files   # old names gone
    loaded = _section(out, 'loaded server_names')
    for name in ('app.vizhi.me', 'vizhi.me', 'www.vizhi.me', 'foneerp.com', '_'):
        assert f'1 server_name {name};' in loaded, name


def test_sim_stock_server_gets_our_catch_all(tmp_path):
    out = _sim(tmp_path, 'stock')
    assert 'SECTION OK' in out and 'left out' not in out
    assert './sites-enabled/default' not in _section(out, 'files now')
    assert '1 server_name app.vizhi.me;' in _section(out, 'loaded server_names')


def test_sim_rejected_config_puts_every_file_back(tmp_path):
    out = _sim(tmp_path, 'broken')
    assert 'FAIL: nginx rejected the new config' in out and 'exit 1' in out
    files = _section(out, 'files now')
    assert './sites-enabled/vizhi-edge\n' in files and './conf.d/vizhi-cloudflare-ip.conf' in files
    assert 'vizhi-edge.conf' not in files and 'snippets' not in files


def test_sim_config_nginx_never_reads_is_a_failure(tmp_path):
    out = _sim(tmp_path, 'noload')
    assert 'FAIL: nginx does not load' in out and 'exit 1' in out
    assert 'vizhi-edge.conf' not in _section(out, 'files now')


# ------------------------------------------------------------------ HTTPS
# deploy/enable_https.sh's snippets, served for real: nginx and a stand-in
# backend run on high ports, and curl checks what a visitor and Cloudflare get.
def _tls_snippet(host, cert, key, to=''):
    src = ROOT / 'deploy/enable_https.sh'
    fn = subprocess.run(['sed', '-n', '/^tls_snippet()/,/^}/p', str(src)],
                        capture_output=True, text=True, check=True).stdout
    return subprocess.run(['bash', '-c', fn + '\ntls_snippet "$@"', '_', host, cert, key, 'test', to],
                          capture_output=True, text=True, check=True).stdout


def test_tls_snippet_is_valid_nginx_text():
    s = _tls_snippet('app.vizhi.me', '/c.pem', '/k.pem')
    assert 'listen 443 ssl;' in s and 'ssl_certificate     /c.pem;' in s
    assert 'if ($uri ~ "^/\\.well-known/acme-challenge/") { set $vizhi_redirect 0; }' in s
    assert 'return 301 https://$host$request_uri;' in s
    assert 'return 301 https://vizhi.me$request_uri;' in _tls_snippet('www.vizhi.me', '/c', '/k', 'vizhi.me')


@pytest.fixture
def live_nginx(tmp_path):
    import os
    import shutil
    import socket
    import time
    for tool in ('nginx', 'openssl', 'curl'):
        if not shutil.which(tool):
            pytest.skip(f'{tool} not installed')
    ports = {}
    for name in ('http', 'https', 'backend'):
        s = socket.socket(); s.bind(('127.0.0.1', 0)); ports[name] = s.getsockname()[1]; s.close()
    w = tmp_path
    (w / 'snip').mkdir(); (w / 'acme/.well-known/acme-challenge').mkdir(parents=True)
    (w / 'acme/.well-known/acme-challenge/tok123').write_text('ACME-OK')
    (w / 'app/site').mkdir(parents=True); (w / 'app/site/index.html').write_text('SITE-OK')
    (w / 'backend').mkdir(); (w / 'backend/login').write_text('BACKEND-OK')
    tls = {}
    for tag, host in (('app', 'app.vizhi.me'), ('site', 'vizhi.me'), ('www', 'www.vizhi.me')):
        crt, key = w / f'{host}.crt', w / f'{host}.key'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2',
                        '-subj', f'/CN={host}', '-keyout', str(key), '-out', str(crt)],
                       capture_output=True, check=True)
        snip = _tls_snippet(host, str(crt), str(key), 'vizhi.me' if tag == 'www' else '')
        snip = '\n'.join(l for l in snip.splitlines() if '[::]' not in l)
        (w / 'snip' / f'vizhi-edge-tls-{tag}.conf').write_text(snip.replace('listen 443 ', f"listen {ports['https']} "))
    site = _ours(False).replace('/etc/nginx/snippets/', str(w / 'snip') + '/') \
        .replace('/var/www/vizhi-acme', str(w / 'acme')).replace('/srv/x', str(w / 'app')) \
        .replace('127.0.0.1:5000', f"127.0.0.1:{ports['backend']}")
    site = '\n'.join(l for l in site.splitlines() if '[::]' not in l).replace('listen 80', f"listen {ports['http']}")
    (w / 'site.conf').write_text(site)
    user = 'user root;\n' if os.geteuid() == 0 else ''
    (w / 'nginx.conf').write_text(
        f"{user}pid {w}/nginx.pid; error_log {w}/error.log;\nevents {{}}\n"
        f"http {{ access_log off; client_body_temp_path {w}/b; proxy_temp_path {w}/p; fastcgi_temp_path {w}/f;"
        f" uwsgi_temp_path {w}/u; scgi_temp_path {w}/s; include {w}/site.conf; }}\n")
    backend = subprocess.Popen(['python3', '-m', 'http.server', str(ports['backend']), '--bind', '127.0.0.1',
                                '--directory', str(w / 'backend')],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    start = subprocess.run(['nginx', '-p', str(w), '-c', str(w / 'nginx.conf')], capture_output=True, text=True)
    if start.returncode != 0:
        backend.kill()
        pytest.fail(start.stderr)
    for _ in range(50):
        try:
            socket.create_connection(('127.0.0.1', ports['backend']), 0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    yield ports
    subprocess.run(['nginx', '-p', str(w), '-c', str(w / 'nginx.conf'), '-s', 'stop'], capture_output=True)
    backend.kill()


def _get(ports, scheme, host, path, *headers):
    port = ports[scheme]
    cmd = ['curl', '-sk', '-o', '-', '-w', '\n%{http_code} %{redirect_url}', '--max-time', '5',
           '--noproxy', '*', '--resolve', f'{host}:{port}:127.0.0.1', f'{scheme}://{host}:{port}{path}']
    for h in headers:
        cmd += ['-H', h]
    r = subprocess.run(cmd, capture_output=True, text=True)
    body, _, status = r.stdout.rpartition('\n')
    code, _, location = status.partition(' ')
    return r.returncode, code, location, body


def test_https_serves_both_hosts(live_nginx):
    assert _get(live_nginx, 'https', 'app.vizhi.me', '/login')[1:4:2] == ('200', 'BACKEND-OK')
    assert _get(live_nginx, 'https', 'vizhi.me', '/')[1:4:2] == ('200', 'SITE-OK')


def test_plain_http_is_sent_to_https(live_nginx):
    rc, code, location, _ = _get(live_nginx, 'http', 'app.vizhi.me', '/login?x=1')
    assert code == '301' and location == 'https://app.vizhi.me/login?x=1'
    assert _get(live_nginx, 'http', 'vizhi.me', '/')[1] == '301'
    # Cloudflare "Full": an http visitor arrives on port 80 marked http -> redirected
    assert _get(live_nginx, 'http', 'app.vizhi.me', '/login', 'X-Forwarded-Proto: http')[1] == '301'


def test_cloudflare_flexible_is_never_redirected_into_a_loop(live_nginx):
    """Flexible: an https visitor reaches us over plain http marked https."""
    assert _get(live_nginx, 'http', 'app.vizhi.me', '/login', 'X-Forwarded-Proto: https')[1:4:2] == \
        ('200', 'BACKEND-OK')


def test_lets_encrypt_check_answers_on_http_and_https(live_nginx):
    for scheme in ('http', 'https'):
        for host in ('app.vizhi.me', 'vizhi.me'):
            assert _get(live_nginx, scheme, host, '/.well-known/acme-challenge/tok123')[1:4:2] == \
                ('200', 'ACME-OK'), (scheme, host)


def test_www_goes_to_the_site_in_one_step(live_nginx):
    """www.vizhi.me (Cloudflare "Full (strict)" needs its own certificate):
    plain http and https both land on https://vizhi.me, path kept."""
    for scheme in ('http', 'https'):
        rc, code, location, _ = _get(live_nginx, scheme, 'www.vizhi.me', '/updates.html?x=1')
        assert (code, location) == ('301', 'https://vizhi.me/updates.html?x=1'), scheme
    assert _get(live_nginx, 'http', 'www.vizhi.me', '/.well-known/acme-challenge/tok123')[1:4:2] == \
        ('200', 'ACME-OK')


def test_enable_https_skips_www_without_a_dns_record():
    src = (ROOT / 'deploy/enable_https.sh').read_text()
    assert 'for pair in "app:$APP_HOST" "site:$SITE_HOST" "www:$WWW_HOST"; do' in src
    assert 'if [ "$tag" = www ] && ! getent ahostsv4 "$host" >/dev/null; then' in src


def test_unknown_host_still_gets_no_answer_on_http(live_nginx):
    rc, code, _, _ = _get(live_nginx, 'http', 'scanner.invalid', '/')
    assert code == '000' and rc == 52
