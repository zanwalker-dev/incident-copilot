"""Testes da coleta de uma falha com GitHubReader sobre MockTransport (sem rede)."""

from collections.abc import Callable

import httpx
import pytest

from incident_copilot.online.collect import NotAFailure, collect_failure
from incident_copilot.online.github import CollectError, GitHubReader

REPO = "acme/app"

Handler = Callable[[httpx.Request], httpx.Response]


def run_json(conclusion: str = "failure") -> dict[str, object]:
    return {
        "id": 7,
        "run_attempt": 1,
        "head_sha": "abc123",
        "conclusion": conclusion,
        "created_at": "2026-12-12T10:00:00Z",
    }


def make_handler(
    *, conclusion: str = "failure", jobs: list[dict[str, object]] | None = None, diff: bool = True
) -> Handler:
    job_list = [{"id": 11, "name": "ci", "conclusion": "failure"}] if jobs is None else jobs

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "pipelines.example":
            return httpx.Response(200, content=b"erro em fulano@example.com\nfalhou")
        if path.endswith("/attempts/1"):
            return httpx.Response(200, json=run_json(conclusion))
        if path.endswith("/attempts/1/jobs"):
            return httpx.Response(200, json={"jobs": job_list})
        if path.endswith("/logs"):
            return httpx.Response(302, headers={"Location": "https://pipelines.example/log.txt"})
        if path == "/repos/acme/app/commits/abc123":
            if diff:
                return httpx.Response(200, content=b"diff --git a/x b/x\n+linha")
            return httpx.Response(422)
        if path.startswith("/repos/acme/app/git/trees/"):
            return httpx.Response(
                200,
                json={
                    "tree": [{"path": "src/x.py", "type": "blob"}, {"path": "src", "type": "tree"}]
                },
            )
        return httpx.Response(404)

    return handler


def reader_for(handler: Handler) -> GitHubReader:
    return GitHubReader("ghs_token", transport=httpx.MockTransport(handler))


def test_collect_failure_log_and_diff() -> None:
    with reader_for(make_handler()) as reader:
        result = collect_failure(reader, REPO, 7, 1, max_diff_bytes=10_000)
    assert result.condition == "log_and_diff"
    assert result.diff == "diff --git a/x b/x\n+linha"
    assert "Failed job: ci" in result.log
    assert "fulano@example.com" not in result.log
    assert result.log_truncated is False
    assert result.paths == frozenset({"src/x.py"})
    assert result.attempt.head_sha == "abc123"


def test_collect_failure_without_diff_is_log_only() -> None:
    with reader_for(make_handler(diff=False)) as reader:
        result = collect_failure(reader, REPO, 7, 1, max_diff_bytes=10_000)
    assert result.condition == "log_only"
    assert result.diff is None


def test_collect_failure_not_a_failure() -> None:
    with reader_for(make_handler(conclusion="success")) as reader, pytest.raises(NotAFailure):
        collect_failure(reader, REPO, 7, 1, max_diff_bytes=10_000)


def test_collect_failure_no_failed_jobs_raises() -> None:
    with reader_for(make_handler(jobs=[])) as reader, pytest.raises(CollectError):
        collect_failure(reader, REPO, 7, 1, max_diff_bytes=10_000)
