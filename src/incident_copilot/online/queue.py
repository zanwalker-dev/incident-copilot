"""Fila de jobs de diagnóstico (design, seção 5.2): Postgres e memória."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from incident_copilot.online.settings import QueueSettings

MAX_ERROR_CHARS = 2_000
LEASE_EXPIRED_ERROR = "lease vencido"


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
    def ack(self, job_id: int) -> None: ...
    def fail(self, job_id: int, error: str) -> None: ...
    def release(self, job_id: int, available_at: datetime) -> None: ...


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
                        ELSE now() + make_interval(secs => %(delay)s) END,
    lease_until = NULL,
    updated_at = now()
WHERE id = %(id)s
"""


class PostgresJobQueue:
    def __init__(self, pool: ConnectionPool, settings: QueueSettings) -> None:
        self._pool = pool
        self._settings = settings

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
        return Job.model_validate(row) if row else None

    def ack(self, job_id: int) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "UPDATE jobs SET status = 'done', lease_until = NULL, updated_at = now()"
                " WHERE id = %s",
                (job_id,),
            )

    def fail(self, job_id: int, error: str) -> None:
        with self._pool.connection() as conn, conn.transaction():
            row = conn.execute("SELECT attempts FROM jobs WHERE id = %s", (job_id,)).fetchone()
            if row is None:
                return
            delay = backoff(row[0], self._settings.backoff_seconds).total_seconds()
            conn.execute(_FAIL, {"id": job_id, "error": error[:MAX_ERROR_CHARS], "delay": delay})

    def release(self, job_id: int, available_at: datetime) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "UPDATE jobs SET attempts = attempts - 1, status = 'pending',"
                " available_at = %s, lease_until = NULL, updated_at = now() WHERE id = %s",
                (available_at, job_id),
            )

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


class InMemoryJobQueue:
    """Mesmo contrato da fila Postgres, para testes e uso local; não é thread-safe."""

    def __init__(self, settings: QueueSettings, clock: Callable[[], datetime]) -> None:
        self._settings = settings
        self._clock = clock
        self._records: dict[int, _Record] = {}
        self._next_id = 1

    def now(self) -> datetime:
        return self._clock()

    def enqueue(self, job: NewJob) -> bool:
        key = (job.repo, job.run_id, job.run_attempt)
        if any(
            (r.job.repo, r.job.run_id, r.job.run_attempt) == key for r in self._records.values()
        ):
            return False
        stored = Job(
            **job.model_dump(),
            id=self._next_id,
            status="pending",
            attempts=0,
            max_attempts=self._settings.max_attempts,
            available_at=self._clock(),
            last_error=None,
        )
        self._records[stored.id] = _Record(stored)
        self._next_id += 1
        return True

    def claim(self, worker_id: str) -> Job | None:
        now = self._clock()
        for record in self._records.values():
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
            for r in self._records.values()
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
        return record.job

    def ack(self, job_id: int) -> None:
        record = self._records[job_id]
        record.job = record.job.model_copy(update={"status": "done"})
        record.lease_until = None

    def fail(self, job_id: int, error: str) -> None:
        record = self._records[job_id]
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

    def release(self, job_id: int, available_at: datetime) -> None:
        record = self._records[job_id]
        record.job = record.job.model_copy(
            update={
                "attempts": record.job.attempts - 1,
                "status": "pending",
                "available_at": available_at,
            }
        )
        record.lease_until = None

    def get(self, job_id: int) -> Job | None:
        record = self._records.get(job_id)
        return record.job if record else None
