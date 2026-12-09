import sqlite3

import pytest

from ciledger import ledger
from ciledger.extract import Failure


def job(job_id=1, attempt=1, run_id=10, name="test (3.12)", conclusion="failure", default=0, started="2026-12-01T10:00:00Z"):
    return {
        "repo": "o/n", "run_id": run_id, "job_id": job_id, "attempt": attempt, "name": name, "branch": "b",
        "sha": "abc", "event": "pull_request", "conclusion": conclusion, "is_default_branch": default,
        "started_at": started, "fork": 0, "workflow_id": 7,
    }


def fail(test_id="tests/test_a.py::test_x", message="assert 1 == 2", kind="test"):
    return Failure("pytest", kind, test_id, "AssertionError", message, "excerpt is never stored")


def test_ingest_is_idempotent_on_job_and_attempt():
    db = ledger.connect(":memory:")
    assert ledger.add_job(db, job(), [fail(), fail("tests/test_b.py::test_y")])
    assert not ledger.add_job(db, job(), [fail(), fail("tests/test_b.py::test_y")])
    assert ledger.add_job(db, job(attempt=2), [fail()])
    assert db.execute("SELECT COUNT(*) FROM jobs").fetchone() == (2,)
    assert db.execute("SELECT COUNT(*) FROM failures").fetchone() == (3,)
    assert ledger.has_job(db, 1, 2) and not ledger.has_job(db, 1, 3)


def test_no_raw_log_and_a_capped_redacted_message():
    db = ledger.connect(":memory:")
    ledger.add_job(db, job(), [fail(message="x" * 280 + " Bearer abcdefghijklmnop " + "y" * 100)])
    (message,) = db.execute("SELECT message FROM failures").fetchone()
    assert len(message) == 300 and "abcdefghijklmnop" not in message and "Bearer ***" in message
    assert "excerpt" not in str(db.execute("SELECT * FROM failures").fetchall())


def test_failed_jobs_of_the_latest_attempt():
    db = ledger.connect(":memory:")
    ledger.add_job(db, job(1, 1), [fail()])
    ledger.add_job(db, job(2, 2), [], log_gone=True)
    ledger.add_job(db, job(3, 2, name="lint"), [])
    ledger.add_job(db, job(4, 2, name="docs", conclusion="success"), [])
    assert ledger.failed_jobs(db, "o/n", 10) == [("lint", False, 0, 0), ("test (3.12)", True, 0, 0)]


def test_failures_beyond_the_limit_are_counted():
    db = ledger.connect(":memory:")
    ledger.add_job(db, job(), [fail(f"tests/test_x.py::test_{i}") for i in range(ledger.FAILURE_LIMIT + 50)])
    assert ledger.failed_jobs(db, "o/n", 10) == [("test (3.12)", False, ledger.FAILURE_LIMIT, 50)]


@pytest.mark.parametrize("secret", [
    "ghp_" + "a1B2" * 9,
    "github_pat_11ABCDEFG0" + "x_Y2" * 10,
    "ghs_" + "Z9y8" * 9,
    "AKIA" + "IOSFODNN7EXAMPLE",
    "d" * 8 + "0123456789abcdef0123456789abcdef",
    "QWxhZGRpbjpvcGVuIHNlc2FtZQ9xYz0KMjAyNg==",
])
def test_redact_masks_secrets(secret):
    assert secret not in ledger.redact(f"failed with {secret} here")
    assert ledger.redact(f"failed with {secret} here").startswith("failed with ")


@pytest.mark.parametrize("text, expected", [
    ("Authorization: Bearer abc.def-123", "Authorization: Bearer ***"),
    ("connect password=hunter2&user=me", "connect password=***&user=me"),
    ("GET /x?token=s3cr3t failed", "GET /x?token=*** failed"),
])
def test_redact_masks_pairs(text, expected):
    assert ledger.redact(text) == expected


@pytest.mark.parametrize("text", [
    "AssertionError: assert 'abc' == 'abd'",
    "tests/integration/test_something_quite_long_named.py::test_value",
    "crates/polars-lazy/src/frame/mod.rs cannot find function `send_or_wait`",
    "ExtraordinarilyLongCamelCaseIdentifierWithoutDigits",
])
def test_redact_keeps_ordinary_text(text):
    assert ledger.redact(text) == text


def test_sizes_from_the_log_are_capped():
    db = ledger.connect(":memory:")
    huge = Failure("pytest", "test", "tests/test_x.py::test_" + "a" * 70_000, "E" * 5_000 + "Error", "boom", "")
    ledger.add_job(db, job(), [huge] + [fail(f"tests/test_x.py::test_{i}") for i in range(ledger.FAILURE_LIMIT + 50)])
    (n, longest_id, longest_type), = db.execute("SELECT COUNT(*), MAX(LENGTH(test_id)), MAX(LENGTH(error_type)) FROM failures")
    assert n == ledger.FAILURE_LIMIT and longest_id <= ledger.MESSAGE_LIMIT and longest_type <= 100


