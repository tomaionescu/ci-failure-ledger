# Limitations

What ciledger cannot tell, and what was not checked.

## What it cannot tell

- It reads four kinds of test output: pytest, cargo test, go test, and jest or vitest. Other runners, such as Playwright and node:test, fall back to the generic step failure.
- 39 of 111 corpus logs give only the generic fallback. In 14 generic step failures the message is empty. An empty message is always labelled new.
- A failing step with no `##[error]` line can be missed, and a step that only prints instructions can be reported in its place.
- Lint problems with the same message in one file merge into one failure, so line numbers are lost.
- nextest retries are read as failures even when the test passed on a later try.
- It looks only at GitHub Actions logs. It looks only at the history in the ledger. When the ledger does not know, the label is new.
- Flaky means the same signature failed in a job whose other attempt in the same run passed. This has not been seen on real data.
- Runs from forks do not count as flaky evidence. Only push and schedule events count as the default branch.
- Doc test ids keep their line number, so moving a doc test splits its signature.
- Secrets are masked by pattern. Some will be missed. Compile and step failures are still hashed from the unredacted first line. A long path that mixes digits and both cases may be masked by mistake.
- Failures beyond 200 in one job are dropped without being counted in the report.
- The ledger schema has no migration. A cache saved by an older version would make inserts fail.
- Two Action runs at the same time can lose each other's ingests.
- The run list is capped at 1,000 runs per query, and each log is held in memory whole.

## What was not checked

- The Action and the example workflow have never run on a real GitHub runner. They were tested only with bash against a local stub of the API.
- The cache-as-ledger design was not run on GitHub. Backfill after a lost cache, saving, and restoring are untested there.
- Posting a pull request comment was tested against the stub only.
- Private repositories were not tried.
- Real API data did not cover pagination, expired logs or rate limits.
- Some log shapes were written by hand because the corpus has none: Go panics, go build headers, libtest binary names, nextest retries.
- The labelled sample comes from one pass of reading and no second reader checked it. Playwright and node:test are counted as misses though they are outside the supported runners.
- Jest logs with no "Summary of all failing tests" plus echoed annotations could give false failures. This was not checked.
- Signature stability across operating systems was checked on one run only (pytest, Windows and Ubuntu).
- Reports were not read by anyone but the author.
- No hosted version exists.
