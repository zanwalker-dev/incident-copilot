"""Testes da publicação única no commit com cliente de escrita restrito (sem rede)."""

import json
import logging
from collections.abc import Callable

import httpx
import pytest
from store_support import make_record

from incident_copilot.online.comment import marker, render_comment
from incident_copilot.online.github import (
    CollectError,
    CommitComment,
    GitHubCommentWriter,
    GitHubReader,
)
from incident_copilot.online.publish import publish_once
from incident_copilot.online.store import DiagnosisRecord

SHA = "abcdef0123456789abcdef0123456789abcdef01"
READ_TOKEN = "ghs_readtoken_secret"
WRITE_TOKEN = "ghs_writetoken_secret"
REPO = "o/r"
BOT = "incident-bot"  # conta dona dos dois tokens
Handler = Callable[[httpx.Request], httpx.Response]


def make_clients(
    handler: Handler,
) -> tuple[GitHubReader, GitHubCommentWriter, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    transport = httpx.MockTransport(recording)
    return (
        GitHubReader(READ_TOKEN, transport=transport),
        GitHubCommentWriter(WRITE_TOKEN, transport=transport),
        seen,
    )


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


COMMENTS = f"/repos/o/r/commits/{SHA}/comments"


def created(request: httpx.Request, login: str = BOT) -> httpx.Response:
    return httpx.Response(
        201, json={"id": 99, "html_url": "https://github.com/o/r#c99", "user": {"login": login}}
    )


def comment(comment_id: int, url: str, body: str | None, login: str | None = BOT) -> object:
    return {"id": comment_id, "html_url": url, "body": body, "user": {"login": login}}


def publish(
    rec: DiagnosisRecord, reader: GitHubReader, writer: GitHubCommentWriter, repo: FakeRepo
) -> str:
    return publish_once(
        rec,
        paths=frozenset(),
        reader=reader,
        writer=writer,
        repo_store=repo,  # type: ignore[arg-type]
        author=BOT,
    )


def test_publishes_once_and_records() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return created(request)

    reader, writer, seen = make_clients(handler)
    repo = FakeRepo()
    rec = record()
    assert publish(rec, reader, writer, repo) == "published"
    post = seen[-1]
    assert post.method == "POST"
    assert post.url.path == COMMENTS
    assert json.loads(post.content)["body"] == render_comment(rec, paths=frozenset())
    assert repo.calls == [(5, 99, "https://github.com/o/r#c99")]


def test_publish_dedupes_by_last_line_marker_with_read_token() -> None:
    rec = record()
    existing = comment(41, "https://x/41", f"texto\n\n{marker(123, 1)}\n")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.path == COMMENTS
        return httpx.Response(200, json=[comment(1, "u", "oi"), existing])

    reader, writer, seen = make_clients(handler)
    repo = FakeRepo()
    assert publish(rec, reader, writer, repo) == "already"
    assert [r.method for r in seen] == ["GET"]
    assert seen[0].headers["authorization"] == f"Bearer {READ_TOKEN}"
    assert repo.calls == [(5, 41, "https://x/41")]


def test_publish_posts_with_write_token_only() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return created(request)

    reader, writer, seen = make_clients(handler)
    publish(record(), reader, writer, FakeRepo())
    assert [r.method for r in seen] == ["GET", "POST"]
    for request in seen:
        expected = WRITE_TOKEN if request.method == "POST" else READ_TOKEN
        assert request.headers["authorization"] == f"Bearer {expected}"


def test_marker_not_on_last_line_is_ignored() -> None:
    forged = comment(3, "u", f"```\n{marker(123, 1)}\n```\nresto")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[forged])
        return created(request)

    reader, writer, _ = make_clients(handler)
    assert publish(record(), reader, writer, FakeRepo()) == "published"


def test_null_comment_body_is_ignored() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[comment(3, "u", None)])
        return created(request)

    reader, writer, _ = make_clients(handler)
    assert publish(record(), reader, writer, FakeRepo()) == "published"


def test_list_commit_comments_paginates() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("page") == "2":
            return httpx.Response(200, json=[comment(8, "u8", "b", login="outra")])
        return httpx.Response(
            200,
            json=[{"id": 7, "html_url": "u7", "body": None, "user": None}],
            headers={"Link": f'<https://api.github.com{COMMENTS}?page=2>; rel="next"'},
        )

    reader, _, _ = make_clients(handler)
    assert reader.list_commit_comments(REPO, SHA) == [
        CommitComment(7, "u7", "", None),
        CommitComment(8, "u8", "b", "outra"),
    ]


def test_already_recorded_skips_api() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("nenhuma requisição esperada")

    reader, writer, seen = make_clients(handler)
    repo = FakeRepo()
    assert publish(record(comment_id=1), reader, writer, repo) == "already"
    assert seen == [] and repo.calls == []


def test_skipped_for_final_failures() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("nenhuma requisição esperada")

    reader, writer, seen = make_clients(handler)
    repo = FakeRepo()
    rec = record(status="llm_error", diagnosis=None)
    assert publish(rec, reader, writer, repo) == "skipped"
    assert seen == [] and repo.calls == []


def test_errors_never_contain_tokens() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"falhou com {READ_TOKEN} {WRITE_TOKEN}")

    def post_fails(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return httpx.Response(403, text=WRITE_TOKEN)

    for handler in (boom, lambda r: httpx.Response(500, text=READ_TOKEN), post_fails):
        reader, writer, _ = make_clients(handler)
        with pytest.raises(CollectError) as info:
            publish(record(), reader, writer, FakeRepo())
        assert READ_TOKEN not in str(info.value) and WRITE_TOKEN not in str(info.value)


@pytest.mark.parametrize("login", ["outra-conta", None])
def test_marker_from_other_author_is_ignored(login: str | None) -> None:
    # Em repositório público qualquer conta comenta no commit: o marcador dela não vale.
    forged = comment(3, "https://x/3", f"diagnóstico falso\n{marker(123, 1)}", login=login)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[forged])
        return created(request)

    reader, writer, seen = make_clients(handler)
    repo = FakeRepo()
    assert publish(record(), reader, writer, repo) == "published"
    assert [r.method for r in seen] == ["GET", "POST"]
    assert repo.calls == [(5, 99, "https://github.com/o/r#c99")]


def test_post_by_other_account_warns_but_records(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return created(request, login="conta-do-token-de-escrita")

    reader, writer, _ = make_clients(handler)
    repo = FakeRepo()
    with caplog.at_level(logging.WARNING, logger="incident_copilot.online.publish"):
        assert publish(record(), reader, writer, repo) == "published"
    assert repo.calls == [(5, 99, "https://github.com/o/r#c99")]
    warning = " ".join(r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)
    assert "conta-do-token-de-escrita" in warning and BOT in warning
    assert "mesma conta" in warning
    assert READ_TOKEN not in warning and WRITE_TOKEN not in warning
