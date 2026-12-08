"""Each extractor on a short excerpt cut from a real corpus log (tests/data)."""

import time
from pathlib import Path

from ciledger.extract import extract
from ciledger.logs import clean_lines, read_log

DATA = Path(__file__).parent / "data"


def run(name):
    return extract(read_log(DATA / name))


def ids(failures):
    return [(f.tool, f.kind, f.test_id, f.error_type) for f in failures]


def test_pytest_reads_only_the_last_summary():
    found = run("pytest.log")
    assert [f.test_id for f in found] == [
        "testing/test_assertion.py::TestAssert_reprcompare::test_different_types",
        "testing/test_assertion.py::TestAssert_reprcompare::test_summary",
        "testing/test_assertion.py::TestAssert_reprcompare::test_text_diff",
        "testing/test_assertion.py::TestAssert_reprcompare::test_text_skipping",
        "testing/test_assertion.py::TestAssert_reprcompare::test_text_skipping_trailing",
    ]
    assert {(f.tool, f.kind, f.error_type) for f in found} == {("pytest", "test", "AttributeError")}
    assert found[0].message == "'TerminalWriter' object has no attribute 'fullwidth'"


def test_cargo_libtest():
    found = run("cargo_test.log")
    assert ids(found) == [("cargo", "test", "fix::migrate_removes_project_for_script", "")]


def test_cargo_nextest_counts_a_failure_once():
    found = run("nextest.log")
    assert ids(found) == [("cargo", "test", "tokio::tcp_stream poll_read_ready", "fail")]
    assert found[0].message == "ready; value = Ok(())"


def test_rustc_error_without_the_warnings_around_it():
    found = run("rustc.log")
    assert ids(found) == [("cargo", "compile", "crates/polars-lazy/src/frame/mod.rs", "E0425")]
    assert found[0].message == "cannot find function `send_or_wait` in this scope"


def test_clippy_warning_denied_by_build_warnings():
    found = run("clippy.log")
    assert ids(found) == [("cargo", "lint", "crates/uv/tests/project/edit.rs", "clippy::unnecessary_wraps")]


def test_rustc_diagnostics_printed_by_a_passing_test_are_ignored():
    lines = [
        "test tests/fail/macros_type_mismatch.rs [should fail to compile] ... ok",
        "error[E0308]: mismatched types",
        " --> tests/fail/macros_type_mismatch.rs:5:5",
        "test result: ok. 1 passed; 0 failed",
    ]
    assert extract(lines) == []


def test_go_test_reports_the_failing_subtest():
    found = run("go_test.log")
    assert ids(found) == [
        ("go", "test", "github.com/prometheus/prometheus/promql "
         "TestQueryCostMaxDurationResolution/no_request_falls_back_to_the_ceiling", "")
    ]
    assert found[0].message == "Received unexpected error: query timed out in query execution"


def test_go_build_error_and_panic_without_a_failing_test_line():
    # Shapes of `go test` output that the corpus has no example of.
    lines = [
        "# github.com/acme/app/store",
        "store/db.go:41:9: undefined: openPool",
        "FAIL\tgithub.com/acme/app/store [build failed]",
        "panic: runtime error: index out of range [3] with length 3",
        "goroutine 7 [running]:",
        "FAIL\tgithub.com/acme/app/api\t0.012s",
    ]
    assert ids(extract(lines)) == [
        ("go", "compile", "store/db.go", ""),
        ("go", "test", "github.com/acme/app/api", "panic"),
    ]


def test_jest_counts_the_closing_summary_once():
    found = run("jest.log")
    assert ids(found) == [(
        "jest", "test",
        "public/app/core/components/AppChrome/FeatureControl/LazyFeatureControl.test.tsx > "
        "LazyFeatureControl › LazyFeatureControlButton › loads the button when feature control is accessible",
        "",
    )]
    assert found[0].message == 'Unable to find role="button" and name "Feature control"'


def test_vitest():
    found = run("vitest.log")
    assert ids(found) == [("vitest", "test", "test/watch/snapshot-review.test.ts > updates only one inline snapshot", "Error")]


def test_tsc():
    line = "test/unit/app-dir/routing.test.ts(56,34): error TS2339: Property 'call' does not exist on type 'unknown'."
    assert ids(extract([line])) == [("tsc", "compile", "test/unit/app-dir/routing.test.ts", "TS2339")]


def test_infra_network_in_the_failing_step():
    found = run("infra_apt.log")
    assert ids(found) == [("infra", "infra", "network", "")]


