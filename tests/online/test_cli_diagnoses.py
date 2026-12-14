from datetime import UTC, datetime

import pytest
from store_support import make_record
from typer.testing import CliRunner

from incident_copilot import cli
from incident_copilot.cli import app
from incident_copilot.online.queue import InMemoryJobQueue, NewJob
from incident_copilot.online.settings import QueueSettings
from incident_copilot.online.store import InMemoryDiagnosisRepo

runner = CliRunner()


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch) -> InMemoryDiagnosisRepo:
    queue = InMemoryJobQueue(QueueSettings(), lambda: datetime(2026, 1, 1, 12, 0, tzinfo=UTC))
    repo = InMemoryDiagnosisRepo(queue)
    for run_id, condition in ((1, "log_only"), (2, "log_and_diff")):
        queue.enqueue(
            NewJob(repo="o/r", run_id=run_id, run_attempt=1, head_sha="a", source="webhook")
        )
        job = queue.claim("w")
        assert job is not None
        repo.save(make_record(job.id, condition=condition), attempts=1, ack=True)
    repo.mark_published(2, 9, "http://comentario")
    monkeypatch.setattr(cli, "_diagnosis_repo", lambda: repo)
    return repo


def test_cli_list_and_show(repo: InMemoryDiagnosisRepo) -> None:
    listed = runner.invoke(app, ["diagnoses", "list"])
    assert listed.exit_code == 0
    assert "test_assertion" in listed.output and "80%" in listed.output
    assert "só log" in listed.output and "log + diff" in listed.output
    assert "09:00" in listed.output  # 12:00 UTC em America/Bahia
    assert "sim" in listed.output and "não" in listed.output
    assert runner.invoke(app, ["diagnoses", "list", "--limit", "1"]).output.count("o/r") == 1

    shown = runner.invoke(app, ["diagnoses", "show", "2"])
    assert shown.exit_code == 0
    for text in ("test_assertion", "log + diff", "100", "50", "1210", "http://comentario"):
        assert text in shown.output
    assert "assert 1 == 2" in shown.output and "a.py" in shown.output


def test_cli_show_unknown_id_exits_1(repo: InMemoryDiagnosisRepo) -> None:
    result = runner.invoke(app, ["diagnoses", "show", "99"])
    assert result.exit_code == 1
    assert "99" in result.output


def test_cli_without_database_url_exits_2(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    result = runner.invoke(app, ["diagnoses", "list"])
    assert result.exit_code == 2
