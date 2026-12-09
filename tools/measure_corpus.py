"""Measure extraction over corpus/logs: coverage, counts per tool and kind, frequent and shared signatures.

Usage: uv run python tools/measure_corpus.py [LOG_DIR]
"""

import json
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from ciledger.extract import extract
from ciledger.logs import read_log
from ciledger.signature import signature

LEVEL = {"test", "compile", "lint"}


def main(log_dir: Path) -> None:
    if not any(log_dir.glob("*.log")):
        sys.exit(f"{log_dir} has no logs: run corpus/collect.sh first (the numbers in the README came from logs that are not committed)")
    category, per_tool, per_kind = Counter(), Counter(), Counter()
    logs_by_sig, repos_by_sig, branches_by_sig, example = defaultdict(set), defaultdict(set), defaultdict(set), {}
    paths = sorted(log_dir.glob("*.log"))
    for path in paths:
        meta = json.loads(path.with_suffix(".json").read_text())
        repo = meta["repo"]
        failures = extract(read_log(path))
        kinds = {f.kind for f in failures}
        if kinds & LEVEL:
            category["test or compile level"] += 1
        elif "infra" in kinds:
            category["infra only"] += 1
        elif failures:
            category["generic fallback only"] += 1
        else:
            category["nothing"] += 1
        for f in failures:
            sig = signature(f)
            per_tool[f.tool] += 1
            per_kind[f.kind] += 1
            logs_by_sig[sig].add((repo, path.name))
            repos_by_sig[sig].add(repo)
            branches_by_sig[sig].add((repo, meta["branch"]))
            example[sig] = f

    print(f"logs total: {len(paths)}")
    for name in ("test or compile level", "infra only", "generic fallback only", "nothing"):
        print(f"  {name}: {category[name]}")
    print("failures per tool:", dict(per_tool.most_common()))
    print("failures per kind:", dict(per_kind.most_common()))

    print("\n15 most frequent signatures (logs, repos, tool/kind, test_id | error_type | message):")
    for sig in sorted(logs_by_sig, key=lambda s: (-len(logs_by_sig[s]), s))[:15]:
        f = example[sig]
        print(f"  {sig} logs={len(logs_by_sig[sig])} repos={len(repos_by_sig[sig])} {f.tool}/{f.kind}"
              f" {f.test_id[:70]} | {f.error_type} | {f.message[:60]}")

    print("\npairs of logs from different repositories sharing a signature:")
    pairs = 0
    for sig, logs in sorted(logs_by_sig.items()):
        for (repo_a, a), (repo_b, b) in combinations(sorted(logs), 2):
            if repo_a != repo_b:
                pairs += 1
                f = example[sig]
                print(f"  {sig} {f.kind}{' (infra)' if f.kind == 'infra' else ''}: {a} <> {b}")
    print(f"  total: {pairs}")

    # One repository, different branches: the same failure on several pull requests, or different failures merged.
    print("\nsignatures seen on different branches of one repository (read each: same failure, or merged?):")
    shared = 0
    for sig, branches in sorted(branches_by_sig.items()):
        per_repo = Counter(repo for repo, _ in branches)
        for repo, n in sorted(per_repo.items()):
            if n > 1:
                shared += 1
                f = example[sig]
                print(f"  {sig} {repo} branches={n} {f.tool}/{f.kind} {f.test_id[:60]} | {f.error_type} | {f.message[:50]}")
    print(f"  total: {shared}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "corpus" / "logs")
