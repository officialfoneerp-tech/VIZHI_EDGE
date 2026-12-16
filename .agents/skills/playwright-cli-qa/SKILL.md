---
name: playwright-cli-qa
description: Use the official Microsoft Playwright CLI to run token-efficient, page-by-page browser QA with real screenshots, traces, console/API checks and mobile responsiveness. Use for VIZHI EDGE or any web app QA where an isolated synthetic environment can be created.
---

# Playwright CLI QA (reusable OpenCode skill)

Source: https://github.com/microsoft/playwright-cli (Apache-2.0; npm
`@playwright/cli`). Prefer this CLI over browser MCP for ordinary QA: each
invocation is compact, returns JSON with `--json`, and keeps one browser
session across calls.

## Setup / verify
```bash
npm view @playwright/cli version repository.url license
npm install -g @playwright/cli@latest          # if not already latest
playwright-cli --version
playwright-cli install-browser chrome-for-testing   # match CLI's playwright-core
# If Chrome is not wanted, use --browser=firefox (or webkit) and install it.
```
Sessions: `playwright-cli -s=<name> open <url> --browser=chromium`.
`-browser=chromium` maps to Chrome-for-Testing in current CLI builds; if it
reports a missing revision run `playwright-cli install-browser
chrome-for-testing`. Close each session at the end (`close-all` only for your
own QA sessions). Never point QA at production or a database with real money.

## Isolation
- Create a throwaway DB/config/account seed (SQLite + synthetic trades and
  signals) and serve the real app on a private localhost port.
- Seed disposable accounts for each role (public, subscriber paper, real-mode
  read-only, admin) and deterministic fake public market quotes/OHLC when the
  app normally calls an exchange. No API keys, no live orders, no production.
- Reset only a `/tmp/...` QA root. Preserve non-QA browser sessions.

## Token-efficient loop
1. `-s=<s> goto <url>` then `snapshot --json` (or `snapshot --depth=N --json`).
   Find only the refs you need (role/name/ref); do not dump full page text
   into context on every step.
2. Act with `fill`, `click`, `select`, `check`, `press` using refs from the
   latest snapshot; re-snapshot after DOM/navigation changes.
3. Use `eval --json "() => ({...})"` for compact structured assertions
   (URL, title, counts, arithmetic, overflow, canvas size, error/empty states).
4. `console --all --json` and `requests --all --json` after clearing before a
   navigation (`console --clear`, `requests --clear`). Treat unexpected
   console errors or HTTP >=400 as findings; distinguish deliberate negative
   tests. External CDN/font failures are environmental — record them, don't
   hide them.
5. Evidence per page:
   `screenshot --filename=/abs/path/name.png --full-page --json`
   Desktop width 1280-1440; mobile `resize 390 844` (or `open --mobile`).
   Start `tracing-start` and save `tracing-stop` zip for at least each role's
   main journey. Keep compact per-page evidence JSON next to the screenshots.
6. Arithmetic checks: compare rendered KPI/table values with API payloads and
   seeded expectations; test range toggles, expandable panels, modal open and
   cancel, form validation and successful submits, disabled states, empty
   states and error states. Never submit destructive/real-money actions.

## Mobile / responsiveness
`resize 390 844`; assert `document.documentElement.scrollWidth <= innerWidth
+ 2`; exercise bottom tabs, the "More" sheet and status sheet; screenshot
every page at desktop and mobile. Also check keyboard/focusable buttons and
obvious contrast/label issues.

## Findings / handoff
- Reproduce every defect in the disposable env (route, steps, expected vs
  actual, console/network evidence).
- Fix confirmed defects in a **separate** worktree/branch with focused
  regression tests; rerun the same Playwright CLI steps plus unit tests.
- Commit compact evidence JSON, screenshots and trace zips; report what was
  verified, what was blocked and any remaining limitations. Do not claim a
  production-ready release from isolated QA alone.
