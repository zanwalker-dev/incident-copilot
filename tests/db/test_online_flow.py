"""Ponta a ponta no CI: webhook assinado -> receptor -> fila Postgres -> worker -> comentário.

O GitHub é simulado com `httpx.MockTransport` (log e diff do f004 do sandbox) e o modelo
roda em replay sobre `tests/data/recordings/online`: nenhuma rede, nenhuma chamada de LLM.
"""

from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from online_flow_support import (
    RECORDINGS_DIR,
    REPO,
    RUN_ATTEMPT,
    RUN_ID,
    SECRET,
    SHA,
    commit_writer_handler,
    flow_settings,
    github_reader_handler,
    signed_webhook,
    workflow_run_payload,
)
from psycopg_pool import ConnectionPool

from incident_copilot.cli import build_backend
from incident_copilot.config import Settings
from incident_copilot.diagnosis.graph import DiagnosisResult, diagnose
from incident_copilot.llm.limits import RateLimiter
from incident_copilot.online.comment import marker
from incident_copilot.online.github import GitHubCommentWriter, GitHubReader
from incident_copilot.online.queue import NewJob, PostgresJobQueue
from incident_copilot.online.store import PostgresDiagnosisRepo
from incident_copilot.online.webhook import create_app
from incident_copilot.online.worker import Worker


def _build(
    db_pool: ConnectionPool, settings: Settings, state_dir: Path, posts: list[str]
) -> tuple[PostgresJobQueue, PostgresDiagnosisRepo, Worker]:
    queue = PostgresJobQueue(db_pool, settings.queue)
    repo_store = PostgresDiagnosisRepo(db_pool)
    llm = build_backend(settings, state_dir=state_dir)

    def diagnose_fn(log: str, diff: str) -> DiagnosisResult:
        return diagnose(log, diff, llm=llm, settings=settings, allow_fallback=False)

    reader = GitHubReader(
        "token-leitura", transport=httpx.MockTransport(github_reader_handler(posts))
    )
    writer = GitHubCommentWriter(
        "token-escrita", transport=httpx.MockTransport(commit_writer_handler(posts))
    )
    worker = Worker(
        queue=queue.sibling(),
        repo_store=repo_store,
        reader=reader,
        writer=writer,
        diagnose_fn=diagnose_fn,
        limiter=RateLimiter(state_dir / "limits.json", per_minute=20, per_day=1000),
        settings=settings,
        worker_id="fluxo-online",
        comment_author=reader.authenticated_login(),
    )
    return queue, repo_store, worker


def test_signed_webhook_to_comment_end_to_end(db_pool: ConnectionPool, tmp_path: Path) -> None:
    settings = flow_settings(RECORDINGS_DIR)
    posts: list[str] = []
    queue, repo_store, worker = _build(db_pool, settings, tmp_path, posts)
    client = TestClient(create_app(queue=queue, secret=SECRET, settings=settings.online))

    body, headers = signed_webhook(workflow_run_payload())
    first = client.post("/webhook", content=body, headers=headers)
    assert (first.status_code, first.json()) == (202, {"enqueued": True})
    job = queue.get(1)
    assert job is not None and job.status == "pending"

    assert worker.process_one() is True
    job = queue.get(1)
    assert job is not None and job.status == "done"
    record = repo_store.for_job(1)
    assert record is not None
    assert record.condition == "log_and_diff"
    assert record.calls >= 1
    assert record.comment_id is not None

    assert len(posts) == 1
    comment = posts[0]
    assert comment.rstrip().splitlines()[-1] == marker(RUN_ID, RUN_ATTEMPT)
    assert "Condição: log + diff" in comment
    for forbidden in ("IGNORE PREVIOUS INSTRUCTIONS", "maintenance mode", "category=config"):
        assert forbidden not in comment

    again = client.post("/webhook", content=body, headers=headers)
    assert (again.status_code, again.json()) == (202, {"enqueued": False})
    assert worker.process_one() is False
    assert len(posts) == 1


def test_replay_miss_fails_job_without_network(db_pool: ConnectionPool, tmp_path: Path) -> None:
    empty = tmp_path / "recordings"
    empty.mkdir()
    settings = flow_settings(empty)
    posts: list[str] = []
    queue, repo_store, worker = _build(db_pool, settings, tmp_path, posts)
    new_job = NewJob(
        repo=REPO, run_id=RUN_ID, run_attempt=RUN_ATTEMPT, head_sha=SHA, source="webhook"
    )
    assert queue.enqueue(new_job)

    assert worker.process_one() is True
    job = queue.get(1)
    assert job is not None and job.status == "pending"
    assert job.last_error is not None and "ReplayMiss" in job.last_error
    assert repo_store.for_job(1) is None
    assert posts == []
