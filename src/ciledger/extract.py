"""Turn the clean lines of a job log into one Failure per failing test, compile error or failing step."""

import bisect
import re
from itertools import takewhile
from typing import NamedTuple

from .logs import error_lines, steps
from .signature import ROOT, signature


class Failure(NamedTuple):
    tool: str  # pytest, cargo, go, jest, vitest, tsc, playwright, node-test, infra, generic
    kind: str  # test, compile, lint, infra, step
    test_id: str
    error_type: str
    message: str
    excerpt: str


ERROR_TYPE = re.compile(
    r"^((?:[\w$]+\.)*\w*(?:Error|Exception|Exit|Interrupt|Failed|Failure|Warning|TIMEOUT|Timeout))(?: \[\w+\])?:\s*(.*)$"
)


def split_error(text: str) -> tuple[str, str]:
    """`ValueError: bad value` -> ("ValueError", "bad value"); text without an error name -> ("", text)."""
    m = ERROR_TYPE.match(text.strip())
    return (m[1], m[2]) if m else ("", text.strip())


def excerpt(lines: list[str], i: int, n: int = 12) -> str:
    return "\n".join(lines[i : i + n])


# --- pytest ---------------------------------------------------------------------------------------

PYTEST_SUMMARY = re.compile(r"^=+ short test summary info =+$")
PYTEST_RESULT = re.compile(r"^(FAILED|ERROR) ([^\s\[]+(?:\[.*?\])?)(?: - (.*))?$")


def pytest(lines: list[str]) -> list[Failure]:
    # shortcut: only the last summary is read, because earlier ones are mostly the nested output of tests
    # that run pytest; a job that runs pytest twice reports only its last run. Upgrade if the corpus shows such jobs.
    # shortcut: a summary line cut to the terminal width ("- Asser...") loses its error type, which splits the
    # signature between runners of different widths; read the `E   XxxError:` line of the FAILURES section then.
    starts = [i for i, line in enumerate(lines) if line.startswith("=") and PYTEST_SUMMARY.match(line)]
    out = []
    for i in range(starts[-1] + 1 if starts else len(lines), len(lines)):
        if lines[i].startswith("="):
            break
        m = PYTEST_RESULT.match(lines[i])
        if m:
            error_type, message = split_error(m[3] or "")
            out.append(Failure("pytest", "test", m[2], error_type, message, lines[i]))
    return out


# --- cargo: libtest, nextest, rustc and clippy ----------------------------------------------------

LIBTEST_FAILED = re.compile(r"^test (\S.*) \.\.\. FAILED$")  # doc tests: `test src/a.rs - f (line 9) ... FAILED`
LIBTEST_LISTED = re.compile(r"^    (\S.*)$")
# The test binary, so equal test paths in two crates of a workspace stay apart.
LIBTEST_BINARY = re.compile(r"^\s*(?:Running .*[/\\]([\w-]+)-[0-9a-f]{16}(?:\.exe)?\)|Doc-tests (\S+))$")
THREAD_PANIC = re.compile(r"^\s*thread '([^']+)'(?: \(\d+\))? panicked at ")
NEXTEST_STATUS = re.compile(
    r"^\s+(?:TRY \d+ )?(FAIL|SIGSEGV|SIGABRT|SIGKILL|SIGBUS|SIGILL|TIMEOUT|LEAK-FAIL|ABORT) \[\s*[\d.]+s\] (?:\(\s*\d+/\d+\) )?(\S.*)$"
)
NEXTEST_ANY_STATUS = re.compile(r"^\s+(?:TRY \d+ )?[A-Z-]+ \[\s*[\d.]+s\] ")
RUSTC_ERROR = re.compile(r"^error(?:\[(E\d{4})\])?: (.+)$")
RUSTC_WARNING = re.compile(r"^warning: (.+)$")
RUSTC_ARROW = re.compile(r"^(?:##\[error\])?\s*--> (.+?):\d+:\d+")
RUSTC_LINT = re.compile(r"\b((?:clippy|rustdoc)::[\w-]+)|#\[(?:warn|deny)\(([\w:]+)\)\]")
RUSTC_FAILED = re.compile(r"^error: (?:could not compile|could not document|warnings are denied)")
BUILD_SCRIPT = re.compile(r"^error: failed to run custom build command for `(\S+)")
RUSTFMT_DIFF = re.compile(r"^Diff in (.+?):\d+:$")
LINT_SHAPE = re.compile(r"`[^`]*`")


