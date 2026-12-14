import psycopg
import pytest
from psycopg_pool import ConnectionPool
from queue_contract import new_job
from store_support import make_record

from incident_copilot.online.queue import PostgresJobQueue
from incident_copilot.online.settings import QueueSettings
from incident_copilot.online.store import (
    DuplicateDiagnosis,
    LostOwnership,
    PostgresDiagnosisRepo,
)


def _setup(
    pool: ConnectionPool, run_id: int = 1
) -> tuple[PostgresJobQueue, PostgresDiagnosisRepo, int]:
    queue = PostgresJobQueue(pool, QueueSettings())
    queue.enqueue(new_job(run_id=run_id))
    job = queue.claim("w")
    assert job is not None
    return queue, PostgresDiagnosisRepo(pool), job.id


def _count(pool: ConnectionPool) -> int:
    with pool.connection() as conn:
        row = conn.execute("SELECT count(*) FROM diagnoses").fetchone()
    assert row is not None
    return int(row[0])


def _status(pool: ConnectionPool, job_id: int) -> str:
    with pool.connection() as conn:
        row = conn.execute("SELECT status FROM jobs WHERE id = %s", (job_id,)).fetchone()
    assert row is not None
    return str(row[0])


def test_list_and_get_roundtrip(db_pool: ConnectionPool) -> None:
    queue, repo, first = _setup(db_pool, 1)
    queue.enqueue(new_job(run_id=2))
    second_job = queue.claim("w")
    assert second_job is not None
    saved = make_record(first, condition="log_and_diff")
    id1 = repo.save(saved, attempts=1, ack=False)
    id2 = repo.save(make_record(second_job.id, with_diagnosis=False), attempts=1, ack=False)
    assert [r.id for r in repo.list()] == [id2, id1]
    assert [r.id for r in repo.list(limit=1)] == [id2]
    got = repo.get(id1)
    assert got is not None and got.created_at is not None
    assert got.model_copy(update={"id": None, "created_at": None}) == saved.model_copy(
        update={"job_id": first}
    )
    assert repo.for_job(first) == got
    assert repo.get(999) is None and repo.for_job(999) is None
    empty = repo.get(id2)
    assert empty is not None and empty.diagnosis is None and empty.reason == "falhou"
    repo.mark_published(id1, 7, "http://c")
    published = repo.get(id1)
    assert published is not None and published.comment_id == 7
    assert published.comment_url == "http://c" and published.published_at is not None


def test_save_with_ack_marks_job_done(db_pool: ConnectionPool) -> None:
    _, repo, job_id = _setup(db_pool)
    repo.save(make_record(job_id), attempts=1, ack=True)
    assert _status(db_pool, job_id) == "done"


def test_save_with_ack_is_atomic(db_pool: ConnectionPool) -> None:
    _, repo, job_id = _setup(db_pool)
    with db_pool.connection() as conn:
        conn.execute(
            "CREATE FUNCTION boom() RETURNS trigger LANGUAGE plpgsql AS"
            " $$ BEGIN RAISE EXCEPTION 'falha forçada'; END $$"
        )
        conn.execute(
            "CREATE TRIGGER no_done BEFORE UPDATE ON jobs FOR EACH ROW"
            " WHEN (NEW.status = 'done') EXECUTE FUNCTION boom()"
        )
    with pytest.raises(psycopg.Error):
        repo.save(make_record(job_id), attempts=1, ack=True)
    assert _count(db_pool) == 0
    assert _status(db_pool, job_id) == "running"


def test_save_twice_for_same_job_fails(db_pool: ConnectionPool) -> None:
    _, repo, job_id = _setup(db_pool)
    repo.save(make_record(job_id), attempts=1, ack=False)
    with pytest.raises(DuplicateDiagnosis):
        repo.save(make_record(job_id), attempts=1, ack=False)
    assert _count(db_pool) == 1


def test_save_requires_ownership(db_pool: ConnectionPool) -> None:
    queue, repo, job_id = _setup(db_pool, 1)
    with pytest.raises(LostOwnership):
        repo.save(make_record(job_id), attempts=2, ack=True)  # outra tentativa
    queue.ack(job_id)
    with pytest.raises(LostOwnership):
        repo.save(make_record(job_id), attempts=1, ack=True)  # done
    queue.enqueue(new_job(run_id=2))  # pending
    with pytest.raises(LostOwnership):
        repo.save(make_record(2), attempts=1, ack=True)
    claimed = queue.claim("w")
    assert claimed is not None and claimed.id == 2
    queue.fail(2, "x")
    queue.fail(2, "x")  # sem posse: nada
    with db_pool.connection() as conn:
        conn.execute("UPDATE jobs SET status = 'dead' WHERE id = 2")
    with pytest.raises(LostOwnership):
        repo.save(make_record(2), attempts=1, ack=True)  # dead
    assert _count(db_pool) == 0
