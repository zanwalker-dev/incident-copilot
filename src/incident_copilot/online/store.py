"""Registro dos diagnósticos online (design, seção 5.3): Postgres e memória.

O registro guarda o diagnóstico e as métricas, nunca o log, o diff ou o corpo da requisição.
"""

import builtins
from datetime import datetime
from typing import Any, Literal, Protocol

from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from incident_copilot.diagnosis.graph import DiagnosisResult
from incident_copilot.diagnosis.prompts import PROMPT_VERSION
from incident_copilot.llm.types import CallRecord
from incident_copilot.models import Diagnosis
from incident_copilot.online.collect import CollectedFailure
from incident_copilot.online.queue import InMemoryJobQueue, Job


class LostOwnership(Exception):
    """O job não está mais `running` na tentativa em que este worker o pegou."""

    def __init__(self, job_id: int) -> None:
        super().__init__(f"job {job_id} mudou de dono ou já terminou")
        self.job_id = job_id


class DuplicateDiagnosis(Exception):
    """Já existe um diagnóstico para o job."""

    def __init__(self, job_id: int) -> None:
        super().__init__(f"job {job_id} já tem diagnóstico")
        self.job_id = job_id


class DiagnosisRecord(BaseModel):
    id: int | None = None
    job_id: int
    repo: str
    run_id: int
    run_attempt: int
    head_sha: str
    condition: Literal["log_only", "log_and_diff"]
    model: str
    prompt_version: str
    status: str
    verified: bool
    diagnosis: Diagnosis | None
    reason: str | None
    calls: int
    input_tokens: int
    output_tokens: int
    latency_ms: int
    call_records: builtins.list[CallRecord]
    context_tokens: int
    created_at: datetime | None = None
    comment_id: int | None = None
    comment_url: str | None = None
    published_at: datetime | None = None


def record_from_result(
    job: Job, failure: CollectedFailure, result: DiagnosisResult, *, configured_model: str
) -> DiagnosisRecord:
    """Converte o resultado do grafo; o modelo é o da última chamada que deu certo."""
    records = result.call_records
    model = next((r.model for r in reversed(records) if r.status == "ok"), configured_model)
    return DiagnosisRecord(
        job_id=job.id,
        repo=job.repo,
        run_id=job.run_id,
        run_attempt=job.run_attempt,
        head_sha=job.head_sha,
        condition=failure.condition,
        model=model,
        prompt_version=PROMPT_VERSION,
        status=result.status.value,
        verified=result.verified,
        diagnosis=result.diagnosis,
        reason=result.reason,
        calls=result.calls,
        input_tokens=sum(r.prompt_tokens or 0 for r in records),
        output_tokens=sum(r.completion_tokens or 0 for r in records),
        latency_ms=round(sum(r.latency_ms for r in records)),
        call_records=records,
        context_tokens=result.context_tokens,
    )


class DiagnosisRepo(Protocol):
    def for_job(self, job_id: int) -> DiagnosisRecord | None: ...
    def save(self, record: DiagnosisRecord, *, attempts: int, ack: bool) -> int:
        """Insere o diagnóstico se `attempts` ainda é a posse do job; com `ack`, marca o
        job como `done` na mesma transação. Sem posse, levanta `LostOwnership`."""
        ...

    def mark_published(self, diagnosis_id: int, comment_id: int, comment_url: str) -> None: ...
    def get(self, diagnosis_id: int) -> DiagnosisRecord | None: ...
    def list(self, limit: int = 20) -> builtins.list[DiagnosisRecord]: ...


_OWNED = "SELECT 1 FROM jobs WHERE id = %s AND status = 'running' AND attempts = %s FOR UPDATE"

_INSERT = """
INSERT INTO diagnoses (job_id, repo, run_id, run_attempt, head_sha, condition, model,
    prompt_version, status, verified, diagnosis, reason, calls, input_tokens, output_tokens,
    latency_ms, call_records, context_tokens)
VALUES (%(job_id)s, %(repo)s, %(run_id)s, %(run_attempt)s, %(head_sha)s, %(condition)s,
    %(model)s, %(prompt_version)s, %(status)s, %(verified)s, %(diagnosis)s, %(reason)s,
    %(calls)s, %(input_tokens)s, %(output_tokens)s, %(latency_ms)s, %(call_records)s,
    %(context_tokens)s)
RETURNING id
"""

