# ciledger

ciledger reads the log of a failed GitHub Actions job and turns each failure into a stable signature. It then labels each failure as new, on-default-branch, flaky or infra, using a small SQLite ledger of earlier jobs.

It runs as a GitHub Action in your own repository, so there is no server to pay for. The first plan for this project was a hosted service at about EUR 28 a month. The Action costs nothing beyond the Actions minutes the repository already has.

## Status

Version 0.1.0, built on 2026-12-07. It is new: nobody but its author has used it. See LIMITATIONS.md.

## Try it on a log file

The log must be a raw job log as GitHub gives it. The commands below use uv; any Python 3.10 or newer works, and there is no runtime dependency.

```
uv run python -m ciledger extract path/to/job.log
uv run python -m ciledger extract path/to/job.log --json
```

## Try it on a public repository

Set `GITHUB_TOKEN` to a token that can read Actions of the repository. The ledger is the file given by `--db` (default `ciledger.db`).

```
uv run python -m ciledger --db ledger.db ingest --repo OWNER/NAME --days 14
uv run python -m ciledger --db ledger.db label --repo OWNER/NAME --run RUN_ID
uv run python -m ciledger --db ledger.db report --repo OWNER/NAME --run RUN_ID
```

`ingest` also takes `--run ID` (one run only) and `--max-runs N` (newest first). It prints how many API requests it made. `label` takes `--json`. `report` takes `--comment`, which also posts the report on the pull request of the run. Add `--comment` only when you mean to post.

A failure the ledger has not seen is labelled new, and the report says how many jobs and days it looked at.

## Use the Action

`examples/ci-ledger.yml` is a workflow that runs after your CI workflow completes. Replace the workflow name in `workflows:`, `main` in `branches:` if your default branch has another name, and `COMMIT_SHA` in the `uses:` line with the full SHA of a commit of this repository. The Action restores the ledger from the Actions cache, backfills it when empty and otherwise fetches what failed since it was saved, ingests the run, writes the job summary and updates one pull request comment.

The workflow has two triggers. GitHub gives a `workflow_run` run a cache token that can only restore, so the ledger is saved by the runs of the second trigger, a push to the default branch. Between two pushes each run fetches the newer failures again.

This repository uses the Action on its own tests (`.github/workflows/ledger.yml`). On 2026-12-07 a pull request with a deliberately failing test (#1, closed) got one comment: the failure was labelled new, the comment was updated in place on a rerun, and after a test that failed on its first attempt passed on a rerun, its next failure was labelled flaky. The ledger was saved by a push run (a cache of 1.6 kB) and restored by the next `workflow_run` run, whose two ingest steps made 11 API requests.

## What was measured

Run the tests:

```
uv run --with pytest pytest -q
```

Result on 2026-12-07: 123 passed. The tests start a local stub server, so they need permission to bind a local port.

The corpus is 111 logs of failed jobs from 21 public repositories, downloaded by `corpus/collect.sh`. The logs are not in the repository, and the script fetches the newest failed runs of the day it is run, so the numbers below cannot be reproduced exactly from the repository alone. The script lists 22 repositories; one gave no log.

Extraction on the corpus, from `uv run python tools/measure_corpus.py`:
- 58 logs give at least one failure with a test id or a compile error.
- 9 give an infra failure only.
- 39 give only the generic fallback.
- 5 give nothing.

Labelled sample, from `uv run python tools/score_labelled.py` against `corpus/labelled.jsonl`: 41 logs, the first two by file name for each of the 21 repositories (one repository has only one log). The tool found 168 of 179 expected failures (recall 0.94), made 10 false extractions, and got 31 logs fully right. The labels come from one pass of reading each log, with a script copying the long lists of test ids. No second reader checked them.

Signature stability, from `uv run python tools/check_signatures.py` (corpus data only):
- 11 cases of the same failing test or compile error in 2 or more runs: all 11 have equal signatures.
- No signature is shared by two different (tool, kind, test_id) in the corpus.

In one run, the 67 pytest failures common to the Windows and Ubuntu jobs have 0 differing signatures. `tools/measure_corpus.py` lists the signatures that appear in logs of different repositories or branches, so a reader can look at them.

Deliberate breaks: 63 one-line changes to the source, run one at a time against the test suite on a copy. The first pass caught 49. Nine tests were added after that and catch 12 of the remaining 14. The last 2 sit in redundant code and cannot be caught through public behaviour. The script for the breaks is not in the project. A second pass of 6 other breaks (labels, secret masking, retries, the Action script) was caught 6 of 6.

One read-only run on pytest-dev/pytest: `ingest --days 3 --max-runs 4` added 97 jobs (25 failed) with 31 API requests, and `report` printed a summary for two of the failed runs. This was checked by eye, not scored.

## What exists elsewhere

These were not tried. One line each, from their names and public descriptions only.
- Datadog CI Visibility: a hosted product that tracks CI pipelines and tests.
- Gitar: a hosted tool aimed at fixing failing CI.
- Mergify CI Insights: a hosted view of CI health from Mergify.
- BuildPulse: a hosted service that finds flaky tests.
- Trunk: a hosted service with flaky test detection.

## Licence

MIT, by Toma Ionescu.
