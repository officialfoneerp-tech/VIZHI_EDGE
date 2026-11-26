#!/usr/bin/env bash
# The GitHub Actions side of .github/workflows/server.yml. Runs on the GitHub
# runner and drives the server over SSH. Not for running by hand.
set -uo pipefail

# Secrets pasted into GitHub often carry a stray space or newline; a login
# name of "ubuntu " is refused. Names are trimmed; the password loses only
# a trailing line break (a password may contain spaces).
trim() { local v="$1"; v="${v#"${v%%[![:space:]]*}"}"; printf '%s' "${v%"${v##*[![:space:]]}"}"; }
VPS_HOST="$(trim "${VPS_HOST:-}")"; VPS_USER="$(trim "${VPS_USER:-}")"; VPS_PORT="$(trim "${VPS_PORT:-}")"
SSHPASS="${SSHPASS:-}"; SSHPASS="${SSHPASS%$'\n'}"; SSHPASS="${SSHPASS%$'\r'}"
: "${TASK:?}" "${VPS_HOST:?}" "${VPS_USER:?}"
APP_USER="${APP_USER:-ubuntu}"
APP_DIR="${APP_DIR:-/home/ubuntu/vizhi-edge}"
export SSHPASS
SSH_OPTS=(-p "${VPS_PORT:-22}" -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=30 -o ConnectTimeout=20)

# Log in with the VPS_SSH_KEY secret when it is set (key only - no password
# is tried), else with the password secret.
KEYFILE=""
if [ -n "${VPS_SSH_KEY:-}" ]; then
    KEYFILE="$(mktemp)"; chmod 600 "$KEYFILE"
    printf '%s\n' "$VPS_SSH_KEY" | tr -d '\r' > "$KEYFILE"
    trap 'rm -f "$KEYFILE"' EXIT
    SSH_OPTS+=(-i "$KEYFILE" -o IdentitiesOnly=yes -o PasswordAuthentication=no -o BatchMode=yes)
    LOGIN=()
    echo "login: SSH key"
else
    : "${SSHPASS:?Add the VPS_PASSWORD or VPS_SSH_KEY secret}"
    LOGIN=(sshpass -e)
    echo "login: password"
fi

# Run a script on the server: as root when we log in as root, otherwise as
# the login user (which then needs sudo for install steps).
remote_root() { "${LOGIN[@]}" ssh "${SSH_OPTS[@]}" "$VPS_USER@$VPS_HOST" "sudo -n bash -s" ; }
remote_app() {
    if [ "$VPS_USER" = root ]; then
        "${LOGIN[@]}" ssh "${SSH_OPTS[@]}" "$VPS_USER@$VPS_HOST" "sudo -u $APP_USER -H bash -s"
    else
        "${LOGIN[@]}" ssh "${SSH_OPTS[@]}" "$VPS_USER@$VPS_HOST" "bash -s"
    fi
}
# Never let a password reach the log, even one GitHub does not know about.
scrub() { sed -E 's/(Password:[[:space:]]*).*/\1(hidden - set by the ADMIN_PASSWORD secret)/; s/(DASHBOARD_PASSWORD=).*/\1(hidden)/; s#(mysql\+pymysql://[^:]+:)[^@]+@#\1(hidden)@#'; }

copy_code() {
    echo "== Copying the code to $APP_DIR"
    printf 'set -e\nmkdir -p %q\nid -u %q >/dev/null\n' "$APP_DIR" "$APP_USER" | remote_root
    printf 'command -v rsync >/dev/null || (apt-get update -q >/dev/null && apt-get install -y -q rsync >/dev/null)\nchown %q:%q %q\n' \
        "$APP_USER" "$APP_USER" "$APP_DIR" | remote_root
    local excludes=(--exclude .git/ --exclude .github/ --exclude node_modules/ --exclude venv/ --exclude logs/
                    --exclude 'database/*.db*' --exclude .env --exclude .encryption.key --exclude .session_key
                    --exclude '__pycache__/' --exclude config.yaml)
    "${LOGIN[@]}" rsync -az --delete-after "${excludes[@]}" --rsync-path="sudo -n rsync" \
        --chown="$APP_USER:$APP_USER" -e "ssh ${SSH_OPTS[*]}" ./ "$VPS_USER@$VPS_HOST:$APP_DIR/" || return 1
    # config.yaml: the server's copy is kept (admin settings live there) unless
    # asked to replace it; a first install gets the repository's.
    local cfg_mode=(--ignore-existing)
    [ "${OVERWRITE_CONFIG:-false}" = true ] && cfg_mode=()
    "${LOGIN[@]}" rsync -az "${cfg_mode[@]}" --rsync-path="sudo -n rsync" --chown="$APP_USER:$APP_USER" \
        -e "ssh ${SSH_OPTS[*]}" config.yaml "$VPS_USER@$VPS_HOST:$APP_DIR/config.yaml" || return 1
    echo "  done"
}

write_env_secrets() {
    # Fills .env from the repository secrets, only where given; .env is
    # created from .env.example if missing. Values travel on stdin, never on
    # a command line.
    {
        printf 'cd %q\n' "$APP_DIR"
        cat <<'SH'
set -e
[ -f .env ] || (umask 077; cp .env.example .env)
chmod 600 .env
set_env() {
    python3 - "$1" "$2" <<'PY'
import sys, re, pathlib
key, val = sys.argv[1], sys.argv[2]
p = pathlib.Path('.env'); s = p.read_text()
line = f'{key}={val}'
s, n = re.subn(rf'(?m)^{re.escape(key)}=.*$', lambda m: line, s)
if not n:
    s = s.rstrip('\n') + '\n' + line + '\n'
p.write_text(s)
PY
}
SH
        [ -n "${ADMIN_EMAIL:-}" ] && printf 'set_env ADMIN_EMAIL %q\n' "$ADMIN_EMAIL"
        [ -n "${ADMIN_PASSWORD:-}" ] && printf 'set_env DASHBOARD_PASSWORD %q\n' "$(trim "$ADMIN_PASSWORD")"
        [ -n "${TELEGRAM_BOT_TOKEN:-}" ] && printf 'set_env TELEGRAM_BOT_TOKEN %q\n' "$TELEGRAM_BOT_TOKEN"
        cat <<'SH'
printf '  .env: admin email %s, admin password %s, Telegram %s\n' \
    "$(grep -q '^ADMIN_EMAIL=.' .env && echo set || echo default)" \
    "$(grep -q '^DASHBOARD_PASSWORD=.' .env && echo set || echo MISSING)" \
    "$(grep -q '^TELEGRAM_BOT_TOKEN=.' .env && echo set || echo 'not set')"
SH
    } | remote_app
}

case "$TASK" in
check)
    cat <<'SH' | remote_root
echo "== Server"; hostname; hostname -I | awk '{print "  IP " $1}'; lsb_release -ds 2>/dev/null || head -1 /etc/os-release
free -m | awk 'NR==2 {print "  memory " $2 " MB, used " $3 " MB"}'; swapon --noheadings | awk '{print "  swap " $3}'
df -h / | awk 'NR==2 {print "  disk " $2 ", free " $4}'
echo "== Login user for the app"; id ubuntu 2>/dev/null || echo "  no ubuntu user"; sudo -n -u ubuntu sudo -n true 2>/dev/null && echo "  ubuntu has passwordless sudo" || echo "  ubuntu has NO passwordless sudo"
echo "== Services"; systemctl list-units --type=service --state=running --no-pager --plain | grep -E "tradingbot|signaldeck|vizhi|shadow|nginx|mariadb|mysql|clp-|docker|apache" | awk '{print "  " $1}'
echo "== Ports"; ss -ltnp | awk 'NR>1 && ($4 ~ /:(80|443|5000|3306)$/) {print "  " $4 " " $NF}'
echo "== Old install"; ls -d /home/ubuntu/trading-bot 2>/dev/null || echo "  none"; ls -d /home/ubuntu/vizhi-edge 2>/dev/null && echo "  (new install folder exists)"
echo "== Exchanges from this server"
echo "  binance $(curl -s -o /dev/null -w '%{http_code}' --max-time 15 https://fapi.binance.com/fapi/v1/ping)"
echo "  gate    $(curl -s -o /dev/null -w '%{http_code}' --max-time 15 https://api.gateio.ws/api/v4/futures/usdt/contracts/BTC_USDT)"
echo "== Clock"; timedatectl show -p NTPSynchronized --value 2>/dev/null | sed 's/^/  NTP synchronised: /'
echo "== nginx sites already here (install must not break them)"
for f in /etc/nginx/sites-enabled/* /etc/nginx/conf.d/*.conf; do
    [ -e "$f" ] || continue
    names="$(grep -hoE 'server_name[^;]*' "$f" 2>/dev/null | sed 's/server_name[[:space:]]*//' | sort -u | tr '\n' ' ')"
    flag=""; grep -q default_server "$f" 2>/dev/null && flag=" [default_server]"
    echo "  $f: ${names:--}$flag"
done
echo "== Vizhi nginx files"; stat -c '  %A %U %n' /etc/nginx/conf.d /etc/nginx/sites-enabled /etc/nginx/sites-available; ls -l --time-style=+%F_%T /etc/nginx/conf.d/vizhi-* /etc/nginx/snippets/vizhi-* /etc/nginx/sites-enabled/vizhi-* 2>/dev/null | awk '{print "  " $6 " " $7 " " $8 " " $9 " " $10}'
grep -rln "vizhi-cloudflare-ip" /etc/nginx 2>/dev/null | sed 's/^/  referenced in /'
echo "== Docker containers"; docker ps -a --format '  {{.Names}} | {{.Image}} | {{.Status}} | {{.Ports}}' 2>/dev/null | head -20 || true
echo "== Certificates"; ls /etc/letsencrypt/live 2>/dev/null | grep -v README | sed 's/^/  /' || true
echo "== DNS"
echo "  public IP of this server: $(curl -s --max-time 5 http://metadata.tencentyun.com/latest/meta-data/public-ipv4 || echo unknown)"
for h in vizhi.me app.vizhi.me www.vizhi.me; do echo "  $h -> $(getent ahostsv4 "$h" | awk 'NR==1 {print $1}')"; done
echo "== Scheduled jobs"; echo "  root crontab lines $(crontab -l 2>/dev/null | grep -cv '^#' || true), ubuntu crontab lines $(crontab -u ubuntu -l 2>/dev/null | grep -cv '^#' || true)"
SH
    ;;
security)
    # Read-only: what an attacker on the internet meets, and how secrets sit.
    { printf 'APP=%q\n' "$APP_DIR"; cat <<'SH'
echo "== SSH (effective settings)"
sshd -T 2>/dev/null | grep -Ei '^(port|permitrootlogin|passwordauthentication|kbdinteractiveauthentication|pubkeyauthentication|maxauthtries|x11forwarding) ' | sed 's/^/  /'
echo "== SSH: users with a password and a login shell"
awk -F: '($7 !~ /(nologin|false|sync)$/) {print $1}' /etc/passwd | while read u; do
    st="$(passwd -S "$u" 2>/dev/null | awk '{print $2}')"; [ "$st" = P ] && echo "  $u"; done
echo "== Failed SSH logins, last 24 h"
n="$(journalctl -u ssh -u sshd --since '24 hours ago' --no-pager 2>/dev/null | grep -cE 'Failed password|Invalid user|authentication failure')"
echo "  $n"
journalctl -u ssh -u sshd --since '24 hours ago' --no-pager 2>/dev/null | grep -oE 'from [0-9a-f.:]+' | sort | uniq -c | sort -rn | head -5 | sed 's/^/  /'
echo "== fail2ban"; echo "  $(systemctl is-active fail2ban 2>/dev/null || true)"
echo "== Firewall (ufw)"; ufw status 2>/dev/null | head -8 | sed 's/^/  /'
echo "== Listening on public interfaces"
ss -ltnup 2>/dev/null | awk 'NR>1 && $5 !~ /^(127\.|\[::1\]|\[::ffff:127)/ {print "  " $1 " " $5 " " $NF}'
echo "== Automatic security updates"; echo "  unattended-upgrades: $(systemctl is-enabled unattended-upgrades 2>/dev/null | head -1) / $(systemctl is-active unattended-upgrades 2>/dev/null | head -1)"
echo "  upgradable packages: $(apt list --upgradable 2>/dev/null | grep -c upgradable) ($(apt list --upgradable 2>/dev/null | grep -ci security) from security)"
echo "  reboot required: $([ -f /var/run/reboot-required ] && echo yes || echo no)"
echo "== Secret files (mode owner name)"
for f in "$APP/.env" "$APP/.encryption.key" "$APP/.session_key" "$APP/config.yaml"; do stat -c '  %a %U %n' "$f" 2>/dev/null; done
echo "  backups: $(stat -c '%a %U' /home/ubuntu/db-backups 2>/dev/null || echo none yet)"
echo "== Encryption key the app uses (first one found wins)"
for f in /etc/tradingbot/encryption.key "$APP/.encryption.key"; do
    [ -e "$f" ] && stat -c '  %a %U:%G %n' "$f" && break; done
stat -c '  %a %U:%G %n' /etc/tradingbot 2>/dev/null
echo "== Accounts and services from other projects"
for u in deploy gitlab-runner lighthouse; do id "$u" >/dev/null 2>&1 && echo "  user $u: shell $(getent passwd "$u" | cut -d: -f7)"; done
for s in gitlab-runner docker; do echo "  $s: $(systemctl is-active "$s" 2>/dev/null | head -1), $(systemctl is-enabled "$s" 2>/dev/null | head -1)"; done
if systemctl cat gitlab-runner >/dev/null 2>&1; then
    systemctl show -p ActiveEnterTimestamp,TriggeredBy,WantedBy,UnitFileState gitlab-runner | sed 's/^/    /'
fi
echo "  root crontab (long tokens hidden):"
crontab -l 2>/dev/null | grep -v '^#' | sed -E 's/[A-Za-z0-9_-]{24,}/<hidden>/g' | cut -c1-160 | sed 's/^/    /'
[ -s /etc/rc.local ] && grep -v '^#' /etc/rc.local | sed -E 's/[A-Za-z0-9_-]{24,}/<hidden>/g' | sed 's/^/    rc.local: /' || true
echo "== MariaDB"; ss -ltn | awk '$4 ~ /:3306$/ {print "  listening on " $4}'
echo "  usable accounts with an empty password: $(mysql -N -e "SELECT IFNULL(GROUP_CONCAT(CONCAT(User,'@',Host)),'none') FROM mysql.global_priv WHERE JSON_VALUE(priv,'$.authentication_string')='' AND JSON_VALUE(priv,'$.plugin') IN ('mysql_native_password','') AND IFNULL(JSON_VALUE(priv,'$.account_locked'),'false') <> 'true'" 2>/dev/null || echo '?')"
echo "== nginx"; echo "  version shown to visitors: $(nginx -T 2>/dev/null | grep -qE '^\s*server_tokens\s+off' && echo no || echo yes)"
echo "== sudo without password"; grep -rhE 'NOPASSWD' /etc/sudoers /etc/sudoers.d 2>/dev/null | grep -v '^#' | sed 's/^/  /'
SH
    } | remote_root
    ;;
