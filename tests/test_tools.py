import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


@pytest.mark.parametrize("tool", ["measure_corpus.py", "check_signatures.py"])
def test_a_log_directory_without_logs_exits_with_a_message(tool, tmp_path):
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    done = subprocess.run([sys.executable, str(ROOT / "tools" / tool), str(tmp_path)], capture_output=True, text=True, env=env)
    assert done.returncode == 1 and "has no logs" in done.stderr
