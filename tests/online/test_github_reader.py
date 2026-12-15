"""Testes do GitHubReader com httpx.MockTransport (sem rede)."""

import logging
from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import httpx
import pytest

from incident_copilot import cli
from incident_copilot.online import github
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
    handlers: list[Handler] = [boom, lambda r: httpx.Response(404), lambda r: httpx.Response(500)]
    for handler in handlers:
        for index, call in enumerate(calls):
            if index == 3 and handler is handlers[2]:
                continue  # diff com 5xx devolve None por contrato
            reader, _ = make_reader(handler)
            with pytest.raises(CollectError) as info:
                call(reader)
            assert TOKEN not in str(info.value)


def streaming(chunks: list[bytes], pulled: list[int]) -> Handler:
    def generate() -> Iterator[bytes]:
        for chunk in chunks:
            pulled.append(len(chunk))
            yield chunk

    return lambda r: httpx.Response(200, content=generate())


def test_commit_diff_stops_streaming_when_over_limit() -> None:
    pulled: list[int] = []
    reader, _ = make_reader(streaming([b"x" * 6] * 50, pulled))
    assert reader.commit_diff(REPO, "abc", max_bytes=10) is None
    assert len(pulled) <= 3


def test_commit_diff_content_length_over_limit_is_none() -> None:
    reader, _ = make_reader(
        lambda r: httpx.Response(200, content=b"x" * 5, headers={"Content-Length": "999"})
    )
    assert reader.commit_diff(REPO, "abc", max_bytes=10) is None


def test_commit_diff_timeout_while_streaming_is_none() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        def generate() -> Iterator[bytes]:
            yield b"abc"
            raise httpx.ReadTimeout("lento", request=request)

        return httpx.Response(200, content=generate())

    reader, _ = make_reader(handler)
    assert reader.commit_diff(REPO, "abc", max_bytes=100) is None


@pytest.mark.parametrize("status", [406, 422])
def test_commit_diff_oversized_statuses_are_none(status: int) -> None:
    reader, _ = make_reader(lambda r: httpx.Response(status))
    assert reader.commit_diff(REPO, "abc", max_bytes=10) is None


def test_job_log_over_cap_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(github, "MAX_JOB_LOG_BYTES", 10)
    pulled: list[int] = []
    stream = streaming([b"x" * 6] * 50, pulled)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(302, headers={"Location": "https://pipelines.example/log.txt"})
        return stream(request)

    reader, _ = make_reader(handler)
    with pytest.raises(CollectError, match="grande demais"):
        reader.job_log(REPO, 1)
    assert len(pulled) <= 3


def test_job_log_malformed_location_raises_collect_error() -> None:
    reader, _ = make_reader(lambda r: httpx.Response(302, headers={"Location": "http://[bad"}))
    with pytest.raises(CollectError):
        reader.job_log(REPO, 1)


def test_pagination_stops_at_page_cap() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"jobs": []},
            headers={"Link": '<https://api.github.com/loop?page=2>; rel="next"'},
        )

    reader, seen = make_reader(handler)
    with pytest.raises(CollectError, match="limite"):
        reader.failed_jobs(REPO, 7, 1)
    assert len(seen) == 100


def test_pagination_rejects_foreign_host() -> None:
    reader, seen = make_reader(
        lambda r: httpx.Response(
            200, json={"jobs": []}, headers={"Link": '<https://evil.example/x>; rel="next"'}
        )
    )
    with pytest.raises(CollectError, match="outro destino"):
        reader.failed_jobs(REPO, 7, 1)
    assert len(seen) == 1


def test_context_manager_closes_client() -> None:
    reader, _ = make_reader(lambda r: httpx.Response(200, json=run_json()))
    with reader as opened:
        opened.attempt(REPO, 7, 1)
    with pytest.raises(RuntimeError):
        reader.attempt(REPO, 7, 1)


@pytest.fixture
def restore_logging() -> Iterator[None]:
    """Devolve os níveis dos loggers ao fim do teste, para não vazar estado."""
    names = ("", "httpx", "httpcore")
    saved = {name: logging.getLogger(name).level for name in names}
    yield
    for name, level in saved.items():
        logging.getLogger(name).setLevel(level)