harden)
    # The owner's go-ahead, 2026-11-18: switch off the old fone ERP GitLab
    # runner, close the unused 8433-8443 range, install pending updates.
    # Nothing is deleted; the runner can be started again.
    cat <<'SH' | remote_root
set -e
echo "== firewall"
if ufw status | grep -q '^8433:8443/tcp'; then
    ufw --force delete allow 8433:8443/tcp >/dev/null && echo "  8433-8443 closed"
else
    echo "  8433-8443 was not open"
fi
echo "== updates"
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a
apt-get update -q >/dev/null
before="$(apt list --upgradable 2>/dev/null | grep -c upgradable || true)"
apt-get -y -q -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold upgrade >/tmp/vizhi-upgrade.log 2>&1 \
    || { tail -20 /tmp/vizhi-upgrade.log; exit 1; }
after="$(apt list --upgradable 2>/dev/null | grep -c upgradable || true)"
echo "  $before upgradable before, $after after (held back ones need a full upgrade)"
echo "  reboot required: $([ -f /var/run/reboot-required ] && echo YES || echo no)"
# After the upgrade, not before: upgrading the gitlab-runner package enables
# its service again (it did on 2026-11-18). Held, so later upgrades - the
# daily automatic ones too - cannot switch it back on.
echo "== gitlab-runner (left by an earlier project)"
if systemctl cat gitlab-runner >/dev/null 2>&1; then
    systemctl disable --now gitlab-runner >/dev/null 2>&1 || true
    dpkg -s gitlab-runner >/dev/null 2>&1 && apt-mark hold gitlab-runner >/dev/null && echo "  package held"
