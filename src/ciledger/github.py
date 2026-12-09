"""A small client for the GitHub REST API on urllib: runs, jobs, job logs and pull-request comments."""

import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
MAX_WAIT = 60  # seconds; a longer rate-limit wait fails the command instead of burning runner minutes
RETRIES = 3
NEXT = re.compile(r'<([^>]+)>;\s*rel="next"')


class GitHubError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def rate_limit_wait(status: int, headers) -> float | None:
    """Seconds to wait before retrying a rate-limited request, or None when the response is not a rate limit."""
    if status not in (403, 429):
        return None
    if headers.get("retry-after"):
        try:
            return max(1.0, float(headers["retry-after"]))
        except ValueError:  # an HTTP date
            return 60.0
    if headers.get("x-ratelimit-remaining") == "0":
        return max(1.0, float(headers.get("x-ratelimit-reset", 0)) - time.time())
    return 60.0 if status == 429 else None


class Client:
    def __init__(self, base: str = API, token: str | None = None):
        self.base = base.rstrip("/")
        self.token = os.environ.get("GITHUB_TOKEN", "") if token is None else token
        self.requests = 0

    def _request(self, url: str, method: str = "GET", body: dict | None = None):
        path = urllib.parse.urlsplit(url).path
        if not url.startswith(self.base + "/"):
            raise GitHubError(f"{method} {path}: refusing a URL outside {self.base}")
        req = urllib.request.Request(
            url,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "ciledger",
                "Content-Type": "application/json",
            },
        )
        if self.token:
            # Unredirected: the log redirect points to a storage host that must not receive the token.
            req.add_unredirected_header("Authorization", f"Bearer {self.token}")
        for attempt in range(RETRIES + 1):
            self.requests += 1
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    return resp.headers, resp.read()
            except urllib.error.HTTPError as e:
                e.close()
                wait = rate_limit_wait(e.code, e.headers)
                if wait is None and e.code >= 500:
                    wait = 2.0**attempt
                if wait is None or attempt == RETRIES:
                    raise GitHubError(f"{method} {path}: HTTP {e.code}", e.code) from None
                if wait > MAX_WAIT:
                    raise GitHubError(f"{method} {path}: rate limited for {wait:.0f} s", e.code) from None
                time.sleep(wait)
            except (OSError, http.client.HTTPException) as e:  # the network, a timeout, a body cut short
                if attempt == RETRIES:
                    raise GitHubError(f"{method} {path}: {e}") from None
                time.sleep(2.0**attempt)

    def _url(self, path: str, params: dict) -> str:
        return self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")

    def get(self, path: str, **params) -> dict:
        return json.loads(self._request(self._url(path, params))[1])

    def paged(self, path: str, key: str | None, **params) -> list:
        """All items of a list endpoint, following the `Link: rel="next"` header; `key` names the list in the object."""
        url, out = self._url(path, {"per_page": 100, **params}), []
        while url:
            headers, data = self._request(url)
            data = json.loads(data)
            out.extend(data[key] if key else data)
            m = NEXT.search(headers.get("link", ""))
            url = m[1] if m else None
        return out

    def send(self, method: str, path: str, body: dict) -> dict:
        return json.loads(self._request(self.base + path, method, body)[1])

    def log(self, repo: str, job_id: int) -> str | None:
        """The raw log of a job, or None when GitHub no longer has it (expired or deleted)."""
        try:
            # shortcut: the whole log is held in memory; stream it line by line if logs over ~100 MB show up.
            return self._request(f"{self.base}/repos/{repo}/actions/jobs/{job_id}/logs")[1].decode("utf-8", "replace")
        except GitHubError as e:
            if e.status in (404, 410):
                return None
            if e.status == 403 and not self.token:
                raise GitHubError(f"{e}: GitHub serves job logs only with a token; set GITHUB_TOKEN", 403) from None
            raise
