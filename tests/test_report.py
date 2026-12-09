import re

from ciledger.github import Client
from ciledger.report import MARKER, SHOWN, code, comment, render


def row(label="new", sig="s1", job="test", test_id="tests/test_a.py::test_x", message="assert 1 == 2"):
    return {"job": job, "signature": sig, "tool": "pytest", "kind": "test", "test_id": test_id,
            "error_type": "AssertionError", "message": message, "label": label}


def test_log_text_cannot_inject_markdown_html_or_mentions():
    hostile = "[click](https://evil.example) <img src=x onerror=alert(1)> @octocat `code` \n# Heading\r\n<!-- x"
    body = render("o/n", 1, [row(message=hostile, job="@team <b>")], [("@team <b>", False, 1, 0)], (5, 3))
    assert "@octocat" not in body and "@team" not in body
    for line in body.splitlines():
        assert not line.startswith("#") or line.startswith(("### CI failure ledger", "#### New"))
        if "evil" in line or "img" in line:
            # every log-derived piece sits inside a code span: an even number of backticks, nothing outside them
            assert line.count("`") % 2 == 0
            outside = re.sub(r"`[^`]*`", "", line)
            assert "<" not in outside and "](" not in outside


def test_code_span_strips_control_and_format_characters():
    assert code("a\x1b[31mb\u202ec\u200bd") == "`a[31mbcd`"
    assert code("") == ""


def test_new_is_open_and_known_labels_are_folded():
    rows = [row(), row("flaky", "s2"), row("on-default-branch", "s3"), row("infra", "s4")]
    body = render("o/n", 7, rows, [("test", False, 4, 0)], (120, 14))
    assert body.startswith(MARKER)
    assert "4 distinct failures in 1 failed job, 1 new, 1 flaky, 1 on-default-branch, 1 infra." in body
    assert "120 jobs of the last 14 days" in body
    assert body.index("#### New (1)") < body.index("<summary>Flaky") < body.index("<summary>Already failing")
    assert "<summary>Runner or network (1)</summary>" in body


def test_one_failure_in_many_jobs_is_listed_once():
    rows = [row(job=f"test ({v})") for v in ("3.10", "3.11", "3.12")]
    body = render("o/n", 7, rows, [], (1, 1))
    assert body.count("tests/test_a.py::test_x") == 1 and "and 2 more jobs" in body


def test_long_sections_are_cut():
    rows = [row(sig=f"s{i}", test_id=f"t{i}") for i in range(SHOWN + 5)]
    body = render("o/n", 7, rows, [], (1, 1))
    assert "- and 5 more" in body and f"`t{SHOWN + 4}`" not in body


def test_jobs_without_a_readable_failure_are_named():
    body = render("o/n", 7, [], [("build", True, 0, 0), ("lint", False, 0, 0)], (1, 1))
    assert "`build` (log gone), `lint` (no failure found in the log)" in body


def test_a_long_report_stays_under_githubs_comment_limit():
    rows = [row(label, f"{label}{i}", job="j" * 100, test_id="t" * 300, message="m" * 300)
            for label in ("new", "flaky", "on-default-branch") for i in range(50)]
    body = render("o/n", 7, rows, [("j" * 100, False, 150, 0)], (1, 1))
    assert len(body) < 65_536 and "more" in body


def test_a_backtick_in_log_text_cannot_close_the_code_span():
    assert code("a`b ``c") == "`a'b ''c`"


def test_counts_of_one_are_singular():
    body = render("o/n", 7, [row()], [("test", False, 1, 0)], (1, 1))
    assert "1 distinct failure in 1 failed job, 1 new," in body
    assert "Labels looked at 1 job of the last 1 day;" in body


def test_failures_beyond_the_ledgers_limit_are_reported():
    body = render("o/n", 7, [row()], [("test", False, 200, 50), ("lint", False, 3, 0)], (1, 1))
    assert "Failures not stored, beyond the limit per job: `test` (50)." in body and "`lint` (" not in body


def test_a_long_list_of_jobs_beyond_the_limit_is_cut_and_counted_in_the_size():
    rows = [row(label, f"{label}{i}", job="j" * 100, test_id="t" * 300, message="m" * 300)
            for label in ("new", "flaky", "on-default-branch") for i in range(50)]
    body = render("o/n", 7, rows, [(f"{'j' * 200} {i}", False, 200, 50) for i in range(SHOWN + 10)], (1, 1))
    assert body.rstrip().endswith(", and 10 more.") and len(body) < 65_536


def test_a_long_list_of_unread_jobs_is_cut():
    body = render("o/n", 7, [], [(f"job {i}", False, 0, 0) for i in range(SHOWN + 10)], (1, 1))
    assert body.rstrip().endswith(", and 10 more.") and f"`job {SHOWN}`" not in body


def test_the_pull_request_is_found_whatever_the_case_of_the_repository_name(stub):
    pr = {"number": 5, "url": "https://api.github.com/repos/o/n/pulls/5"}
    stub.routes[("GET", "/repos/O/N/actions/runs/1")] = (200, {}, {"pull_requests": [pr], "workflow_id": 9})
    stub.routes[("GET", "/repos/O/N/issues/5/comments")] = (200, {}, [])
    stub.routes[("POST", "/repos/O/N/issues/5/comments")] = (201, {}, {})
    assert comment(Client(stub.url, "t"), "O/N", 1, MARKER) == 5
