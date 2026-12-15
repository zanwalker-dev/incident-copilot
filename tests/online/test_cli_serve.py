"""CLI `serve`: variáveis de ambiente, migrações pendentes e ordem recuperação -> servidor."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from logging_support import saved_log_levels
from typer.testing import CliRunner

from incident_copilot import cli
from incident_copilot.cli import app
from incident_copilot.online import webhook
from incident_copilot.online.github import GitHubReader
from incident_copilot.online.settings import load_online_env

runner = CliRunner()
CONFIG = Path(__file__).resolve().parents[2] / "incident-copilot.toml"

restore_logging = pytest.fixture(saved_log_levels, name="restore_logging")


class FakePool:
    closed = False

    @contextmanager
    def connection(self) -> Iterator[object]:
        yield object()

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def serve_env(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {"events": [], "pool": FakePool(), "pending": []}
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/y")
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "segredo")
    monkeypatch.setenv("GITHUB_READ_TOKEN", "ghp_leitura")
    monkeypatch.setenv("GITHUB_COMMENT_TOKEN", "ghp_escrita")
    monkeypatch.setattr(cli, "_open_pool", lambda url: state["pool"])
    monkeypatch.setattr(cli, "pending_migrations", lambda conn: state["pending"])

    def fake_recover(*args: Any, **kwargs: Any) -> int:
        state["events"].append("recover")
        return 3

    def fake_run(application: object, host: str, port: int) -> None:
        state["events"].append(("run", host, port))
        state["app"] = application

    monkeypatch.setattr(cli, "recover", fake_recover)
    monkeypatch.setattr(cli, "_run_server", fake_run)
    return state


def invoke(*extra: str) -> Any:
    return runner.invoke(app, ["serve", "--config", str(CONFIG), *extra])


def test_serve_recovers_before_running(serve_env: dict[str, Any]) -> None:
    result = invoke("--port", "9000")
    assert result.exit_code == 0, result.output
    assert serve_env["events"] == ["recover", ("run", "127.0.0.1", 9000)]
    assert serve_env["pool"].closed


@pytest.mark.parametrize("name", ["GITHUB_WEBHOOK_SECRET", "GITHUB_READ_TOKEN"])
def test_serve_requires_secret_and_read_token(
    serve_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.delenv(name)
    result = invoke()
    assert result.exit_code == 2
    assert name in result.output
    assert serve_env["events"] == []


def test_serve_refuses_pending_migrations(serve_env: dict[str, Any]) -> None:
    serve_env["pending"] = ["0002_x"]
    result = invoke()
    assert result.exit_code == 2
    assert "0002_x" in result.output
    assert serve_env["events"] == []
    assert serve_env["pool"].closed


def test_serve_never_reads_comment_token(
    serve_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GITHUB_COMMENT_TOKEN")  # ausente não atrapalha, mesmo com publish=comment
    seen: list[bool] = []
    real = load_online_env

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["need_comment"])
        env = real(*args, **kwargs)
        assert env.comment_token is None
        return env

    monkeypatch.setattr(cli, "load_online_env", spy)
    assert invoke().exit_code == 0
    assert seen == [False]


def test_serve_whitespace_secret_refused(
    serve_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "  \t\n ")
    result = invoke()
    assert result.exit_code == 2
    assert "GITHUB_WEBHOOK_SECRET" in result.output
    assert serve_env["events"] == []


def test_serve_strips_secret(serve_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "  segredo\n")
    captured: dict[str, Any] = {}
    real = webhook.create_app

    def spy(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return real(**kwargs)

    monkeypatch.setattr("incident_copilot.cli.create_app", spy)
    assert invoke().exit_code == 0
    assert captured["secret"] == "segredo"


def test_serve_configures_logging(serve_env: dict[str, Any], restore_logging: None) -> None:
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.NOTSET)
    assert invoke().exit_code == 0
    # Depois do comando, a URL assinada (httpx, INFO) e os cabeçalhos (httpcore) ficam calados.
    for name in ("httpx", "httpcore"):
        assert logging.getLogger(name).level == logging.WARNING


def test_serve_reports_recovery_once(
    serve_env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    restore_logging: None,
) -> None:
    monkeypatch.setattr(cli, "recover", webhook.recover)  # a de verdade, com GitHub vazio
    monkeypatch.setattr(GitHubReader, "failed_runs_since", lambda self, repo, since: [])
    caplog.set_level(logging.INFO)
    result = invoke()
    assert result.exit_code == 0, result.output
    assert (result.output + caplog.text).count("recuperação:") == 1


def test_serve_prints_config_path(serve_env: dict[str, Any]) -> None:
    result = invoke()
    assert result.exit_code == 0, result.output
    assert f"config: {CONFIG}" in result.output


def test_serve_reads_config_from_env_var(
    serve_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INCIDENT_COPILOT_CONFIG", str(CONFIG))
    result = runner.invoke(app, ["serve"])
    assert result.exit_code == 0, result.output
    assert f"config: {CONFIG}" in result.output