def panic_message(lines: list[str], i: int) -> str:
    """The first non-empty line after a `panicked at` line is the panic message."""
    return next((t.strip() for t in lines[i + 1 : i + 4] if t.strip()), "")


def cargo_tests(lines: list[str]) -> list[Failure]:
    names, panics, out = {}, {}, []
    in_list, binary = False, ""
    for i, line in enumerate(lines):
        if m := LIBTEST_FAILED.match(line):
            names.setdefault((binary, m[1]), i)
        elif line == "failures:":
            in_list = True
        elif in_list and (m := LIBTEST_LISTED.match(line)):
            names.setdefault((binary, m[1]), i)
        else:
            in_list = in_list and line == ""
            if m := LIBTEST_BINARY.match(line):
                binary = m[1] or m[2]
        if m := THREAD_PANIC.match(line):  # libtest names the panicking thread after the test
            panics.setdefault(m[1], panic_message(lines, i))
    for (binary, name), i in names.items():
        test_id = f"{binary} {name}" if binary else name
        out.append(Failure("cargo", "test", test_id, "", panics.get(name, ""), excerpt(lines, i)))
    nextest = set()  # nextest repeats each failure in its closing summary
    for i, line in enumerate(lines):
        if (m := NEXTEST_STATUS.match(line)) and m[2].strip() not in nextest:
            nextest.add(m[2].strip())
            message = ""
            for j in range(i + 1, min(i + 80, len(lines))):
                if NEXTEST_ANY_STATUS.match(lines[j]):
                    break
                if THREAD_PANIC.match(lines[j]):
                    message = panic_message(lines, j)
                    break
            # The status, not whether a panic line was found, so a truncated log does not split the signature.
            out.append(Failure("cargo", "test", m[2].strip(), m[1].lower(), message, excerpt(lines, i)))
    return out


def cargo_diagnostics(lines: list[str]) -> list[Failure]:
    """Failed build scripts, rustfmt diffs, and rustc errors and clippy/rustdoc lints; the last only when the
    build said it failed, because tests of compilers and macros print diagnostics too."""
    out, panics = [], None
    for i, line in enumerate(lines):
        if m := BUILD_SCRIPT.match(line):
            if panics is None:
                panics = [j for j, text in enumerate(lines) if THREAD_PANIC.match(text)]
            k = bisect.bisect(panics, i)
            message = panic_message(lines, panics[k]) if k < len(panics) else ""
            out.append(Failure("cargo", "compile", m[1], "build script", message, excerpt(lines, i)))
        elif m := RUSTFMT_DIFF.match(line):
            out.append(Failure("cargo", "lint", m[1].replace("\\", "/"), "rustfmt", "", excerpt(lines, i)))
    for _, body in steps(lines):
        # Only the step whose build failed: passing compile-fail tests in other steps print diagnostics too.
        if any(line.startswith("error: ") and RUSTC_FAILED.match(line) for line in body):
            out += rustc(body)
    return out


