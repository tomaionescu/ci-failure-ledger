"""The ledger: jobs and the signatures of their failures in SQLite. It stores no raw log."""

import re
import sqlite3

from .signature import signature

# Bump on any change to the tables, the extractors or the signatures. The ledger is derived state, so a ledger of
# another version is dropped and rebuilt from the API, not migrated.
VERSION = 1
SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    repo TEXT, run_id INTEGER, job_id INTEGER, attempt INTEGER, name TEXT, branch TEXT, sha TEXT,
    event TEXT, conclusion TEXT, is_default_branch INTEGER, started_at TEXT, log_gone INTEGER DEFAULT 0,
    fork INTEGER, workflow_id INTEGER, dropped INTEGER DEFAULT 0, PRIMARY KEY (job_id, attempt)
);
-- Run attempts whose jobs are all in the ledger, and passing default-branch runs, whose jobs are not fetched.
CREATE TABLE IF NOT EXISTS runs (
    repo TEXT, run_id INTEGER, attempt INTEGER, workflow_id INTEGER, conclusion TEXT, is_default_branch INTEGER,
    started_at TEXT, PRIMARY KEY (run_id, attempt)
);
CREATE TABLE IF NOT EXISTS failures (
    job_id INTEGER, attempt INTEGER, signature TEXT, tool TEXT, kind TEXT, test_id TEXT, error_type TEXT, message TEXT
);
CREATE INDEX IF NOT EXISTS failures_signature ON failures (signature);
CREATE INDEX IF NOT EXISTS failures_job ON failures (job_id, attempt);
CREATE INDEX IF NOT EXISTS jobs_run ON jobs (run_id, name);
"""
MESSAGE_LIMIT = 300
ERROR_TYPE_LIMIT = 100
FAILURE_LIMIT = 200  # per job; a log can print any number of failure lines

SECRETS = [
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,})"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?<=\bBearer )\S+|(?<=\bBasic )\S+", re.I),
    re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"),  # user:password@ in a URL
    re.compile(r"\b(?:glpat-|xox[abposr]-|sk_(?:live|test)_|AIza)[\w-]{10,}"),
    re.compile(r"\b[0-9a-fA-F]{32,}\b"),
]
# `password=x`, `api_key: x`, `"client_secret": "x"`: the value goes, the key stays.
KEY_VALUE = re.compile(r"""((?:pass(?:word|wd)?|secret|token|api[_-]?key)["']?\s*[:=]\s*["']?)[^\s"',;&]+""", re.I)
BASE64 = re.compile(r"[A-Za-z0-9+/]{32,}={0,2}")


def mask_base64(m: re.Match) -> str:
    """Mask a long base64 run only when it mixes digits, upper and lower case, so long words and paths stay."""
    s = m[0]
    mixed = any(c.isdigit() for c in s) and any(c.isupper() for c in s) and any(c.islower() for c in s)
    return "***" if mixed else s


def redact(text: str) -> str:
    for pattern in SECRETS:
        text = pattern.sub("***", text)
    text = KEY_VALUE.sub(r"\1***", text)
    return BASE64.sub(mask_base64, text)


def connect(path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if db.execute("PRAGMA user_version").fetchone()[0] != VERSION:
        if tables - {"jobs", "failures", "runs"} or (tables and "failures" not in tables):
            raise sqlite3.DatabaseError(f"{path} is not a ciledger ledger; it was left as it is")
        db.executescript(f"DROP TABLE IF EXISTS jobs; DROP TABLE IF EXISTS failures; DROP TABLE IF EXISTS runs;"
                         f" PRAGMA user_version = {VERSION};")
    db.executescript(SCHEMA)
    return db


def has_job(db, job_id: int, attempt: int) -> bool:
    return db.execute("SELECT 1 FROM jobs WHERE job_id = ? AND attempt = ?", (job_id, attempt)).fetchone() is not None


def add_job(db, job: dict, failures: list, log_gone: bool = False) -> bool:
    """Store a job and its failures once; a job already in the ledger is left as it is. True if it was added."""
    with db:
        cur = db.execute(
            "INSERT OR IGNORE INTO jobs VALUES (:repo, :run_id, :job_id, :attempt, :name, :branch, :sha, :event,"
            " :conclusion, :is_default_branch, :started_at, :log_gone, :fork, :workflow_id, :dropped)",
            {**job, "log_gone": int(log_gone), "dropped": max(0, len(failures) - FAILURE_LIMIT)},
        )
        if cur.rowcount:
            db.executemany(
                "INSERT INTO failures VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    # Redact before cutting, so a cut cannot leave a token too short for its pattern.
                    (job["job_id"], job["attempt"], signature(f), f.tool, f.kind, redact(f.test_id)[:MESSAGE_LIMIT],
                     f.error_type[:ERROR_TYPE_LIMIT], redact(f.message)[:MESSAGE_LIMIT])
                    for f in failures[:FAILURE_LIMIT]
                ],
            )
    return bool(cur.rowcount)


def has_run(db, run_id: int, attempt: int) -> bool:
    return db.execute("SELECT 1 FROM runs WHERE run_id = ? AND attempt = ?", (run_id, attempt)).fetchone() is not None


def add_run(db, run: dict) -> None:
    with db:
        db.execute("INSERT OR IGNORE INTO runs VALUES (:repo, :run_id, :attempt, :workflow_id, :conclusion,"
                   " :is_default_branch, :started_at)", run)


def prune(db, repo: str, before: str) -> None:
    """Forget the jobs of a repository that started before a date, so the ledger keeps only its window."""
    with db:
        old = "SELECT job_id, attempt FROM jobs WHERE repo = ? AND started_at < ?"
        db.execute(f"DELETE FROM failures WHERE (job_id, attempt) IN ({old})", (repo, before))
        db.execute("DELETE FROM jobs WHERE repo = ? AND started_at < ?", (repo, before))
        db.execute("DELETE FROM runs WHERE repo = ? AND started_at < ?", (repo, before))


def failed_jobs(db, repo: str, run_id: int) -> list[tuple[str, bool, int, int]]:
    """(name, log gone, failures stored, failures dropped) of the failed jobs in the latest attempt of a run."""
    return [
        (name, bool(gone), n, dropped)
        for name, gone, n, dropped in db.execute(
            "SELECT name, log_gone, (SELECT COUNT(*) FROM failures f WHERE f.job_id = j.job_id AND f.attempt = j.attempt),"
            " dropped"
            " FROM jobs j WHERE repo = ? AND run_id = ? AND conclusion = 'failure'"
            " AND attempt = (SELECT MAX(attempt) FROM jobs WHERE run_id = ?) ORDER BY name",
            (repo, run_id, run_id),
        )
    ]
