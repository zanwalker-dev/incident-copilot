"""Fábricas de dados dos testes do registro de diagnósticos."""

from datetime import UTC, datetime

from incident_copilot.diagnosis.graph import DiagnosisResult, DiagnosisStatus
from incident_copilot.llm.types import CallRecord
from incident_copilot.models import Category, Diagnosis, Evidence, FileRef
from incident_copilot.online.collect import CollectedFailure
from incident_copilot.online.github import RunAttempt
from incident_copilot.online.queue import Job
from incident_copilot.online.store import DiagnosisRecord, record_from_result

AT = datetime(2026, 1, 1, tzinfo=UTC)


def make_job(job_id: int = 1, attempts: int = 1) -> Job:
    return Job(
        id=job_id,
        repo="o/r",
        run_id=10,
        run_attempt=2,
        head_sha="abc",
        source="webhook",
        status="running",
        attempts=attempts,
        max_attempts=3,
        available_at=AT,
        last_error=None,
    )


def make_failure(condition: str = "log_only") -> CollectedFailure:
    return CollectedFailure(
        attempt=RunAttempt(
            repo="o/r",
            run_id=10,
            run_attempt=2,
            head_sha="abc",
            conclusion="failure",
            created_at=AT,
        ),
        log="LOG SECRETO",
        diff=None if condition == "log_only" else "DIFF",
        condition=condition,
        log_truncated=False,
        paths=frozenset(),
    )


def call(
    status: str, model: str, prompt: int | None, completion: int | None, ms: float
) -> CallRecord:
    return CallRecord(
        model=model,
        status=status,
        prompt_tokens=prompt,
        completion_tokens=completion,
        latency_ms=ms,
        at=AT,
    )


def make_result(with_diagnosis: bool = True) -> DiagnosisResult:
    diagnosis = (
        Diagnosis(
            category=Category.TEST_ASSERTION,
            root_cause="assert falhou",
            suspected_files=[FileRef(path="a.py", line_start=3)],
            evidence=[Evidence(source="log", quote="assert 1 == 2", line=4)],
            confidence=0.8,
            needs_human=False,
        )
        if with_diagnosis
        else None
    )
    return DiagnosisResult(
        diagnosis=diagnosis,
        verified=with_diagnosis,
        status=DiagnosisStatus.OK if with_diagnosis else DiagnosisStatus.LLM_ERROR,
        reason=None if with_diagnosis else "falhou",
        calls=2,
        call_records=[call("error", "A", None, None, 10.0), call("ok", "B", 100, 50, 1200.4)],
        context_tokens=900,
    )


def make_record(
    job_id: int = 1, condition: str = "log_only", with_diagnosis: bool = True
) -> DiagnosisRecord:
    record = record_from_result(
        make_job(job_id),
        make_failure(condition),
        make_result(with_diagnosis),
        configured_model="cfg",
    )
    return record
