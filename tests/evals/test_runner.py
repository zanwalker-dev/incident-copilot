import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from incident_copilot.config import Settings, load_settings
from incident_copilot.diagnosis.prompts import PROMPT_VERSION
from incident_copilot.evals.cases import FailureCase, load_case
from incident_copilot.evals.report import summarize
from incident_copilot.evals.runner import RunResults, config_hash, run_dir, run_eval
from incident_copilot.llm.fake import FakeLLM
from incident_copilot.llm.limits import DailyLimitReached
from incident_copilot.llm.types import ChatRequest, CompletionResult, LLMBackend
from incident_copilot.models import Category, Diagnosis, Evidence

DATA = Path(__file__).parents[1] / "data" / "failures" / "t001-sample"
SETTINGS = load_settings(Path("incident-copilot.toml"), env={})
QUOTE = "Failed: DID NOT RAISE <class 'ValueError'>"


def _json() -> str:
    return Diagnosis(
        category=Category.TEST_ASSERTION,
        root_cause="Negative percent is not rejected.",
        suspected_files=[],
        evidence=[Evidence(source="log", quote=QUOTE, line=None)],
        confidence=0.8,
        needs_human=False,
    ).model_dump_json()


def _cases(tmp_path: Path, n: int = 3) -> list[FailureCase]:
    cases = []
    for i in range(1, n + 1):
        folder = tmp_path / "cases" / f"t00{i}-x"
        shutil.copytree(DATA, folder)
        truth = folder / "truth.yaml"
        truth.write_text(truth.read_text().replace("id: t001-sample", f"id: t00{i}-x"))
        cases.append(load_case(folder))
    return cases


def _clock() -> datetime:
    return datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _run(
    cases: list[FailureCase], llm: LLMBackend, tmp_path: Path, settings: Settings = SETTINGS
) -> RunResults:
    return run_eval(
        cases, settings=settings, llm=llm, reports_root=tmp_path / "reports", clock=_clock
    )


def test_hash_changes_with_model_and_prompt_version(monkeypatch: pytest.MonkeyPatch) -> None:
    base = config_hash(SETTINGS, ["a", "b"])
    assert len(base) == 12
    assert config_hash(SETTINGS, ["b", "a"]) == base
    other = SETTINGS.model_copy(
        update={"llm": SETTINGS.llm.model_copy(update={"model": "other/model:free"})}
    )
    assert config_hash(other, ["a", "b"]) != base
    monkeypatch.setattr("incident_copilot.evals.runner.PROMPT_VERSION", PROMPT_VERSION + "x")
    assert config_hash(SETTINGS, ["a", "b"]) != base


def test_hash_ignores_mode_and_api_key() -> None:
    live = SETTINGS.model_copy(update={"llm": SETTINGS.llm.model_copy(update={"mode": "live"})})
    assert config_hash(live, ["a"]) == config_hash(SETTINGS, ["a"])


def test_runs_all_cases_and_writes_results(tmp_path: Path) -> None:
    cases = _cases(tmp_path)
    results = _run(cases, FakeLLM([_json()] * 3), tmp_path)
    assert list(results.cases) == [c.id for c in cases]
    assert all(r.status == "done" and r.score is not None for r in results.cases.values())
    assert results.stopped_reason is None
    path = run_dir(tmp_path / "reports", SETTINGS, [c.id for c in cases]) / "results.json"
    assert RunResults.model_validate_json(path.read_text()).cases.keys() == results.cases.keys()
    assert not list(path.parent.glob("*.tmp"))


def test_resume_skips_done_cases(tmp_path: Path) -> None:
    cases = _cases(tmp_path)
    _run(cases, FakeLLM([_json()] * 3), tmp_path)
    second = FakeLLM([])
    results = _run(cases, second, tmp_path)
    assert second.requests == []
    assert len(results.cases) == 3


def test_stops_on_daily_limit_and_resumes(tmp_path: Path) -> None:
    cases = _cases(tmp_path)
    first = _run(cases, FakeLLM([_json(), DailyLimitReached("50/day")]), tmp_path)
    assert first.stopped_reason is not None
    assert "DailyLimitReached" in first.stopped_reason
    assert [r.status for r in first.cases.values()] == ["done"]
    llm = FakeLLM([_json(), _json()])
    second = _run(cases, llm, tmp_path)
    assert len(llm.requests) == 2
    assert second.stopped_reason is None
    assert len(second.cases) == 3


def test_results_json_valid_after_interrupt(tmp_path: Path) -> None:
    cases = _cases(tmp_path)
    inner = FakeLLM([_json()])

    class Interrupting:
        def complete(
            self, request: ChatRequest, *, allow_fallback: bool, max_attempts: int
        ) -> CompletionResult:
            if inner.requests:
                raise KeyboardInterrupt
            return inner.complete(request, allow_fallback=allow_fallback, max_attempts=max_attempts)

    with pytest.raises(KeyboardInterrupt):
        _run(cases, Interrupting(), tmp_path)
    path = run_dir(tmp_path / "reports", SETTINGS, [c.id for c in cases]) / "results.json"
    loaded = RunResults.model_validate_json(path.read_text())
    assert list(loaded.cases) == [cases[0].id]


def test_error_case_is_retried_on_resume(tmp_path: Path) -> None:
    cases = _cases(tmp_path, 2)
    first = _run(cases, FakeLLM([_json(), RuntimeError("boom")]), tmp_path)
    assert first.cases[cases[1].id].status == "error"
    assert "boom" in (first.cases[cases[1].id].error or "")
    llm = FakeLLM([_json()])
    second = _run(cases, llm, tmp_path)
    assert len(llm.requests) == 1
    assert second.cases[cases[1].id].status == "done"
    assert second.cases[cases[1].id].error is None


def test_fallback_disabled_in_eval(tmp_path: Path) -> None:
    seen: list[bool] = []

    class Spy:
        def complete(
            self, request: ChatRequest, *, allow_fallback: bool, max_attempts: int
        ) -> CompletionResult:
            seen.append(allow_fallback)
            return FakeLLM([_json()]).complete(
                request, allow_fallback=allow_fallback, max_attempts=max_attempts
            )

    _run(_cases(tmp_path, 1), Spy(), tmp_path)
    assert seen == [False]


def test_llm_error_result_is_recorded_as_error_and_retried(tmp_path: Path) -> None:
    cases = _cases(tmp_path, 2)
    first = _run(cases, FakeLLM([_json(), None]), tmp_path)
    record = first.cases[cases[1].id]
    assert record.status == "error"
    assert record.result is not None
    assert record.error == record.result.reason
    assert summarize(first, cases, SETTINGS.eval).verdict == "incomplete"
    llm = FakeLLM([_json()])
    second = _run(cases, llm, tmp_path)
    assert len(llm.requests) == 1
    assert second.cases[cases[1].id].status == "done"


def test_include_diff_changes_config_hash() -> None:
    other = SETTINGS.model_copy(
        update={"diagnosis": SETTINGS.diagnosis.model_copy(update={"include_diff": False})}
    )
    assert config_hash(other, ["a"]) != config_hash(SETTINGS, ["a"])