def rustc(lines: list[str]) -> list[Failure]:
    diagnostics = []
    warnings_denied = any(line.startswith("error: warnings are denied") for line in lines)
    for i, line in enumerate(lines):
        e = RUSTC_ERROR.match(line)
        w = warnings_denied and not e and RUSTC_WARNING.match(line)
        if not (e or w):
            continue
        path = next((a[1] for a in map(RUSTC_ARROW.match, lines[i + 1 : i + 4]) if a), None)
        if path is None:
            continue
        code, message = (e[1], e[2]) if e else (None, w[1])
        lint = ""
        for block_line in lines[i + 1 : i + 40]:
            if RUSTC_ERROR.match(block_line) or RUSTC_WARNING.match(block_line):
                break
            if lm := RUSTC_LINT.search(block_line):
                lint = (lm[1] or lm[2]).replace("-", "_")
                break
        diagnostics.append((i, code, lint, path.replace("\\", "/"), message))
    # rustc names a lint only at its first occurrence in a crate; later ones share its message shape.
    lints = {LINT_SHAPE.sub("``", message): lint for _, code, lint, _, message in diagnostics if lint and not code}
    found = []
    for i, code, lint, path, message in diagnostics:
        lint = lint or ("" if code else lints.get(LINT_SHAPE.sub("``", message), ""))
        kind = "lint" if lint and not code else "compile"
        found.append(Failure("cargo", kind, path, code or lint, message, excerpt(lines, i)))
    return found


# --- go test ----------------------------------------------------------------------------------------

GO_FAIL = re.compile(r"^\s*--- FAIL: (\S+) \(")
GO_PKG_FAIL = re.compile(r"^FAIL\s+(\S+)(?:\s+\[(?:build|setup) failed\]|\s+[\d.]+s)\s*$")
GO_END = re.compile(r"^\s*--- (?:FAIL|PASS|SKIP)|^(?:FAIL|ok|PASS)\b|^=== ")
GO_TESTIFY = re.compile(r"^\s*Error:\s+(\S.*)$")
GO_TLOG = re.compile(r"^\s+[\w.-]+\.go:\d+: (\S.*)$")
GO_PANIC = re.compile(r"^panic: (.+)$")
GO_PKG_HEADER = re.compile(r"^# (\S+)(?: \[\S+\])?$")  # `[pkg.test]`: in-package test files
GO_COMPILE = re.compile(r"^(\S+\.go):\d+(?::\d+)?: (.+)$")


def is_parent(names: list[str], name: str) -> bool:
    """Whether a sorted list of test names holds a subtest of `name`."""
    k = bisect.bisect_left(names, name + "/")
    return k < len(names) and names[k].startswith(name + "/")


def go_message(lines: list[str], i: int) -> str:
    """The testify `Error:` line, else the first t.Error/t.Fatal line, printed under a `--- FAIL`
    (or above it, with `go test -v`)."""
    after = []
    for line in lines[i + 1 : i + 40]:
        if GO_END.match(line):
            break
        after.append(line)
    before = []
    for line in reversed(lines[max(0, i - 40) : i]):
        if GO_END.match(line):
            break
        before.insert(0, line)
    for block in (after, before):
        for k, line in enumerate(block):
            if m := GO_TESTIFY.match(line):
                # testify puts the detail of `Received unexpected error:` and the like on the next line
                tail = block[k + 1].strip() if m[1].rstrip().endswith(":") and k + 1 < len(block) else ""
                return f"{m[1].strip()} {tail}".strip()
        if m := next(filter(None, map(GO_TLOG.match, block)), None):
            return m[1].strip()
    return ""


def go_panic_site(lines: list[str]) -> str:
    """Where a panic outside any `--- FAIL` happened: the tests a timeout names under `running tests:`,
    else the first function on the stack of the panicking goroutine."""
    for k, line in enumerate(lines):
        if line.strip() == "running tests:":
            return ",".join(t.split()[0] for t in takewhile(lambda t: t[:1].isspace() and t.strip(), lines[k + 1 :]))
        if line.startswith("goroutine ") and k + 1 < len(lines):
            return lines[k + 1].rsplit("(", 1)[0].rsplit("/", 1)[-1].partition(".")[2]
    return ""


