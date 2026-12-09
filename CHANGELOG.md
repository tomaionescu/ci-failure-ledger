# Changelog

## Unreleased

Upgrade notes:
- The ledger now has a version. A ledger saved by 0.1.0 is dropped on the first run and filled again from the API. A `--db` file that is not a ciledger ledger is left as it is, and the command exits with code 2.
- Each watched workflow now has its own pull-request comment. A comment written by 0.1.0 is not updated; the next report adds a new comment next to it.

Fixed:
- A failure is no longer labelled on-default-branch when the default branch passed after it failed (a job of the same name or a run of the same workflow).
- Two watched workflows no longer overwrite each other's pull-request comment.
- A response body cut short is retried like other network errors. A reply that is not JSON exits with code 1 instead of a traceback.
- Logs saved with `gh run view --log` are read; before, they gave no failure.
- A test whose assertion mentions memory or disk is no longer relabelled infra.
- The report says how many failures of a job were not stored beyond the limit of 200.
- `label` and `report` exit with code 2 for a run that is not in the ledger, instead of printing an empty report.
- Counts of one are singular in the report and the ingest line.
- Without `GITHUB_TOKEN`, a job log refused with HTTP 403 now says that GitHub serves job logs only with a token.
- A run id or `--days` value too large exits with code 2 instead of a traceback.
- `--repo` given in another case than GitHub's no longer marks every job as from a fork, and still finds the pull request.

Changed:
- `ingest` records each run whose jobs it holds and does not fetch it again; a rerun is a new attempt and is fetched. Passing default-branch runs are recorded from the run list, at no extra request. `--max-runs` counts runs not yet in the ledger.
- Playwright and node:test failures are read from their closing summaries.
- The rule that replaced `localhost:PORT` is removed; numbers of four or more digits were already replaced.
- ciledger says when `GITHUB_TOKEN` is not set.
- pytest is pinned in `uv.lock` through a dev dependency group; the package has URLs in its metadata.

## 0.1.0 - 2026-12-07

First version.
