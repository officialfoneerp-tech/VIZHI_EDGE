# V24-T1 auto-reject correction (runner defect, not a research rejection)

- UTC: 2026-12-21T15:49Z
- What happened: the independent GLM 5.3 Flash pre-registration review
  returned `## VERDICT: PASS` with all five cycle-1 findings resolved and
  explicitly stated "ready to commit and fetch immediately with no required
  changes". The runner's verdict parser expected a line starting directly
  with `VERDICT:` and did not recognize a markdown `## VERDICT:` heading, so
  it recorded `review verdict missing/invalid` and auto-rejected V24-T1 at
  pre-registration review (commit `16bd8a4` on `research/v24-t1`; ledger note
  `2531925` on `research/v23-autonomous`).
- Correction: the parser is fixed and covered by a regression test. The
  existing review file is re-validated as PASS; the erroneous auto-reject is
  withdrawn and V24-T1 resumes at the pre-registration commit stage. No
  experiment/data/result existed at the time; no gate or criterion was
  changed; no strategy/config/risk/paper-state/service was touched.
- Hash of pre-registration reviewed: see `PREREGISTRATION_COMMIT.json`
  written immediately before any fresh-data fetch.

This correction file supersedes the `REJECTED` wording in `DECISION.md` for
audit purposes; `DECISION.md` is retained as the record of the tool defect.