fi
echo "  $(systemctl is-active gitlab-runner 2>/dev/null | head -1), $(systemctl is-enabled gitlab-runner 2>/dev/null | head -1)"
SH
    rc=$?
    printf 'cd %q && bash deploy/health.sh\n' "$APP_DIR" | remote_app 2>&1 | scrub
    hc="${PIPESTATUS[1]}"
    [ "$rc" = 0 ] || exit "$rc"
    exit "$hc"
    ;;
ssh-key-install)
    # Adds one PUBLIC key to the login user's authorized_keys (idempotent).
    key="$(trim "${PUBLIC_KEY:-}")"
    if ! [[ "$key" =~ ^ssh-ed25519\ AAAA[0-9A-Za-z+/=]+(\ [A-Za-z0-9@._-]+)?$ ]]; then
        echo "::error::public_key must be one ssh-ed25519 public key line"; exit 2
    fi
    { printf 'key=%q\n' "$key"; cat <<'SH'
set -e
install -d -m 700 "$HOME/.ssh"
touch "$HOME/.ssh/authorized_keys"; chmod 600 "$HOME/.ssh/authorized_keys"
grep -qxF "$key" "$HOME/.ssh/authorized_keys" || printf '%s\n' "$key" >> "$HOME/.ssh/authorized_keys"
printf '%s\n' "$key" | ssh-keygen -lf - | sed 's/^/  installed: /'
SH
    } | remote_app
    ;;
