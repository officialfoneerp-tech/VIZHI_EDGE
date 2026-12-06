#!/usr/bin/env bash
# Start an audit-only MariaDB instance and run the selected check.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
audit_mode=${1:-regression}
shift || true
case "$audit_mode" in
    regression|baseline|all) ;;
    *) printf 'Usage: %s [regression|baseline|all] [pytest options]\n' "$0" >&2
       exit 2 ;;
esac
audit_python=${AUDIT_PYTHON:-python3}
audit_original=${AUDIT_ORIGINAL_SUITE:-"$PWD/.postfix-local/original_cases.py"}
audit_output=${AUDIT_OUTPUT_DIR:-"$PWD/.acceptance-local"}
mkdir -p "$audit_output"
export PATH="$PATH:/usr/sbin"
export PYTHONPATH="$PWD:$PWD/tests"
export TZ=UTC
unset DATABASE_URL
umask 077
audit_dir=$(mktemp -d /tmp/vizhi-codex-repro.XXXXXXXX)
audit_socket=$audit_dir/db.sock
audit_pid=

cleanup() {
    if [[ -n "$audit_pid" ]] && kill -0 "$audit_pid" 2>/dev/null; then
        if ! mariadb-admin --no-defaults --socket="$audit_socket" -u"$(id -un)" shutdown >/dev/null 2>&1; then
            kill "$audit_pid" 2>/dev/null || true
        fi
        wait "$audit_pid" 2>/dev/null || true
    fi
}
trap cleanup EXIT
printf 'Disposable audit database directory %s\n' "$audit_dir"
mariadb-install-db --no-defaults --datadir="$audit_dir/data" \
    --auth-root-authentication-method=socket --auth-root-socket-user="$(id -un)" --skip-test-db >"$audit_dir/install.log" 2>&1
mariadbd --no-defaults --datadir="$audit_dir/data" --socket="$audit_socket" \
    --log-error="$audit_dir/server.log" --pid-file="$audit_dir/server.pid" \
    --bind-address=127.0.0.1 --port=43367 --innodb-buffer-pool-size=64M &
audit_pid=$!
for _ in {1..50}; do
    if mariadb-admin --no-defaults --socket="$audit_socket" -u"$(id -un)" ping >/dev/null 2>&1; then
        break
    fi
    kill -0 "$audit_pid" 2>/dev/null || { cat "$audit_dir/server.log" >&2; exit 2; }
    sleep 0.2
done
mariadb-admin --no-defaults --socket="$audit_socket" -u"$(id -un)" ping >/dev/null

audit_db_password=$("$audit_python" -c 'from secrets import token_hex; print(token_hex(24))')
mariadb --no-defaults --socket="$audit_socket" -u"$(id -un)" <<SQL
CREATE DATABASE vizhi_defect_test;
CREATE DATABASE vizhi_edge_staging;
CREATE DATABASE vizhi_load_test;
CREATE DATABASE vizhi_restore_test;
CREATE USER audit_local@'127.0.0.1' IDENTIFIED BY '${audit_db_password}';
GRANT ALL ON vizhi_defect_test.* TO audit_local@'127.0.0.1';
GRANT ALL ON vizhi_edge_staging.* TO audit_local@'127.0.0.1';
GRANT ALL ON vizhi_load_test.* TO audit_local@'127.0.0.1';
GRANT ALL ON vizhi_restore_test.* TO audit_local@'127.0.0.1';
SQL
audit_url_prefix="mysql+pymysql://audit_local:${audit_db_password}@127.0.0.1:43367"
unset audit_db_password
case "$audit_mode" in
    all)
        export AUDIT_DEFECT_DB_URL="$audit_url_prefix/vizhi_defect_test"
        export STAGING_DATABASE_URL="$audit_url_prefix/vizhi_edge_staging"
        "$audit_python" -m pytest -q -ra -p no:cacheprovider --basetemp "$audit_dir/original" \
            "$audit_original" > "$audit_output/original-suite.log" 2>&1 || original_status=$?
        "$audit_python" -m pytest -q -ra -p no:cacheprovider --basetemp "$audit_dir/current" \
            tests > "$audit_output/full-suite.log" 2>&1 || full_status=$?
        "$audit_python" -m pytest -q -ra -p no:cacheprovider --basetemp "$audit_dir/acceptance" \
            acceptance_evidence/postfix_checks.py > "$audit_output/postfix-suite.log" 2>&1 || postfix_status=$?
        printf 'Original suite exit: %s\nFull suite exit: %s\nPost-fix suite exit: %s\n' \
            "${original_status:-0}" "${full_status:-0}" "${postfix_status:-0}"
        (( ${original_status:-0} == 0 && ${full_status:-0} == 0 && ${postfix_status:-0} == 0 ))
        ;;
    regression)
        AUDIT_DEFECT_DB_URL="$audit_url_prefix/vizhi_defect_test" "$audit_python" \
            -m pytest -q -p no:cacheprovider --basetemp "$audit_dir/original" "$audit_original" "$@" ;;
    baseline)
        STAGING_DATABASE_URL="$audit_url_prefix/vizhi_edge_staging" "$audit_python" \
            -m pytest -q -p no:cacheprovider --basetemp "$audit_dir/current" tests "$@" ;;

esac
