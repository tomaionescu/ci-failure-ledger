"""Signature stability on the corpus: the same failure in two runs must give one signature,
and one signature must never stand for two different failures.

Usage: python tools/check_signatures.py [corpus/logs]
"""
import collections
import json
import sys
from pathlib import Path

from ciledger.extract import extract
from ciledger.logs import read_log
from ciledger.signature import signature

runs = collections.defaultdict(lambda: collections.defaultdict(set))
keys = collections.defaultdict(set)
log_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "corpus/logs")
if not any(log_dir.glob("*.log")):
    sys.exit(f"{log_dir} has no logs: run corpus/collect.sh first (the numbers in the README came from logs that are not committed)")
for path in sorted(log_dir.glob("*.log")):
    meta = json.loads(path.with_suffix(".json").read_text())
    for f in extract(read_log(path)):
        keys[signature(f)].add((f.tool, f.kind, f.test_id))
        if f.kind in ("test", "compile"):
            runs[(meta["repo"], f.tool, f.kind, f.test_id, f.error_type)][meta["run"]].add(signature(f))
repeated = {k: v for k, v in runs.items() if len(v) > 1}
stable = sum(len(set().union(*v.values())) == 1 for v in repeated.values())
shared = sum(len(v) > 1 for v in keys.values())
print(f"same test or compile failure in 2 or more runs: {len(repeated)}, with one signature: {stable}")
print(f"signatures shared by different (tool, kind, test_id): {shared}")
sys.exit(stable != len(repeated) or shared > 0)
