"""Read a raw GitHub Actions job log into clean lines and steps."""

import re

# `gh run view --log` puts `JOB<TAB>STEP<TAB>` and a BOM before it. The lazy `??` tries a bare timestamp first,
# so a raw line that holds tabs keeps its text.
TIMESTAMP = re.compile(r"^(?:[^\t]*\t[^\t]*\t\ufeff?)??\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ?")
# gh 2.105 `gh run view --log` writes the escape byte as the two characters `^[`.
ANSI = re.compile(r"(?:\x1b|\^\[)\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
# Monorepo runners (turbo, nx) prefix each output line with `package:task: `.
TASK_PREFIX = re.compile(r"^(?:@?[\w.-]+(?:/[\w.-]+)?|//):[a-z][\w-]*: ")


def clean_lines(text: str) -> list[str]:
    """Lines without the BOM, the timestamp GitHub prefixes to each line, ANSI escapes, task prefixes and line ends."""
    return [
        TASK_PREFIX.sub("", ANSI.sub("", TIMESTAMP.sub("", line)), count=1)
        for line in text.lstrip("\ufeff").splitlines()
    ]


def read_log(path) -> list[str]:
    with open(path, encoding="utf-8", errors="replace") as f:
        return clean_lines(f.read())


def steps(lines: list[str]) -> list[tuple[str, list[str]]]:
    """Split clean lines into (step name, lines) by the `##[group]Run ...` header each step starts with.

    shortcut: nested groups inside a step and steps of composite actions stay in the enclosing step;
    split on `##[start-action` markers too if a report ever needs the inner step.
    """
    out = [("Set up job", [])]
    for line in lines:
        if line.startswith("##[group]Run "):
            out.append((line[len("##[group]"):], []))
        elif line.startswith("Post job cleanup."):
            out.append(("Post job cleanup", []))
        out[-1][1].append(line)
    return out


def error_lines(lines: list[str]) -> list[str]:
    """Texts of the `##[error]` annotations, in order."""
    return [line[len("##[error]"):].strip() for line in lines if line.startswith("##[error]")]
