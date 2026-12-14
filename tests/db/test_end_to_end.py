"""Ponta a ponta com Postgres: webhook assinado -> fila -> worker -> `diagnoses list`."""

import hashlib
import hmac
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import ConnectionPool
from store_support import make_result
from typer.testing import CliRunner
from worker_support import REPO, SHA, github_handler, settings

from incident_copilot import cli
from incident_copilot.diagnosis.graph import DiagnosisResult
from incident_copilot.llm.limits import RateLimiter
from incident_copilot.online.github import GitHubReader
from incident_copilot.online.queue import PostgresJobQueue
from incident_copilot.online.store import PostgresDiagnosisRepo
from incident_copilot.online.webhook import create_app
from incident_copilot.online.worker import Worker

SECRET = "segredo-e2e"


def test_signed_webhook_to_diagnosis_listing(
    db_pool: ConnectionPool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = settings()
    queue = PostgresJobQueue(db_pool, cfg.queue)
    online = cfg.online.model_copy(update={"allowed_repos": [REPO]})
    client = TestClient(create_app(queue=queue, secret=SECRET, settings=online))

    body = json.dumps(
        {
            "action": "completed",
            "workflow_run": {"id": 10, "run_attempt": 1, "head_sha": SHA, "conclusion": "failure"},
            "repository": {"full_name": REPO},
        }
    ).encode()
    signature = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    headers = {
        "X-GitHub-Event": "workflow_run",
        "X-Hub-Signature-256": signature,
        "X-GitHub-Delivery": "d-1",
    }
    first = client.post("/webhook", content=body, headers=headers)
    again = client.post("/webhook", content=body, headers=headers)
    assert (first.status_code, first.json()) == (202, {"enqueued": True})
    assert (again.status_code, again.json()) == (202, {"enqueued": False})
    assert (
        client.post(
            "/webhook", content=body, headers={**headers, "X-Hub-Signature-256": "x"}
        ).status_code
        == 401
    )

    def diagnose_fn(log: str, diff: str) -> DiagnosisResult:
        return make_result()

    worker = Worker(
        queue=queue.sibling(),
        repo_store=PostgresDiagnosisRepo(db_pool),
        reader=GitHubReader("ghs_r", transport=httpx.MockTransport(github_handler())),
        writer=None,
        diagnose_fn=diagnose_fn,
        limiter=RateLimiter(tmp_path / "limits.json", per_minute=20, per_day=50),
        settings=cfg,
        worker_id="e2e",
    )
    assert worker.process_one() is True
    job = queue.get(1)
    assert job is not None and job.status == "done" and job.delivery_id == "d-1"

    monkeypatch.setattr(cli, "_diagnosis_repo", lambda: PostgresDiagnosisRepo(db_pool))
    result = CliRunner().invoke(cli.app, ["diagnoses", "list"])
    assert result.exit_code == 0, result.output
    assert REPO in result.output
    assert "log + diff" in result.output
