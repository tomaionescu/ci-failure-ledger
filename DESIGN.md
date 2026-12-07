# CI failure ledger: design

Name of the package and command: `ciledger`. Python 3.10+, standard library only (no dependency:
the tool runs inside other people's CI jobs and must start fast and be easy to audit).

## What it does

For a failed GitHub Actions job it reads the log, turns each failure into a stable **signature**, and
labels each one:

- `new`: this signature was not seen before on the default branch or on reruns.
- `on-default-branch`: the same signature failed in a job on the default branch (so the pull request did not cause it).
- `flaky`: the same signature was seen in a job attempt of a run where another attempt of the same job passed.
- `infra`: the failure is the runner or the network, not the code (lost runner, out of memory, disk full,
  a registry or download that failed, a rate limit, a job timeout).

## Cost: no server

The plan this started from priced a hosted service at about EUR 28 a month (one server plus object
storage) from the first day. This design costs nothing to run:

- The tool runs as a **GitHub Action inside the user's own repository**, on the minutes the repository
  already has (free for public repositories). There is no server, no database host and no webhook receiver.
- The ledger is **derived state**. Everything it holds can be rebuilt from the GitHub API (the logs of
  failed jobs of the last N days). It is kept in a SQLite file that the Action saves and restores with
  the Actions cache. Only runs of a trusted event may save a cache (GitHub, since 2026-06-26), so the workflow
  also runs on a push to the default branch, and that run saves the ledger; `workflow_run` runs only restore it. A lost cache costs a backfill on each run until the next push (about 200 API requests for 14 days), not data.
- Logs never leave the repository's own runner. Only signatures and short normalised error lines are
  stored. This also removes the largest risk of the hosted plan: holding other companies' raw CI logs,
  which contain leaked credentials.
- A hosted version (a GitHub App with a webhook) is only worth its cost when someone pays for it. If that
  day comes, the same package runs behind a webhook on a free tier first.

## Pieces (one module each under `src/ciledger/`)

1. `logs.py`: reads a raw job log. Strips the timestamp prefix GitHub puts on each line, ANSI escape
   sequences and the BOM; splits into steps at `##[group]Run ` lines and collects `##[error]` lines.
2. `extract.py`: turns a log into a list of `Failure(tool, kind, test_id, error_type, message, excerpt)`.
   One failure per failing test, not per job. Extractors, tried in this order, each a small pure function:
   pytest (short test summary `FAILED path::test - Error: msg`, `ERROR path - ...`), cargo test
   (`test path::name ... FAILED`, `---- name stdout ----`, panics; also `error[E0xxx]` compile errors and
   clippy), go test (`--- FAIL: TestName`, `FAIL\tpackage`, panics, build errors), jest and vitest
   (`FAIL  path`, `● suite › test`, ` × test`, `AssertionError`), then generic (`##[error]` lines, last
   `error:` lines, `Process completed with exit code N`). An infra classifier runs first on the whole log.
3. `signature.py`: `normalise(text)` removes what changes between runs of the same failure: timestamps,
   durations, hex addresses, UUIDs, long hashes, temp and runner paths, line and column numbers in paths,
   port numbers, numeric ids, ANSI. `signature(failure)` = first 16 hex digits of SHA-256 over
   `tool | kind | test_id | error_type | normalised first line of the message`. A test failure with a test
   id is identified mostly by its id and error type, so a changed number in the message does not split it.
4. `github.py`: a small client on `urllib` for the REST API (token from `GITHUB_TOKEN`): failed runs of a
   repository, jobs of a run with attempts, the log of a job. Follows the log redirect, handles
   pagination, 403/429 rate limits (waits for `retry-after` / `x-ratelimit-reset`, bounded), and 404/410
   for expired logs (recorded as "log gone", never a crash).
5. `ledger.py`: SQLite. Tables: `jobs(repo, run_id, job_id, attempt, name, branch, sha, event,
   conclusion, is_default_branch, started_at, fork)`, `failures(job_id, attempt, signature, tool, kind, test_id,
   error_type, message)`. Ingest is idempotent on `(job_id, attempt)`. Stores no raw log.
6. `label.py`: the four labels above, as lookups in the ledger. Precision first: when the ledger does not
   know, the label is `new` and the report says how many days of history it looked at.
7. `report.py`: Markdown for the job summary and for one pull-request comment (updated in place, found by a
   hidden marker), grouped by label, most useful first: new failures on top, known ones folded.
8. `cli.py`: `ciledger extract LOG`, `ciledger ingest --repo O/N --days 14`, `ciledger label --repo O/N --run ID`,
   `ciledger report --repo O/N --run ID [--comment]`, `--db PATH`, `--json`.
9. `action.yml` (composite): restore the cache, backfill if the ledger is empty or else fetch what failed since
   it was saved, ingest the failed run that triggered it (`workflow_run`), write the summary, comment on the pull
   request; on a push, save the cache.

## What must be measured, not claimed

- Extraction on the corpus (`corpus/collect.sh` downloads about 110 logs of failed jobs from 21 public
  repositories): for how many logs at least one failure with a test id or a compile error is found, how
  many fall back to generic, how many give nothing.
- Signature stability: the same failing test in two different runs of the corpus gives the same
  signature; two different tests never share one.
- A labelled sample: for a sample of corpus logs, what a person reading the log would name as the
  failures, against what the tool extracted. Say who labelled it.

## Not in the first version

A hosted GitHub App and webhook, a web dashboard, a pricing page, payment, private-repository
onboarding, log search, other CI systems, other test runners than the four above.
