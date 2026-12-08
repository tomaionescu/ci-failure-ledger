"""Labels as lookups in the ledger. Precision first: what the ledger cannot show is `new`."""

from datetime import date

# The signature failed in an attempt of a job whose other attempt in the same run passed. Not from forks, whose
# author can make a test fail on the first attempt only; and not for a name two matrix legs share in one attempt.
UNIQUE = "NOT EXISTS (SELECT 1 FROM jobs d WHERE d.run_id = {0}.run_id AND d.attempt = {0}.attempt AND d.name = {0}.name AND d.job_id != {0}.job_id)"
FLAKY = f"""
SELECT 1 FROM failures f JOIN jobs j USING (job_id, attempt)
JOIN jobs p ON p.run_id = j.run_id AND p.name = j.name AND p.attempt != j.attempt AND p.conclusion = 'success'
WHERE f.signature = ? AND j.repo = ? AND NOT j.fork AND {UNIQUE.format("j")} AND {UNIQUE.format("p")} LIMIT 1
"""
# The signature failed in a job of another run on the default branch that started before the labelled job:
# a later one may be the push of this very pull request after its merge. And the default branch has not passed
# since, in a job of the same name or a run of the same workflow: if it has, the failure came back, maybe with
# the pull request.
ON_DEFAULT_BRANCH = """
SELECT 1 FROM failures f JOIN jobs j USING (job_id, attempt)
WHERE f.signature = ?1 AND j.repo = ?2 AND j.is_default_branch AND j.run_id != ?3 AND j.started_at < ?4
AND NOT EXISTS (SELECT 1 FROM jobs q WHERE q.repo = j.repo AND q.is_default_branch AND q.name = j.name AND q.workflow_id = j.workflow_id
                AND q.conclusion = 'success' AND q.started_at > j.started_at AND q.started_at < ?4)
AND NOT EXISTS (SELECT 1 FROM runs r WHERE r.repo = j.repo AND r.is_default_branch AND r.workflow_id = j.workflow_id
                AND r.conclusion = 'success' AND r.started_at > j.started_at AND r.started_at < ?4)
LIMIT 1
"""


def label(db, repo: str, run_id: int, row: dict) -> str:
    if row["kind"] == "infra":
        return "infra"
    if row["kind"] == "step" and not row["message"]:
        return "new"  # a step without an error line: its signature cannot tell two causes apart
    if db.execute(FLAKY, (row["signature"], repo)).fetchone():
        return "flaky"
    if db.execute(ON_DEFAULT_BRANCH, (row["signature"], repo, run_id, row["started_at"])).fetchone():
        return "on-default-branch"
    return "new"


def label_run(db, repo: str, run_id: int) -> list[dict]:
    """The failures of the latest attempt of a run, each with its label."""
    rows = db.execute(
        "SELECT j.name, f.signature, f.tool, f.kind, f.test_id, f.error_type, f.message, j.started_at"
        " FROM failures f JOIN jobs j USING (job_id, attempt)"
        " WHERE j.repo = ? AND j.run_id = ? AND j.attempt = (SELECT MAX(attempt) FROM jobs WHERE run_id = ?)"
        " ORDER BY j.name, f.rowid",
        (repo, run_id, run_id),
    )
    keys = ("job", "signature", "tool", "kind", "test_id", "error_type", "message", "started_at")
    out = [dict(zip(keys, r)) for r in rows]
    return [{**r, "label": label(db, repo, run_id, r)} for r in out]


def history(db, repo: str, today: date | None = None) -> tuple[int, int]:
    """(jobs in the ledger, days back to the oldest of them) for the report's statement of what it looked at."""
    n, oldest = db.execute("SELECT COUNT(*), MIN(started_at) FROM jobs WHERE repo = ?", (repo,)).fetchone()
    days = max(1, ((today or date.today()) - date.fromisoformat(oldest[:10])).days) if oldest else 0
    return n, days
