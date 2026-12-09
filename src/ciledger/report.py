"""Markdown for the job summary and the pull-request comment."""

MARKER = "<!-- ciledger -->"  # the comment of each watched workflow carries its id in it: `<!-- ciledger 7 -->`
SECTIONS = [
    ("new", "New"),
    ("flaky", "Flaky: passed on another attempt of the same job"),
    ("on-default-branch", "Already failing on the default branch"),
    ("infra", "Runner or network"),
]
SHOWN = 50  # failures listed per section
BODY_LIMIT = 60_000  # characters; GitHub rejects a comment over 65536


def count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def code(text) -> str:
    """Text from a log or the API as an inline code span: no line breaks, backticks or live @mentions."""
    text = " ".join("".join(c for c in str(text) if c.isprintable() or c.isspace()).split())
    text = text.replace("`", "'").replace("@", "@\u200b")
    return f"`{text}`" if text else ""


def item(group: list[dict]) -> str:
    f = group[0]
    what = " ".join(filter(None, [code(f["test_id"]), code(f["error_type"]), code(f["message"])]))
    jobs = sorted({g["job"] for g in group})
    more = f" and {len(jobs) - 1} more job{'s' if len(jobs) > 2 else ''}" if len(jobs) > 1 else ""
    return f"- {what} in {code(jobs[0])}{more}"


def render(repo: str, run_id: int, rows: list[dict], jobs: list[tuple[str, bool, int, int]], history: tuple[int, int]) -> str:
    by_signature: dict[str, list[dict]] = {}
    for r in rows:
        by_signature.setdefault(r["signature"], []).append(r)
    groups = list(by_signature.values())
    counts = {key: sum(g[0]["label"] == key for g in groups) for key, _ in SECTIONS}
    n_jobs, days = history
    out = [
        MARKER,
        "### CI failure ledger",
        "",
        f"Run {code(run_id)} of {code(repo)}: {count(len(groups), 'distinct failure')} in {count(len(jobs), 'failed job')}, "
        + ", ".join(f"{counts[key]} {key}" for key, _ in SECTIONS) + ".",
        f"Labels looked at {count(n_jobs, 'job')} of the last {count(days, 'day')}; a failure the ledger has not seen is"
        " labelled new.",
    ]
    unread = [f"{code(name)} ({'log gone' if gone else 'no failure found in the log'})" for name, gone, n, _ in jobs if not n]
    cut = [f"{code(name)} ({dropped})" for name, _, _, dropped in jobs if dropped]
    if len(unread) > SHOWN:
        unread = unread[:SHOWN] + [f"and {len(unread) - SHOWN} more"]
    if len(cut) > SHOWN:
        cut = cut[:SHOWN] + [f"and {len(cut) - SHOWN} more"]
    size = sum(len(line) + 1 for line in out) + sum(len(u) + 2 for u in unread + cut) + 200
    for key, title in SECTIONS:
        section = [g for g in groups if g[0]["label"] == key]
        if not section:
            continue
        lines = []
        for g in section[:SHOWN]:
            line = item(g)
            if size + len(line) > BODY_LIMIT:
                break
            lines.append(line)
            size += len(line) + 1
        if len(section) > len(lines):
            lines.append(f"- and {len(section) - len(lines)} more")
        if key == "new":
            out += ["", f"#### {title} ({len(section)})", "", *lines]
        else:
            out += ["", f"<details><summary>{title} ({len(section)})</summary>", "", *lines, "", "</details>"]
    if unread:
        out += ["", "Failed jobs without a readable failure: " + ", ".join(unread) + "."]
    if cut:
        out += ["", "Failures not stored, beyond the limit per job: " + ", ".join(cut) + "."]
    return "\n".join(out) + "\n"


def comment(client, repo: str, run_id: int, body: str) -> int | None:
    """Create or update the ledger's comment on the run's pull request; the number of the pull request, or None."""
    run = client.get(f"/repos/{repo}/actions/runs/{run_id}")
    numbers = [p["number"] for p in run["pull_requests"] if f"/repos/{repo}/pulls/".lower() in p["url"].lower()]
    if not numbers and run.get("head_repository"):
        # A run from a fork lists no pull request; find it by its head branch.
        head = f"{run['head_repository']['owner']['login']}:{run['head_branch']}"
        numbers = [p["number"] for p in client.paged(f"/repos/{repo}/pulls", None, head=head, state="open")]
    if not numbers:
        return None
    number = numbers[0]
    marker = f"<!-- ciledger {run['workflow_id']} -->"  # one comment per watched workflow
    body = body.replace(MARKER, marker, 1)
    ours = [
        c for c in client.paged(f"/repos/{repo}/issues/{number}/comments", None)
        if c["body"].startswith(marker) and c["user"]["type"] == "Bot"
    ]
    if ours:
        client.send("PATCH", f"/repos/{repo}/issues/comments/{ours[-1]['id']}", {"body": body})
    else:
        client.send("POST", f"/repos/{repo}/issues/{number}/comments", {"body": body})
    return number
