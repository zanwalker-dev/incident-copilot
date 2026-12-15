"""Testes do cliente de escrita restrito (httpx.MockTransport, sem rede)."""

import json
from collections.abc import Callable

import httpx
import pytest

from incident_copilot.online.github import (
    CollectError,
    CreatedComment,
    ForbiddenRequest,
    GitHubCommentWriter,
)

SHA = "abcdef0123456789abcdef0123456789abcdef01"
TOKEN = "ghs_writetoken_secret"
Handler = Callable[[httpx.Request], httpx.Response]


def make_writer(handler: Handler) -> tuple[GitHubCommentWriter, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return GitHubCommentWriter(TOKEN, transport=httpx.MockTransport(recording)), seen


def test_writer_posts_commit_comment() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = {"id": 99, "html_url": "https://github.com/o/r#c99", "user": {"login": "bot"}}
        return httpx.Response(201, json=body)

    writer, seen = make_writer(handler)
    created = writer.create_commit_comment("o/r", SHA, "oi")
    assert created == CreatedComment(99, "https://github.com/o/r#c99", "bot")
    assert seen[0].method == "POST"
    assert seen[0].url.path == f"/repos/o/r/commits/{SHA}/comments"
    assert json.loads(seen[0].content) == {"body": "oi"}
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"


def test_writer_refuses_any_other_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("o transporte nunca deve ser chamado")

    writer, seen = make_writer(handler)
    client = writer._GitHubCommentWriter__client  # type: ignore[attr-defined]
    path = f"/repos/o/r/commits/{SHA}/comments"
    forbidden = [
        ("GET", path),
        ("POST", "/repos/o/r/issues/1/comments"),
        ("PUT", "/repos/o/r/contents/x"),
        ("PATCH", "/repos/o/r/git/refs/heads/main"),
        ("POST", "/repos/o/r/commits/abc123/comments"),
        ("POST", f"https://evil.example{path}"),
        ("POST", f"http://api.github.com{path}"),
        ("POST", f"{path}/extra"),
        ("POST", f"https://api.github.com:8443{path}"),
        ("POST", f"/repos/o/%2e%2e/commits/{SHA}/comments"),
        ("POST", f"/repos/%6F/r/commits/{SHA}/comments"),
        ("POST", f"/repos/%C3%B3/r/commits/{SHA}/comments"),
        ("POST", f"/repos/o%2Fr/x/commits/{SHA}/comments"),
        ("POST", f"/repos/o/r/commits/{SHA.upper()}/comments"),
        ("POST", f"{path}?a=1"),
    ]
    for method, url in forbidden:
        with pytest.raises(ForbiddenRequest):
            client.request(method, url, json={"body": "x"})
    with pytest.raises(ForbiddenRequest):
        client.send(client.build_request("GET", path))
    with pytest.raises(ForbiddenRequest):
        client.send(client.build_request("PUT", "/repos/o/r/contents/x"))
    with pytest.raises(ForbiddenRequest), client.stream("GET", path):
        pass
    assert seen == []
    with pytest.raises(ForbiddenRequest):
        writer.create_commit_comment("o/r", "abc123", "x")
    with pytest.raises(ForbiddenRequest):
        writer.create_commit_comment("o/%2e%2e", SHA, "x")
    with pytest.raises(ForbiddenRequest):
        writer.create_commit_comment("o/r/../x", SHA, "x")
    assert seen == []


def test_writer_has_single_public_method() -> None:
    public = {name for name in dir(GitHubCommentWriter) if not name.startswith("_")}
    assert public == {"create_commit_comment", "close"}


def test_writer_errors_never_contain_token() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"falhou com {TOKEN}")

    for handler in (
        boom,
        lambda r: httpx.Response(403, text=TOKEN),
        lambda r: httpx.Response(201, text=TOKEN),
    ):
        writer, _ = make_writer(handler)
        with pytest.raises(CollectError) as info:
            writer.create_commit_comment("o/r", SHA, "x")
        assert TOKEN not in str(info.value)


def test_writer_does_not_follow_redirects() -> None:
    writer, seen = make_writer(lambda r: httpx.Response(301, headers={"Location": "https://x/y"}))
    with pytest.raises(CollectError, match="301"):
        writer.create_commit_comment("o/r", SHA, "x")
    assert len(seen) == 1


def test_writer_accepts_explicit_default_port() -> None:
    writer, seen = make_writer(lambda r: httpx.Response(201, json={"id": 1, "html_url": "u"}))
    client = writer._GitHubCommentWriter__client  # type: ignore[attr-defined]
    client.post(f"https://api.github.com:443/repos/o/r/commits/{SHA}/comments", json={})
    assert len(seen) == 1
