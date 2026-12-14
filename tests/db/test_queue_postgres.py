import threading

import pytest
from psycopg_pool import ConnectionPool
from queue_contract import CONTRACTS, new_job

from incident_copilot.online.queue import PostgresJobQueue
from incident_copilot.online.settings import QueueSettings


@pytest.mark.parametrize(
    ("contract", "settings"), CONTRACTS, ids=[c.__name__ for c, _ in CONTRACTS]
)
def test_contract(contract, settings: QueueSettings, db_pool: ConnectionPool) -> None:  # type: ignore[no-untyped-def]
    queue = PostgresJobQueue(db_pool, settings)

    def advance(seconds: float) -> None:
        with db_pool.connection() as conn:
            conn.execute(
                "UPDATE jobs SET available_at = available_at - make_interval(secs => %(s)s),"
                " lease_until = lease_until - make_interval(secs => %(s)s)",
                {"s": seconds},
            )

    contract(queue, advance)


def test_concurrent_claims_never_share_a_job(db_pool: ConnectionPool) -> None:
    queue = PostgresJobQueue(db_pool, QueueSettings())
    for run_id in range(20):
        queue.enqueue(new_job(run_id=run_id))
    claimed: list[list[int]] = [[], []]
    errors: list[BaseException] = []

    def worker(index: int) -> None:
        try:
            while (job := queue.claim(f"w{index}")) is not None:
                claimed[index].append(job.id)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert set(claimed[0]).isdisjoint(claimed[1])
    assert len(claimed[0]) + len(claimed[1]) == 20
