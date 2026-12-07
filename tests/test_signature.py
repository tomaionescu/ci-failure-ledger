from ciledger.extract import Failure
from ciledger.signature import normalise, signature

# The same failure as two runs print it: other timestamp, duration, temp dir, address, line numbers, port, ids.
RUN_1 = (
    "2026-12-04T06:27:39.3099956Z thread 'main' (60709) panicked at /home/runner/work/cargo/cargo/src/lib.rs:2787:10: "
    "timed out after 1.55s at 0x7ffd5a2b1c40 in /tmp/pytest-of-runner/pytest-3/test_x0/foo.py:12 "
    "listening on localhost:43291 job 145332545210"
)
RUN_2 = (
    "2026-12-05T11:02:01.0000001Z thread 'main' (8813) panicked at D:\\a\\cargo\\cargo\\src\\lib.rs:2790:9: "
    "timed out after 12ms at 0x55d0c3a0 in /tmp/pytest-of-runner/pytest-7/test_x1/foo.py:40 "
    "listening on localhost:36315 job 146150135990"
)


def failure(test_id="tests/test_a.py::test_x", message="assert 1 == 2", kind="test"):
    return Failure("pytest", kind, test_id, "AssertionError", message, "")


def test_normalise_removes_what_changes_between_runs():
    assert normalise(RUN_1) == normalise(RUN_2)
    assert "<ts>" in normalise(RUN_1) and "<tmp>" in normalise(RUN_1) and "<addr>" in normalise(RUN_1)


def test_normalise_keeps_what_identifies_the_failure():
    assert normalise("KeyError: 'name'") != normalise("KeyError: 'path'")


def test_same_failure_in_two_runs_has_one_signature():
    a = Failure("cargo", "compile", "crates\\uv\\src\\lib.rs", "E0425", RUN_1, "")
    b = Failure("cargo", "compile", "crates/uv/src/lib.rs", "E0425", RUN_2, "")
    assert signature(a) == signature(b)


def test_a_test_is_identified_by_id_and_error_type_not_by_the_numbers_in_its_message():
    assert signature(failure(message="assert 1 == 2")) == signature(failure(message="assert 7 == 9"))


def test_different_test_ids_give_different_signatures():
    names = ["test_case_1", "test_case_2", "test_x[a-b]", "test_x[a-c]", "TestA/sub_1", "TestA/sub_2"]
    sigs = {signature(failure(test_id=f"tests/test_a.py::{n}")) for n in names}
    assert len(sigs) == len(names)


def test_signature_is_16_hex_digits():
    sig = signature(failure())
    assert len(sig) == 16 and int(sig, 16) >= 0


def test_normalise_removes_hashes_line_numbers_and_tsc_positions():
    pairs = [
        ("cannot fetch c02e1e3fff31fe11c1866172321ae9804614fb66", "cannot fetch d7c78236a023223e1c47f877b78a3ed7a0467839"),
        ('File "a.py", line 12, in f', 'File "a.py", line 40, in f'),
        ("src/a.ts(56,34): error", "src/a.ts(57,3): error"),
    ]
    for a, b in pairs:
        assert normalise(a) == normalise(b), a


def test_kind_is_part_of_the_signature():
    lint = Failure("cargo", "lint", "src/lib.rs", "x", "m", "")
    assert signature(lint) != signature(lint._replace(kind="compile"))
