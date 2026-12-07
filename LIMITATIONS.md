# Limitations

What ciledger cannot tell, and what was not checked.

## What it cannot tell

- It reads four kinds of test output: pytest, cargo test, go test, and jest or vitest. Other runners, such as Playwright and node:test, fall back to the generic step failure.
- 39 of 111 corpus logs give only the generic fallback. In 14 generic step failures the message is empty. An empty message is always labelled new.
- A failing step with no `##[error]` line can be missed, and a step that only prints instructions can be reported in its place.
- Lint problems with the same message in one file merge into one failure, so line numbers are lost.
- nextest retries are read as failures even when the test passed on a later try.
- It looks only at GitHub Actions logs. It looks only at the history in the ledger. When the ledger does not know, the label is new.
- Flaky means the same signature failed in a job whose other attempt in the same run passed. It was seen once, on a test written to fail on its first attempt.
- Runs from forks do not count as flaky evidence. Only push and schedule events count as the default branch.
- Doc test ids keep their line number, so moving a doc test splits its signature.
- Secrets are masked by pattern. Some will be missed. Compile and step failures are still hashed from the unredacted first line. A long path that mixes digits and both cases may be masked by mistake.
- Failures beyond 200 in one job are dropped without being counted in the report.
- The ledger schema has no migration. A cache saved by an older version would make inserts fail.
- Two push runs at the same time: the later save wins, and the next run fetches the other's jobs again.
- The run list is capped at 1,000 runs per query, and each log is held in memory whole.

## What was not checked

- The Action ran on GitHub in this repository only: one day, one pull request, about ten jobs. The labels new and flaky were seen there. The labels on-default-branch and infra were not.
- A repository with many failed runs was not tried with the Action. Until the next push to the default branch, every run lists the failed runs of the whole window again (one request per failed run) and downloads the logs the saved ledger does not hold.
- If the cache is evicted (7 days with no run restoring it), every run backfills until the next push to the default branch.
- Pull requests from forks were not tried.
- Private repositories were not tried.
- Real API data did not cover pagination, expired logs or rate limits.
- Some log shapes were written by hand because the corpus has none: Go panics, go build headers, libtest binary names, nextest retries.
- The labelled sample comes from one pass of reading and no second reader checked it. Playwright and node:test are counted as misses though they are outside the supported runners.
- Jest logs with no "Summary of all failing tests" plus echoed annotations could give false failures. This was not checked.
- Signature stability across operating systems was checked on one run only (pytest, Windows and Ubuntu).
- Reports were not read by anyone but the author.
- No hosted version exists.
