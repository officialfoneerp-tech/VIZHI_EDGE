# Reproduce the independent audit

Audited application source `c5ac7a2a7c2a527f0431fa1158df5afa44f408ab`. Run these commands from the separate audit checkout. The handoff branch is a direct child of the audited commit and changes only this documentation and evidence. Source paths and line numbers refer to the parent.

## Baseline and regression cases

Requirements for the verification environment were Python 3.12.3, pytest 9.2.0, Node 24.23.0, MariaDB 10.11.14, local nginx, and the dependencies used by the original baseline. Use an existing verification environment via `AUDIT_PYTHON` or the checkout's `.venv/bin/python`. A clean install from the shipped direct pins is itself a failed audit case, documented below. The baseline includes the repo's existing browser and nginx checks. The UI audit needs Python Playwright and its Chromium install.

```bash
bash audit_evidence/run_reproduction.sh baseline
bash audit_evidence/run_reproduction.sh regression
bash audit_evidence/run_reproduction.sh regression -k test_F03
```

The runner creates an ephemeral MariaDB instance on loopback port 43367, generates credentials in memory, and shuts that instance down on exit. It refuses to adopt a preexisting DB. F02 clears the fresh fixture's trades and daily totals as part of the test. Preserve the names and loopback settings if supplying the fixture independently.

The regression cases encode corrected invariants. On the pinned source expect exit 1, **40 failed**, with no skips when MariaDB starts. The three additional cases come from the F07 quantity steps and the two runners in R02. The baseline is separately expected to pass all 1,243 tests and 31 subtests in the audited environment. The attached logs are the completed audit evidence.

## Financial, strategy and infrastructure evidence

```bash
PYTHONPATH="$PWD:$PWD/tests" .venv/bin/python audit_evidence/check_test_sensitivity.py
.venv/bin/python audit_evidence/research_readback.py
bash audit_evidence/run_reproduction.sh load-restore
node --test tests/js/ve_core.test.js
.venv/bin/python -m compileall -q main.py core database dashboard tools
git ls-files 'deploy/*.sh' 'site/*.sh' | xargs -r -n 1 bash -n
```

The financial audit contains the independent gross, fee, funding and net numbers. For the settlement calculations use `-k 'test_F01 or test_F02 or test_F03 or test_F04 or test_F05 or test_F13 or test_F19'`. The research readback recomputes aggregates from the existing committed trade and validation artifacts. It uses no network or new historical run. The load runner uses synthetic OHLCV and checks all 250 CLOSE writes and an 11-table restore. It writes fresh load and restore evidence to the displayed temporary directory so the original audit artifacts stay intact.

To reproduce V07, render the bundled offline audit and open `desktop-mybot.png`. The fixture displays “Bot is running” with the stale scan badge and unverified runtime panel.

```bash
audit_ui_dir=$(mktemp -d /tmp/vizhi-codex-ui.XXXXXXXX)
PYTHONPATH="$PWD:$PWD/tests" .venv/bin/python tools/ui_audit.py --port 45099 --out "$audit_ui_dir"
```

## Dependency and package checks

```bash
.venv/bin/python -m pip install --dry-run --ignore-installed -r requirements.txt
.venv/bin/python -m pip check
bandit -r core database dashboard main.py tools -ll -f json
pip-audit --vulnerability-service osv --no-deps --disable-pip -r requirements.txt
pip-audit --vulnerability-service osv --path "$PWD/.venv/lib/python3.12/site-packages"
git archive --format=tar c5ac7a2a7c2a527f0431fa1158df5afa44f408ab | gzip -n | sha256sum
```

V08 expects a clean resolution error for the audited package metadata. V09 distinguishes the direct-only scan from the installed package scan. Advisory availability can change, so compare any fresh scan to the attached dated evidence. The pinned archive checksum is preserved. The archive is reproducible from Git and is excluded from the branch.

The public-only client smoke result is attached as `public-client.json`. Its reproduction command uses public network endpoints by design.

```bash
.venv/bin/python tools/live_client_verify.py --json "$(mktemp /tmp/vizhi-public-adapter.XXXXXXXX.json)"
```

## Evidence handling

Preserved artifacts include primary verification logs, the sanitized regression trace, scanner summaries, the selected synthetic-account screenshot, and JSON readbacks. Local databases, archival binaries, virtualenvs, caches, intermediate logs and redundant screenshots are excluded from the Git handoff. Dependency scan records retain package versions, identifiers and fixed versions. The published test fixtures generate credentials at runtime.
