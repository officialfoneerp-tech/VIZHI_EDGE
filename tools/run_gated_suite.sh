#!/usr/bin/env bash
# Reproducible full regression run with EVERY environment gate enabled.
#
# What it turns on:
#   * MariaDB: three disposable schemas (staging, defect, native) reached on the
#     exact host/port/database the gated tests assert, via tools/test_env_mariadb.sh
#   * UI: node_modules from package.json (tailwindcss + playwright; browsers
#     from ~/.cache/ms-playwright)
#   * no-lookahead: the committed real-market fixture (tests/fixtures)
#
# It writes a log whose first lines state the tested commit, the date, the
# command and the gate status, so the log is self-describing at any HEAD.
#
#   bash tools/run_gated_suite.sh [extra pytest args]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
OUT="${GATED_LOG:-research/external_tech/evidence/audit/v16_6_full_suite_gated.log}"

# Resolve a project interpreter BEFORE starting anything disposable, so a bad
# PYTHON cannot leave schemas and forwarders running (round-5 audit F2).: PYTHON=... wins, then the checkout's own
# venv/.venv, then the two host venvs used by this deployment, then python3.
# A candidate is accepted only if it can import the test dependencies, so a
# bare system python cannot produce a 86-error collection run.
usable_python() {
    [ -x "$1" ] && timeout 20 "$1" -c 'import pandas, sqlalchemy' \
        >/dev/null 2>&1
}
PYTHON_BIN="${PYTHON:-}"
if [ -z "$PYTHON_BIN" ]; then
    for cand in .venv/bin/python venv/bin/python \
                /home/ubuntu/edge-v14/.venv/bin/python \
                /home/ubuntu/edge/.venv/bin/python; do
        if usable_python "$cand"; then PYTHON_BIN="$cand"; break; fi
    done
fi
PYTHON_BIN="${PYTHON_BIN:-$(command -v python3)}"
if ! usable_python "$PYTHON_BIN"; then
    echo "STOP: $PYTHON_BIN cannot import pandas/sqlalchemy; set PYTHON=..." >&2
    exit 2
fi

eval "$(bash tools/test_env_mariadb.sh start >/dev/null)"
eval "$(bash tools/test_env_mariadb.sh urls)"
# The disposable environment never outlives this script, including on failure.
trap 'bash tools/test_env_mariadb.sh stop >/dev/null 2>&1 || true' EXIT

mkdir -p "$(dirname "$OUT")"
{
  echo "== VIZHI EDGE gated regression =="
  echo "tested_sha: $(git rev-parse HEAD)"
  echo "branch: $(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo detached)"
  echo "date_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "python: $("$PYTHON_BIN" -c 'import sys;print(sys.version.split()[0])')  ($PYTHON_BIN)"
  # Never print credentials: keep scheme, host, port and database only.
  redact() { echo "$1" | sed -E 's#(://)[^@/]*@#\1<redacted>@#'; }
  echo "gates: STAGING_DATABASE_URL=$(redact "$STAGING_DATABASE_URL")"
  echo "gates: AUDIT_DEFECT_DB_URL=$(redact "$AUDIT_DEFECT_DB_URL")"
  echo "gates: AUDIT_NATIVE_DB_URL=$(redact "$AUDIT_NATIVE_DB_URL")"
  echo "gates: node=$(node --version 2>/dev/null || echo absent) playwright=$([ -e node_modules/playwright ] && echo present || echo absent) tailwindcss=$([ -e node_modules/tailwindcss ] && echo present || echo absent)"
  echo "gates: committed no-lookahead fixture=$([ -e tests/fixtures/btc_1h_3100.csv.gz ] && echo present || echo absent)"
  echo "command: PYTHONPATH=.:tests $PYTHON_BIN -m pytest tests -q -rs $*"
  echo
} > "$OUT"

set +e
PYTHONPATH=.:tests "$PYTHON_BIN" -m pytest tests -q -rs "$@" 2>&1 | tee -a "$OUT"
rc=${PIPESTATUS[0]}
set -e
echo "RC=$rc" >> "$OUT"
echo "log: $OUT"
exit "$rc"
