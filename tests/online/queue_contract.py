"""Testes de contrato da fila: o mesmo corpo roda no Postgres e na memória.

Cada função recebe `(queue, advance)`; `advance(seconds)` faz o tempo andar.
`CONTRACTS` pareia cada função com as configurações da fila que ela espera.
"""

from collections.abc import Callable
from datetime import timedelta
from typing import Protocol

from incident_copilot.online.queue import Job, NewJob
from incident_copilot.online.settings import QueueSettings

Advance = Callable[[float], None]


class ContractQueue(Protocol):
    """A fila mais os acessos de inspeção usados só pelos testes."""

    def enqueue(self, job: NewJob) -> bool: ...
    def claim(self, worker_id: str) -> Job | None: ...
    def ack(self, job_id: int) -> None: ...
    def fail(self, job_id: int, error: str) -> None: ...
    def release(self, job_id: int, available_at: object) -> None: ...
    def get(self, job_id: int) -> Job | None: ...
    def now(self) -> object: ...


def new_job(run_id: int = 1, run_attempt: int = 1) -> NewJob:
    return NewJob(
        repo="o/r", run_id=run_id, run_attempt=run_attempt, head_sha="abc", source="webhook"
    )


def _claim(q: ContractQueue) -> Job:
    job = q.claim("w1")
    assert job is not None
    return job


def contract_enqueue_is_idempotent(q: ContractQueue, advance: Advance) -> None:
    assert q.enqueue(new_job()) is True
    assert q.enqueue(new_job()) is False
    assert q.enqueue(new_job(run_attempt=2)) is True


def contract_claim_marks_running_and_counts(q: ContractQueue, advance: Advance) -> None:
    q.enqueue(new_job())
    job = _claim(q)
    assert job.status == "running"
    assert job.attempts == 1
    assert job.max_attempts == 3
    assert q.claim("w2") is None


def contract_ack_finishes(q: ContractQueue, advance: Advance) -> None:
    q.enqueue(new_job())
    job = _claim(q)
    q.ack(job.id)
    stored = q.get(job.id)
    assert stored is not None and stored.status == "done"
    advance(10_000)
    assert q.claim("w1") is None


def contract_fail_backs_off_then_dead(q: ContractQueue, advance: Advance) -> None:
    q.enqueue(new_job())
    job = _claim(q)
    q.fail(job.id, "boom")
    stored = q.get(job.id)
    assert stored is not None and stored.status == "pending"
    assert stored.last_error == "boom"
    assert q.claim("w1") is None
    advance(59)
    assert q.claim("w1") is None
    advance(1)
    job = _claim(q)
    assert job.attempts == 2
    q.fail(job.id, "boom 2")
    advance(300)
    job = _claim(q)
    assert job.attempts == 3
    q.fail(job.id, "boom 3")
    stored = q.get(job.id)
    assert stored is not None and stored.status == "dead"
    assert stored.last_error == "boom 3"
    advance(10_000)
    assert q.claim("w1") is None


def contract_fail_truncates_error(q: ContractQueue, advance: Advance) -> None:
    q.enqueue(new_job())
    job = _claim(q)
    q.fail(job.id, "x" * 5_000)
    stored = q.get(job.id)
    assert stored is not None and stored.last_error is not None
    assert len(stored.last_error) == 2_000


def contract_release_does_not_count_and_respects_available_at(
    q: ContractQueue, advance: Advance
) -> None:
    q.enqueue(new_job())
    job = _claim(q)
    now = q.now()
    assert isinstance(now, type(job.available_at))
    q.release(job.id, now + timedelta(seconds=600))
    stored = q.get(job.id)
    assert stored is not None and stored.status == "pending" and stored.attempts == 0
    assert q.claim("w1") is None
    advance(600)
    job = _claim(q)
    assert job.attempts == 1


def contract_expired_lease_is_reclaimed(q: ContractQueue, advance: Advance) -> None:
    q.enqueue(new_job())
    first = _claim(q)
    advance(599)
    assert q.claim("w2") is None
    advance(2)  # lease_seconds + 1
    again = _claim(q)
    assert again.id == first.id
    assert again.attempts == 2


def contract_expired_lease_at_limit_goes_dead(q: ContractQueue, advance: Advance) -> None:
    q.enqueue(new_job())
    job = _claim(q)
    advance(601)
    assert q.claim("w2") is None
    stored = q.get(job.id)
    assert stored is not None and stored.status == "dead"
    assert stored.last_error == "lease vencido"


CONTRACTS: list[tuple[Callable[[ContractQueue, Advance], None], QueueSettings]] = [
    (contract_enqueue_is_idempotent, QueueSettings()),
    (contract_claim_marks_running_and_counts, QueueSettings()),
    (contract_ack_finishes, QueueSettings()),
    (contract_fail_backs_off_then_dead, QueueSettings(max_attempts=3)),
    (contract_fail_truncates_error, QueueSettings()),
    (contract_release_does_not_count_and_respects_available_at, QueueSettings()),
    (contract_expired_lease_is_reclaimed, QueueSettings(max_attempts=3)),
    (contract_expired_lease_at_limit_goes_dead, QueueSettings(max_attempts=1)),
]
