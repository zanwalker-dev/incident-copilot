"""Fila de jobs de diagnóstico (design, seção 5.2): Postgres e memória."""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal, Protocol

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from incident_copilot.online.settings import QueueSettings

MAX_ERROR_CHARS = 2_000
LEASE_EXPIRED_ERROR = "lease vencido"

logger = logging.getLogger(__name__)


class NewJob(BaseModel):
    repo: str
    run_id: int
    run_attempt: int
    head_sha: str
    source: Literal["webhook", "recovery"]
    delivery_id: str | None = None


class Job(NewJob):
    id: int
    status: Literal["pending", "running", "done", "dead"]
    attempts: int
    max_attempts: int
    available_at: datetime
    last_error: str | None


class JobQueue(Protocol):
    def enqueue(self, job: NewJob) -> bool: ...
    def claim(self, worker_id: str) -> Job | None: ...
    def ack(self, job_id: int, note: str | None = None) -> None: ...
    def fail(self, job_id: int, error: str) -> None: ...
    def release(self, job_id: int, *, available_at: datetime, note: str | None = None) -> None: ...
    def forget(self, job_id: int) -> None: ...


def _truncate(text: str | None) -> str | None:
    return None if text is None else text[:MAX_ERROR_CHARS]


def backoff(attempts: int, schedule: Sequence[int]) -> timedelta:
    """Espera após a `attempts`-ésima tentativa; além do fim, repete o último valor."""
    index = min(max(attempts, 1), len(schedule)) - 1
    return timedelta(seconds=schedule[index])


_ENQUEUE = """
INSERT INTO jobs (repo, run_id, run_attempt, head_sha, source, delivery_id, max_attempts)
VALUES (%(repo)s, %(run_id)s, %(run_attempt)s, %(head_sha)s, %(source)s, %(delivery_id)s,
        %(max_attempts)s)
ON CONFLICT (repo, run_id, run_attempt) DO NOTHING
"""

_MARK_DEAD = """
UPDATE jobs SET status = 'dead', last_error = %(error)s, updated_at = now()
WHERE status = 'running' AND lease_until < now() AND attempts >= max_attempts
"""

_CLAIM = """
UPDATE jobs SET status = 'running', claimed_at = now(),
               lease_until = now() + make_interval(secs => %(lease)s),
               attempts = attempts + 1, worker_id = %(worker)s, updated_at = now()
WHERE id = (
  SELECT id FROM jobs
  WHERE (status = 'pending' AND available_at <= now())
     OR (status = 'running' AND lease_until < now())
  ORDER BY available_at, id
  FOR UPDATE SKIP LOCKED
  LIMIT 1)
RETURNING *
"""

_FAIL = """
UPDATE jobs SET
    last_error = %(error)s,
    status = CASE WHEN attempts >= max_attempts THEN 'dead' ELSE 'pending' END,
    available_at = CASE WHEN attempts >= max_attempts THEN available_at
        ELSE now() + make_interval(
            secs => (%(schedule)s::int[])[
                LEAST(GREATEST(attempts, 1), cardinality(%(schedule)s::int[]))]
        ) END,
    lease_until = NULL,
    updated_at = now()
WHERE id = %(id)s AND status = 'running' AND attempts = %(token)s
"""

_ACK = """
UPDATE jobs SET status = 'done', lease_until = NULL, last_error = COALESCE(%s, last_error),
               updated_at = now()
WHERE id = %s AND status = 'running' AND attempts = %s
"""

_RELEASE = """
UPDATE jobs SET attempts = attempts - 1, status = 'pending', available_at = %s,
               last_error = COALESCE(%s, last_error), lease_until = NULL, updated_at = now()
WHERE id = %s AND status = 'running' AND attempts = %s
"""


