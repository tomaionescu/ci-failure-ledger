from ciledger.logs import clean_lines, error_lines, steps


def test_clean_lines_strips_bom_timestamp_ansi_task_prefix_and_crlf():
    text = (
        "﻿2026-12-04T06:27:39.3099956Z Current runner version: '2.338.2'\r\n"
        "2026-12-04T06:27:40.1000000Z \x1b[31mFAILED\x1b[0m tests/test_a.py::test_x - assert 0\r\n"
        "2026-12-04T06:27:41.1000000Z @next/swc:rust-check-doc: error: could not document `x`\n"
        "2026-12-04T06:27:41.2000000Z tests/test_a.py:12: AssertionError\n"
    )
    assert clean_lines(text) == [
        "Current runner version: '2.338.2'",
        "FAILED tests/test_a.py::test_x - assert 0",
        "error: could not document `x`",
        "tests/test_a.py:12: AssertionError",
    ]


def test_steps_and_error_lines():
    lines = [
        "Current runner version: '2.338.2'",
        "##[group]Run actions/checkout@v4",
        "##[endgroup]",
        "##[group]Run make test",
        "##[group]nested group stays in the step",
        "##[endgroup]",
        "FAIL\tgithub.com/x/y\t0.1s",
        "##[error]Process completed with exit code 2.",
        "Post job cleanup.",
    ]
    names = [name for name, _ in steps(lines)]
    assert names == ["Set up job", "Run actions/checkout@v4", "Run make test", "Post job cleanup"]
    assert steps(lines)[2][1][-1] == "##[error]Process completed with exit code 2."
    assert error_lines(lines) == ["Process completed with exit code 2."]


def test_lines_of_gh_run_view_lose_their_job_and_step_columns():
    raw = "2026-12-04T06:27:40.1000000Z FAILED tests/test_a.py::test_x - assert 0\n"
    viewed = "test (3.12)\tRun pytest\t\ufeff" + raw
    assert clean_lines(viewed) == clean_lines(raw) == ["FAILED tests/test_a.py::test_x - assert 0"]


def test_a_tab_in_a_raw_line_is_kept():
    text = "2026-12-04T06:27:40.1000000Z a\tb\t2026-12-04T06:27:40.1000000Z c\n"
    assert clean_lines(text) == ["a\tb\t2026-12-04T06:27:40.1000000Z c"]


def test_colour_codes_written_as_caret_bracket_are_stripped():
    assert clean_lines("2026-12-08T10:00:00.0000000Z ^[[31mFAILED^[[0m tests/a.py::t - boom\n") == ["FAILED tests/a.py::t - boom"]
