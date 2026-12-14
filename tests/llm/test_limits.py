import json
import multiprocessing
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from incident_copilot.llm.limits import DailyLimitReached, RateLimiter

BAHIA = timezone(timedelta(hours=-3))


class FakeClock:
    """Relógio falso cujo sleep avança o tempo."""

    def __init__(self, now: datetime) -> None:
        self.now = now
        self.sleeps: list[float] = []

    def __call__(self) -> datetime:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += timedelta(seconds=seconds)


def make_limiter(
    path: Path, clock: FakeClock, *, per_minute: int = 20, per_day: int = 50
) -> RateLimiter:
    return RateLimiter(path, per_minute=per_minute, per_day=per_day, clock=clock, sleep=clock.sleep)


def test_blocks_after_daily_limit(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 10, 12, 0, tzinfo=UTC))
    limiter = make_limiter(tmp_path / "state.json", clock, per_minute=1000)
    for _ in range(50):
        limiter.acquire()
    with pytest.raises(DailyLimitReached):
        limiter.acquire()
    assert limiter.used_today() == 50


def test_count_persists_across_instances(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "state.json"
    clock = FakeClock(datetime(2026, 12, 10, 12, 0, tzinfo=UTC))
    limiter = make_limiter(path, clock, per_minute=1000)
    for _ in range(30):
        limiter.acquire()
    assert make_limiter(path, clock, per_minute=1000).used_today() == 30


def test_resets_on_new_utc_day(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"day": "2026-12-09", "count": 42, "recent": []}))
    clock = FakeClock(datetime(2026, 12, 10, 0, 5, tzinfo=UTC))
    limiter = make_limiter(path, clock)
    assert limiter.used_today() == 0
    limiter.acquire()
    assert limiter.used_today() == 1


def test_day_boundary_is_utc(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    clock = FakeClock(datetime(2026, 12, 10, 22, 30, tzinfo=BAHIA))
    limiter = make_limiter(path, clock)
    limiter.acquire()
    clock.now = datetime(2026, 12, 11, 0, 30, tzinfo=BAHIA)
    limiter.acquire()
    assert limiter.used_today() == 2
    assert json.loads(path.read_text())["day"] == "2026-12-11"


def test_sleeps_when_minute_window_full(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 10, 12, 0, tzinfo=UTC))
    limiter = make_limiter(tmp_path / "state.json", clock)
    for _ in range(20):
        limiter.acquire()
    assert clock.sleeps == []
    limiter.acquire()
    assert len(clock.sleeps) == 1
    assert clock.sleeps[0] == pytest.approx(60, abs=1)
    assert limiter.used_today() == 21


def test_corrupted_state_starts_fresh(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text("{not json")
    clock = FakeClock(datetime(2026, 12, 10, 12, 0, tzinfo=UTC))
    limiter = make_limiter(path, clock)
    assert limiter.used_today() == 0
    limiter.acquire()
    assert limiter.used_today() == 1


def test_wrong_shape_state_starts_fresh(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"day": "2026-12-10", "count": "many", "recent": 3}))
    clock = FakeClock(datetime(2026, 12, 10, 12, 0, tzinfo=UTC))
    assert make_limiter(path, clock).used_today() == 0


def test_naive_clock_is_rejected(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 10, 12, 0))
    with pytest.raises(ValueError):
        make_limiter(tmp_path / "state.json", clock).acquire()


def test_has_room(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 10, 12, 0, tzinfo=UTC))
    limiter = make_limiter(tmp_path / "state.json", clock, per_minute=1000, per_day=5)
    for _ in range(3):
        limiter.acquire()
    assert limiter.has_room(2) is True
    assert limiter.has_room(3) is False


def _acquire_many(path: str, times: int, barrier: Any) -> None:
    limiter = RateLimiter(Path(path), per_minute=1_000_000, per_day=1_000_000)
    barrier.wait(timeout=30)  # todos começam juntos, para forçar a disputa
    for _ in range(times):
        limiter.acquire()


def test_acquire_is_atomic_across_processes(tmp_path: Path) -> None:
    path = tmp_path / "limits.json"
    ctx = multiprocessing.get_context("spawn")
    barrier = ctx.Barrier(4)
    procs = [ctx.Process(target=_acquire_many, args=(str(path), 200, barrier)) for _ in range(4)]
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(timeout=60)
        assert proc.exitcode == 0
    assert RateLimiter(path, per_minute=1_000_000, per_day=1_000_000).used_today() == 800