ssh-password-off)
    # Only over a key login, so the switch cannot lock this workflow out. A
    # timer puts the old setting back after 3 minutes unless a NEW key login
    # gets in and stops it.
    if [ -z "$KEYFILE" ]; then
        echo "::error::Add the VPS_SSH_KEY secret first - password logins are only switched off over a key login."; exit 2
    fi
    cat <<'SH' | remote_root || exit 1
set -e
f=/etc/ssh/sshd_config.d/00-vizhi-hardening.conf
printf '%s\n' '# written by vizhi-edge deploy/ci_server.sh (task ssh-password-off)' \
    'PasswordAuthentication no' 'KbdInteractiveAuthentication no' 'PermitRootLogin prohibit-password' \
    'X11Forwarding no' 'MaxAuthTries 3' > "$f.new"
mv "$f.new" "$f"
sshd -t || { rm -f "$f"; echo "FAIL: sshd rejected the setting - removed, nothing reloaded"; exit 1; }
systemctl stop vizhi-ssh-revert.timer >/dev/null 2>&1 || true
systemctl reset-failed vizhi-ssh-revert.service vizhi-ssh-revert.timer >/dev/null 2>&1 || true
systemd-run --quiet --unit vizhi-ssh-revert --on-active=180 /bin/sh -c "rm -f $f; systemctl reload ssh || systemctl reload sshd"
systemctl reload ssh || systemctl reload sshd
echo "  set; reverts by itself in 3 minutes unless confirmed"
SH
    sleep 3
    if printf 'systemctl stop vizhi-ssh-revert.timer\nsshd -T | grep -Ei "^(passwordauthentication|permitrootlogin|x11forwarding|maxauthtries) " | sed "s/^/  /"\n' | remote_root; then
        echo "  new key login worked - confirmed, kept"
    else
        echo "::error::A new key login failed - the setting reverts by itself within 3 minutes."; exit 1
    fi
    if [ -n "${SSHPASS:-}" ] && sshpass -e ssh -p "${VPS_PORT:-22}" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20 \
            -o PubkeyAuthentication=no -o PreferredAuthentications=password "$VPS_USER@$VPS_HOST" true 2>/dev/null; then
        echo "::error::a password login still works"; exit 1
    fi
    echo "  password login refused: yes"
    ;;