class PostgresJobQueue:
    def __init__(self, pool: ConnectionPool, settings: QueueSettings) -> None:
        self._pool = pool
        self._settings = settings
        # job_id -> attempts no claim: o valor identifica esta posse (cada claim o incrementa).
        self._claimed: dict[int, int] = {}

    def sibling(self) -> "PostgresJobQueue":
        """Outro manipulador sobre o mesmo banco, como um segundo worker (testes)."""
        return PostgresJobQueue(self._pool, self._settings)

    def enqueue(self, job: NewJob) -> bool:
        params = {**job.model_dump(), "max_attempts": self._settings.max_attempts}
        with self._pool.connection() as conn:
            return conn.execute(_ENQUEUE, params).rowcount == 1

    def claim(self, worker_id: str) -> Job | None:
        with self._pool.connection() as conn, conn.transaction():
            conn.execute(_MARK_DEAD, {"error": LEASE_EXPIRED_ERROR})
            cur = conn.cursor(row_factory=dict_row)
            cur.execute(_CLAIM, {"lease": self._settings.lease_seconds, "worker": worker_id})
            row = cur.fetchone()
        if row is None:
            return None
        job = Job.model_validate(row)
        self._claimed[job.id] = job.attempts
        return job

    def _take_token(self, job_id: int, action: str) -> int | None:
        token = self._claimed.pop(job_id, None)
        if token is None:
            logger.warning("%s ignorado: job %s não foi pego por esta fila", action, job_id)
        return token

    def _warn_if_stale(self, rowcount: int, job_id: int, action: str) -> None:
        if rowcount == 0:
            logger.warning("%s ignorado: job %s mudou de dono ou já terminou", action, job_id)

    def ack(self, job_id: int, note: str | None = None) -> None:
        """Marca `done`; a nota opcional (ex.: "tentativa sem falha") vai para `last_error`."""
        token = self._take_token(job_id, "ack")
        if token is None:
            return
        params = (_truncate(note), job_id, token)
        with self._pool.connection() as conn:
            self._warn_if_stale(conn.execute(_ACK, params).rowcount, job_id, "ack")

    def forget(self, job_id: int) -> None:
        """Descarta a posse deste job nesta fila, sem tocar no banco."""
        self._claimed.pop(job_id, None)

    def fail(self, job_id: int, error: str) -> None:
        token = self._take_token(job_id, "fail")
        if token is None:
            return
        params = {
            "id": job_id,
            "token": token,
            "error": error[:MAX_ERROR_CHARS],
            "schedule": list(self._settings.backoff_seconds),
        }
        with self._pool.connection() as conn:
            self._warn_if_stale(conn.execute(_FAIL, params).rowcount, job_id, "fail")

    def release(self, job_id: int, *, available_at: datetime, note: str | None = None) -> None:
        """Volta a `pending` sem contar tentativa; a nota opcional vai para `last_error`."""
        token = self._take_token(job_id, "release")
        if token is None:
            return
        params = (available_at, _truncate(note), job_id, token)
        with self._pool.connection() as conn:
            rowcount = conn.execute(_RELEASE, params).rowcount
        self._warn_if_stale(rowcount, job_id, "release")

    def get(self, job_id: int) -> Job | None:
        """Lê um job (usado em testes e diagnóstico)."""
        with self._pool.connection() as conn:
            cur = conn.cursor(row_factory=dict_row)
            row = cur.execute("SELECT * FROM jobs WHERE id = %s", (job_id,)).fetchone()
        return Job.model_validate(row) if row else None

    def now(self) -> datetime:
        with self._pool.connection() as conn:
            row = conn.execute("SELECT clock_timestamp()").fetchone()
        assert row is not None
        value: datetime = row[0]
        return value


@dataclass
class _Record:
    job: Job
    lease_until: datetime | None = None


@dataclass
class _Store:
    records: dict[int, _Record] = field(default_factory=dict)
    next_id: int = 1