def go(lines: list[str]) -> list[Failure]:
    out, pending, panic = [], [], None
    header = False
    for i, line in enumerate(lines):
        if m := GO_FAIL.match(line):
            pending.append((i, m[1]))
        elif m := GO_PANIC.match(line):
            panic = (i, m[1])
        elif m := GO_PKG_FAIL.match(line):
            # A failing subtest also fails its parents; report only the leaves.
            names = sorted(n for _, n in pending)
            leaves = [(j, n) for j, n in pending if not is_parent(names, n)]
            for j, name in leaves:
                out.append(Failure("go", "test", f"{m[1]} {name}", "", go_message(lines, j), excerpt(lines, j)))
            if not leaves and panic:
                site = go_panic_site(lines[panic[0] + 1 : i])
                test_id = f"{m[1]} {site}" if site else m[1]
                out.append(Failure("go", "test", test_id, "panic", panic[1], excerpt(lines, panic[0])))
            pending, panic = [], None
        if m := GO_PKG_HEADER.match(line):
            header = True
        elif header and (m := GO_COMPILE.match(line)):
            out.append(Failure("go", "compile", m[1], "", m[2], excerpt(lines, i)))
        elif not line.startswith("\t"):  # tab-indented lines continue an error (`have ...` / `want ...`)
            header = False
    return out


# --- jest and vitest ----------------------------------------------------------------------------------

JEST_FILE = re.compile(r"^\s?FAIL\s+(?:\S+\s+)?(\S+\.[cm]?[jt]sx?)(?:\s+\([\d.]+ m?s\))?\s*$")
JEST_TEST = re.compile(r"^  ● (.+)$")  # matched on rstripped lines: `(.+?)\s*$` is quadratic
JEST_SUMMARY = "Summary of all failing tests"
VITEST_FAIL = re.compile(r"^ ?FAIL\s+(\S.*)$")
VITEST_FILE = re.compile(r"(\S+\.\w+)(?::\d+)?")
# A retry harness that ran a failed file again and passed it (next.js prints the second form).
JEST_PASSED = re.compile(r"^\s?PASS\s+(?:\S+\s+)?(\S+\.[cm]?[jt]sx?)\b|^(\S+\.[cm]?[jt]sx?) finished on retry ")


def jest(lines: list[str]) -> list[Failure]:
    # Jest repeats every failure in its closing summary when it has one; reading only that part
    # skips copies of jest output that tests print or that annotations echo earlier in the log.
    # shortcut: a job that runs jest more than once loses the failures of runs before the last summary;
    # read every summary (and what follows it) if such a job shows up.
    start = max((i for i, line in enumerate(lines) if line == JEST_SUMMARY), default=0)
    passed = {m[1] or m[2]: i for i, line in enumerate(lines) if (m := JEST_PASSED.match(line))}
    out, file = [], None
    for i in range(start, len(lines)):
        line = lines[i].rstrip()
        if m := JEST_FILE.match(line):
            file = m[1]
        elif line.startswith(("PASS ", " PASS ", "Test Suites:")):
            file = None
        elif file and passed.get(file, -1) < i and (m := JEST_TEST.match(line)):
            text = next((t.strip() for t in lines[i + 1 : i + 6] if t.strip()), "")
            error_type, message = split_error(text)
            if m[1].startswith("Test suite failed to run"):
                out.append(Failure("jest", "test", file, "suite failed to run", text, excerpt(lines, i)))
            else:
                out.append(Failure("jest", "test", f"{file} > {m[1]}", error_type, message, excerpt(lines, i)))
    return out