reboot)
    # Only with no real-money position or resting order on ANY account:
    # nothing is left unwatched while the server is down. Services start
    # again by themselves (systemd); run `status` a minute or two later.
    printf 'cd %q && venv/bin/python -B - <<"PY"\n%s\nPY\n' "$APP_DIR" "$(cat <<'PY'
import os, sys
from dotenv import dotenv_values
from sqlalchemy import create_engine, text
e = create_engine(dotenv_values('.env')['DATABASE_URL'])
with e.connect() as c:
    n = c.execute(text("SELECT COUNT(*) FROM trades WHERE status IN ('OPEN','PENDING') "
                       "AND (is_paper = 0 OR is_paper IS NULL)")).scalar()
print(f'real-money open positions / resting orders: {n}')
sys.exit(0 if n == 0 else 3)
PY
)" | remote_app || { echo "::error::Not rebooting: real-money positions or orders are open."; exit 1; }
    printf 'systemd-run --quiet --on-active=5 /bin/systemctl reboot && echo "rebooting in 5 seconds (reboot required: $([ -f /var/run/reboot-required ] && echo yes || echo no))"\n' | remote_root
    ;;
tools-sync)
    # Only tools/ (operator scripts run by these tasks). The engine and the
    # dashboard never import them, so nothing is restarted - safe while real
    # positions are open.
    "${LOGIN[@]}" rsync -az --rsync-path="sudo -n rsync" --chown="$APP_USER:$APP_USER" \
        --exclude '__pycache__/' -e "ssh ${SSH_OPTS[*]}" tools/ "$VPS_USER@$VPS_HOST:$APP_DIR/tools/" || exit 1
    echo "tools/ copied; services not restarted"
    ;;
