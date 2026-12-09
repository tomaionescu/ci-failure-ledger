"""Score `ciledger extract --json` against the labelled sample in corpus/labelled.jsonl.

Usage: uv run python tools/score_labelled.py [corpus/labelled.jsonl]

An extracted failure finds an expected one when
- its kind maps to the expected kind (test->test, compile->build, lint->lint, infra->infra, step->other),
  or it is a generic step failure, which may stand for a failure of any kind;
- the expected test_id, if any, is part of the extracted test_id or message;
- the expected message, if any, is part of the extracted message.
Each extracted failure finds at most one expected failure. Tools are not compared: the labels name the real tool
(eslint, playwright), the extractor names its own family.
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KIND = {"test": "test", "compile": "build", "lint": "lint", "infra": "infra", "step": "other"}


def finds(f: dict, e: dict) -> bool:
    if KIND[f["kind"]] != e["kind"] and f["kind"] != "step":
        return False
    text = (f["test_id"] + " " + f["message"]).replace("\\", "/")
    return (e["test_id"] is None or e["test_id"] in text) and e.get("message", "") in f["message"]


def match(expected: list[dict], extracted: list[dict]) -> tuple[list[dict], list[dict]]:
    """(expected failures not found, extracted failures that found nothing)."""
    left, missed = list(extracted), []
    for e in expected:
        hit = next((f for f in left if finds(f, e)), None)
        if hit is None:
            missed.append(e)
        else:
            left.remove(hit)
    return missed, left


def extract(log: Path) -> list[dict]:
    out = subprocess.run([sys.executable, "-m", "ciledger", "extract", str(log), "--json"],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def main(path: str = "corpus/labelled.jsonl") -> None:
    if not any((ROOT / "corpus" / "logs").glob("*.log")):
        sys.exit("corpus/logs has no logs: run corpus/collect.sh first (the numbers in the README came from logs that are not committed)")
    rows = [json.loads(line) for line in (ROOT / path).read_text().splitlines() if line.strip()]
    n_expected = n_found = n_false = n_right = 0
    misses, falses = [], []
    print(f"{'log':<62} {'expected':>8} {'found':>6} {'false':>6}  right")
    for row in rows:
        extracted = extract(ROOT / "corpus" / "logs" / row["log"])
        missed, false = match(row["expected"], extracted)
        found = len(row["expected"]) - len(missed)
        right = not missed and not false
        n_expected += len(row["expected"])
        n_found += found
        n_false += len(false)
        n_right += right
        misses += [(row["log"], e) for e in missed]
        falses += [(row["log"], f) for f in false]
        print(f"{row['log'][:62]:<62} {len(row['expected']):>8} {found:>6} {len(false):>6}  {'yes' if right else 'no'}")
    print(f"\ntotal: {len(rows)} logs, {n_found}/{n_expected} expected failures found "
          f"(recall {n_found / max(n_expected, 1):.2f}), {n_false} false extractions, {n_right} logs fully right")
    print("\nmisses:")
    for log, e in misses:
        print(f"  {log}: {e['tool']}/{e['kind']} {e['test_id']!r} {e.get('message', '')!r} ({e['note']})")
    print("\nfalse extractions:")
    for log, f in falses:
        print(f"  {log}: {f['tool']}/{f['kind']} {f['test_id'][:80]!r} {f['error_type']!r} {f['message'][:100]!r}")


if __name__ == "__main__":
    main(*sys.argv[1:])