def vitest(lines: list[str]) -> list[Failure]:
    out = []
    for i, line in enumerate(lines):
        if not line.startswith(("FAIL", " FAIL")) or not (m := VITEST_FAIL.match(line.rstrip())):
            continue
        rest = m[1]
        if " > " in rest:
            head, name = rest.split(" > ", 1)
        elif rest.endswith(" ]") and " [ " in rest:
            head, name = rest.split(" [ ", 1)[0], ""
        else:
            continue
        f = VITEST_FILE.fullmatch(head.split()[-1]) if head.split() else None
        if not f:
            continue
        error_type, message = next(
            (split_error(t) for t in lines[i + 1 : i + 8] if ERROR_TYPE.match(t.strip())), ("", "")
        )
        test_id = f"{f[1]} > {name}" if name else f[1]
        out.append(Failure("vitest", "test", test_id, error_type, message, excerpt(lines, i)))
    return out


# Not in DESIGN.md's list: added because JavaScript jobs fail on type errors as often as on tests.
TSC_ERROR = re.compile(r"^(\S+\.[cm]?tsx?)(?:\(\d+,\d+\): |:\d+:\d+ - )error (TS\d+): (.+)$")


def tsc(lines: list[str]) -> list[Failure]:
    return [
        Failure("tsc", "compile", m[1], m[2], m[3], line)
        for line in lines
        if "error TS" in line and (m := TSC_ERROR.match(line))
    ]


# --- Playwright and node:test, from their closing summaries ---------------------------------------------

PLAYWRIGHT_FAILED = re.compile(r"^\s+\d+ failed$")
PLAYWRIGHT_TEST = re.compile(r"^\s+\[([^\]]+)\] › (\S+?)(?::\d+:\d+)? › (.+)$")  # matched on rstripped lines
NODE_TEST_AT = re.compile(r"^test at (\S+?):\d+:\d+$")
NODE_TEST_FAIL = re.compile(r"^✖ (.+?)(?: \([\d.]+m?s\))?$")
NODE_TEST_CANCELLED = "'test did not finish before its parent and was cancelled'"  # a consequence of its parent


def playwright(lines: list[str]) -> list[Failure]:
    """The tests listed under `N failed` in Playwright's closing summary; those under `N flaky` passed on a retry."""
    out = []
    for i, line in enumerate(lines):
        if PLAYWRIGHT_FAILED.match(line.rstrip()):
            for j in range(i + 1, len(lines)):
                if not (m := PLAYWRIGHT_TEST.match(lines[j].rstrip())):
                    break
                out.append(Failure("playwright", "test", f"[{m[1]}] {m[2]} › {m[3]}", "", "", excerpt(lines, j)))
    return out


def node_test(lines: list[str]) -> list[Failure]:
    """The `test at FILE` / `✖ NAME` pairs after the spec reporter's first `✖ failing tests:` (a job may run several)."""
    out, start = [], min((i for i, line in enumerate(lines) if line == "✖ failing tests:"), default=len(lines))
    for i in range(start + 1, len(lines) - 1):
        if (at := NODE_TEST_AT.match(lines[i])) and (m := NODE_TEST_FAIL.match(lines[i + 1].rstrip())):
            text = lines[i + 2].strip() if i + 2 < len(lines) else ""
            if text != NODE_TEST_CANCELLED:
                error_type, message = split_error(text)
                out.append(Failure("node-test", "test", f"{at[1]} > {m[1]}", error_type, message, excerpt(lines, i)))
    return out


# --- infra classifier and generic fallback ----------------------------------------------------------------

