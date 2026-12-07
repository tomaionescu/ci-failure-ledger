import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from ciledger.cli import main

DATA = Path(__file__).parent / "data"
PR_RUN = {"id": 100, "run_attempt": 1, "head_branch": "feature", "head_sha": "aaa", "event": "pull_request",
          "conclusion": "failure", "pull_requests": [], "head_repository": {"owner": {"login": "fork-owner"}}}
MAIN_RUN = {**PR_RUN, "id": 200, "head_branch": "main", "head_sha": "bbb", "event": "push", "head_repository": None}


def jobs(run_id, failed_id):
    # The default-branch run started first: only an earlier default-branch failure is evidence.
    started = (datetime.now(timezone.utc) - timedelta(hours=2 if run_id == MAIN_RUN["id"] else 1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"jobs": [
        {"id": failed_id, "run_attempt": 1, "name": "test (3.12)", "conclusion": "failure", "started_at": started},
        {"id": failed_id + 1, "run_attempt": 1, "name": "lint", "conclusion": "success", "started_at": started},
    ]}


@pytest.fixture
def api(stub, monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_API_URL", stub.url)
    monkeypatch.setenv("GITHUB_TOKEN", "test-token-not-real")
    monkeypatch.chdir(tmp_path)
    log = (DATA / "pytest.log").read_text()
    r = stub.routes
    r[("GET", "/repos/o/n")] = (200, {}, {"default_branch": "main"})
    r[("GET", "/repos/o/n/actions/runs?per_page=100&status=completed&created=%3E%3D2000-01-01")] = (
        200, {}, {"workflow_runs": [PR_RUN, MAIN_RUN, {**PR_RUN, "id": 300, "conclusion": "success"}]})
    for run in (PR_RUN, MAIN_RUN):
        r[("GET", f"/repos/o/n/actions/runs/{run['id']}")] = (200, {}, run)
        r[("GET", f"/repos/o/n/actions/runs/{run['id']}/jobs?per_page=100&filter=all")] = (200, {}, jobs(run["id"], run["id"] + 1))
        r[("GET", f"/repos/o/n/actions/jobs/{run['id'] + 1}/logs")] = (302, {"location": f"{{url}}/blob/{run['id']}"}, "")
        r[("GET", f"/blob/{run['id']}")] = (200, {}, log)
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
    assert "5 distinct failures in 1 failed jobs, 0 new, 0 flaky, 5 on-default-branch, 0 infra." in out.out
    assert "commented on pull request #5" in out.err
    (_, _, _, posted), = [s for s in api.seen if s[0] == "POST"]
    assert json.loads(posted)["body"] == out.out


def test_ingest_is_idempotent_and_skips_known_logs(api):
    assert main(["ingest", "--repo", "o/n", "--run", "100"]) == 0
    assert main(["ingest", "--repo", "o/n", "--run", "100"]) == 0
    assert len(requests(api, "/blob/100")) == 1


def test_ingest_lists_failed_runs_and_caps_them(api, monkeypatch, capsys):
    import ciledger.cli

    class Then(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2000, 1, 15, tzinfo=timezone.utc)

    monkeypatch.setattr(ciledger.cli, "datetime", Then)
    assert main(["ingest", "--repo", "o/n", "--days", "14", "--max-runs", "1"]) == 0
    assert requests(api, "/repos/o/n/actions/runs/100/jobs") and not requests(api, "/repos/o/n/actions/runs/200/jobs")
    assert "1 runs, 2 jobs added, 1 failed, 0 logs gone" in capsys.readouterr().err


def test_second_report_updates_the_comment_in_place(api):
    main(["ingest", "--repo", "o/n", "--run", "100"])
    api.routes[("GET", "/repos/o/n/issues/5/comments?per_page=100")] = (200, {}, [
        {"id": 8, "body": "<!-- ciledger --> forged by a person", "user": {"type": "User"}},
        {"id": 9, "body": "<!-- ciledger -->\nold", "user": {"type": "Bot"}},
    ])
    assert main(["report", "--repo", "o/n", "--run", "100", "--comment"]) == 0
    assert [m for m, *_ in api.seen if m in ("POST", "PATCH")] == ["PATCH"]
    assert requests(api, "/repos/o/n/issues/comments/9")


def test_only_our_own_comment_is_updated(api):
    main(["ingest", "--repo", "o/n", "--run", "100"])
    api.routes[("GET", "/repos/o/n/issues/5/comments?per_page=100")] = (200, {}, [
        {"id": 9, "body": "<!-- ciledger -->\nold", "user": {"type": "Bot"}},
        {"id": 10, "body": "<!-- ciledger --> forged by a person", "user": {"type": "User"}},
        {"id": 11, "body": "quoting <!-- ciledger -->", "user": {"type": "Bot"}},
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


def test_extract_prints_failures(capsys):
    assert main(["extract", str(DATA / "nextest.log")]) == 0
    assert "tokio::tcp_stream poll_read_ready" in capsys.readouterr().out
