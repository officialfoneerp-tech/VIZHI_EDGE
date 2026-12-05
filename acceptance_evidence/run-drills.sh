#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export PATH="$PATH:/usr/sbin"
export PYTHONPATH="$PWD:$PWD/tests"
unset DATABASE_URL STAGING_DATABASE_URL
audit_python=${AUDIT_PYTHON:-python3}
audit_output=${AUDIT_OUTPUT_DIR:-"$PWD/.acceptance-local"}
mkdir -p "$audit_output"
umask 077
audit_dir=$(mktemp -d /tmp/vizhi-postfix-drill.XXXXXXXX)
audit_socket=$audit_dir/db.sock
audit_user=$(id -un)
mariadb-install-db --no-defaults --datadir="$audit_dir/data" --auth-root-authentication-method=socket \
    --auth-root-socket-user="$audit_user" --skip-test-db >"$audit_dir/init.log" 2>&1
mariadbd --no-defaults --datadir="$audit_dir/data" --socket="$audit_socket" \
    --bind-address=127.0.0.1 --port=43368 --log-error="$audit_dir/server.log" \
    --pid-file="$audit_dir/server.pid" --innodb-buffer-pool-size=64M &
audit_pid=$!
trap 'mariadb-admin --no-defaults --socket="$audit_socket" -u"$audit_user" shutdown >/dev/null 2>&1 || kill "$audit_pid" 2>/dev/null || true; wait "$audit_pid" 2>/dev/null || true' EXIT
for _ in {1..50}; do
    mariadb-admin --no-defaults --socket="$audit_socket" -u"$audit_user" ping >/dev/null 2>&1 && break
    kill -0 "$audit_pid" || exit 2
    sleep .2
done
audit_pw=$("$audit_python" -c 'import secrets; print(secrets.token_hex(24))')
mariadb --no-defaults --socket="$audit_socket" -u"$audit_user" <<SQL
CREATE DATABASE vizhi_serial_test;
CREATE DATABASE vizhi_ownership_test;
CREATE DATABASE vizhi_native_test;
CREATE DATABASE vizhi_drill_source;
CREATE DATABASE vizhi_drill_target;
CREATE USER audit_local@'127.0.0.1' IDENTIFIED BY '${audit_pw}';
GRANT ALL ON vizhi_native_test.* TO audit_local@'127.0.0.1';
GRANT ALL ON vizhi_ownership_test.* TO audit_local@'127.0.0.1';
GRANT ALL ON vizhi_serial_test.* TO audit_local@'127.0.0.1';
GRANT ALL ON vizhi_drill_source.* TO audit_local@'127.0.0.1';
GRANT ALL ON vizhi_drill_target.* TO audit_local@'127.0.0.1';
SQL
audit_base="mysql+pymysql://audit_local:${audit_pw}@127.0.0.1:43368"
if [[ "${1:-all}" == all ]]; then
    AUDIT_RESTORE_SOURCE="$audit_base/vizhi_drill_source" AUDIT_RESTORE_TARGET="$audit_base/vizhi_drill_target" \
        "$audit_python" acceptance_evidence/restore_drill.py > "$audit_output/restore-drill.json"
fi
AUDIT_SERIAL_DB_URL="$audit_base/vizhi_serial_test" \
    "$audit_python" acceptance_evidence/serial_loop_probe.py > "$audit_output/serial-loop.json"
AUDIT_OWNERSHIP_DB_URL="$audit_base/vizhi_ownership_test" "$audit_python" -m pytest -q \
    acceptance_evidence/postfix_checks.py -k test_F12 > "$audit_output/mariadb-ownership.log" 2>&1
AUDIT_NATIVE_DB_URL="$audit_base/vizhi_native_test" "$audit_python" -m pytest -q \
    tests/test_acceptance_execution_evidence.py -k same_native > "$audit_output/native-ownership.log" 2>&1
