"""Testes da publicação única na issue do sandbox (httpx.MockTransport, sem rede)."""

import json
from collections.abc import Callable

import httpx
import pytest
from store_support import make_record

from incident_copilot.online.comment import marker, render_comment
from incident_copilot.online.github import CollectError, GitHubCommenter, IssueNotUsable
from incident_copilot.online.publish import publish_once
from incident_copilot.online.store import DiagnosisRecord

SHA = "abcdef0123456789abcdef0123456789abcdef01"
TOKEN = "ghs_commenttoken_secret"
REPO = "o/r"
Handler = Callable[[httpx.Request], httpx.Response]


def make_commenter(handler: Handler) -> tuple[GitHubCommenter, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return GitHubCommenter(TOKEN, transport=httpx.MockTransport(recording)), seen


class FakeRepo:
    def __init__(self) -> None:
        self.calls: list[tuple[int, int, str]] = []

    def mark_published(self, diagnosis_id: int, comment_id: int, comment_url: str) -> None:
        self.calls.append((diagnosis_id, comment_id, comment_url))


def record(**kwargs: object) -> DiagnosisRecord:
    base = make_record().model_copy(
        update={"id": 5, "head_sha": SHA, "run_id": 123, "run_attempt": 1, "status": "ok"}
    )
    return base.model_copy(update=kwargs)


def created(request: httpx.Request) -> httpx.Response:
    return httpx.Response(201, json={"id": 99, "html_url": "https://github.com/o/r/issues/7#c99"})


def publish(rec: DiagnosisRecord, commenter: GitHubCommenter, repo: FakeRepo) -> str:
    return publish_once(
        rec,
        paths=frozenset(),
        commenter=commenter,
        repo_store=repo,  # type: ignore[arg-type]
        issue_number=7,
    )


def test_publishes_once_and_records() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return created(request)

    commenter, seen = make_commenter(handler)
    repo = FakeRepo()
    rec = record()
    assert publish(rec, commenter, repo) == "published"
    post = seen[-1]
    assert post.method == "POST"
    assert post.url.path == "/repos/o/r/issues/7/comments"
    body = json.loads(post.content)["body"]
    assert body == render_comment(rec, paths=frozenset())
    assert repo.calls == [(5, 99, "https://github.com/o/r/issues/7#c99")]


def test_existing_marker_is_reused_not_reposted() -> None:
    rec = record()
    existing = {"id": 41, "html_url": "https://x/41", "body": f"texto\n\n{marker(123, 1)}\n"}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        return httpx.Response(200, json=[{"id": 1, "html_url": "u", "body": "oi"}, existing])

    commenter, seen = make_commenter(handler)
    repo = FakeRepo()
    assert publish(rec, commenter, repo) == "already"
    assert all(r.method == "GET" for r in seen)
    assert repo.calls == [(5, 41, "https://x/41")]


def test_marker_not_on_last_line_is_ignored() -> None:
    rec = record()
    forged = {"id": 3, "html_url": "u", "body": f"```\n{marker(123, 1)}\n```\nresto"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[forged])
        return created(request)

    commenter, _ = make_commenter(handler)
    assert publish(rec, commenter, FakeRepo()) == "published"


def test_find_marker_is_exact_and_paginates() -> None:
    line = marker(123, 1)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("page") == "2":
            return httpx.Response(200, json=[{"id": 8, "html_url": "u8", "body": f"a\n{line}"}])
        return httpx.Response(
            200,
            json=[{"id": 7, "html_url": "u7", "body": f"a\n{line} extra"}],
            headers={
                "Link": '<https://api.github.com/repos/o/r/issues/7/comments?page=2>; rel="next"'
            },
        )

    commenter, _ = make_commenter(handler)
    assert commenter.find_marker(REPO, 7, line) == (8, "u8")
    assert commenter.find_marker(REPO, 7, "<!-- other -->") is None


def test_already_recorded_skips_api() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("nenhuma requisição esperada")

    commenter, seen = make_commenter(handler)
    repo = FakeRepo()
    assert publish(record(comment_id=1), commenter, repo) == "already"
    assert seen == [] and repo.calls == []


def test_skipped_for_final_failures() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("nenhuma requisição esperada")

    commenter, seen = make_commenter(handler)
    repo = FakeRepo()
    rec = record(status="llm_error", diagnosis=None)
    assert publish(rec, commenter, repo) == "skipped"
    assert seen == [] and repo.calls == []


def test_uses_comment_token_only() -> None:
    commenter, seen = make_commenter(lambda r: httpx.Response(200, json=[]))
    commenter.find_marker(REPO, 7, "m")
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"
    assert seen[0].headers["x-github-api-version"] == "2022-11-28"
    assert seen[0].headers["accept"] == "application/vnd.github+json"


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(404, json={}), "issue 7 não existe"),
        (httpx.Response(200, json={"state": "closed"}), "issue 7 está fechada"),
        (
            httpx.Response(200, json={"state": "open", "pull_request": {}}),
            "issue 7 é um pull request",
        ),
    ],
)
def test_check_issue_messages(response: httpx.Response, message: str) -> None:
    commenter, seen = make_commenter(lambda r: response)
    with pytest.raises(IssueNotUsable) as info:
        commenter.check_issue(REPO, 7)
    assert str(info.value) == message
    assert seen[0].url.path == "/repos/o/r/issues/7"


def test_check_issue_open_is_ok() -> None:
    commenter, _ = make_commenter(lambda r: httpx.Response(200, json={"state": "open"}))
    commenter.check_issue(REPO, 7)


def test_errors_never_contain_token() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"falhou com {TOKEN}")

    for handler in (boom, lambda r: httpx.Response(500, text=TOKEN)):
        commenter, _ = make_commenter(handler)
        with pytest.raises(CollectError) as info:
            publish(record(), commenter, FakeRepo())
        assert TOKEN not in str(info.value)

    def post_fails(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return httpx.Response(403, text=TOKEN)

    commenter, _ = make_commenter(post_fails)
    with pytest.raises(CollectError) as info:
        publish(record(), commenter, FakeRepo())
    assert TOKEN not in str(info.value)
    assert "403" in str(info.value)