def test_jobs_older_than_the_window_are_pruned():
    db = ledger.connect(":memory:")
    ledger.add_job(db, job(1, started="2026-11-01T10:00:00Z"), [fail()])
    ledger.add_job(db, job(2, started="2026-12-01T10:00:00Z"), [fail()])
    ledger.add_job(db, {**job(3, started="2026-11-01T10:00:00Z"), "repo": "other/n"}, [fail()])
    ledger.add_run(db, run(10, started="2026-11-01T10:00:00Z"))
    ledger.add_run(db, run(11, started="2026-12-01T10:00:00Z"))
    ledger.prune(db, "o/n", "2026-11-23")
    assert db.execute("SELECT job_id FROM jobs ORDER BY job_id").fetchall() == [(2,), (3,)]  # another repository's window is its own
    assert db.execute("SELECT job_id FROM failures ORDER BY job_id").fetchall() == [(2,), (3,)]
    assert db.execute("SELECT run_id FROM runs").fetchall() == [(11,)]


def run(run_id=10, attempt=1, started="2026-12-01T10:00:00Z"):
    return {"repo": "o/n", "run_id": run_id, "attempt": attempt, "workflow_id": 7, "conclusion": "success",
            "is_default_branch": 1, "started_at": started}


def test_a_run_is_known_per_attempt():
    db = ledger.connect(":memory:")
    ledger.add_run(db, run())
    ledger.add_run(db, run())
    assert ledger.has_run(db, 10, 1) and not ledger.has_run(db, 10, 2)


def test_a_ledger_of_another_version_is_rebuilt(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)  # a jobs table with a column less, as a ledger of another version could have
    old.execute("CREATE TABLE jobs (repo TEXT, run_id INTEGER, job_id INTEGER, attempt INTEGER, name TEXT, branch TEXT,"
                " sha TEXT, event TEXT, conclusion TEXT, is_default_branch INTEGER, started_at TEXT, log_gone INTEGER)")
    old.execute("INSERT INTO jobs VALUES ('o/n', 1, 99, 1, 'x', 'b', 's', 'push', 'failure', 1, '2026-12-01', 0)")
    old.execute("CREATE TABLE failures (job_id INTEGER, attempt INTEGER, signature TEXT, tool TEXT, kind TEXT,"
                " test_id TEXT, error_type TEXT, message TEXT)")
    old.execute("INSERT INTO failures VALUES (1, 1, 's', 'pytest', 'test', 't', 'E', 'm')")  # of a job fetched again
    old.commit()
    old.close()
    db = ledger.connect(path)
    assert db.execute("PRAGMA user_version").fetchone() == (ledger.VERSION,)
    assert ledger.add_job(db, job(), [fail()]) and not ledger.has_job(db, 99, 1)
    assert db.execute("SELECT COUNT(*) FROM failures").fetchone() == (1,)
    db.close()
    assert ledger.has_job(ledger.connect(path), 1, 1)  # a ledger of this version is kept


# Built in pieces so that no scanner takes these made-up values for real keys.
GLPAT = "glpat-" + "AbCdEf1234" * 2
SK_LIVE = "sk_" + "live_" + "4eC3" * 6
AIZA = "AI" + "za" + "Sy0aB-" * 5 + "x9Y8z"
XOXB = "xox" + "b-" + "1234567890-abcdefghijkl"


@pytest.mark.parametrize("text, secret", [
    ("cloning https://deploy:Sup3rS3cret!@git.example.com/x.git", "Sup3rS3cret!"),
    ("https://oauth2:" + GLPAT + "@gitlab.com", GLPAT),
    ("key " + SK_LIVE + " rejected", SK_LIVE),
    ("slack " + XOXB + " failed", XOXB),
    ('config {"password": "hunter2-prod"}', "hunter2-prod"),
    ("password: Pr0d-DB-pass", "Pr0d-DB-pass"),
    ("GET /v1?api_key=AbC123xyz789 403", "AbC123xyz789"),
    ("client_secret=8f7Hk2Lm9Qx", "8f7Hk2Lm9Qx"),
    ("maps " + AIZA, AIZA),
])
def test_redact_masks_other_secret_shapes(text, secret):
    assert secret not in ledger.redact(text)


@pytest.mark.parametrize("tables", [["other"], ["jobs", "runs"]])
def test_a_database_that_is_not_a_ledger_is_left_as_it_is(tmp_path, tables):
    path = tmp_path / "other.db"
    other = sqlite3.connect(path)
    for t in tables:
        other.execute(f"CREATE TABLE {t} (x)")
        other.execute(f"INSERT INTO {t} VALUES (1)")
    other.commit()
    other.close()
    with pytest.raises(sqlite3.DatabaseError, match="not a ciledger ledger"):
        ledger.connect(path)
    other = sqlite3.connect(path)
    assert [other.execute(f"SELECT COUNT(*) FROM {t}").fetchone() for t in tables] == [(1,)] * len(tables)
