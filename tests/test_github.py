import time

import pytest

from ciledger import github
from ciledger.github import Client, GitHubError

TOKEN = "test-token-not-real"


@pytest.fixture
def sleeps(monkeypatch):
    waits = []
    monkeypatch.setattr(github.time, "sleep", waits.append)
    return waits


def test_paged_follows_the_next_link(stub):
    stub.routes[("GET", "/repos/o/n/actions/runs?per_page=100&status=completed")] = (
        200, {"link": '<{url}/page2>; rel="next", <{url}/page2>; rel="last"'}, {"workflow_runs": [1, 2]})
    stub.routes[("GET", "/page2")] = (200, {}, {"workflow_runs": [3]})
    client = Client(stub.url, TOKEN)
    assert client.paged("/repos/o/n/actions/runs", "workflow_runs", status="completed") == [1, 2, 3]
    assert client.requests == 2


def test_a_next_link_to_another_host_is_refused(stub):
    stub.routes[("GET", "/list")] = (200, {"link": '<http://other.invalid/steal>; rel="next"'}, [1])
    with pytest.raises(GitHubError, match="refusing"):
        Client(stub.url, TOKEN).paged("/list", None)
    assert len(stub.seen) == 1


def test_log_redirect_does_not_carry_the_token(stub):
    stub.routes[("GET", "/repos/o/n/actions/jobs/7/logs")] = (302, {"location": "{url}/blob/7?sig=abc"}, "")
    stub.routes[("GET", "/blob/7")] = (200, {}, "2026-12-04T06:34:32.5271001Z hello\n")
    assert Client(stub.url, TOKEN).log("o/n", 7) == "2026-12-04T06:34:32.5271001Z hello\n"
    (_, _, api_headers, _), (_, blob_path, blob_headers, _) = stub.seen
    assert api_headers["authorization"] == f"Bearer {TOKEN}"
    assert blob_path.startswith("/blob/7") and "authorization" not in blob_headers


@pytest.mark.parametrize("status", [404, 410])
def test_an_expired_log_is_none(stub, status):
    stub.routes[("GET", "/repos/o/n/actions/jobs/7/logs")] = (status, {}, {"message": "gone"})
    assert Client(stub.url, TOKEN).log("o/n", 7) is None


def test_other_errors_raise_without_the_token(stub, sleeps):
    stub.routes[("GET", "/repos/o/n/actions/jobs/7/logs")] = (500, {}, {"message": TOKEN})
    with pytest.raises(GitHubError) as e:
        Client(stub.url, TOKEN).log("o/n", 7)
    assert e.value.status == 500 and TOKEN not in str(e.value)


@pytest.mark.parametrize("retry_after, wait", [("3", 3.0), ("Wed, 21 Oct 2026 07:28:00 GMT", 60.0)])
def test_retry_after_is_waited_for(stub, sleeps, retry_after, wait):
    stub.routes[("GET", "/x")] = [(429, {"retry-after": retry_after}, {}), (200, {}, {"ok": 1})]
    assert Client(stub.url, TOKEN).get("/x") == {"ok": 1}
    assert sleeps == [wait]


def test_primary_rate_limit_waits_until_reset(stub, sleeps):
    reset = str(int(time.time()) + 20)
    stub.routes[("GET", "/x")] = [(403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": reset}, {}), (200, {}, {})]
    Client(stub.url, TOKEN).get("/x")
    assert len(sleeps) == 1 and 15 <= sleeps[0] <= 21


def test_a_long_rate_limit_fails_instead_of_waiting(stub, sleeps):
    stub.routes[("GET", "/x")] = (429, {"retry-after": "3600"}, {})
    with pytest.raises(GitHubError, match="rate limited"):
        Client(stub.url, TOKEN).get("/x")
    assert sleeps == []


def test_retries_are_bounded(stub, sleeps):
    stub.routes[("GET", "/x")] = (429, {"retry-after": "1"}, {})
    with pytest.raises(GitHubError, match="HTTP 429"):
        Client(stub.url, TOKEN).get("/x")
    assert len(sleeps) == github.RETRIES and len(stub.seen) == github.RETRIES + 1


def test_a_forbidden_request_is_not_retried(stub, sleeps):
    stub.routes[("GET", "/x")] = (403, {"x-ratelimit-remaining": "4999"}, {"message": "Resource not accessible"})
    with pytest.raises(GitHubError, match="HTTP 403"):
        Client(stub.url, TOKEN).get("/x")
    assert sleeps == []


def test_a_refused_connection_is_a_github_error(sleeps):
    with pytest.raises(GitHubError):
        Client("http://127.0.0.1:9", TOKEN).get("/x")


def test_server_errors_are_retried(stub, sleeps):
    stub.routes[("GET", "/x")] = [(502, {}, {}), (500, {}, {}), (200, {}, {"ok": 1})]
    assert Client(stub.url, TOKEN).get("/x") == {"ok": 1}
    assert sleeps == [1.0, 2.0]


def test_network_errors_are_retried_and_bounded(sleeps):
    with pytest.raises(GitHubError):
        Client("http://127.0.0.1:9", TOKEN).get("/x")
    assert len(sleeps) == github.RETRIES


def test_a_429_without_rate_limit_headers_waits_a_minute(stub, sleeps):
    stub.routes[("GET", "/x")] = [(429, {}, {}), (200, {}, {"ok": 1})]
    assert Client(stub.url, TOKEN).get("/x") == {"ok": 1}
    assert sleeps == [60.0]


def test_a_body_cut_short_is_retried(stub, sleeps):
    stub.routes[("GET", "/x")] = [(200, {"content-length": "999999"}, "short"), (200, {}, {"ok": 1})]
    assert Client(stub.url, TOKEN).get("/x") == {"ok": 1}
    assert sleeps == [1.0]


def test_a_body_always_cut_short_is_a_github_error(stub, sleeps):
    stub.routes[("GET", "/x")] = (200, {"content-length": "999999"}, "short")
    with pytest.raises(GitHubError):
        Client(stub.url, TOKEN).get("/x")


def test_a_log_refused_without_a_token_says_that_logs_need_one(stub):
    stub.routes[("GET", "/repos/o/n/actions/jobs/7/logs")] = (403, {}, {"message": "Must have admin rights to Repository."})
    with pytest.raises(GitHubError, match="set GITHUB_TOKEN") as e:
        Client(stub.url, "").log("o/n", 7)
    assert e.value.status == 403
