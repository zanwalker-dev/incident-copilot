import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from incident_copilot.cli import app, build_backend
from incident_copilot.config import load_settings
from incident_copilot.llm.recordings import request_key
from incident_copilot.llm.types import ChatRequest

ROOT = Path(__file__).parents[1]
CLI_CONFIG = ROOT / "tests" / "data" / "config" / "cli.toml"
FAILURES = ROOT / "tests" / "data" / "failures"
RECORDINGS = ROOT / "tests" / "data" / "recordings"


def _eval_args(reports: Path, *extra: str) -> list[str]:
    return [
        "eval", "--mode", "replay", "--config", str(CLI_CONFIG),
        "--cases", str(FAILURES), "--reports", str(reports), *extra,
    ]  # fmt: skip


def test_recording_exists_for_current_prompt() -> None:
    from incident_copilot.context.build import build_context
    from incident_copilot.diagnosis.prompts import build_messages, diagnosis_json_schema
    from incident_copilot.evals.cases import load_case

    settings = load_settings(CLI_CONFIG, env={})
    case = load_case(FAILURES / "t001-sample")
    context = build_context(
        case.log, case.diff, token_budget=settings.diagnosis.context_token_budget
    )
    request = ChatRequest(
        model=settings.llm.model,
        messages=build_messages(context),
        temperature=settings.llm.temperature,
        max_tokens=settings.llm.max_tokens,
        json_schema=diagnosis_json_schema(),
    )
    path = RECORDINGS / f"{request_key(request)}.json"
    assert path.is_file(), "run: uv run python scripts/make_test_recordings.py"


def test_eval_command_replay_on_sample(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, _eval_args(tmp_path))
    assert result.exit_code == 0, result.output
    assert "1/1" in result.output
    reports = list(tmp_path.glob("*/report.md"))
    assert len(reports) == 1
    assert "Relatório de avaliação" in reports[0].read_text()
    assert (reports[0].parent / "results.json").is_file()


def test_eval_replay_miss_exit_code_1(tmp_path: Path) -> None:
    cases = tmp_path / "cases"
    shutil.copytree(FAILURES, cases)
    log = cases / "t001-sample" / "log.txt"
    log.write_text(log.read_text() + "ci\tTests\t2026-12-10T12:00:06.0Z FAILED extra line\n")
    args = _eval_args(tmp_path / "rep")
    args[args.index("--cases") + 1] = str(cases)
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 1
    assert "replay" in result.output.lower()


def test_diagnose_command_prints_json() -> None:
    result = CliRunner().invoke(
        app,
        [
            "diagnose",
            str(FAILURES / "t001-sample"),
            "--mode",
            "replay",
            "--config",
            str(CLI_CONFIG),
        ],
    )
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["status"] == "ok"


def test_plant_secrets_command(tmp_path: Path) -> None:
    case = tmp_path / "c"
    shutil.copytree(FAILURES / "t001-sample", case)
    result = CliRunner().invoke(app, ["plant-secrets", str(case), "--kind", "github"])
    assert result.exit_code == 0, result.output
    assert "GITHUB_TOKEN=" in (case / "log.txt").read_text()


def test_build_backend_uses_state_dir(tmp_path: Path) -> None:
    settings = load_settings(CLI_CONFIG, env={})
    client = build_backend(settings, state_dir=tmp_path)
    assert client is not None


@pytest.mark.parametrize("cmd", ["collect", "plant-secrets", "diagnose", "eval"])
def test_commands_registered(cmd: str) -> None:
    result = CliRunner().invoke(app, [cmd, "--help"])
    assert result.exit_code == 0
