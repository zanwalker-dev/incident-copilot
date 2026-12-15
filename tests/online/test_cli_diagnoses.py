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


def test_cli_show_escapes_control_characters(repo: InMemoryDiagnosisRepo) -> None:
    record = repo.get(1)
    assert record is not None and record.diagnosis is not None
    evil = "\x1b[31mvermelho\nlinha forjada"
    diagnosis = record.diagnosis.model_copy(
        update={
            "root_cause": evil,
            "evidence": [record.diagnosis.evidence[0].model_copy(update={"quote": evil})],
        }
    )
    repo._records[1] = record.model_copy(update={"diagnosis": diagnosis, "reason": evil})
    for args in (["show", "1"], ["list"]):
        out = runner.invoke(app, ["diagnoses", *args]).output
        assert "\x1b" not in out and "\r" not in out
    shown = runner.invoke(app, ["diagnoses", "show", "1"]).output
    assert "\\x1b[31mvermelho\\nlinha forjada" in shown
    assert not any(line.startswith("linha forjada") for line in shown.splitlines())


def _set_quote(repo: InMemoryDiagnosisRepo, quote: str) -> None:
    record = repo.get(1)
    assert record is not None and record.diagnosis is not None
    evidence = record.diagnosis.evidence[0].model_copy(update={"source": "diff", "quote": quote})
    diagnosis = record.diagnosis.model_copy(update={"evidence": [evidence]})
    repo._records[1] = record.model_copy(update={"diagnosis": diagnosis})


def test_cli_show_multiline_evidence_one_line_each(repo: InMemoryDiagnosisRepo) -> None:
    _set_quote(repo, "+import os\nfrom decimal import Decimal")
    shown = runner.invoke(app, ["diagnoses", "show", "1"]).output
    assert "\\n" not in shown
    lines = shown.splitlines()
    at = next(i for i, line in enumerate(lines) if line.startswith("evidência [diff]"))
    assert lines[at].endswith(":")
    assert lines[at + 1] == "    +import os"
    assert lines[at + 2] == "    from decimal import Decimal"


def test_cli_show_multiline_evidence_still_escapes_controls(repo: InMemoryDiagnosisRepo) -> None:
    _set_quote(repo, "+import os\n\x1b[31mvermelho\r")
    shown = runner.invoke(app, ["diagnoses", "show", "1"]).output
    assert "\x1b" not in shown and "\r" not in shown
    assert "    \\x1b[31mvermelho\\r" in shown


@pytest.mark.parametrize("quote", ["+import os\nfrom decimal import Decimal\n", "+import os\n"])
def test_cli_show_evidence_trailing_newline_adds_no_blank_line(
    repo: InMemoryDiagnosisRepo, quote: str
) -> None:
    _set_quote(repo, quote)
    lines = runner.invoke(app, ["diagnoses", "show", "1"]).output.splitlines()
    assert "    " not in lines and "" not in lines
    at = next(i for i, line in enumerate(lines) if line.startswith("evidência [diff]"))
    if quote.count("\n") == 1:
        assert lines[at].endswith(": +import os")
    else:
        assert lines[at + 2] == "    from decimal import Decimal"
        assert lines[at + 3].startswith("chamadas:")
