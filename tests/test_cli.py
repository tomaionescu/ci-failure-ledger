import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from ciledger import ledger
from ciledger.cli import job_row, main

DATA = Path(__file__).parent / "data"


def ago(hours):
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


PR_RUN = {"id": 100, "run_attempt": 1, "workflow_id": 7, "status": "completed", "head_branch": "feature",
          "head_sha": "aaa", "event": "pull_request", "conclusion": "failure", "run_started_at": ago(1),
          "pull_requests": [], "head_repository": {"full_name": "fork-owner/n", "owner": {"login": "fork-owner"}}}
MAIN_RUN = {**PR_RUN, "id": 200, "head_branch": "main", "head_sha": "bbb", "event": "push", "run_started_at": ago(2),
            "head_repository": {"full_name": "o/n", "owner": {"login": "o"}}}


def jobs(run_id, failed_id):
    # The default-branch run started first: only an earlier default-branch failure is evidence.
    started = ago(2 if run_id == MAIN_RUN["id"] else 1)
    return {"jobs": [
        {"id": failed_id, "run_attempt": 1, "name": "test (3.12)", "conclusion": "failure", "started_at": started},
        {"id": failed_id + 1, "run_attempt": 1, "name": "lint", "conclusion": "success", "started_at": started},
    ]}


def serve_run(stub, run, job_list, logs):
    """Routes for a run, its jobs and the logs of its jobs ({job id: log file in tests/data})."""
    r = stub.routes
    r[("GET", f"/repos/o/n/actions/runs/{run['id']}")] = (200, {}, run)
    r[("GET", f"/repos/o/n/actions/runs/{run['id']}/jobs?per_page=100&filter=all")] = (200, {}, job_list)
    for job_id, name in logs.items():
        r[("GET", f"/repos/o/n/actions/jobs/{job_id}/logs")] = (302, {"location": f"{{url}}/blob/{job_id}"}, "")
        r[("GET", f"/blob/{job_id}")] = (200, {}, (DATA / name).read_text())


