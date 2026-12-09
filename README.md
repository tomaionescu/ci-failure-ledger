# ciledger

[![tests](https://github.com/tomaionescu/ci-failure-ledger/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/tomaionescu/ci-failure-ledger/actions/workflows/ci.yml)

ciledger reads the log of a failed GitHub Actions job and turns each failure into a stable signature. It then labels each failure as new, on-default-branch, flaky or infra, using a small SQLite ledger of earlier jobs.

- new: the ledger has not seen this signature before.
- on-default-branch: it failed on the default branch before, and the default branch has not passed since, in a job of the same name or a run of the same workflow.
- flaky: it failed in a job whose other attempt in the same run passed.
- infra: the runner or the network failed (lost runner, job timeout or cancellation, out of memory, disk full, network or rate limit).

Example, the comment that 0.1.0 wrote on [pull request #1](https://github.com/tomaionescu/ci-failure-ledger/pull/1):

```markdown
<!-- ciledger -->
### CI failure ledger

Run `47858049133` of `tomaionescu/ci-failure-ledger`: 1 distinct failures in 2 failed jobs, 0 new, 1 flaky, 0 on-default-branch, 0 infra.
Labels looked at 12 jobs of the last 1 days; a failure the ledger has not seen is labelled new.

<details><summary>Flaky: passed on another attempt of the same job (1)</summary>

- `tests/test_try.py::test_fails_on_the_first_attempt_only` `AssertionError` `assert '1' != '1'` in `tests (3.10)` and 1 more job

</details>
```

It runs as a GitHub Action in your own repository, so there is no server to pay for. The first plan for this project was a hosted service at about EUR 28 a month. The Action costs nothing beyond the Actions minutes the repository already has.

## Status

Version 0.1.0, built on 2026-12-07. It is new: nobody but its author has used it. See [LIMITATIONS.md](LIMITATIONS.md). Changes made since 0.1.0 are listed under Unreleased in [CHANGELOG.md](CHANGELOG.md). As an Action on GitHub, their push path (dropping the 0.1.0 ledger, rebuilding it and saving the cache) ran once on 2026-12-08. Their pull-request report and comment path has not run yet.

## Try it on a log file

ciledger is not on PyPI. Clone the repository and try it on a log that comes with the tests:

```
git clone https://github.com/tomaionescu/ci-failure-ledger
cd ci-failure-ledger
uv run python -m ciledger extract tests/data/pytest.log
uv run python -m ciledger extract tests/data/pytest.log --json
```

The first command prints one line per failure (signature, tool/kind, test id, error type, message); the first two lines for this log:

```
cc11d9c78ad49b47  pytest/test  testing/test_assertion.py::TestAssert_reprcompare::test_different_types  AttributeError  'TerminalWriter' object has no attribute 'fullwidth'
b0dc3cb766c81815  pytest/test  testing/test_assertion.py::TestAssert_reprcompare::test_summary  AttributeError  'TerminalWriter' object has no attribute 'fullwidth'
```

Without uv, any Python 3.10 or newer works, and there is no runtime dependency: `PYTHONPATH=src python3 -m ciledger extract tests/data/pytest.log`.

The log must be the log of one job. Either of these gets one:

```
gh run view --repo OWNER/NAME --job JOB_ID --log > job.log
gh api --allow-escape-sequences repos/OWNER/NAME/actions/jobs/JOB_ID/logs > job.log
```

On 2026-12-08, with gh 2.105.0, both gave the same failures for one job of astral-sh/uv (1 failure) and one of pytest-dev/pytest (67 failures). `gh run view` writes colour codes as the characters `^[[31m`; they are stripped. Without `--allow-escape-sequences`, `gh api` refused the log and wrote an empty file.

## Try it on a public repository

Set `GITHUB_TOKEN` to a token that can read Actions of the repository, for example `export GITHUB_TOKEN=$(gh auth token)`. A token is required: GitHub serves job logs only to signed-in callers, and without one the first log request fails with HTTP 403. The ledger is the file given by `--db` (default `ciledger.db`). For a first try on a busy repository, keep `--max-runs` small.

```
uv run python -m ciledger --db ledger.db ingest --repo OWNER/NAME --days 14 --max-runs 5
uv run python -m ciledger --db ledger.db label --repo OWNER/NAME --run RUN_ID
uv run python -m ciledger --db ledger.db report --repo OWNER/NAME --run RUN_ID
```

To find a RUN_ID: `gh run list --repo OWNER/NAME --status failure --limit 5`.

`ingest` lists the completed runs of the window. It fetches the jobs of each failed run or rerun that the ledger does not hold yet, and the log of each failed job. A passing run on the default branch is recorded from the run list alone, at no extra request. So it makes 1 request for the repository, 1 per 100 runs listed, 1 per new failed or rerun run (1 more per 100 jobs), and 1 per failed job. It prints how many it made. A second `ingest` with nothing new makes 2 when the window lists at most 100 runs.

`ingest` also takes `--run ID` (one run only) and `--max-runs N` (the newest N runs that are not in the ledger yet). `label` takes `--json`. `report` takes `--comment`, which also posts the report on the pull request of the run. Add `--comment` only when you mean to post. `label` and `report` exit with code 2 when the run is not in the ledger.

A failure the ledger has not seen is labelled new, and the report says how many jobs and days it looked at.

## Use the Action

`examples/ci-ledger.yml` is a workflow that runs after your CI workflow completes. Replace the workflow name in `workflows:`, `main` in `branches:` if your default branch has another name, and `COMMIT_SHA` in the `uses:` line with the full SHA of a commit of this repository. The Action restores the ledger from the Actions cache, backfills it when empty and otherwise fetches the runs it does not hold, ingests the run, writes the job summary and updates one pull request comment per watched workflow.

The workflow has two triggers. GitHub gives a `workflow_run` run a cache token that can only restore, so the ledger is saved by the runs of the second trigger, a push to the default branch. Between two pushes each run fetches the newer failures again. [DESIGN.md](DESIGN.md) says why the Action does not use `cache-mode: write` instead.

A ledger saved by another version of ciledger is dropped and rebuilt from the API on the next run.

This repository uses the Action on its own tests (`.github/workflows/ledger.yml`). On 2026-12-07 a pull request with a deliberately failing test (#1, closed) got one comment: the failure was labelled new, the comment was updated in place on a rerun, and after a test that failed on its first attempt passed on a rerun, its next failure was labelled flaky. The ledger was saved by a push run (a cache of 1.6 kB) and restored by the next `workflow_run` run, whose two ingest steps made 11 API requests.

## What was measured

Run the tests:

```
uv run pytest -q
```

Without uv: `pip install pytest`, then `PYTHONPATH=src python3 -m pytest -q`.

pytest is pinned in `uv.lock` (dev group). Result on 2026-12-09: 178 passed. The tests start a local stub server, so they need permission to bind a local port.

The corpus is 111 logs of failed jobs from 21 public repositories, downloaded by `corpus/collect.sh`. The logs are not in the repository, and the script fetches the newest failed runs of the day it is run, so the numbers below cannot be reproduced exactly from the repository alone. The script lists 22 repositories; one gave no log.

Extraction on the corpus, from `uv run python tools/measure_corpus.py` (2026-12-08):
- 63 logs give at least one failure with a test id or a compile error.
- 9 give an infra failure only.
- 34 give only the generic fallback.
- 5 give nothing.

Labelled sample, from `uv run python tools/score_labelled.py` against `corpus/labelled.jsonl`: 41 logs, the first two by file name for each of the 21 repositories (one repository has only one log). The tool found 171 of 179 expected failures (recall 0.96), made 6 false extractions, and got 34 logs fully right. Before the Playwright and node:test readers were added it was 168, 10 and 31. The labels come from one pass of reading each log, with a script copying the long lists of test ids. No second reader checked them.

Signature stability, from `uv run python tools/check_signatures.py` (corpus data only):
- 11 cases of the same failing test or compile error in 2 or more runs: all 11 have equal signatures.
- No signature is shared by two different (tool, kind, test_id) in the corpus.

In one run, the 67 pytest failures common to the Windows and Ubuntu jobs have 0 differing signatures. `tools/measure_corpus.py` lists the signatures that appear in logs of different repositories or branches, so a reader can look at them.

Deliberate breaks: 63 one-line changes to the source, run one at a time against the test suite on a copy. The first pass caught 49. Nine tests were added after that and catch 12 of the remaining 14. Of the last 2, the port rule in `signature.py` was redundant and is deleted (no corpus signature changed), and a test now catches the other. A second pass of 6 other breaks (labels, secret masking, retries, the Action script) was caught 6 of 6. A review on 2026-12-08 found 12 more one-line breaks that the tests missed. One of them cannot change a result on real data, because each attempt of a run lists every job. The tests added since catch the other 11, and 24 one-line breaks of the code added in that change, each run alone on a copy. The script for the breaks is not in the project.

One read-only run on pytest-dev/pytest with 0.1.0: `ingest --days 3 --max-runs 4` added 97 jobs (25 failed) with 31 API requests, and `report` printed a summary for two of the failed runs. This was checked by eye, not scored.

Read-only runs of the Unreleased version against the API on 2026-12-08, from a laptop, not as an Action. On this repository, `ingest --days 14` made 16 requests and the same command right after made 2. On pytest-dev/pytest, `ingest --days 3 --max-runs 4` added 128 jobs (39 failed) with 45 requests and fetched no jobs of passing default-branch runs; run again, it took the one run left in 4 requests. `label` gave new for all 45 failures of the 5 runs with failed jobs.

## What exists elsewhere

Looked up in their public documentation on 2026-12-08. None was tried.
- Trunk Flaky Tests ingests JUnit XML uploaded with its CLI or the `trunk-io/analytics-uploader` action. It detects and quarantines flaky tests.
- Datadog Test Optimization collects test results with its own libraries. It tags a failure `is_known_flaky` when the test is already known as flaky on the current or the default branch, the closest match to ciledger's labels.
- Mergify CI Insights works per job: a job is flaky when it ran more than once on one commit with different results. Its documentation marks it as sunset; test results go to Mergify's Test Engine.
- BuildPulse finds flaky tests from JUnit XML reports uploaded by its GitHub Action, with keys from a BuildPulse account.
- Gitar, now a Sonar product, is an agent that reads the diff and CI logs of a pull request and pushes fix commits.

Each of these needs an account with a hosted service, and all but Gitar need uploaded test reports or their own test libraries. ciledger reads the raw job logs, inside the repository's own Action.

## Licence

MIT, by Toma Ionescu.
