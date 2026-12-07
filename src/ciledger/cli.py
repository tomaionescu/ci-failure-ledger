"""Command line: extract, ingest, label, report. Exit codes: 0 ok, 1 GitHub API error, 2 usage or input error."""

import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

from . import ledger
from .extract import extract
from .github import API, Client, GitHubError
from .label import history, label_run
from .logs import clean_lines, read_log
from .report import comment, render
from .signature import signature


def repo_name(text: str) -> str:
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", text):
        raise argparse.ArgumentTypeError("expected OWNER/NAME")
    return text


def positive(text: str) -> int:
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError("expected a positive whole number")
    return int(text)


def job_row(repo: str, run: dict, job: dict, default_branch: str) -> dict:
    return {
        "repo": repo, "run_id": run["id"], "job_id": job["id"], "attempt": job["run_attempt"], "name": job["name"],
        "branch": run["head_branch"], "sha": run["head_sha"], "event": run["event"], "conclusion": job["conclusion"],
        # Only these events run the default branch's own code; issue_comment, workflow_run and workflow_dispatch
        # runs also report it as their head branch while they may test a pull request.
        "is_default_branch": int(run["head_branch"] == default_branch and run["event"] in ("push", "schedule")),
        "started_at": job["started_at"],
        "fork": int((run.get("head_repository") or {}).get("full_name") != repo),
    }


def ingest(client: Client, db, repo: str, days: int, run_id: int | None, max_runs: int | None) -> None:
    default_branch = client.get(f"/repos/{repo}")["default_branch"]
    since = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    ledger.prune(db, repo, since)
    if run_id:
        runs = [client.get(f"/repos/{repo}/actions/runs/{run_id}")]
    else:
        # shortcut: GitHub returns at most 1000 runs for a filtered list; page by date ranges if a repository has more.
        listed = client.paged(f"/repos/{repo}/actions/runs", "workflow_runs", status="completed", created=f">={since}")
        # Reruns are kept even when they passed: their passing attempts are what makes a failure flaky.
        runs = [r for r in listed if r["conclusion"] == "failure" or r["run_attempt"] > 1][:max_runs]
    added = failed = gone = 0
    for run in runs:
        for job in client.paged(f"/repos/{repo}/actions/runs/{run['id']}/jobs", "jobs", filter="all"):
            if job["conclusion"] is None or ledger.has_job(db, job["id"], job["run_attempt"]):
                continue
            failures, log_gone = [], False
            if job["conclusion"] == "failure":
                text = client.log(repo, job["id"])
                log_gone = text is None
                failures = [] if log_gone else extract(clean_lines(text))
                failed += 1
                gone += log_gone
            added += ledger.add_job(db, job_row(repo, run, job, default_branch), failures, log_gone)
    print(f"{len(runs)} runs, {added} jobs added, {failed} failed, {gone} logs gone, {client.requests} API requests",
          file=sys.stderr)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="ciledger")
    parser.add_argument("--db", default="ciledger.db", help="SQLite ledger (default: ciledger.db)")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("extract", help="print the failures found in a job log")
    p.add_argument("log")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("ingest", help="add failed and rerun jobs of a repository to the ledger")
    p.add_argument("--repo", type=repo_name, required=True)
    p.add_argument("--days", type=positive, default=14, help="days of history to fetch and to keep (default: 14)")
    p.add_argument("--run", type=positive, help="ingest this run only")
    p.add_argument("--max-runs", type=positive, help="ingest at most this many runs, newest first")
    for name, text in (("label", "print the labelled failures of a run"), ("report", "print the Markdown report of a run")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--repo", type=repo_name, required=True)
        p.add_argument("--run", type=positive, required=True)
    sub.choices["label"].add_argument("--json", action="store_true")
    sub.choices["report"].add_argument("--comment", action="store_true", help="also post it on the run's pull request")
    args = parser.parse_args(argv)

    try:
        if args.command == "extract":
            failures = extract(read_log(args.log))
            if args.json:
                print(json.dumps([{"signature": signature(f), **f._asdict()} for f in failures], indent=2))
            else:
                for f in failures:
                    print(f"{signature(f)}  {f.tool}/{f.kind}  {f.test_id}  {f.error_type}  {f.message[:120]}")
            return 0
        db = ledger.connect(args.db)
        # GITHUB_API_URL is set by the runner (it differs on GitHub Enterprise Server).
        client = Client(os.environ.get("GITHUB_API_URL", API))
        if args.command == "ingest":
            ingest(client, db, args.repo, args.days, args.run, args.max_runs)
        elif args.command == "label":
            rows = label_run(db, args.repo, args.run)
            if args.json:
                print(json.dumps(rows, indent=2))
            else:
                for r in rows:
                    print(f"{r['label']:<18} {r['signature']}  {r['job']}  {r['tool']}/{r['kind']}  {r['test_id']}  "
                          f"{r['error_type']}  {r['message'][:120]}")
        else:
            body = render(args.repo, args.run, label_run(db, args.repo, args.run),
                          ledger.failed_jobs(db, args.repo, args.run), history(db, args.repo))
            print(body, end="")
            if args.comment:
                number = comment(client, args.repo, args.run, body)
                print(f"commented on pull request #{number}" if number else "no pull request for this run", file=sys.stderr)
        return 0
    except GitHubError as e:
        print(f"ciledger: {e}", file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error, UnicodeError) as e:
        print(f"ciledger: {e}", file=sys.stderr)
        return 2
