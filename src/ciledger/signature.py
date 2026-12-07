"""Stable identity of a failure across runs."""

import hashlib
import re

from .logs import ANSI

# Checkout roots of hosted and self-hosted runners (Linux, macOS, Windows, containers).
ROOT = re.compile(
    r"(?:/home/runner/work|/Users/runner/work|/__w|/opt/actions-runner/_work|[A-Za-z]:/a)/[^/\s]+/[^/\s]+/"
)
# Applied in order; each pattern replaces something that changes between runs of the same failure.
RULES = [
    (re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?"), "<ts>"),
    (re.compile(r"\b\d\d:\d\d:\d\d(?:\.\d+)?\b"), "<ts>"),
    (re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"), "<uuid>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b"), "<addr>"),
    (re.compile(r"\b[0-9a-f]{12,}\b"), "<hash>"),
    (re.compile(r"(\.[A-Za-z]\w*)(?::\d+){1,2}\b"), r"\1"),
    (re.compile(r"(\.[A-Za-z]\w*)\(\d+,\d+\)"), r"\1"),
    (re.compile(r"(?:/home/runner/work/_temp|/tmp|/private/var/folders|/var/folders|[A-Za-z]:/Users/[^/\s]+/AppData/Local/Temp|/Users/runner/AppData/Local/Temp)/[^\s'\"`:,)\]]*"), "<tmp>"),
    (ROOT, ""),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"), "<ip>"),
    (re.compile(r"(localhost|\[::1?\]):\d+"), r"\1:<port>"),
    (re.compile(r"\b(line|col|column) \d+\b", re.I), r"\1 <n>"),
    (re.compile(r"\b\d+(?:\.\d+)?\s?(?:ms|µs|us|ns|s|sec|secs|seconds|m|min|minutes|h)\b"), "<dur>"),
    (re.compile(r"\b\d{4,}\b"), "<n>"),
    (re.compile(r"\s+"), " "),
]


def normalise(text: str) -> str:
    text = ANSI.sub("", text).replace("\\", "/")
    for pattern, repl in RULES:
        text = pattern.sub(repl, text)
    return text.strip()


def signature(failure) -> str:
    """First 16 hex digits of SHA-256 over tool | kind | test_id | error_type | normalised first message line.

    A test with an id is identified by its id and error type only, so a changed value in the assertion
    message does not split one failing test into many.
    """
    test_id = ROOT.sub("", failure.test_id.replace("\\", "/"))
    first = (failure.message.splitlines() or [""])[0]
    message = "" if failure.kind == "test" and test_id else normalise(first)
    key = "|".join([failure.tool, failure.kind, test_id, failure.error_type, message])
    return hashlib.sha256(key.encode()).hexdigest()[:16]
