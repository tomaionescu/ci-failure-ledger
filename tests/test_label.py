from datetime import date

from ciledger import ledger
from ciledger.cli import job_row
from ciledger.extract import Failure
from ciledger.label import history, label_run

BROKEN = Failure("pytest", "test", "tests/test_a.py::test_x", "AssertionError", "assert 1 == 2", "")
OTHER = Failure("pytest", "test", "tests/test_b.py::test_y", "KeyError", "'k'", "")
LOST = Failure("infra", "infra", "runner-lost", "", "The runner has received a shutdown signal.", "")


def add(db, job_id, run_id, failures, attempt=1, name="test", conclusion="failure", default=0, started="2026-12-01T10:00:00Z",
        fork=0):
    ledger.add_job(db, {
        "repo": "o/n", "run_id": run_id, "job_id": job_id, "attempt": attempt, "name": name, "branch": "x",
        "sha": "abc", "event": "push", "conclusion": conclusion, "is_default_branch": default, "started_at": started,
        "fork": fork,
    }, failures)


def labels(db, run_id):
    return {(r["test_id"], r["label"]) for r in label_run(db, "o/n", run_id)}


def test_unknown_failure_is_new():
    db = ledger.connect(":memory:")
    add(db, 1, 100, [BROKEN])
    assert labels(db, 100) == {("tests/test_a.py::test_x", "new")}


def test_failure_seen_on_the_default_branch():
    db = ledger.connect(":memory:")
    add(db, 1, 200, [BROKEN], default=1, started="2026-11-30T10:00:00Z")
    add(db, 2, 100, [BROKEN, OTHER])
    assert labels(db, 100) == {("tests/test_a.py::test_x", "on-default-branch"), ("tests/test_b.py::test_y", "new")}


def test_a_default_branch_run_does_not_vouch_for_itself():
    db = ledger.connect(":memory:")
    add(db, 1, 200, [BROKEN], default=1)
    assert labels(db, 200) == {("tests/test_a.py::test_x", "new")}


def test_failure_that_passed_on_another_attempt_is_flaky():
    db = ledger.connect(":memory:")
    add(db, 1, 300, [BROKEN], attempt=1)
    add(db, 2, 300, [], attempt=2, conclusion="success")
    add(db, 3, 100, [BROKEN, OTHER])
    assert labels(db, 100) == {("tests/test_a.py::test_x", "flaky"), ("tests/test_b.py::test_y", "new")}


def test_a_passing_attempt_of_another_job_is_not_a_flake():
    db = ledger.connect(":memory:")
    add(db, 1, 300, [BROKEN], attempt=1, name="test (3.12)")
    add(db, 2, 300, [], attempt=2, name="test (3.13)", conclusion="success")
    add(db, 3, 100, [BROKEN])
    assert labels(db, 100) == {("tests/test_a.py::test_x", "new")}


def test_runner_failure_is_infra():
    db = ledger.connect(":memory:")
    add(db, 1, 100, [LOST])
    assert labels(db, 100) == {("runner-lost", "infra")}


def test_only_the_latest_attempt_of_a_run_is_labelled():
    db = ledger.connect(":memory:")
    add(db, 1, 100, [BROKEN], attempt=1)
    add(db, 2, 100, [OTHER], attempt=2)
    assert labels(db, 100) == {("tests/test_b.py::test_y", "new")}


def test_history_counts_jobs_and_days():
    db = ledger.connect(":memory:")
    add(db, 1, 100, [], started="2026-11-23T08:00:00Z")
    add(db, 2, 101, [], started="2026-12-06T08:00:00Z")
    assert history(db, "o/n", today=date(2026, 12, 7)) == (2, 14)
    assert history(db, "o/n", today=date(2026, 11, 23))[1] == 1  # never "the last 0 days"
    assert history(db, "other/repo") == (0, 0)


def test_a_fork_pull_request_from_its_main_branch_is_not_the_default_branch():
    run = {"id": 1, "head_branch": "main", "head_sha": "abc", "event": "pull_request"}
    job = {"id": 2, "run_attempt": 1, "name": "test", "conclusion": "failure", "started_at": None}
    assert job_row("o/n", run, job, "main")["is_default_branch"] == 0
    assert job_row("o/n", {**run, "event": "push"}, job, "main")["is_default_branch"] == 1


STEP = Failure("generic", "step", "Run cargo test", "exit code 1", "", "")


def test_a_step_failure_without_an_error_line_is_always_new():
    db = ledger.connect(":memory:")
    add(db, 1, 200, [STEP], default=1, started="2026-11-30T10:00:00Z")
    add(db, 2, 300, [STEP], attempt=1)
    add(db, 3, 300, [], attempt=2, conclusion="success")
    add(db, 4, 100, [STEP])
    assert labels(db, 100) == {("Run cargo test", "new")}


def test_a_name_shared_by_two_matrix_legs_is_no_evidence_of_a_flake():
    db = ledger.connect(":memory:")
    add(db, 1, 300, [], attempt=1, name="test ubuntu", conclusion="success")
    add(db, 2, 300, [BROKEN], attempt=1, name="test ubuntu")
    add(db, 3, 300, [BROKEN], attempt=2, name="test ubuntu")
    assert labels(db, 300) == {("tests/test_a.py::test_x", "new")}


def test_a_default_branch_failure_after_the_job_is_no_evidence():
    db = ledger.connect(":memory:")
    add(db, 1, 100, [BROKEN], started="2026-12-01T10:00:00Z")
    add(db, 2, 200, [BROKEN], default=1, started="2026-12-01T12:00:00Z")  # the push after the merge
    assert labels(db, 100) == {("tests/test_a.py::test_x", "new")}


def test_a_rerun_of_a_fork_pull_request_is_no_evidence_of_a_flake():
    db = ledger.connect(":memory:")
    add(db, 1, 300, [BROKEN], attempt=1, fork=1)
    add(db, 2, 300, [], attempt=2, conclusion="success", fork=1)
    add(db, 3, 100, [BROKEN])
    assert labels(db, 100) == {("tests/test_a.py::test_x", "new")}


def test_only_push_and_schedule_runs_are_the_default_branch():
    run = {"id": 1, "head_branch": "main", "head_sha": "abc", "head_repository": {"full_name": "o/n"}}
    job = {"id": 2, "run_attempt": 1, "name": "test", "conclusion": "failure", "started_at": None}
    for event, expected in (("push", 1), ("schedule", 1), ("issue_comment", 0), ("workflow_run", 0),
                            ("workflow_dispatch", 0), ("pull_request_target", 0)):
        assert job_row("o/n", {**run, "event": event}, job, "main")["is_default_branch"] == expected, event


def test_a_run_from_another_repository_is_a_fork():
    run = {"id": 1, "head_branch": "x", "head_sha": "abc", "event": "pull_request"}
    job = {"id": 2, "run_attempt": 1, "name": "test", "conclusion": "failure", "started_at": None}
    assert job_row("o/n", {**run, "head_repository": {"full_name": "o/n"}}, job, "main")["fork"] == 0
    assert job_row("o/n", {**run, "head_repository": {"full_name": "evil/n"}}, job, "main")["fork"] == 1
    assert job_row("o/n", {**run, "head_repository": None}, job, "main")["fork"] == 1
