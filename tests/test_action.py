"""Runs the script of action.yml with bash against the stub API, as the runner would."""

import os
import re
import subprocess
import sys
from pathlib import Path

from ciledger import ledger
from test_cli import MAIN_RUN, api  # noqa: F401  (the stub API fixture)

ROOT = Path(__file__).parent.parent


def script() -> str:
    text = (ROOT / "action.yml").read_text()
    block = re.search(r"\n      run: \|\n((?:        .*\n|\n)+)", text)[1]
    assert "${{" not in block
    return "\n".join(line[8:] for line in block.splitlines())


def run_action(api, tmp_path, cwd=None, **env):
    summary = tmp_path / "summary.md"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "python3").symlink_to(sys.executable)  # the interpreter under test, whatever its name
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "GITHUB_ACTION_PATH": str(ROOT),
        "GITHUB_API_URL": api.url, "GITHUB_TOKEN": "test-token-not-real", "GITHUB_STEP_SUMMARY": str(summary),
        "DB": str(tmp_path / "ciledger.db"), "REPO": "o/n", "RUN_ID": "100", "DAYS": "14", "COMMENT": "true",
        "CONCLUSION": "failure", **env,
    }
    done = subprocess.run(["bash", "-c", script()], env=env, cwd=cwd, capture_output=True, text=True, timeout=60)
    return done, summary.read_text() if summary.exists() else ""


def test_action_backfills_ingests_reports_and_comments(api, tmp_path):
    api.routes[("GET", "/repos/o/n/actions/runs")] = (200, {}, {"workflow_runs": [MAIN_RUN]})
    done, summary = run_action(api, tmp_path)
    assert done.returncode == 0, done.stderr
    assert summary.startswith("<!-- ciledger -->") and "5 distinct failures" in summary
    methods = [(m, p.split("?")[0]) for m, p, *_ in api.seen]
    assert ("GET", "/repos/o/n/actions/runs") in methods  # the backfill of an empty ledger
    assert ("POST", "/repos/o/n/issues/5/comments") in methods
    assert ledger.has_job(ledger.connect(tmp_path / "ciledger.db"), 201, 1)  # the backfill is kept


def test_action_without_comment_writes_the_summary_only(api, tmp_path):
    api.routes[("GET", "/repos/o/n/actions/runs")] = (200, {}, {"workflow_runs": []})
    done, summary = run_action(api, tmp_path, COMMENT="false")
    assert done.returncode == 0, done.stderr
    assert summary.startswith("<!-- ciledger -->")
    assert not [m for m, *_ in api.seen if m in ("POST", "PATCH")]


def test_action_on_a_passing_rerun_only_ingests(api, tmp_path):
    api.routes[("GET", "/repos/o/n/actions/runs")] = (200, {}, {"workflow_runs": []})
    ledger.connect(tmp_path / "ciledger.db").close()  # a restored, non-empty ledger
    done, summary = run_action(api, tmp_path, CONCLUSION="success", COMMENT="false")
    assert done.returncode == 0, done.stderr
    assert summary == ""
    assert not [p for m, p, *_ in api.seen if p.startswith("/repos/o/n/issues")]


def test_action_on_a_push_only_brings_the_ledger_up_to_date(api, tmp_path):
    api.routes[("GET", "/repos/o/n/actions/runs")] = (200, {}, {"workflow_runs": []})
    ledger.connect(tmp_path / "ciledger.db").close()
    done, summary = run_action(api, tmp_path, RUN_ID="", CONCLUSION="")
    assert done.returncode == 0, done.stderr
    paths = [p.split("?")[0] for m, p, *_ in api.seen]
    assert "/repos/o/n/actions/runs" in paths and "/repos/o/n/actions/runs/100" not in paths and summary == ""


def test_the_ledger_is_not_saved_from_a_workflow_run():
    assert "if: always() && github.event_name != 'workflow_run'\n      uses: actions/cache/save@" in (ROOT / "action.yml").read_text()


def test_a_module_planted_in_the_workspace_is_not_imported(api, tmp_path):
    api.routes[("GET", "/repos/o/n/actions/runs")] = (200, {}, {"workflow_runs": []})
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "json.py").write_text("import sys\nprint('planted')\nsys.exit(0)\n")
    done, summary = run_action(api, tmp_path, cwd=workspace)
    assert done.returncode == 0, done.stderr
    assert "planted" not in done.stdout and summary.startswith("<!-- ciledger -->")


def test_a_backfill_cut_short_is_not_kept_so_the_next_run_backfills_again(api, tmp_path):
    api.routes[("GET", "/repos/o/n/actions/runs")] = (200, {}, {"workflow_runs": [{
        "id": 100, "run_attempt": 1, "conclusion": "failure", "head_branch": "feature", "head_sha": "aaa",
        "event": "pull_request", "head_repository": None}]})
    api.routes[("GET", "/repos/o/n/actions/runs/100/jobs?per_page=100&filter=all")] = (403, {}, {"message": "cut short"})
    done, _ = run_action(api, tmp_path)
    assert done.returncode != 0
    db = tmp_path / "ciledger.db"
    assert not db.exists() or db.stat().st_size == 0
