"""Testes de contrato da fila: o mesmo corpo roda no Postgres e na memória.

Cada função recebe `(queue, advance)`; `advance(seconds)` faz o tempo andar.
`CONTRACTS` pareia cada função com as configurações da fila que ela espera.
"""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Protocol

from incident_copilot.online.queue import Job, NewJob
from incident_copilot.online.settings import QueueSettings

Advance = Callable[[float], None]


class ContractQueue(Protocol):
    """A fila mais os acessos de inspeção usados só pelos testes.

    `sibling()` devolve outro manipulador sobre o mesmo armazém (um segundo worker).
    """

    def enqueue(self, job: NewJob) -> bool: ...
    def claim(self, worker_id: str) -> Job | None: ...
    def ack(self, job_id: int, note: str | None = None) -> None: ...
    def fail(self, job_id: int, error: str) -> None: ...
    def release(self, job_id: int, *, available_at: datetime, note: str | None = None) -> None: ...
    def forget(self, job_id: int) -> None: ...
    def get(self, job_id: int) -> Job | None: ...
    def now(self) -> datetime: ...
    def sibling(self) -> "ContractQueue": ...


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


def contract_ack_with_note_records_it(q: ContractQueue, advance: Advance) -> None:
    q.enqueue(new_job(run_id=1))
    q.enqueue(new_job(run_id=2))
    noted = _claim(q)
    q.ack(noted.id, note="tentativa sem falha")
    stored = q.get(noted.id)
    assert stored is not None and stored.status == "done"
    assert stored.last_error == "tentativa sem falha"
    plain = _claim(q)
    q.fail(plain.id, "erro anterior")
    advance(60)
    plain = _claim(q)
    q.ack(plain.id)  # sem nota: o último erro continua registrado
    stored = q.get(plain.id)
    assert stored is not None and stored.status == "done"
    assert stored.last_error == "erro anterior"


def contract_ack_note_is_truncated(q: ContractQueue, advance: Advance) -> None:
    q.enqueue(new_job())
    job = _claim(q)
    q.ack(job.id, note="y" * 5_000)
    stored = q.get(job.id)
    assert stored is not None and stored.last_error is not None
    assert len(stored.last_error) == 2_000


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
    q.release(job.id, available_at=now + timedelta(seconds=600))
    stored = q.get(job.id)
    assert stored is not None and stored.status == "pending" and stored.attempts == 0
    assert q.claim("w1") is None
    advance(600)
    job = _claim(q)
    assert job.attempts == 1


def contract_release_with_note_records_it(q: ContractQueue, advance: Advance) -> None:
    q.enqueue(new_job())
    job = _claim(q)
    q.fail(job.id, "erro anterior")
    advance(60)
    job = _claim(q)
    q.release(job.id, available_at=q.now())  # sem nota: o erro anterior fica
    stored = q.get(job.id)
    assert stored is not None and stored.last_error == "erro anterior"
    job = _claim(q)
    q.release(job.id, available_at=q.now(), note="z" * 5_000)
    stored = q.get(job.id)
    assert stored is not None and stored.status == "pending" and stored.attempts == 1
    assert stored.last_error == "z" * 2_000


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


def _steal_after_expiry(q: ContractQueue, advance: Advance) -> tuple[ContractQueue, Job, Job]:
    """Worker A pega, o lease vence, worker B repega. Devolve (B, job de A, job de B)."""
    q.enqueue(new_job())
    old = _claim(q)
    advance(601)
    other = q.sibling()
    new = other.claim("w2")
    assert new is not None and new.id == old.id and new.attempts == 2
    return other, old, new


def _assert_owned_by_new_worker(q: ContractQueue, job: Job) -> None:
    stored = q.get(job.id)
    assert stored is not None
    assert stored.status == "running" and stored.attempts == 2 and stored.last_error is None


def contract_stale_release_is_noop(q: ContractQueue, advance: Advance) -> None:
    other, old, new = _steal_after_expiry(q, advance)
    q.release(old.id, available_at=q.now())
    _assert_owned_by_new_worker(other, new)


