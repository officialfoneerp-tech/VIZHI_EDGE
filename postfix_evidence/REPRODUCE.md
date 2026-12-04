# Post-fix verification reproductions

Use a disposable checkout of the audit branch. Its parent is the reviewed source `1b82159887a1a7a3eed91b4c6aac45dcd6b9220c`. The fixtures use local databases and synthetic venue responses. Never run these commands against a production database or with an implementation worktree as the current directory.

## Fresh runtime and original/full suites

```bash
python3 -m venv .fresh-venv
.fresh-venv/bin/python -m pip install -r requirements.txt
.fresh-venv/bin/python -m pip check
.fresh-venv/bin/python -m pip freeze
.fresh-venv/bin/python -m pip install pytest==9.2.0 playwright==1.65.3
npm ci
.fresh-venv/bin/python -m playwright install chromium
mkdir -p .postfix-local
git fetch https://github.com/officialfoneerp-tech/VIZHI_EDGE.git 6ecf80960b71c9ee80e95f8c29256c7177ad837f
git show 6ecf80960b71c9ee80e95f8c29256c7177ad837f:audit_evidence/independent_audit_cases.py > .postfix-local/original_cases.py
cmp .postfix-local/original_cases.py tests/test_independent_audit_cases.py
bash postfix_evidence/run-suites.sh all
```

The suite runner uses port 43367 and separate disposable schemas for normal staging and the audit's MariaDB cases. It shuts down its own process. Existing mail, venue and database credentials are unnecessary. The audited environment supplied Node browser dependencies and Chromium separately. The full suite log records the final counts.

## Focused acceptance and infrastructure checks

```bash
PYTHONPATH="$PWD:$PWD/tests" .fresh-venv/bin/python -m pytest -q -p no:cacheprovider postfix_evidence/postfix_checks.py
PYTHONPATH="$PWD:$PWD/tests" .fresh-venv/bin/python -m pytest -q -p no:cacheprovider postfix_evidence/postfix_checks.py -k 'test_F03 or test_F12 or test_F15'
bash postfix_evidence/run-drills.sh all
AUDIT_SERIAL_ACCOUNTS=48 AUDIT_SERIAL_DELAY_S=.04 AUDIT_SERIAL_PAIRS=20 bash postfix_evidence/run-drills.sh serial
```

The 24 focused cases assert original acceptance or safe paper invariants. On the pinned source expect 24 failures. The drill harness uses a second loopback-only disposable MariaDB instance on port 43368. It verifies all restored tables, tests the synthetic missing-user case, and runs the marked serial workload. It then runs the concurrent ownership fixture on MariaDB. The expected failure from that last check causes the drill script to exit 1. Run it in a scratch copy if you want to retain the existing evidence JSON files exactly.

## Research and release checks

```bash
sha256sum -c docs/recovery/research_artifact_hashes.txt
PYTHONPATH="$PWD:$PWD/tools" .fresh-venv/bin/python postfix_evidence/replay_adaptive_once.py
.fresh-venv/bin/python -m compileall -q main.py core database dashboard tools
git ls-files 'deploy/*.sh' | xargs -r -n 1 bash -n
node --test tests/js/ve_core.test.js
bandit -r core database dashboard main.py -ll -f json
pip-audit --vulnerability-service osv --no-deps --disable-pip -r postfix_evidence/clean-install-freeze.txt
PYTHONPATH="$PWD:$PWD/tests" .fresh-venv/bin/python tools/ui_audit.py --port 45119 --out "$(mktemp -d /tmp/vizhi-postfix-ui.XXXXXXXX)"
git archive --format=tar 1b82159887a1a7a3eed91b4c6aac45dcd6b9220c | gzip -n | sha256sum
```

For the single Adaptive replay, supply the prior local public candle cache with `AUDIT_CANDLE_CACHE` and the prior public funding cache with `AUDIT_FUNDING_CACHE`. Each candle file is verified against its cache manifest and compared against the pinned committed manifest. The readback attributes funds to the diagnostic data only. No extra historical runs are required for the causality case or the Gold/Oil finding. Read `gold_oil_halves.json` under `docs/recovery` and check the reported PFs against the project gate.

All diagnostic scripts use disposable resources. Raw venue data, environment directories, credentials and database contents are excluded from the evidence commit.
