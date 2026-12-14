"""Testes do receptor do webhook: assinatura, filtro, enfileiramento e recuperação."""

import hashlib
import hmac
import inspect
import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from incident_copilot.online import webhook
from incident_copilot.online.github import CollectError, RunAttempt
from incident_copilot.online.queue import InMemoryJobQueue
from incident_copilot.online.settings import OnlineSettings, QueueSettings
from incident_copilot.online.webhook import create_app, parse_event, recover, verify_signature

SECRET = "s3cr3t-do-webhook"
REPO = "o/r"
NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def sign(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def payload(
    *, action: str = "completed", conclusion: str | None = "failure", repo: str = REPO
) -> dict[str, Any]:
    return {
        "action": action,
        "workflow_run": {
            "id": 10,
            "run_attempt": 2,
            "head_sha": "a" * 40,
            "conclusion": conclusion,
        },
        "repository": {"full_name": repo},
    }


class Env:
    def __init__(self) -> None:
        self.queue = InMemoryJobQueue(QueueSettings(), lambda: NOW)
        self.settings = OnlineSettings(allowed_repos=[REPO])
        self.client = TestClient(
            create_app(queue=self.queue, secret=SECRET, settings=self.settings)
        )

    def post(
        self,
        body: bytes,
        *,
        event: str = "workflow_run",
        signature: str | None | bool = True,
        delivery: str | None = "d-1",
    ) -> Any:
        headers = {"X-GitHub-Event": event}
        if signature is True:
            headers["X-Hub-Signature-256"] = sign(body)
        elif isinstance(signature, str):
            headers["X-Hub-Signature-256"] = signature
        if delivery:
            headers["X-GitHub-Delivery"] = delivery
        return self.client.post("/webhook", content=body, headers=headers)

    def post_json(self, data: Any, **kwargs: Any) -> Any:
        return self.post(json.dumps(data).encode(), **kwargs)

    def pending(self) -> int:
        return len(self.queue._store.records)  # noqa: SLF001


@pytest.fixture
def env() -> Env:
    return Env()


def test_bad_or_missing_signature_401(env: Env) -> None:
    assert env.post_json(payload(), signature=False).status_code == 401
    assert env.post_json(payload(), signature="sha256=" + "0" * 64).status_code == 401
    assert env.pending() == 0


def test_missing_signature_401_and_invalid_signature_401(env: Env) -> None:
    body = json.dumps(payload()).encode()
    assert env.post(body, signature=None).status_code == 401
    assert env.post(body, signature="sha256=" + "ab" * 32).status_code == 401
    assert env.post(body, signature=sign(body)[len("sha256=") :]).status_code == 401  # sem prefixo
    assert env.post(body, signature="sha1=" + sign(body)[7:]).status_code == 401
    assert env.post(body, signature=sign(body, "outro-segredo")).status_code == 401
    assert env.pending() == 0


def test_signature_checked_before_body_is_parsed(env: Env) -> None:
    assert env.post(b"nao e json", signature=None).status_code == 401


def test_ping_200(env: Env) -> None:
    assert env.post_json({"zen": "x"}, event="ping").status_code == 200
    assert env.pending() == 0


def test_malformed_body_with_valid_signature_400_and_nothing_enqueued(env: Env) -> None:
    assert env.post(b"nao e json").status_code == 400
    assert env.post(b"[1, 2]").status_code == 400
    assert env.post_json({"action": "completed"}).status_code == 400  # faltam campos
    bad = payload()
    bad["workflow_run"]["id"] = "dez"
    assert env.post_json(bad).status_code == 400
    assert env.pending() == 0


def test_ignored_events_204(env: Env) -> None:
    assert env.post_json({"ref": "x"}, event="push").status_code == 204
    assert env.post_json(payload(action="requested", conclusion=None)).status_code == 204
    assert env.post_json(payload(conclusion="success")).status_code == 204
    assert env.post_json(payload(conclusion="cancelled")).status_code == 204
    assert env.pending() == 0


def test_repo_outside_allowlist_204_nothing_enqueued(env: Env) -> None:
    assert env.post_json(payload(repo="x/y")).status_code == 204
    assert env.pending() == 0


def test_failure_enqueues_once(env: Env) -> None:
    first = env.post_json(payload())
    second = env.post_json(payload(), delivery="d-2")
    assert (first.status_code, first.json()) == (202, {"enqueued": True})
    assert (second.status_code, second.json()) == (202, {"enqueued": False})
    job = env.queue.get(1)
    assert job is not None
    assert (job.repo, job.run_id, job.run_attempt, job.head_sha) == (REPO, 10, 2, "a" * 40)
    assert (job.source, job.delivery_id) == ("webhook", "d-1")
    assert env.pending() == 1


def test_healthz(env: Env) -> None:
    response = env.client.get("/healthz")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_webhook_endpoint_is_sync(env: Env) -> None:
    routes = {r.path: r for r in env.client.app.routes if hasattr(r, "endpoint")}  # type: ignore[attr-defined]
    assert not inspect.iscoroutinefunction(routes["/webhook"].endpoint)


def test_signature_uses_constant_time_compare(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Any, Any]] = []
    real = hmac.compare_digest

    def spy(a: Any, b: Any) -> bool:
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr("incident_copilot.online.webhook.hmac.compare_digest", spy)
    body = json.dumps(payload()).encode()
    assert env.post(body).status_code == 202
    assert len(calls) == 1
    assert env.post(body, signature="sha256=" + "0" * 64).status_code == 401
    assert len(calls) == 2
    env.post(body, signature=None)
    assert len(calls) == 2  # sem cabeçalho não há o que comparar