INFRA = [
    ("runner-lost", re.compile(r"runner has received a shutdown signal|lost communication with the server|self.hosted runner administrator", re.I)),
    ("job-timeout", re.compile(r"has exceeded the maximum execution time", re.I)),
    ("cancelled", re.compile(r"^##\[error\]The (?:operation|job) was canceled")),
    ("out-of-memory", re.compile(r"\bout of memory\b|OOMKilled|Cannot allocate memory|Killed signal terminated program", re.I)),
    ("disk-full", re.compile(r"No space left on device|not enough space on the disk", re.I)),
    ("rate-limit", re.compile(r"rate limit exceeded|429 Too Many Requests", re.I)),
    ("network", re.compile(
        r"Connection failed \[IP|Could not resolve host|no such host|Temporary failure in name resolution"
        r"|CONNECTION FAILED|Connection reset by peer|TLS handshake timeout|ECONNRESET|ETIMEDOUT|EAI_AGAIN"
        r"|\b50[234] (?:Bad Gateway|Service Unavailable|Gateway Time-?out)|network is unreachable",
        re.I,
    )),
]
INFRA_BY_NAME = dict(INFRA)
INFRA_WINDOW = 40
EXIT = re.compile(r"^Process completed with exit code (\d+)\.?$")
ERROR_LINE = re.compile(r"\berror(?: TS\d+)?\s*[:\[]|\w(?:Error|Exception):|\b[1-9]\d* errors?\b|^E: ", re.I)
# ESLint's problem matcher annotates `line:col  error  message  rule`; the file is printed on the line above.
ESLINT_POSITION = re.compile(r"^\d+:\d+\s+")


def failing_steps(lines: list[str]) -> list[tuple[str, list[str]]]:
    return [(name, body) for name, body in steps(lines) if any(b.startswith("##[error]") for b in body)]


def infra(failed: list[tuple[str, list[str]]]) -> list[Failure]:
    """The runner or the network, judged on the end of each failing step only: earlier steps often
    survive a retried download that has nothing to do with the failure."""
    for name, body in failed:
        window = body[-INFRA_WINDOW:]
        for category, pattern in INFRA:
            for line in reversed(window):
                if pattern.search(line):
                    message = line.removeprefix("##[error]").strip()
                    return [Failure("infra", "infra", category, "", message, "\n".join(window[-12:]))]
    return []


def generic(failed: list[tuple[str, list[str]]]) -> list[Failure]:
    """One failure per `##[error]` annotation of a failing step, else its last error line, else its exit code."""
    out = []
    for name, body in failed:
        errors = error_lines(body)
        codes = [m[1] for m in map(EXIT.match, errors) if m]
        error_type = f"exit code {codes[0]}" if codes else ""
        texts, above = [], ""
        for b in body:
            if not b.startswith("##[error]"):
                above = b.strip() or above
            elif not EXIT.match(text := b[len("##[error]"):].strip()):
                p = ESLINT_POSITION.match(text)
                texts.append(f"{ROOT.sub('', above)} {text[p.end():]}" if p else text)
        if not texts:
            last = next((b.strip() for b in reversed(body) if ERROR_LINE.search(b) and not b.startswith("##[")), "")
            texts = [last]
        for text in texts:
            out.append(Failure("generic", "step", name, error_type, text, "\n".join(body[-12:])))
    return out


def out_of_resources(f: Failure) -> Failure:
    """A test or build that failed because the runner ran out of memory or disk is infra, as DESIGN.md says."""
    if "Assert" in f.error_type:
        return f  # a test that checks a message about memory or disk is a code failure
    for category in ("out-of-memory", "disk-full"):
        if INFRA_BY_NAME[category].search(f.message):
            return Failure("infra", "infra", category, "", f.message, f.excerpt)
    return f


def extract(lines: list[str]) -> list[Failure]:
    # The rest of the infra classifier is consulted only when no test or compile failure is found: jobs that
    # fail tests often also show a runner or network error (a container hook, a retried download).
    found = [
        out_of_resources(f) for f in [
            *pytest(lines), *cargo_tests(lines), *cargo_diagnostics(lines), *go(lines),
            *jest(lines), *vitest(lines), *tsc(lines), *playwright(lines), *node_test(lines),
        ]
    ]
    if not found:
        failed = failing_steps(lines)
        found = infra(failed) or generic(failed)
    seen, out = set(), []
    for f in found:
        if (sig := signature(f)) not in seen:
            seen.add(sig)
            out.append(f)
    return out