def contract_stale_fail_is_noop(q: ContractQueue, advance: Advance) -> None:
    other, old, new = _steal_after_expiry(q, advance)
    q.fail(old.id, "tarde demais")
    _assert_owned_by_new_worker(other, new)


def contract_stale_ack_is_noop(q: ContractQueue, advance: Advance) -> None:
    other, old, new = _steal_after_expiry(q, advance)
    q.ack(old.id)
    _assert_owned_by_new_worker(other, new)


def contract_finished_job_ignores_ack_fail_release(q: ContractQueue, advance: Advance) -> None:
    q.enqueue(new_job(run_id=1))
    q.enqueue(new_job(run_id=2))
    done = _claim(q)
    q.ack(done.id)
    dead = _claim(q)
    q.fail(dead.id, "a")  # attempts 1: volta a pending
    for _ in range(2):
        advance(10_000)
        again = _claim(q)
        q.fail(again.id, "b")
    stored_dead = q.get(dead.id)
    assert stored_dead is not None and stored_dead.status == "dead"
    snapshots = {j: q.get(j) for j in (done.id, dead.id)}
    for job_id in (done.id, dead.id):
        q.ack(job_id)
        q.fail(job_id, "outra")
        q.release(job_id, available_at=q.now())
        assert q.get(job_id) == snapshots[job_id]


def contract_double_release_decrements_once(q: ContractQueue, advance: Advance) -> None:
    q.enqueue(new_job())
    job = _claim(q)
    q.release(job.id, available_at=q.now() + timedelta(seconds=600))
    q.release(job.id, available_at=q.now() + timedelta(seconds=600))
    stored = q.get(job.id)
    assert stored is not None and stored.attempts == 0 and stored.status == "pending"


def contract_unknown_job_id_is_noop(q: ContractQueue, advance: Advance) -> None:
    q.ack(999)
    q.fail(999, "x")
    q.release(999, available_at=q.now())
    assert q.get(999) is None


def contract_unclaimed_job_ignores_ack(q: ContractQueue, advance: Advance) -> None:
    q.enqueue(new_job())
    other = q.sibling()
    job = _claim(other)
    q.ack(job.id)  # esta fila nunca pegou o job
    stored = q.get(job.id)
    assert stored is not None and stored.status == "running"


def contract_forget_drops_ownership(q: ContractQueue, advance: Advance) -> None:
    q.enqueue(new_job())
    job = _claim(q)
    q.forget(job.id)
    q.ack(job.id)  # sem posse: não faz nada
    stored = q.get(job.id)
    assert stored is not None and stored.status == "running"
    q.forget(999)  # id desconhecido não falha


CONTRACTS: list[tuple[Callable[[ContractQueue, Advance], None], QueueSettings]] = [
    (contract_enqueue_is_idempotent, QueueSettings()),
    (contract_claim_marks_running_and_counts, QueueSettings()),
    (contract_ack_finishes, QueueSettings()),
    (contract_ack_with_note_records_it, QueueSettings()),
    (contract_ack_note_is_truncated, QueueSettings()),
    (contract_fail_backs_off_then_dead, QueueSettings(max_attempts=3)),
    (contract_fail_truncates_error, QueueSettings()),
    (contract_release_does_not_count_and_respects_available_at, QueueSettings()),
    (contract_release_with_note_records_it, QueueSettings()),
    (contract_expired_lease_is_reclaimed, QueueSettings(max_attempts=3)),
    (contract_expired_lease_at_limit_goes_dead, QueueSettings(max_attempts=1)),
    (contract_stale_release_is_noop, QueueSettings()),
    (contract_stale_fail_is_noop, QueueSettings()),
    (contract_stale_ack_is_noop, QueueSettings()),
    (contract_finished_job_ignores_ack_fail_release, QueueSettings(max_attempts=3)),
    (contract_double_release_decrements_once, QueueSettings()),
    (contract_unknown_job_id_is_noop, QueueSettings()),
    (contract_unclaimed_job_ignores_ack, QueueSettings()),
    (contract_forget_drops_ownership, QueueSettings()),
]