pair-check)
    # Read-only. Copies tools/ first (as tools-sync: no restart), then reports
    # the pairs whose candles fail - public market data, no key used.
    "${LOGIN[@]}" rsync -az --rsync-path="sudo -n rsync" --chown="$APP_USER:$APP_USER" \
        --exclude '__pycache__/' -e "ssh ${SSH_OPTS[*]}" tools/ "$VPS_USER@$VPS_HOST:$APP_DIR/tools/" || exit 1
    printf 'cd %q && venv/bin/python -B tools/pair_check.py\n' "$APP_DIR" | remote_app 2>&1 | scrub
    exit "${PIPESTATUS[1]}"
    ;;
adaptive-check)
    # Read-only: copies tools/ (no restart), then why Adaptive is or is not
    # trading - the accounts on it, Pro, the market filter's reasons, BTC now.
    "${LOGIN[@]}" rsync -az --rsync-path="sudo -n rsync" --chown="$APP_USER:$APP_USER" \
        --exclude '__pycache__/' -e "ssh ${SSH_OPTS[*]}" tools/ "$VPS_USER@$VPS_HOST:$APP_DIR/tools/" || exit 1
    printf 'cd %q && venv/bin/python -B tools/adaptive_check.py\n' "$APP_DIR" | remote_app 2>&1 | scrub
    exit "${PIPESTATUS[1]}"
    ;;
gate-universe)
    # Read-only: copies tools/ (no restart), then the Gate ranking split into
    # the pairs scanned now and the Gate-only ones. Public data, no key.
    "${LOGIN[@]}" rsync -az --rsync-path="sudo -n rsync" --chown="$APP_USER:$APP_USER" \
        --exclude '__pycache__/' -e "ssh ${SSH_OPTS[*]}" tools/ "$VPS_USER@$VPS_HOST:$APP_DIR/tools/" || exit 1
    printf 'cd %q && venv/bin/python -B tools/gate_universe.py\n' "$APP_DIR" | remote_app 2>&1 | scrub
    exit "${PIPESTATUS[1]}"
    ;;
