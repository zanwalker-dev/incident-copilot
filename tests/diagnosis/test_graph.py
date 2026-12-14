from pathlib import Path

import pytest

from incident_copilot.config import load_settings
from incident_copilot.diagnosis.graph import DiagnosisStatus, diagnose
from incident_copilot.evals.cases import load_case
from incident_copilot.llm.client import RemoteRateLimited
from incident_copilot.llm.fake import FakeLLM
from incident_copilot.llm.limits import DailyLimitReached
from incident_copilot.llm.types import ChatRequest, CompletionResult
from incident_copilot.models import Category, Diagnosis, Evidence

CASE = load_case(Path(__file__).parents[1] / "data" / "failures" / "t001-sample")
SETTINGS = load_settings(Path("incident-copilot.toml"), env={})
GOOD_QUOTE = "Failed: DID NOT RAISE <class 'ValueError'>"
BAD_QUOTE = "this quote does not exist anywhere in the context"


def _json(quote: str) -> str:
    diagnosis = Diagnosis(
        category=Category.TEST_ASSERTION,
        root_cause="Negative percent is not rejected.",
        suspected_files=[],
        evidence=[Evidence(source="log", quote=quote, line=None)],
        confidence=0.8,
        needs_human=False,
    )
    return diagnosis.model_dump_json()


def test_happy_path_one_call() -> None:
    fake = FakeLLM([_json(GOOD_QUOTE)])
    result = diagnose(CASE.log, CASE.diff, llm=fake, settings=SETTINGS, allow_fallback=False)
    assert result.status is DiagnosisStatus.OK
    assert result.calls == 1
    assert result.verified
    assert result.reason is None
    assert result.context_tokens > 0
    request = fake.requests[0]
    assert request.model == SETTINGS.llm.model
    assert request.json_schema is not None


def test_invalid_json_then_repaired() -> None:
    fake = FakeLLM(["{not json", _json(GOOD_QUOTE)])
    result = diagnose(CASE.log, CASE.diff, llm=fake, settings=SETTINGS, allow_fallback=False)
    assert result.status is DiagnosisStatus.OK
    assert result.calls == 2
    assert "validation error" in fake.requests[1].messages[-1].content.lower() or (
        "Expecting" in fake.requests[1].messages[-1].content
    )
    assert fake.requests[1].messages[-2].content == "{not json"


def test_invalid_json_twice() -> None:
    fake = FakeLLM(["{not json", "still {not json"])
    result = diagnose(CASE.log, CASE.diff, llm=fake, settings=SETTINGS, allow_fallback=False)
    assert result.status is DiagnosisStatus.INVALID_OUTPUT
    assert result.calls == 2
    assert result.diagnosis is None
    assert not result.verified


def test_bad_evidence_retry_succeeds() -> None:
    fake = FakeLLM([_json(BAD_QUOTE), _json(GOOD_QUOTE)])
    result = diagnose(CASE.log, CASE.diff, llm=fake, settings=SETTINGS, allow_fallback=False)
    assert result.status is DiagnosisStatus.OK
    assert result.calls == 2
    assert BAD_QUOTE in fake.requests[1].messages[-1].content


def test_bad_evidence_twice() -> None:
    fake = FakeLLM([_json(BAD_QUOTE), _json(BAD_QUOTE)])
    result = diagnose(CASE.log, CASE.diff, llm=fake, settings=SETTINGS, allow_fallback=False)
    assert result.status is DiagnosisStatus.UNVERIFIED
    assert result.calls == 2
    assert result.diagnosis is not None
    assert not result.verified


def test_budget_never_exceeds_three() -> None:
    fake = FakeLLM(["{not json", _json(BAD_QUOTE), "{broken again"])
    result = diagnose(CASE.log, CASE.diff, llm=fake, settings=SETTINGS, allow_fallback=False)
    assert result.status is DiagnosisStatus.BUDGET_EXHAUSTED
    assert result.calls == 3
    assert len(fake.requests) == 3
    assert len(result.call_records) == 3
    assert result.diagnosis is not None
    assert result.diagnosis.evidence[0].quote == BAD_QUOTE
    assert not result.verified
    assert result.reason
    third = fake.requests[2].messages
    assert any(BAD_QUOTE in message.content for message in third)