def test_job_log_signed_url_never_reaches_logs(
    caplog: pytest.LogCaptureFixture, restore_logging: None
) -> None:
    signed = "https://blob.example/job-logs.txt?rsct=text%2Fplain&sig=SEGREDOASSINATURA"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(302, headers={"Location": signed})
        return httpx.Response(200, content=b"linha 1")

    cli.configure_logging()
    caplog.set_level(logging.INFO)  # o root em INFO, como no processo real
    reader, _ = make_reader(handler)
    assert reader.job_log(REPO, 99) == "linha 1"
    assert "SEGREDOASSINATURA" not in caplog.text
    assert "sig=" not in caplog.text
    assert "blob.example" not in caplog.text


def _next_link(url: str) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"jobs": []}, headers={"Link": f'<{url}>; rel="next"'})

    return handler


@pytest.mark.parametrize(
    "url",
    [
        "http://api.github.com/repos/acme/app/actions/runs/7/attempts/1/jobs?page=2",
        "https://api.github.com:8443/repos/acme/app/actions/runs/7/attempts/1/jobs?page=2",
    ],
)
def test_pagination_rejects_other_scheme_or_port(url: str) -> None:
    # O token de leitura nunca vai sem TLS nem para outra porta.
    reader, seen = make_reader(_next_link(url))
    with pytest.raises(CollectError, match="outro destino"):
        reader.failed_jobs(REPO, 7, 1)
    assert len(seen) == 1


def test_pagination_accepts_explicit_default_port() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("page") == "2":
            return httpx.Response(200, json={"jobs": [{"id": 2, "name": "b", "conclusion": "x"}]})
        url = "https://api.github.com:443/repos/acme/app/actions/runs/7/attempts/1/jobs?page=2"
        return _next_link(url)(request)

    reader, seen = make_reader(handler)
    assert reader.failed_jobs(REPO, 7, 1) == []
    assert len(seen) == 2


@pytest.mark.parametrize(
    "url", ["https://api.github.com:segredo/x", "https://xn--/segredo", "http://[::segredo"]
)
def test_pagination_invalid_next_url_is_collect_error_without_echo(url: str) -> None:
    # httpx.URL levanta InvalidURL (porta) ou IDNAError (ValueError) para estas URLs.
    reader, seen = make_reader(_next_link(url))
    with pytest.raises(CollectError) as info:
        reader.failed_jobs(REPO, 7, 1)
    assert "segredo" not in str(info.value)
    assert len(seen) == 1


def test_recover_survives_invalid_next_url_and_goes_on() -> None:
    from incident_copilot.online.queue import InMemoryJobQueue
    from incident_copilot.online.settings import OnlineSettings, QueueSettings
    from incident_copilot.online.webhook import recover

    now = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/repos/acme/broken/"):
            return httpx.Response(
                200,
                json={"workflow_runs": []},
                headers={"Link": '<https://api.github.com:quebrado/x>; rel="next"'},
            )
        run = {**run_json(), "head_sha": "c" * 40}
        return httpx.Response(200, json={"workflow_runs": [run]})

    reader, _ = make_reader(handler)
    queue = InMemoryJobQueue(QueueSettings(), lambda: now)
    settings = OnlineSettings(allowed_repos=["acme/broken", REPO])
    assert recover(reader, queue, settings, now=now) == 1


def test_authenticated_login_uses_read_token() -> None:
    reader, seen = make_reader(lambda r: httpx.Response(200, json={"login": "incident-bot"}))
    assert reader.authenticated_login() == "incident-bot"
    assert seen[0].method == "GET" and seen[0].url.path == "/user"
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, text=TOKEN),
        httpx.Response(200, json={"sem": "login"}),
        httpx.Response(200, json={"login": ""}),
        httpx.Response(200, json=["x"]),
    ],
)
def test_authenticated_login_errors_are_collect_errors(response: httpx.Response) -> None:
    reader, _ = make_reader(lambda r: response)
    with pytest.raises(CollectError) as info:
        reader.authenticated_login()
    assert TOKEN not in str(info.value)