class InMemoryJobQueue:
    """Mesmo contrato da fila Postgres, para testes e uso local; não é thread-safe."""

    def __init__(
        self,
        settings: QueueSettings,
        clock: Callable[[], datetime],
        *,
        _store: _Store | None = None,
    ) -> None:
        self._settings = settings
        self._clock = clock
        self._store = _store if _store is not None else _Store()
        self._claimed: dict[int, int] = {}  # job_id -> attempts no claim (token de posse)

    def sibling(self) -> "InMemoryJobQueue":
        """Outro manipulador sobre o mesmo armazém, como um segundo worker (testes)."""
        return InMemoryJobQueue(self._settings, self._clock, _store=self._store)

    def now(self) -> datetime:
        return self._clock()

    def enqueue(self, job: NewJob) -> bool:
        key = (job.repo, job.run_id, job.run_attempt)
        records = self._store.records
        if any((r.job.repo, r.job.run_id, r.job.run_attempt) == key for r in records.values()):
            return False
        stored = Job(
            **job.model_dump(),
            id=self._store.next_id,
            status="pending",
            attempts=0,
            max_attempts=self._settings.max_attempts,
            available_at=self._clock(),
            last_error=None,
        )
        records[stored.id] = _Record(stored)
        self._store.next_id += 1
        return True

    def claim(self, worker_id: str) -> Job | None:
        now = self._clock()
        records = self._store.records
        for record in records.values():
            job = record.job
            if (
                job.status == "running"
                and record.lease_until is not None
                and record.lease_until < now
                and job.attempts >= job.max_attempts
            ):
                record.job = job.model_copy(
                    update={"status": "dead", "last_error": LEASE_EXPIRED_ERROR}
                )
        candidates = [
            r
            for r in records.values()
            if (r.job.status == "pending" and r.job.available_at <= now)
            or (r.job.status == "running" and r.lease_until is not None and r.lease_until < now)
        ]
        if not candidates:
            return None
        record = min(candidates, key=lambda r: (r.job.available_at, r.job.id))
        record.job = record.job.model_copy(
            update={"status": "running", "attempts": record.job.attempts + 1}
        )
        record.lease_until = now + timedelta(seconds=self._settings.lease_seconds)
        self._claimed[record.job.id] = record.job.attempts
        return record.job

    def _owned(self, job_id: int, action: str) -> _Record | None:
        """Devolve o registro se esta fila ainda é a dona do job; senão, ignora."""
        token = self._claimed.pop(job_id, None)
        record = self._store.records.get(job_id)
        if token is None or record is None:
            logger.warning("%s ignorado: job %s não foi pego por esta fila", action, job_id)
            return None
        if record.job.status != "running" or record.job.attempts != token:
            logger.warning("%s ignorado: job %s mudou de dono ou já terminou", action, job_id)
            return None
        return record

    def ack(self, job_id: int, note: str | None = None) -> None:
        record = self._owned(job_id, "ack")
        if record is None:
            return
        update: dict[str, object] = {"status": "done"}
        if note is not None:
            update["last_error"] = _truncate(note)
        record.job = record.job.model_copy(update=update)
        record.lease_until = None

    def forget(self, job_id: int) -> None:
        """Descarta a posse deste job nesta fila, sem alterar o armazém."""
        self._claimed.pop(job_id, None)

    def mark_done_if_owned(self, job_id: int, attempts: int) -> bool:
        """Marca o job como done se ele está running nesta tentativa (sem usar o token)."""
        record = self._store.records.get(job_id)
        if record is None or record.job.status != "running" or record.job.attempts != attempts:
            return False
        record.job = record.job.model_copy(update={"status": "done"})
        record.lease_until = None
        return True

    def fail(self, job_id: int, error: str) -> None:
        record = self._owned(job_id, "fail")
        if record is None:
            return
        job = record.job
        update: dict[str, object] = {"last_error": error[:MAX_ERROR_CHARS]}
        if job.attempts >= job.max_attempts:
            update["status"] = "dead"
        else:
            update["status"] = "pending"
            update["available_at"] = self._clock() + backoff(
                job.attempts, self._settings.backoff_seconds
            )
        record.job = job.model_copy(update=update)
        record.lease_until = None

    def release(self, job_id: int, *, available_at: datetime, note: str | None = None) -> None:
        record = self._owned(job_id, "release")
        if record is None:
            return
        update: dict[str, object] = {
            "attempts": record.job.attempts - 1,
            "status": "pending",
            "available_at": available_at,
        }
        if note is not None:
            update["last_error"] = _truncate(note)
        record.job = record.job.model_copy(update=update)
        record.lease_until = None

    def get(self, job_id: int) -> Job | None:
        record = self._store.records.get(job_id)
        return record.job if record else None
