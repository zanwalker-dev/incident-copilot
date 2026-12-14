"""Testes do GitHubReader com httpx.MockTransport (sem rede)."""

from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import pytest

from incident_copilot.online.github import CollectError, GitHubReader

TOKEN = "ghs_supersecrettoken123"
REPO = "acme/app"

Handler = Callable[[httpx.Request], httpx.Response]


def make_reader(handler: Handler) -> tuple[GitHubReader, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return GitHubReader(TOKEN, transport=httpx.MockTransport(recording)), seen


def run_json(run_id: int = 7, attempt: int = 1) -> dict[str, object]:
    return {
        "id": run_id,
        "run_attempt": attempt,
        "head_sha": "abc123",
        "conclusion": "failure",
        "created_at": "2026-12-12T10:00:00Z",
    }


def test_attempt_parses_run_and_sends_headers() -> None:
    reader, seen = make_reader(lambda r: httpx.Response(200, json=run_json()))
    result = reader.attempt(REPO, 7, 1)
    assert result.repo == REPO
    assert result.run_id == 7
    assert result.created_at == datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
    request = seen[0]
    assert request.url.path == "/repos/acme/app/actions/runs/7/attempts/1"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert request.headers["accept"] == "application/vnd.github+json"
    assert request.headers["x-github-api-version"] == "2022-11-28"


def test_job_log_follows_redirect_without_authorization() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(302, headers={"Location": "https://pipelines.example/log.txt"})
        return httpx.Response(200, content=b"linha 1\nlinha 2")

    reader, seen = make_reader(handler)
    assert reader.job_log(REPO, 99) == "linha 1\nlinha 2"
    assert len(seen) == 2
    assert seen[0].url.path == "/repos/acme/app/actions/jobs/99/logs"
    assert seen[1].url.host == "pipelines.example"
    assert "authorization" not in seen[1].headers
    assert "x-github-api-version" not in seen[1].headers


def test_job_log_expired_url_raises_collect_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(302, headers={"Location": "https://pipelines.example/log.txt"})
        return httpx.Response(404)

    reader, _ = make_reader(handler)
    with pytest.raises(CollectError):
        reader.job_log(REPO, 99)


def test_job_log_non_utf8_bytes_are_replaced() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(302, headers={"Location": "https://pipelines.example/log.txt"})
        return httpx.Response(200, content=b"ok \xff\xfe")

    reader, _ = make_reader(handler)
    assert reader.job_log(REPO, 99) == "ok ��"


def test_job_log_without_redirect_raises() -> None:
    reader, _ = make_reader(lambda r: httpx.Response(200, content=b"x"))
    with pytest.raises(CollectError):
        reader.job_log(REPO, 99)


def test_commit_diff_none_on_5xx_timeout_empty_or_too_big() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("lento", request=request)

    cases: list[Handler] = [
        lambda r: httpx.Response(503),
        timeout,
        lambda r: httpx.Response(200, content=b""),
        lambda r: httpx.Response(200, content=b"x" * 11),
    ]
    for handler in cases:
        reader, _ = make_reader(handler)
        assert reader.commit_diff(REPO, "abc", max_bytes=10) is None

    reader, seen = make_reader(lambda r: httpx.Response(200, content=b"diff --git"))
    assert reader.commit_diff(REPO, "abc", max_bytes=10) == "diff --git"
    assert seen[0].headers["accept"] == "application/vnd.github.diff"
    assert seen[0].url.path == "/repos/acme/app/commits/abc"


def test_commit_diff_4xx_raises() -> None:
    reader, _ = make_reader(lambda r: httpx.Response(404))
    with pytest.raises(CollectError):
        reader.commit_diff(REPO, "abc", max_bytes=10)


def test_failed_jobs_filters_and_paginates() -> None:
    page2 = (
        "https://api.github.com/repos/acme/app/actions/runs/7/attempts/1/jobs?per_page=100&page=2"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("page") == "2":
            return httpx.Response(
                200, json={"jobs": [{"id": 3, "name": "lint", "conclusion": "failure"}]}
            )
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {"id": 1, "name": "test", "conclusion": "failure"},
                    {"id": 2, "name": "build", "conclusion": "success"},
                ]
            },
            headers={"Link": f'<{page2}>; rel="next"'},
        )

    reader, seen = make_reader(handler)
    jobs = reader.failed_jobs(REPO, 7, 1)
    assert [(j.id, j.name) for j in jobs] == [(1, "test"), (3, "lint")]
    assert len(seen) == 2


def test_tree_paths_only_blobs(caplog: pytest.LogCaptureFixture) -> None:
    tree = {
        "tree": [
            {"path": "src", "type": "tree"},
            {"path": "src/a.py", "type": "blob"},
            {"path": "vendor", "type": "commit"},
        ],
        "truncated": True,
    }
    reader, seen = make_reader(lambda r: httpx.Response(200, json=tree))
    with caplog.at_level("WARNING"):
        assert reader.tree_paths(REPO, "abc") == frozenset({"src/a.py"})
    assert len(seen) == 1
    assert seen[0].url.params["recursive"] == "1"
    assert "truncad" in caplog.text


def test_failed_runs_since_builds_created_filter() -> None:
    next_url = "https://api.github.com/repositories/1/actions/runs?page=2"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("page") == "2":
            return httpx.Response(200, json={"workflow_runs": [run_json(8, 2)]})
        return httpx.Response(
            200,
            json={"workflow_runs": [run_json(7, 1)]},
            headers={"Link": f'<{next_url}>; rel="next"'},
        )

    reader, seen = make_reader(handler)
    since = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
    runs = reader.failed_runs_since(REPO, since)
    assert [(r.run_id, r.run_attempt) for r in runs] == [(7, 1), (8, 2)]
    first = seen[0]
    assert first.url.path == "/repos/acme/app/actions/runs"
    assert first.url.params["created"] == ">=2026-12-12T10:00:00Z"
    assert first.url.params["status"] == "failure"


def test_errors_never_contain_token() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"falha {request.headers['authorization']}", request=request)

    calls: list[Callable[[GitHubReader], object]] = [
        lambda r: r.attempt(REPO, 7, 1),
        lambda r: r.failed_jobs(REPO, 7, 1),
        lambda r: r.job_log(REPO, 1),
        lambda r: r.commit_diff(REPO, "abc", max_bytes=10),
        lambda r: r.tree_paths(REPO, "abc"),
        lambda r: r.failed_runs_since(REPO, datetime(2026, 1, 1, tzinfo=UTC)),
    ]
    for handler in (boom, lambda r: httpx.Response(500), lambda r: httpx.Response(404)):
        reader, _ = make_reader(handler)
        for call in calls:
            try:
                call(reader)
            except CollectError as error:
                assert TOKEN not in str(error)
