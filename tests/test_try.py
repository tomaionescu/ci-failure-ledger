import os


def test_fails_on_the_first_attempt_only():
    assert os.environ.get("GITHUB_RUN_ATTEMPT", "2") != "1"
