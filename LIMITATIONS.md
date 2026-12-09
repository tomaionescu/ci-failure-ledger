# Limitations

What ciledger cannot tell, and what was not checked.

## What it cannot tell

- It reads the test output of pytest, cargo test, go test, jest, vitest, Playwright and node:test. Other runners fall back to the generic step failure. Playwright is read only from the `N failed` list of its closing summary, with no error type. node:test is read only from the list its spec reporter prints after `✖ failing tests:`.
- 34 of 111 corpus logs give only the generic fallback. Read by hand, none of them is a test run: 8 required-job gates, 5 dependabot-action, 5 downloads, 5 changelog or release-note checks, 4 lint or format, 7 other steps. A gate job names the failed job only in a `NAME: failure` line, which is not read.
- In 13 generic step failures of the corpus the message is empty. An empty message is always labelled new.
- A failing step with no `##[error]` line can be missed, and a step that only prints instructions can be reported in its place.
- Lint problems with the same message in one file merge into one failure, so line numbers are lost.
- nextest retries are read as failures even when the test passed on a later try.
- It looks only at GitHub Actions logs. It looks only at the history in the ledger. When the ledger does not know, the label is new.
- Flaky means the same signature failed in a job whose other attempt in the same run passed. It was seen once, on a test written to fail on its first attempt.
- Runs from forks do not count as flaky evidence. Only push and schedule events count as the default branch.
- On-default-branch needs the signature to have failed on the default branch before the labelled job, with no job of the same name and no run of the same workflow passing there in between. A job skipped in a passing run counts as passed. A pull request branched before the fix gets new.
- Doc test ids keep their line number, so moving a doc test splits its signature.
- Secrets are masked by pattern. Some will be missed. Compile and step failures are still hashed from the unredacted first line. A long path that mixes digits and both cases may be masked by mistake.
- Only the first 200 failures of a job are stored. The report names the job and how many were not stored.
- A ledger of another version is not migrated: it is dropped, and the next ingest fetches the whole window again.
- Each watched workflow has its own pull-request comment. A comment written by 0.1.0 is not updated: the next report adds a new one next to it.
- Two push runs at the same time: the later save wins, and the next run fetches the other's jobs again.
- The run list is capped at 1,000 runs per query, and each log is held in memory whole.
- The pull-request comment is updated only by failed runs and reruns. After a later commit passes, it still lists the failures of the run it names.

## What was not checked

- The Action ran on GitHub in this repository only, with 0.1.0: one day, one pull request, about ten jobs. The labels new and flaky were seen there. The labels on-default-branch and infra were not. The stub-API tests cover all four labels end to end.
- The Unreleased changes ran as an Action on GitHub only on one push (2026-12-08); their pull-request report and comment path did not run. Their ingest ran against the API from a laptop, on two repositories.
- A repository with many failed runs was not tried with the Action. Until the next push to the default branch, every run lists the runs of the window again (one request per 100 runs) and fetches the runs the saved ledger does not hold.
- If the cache is evicted (7 days with no run restoring it), every run backfills until the next push to the default branch.
- Pull requests from forks were not tried.
- Private repositories were not tried.
- Real API data did not cover pagination, expired logs or rate limits.
- Some log shapes were written by hand because the corpus has none: Go panics, go build headers, libtest binary names, nextest retries.
- The labelled sample comes from one pass of reading and no second reader checked it.
- Jest logs with no "Summary of all failing tests" plus echoed annotations could give false failures. This was not checked.
- Signature stability across operating systems was checked on one run only (pytest, Windows and Ubuntu).
- Reports were not read by anyone but the author.
- No hosted version exists.
- The Action needs bash and python3 3.10 or newer on the runner. It ran on ubuntu-latest only.