def test_verify_signature_unit() -> None:
    body = b"{}"
    assert verify_signature(SECRET, body, sign(body))
    assert not verify_signature(SECRET, body, None)
    assert not verify_signature(SECRET, body, "")
    assert not verify_signature(SECRET, body, "sha256=")
    assert not verify_signature("", body, sign(body, ""))  # segredo vazio nunca valida


def test_parse_event_unit() -> None:
    job = parse_event("workflow_run", payload(), [REPO])
    assert job is not None and job.source == "webhook" and job.run_attempt == 2
    assert parse_event("workflow_run", payload(), ["x/y"]) is None
    with pytest.raises(ValueError):
        parse_event("workflow_run", {"action": "completed", "workflow_run": {}}, [REPO])


def test_receiver_does_nothing_but_enqueue(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("o receptor não pode chamar rede nem diagnóstico")

    monkeypatch.setattr(httpx.Client, "send", boom)
    monkeypatch.setattr(httpx.AsyncClient, "send", boom)
    from incident_copilot.diagnosis import graph

    monkeypatch.setattr(graph, "diagnose", boom)
    response = env.post_json(payload())
    assert response.status_code == 202
    assert env.pending() == 1


class FakeReader:
    def __init__(self, runs: list[RunAttempt] | None = None, error: bool = False) -> None:
        self.runs = runs or []
        self.error = error
        self.since: list[datetime] = []

    def failed_runs_since(self, repo: str, since: datetime) -> list[RunAttempt]:
        self.since.append(since)
        if self.error:
            raise CollectError("falhou")
        return self.runs


def run(run_id: int) -> RunAttempt:
    return RunAttempt(
        repo=REPO,
        run_id=run_id,
        run_attempt=1,
        head_sha="b" * 40,
        conclusion="failure",
        created_at=NOW,
    )


def test_recover_enqueues_recent_failures_and_survives_errors() -> None:
    queue = InMemoryJobQueue(QueueSettings(), lambda: NOW)
    settings = OnlineSettings(allowed_repos=[REPO, "o/r2"], recovery_window_hours=48)
    reader = FakeReader([run(1), run(2)])
    assert recover(reader, queue, OnlineSettings(allowed_repos=[REPO]), now=NOW) == 2
    job = queue.get(1)
    assert job is not None and job.source == "recovery" and job.delivery_id is None
    assert reader.since[0] == datetime(2025, 12, 30, 12, 0, tzinfo=UTC)
    assert recover(reader, queue, OnlineSettings(allowed_repos=[REPO]), now=NOW) == 0  # já na fila
    failing = FakeReader(error=True)
    assert recover(failing, queue, settings, now=NOW) == 0
    assert len(failing.since) == 2  # um erro não interrompe os demais repositórios


def test_oversized_content_length_413_before_hmac(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(webhook, "MAX_WEBHOOK_BYTES", 100)
    body = b"x" * 101
    response = env.post(body)
    assert response.status_code == 413
    assert env.pending() == 0


def test_oversized_stream_without_content_length_413(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(webhook, "MAX_WEBHOOK_BYTES", 100)

    def chunks() -> Any:
        yield b"x" * 60
        yield b"x" * 60

    headers = {"X-GitHub-Event": "workflow_run", "X-Hub-Signature-256": sign(b"x" * 120)}
    # generator => Transfer-Encoding: chunked, sem Content-Length
    response = env.client.post("/webhook", content=chunks(), headers=headers)
    assert response.status_code == 413
    assert env.pending() == 0


def test_body_at_cap_is_accepted(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    body = json.dumps(payload()).encode()
    monkeypatch.setattr(webhook, "MAX_WEBHOOK_BYTES", len(body))
    assert env.post(body).status_code == 202


def test_deeply_nested_json_400(env: Env) -> None:
    assert env.post(b"[" * 100_000 + b"]" * 100_000).status_code == 400
    assert env.post(b'{"a":' * 100_000 + b"1" + b"}" * 100_000).status_code == 400
    assert env.pending() == 0


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", True),
        ("id", "11"),
        ("id", 10.0),
        ("id", 0),
        ("id", -5),
        ("id", 2**63),
        ("run_attempt", True),
        ("run_attempt", 0),
        ("run_attempt", 1.0),
        ("head_sha", "../../x"),
        ("head_sha", None),
        ("head_sha", "A" * 40),
        ("head_sha", "a" * 39),
        ("head_sha", "a" * 40 + "\n"),
    ],
)
def test_strict_run_fields_400(env: Env, field: str, value: Any) -> None:
    data = payload()
    data["workflow_run"][field] = value
    assert env.post_json(data).status_code == 400
    assert env.pending() == 0


def test_recover_skips_invalid_runs_with_warning(caplog: pytest.LogCaptureFixture) -> None:
    queue = InMemoryJobQueue(QueueSettings(), lambda: NOW)
    bad = run(2).model_copy(update={"head_sha": "../x"})
    bad_id = run(0)
    reader = FakeReader([run(1), bad, bad_id])
    with caplog.at_level("WARNING"):
        assert recover(reader, queue, OnlineSettings(allowed_repos=[REPO]), now=NOW) == 1
    assert "../x" not in caplog.text
    assert any(r.levelname == "WARNING" for r in caplog.records)
