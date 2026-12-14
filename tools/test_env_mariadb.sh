#!/usr/bin/env bash
# Disposable MariaDB test environment for the gated regression suite.
#
# The gated tests hard-code 127.0.0.1:43367/vizhi_defect_test and
# 127.0.0.1:43368/vizhi_native_test, and read the staging schema on 3306. This
# script creates three THROWAWAY schemas on the local test MariaDB, grants a
# dedicated user, and forwards the two ports so the tests see the exact
# host/port/database tuples they assert. It never touches the live staging
# SQLite database or any production data.
#
#   bash tools/test_env_mariadb.sh start     # schemas, user, forwarders, URLs
#   bash tools/test_env_mariadb.sh stop      # stop forwarders, drop schemas
#   bash tools/test_env_mariadb.sh urls      # print the export lines only
#
# The password is generated per run into /tmp/ve-test-db.pass (0600) and never
# printed by the suite logs.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PASS_FILE=/tmp/ve-test-db.pass
USER_NAME=v16test
SCHEMAS=(vizhi_edge_staging vizhi_defect_test vizhi_native_test)
PORTS=(43367 43368)

mysql_root() { sudo mysql --batch --skip-column-names "$@"; }

start_forwarders() {
    for port in "${PORTS[@]}"; do
        if ! ss -lnt 2>/dev/null | grep -q ":$port "; then
            nohup socat "TCP-LISTEN:$port,bind=127.0.0.1,fork,reuseaddr" \
                TCP:127.0.0.1:3306 >/dev/null 2>&1 &
            echo $! >> /tmp/ve-test-db.forwards
        fi
    done
}

urls() {
    local pw
    pw="$(cat "$PASS_FILE")"
    echo "export STAGING_DATABASE_URL='mysql+pymysql://${USER_NAME}:${pw}@127.0.0.1:3306/vizhi_edge_staging'"
    echo "export AUDIT_DEFECT_DB_URL='mysql+pymysql://${USER_NAME}:${pw}@127.0.0.1:43367/vizhi_defect_test'"
    echo "export AUDIT_NATIVE_DB_URL='mysql+pymysql://${USER_NAME}:${pw}@127.0.0.1:43368/vizhi_native_test'"
}

case "${1:-start}" in
start)
    if [ ! -s "$PASS_FILE" ]; then
        umask 077
        head -c 24 /dev/urandom | base64 | tr -d '/+=' | head -c 24 > "$PASS_FILE"
    fi
    pw="$(cat "$PASS_FILE")"
    for schema in "${SCHEMAS[@]}"; do
        mysql_root -e "CREATE DATABASE IF NOT EXISTS \`$schema\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
    done
    mysql_root -e "CREATE USER IF NOT EXISTS '$USER_NAME'@'127.0.0.1' IDENTIFIED BY '$pw';"
    mysql_root -e "ALTER USER '$USER_NAME'@'127.0.0.1' IDENTIFIED BY '$pw';"
    mysql_root -e "GRANT ALL PRIVILEGES ON \`vizhi_edge_staging\`.* TO '$USER_NAME'@'127.0.0.1';"
    mysql_root -e "GRANT ALL PRIVILEGES ON \`vizhi_defect_test\`.* TO '$USER_NAME'@'127.0.0.1';"
    mysql_root -e "GRANT ALL PRIVILEGES ON \`vizhi_native_test\`.* TO '$USER_NAME'@'127.0.0.1';"
    mysql_root -e "FLUSH PRIVILEGES;"
    start_forwarders
    sleep 1
    urls | sed "s/$pw/<generated>/g"
    echo "MariaDB test environment ready (pass kept in $PASS_FILE)."
    ;;
stop)
    if [ -f /tmp/ve-test-db.forwards ]; then
        while read -r pid; do kill "$pid" 2>/dev/null || true; done < /tmp/ve-test-db.forwards
        rm -f /tmp/ve-test-db.forwards
    fi
    for schema in "${SCHEMAS[@]}"; do
        mysql_root -e "DROP DATABASE IF EXISTS \`$schema\`;"
    done
    echo "MariaDB test schemas dropped and forwarders stopped."
    ;;
urls)
    urls
    ;;
*)
    echo "usage: $0 {start|stop|urls}" >&2
    exit 2
    ;;
esac
