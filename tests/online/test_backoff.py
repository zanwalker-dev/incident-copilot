from datetime import timedelta

from incident_copilot.online.queue import backoff


def test_backoff_schedule() -> None:
    schedule = [60, 300, 1500]
    assert backoff(1, schedule) == timedelta(seconds=60)
    assert backoff(2, schedule) == timedelta(seconds=300)
    assert backoff(3, schedule) == timedelta(seconds=1500)
    assert backoff(4, schedule) == timedelta(seconds=1500)