@pytest.fixture
def api(stub, monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_API_URL", stub.url)
    monkeypatch.setenv("GITHUB_TOKEN", "test-token-not-real")
    monkeypatch.chdir(tmp_path)
    r = stub.routes
    r[("GET", "/repos/o/n")] = (200, {}, {"default_branch": "main"})
    r[("GET", "/repos/o/n/actions/runs")] = (
        200, {}, {"workflow_runs": [PR_RUN, MAIN_RUN, {**PR_RUN, "id": 300, "conclusion": "success"}]})
    for run in (PR_RUN, MAIN_RUN):
        serve_run(stub, run, jobs(run["id"], run["id"] + 1), {run["id"] + 1: "pytest.log"})
    r[("GET", "/repos/o/n/pulls?per_page=100&head=fork-owner%3Afeature&state=open")] = (200, {}, [{"number": 5}])
    r[("GET", "/repos/o/n/issues/5/comments?per_page=100")] = (200, {}, [])
    r[("POST", "/repos/o/n/issues/5/comments")] = (201, {}, {"id": 9})
    r[("PATCH", "/repos/o/n/issues/comments/9")] = (200, {}, {"id": 9})
    return stub


def requests(stub, prefix):
    return [(m, p) for m, p, *_ in stub.seen if p.startswith(prefix)]


def test_ingest_label_and_report_end_to_end(api, capsys):
    assert main(["ingest", "--repo", "o/n", "--run", "200"]) == 0
    assert main(["ingest", "--repo", "o/n", "--run", "100"]) == 0
    assert main(["label", "--repo", "o/n", "--run", "100", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 5 and {r["label"] for r in rows} == {"on-default-branch"}
    assert all(r["job"] == "test (3.12)" for r in rows)

    assert main(["report", "--repo", "o/n", "--run", "100", "--comment"]) == 0
    out = capsys.readouterr()
    assert "5 distinct failures in 1 failed job, 0 new, 0 flaky, 5 on-default-branch, 0 infra." in out.out
    assert "commented on pull request #5" in out.err
    (_, _, _, posted), = [s for s in api.seen if s[0] == "POST"]
    assert json.loads(posted)["body"] == out.out.replace("<!-- ciledger -->", "<!-- ciledger 7 -->", 1)


def test_ingest_is_idempotent_and_skips_known_logs(api):
    assert main(["ingest", "--repo", "o/n", "--run", "100"]) == 0
    assert main(["ingest", "--repo", "o/n", "--run", "100"]) == 0
    assert len(requests(api, "/blob/101")) == 1


def test_ingest_lists_failed_runs_and_caps_them(api, monkeypatch, capsys):
    import ciledger.cli

    class Then(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2000, 1, 15, tzinfo=timezone.utc)

    monkeypatch.setattr(ciledger.cli, "datetime", Then)
    assert main(["ingest", "--repo", "o/n", "--days", "14", "--max-runs", "1"]) == 0
    assert requests(api, "/repos/o/n/actions/runs?per_page=100&status=completed&created=%3E%3D2000-01-01")
    assert requests(api, "/repos/o/n/actions/runs/100/jobs") and not requests(api, "/repos/o/n/actions/runs/200/jobs")
    assert "1 run, 2 jobs added, 1 failed, 0 logs gone" in capsys.readouterr().err


def test_second_report_updates_the_comment_in_place(api):
    main(["ingest", "--repo", "o/n", "--run", "100"])
    api.routes[("GET", "/repos/o/n/issues/5/comments?per_page=100")] = (200, {}, [
        {"id": 8, "body": "<!-- ciledger 7 --> forged by a person", "user": {"type": "User"}},
        {"id": 9, "body": "<!-- ciledger 7 -->\nold", "user": {"type": "Bot"}},
    ])
    assert main(["report", "--repo", "o/n", "--run", "100", "--comment"]) == 0
    assert [m for m, *_ in api.seen if m in ("POST", "PATCH")] == ["PATCH"]
    assert requests(api, "/repos/o/n/issues/comments/9")


def test_only_our_own_comment_is_updated(api):
    main(["ingest", "--repo", "o/n", "--run", "100"])
    api.routes[("GET", "/repos/o/n/issues/5/comments?per_page=100")] = (200, {}, [
        {"id": 9, "body": "<!-- ciledger 7 -->\nold", "user": {"type": "Bot"}},
        {"id": 10, "body": "<!-- ciledger 7 --> forged by a person", "user": {"type": "User"}},
        {"id": 11, "body": "quoting <!-- ciledger 7 -->", "user": {"type": "Bot"}},
        {"id": 12, "body": "<!-- ciledger 8 -->\nanother workflow", "user": {"type": "Bot"}},
    ])
    assert main(["report", "--repo", "o/n", "--run", "100", "--comment"]) == 0
    assert [(m, p) for m, p, *_ in api.seen if m in ("POST", "PATCH")] == [("PATCH", "/repos/o/n/issues/comments/9")]


def test_an_expired_log_is_recorded_not_fatal(api, capsys):
    api.routes[("GET", "/repos/o/n/actions/jobs/101/logs")] = (410, {}, {"message": "gone"})
    assert main(["ingest", "--repo", "o/n", "--run", "100"]) == 0
    assert main(["report", "--repo", "o/n", "--run", "100"]) == 0
    assert "`test (3.12)` (log gone)" in capsys.readouterr().out


def test_api_error_exits_1(api, capsys):
    api.routes[("GET", "/repos/o/n")] = (401, {}, {"message": "Bad credentials"})
    assert main(["ingest", "--repo", "o/n", "--run", "100"]) == 1
    err = capsys.readouterr().err
    assert "HTTP 401" in err and "test-token-not-real" not in err


def test_input_errors_exit_2(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["extract", "missing.log"]) == 2
    for argv in (["ingest", "--repo", "not a repo"], ["label", "--repo", "o/n", "--run", "-3"], ["report"]):
        with pytest.raises(SystemExit) as e:
            main(argv)
        assert e.value.code == 2
    assert main(["report", "--repo", "o/n", "--run", "5"]) == 2
    assert "run 5 is not in the ledger" in capsys.readouterr().err


def test_a_run_known_from_the_run_list_alone_is_reported(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    ledger.add_run(ledger.connect("ciledger.db"), {"repo": "o/n", "run_id": 5, "attempt": 1, "workflow_id": 7,
                                                    "conclusion": "success", "is_default_branch": 1, "started_at": ago(1)})
    assert main(["report", "--repo", "o/n", "--run", "5"]) == 0
    assert "0 distinct failures in 0 failed jobs" in capsys.readouterr().out


def test_extract_prints_failures(capsys):
    assert main(["extract", str(DATA / "nextest.log")]) == 0
    assert "tokio::tcp_stream poll_read_ready" in capsys.readouterr().out


def test_a_failure_the_default_branch_fixed_since_is_new_again(api, capsys):
    fixed = {**MAIN_RUN, "id": 210, "conclusion": "success", "run_started_at": ago(1.5)}  # main passed after it failed
    api.routes[("GET", "/repos/o/n/actions/runs")] = (200, {}, {"workflow_runs": [PR_RUN, fixed, MAIN_RUN]})
    assert main(["ingest", "--repo", "o/n"]) == 0
    assert not requests(api, "/repos/o/n/actions/runs/210/jobs")  # a passing run costs no request of its own
    assert main(["label", "--repo", "o/n", "--run", "100", "--json"]) == 0
    assert {r["label"] for r in json.loads(capsys.readouterr().out)} == {"new"}


def test_ingest_lists_the_jobs_of_failed_runs_only(api):
    assert main(["ingest", "--repo", "o/n"]) == 0
    assert requests(api, "/repos/o/n/actions/runs/200/jobs") and not requests(api, "/repos/o/n/actions/runs/300/jobs")


def test_a_second_ingest_does_not_list_the_jobs_of_known_runs_again(api, capsys):
    assert main(["ingest", "--repo", "o/n"]) == 0
    api.seen.clear()
    assert main(["ingest", "--repo", "o/n"]) == 0
    assert [p.split("?")[0] for _, p, *_ in api.seen] == ["/repos/o/n", "/repos/o/n/actions/runs"]
    assert "0 runs, 0 jobs added, 0 failed, 0 logs gone, 2 API requests" in capsys.readouterr().err
    api.routes[("GET", "/repos/o/n/actions/runs")] = (200, {}, {"workflow_runs": [{**PR_RUN, "run_attempt": 2}]})
    assert main(["ingest", "--repo", "o/n"]) == 0
    assert requests(api, "/repos/o/n/actions/runs/100/jobs")  # a rerun is a new attempt


def test_an_unfinished_run_is_fetched_again(api):
    api.routes[("GET", "/repos/o/n/actions/runs/100")] = (200, {}, {**PR_RUN, "status": "in_progress"})
    api.routes[("GET", "/repos/o/n/actions/runs/100/jobs?per_page=100&filter=all")] = (200, {}, {"jobs": [
        {"id": 101, "run_attempt": 1, "name": "test (3.12)", "conclusion": None, "started_at": ago(1)}]})
    assert main(["ingest", "--repo", "o/n", "--run", "100"]) == 0
    db = ledger.connect("ciledger.db")
    assert not ledger.has_job(db, 101, 1) and not ledger.has_run(db, 100, 1)


def test_ingest_drops_jobs_older_than_the_window(api):
    db = ledger.connect("ciledger.db")
    ledger.add_job(db, {"repo": "o/n", "run_id": 1, "job_id": 2, "attempt": 1, "name": "t", "branch": "b", "sha": "s",
                        "event": "push", "conclusion": "failure", "is_default_branch": 1, "started_at": "2000-01-01",
                        "fork": 0, "workflow_id": 7}, [])
    assert main(["ingest", "--repo", "o/n", "--run", "100"]) == 0
    assert not ledger.has_job(ledger.connect("ciledger.db"), 2, 1)


def test_a_passing_rerun_makes_the_failure_flaky_end_to_end(api, capsys):
    rerun = {**PR_RUN, "id": 400, "run_attempt": 2, "head_repository": {"full_name": "o/n", "owner": {"login": "o"}}}
    serve_run(api, rerun, {"jobs": [
        {"id": 401, "run_attempt": 1, "name": "test (3.12)", "conclusion": "failure", "started_at": ago(3)},
        {"id": 402, "run_attempt": 2, "name": "test (3.12)", "conclusion": "success", "started_at": ago(2)},
    ]}, {401: "pytest.log"})
    assert main(["ingest", "--repo", "o/n", "--run", "400"]) == 0
    assert main(["ingest", "--repo", "o/n", "--run", "100"]) == 0
    assert main(["label", "--repo", "o/n", "--run", "100", "--json"]) == 0
    assert {r["label"] for r in json.loads(capsys.readouterr().out)} == {"flaky"}


def test_a_runner_failure_is_infra_end_to_end(api, capsys):
    run = {**PR_RUN, "id": 500}
    serve_run(api, run, jobs(500, 501), {501: "infra_apt.log"})
    assert main(["ingest", "--repo", "o/n", "--run", "500"]) == 0
    assert main(["report", "--repo", "o/n", "--run", "500"]) == 0
    out = capsys.readouterr().out
    assert "1 distinct failure in 1 failed job, 0 new, 0 flaky, 0 on-default-branch, 1 infra." in out
    assert "<summary>Runner or network (1)</summary>" in out


def test_each_watched_workflow_has_its_own_comment(api):
    other = {**PR_RUN, "id": 400, "workflow_id": 8}
    serve_run(api, other, jobs(400, 401), {401: "vitest.log"})
    for run in ("100", "400"):
        assert main(["ingest", "--repo", "o/n", "--run", run]) == 0
    assert main(["report", "--repo", "o/n", "--run", "100", "--comment"]) == 0
    api.routes[("GET", "/repos/o/n/issues/5/comments?per_page=100")] = (200, {}, [
        {"id": 9, "body": "<!-- ciledger 7 -->\nworkflow 7", "user": {"type": "Bot"}}])
    assert main(["report", "--repo", "o/n", "--run", "400", "--comment"]) == 0
    posted = [json.loads(body)["body"] for m, _, _, body in api.seen if m in ("POST", "PATCH")]
    assert [m for m, *_ in api.seen if m in ("POST", "PATCH")] == ["POST", "POST"]
    assert posted[0].startswith("<!-- ciledger 7 -->") and posted[1].startswith("<!-- ciledger 8 -->")


def test_the_pull_request_of_a_same_repository_run_is_taken_from_the_run(api):
    api.routes[("GET", "/repos/o/n/actions/runs/100")] = (200, {}, {**PR_RUN, "pull_requests": [
        {"number": 6, "url": "https://api.github.com/repos/other/n/pulls/6"},  # a pull request of another repository
        {"number": 5, "url": f"{api.url}/repos/o/n/pulls/5"},
    ]})
    assert main(["ingest", "--repo", "o/n", "--run", "100"]) == 0
    assert main(["report", "--repo", "o/n", "--run", "100", "--comment"]) == 0
    assert requests(api, "/repos/o/n/issues/5/comments") and not requests(api, "/repos/o/n/pulls")


def test_a_reply_that_is_not_json_exits_1(api, capsys):
    api.routes[("GET", "/repos/o/n")] = (200, {}, "<html>proxy login</html>")
    assert main(["ingest", "--repo", "o/n", "--run", "100"]) == 1
    assert "ciledger:" in capsys.readouterr().err


def test_a_log_cut_short_exits_1(api, monkeypatch):
    import ciledger.github
    monkeypatch.setattr(ciledger.github.time, "sleep", lambda s: None)
    api.routes[("GET", "/blob/101")] = (200, {"content-length": "999999"}, "short")
    assert main(["ingest", "--repo", "o/n", "--run", "100"]) == 1


def test_a_missing_token_is_named(api, monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_TOKEN")
    assert main(["ingest", "--repo", "o/n", "--run", "100"]) == 0
    assert "GITHUB_TOKEN is not set" in capsys.readouterr().err
    assert main(["report", "--repo", "o/n", "--run", "100", "--comment"]) == 0
    assert "GITHUB_TOKEN is not set" in capsys.readouterr().err


def test_a_number_too_large_exits_2(api, capsys):
    assert main(["label", "--repo", "o/n", "--run", "99999999999999999999"]) == 2
    assert main(["ingest", "--repo", "o/n", "--days", "1000000"]) == 2
    assert "Traceback" not in capsys.readouterr().err


def test_the_fork_flag_ignores_the_case_of_the_repository_name():
    run = {**MAIN_RUN, "head_repository": {"full_name": "pytest-dev/pytest"}}
    assert job_row("Pytest-Dev/Pytest", run, jobs(200, 201)["jobs"][0], "main")["fork"] == 0
