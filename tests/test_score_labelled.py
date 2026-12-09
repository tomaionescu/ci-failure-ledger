import importlib.util
from pathlib import Path

import pytest

path = Path(__file__).parent.parent / "tools" / "score_labelled.py"
spec = importlib.util.spec_from_file_location("score_labelled", path)
score = importlib.util.module_from_spec(spec)
spec.loader.exec_module(score)


def extracted(kind="test", test_id="a.py::t", message=""):
    return {"tool": "pytest", "kind": kind, "test_id": test_id, "error_type": "", "message": message}


def test_each_extracted_failure_finds_at_most_one_expected():
    expected = [{"kind": "test", "test_id": "a.py::t"}, {"kind": "test", "test_id": "a.py::t"}]
    missed, false = score.match(expected, [extracted()])
    assert len(missed) == 1 and false == []


def test_kind_test_id_and_message_must_agree_but_a_generic_step_may_stand_for_any_kind():
    lint = {"kind": "lint", "test_id": "x.ts", "message": "Insert"}
    assert not score.finds(extracted(kind="test", test_id="x.ts", message="Insert"), lint)
    assert not score.finds(extracted(kind="lint", test_id="x.ts", message="Delete"), lint)
    assert score.finds(extracted(kind="step", test_id="Run lint", message="x.ts error Insert"), lint)


def test_no_logs_exits_with_a_message(tmp_path, monkeypatch):
    monkeypatch.setattr(score, "ROOT", tmp_path)
    with pytest.raises(SystemExit, match="has no logs"):
        score.main()