trade-activity)
    # Read-only: copies tools/ (no restart), then the account's recent trades
    # and entry checks next to the admin's.
    if [ -z "${ACCOUNT:-}" ]; then echo "::error::Fill in the account input (email or name)."; exit 2; fi
    "${LOGIN[@]}" rsync -az --rsync-path="sudo -n rsync" --chown="$APP_USER:$APP_USER" \
        --exclude '__pycache__/' -e "ssh ${SSH_OPTS[*]}" tools/ "$VPS_USER@$VPS_HOST:$APP_DIR/tools/" || exit 1
    printf 'cd %q && venv/bin/python -B tools/trade_activity.py --account %q\n' "$APP_DIR" "$ACCOUNT" | remote_app 2>&1 | scrub
    exit "${PIPESTATUS[1]}"
    ;;
fail2ban)
    # SSH is open to the internet for this workflow (GitHub's runners have no
    # fixed address). fail2ban bans an address after repeated failed logins;
    # this workflow logs in correctly, so it is never banned.
    cat <<'SH' | remote_root
set -e
command -v fail2ban-client >/dev/null || (apt-get update -q >/dev/null && DEBIAN_FRONTEND=noninteractive apt-get install -y -q fail2ban >/dev/null)
# read sshd's log file where there is one, else the journal
backend=auto; [ -f /var/log/auth.log ] || backend=systemd
printf '%s\n' '# written by vizhi-edge deploy/ci_server.sh (task fail2ban)' '[sshd]' 'enabled  = true' \
    "backend  = $backend" 'maxretry = 5' 'findtime = 10m' 'bantime  = 1h' 'bantime.increment = true' \
    'bantime.maxtime = 1w' 'ignoreip = 127.0.0.1/8 ::1' > /etc/fail2ban/jail.d/vizhi-sshd.local
fail2ban-client -t >/dev/null
systemctl enable fail2ban >/dev/null 2>&1
systemctl restart fail2ban
sleep 3
echo "fail2ban: $(systemctl is-active fail2ban)"
fail2ban-client status sshd | sed 's/^/  /'
SH
    ;;
retire-report|retire-apply)
    copy_code || exit 1
    arg=""; [ "$TASK" = retire-apply ] && arg="--apply"
    printf 'cd %q && bash deploy/retire_old.sh %s\n' "$APP_DIR" "$arg" | remote_app
    ;;
install)
    copy_code || exit 1
    if [ -z "${ADMIN_PASSWORD:-}" ]; then
        echo "::error::Add the ADMIN_PASSWORD repository secret (12+ characters) before installing."
        exit 1
    fi
    write_env_secrets || exit 1
    printf 'cd %q && bash deploy/install.sh\n' "$APP_DIR" | remote_app 2>&1 | scrub
    exit "${PIPESTATUS[1]}"
    ;;
update)
    copy_code || exit 1
    write_env_secrets || exit 1
    printf 'cd %q && bash deploy/update.sh --no-pull\n' "$APP_DIR" | remote_app 2>&1 | scrub
    exit "${PIPESTATUS[1]}"
    ;;
status)
    {
        printf 'cd %q && bash deploy/health.sh; echo "== last engine lines"; tail -n 25 logs/bot.log 2>/dev/null | cut -c1-220\n' "$APP_DIR"
        cat <<'SH'
echo "== Through nginx, the way a visitor arrives"
pub="$(curl -s --max-time 5 http://metadata.tencentyun.com/latest/meta-data/public-ipv4 || true)"
for ip in $(hostname -I | awk '{print $1}') $pub; do
    for h in app.vizhi.me vizhi.me www.vizhi.me unknown.invalid; do
        code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -H "Host: $h" "http://$ip/")"; rc=$?
        echo "  $h via $ip: HTTP $code (curl exit $rc: 0 ok, 7 refused, 28 timeout, 52 closed without answer)"
    done