def test_a_retried_download_in_an_earlier_step_is_not_infra():
    found = run("infra_earlier_step.log")
    assert ids(found) == [("generic", "step", "Run ./scripts/ci/download_devtools_regression_build.js 16.8", "exit code 1")]
    assert found[0].message == "Error: Cannot find module 'child-process-promise'"


def test_generic_fallback_names_the_step_and_its_last_error_line():
    found = run("generic.log")
    assert ids(found) == [("generic", "step", 'Run echo "$PR_DESCRIPTION" | ./scripts/check_release_notes.sh', "exit code 1")]
    assert found[0].message.startswith("Error: release-notes block empty or not found")


def test_a_log_without_failure_gives_nothing():
    assert run("passing.log") == []


def test_a_5_mb_log_takes_under_2_seconds():
    excerpts = "".join(p.read_text(encoding="utf-8") for p in sorted(DATA.glob("*.log")))
    text = excerpts * (5_000_000 // len(excerpts) + 1)
    assert len(text) >= 5_000_000
    start = time.perf_counter()
    found = extract(clean_lines(text))
    elapsed = time.perf_counter() - start
    assert found
    assert elapsed < 2.0, elapsed


# --- review findings: shapes built by hand ---------------------------------------------------------

from ciledger.signature import signature  # noqa: E402


def sigs(lines):
    return [signature(f) for f in extract(lines)]


def test_generic_reads_python_exceptions_and_error_counts():
    for last in ("subprocess.CalledProcessError: Command '['ruff']' returned non-zero exit status 1.",
                 "Found 1 error in changelog:"):
        lines = ["##[group]Run make check", "checking", last, "##[error]Process completed with exit code 1."]
        assert extract(lines)[0].message == last


def go_timeout(test):
    return [
        "panic: test timed out after 10m0s", "running tests:", f"\t{test} (10m0s)", "",
        "goroutine 34 [running]:", "testing.(*M).startAlarm.func1()", "FAIL\texample.com/m/store\t600.123s",
    ]


def test_go_panics_outside_a_failing_test_are_told_apart():
    goroutine = [
        "panic: assignment to entry in nil map", "", "goroutine 9 [running]:",
        "example.com/m/store.(*Cache).refresh(0xc000123456)", "FAIL\texample.com/m/store\t0.020s",
    ]
    found = [extract(go_timeout("TestAlpha")), extract(go_timeout("TestBeta")), extract(goroutine)]
    assert [f[0].test_id for f in found] == [
        "example.com/m/store TestAlpha", "example.com/m/store TestBeta", "example.com/m/store (*Cache).refresh",
    ]
    assert len({signature(f[0]) for f in found}) == 3


def test_go_build_errors_of_a_test_package_and_after_continuation_lines():
    lines = [
        "# example.com/m/store [example.com/m/store.test]",
        "store/cache_test.go:10:2: undefined: newCache",
        "store/cache.go:20:9: not enough return values",
        "\thave ()",
        "\twant (int)",
        "store/cache.go:30:5: undefined: y",
        "FAIL\texample.com/m/store [build failed]",
    ]
    assert [(f.kind, f.test_id, f.message) for f in extract(lines)] == [
        ("compile", "store/cache_test.go", "undefined: newCache"),
        ("compile", "store/cache.go", "not enough return values"),
        ("compile", "store/cache.go", "undefined: y"),
    ]


def rustdoc_error(item, target, line, note):
    out = [f"error: public documentation for `{item}` links to private item `{target}`",
           f"  --> crates/core/src/info.rs:{line}:11", "    |"]
    return out + (["    = note: `-D rustdoc::private-intra-doc-links` implied by `-D warnings`"] if note else []) + [""]


def test_a_lint_is_named_on_every_occurrence_not_only_the_first():
    both = rustdoc_error("ChunkGroupId", "intern_key", 100, True) + rustdoc_error("canonicalize", "available", 263, False)
    alone = rustdoc_error("canonicalize", "available", 263, True)
    end = ["error: could not document `core`"]
    with_first, = [f for f in extract(both + end) if "canonicalize" in f.message]
    without_first, = extract(alone + end)
    assert (with_first.kind, with_first.error_type) == ("lint", "rustdoc::private_intra_doc_links")
    assert signature(with_first) == signature(without_first)


def test_a_jest_file_that_passed_on_a_retry_is_not_a_failure():
    lines = [
        "FAIL Turbopack test/e2e/a/a.test.ts (30.126 s)", "  ● a › works", "", "    Error: boom", "",
        "FAIL test/e2e/b/b.test.ts", "  ● b › works", "", "    Error: bang", "",
        "test/e2e/a/a.test.ts finished on retry 1/2 in 19.714s",
        "test/e2e/b/b.test.ts failed to pass within 2 retries",
    ]
    assert [f.test_id for f in extract(lines)] == ["test/e2e/b/b.test.ts > b › works"]


def eslint(path, pos):
    return ["##[group]Run yarn lint", "yarn lint", "##[endgroup]", "",
            f"/home/runner/work/jest/jest/{path}",
            f"##[error]  {pos}  error  Delete `·(`      prettier/prettier", "",
            "##[error]Process completed with exit code 1."]


def test_eslint_annotations_are_keyed_by_file_not_by_position():
    a1, a2, b1 = (extract(eslint(p, pos)) for p, pos in (("a.ts", "201:74"), ("a.ts", "202:74"), ("b.ts", "201:74")))
    assert a1[0].message.startswith("a.ts error  Delete")
    assert signature(a1[0]) == signature(a2[0]) != signature(b1[0])


def test_rustc_diagnostics_of_a_passing_step_are_ignored_when_a_later_step_fails():
    lines = [
        "##[group]Run cargo test",
        "test tests/fail/macros_type_mismatch.rs [should fail to compile] ... ok",
        "error[E0308]: mismatched types",
        " --> tests/fail/macros_type_mismatch.rs:5:5",
        "test result: ok. 1 passed; 0 failed",
        "##[group]Run cargo clippy",
        "error[E0425]: cannot find value `x` in this scope",
        " --> src/lib.rs:3:5",
        "error: could not compile `m` (lib) due to 1 previous error",
        "##[error]Process completed with exit code 101.",
    ]
    assert ids(extract(lines)) == [("cargo", "compile", "src/lib.rs", "E0425")]


def test_pytest_parameter_ids_with_a_dash():
    lines = [
        "=========================== short test summary info ============================",
        "FAILED tests/test_calc.py::test_eval[1 - 2] - AssertionError: assert -1 == 0",
        "FAILED tests/test_calc.py::test_eval[1 - 3] - AssertionError: assert -2 == 0",
        "========================= 2 failed in 0.10s =========================",
    ]
    assert ids(extract(lines)) == [
        ("pytest", "test", "tests/test_calc.py::test_eval[1 - 2]", "AssertionError"),
        ("pytest", "test", "tests/test_calc.py::test_eval[1 - 3]", "AssertionError"),
    ]


def test_a_test_that_ran_out_of_disk_or_memory_is_infra():
    lines = [
        "=========================== short test summary info ============================",
        "FAILED tests/test_io.py::test_write_large - OSError: [Errno 28] No space left on device",
        "FAILED tests/test_gpu.py::test_big - torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 2 GiB",
        "=========================== 2 failed in 1.00s ===========================",
    ]
    assert [(f.kind, f.test_id) for f in extract(lines)] == [("infra", "disk-full"), ("infra", "out-of-memory")]


def test_libtest_names_carry_the_test_binary_and_doc_tests_are_read():
    def crate(name):
        return [f"     Running unittests src/lib.rs (target/debug/deps/{name}-0123456789abcdef)",
                "test tests::roundtrip ... FAILED"]
    doc = ["   Doc-tests level", "test src/level.rs - level::Level (line 182) ... FAILED", "", "failures:", "",
           "failures:", "    src/level.rs - level::Level (line 182)", ""]
    assert [f.test_id for f in extract(crate("alpha") + crate("beta") + doc)] == [
        "alpha tests::roundtrip", "beta tests::roundtrip", "level src/level.rs - level::Level (line 182)",
    ]


def test_hostile_long_lines_take_linear_time():
    lines = [
        "FAIL x" + " " * 20_000 + "y",
        "FAIL a.test.js", "  ● a" + " " * 20_000 + "b",
        "FAIL " + "1." * 4_000 + "! > x",
        "--- FAIL: " + "a/" * 16_000 + " (0.00s)", "FAIL\texample.com/m\t0.1s",
    ]
    start = time.perf_counter()
    extract(lines)
    assert time.perf_counter() - start < 1.0


def test_jest_output_echoed_before_the_summary_is_not_a_failure():
    # An `##[error]` annotation repeats a nested jest run's output at column 0 before the real summary.
    assert ids(run("jest_echo.log")) == [(
        "jest", "test",
        "e2e/__tests__/detectLeaksSourceMaps.test.ts > formatting a mapped stack does not retain the environment", "",
    )]


def test_a_failure_printed_twice_is_reported_once():
    diff = ["Diff in /home/runner/work/t/t/src/core.rs:546:", "-        a", "+        b"]
    lines = ["##[group]Run rustfmt --check", *diff, *diff, "##[error]Process completed with exit code 1."]
    assert ids(extract(lines)) == [("cargo", "lint", "/home/runner/work/t/t/src/core.rs", "rustfmt")]


def test_infra_is_judged_on_the_end_of_the_failing_step_only():
    lines = ["##[group]Run make test", "curl: (56) Connection reset by peer", *["ok"] * 50,
             "Error: snapshot mismatch", "##[error]Process completed with exit code 1."]
    assert ids(extract(lines)) == [("generic", "step", "Run make test", "exit code 1")]


def test_a_rate_limit_at_the_end_of_the_failing_step_is_infra():
    lines = ["##[group]Run gh release download", "HTTP 403: API rate limit exceeded for installation ID 1.",
             "##[error]Process completed with exit code 1."]
    assert ids(extract(lines)) == [("infra", "infra", "rate-limit", "")]


def test_nextest_retries_with_different_statuses_are_one_failure():
    lines = [
        "    TRY 1 TIMEOUT [  60.001s] tokio::tcp_stream poll_read_ready",
        "    TRY 2 FAIL [   0.101s] tokio::tcp_stream poll_read_ready",
        "------------",
        "     Summary [  61.000s] 10 tests run: 9 passed, 1 failed",
        "        FAIL [   0.101s] tokio::tcp_stream poll_read_ready",
    ]
    assert len(extract(lines)) == 1


def test_an_assertion_about_memory_or_disk_is_a_test_failure():
    lines = [
        "=========================== short test summary info ============================",
        "FAILED tests/test_alloc.py::test_reports_oom - AssertionError: assert 'disk full' == 'out of memory'",
        "FAILED tests/test_cache.py::test_full_disk - AssertionError: expected No space left on device",
        "=========================== 2 failed in 1.00s ===========================",
    ]
    assert [(f.tool, f.kind) for f in extract(lines)] == [("pytest", "test"), ("pytest", "test")]


def test_playwright_reads_the_failed_list_of_its_closing_summary():
    lines = [
        "  1) [chromium] › tests/login.spec.ts:12:5 › Login › shows an error ────────────",
        "    Error: expect(received).toBe(expected)",
        "  2 failed",
        "    [chromium] › tests/login.spec.ts:12:5 › Login › shows an error ",
        "    [firefox] › tests/cart.spec.ts:40:3 › Cart › adds an item @smoke",
        "  1 flaky",
        "    [chromium] › tests/search.spec.ts:8:1 › Search › finds a page",
        "  30 passed (1.2m)",
        "##[error]Process completed with exit code 1.",
    ]
    assert ids(extract(lines)) == [
        ("playwright", "test", "[chromium] tests/login.spec.ts › Login › shows an error", ""),
        ("playwright", "test", "[firefox] tests/cart.spec.ts › Cart › adds an item @smoke", ""),
    ]


def test_node_test_reads_the_failing_tests_list_and_skips_cancelled_subtests():
    lines = [
        "✖ parses a date (1.2ms)",  # the same test, printed before the list
        "✖ failing tests:",
        "",
        "test at test/units/parse.test.js:10:3",
        "✖ parses a date (1.2ms)",
        "  AssertionError [ERR_ASSERTION]: Expected values to be strictly equal:",
        "",
        "test at test/units/parse.test.js:20:3",
        "✖ a subtest",
        "  'test did not finish before its parent and was cancelled'",
        "##[error]Process completed with exit code 1.",
    ]
    found = extract(lines)
    assert ids(found) == [("node-test", "test", "test/units/parse.test.js > parses a date", "AssertionError")]
    assert found[0].message == "Expected values to be strictly equal:"


def test_node_test_pairs_outside_the_failing_tests_list_are_not_read():
    lines = ["test at test/a.test.js:1:1", "✖ a test (1ms)", "  Error: boom", "##[error]Process completed with exit code 1."]
    assert [f.tool for f in extract(lines)] == ["generic"]


def test_node_test_reads_the_list_of_every_run_in_the_job():
    one = ["\u2716 failing tests:", "", "test at a.test.js:1:1", "\u2716 first (1ms)", "  Error: one", ""]
    two = ["\u2716 failing tests:", "", "test at b.test.js:1:1", "\u2716 second (1ms)", "  Error: two", ""]
    assert [f.test_id for f in extract(one + two)] == ["a.test.js > first", "b.test.js > second"]
