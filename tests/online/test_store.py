from datetime import UTC, datetime

import pytest
from store_support import call, make_failure, make_job, make_record, make_result

from incident_copilot.online.queue import InMemoryJobQueue, NewJob
from incident_copilot.online.settings import QueueSettings
from incident_copilot.online.store import (
    DiagnosisRecord,
    DuplicateDiagnosis,
    InMemoryDiagnosisRepo,
    LostOwnership,
    record_from_result,
)


def _queue() -> InMemoryJobQueue:
    return InMemoryJobQueue(QueueSettings(), lambda: datetime(2026, 1, 1, tzinfo=UTC))


def _claimed(queue: InMemoryJobQueue, run_id: int = 10) -> int:
    queue.enqueue(
        NewJob(repo="o/r", run_id=run_id, run_attempt=2, head_sha="abc", source="webhook")
    )
    job = queue.claim("w")
    assert job is not None
    return job.id


def test_record_from_result_sums_and_actual_model() -> None:
    record = record_from_result(make_job(), make_failure(), make_result(), configured_model="cfg")
    assert record.model == "B"
    assert (record.input_tokens, record.output_tokens, record.latency_ms) == (100, 50, 1210)
    assert record.condition == "log_only" and record.prompt_version
    assert record.run_attempt == 2 and record.head_sha == "abc"


def test_record_without_ok_call_uses_configured_model() -> None:
    result = make_result().model_copy(
        update={"call_records": [call("error", "A", None, None, 1.4)]}
    )
    record = record_from_result(make_job(), make_failure(), result, configured_model="cfg")
    assert record.model == "cfg" and record.latency_ms == 1


def test_record_has_no_log_or_diff_fields() -> None:
    fields = set(DiagnosisRecord.model_fields)
    assert not fields & {"log", "diff", "request"}
    record = make_record(condition="log_and_diff")
    assert "LOG SECRETO" not in record.model_dump_json()


def test_save_roundtrip_list_get_for_job_and_publish() -> None:
    queue = _queue()
    repo = InMemoryDiagnosisRepo(queue)
    first = _claimed(queue, 10)
    second = _claimed(queue, 11)
    id1 = repo.save(make_record(first), attempts=1, ack=False)
    id2 = repo.save(make_record(second), attempts=1, ack=False)
    assert [r.id for r in repo.list()] == [id2, id1]
    assert [r.id for r in repo.list(limit=1)] == [id2]
    got = repo.get(id1)
    assert got is not None and got.diagnosis is not None and got.created_at is not None
    assert repo.for_job(first) == got
    assert repo.get(999) is None and repo.for_job(999) is None
    repo.mark_published(id1, 7, "http://c")
    published = repo.get(id1)
    assert published is not None and published.comment_id == 7 and published.published_at


def test_save_with_ack_marks_job_done() -> None:
    queue = _queue()
    repo = InMemoryDiagnosisRepo(queue)
    job_id = _claimed(queue)
    repo.save(make_record(job_id), attempts=1, ack=True)
    stored = queue.get(job_id)
    assert stored is not None and stored.status == "done"


def test_save_twice_for_same_job_fails() -> None:
    queue = _queue()
    repo = InMemoryDiagnosisRepo(queue)
    job_id = _claimed(queue)
    repo.save(make_record(job_id), attempts=1, ack=False)
    with pytest.raises(DuplicateDiagnosis):
        repo.save(make_record(job_id), attempts=1, ack=False)
    assert len(repo.list()) == 1


def test_save_requires_ownership() -> None:
    queue = _queue()
    repo = InMemoryDiagnosisRepo(queue)
    pending = queue.enqueue(
        NewJob(repo="o/r", run_id=1, run_attempt=1, head_sha="a", source="webhook")
    )
    assert pending
    with pytest.raises(LostOwnership):
        repo.save(make_record(1), attempts=1, ack=True)  # pending
    queue.claim("w")
    with pytest.raises(LostOwnership):
        repo.save(make_record(1), attempts=2, ack=True)  # outra tentativa
    queue.ack(1)
    with pytest.raises(LostOwnership):
        repo.save(make_record(1), attempts=1, ack=True)  # done
    queue.enqueue(NewJob(repo="o/r", run_id=2, run_attempt=1, head_sha="a", source="webhook"))
    queue.claim("w")
    queue._store.records[2].job = queue._store.records[2].job.model_copy(update={"status": "dead"})
    with pytest.raises(LostOwnership):
        repo.save(make_record(2), attempts=1, ack=True)  # dead
    assert repo.list() == []