done
for h in app.vizhi.me vizhi.me www.vizhi.me; do
    code="$(curl -sk -o /dev/null -w '%{http_code}' --max-time 10 --resolve "$h:443:127.0.0.1" "https://$h/")"; rc=$?
    echo "  https://$h on this server: HTTP $code (curl exit $rc)"
done
echo "== certificates"; sudo sh -c 'for f in /etc/nginx/snippets/vizhi-edge-tls-*.conf; do [ -e "$f" ] && head -1 "$f"; done' | sed 's/^# written by deploy\/enable_https.sh for /  /' 
echo "== nginx listen lines"; sudo sh -c "grep -H -E '^[[:space:]]*(listen|server_name|return)' /etc/nginx/sites-enabled/*" | sed 's/^/  /'
echo "== /etc/nginx"; sudo stat -c '  %A %U %n' /etc/nginx
SH
    } | remote_app 2>&1 | scrub
    ;;
https)
    copy_code || exit 1
    printf 'cd %q && bash deploy/install.sh && bash deploy/enable_https.sh\n' "$APP_DIR" | remote_app 2>&1 | scrub
    exit "${PIPESTATUS[1]}"
    ;;
admin-login)
    # Why the owner cannot sign in; makes the admin password the ADMIN_PASSWORD
    # secret if it is not already. The password travels inside the script on
    # stdin and reaches the tool on a pipe - never a command line or the log.
    if [ -z "${ADMIN_PASSWORD:-}" ]; then
        echo "::error::Add the ADMIN_PASSWORD repository secret first."; exit 1
    fi
    {
        printf 'cd %q\npw=%q\n' "$APP_DIR" "$ADMIN_PASSWORD"
        cat <<'SH'
printf '%s' "$pw" | venv/bin/python -B tools/admin_login.py --set-from-stdin; rc=$?
unset pw
# a restart clears any sign-in lockout (kept in the dashboard's memory)
[ "$rc" = 0 ] && sudo systemctl restart vizhi-edge-web && bash deploy/health.sh
exit "$rc"
SH
    } | remote_app 2>&1 | scrub
    exit "${PIPESTATUS[1]}"
    ;;
admin-strategy)
    case "${STRATEGY:-}" in supply_demand|supply_demand_v2|adaptive) ;;
        *) echo "::error::unknown strategy '${STRATEGY:-}'"; exit 2 ;; esac
    extra=""; [ "${CLOSE_PAPER:-false}" = true ] && extra="--close-paper-first"
    [ "${RESTART_REAL:-false}" = true ] && extra="$extra --restart-real"
    acct=""; [ -n "${ACCOUNT:-}" ] && acct="--account $(printf '%q' "$ACCOUNT")"
    printf 'cd %q && venv/bin/python -B tools/admin_strategy.py %q %s %s\n' "$APP_DIR" "$STRATEGY" "$acct" "$extra" \
        | remote_app 2>&1 | scrub
    exit "${PIPESTATUS[1]}"
    ;;
live-check|live-start)
    if [ -z "${ACCOUNT:-}" ]; then echo "::error::Fill in the account input (email or name)."; exit 2; fi
    apply=""; [ "$TASK" = live-start ] && apply="--apply"
    printf 'cd %q && venv/bin/python -B tools/go_live.py --account %q %s\n' "$APP_DIR" "$ACCOUNT" "$apply" \
        | remote_app 2>&1 | scrub
    exit "${PIPESTATUS[1]}"
    ;;
telegram-owner)
    # Copies the admin's linked chat into TELEGRAM_CHAT_ID and restarts; until
    # the admin has linked, prints a one-time code to send to the bot.
    printf 'cd %q && venv/bin/python -B tools/telegram_owner.py; rc=$?\n[ "$rc" = 0 ] || exit "$rc"\nsudo systemctl restart tradingbot vizhi-edge-web && bash deploy/health.sh\n' "$APP_DIR" \
        | remote_app 2>&1 | scrub
    rc="${PIPESTATUS[1]}"
    [ "$rc" = 3 ] && { echo "::notice::Send the code above to the bot, then run this task again."; exit 0; }
    exit "$rc"
    ;;
*)
    echo "::error::unknown task $TASK"; exit 2 ;;
esac