class _TwoRecordsFirstLLM(FakeLLM):
    """Primeira chamada devolve 2 registros (como um fallback consumindo orçamento)."""

    def complete(
        self, request: ChatRequest, *, allow_fallback: bool, max_attempts: int
    ) -> CompletionResult:
        result = super().complete(request, allow_fallback=allow_fallback, max_attempts=max_attempts)
        if len(self.requests) == 1:
            result = CompletionResult(
                response=result.response, records=[*result.records, *result.records]
            )
        return result


def test_unverified_when_budget_spent_before_retry() -> None:
    fake = _TwoRecordsFirstLLM(["{not json", _json(BAD_QUOTE)])
    result = diagnose(CASE.log, CASE.diff, llm=fake, settings=SETTINGS, allow_fallback=True)
    assert result.status is DiagnosisStatus.UNVERIFIED
    assert result.calls == 3
    assert len(fake.requests) == 2
    assert result.diagnosis is not None
    assert not result.verified


def test_empty_response_goes_to_repair() -> None:
    fake = FakeLLM(["", _json(GOOD_QUOTE)])
    result = diagnose(CASE.log, CASE.diff, llm=fake, settings=SETTINGS, allow_fallback=False)
    assert result.status is DiagnosisStatus.OK
    assert result.calls == 2

    fake = FakeLLM(["<think>hmm</think>", ""])
    result = diagnose(CASE.log, CASE.diff, llm=fake, settings=SETTINGS, allow_fallback=False)
    assert result.status is DiagnosisStatus.INVALID_OUTPUT


def test_llm_error_status() -> None:
    fake = FakeLLM([None])
    result = diagnose(CASE.log, CASE.diff, llm=fake, settings=SETTINGS, allow_fallback=False)
    assert result.status is DiagnosisStatus.LLM_ERROR
    assert result.calls == 1
    assert result.diagnosis is None
    assert result.reason


def test_remote_rate_limited_propagates() -> None:
    fake = FakeLLM([RemoteRateLimited("429")])
    with pytest.raises(RemoteRateLimited):
        diagnose(CASE.log, CASE.diff, llm=fake, settings=SETTINGS, allow_fallback=False)


def test_daily_limit_carries_partial_call_records() -> None:
    fake = FakeLLM(["{not json", DailyLimitReached("50/day")])
    with pytest.raises(DailyLimitReached) as caught:
        diagnose(CASE.log, CASE.diff, llm=fake, settings=SETTINGS, allow_fallback=False)
    assert len(caught.value.call_records) == 1


def test_daily_limit_on_first_call_has_no_records() -> None:
    fake = FakeLLM([DailyLimitReached("50/day")])
    with pytest.raises(DailyLimitReached) as caught:
        diagnose(CASE.log, CASE.diff, llm=fake, settings=SETTINGS, allow_fallback=False)
    assert caught.value.call_records == []


def test_planted_secret_not_in_any_request() -> None:
    secret = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    log = CASE.log + f"\nci\tTests\t2026-12-10T12:00:06.0000000Z GITHUB_TOKEN={secret}\n"
    fake = FakeLLM([_json(BAD_QUOTE), _json(GOOD_QUOTE)])
    diagnose(log, CASE.diff, llm=fake, settings=SETTINGS, allow_fallback=False)
    assert fake.requests
    for request in fake.requests:
        assert all(secret not in message.content for message in request.messages)


def test_include_diff_false_sends_no_diff() -> None:
    settings = SETTINGS.model_copy(
        update={"diagnosis": SETTINGS.diagnosis.model_copy(update={"include_diff": False})}
    )
    fake = FakeLLM([_json(GOOD_QUOTE)])
    diagnose(CASE.log, CASE.diff, llm=fake, settings=settings, allow_fallback=False)
    user = fake.requests[0].messages[-1].content
    diff_lines = [line for line in CASE.diff.splitlines() if line.strip()]
    assert diff_lines
    assert not any(line in user for line in diff_lines)
    with_diff = FakeLLM([_json(GOOD_QUOTE)])
    diagnose(CASE.log, CASE.diff, llm=with_diff, settings=SETTINGS, allow_fallback=False)
    assert any(line in with_diff.requests[0].messages[-1].content for line in diff_lines)