_ACK = """
UPDATE jobs SET status = 'done', lease_until = NULL, updated_at = now()
WHERE id = %s AND status = 'running' AND attempts = %s
"""


class PostgresDiagnosisRepo:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def close(self) -> None:
        self._pool.close()

    def _fetch(self, where: str, params: tuple[Any, ...], limit: int = 1) -> list[DiagnosisRecord]:
        query = f"SELECT * FROM diagnoses {where} ORDER BY id DESC LIMIT {int(limit)}"  # noqa: S608
        with self._pool.connection() as conn:
            rows = conn.cursor(row_factory=dict_row).execute(query, params).fetchall()
        return [DiagnosisRecord.model_validate(row) for row in rows]

    def for_job(self, job_id: int) -> DiagnosisRecord | None:
        found = self._fetch("WHERE job_id = %s", (job_id,))
        return found[0] if found else None

    def get(self, diagnosis_id: int) -> DiagnosisRecord | None:
        found = self._fetch("WHERE id = %s", (diagnosis_id,))
        return found[0] if found else None

    def list(self, limit: int = 20) -> builtins.list[DiagnosisRecord]:
        return self._fetch("", (), limit)

    def save(self, record: DiagnosisRecord, *, attempts: int, ack: bool) -> int:
        params = record.model_dump(
            mode="json",
            exclude={"id", "created_at", "comment_id", "comment_url", "published_at"},
        )
        if params["diagnosis"] is not None:  # None vira NULL do SQL, não JSON null
            params["diagnosis"] = Jsonb(params["diagnosis"])
        params["call_records"] = Jsonb(params["call_records"])
        with self._pool.connection() as conn, conn.transaction():
            if conn.execute(_OWNED, (record.job_id, attempts)).fetchone() is None:
                raise LostOwnership(record.job_id)
            try:
                with conn.transaction():
                    row = conn.execute(_INSERT, params).fetchone()
            except UniqueViolation as exc:
                raise DuplicateDiagnosis(record.job_id) from exc
            assert row is not None
            if ack:
                conn.execute(_ACK, (record.job_id, attempts))
        return int(row[0])

    def mark_published(self, diagnosis_id: int, comment_id: int, comment_url: str) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "UPDATE diagnoses SET comment_id = %s, comment_url = %s, published_at = now()"
                " WHERE id = %s",
                (comment_id, comment_url, diagnosis_id),
            )


class InMemoryDiagnosisRepo:
    """Mesmo contrato do repositório Postgres, sobre o armazém compartilhado da fila."""

    def __init__(self, queue: InMemoryJobQueue) -> None:
        self._queue = queue
        self._records: dict[int, DiagnosisRecord] = {}

    def for_job(self, job_id: int) -> DiagnosisRecord | None:
        return next((r for r in self._records.values() if r.job_id == job_id), None)

    def get(self, diagnosis_id: int) -> DiagnosisRecord | None:
        return self._records.get(diagnosis_id)

    def list(self, limit: int = 20) -> builtins.list[DiagnosisRecord]:
        return sorted(self._records.values(), key=lambda r: r.id or 0, reverse=True)[:limit]

    def save(self, record: DiagnosisRecord, *, attempts: int, ack: bool) -> int:
        job = self._queue.get(record.job_id)
        if job is None or job.status != "running" or job.attempts != attempts:
            raise LostOwnership(record.job_id)
        if self.for_job(record.job_id) is not None:
            raise DuplicateDiagnosis(record.job_id)
        diagnosis_id = max(self._records, default=0) + 1
        self._records[diagnosis_id] = record.model_copy(
            update={"id": diagnosis_id, "created_at": self._queue.now()}
        )
        if ack:
            self._queue.mark_done_if_owned(record.job_id, attempts)
        return diagnosis_id

    def mark_published(self, diagnosis_id: int, comment_id: int, comment_url: str) -> None:
        record = self._records[diagnosis_id]
        self._records[diagnosis_id] = record.model_copy(
            update={
                "comment_id": comment_id,
                "comment_url": comment_url,
                "published_at": self._queue.now(),
            }
        )


__all__ = [
    "DiagnosisRecord",
    "DiagnosisRepo",
    "DuplicateDiagnosis",
    "InMemoryDiagnosisRepo",
    "LostOwnership",
    "PostgresDiagnosisRepo",
    "record_from_result",
]
