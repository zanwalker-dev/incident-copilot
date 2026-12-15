"""Testes do worker: fila e registro em memória, GitHub em MockTransport, LLM falso."""

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from logging_support import saved_log_levels
from store_support import make_result
from typer.testing import CliRunner
from worker_support import CONFIG, REPO, SHA, Handler, github_handler, settings

from incident_copilot import cli
from incident_copilot.diagnosis.graph import DiagnosisResult, DiagnosisStatus
from incident_copilot.llm.client import RemoteRateLimited, ReplayMiss
from incident_copilot.llm.limits import DailyLimitReached, RateLimiter
from incident_copilot.online.github import ForbiddenRequest, GitHubCommentWriter, GitHubReader
from incident_copilot.online.queue import InMemoryJobQueue, Job, NewJob
from incident_copilot.online.store import (
    DiagnosisRecord,
    DuplicateDiagnosis,
    InMemoryDiagnosisRepo,
)
from incident_copilot.online.worker import (
    Worker,
    make_signal_handler,
    next_utc_midnight,
    supervise,
)

START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
BOT = "incident-bot"  # conta dona dos dois tokens

restore_logging = pytest.fixture(saved_log_levels, name="restore_logging")


@dataclass
class CommitApi:
    """Comentários do commit: lista e cria; `fail_next` falha o próximo POST."""

    fail_next: int = 0
    posts: list[str] = field(default_factory=list)
    existing: list[dict[str, Any]] = field(default_factory=list)
    methods: list[str] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.methods.append(request.method)
        if request.url.path != f"/repos/{REPO}/commits/{SHA}/comments":
            return httpx.Response(404)
        if request.method == "GET":
            return httpx.Response(200, json=self.existing)
        if self.fail_next:
            self.fail_next -= 1
            return httpx.Response(500)
        self.posts.append(request.content.decode())
        body = {"id": 99, "html_url": "https://github.com/o/r#c99", "user": {"login": BOT}}
        return httpx.Response(201, json=body)


DiagnoseFn = Callable[[str, str], DiagnosisResult]


class Harness:
    def _read(self, request: httpx.Request) -> httpx.Response:
        """Leitura: comentários do commit vêm da API falsa; o resto, do handler do teste."""
        if request.url.path.endswith("/comments"):
            return self.commit_api(request)
        return self._github(request)

    def __init__(
        self,
        tmp_path: Path,
        diagnose_fn: DiagnoseFn,
        *,
        publish: str = "off",
        handler: Handler | None = None,
        per_day: int = 50,
        sleep: Callable[[float], object] | None = None,
        allowed_repos: list[str] | None = None,
    ) -> None:
        self.now = START
        self.cfg = settings(publish, allowed_repos=allowed_repos)
        self.queue = InMemoryJobQueue(self.cfg.queue, lambda: self.now)
        self.repo = InMemoryDiagnosisRepo(self.queue)
        self.commit_api = CommitApi()
        self._github = handler or github_handler()
        self.sleeps: list[float] = []
        self.calls: list[tuple[str, str]] = []

        def counting(log: str, diff: str) -> DiagnosisResult:
            self.calls.append((log, diff))
            return diagnose_fn(log, diff)

        writer = (
            GitHubCommentWriter("ghs_c", transport=httpx.MockTransport(self.commit_api))
            if publish == "comment"
            else None
        )
        self.worker = Worker(
            queue=self.queue,
            repo_store=self.repo,
            reader=GitHubReader("ghs_r", transport=httpx.MockTransport(self._read)),
            writer=writer,
            diagnose_fn=counting,
            limiter=RateLimiter(
                tmp_path / "limits.json",
                per_minute=20,
                per_day=per_day,
                clock=lambda: self.now,
            ),
            settings=self.cfg,
            worker_id="w1",
            comment_author=BOT if publish == "comment" else None,
            clock=lambda: self.now,
            sleep=sleep or self.sleeps.append,
        )
        self.queue.enqueue(
            NewJob(repo=REPO, run_id=10, run_attempt=1, head_sha=SHA, source="webhook")
        )

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)

    def job(self) -> Job:
        job = self.queue.get(1)
        assert job is not None
        return job


def ok(log: str, diff: str) -> DiagnosisResult:
    return make_result()


def with_status(status: DiagnosisStatus) -> DiagnoseFn:
    def fn(log: str, diff: str) -> DiagnosisResult:
        return make_result().model_copy(update={"status": status})

    return fn


def raising(exc: Exception) -> DiagnoseFn:
    def fn(log: str, diff: str) -> DiagnosisResult:
        raise exc

    return fn


def test_happy_path_saves_and_acks_without_publishing(tmp_path: Path) -> None:
    h = Harness(tmp_path, ok)
    assert h.worker.process_one() is True
    assert h.job().status == "done"
    record = h.repo.for_job(1)
    assert record is not None and record.status == "ok"
    assert record.condition == "log_and_diff"
    assert h.calls[0][1] == "diff --git a/a.py b/a.py\n+x"
    assert "Failed job: ci" in h.calls[0][0]
    assert h.commit_api.posts == []
    assert h.worker.process_one() is False  # posse esquecida e fila vazia


def test_quota_without_room_does_not_claim(tmp_path: Path) -> None:
    h = Harness(tmp_path, ok, per_day=2)  # max_calls_per_failure = 3
    assert h.worker.process_one() is False
    assert h.job().status == "pending"
    assert h.job().attempts == 0
    assert h.calls == []


def test_quota_without_room_sleeps_until_midnight_at_most_ten_minutes(tmp_path: Path) -> None:
    stop = threading.Event()
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        stop.set()

    h = Harness(tmp_path, ok, per_day=2, sleep=sleep)
    h.worker.run(stop)
    assert sleeps == [600]
    h.now = datetime(2026, 1, 1, 23, 58, tzinfo=UTC)
    stop.clear()
    h.worker.run(stop)
    assert sleeps == [600, 120]


def test_daily_limit_mid_diagnosis_releases_until_midnight(tmp_path: Path) -> None:
    h = Harness(tmp_path, raising(DailyLimitReached("daily limit of 50 requests reached")))
    assert h.worker.process_one() is True
    job = h.job()
    assert job.status == "pending"
    assert job.attempts == 0
    assert job.available_at == next_utc_midnight(START)
    assert job.last_error == "cota diária atingida; chamadas parciais: nenhuma"
    assert h.repo.for_job(1) is None


def test_daily_limit_records_partial_calls_in_last_error(tmp_path: Path) -> None:
    partial = make_result().call_records  # 2 chamadas: 100 tokens de entrada, 50 de saída
    h = Harness(tmp_path, raising(DailyLimitReached("limite", call_records=partial)))
    assert h.worker.process_one() is True
    job = h.job()
    assert job.status == "pending" and job.attempts == 0
    assert job.last_error == (
        "cota diária atingida; chamadas parciais: 2 (A error, B ok),"
        " 100 tokens de entrada, 50 de saída, 1210 ms"
    )


def test_remote_429_releases_for_ten_minutes(tmp_path: Path) -> None:
    h = Harness(tmp_path, raising(RemoteRateLimited("HTTP 429")))
    assert h.worker.process_one() is True
    job = h.job()
    assert job.status == "pending"
    assert job.attempts == 0
    assert job.available_at == START + timedelta(seconds=600)


def test_llm_error_fails_with_retry_then_dead(tmp_path: Path) -> None:
    h = Harness(tmp_path, with_status(DiagnosisStatus.LLM_ERROR))
    for _ in range(3):
        assert h.worker.process_one() is True
        h.advance(10_000)
    job = h.job()
    assert job.status == "dead"
    assert job.attempts == 3
    assert job.last_error is not None and "llm_error" in job.last_error
    assert h.repo.for_job(1) is None
    assert len(h.calls) == 3


def test_unexpected_diagnose_exception_fails_without_crashing(tmp_path: Path) -> None:
    h = Harness(tmp_path, raising(ReplayMiss("no recording for models ['m']")))
    assert h.worker.process_one() is True
    job = h.job()
    assert job.status == "pending"
    assert job.last_error == "ReplayMiss: no recording for models ['m']"


def test_collect_error_fails(tmp_path: Path) -> None:
    h = Harness(tmp_path, ok, handler=github_handler(log_status=404))
    assert h.worker.process_one() is True
    job = h.job()
    assert job.status == "pending"
    assert job.attempts == 1
    assert job.last_error is not None
    assert job.last_error.startswith("CollectError:")
    assert "log do job" in job.last_error
    assert h.calls == []


def test_not_a_failure_acks_with_note(tmp_path: Path) -> None:
    h = Harness(tmp_path, ok, handler=github_handler(conclusion="success"))
    assert h.worker.process_one() is True
    job = h.job()
    assert job.status == "done"
    assert job.last_error == "tentativa sem falha"
    assert h.calls == []
    assert h.repo.for_job(1) is None


def test_publishes_comment_then_acks(tmp_path: Path) -> None:
    h = Harness(tmp_path, ok, publish="comment")
    assert h.worker.process_one() is True
    assert h.job().status == "done"
    assert len(h.commit_api.posts) == 1
    record = h.repo.for_job(1)
    assert record is not None and record.comment_id == 99


def test_forbidden_request_fails_job_without_catch_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = Harness(tmp_path, ok, publish="comment")

    def refuse(*args: object, **kwargs: object) -> tuple[int, str]:
        raise ForbiddenRequest("requisição fora da lista de permissão: POST")

    monkeypatch.setattr(GitHubCommentWriter, "create_commit_comment", refuse)
    assert h.worker.process_one() is True
    job = h.job()
    assert job.status == "pending"
    assert job.last_error == "ForbiddenRequest: requisição fora da lista de permissão: POST"
    assert h.commit_api.posts == []
    assert len(h.calls) == 1


def test_uppercase_head_sha_fails_publication_and_sends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from incident_copilot.online import worker as worker_module
    from incident_copilot.online.publish import publish_once

    h = Harness(tmp_path, ok, publish="comment")
    real = publish_once

    def upper(record: DiagnosisRecord, **kwargs: Any) -> object:
        return real(record.model_copy(update={"head_sha": SHA.upper()}), **kwargs)

    monkeypatch.setattr(worker_module, "publish_once", upper)
    monkeypatch.setattr(GitHubReader, "list_commit_comments", lambda self, repo, sha: [])
    assert h.worker.process_one() is True
    job = h.job()
    assert job.status == "pending"
    assert job.last_error is not None and job.last_error.startswith("ValueError")
    assert h.commit_api.posts == []
    assert len(h.calls) == 1


def test_retry_after_publish_error_does_not_call_llm_again(tmp_path: Path) -> None:
    h = Harness(tmp_path, ok, publish="comment")
    h.commit_api.fail_next = 1
    assert h.worker.process_one() is True
    job = h.job()
    assert job.status == "pending"
    assert job.last_error is not None and job.last_error.startswith("CollectError:")
    assert h.commit_api.posts == []
    h.advance(60)
    assert h.worker.process_one() is True
    assert h.job().status == "done"
    assert len(h.calls) == 1
    assert len(h.commit_api.posts) == 1
    record = h.repo.for_job(1)
    assert record is not None and record.comment_id == 99


def test_invalid_output_is_final_and_not_published(tmp_path: Path) -> None:
    h = Harness(tmp_path, with_status(DiagnosisStatus.INVALID_OUTPUT), publish="comment")
    assert h.worker.process_one() is True
    assert h.job().status == "done"
    record = h.repo.for_job(1)
    assert record is not None and record.status == "invalid_output"
    assert h.commit_api.posts == []


def test_lost_ownership_on_save_leaves_job_to_new_owner(tmp_path: Path) -> None:
    holder: list[Harness] = []

    def slow(log: str, diff: str) -> DiagnosisResult:
        h = holder[0]
        h.advance(601)  # lease vence durante o diagnóstico
        assert h.queue.sibling().claim("w2") is not None
        return make_result()

    h = Harness(tmp_path, slow)
    holder.append(h)
    assert h.worker.process_one() is True
    job = h.job()
    assert job.status == "running" and job.attempts == 2
    assert h.repo.for_job(1) is None


def test_unexpected_error_after_claim_fails_job(tmp_path: Path) -> None:
    h = Harness(tmp_path, ok)

    def broken(job_id: int) -> None:
        raise RuntimeError("estado inesperado")

    h.repo.for_job = broken  # type: ignore[method-assign]
    assert h.worker.process_one() is True
    job = h.job()
    assert job.status == "pending" and job.attempts == 1
    assert job.last_error == "RuntimeError: estado inesperado"


def test_duplicate_diagnosis_resumes_to_publish_once_then_acks(tmp_path: Path) -> None:
    h = Harness(tmp_path, ok, publish="comment")
    real_save = h.repo.save

    def racing_save(record: DiagnosisRecord, *, attempts: int, ack: bool) -> int:
        real_save(record, attempts=attempts, ack=False)  # outro caminho salvou antes
        raise DuplicateDiagnosis(record.job_id)

    h.repo.save = racing_save  # type: ignore[method-assign]
    assert h.worker.process_one() is True
    assert h.job().status == "done"
    assert len(h.commit_api.posts) == 1
    record = h.repo.for_job(1)
    assert record is not None and record.comment_id == 99
    assert len(h.calls) == 1


@pytest.mark.parametrize(("login", "posted"), [("outra-conta", 1), (BOT, 0)])
def test_marker_counts_only_from_comment_author(tmp_path: Path, login: str, posted: int) -> None:
    from incident_copilot.online.comment import marker

    h = Harness(tmp_path, ok, publish="comment")
    body = f"diagnóstico\n{marker(10, 1)}"
    h.commit_api.existing = [
        {"id": 7, "html_url": "https://x/7", "body": body, "user": {"login": login}}
    ]
    assert h.worker.process_one() is True
    assert h.job().status == "done"
    assert len(h.commit_api.posts) == posted
    record = h.repo.for_job(1)
    assert record is not None
    assert record.comment_id == (99 if posted else 7)


def test_worker_requires_comment_author_to_publish(tmp_path: Path) -> None:
    cfg = settings("comment")
    queue = InMemoryJobQueue(cfg.queue, lambda: START)
    with pytest.raises(ValueError, match="comment_author"):
        Worker(
            queue=queue,
            repo_store=InMemoryDiagnosisRepo(queue),
            reader=GitHubReader("t", transport=httpx.MockTransport(github_handler())),
            writer=GitHubCommentWriter("c", transport=httpx.MockTransport(github_handler())),
            diagnose_fn=ok,
            limiter=RateLimiter(tmp_path / "l.json", per_minute=1, per_day=1),
            settings=cfg,
            worker_id="w1",
        )


def test_publish_refused_for_repo_outside_allowlist(tmp_path: Path) -> None:
    # Defesa em profundidade: só o webhook e a recuperação filtram hoje; o writer não.
    h = Harness(tmp_path, ok, publish="comment", allowed_repos=["outro/repo"])
    assert h.worker.process_one() is True
    job = h.job()
    assert job.status == "pending"
    assert job.last_error is not None and "allowed_repos" in job.last_error
    assert h.commit_api.methods == []  # nem a busca do marcador nem o POST
    record = h.repo.for_job(1)
    assert record is not None and record.comment_id is None  # o diagnóstico fica salvo
    assert len(h.calls) == 1


def test_db_down_on_claim_backs_off_and_continues(tmp_path: Path) -> None:
    stop = threading.Event()
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) >= 3:
            stop.set()

    h = Harness(tmp_path, ok, sleep=sleep)
    real_claim = h.queue.claim
    failures = [psycopg.OperationalError("down"), psycopg.OperationalError("down")]

    def flaky_claim(worker_id: str) -> Job | None:
        if failures:
            raise failures.pop(0)
        return real_claim(worker_id)

    h.queue.claim = flaky_claim  # type: ignore[method-assign]
    h.worker.run(stop)
    assert sleeps == [5, 10, 5]
    assert h.job().status == "done"


def _wait_worker_thread() -> None:
    for thread in threading.enumerate():
        if thread.name == "incident-copilot-worker":
            thread.join(5)


def _blocking(started: threading.Event, unblock: threading.Event) -> DiagnoseFn:
    def fn(log: str, diff: str) -> DiagnosisResult:
        started.set()
        unblock.wait(5)
        return make_result()

    return fn


def _supervise_in_background(
    h: Harness, stop: threading.Event, force: threading.Event, grace: float
) -> threading.Thread:
    thread = threading.Thread(
        target=supervise, args=(h.worker, stop, force), kwargs={"grace": grace, "tick": 0.01}
    )
    thread.start()
    return thread


def test_sigterm_releases_job_after_grace(tmp_path: Path) -> None:
    started, unblock = threading.Event(), threading.Event()
    stop, force = threading.Event(), threading.Event()
    h = Harness(tmp_path, _blocking(started, unblock), sleep=lambda s: stop.wait(s))
    supervisor = _supervise_in_background(h, stop, force, 0.1)
    assert started.wait(5)
    stop.set()
    supervisor.join(5)
    assert not supervisor.is_alive()
    job = h.job()
    assert job.status == "pending"
    assert job.attempts == 0
    assert job.available_at == START
    unblock.set()
    _wait_worker_thread()
    assert h.repo.for_job(1) is None  # o save perdeu a posse
    assert h.job().status == "pending"


def test_second_signal_releases_without_waiting_grace(tmp_path: Path) -> None:
    started, unblock = threading.Event(), threading.Event()
    stop, force = threading.Event(), threading.Event()
    h = Harness(tmp_path, _blocking(started, unblock), sleep=lambda s: stop.wait(s))
    supervisor = _supervise_in_background(h, stop, force, 30)
    assert started.wait(5)
    handler = make_signal_handler(stop, force)
    handler(15, None)
    handler(15, None)
    assert stop.is_set() and force.is_set()
    supervisor.join(5)
    assert not supervisor.is_alive()
    assert h.job().status == "pending" and h.job().attempts == 0
    unblock.set()
    _wait_worker_thread()


def test_job_finishing_within_grace_is_acked(tmp_path: Path) -> None:
    started, unblock = threading.Event(), threading.Event()
    stop, force = threading.Event(), threading.Event()
    h = Harness(tmp_path, _blocking(started, unblock), sleep=lambda s: stop.wait(s))
    supervisor = _supervise_in_background(h, stop, force, 5)
    assert started.wait(5)
    stop.set()
    unblock.set()
    supervisor.join(5)
    assert not supervisor.is_alive()
    _wait_worker_thread()
    assert h.job().status == "done"
    assert h.repo.for_job(1) is not None


def test_supervise_reports_worker_that_died_without_stop(tmp_path: Path) -> None:
    h = Harness(tmp_path, ok)
    h.worker.run = lambda stop: None  # type: ignore[method-assign]
    stop, force = threading.Event(), threading.Event()
    assert supervise(h.worker, stop, force, grace=1, tick=0.01) == 1


def test_supervise_returns_zero_after_clean_stop(tmp_path: Path) -> None:
    stop, force = threading.Event(), threading.Event()
    h = Harness(tmp_path, ok, sleep=lambda s: stop.wait(s))
    stop.set()
    assert supervise(h.worker, stop, force, grace=1, tick=0.01) == 0


def test_next_utc_midnight() -> None:
    assert next_utc_midnight(datetime(2026, 1, 1, 12, 0, tzinfo=UTC)) == datetime(
        2026, 1, 2, tzinfo=UTC
    )
    assert next_utc_midnight(datetime(2026, 1, 1, tzinfo=UTC)) == datetime(2026, 1, 2, tzinfo=UTC)
    bahia = datetime(2026, 12, 31, 22, 0, tzinfo=UTC).astimezone()
    assert next_utc_midnight(bahia) == datetime(2027, 1, 1, tzinfo=UTC)


def test_worker_requires_writer_to_publish(tmp_path: Path) -> None:
    cfg = settings("comment")
    queue = InMemoryJobQueue(cfg.queue, lambda: START)
    with pytest.raises(ValueError, match="writer"):
        Worker(
            queue=queue,
            repo_store=InMemoryDiagnosisRepo(queue),
            reader=GitHubReader("t", transport=httpx.MockTransport(github_handler())),
            writer=None,
            diagnose_fn=ok,
            limiter=RateLimiter(tmp_path / "l.json", per_minute=1, per_day=1),
            settings=cfg,
            worker_id="w1",
        )


# --- CLI `incident-copilot worker` ---------------------------------------------------

COMMENT_TOKEN = "ghs_comment_secret_value"


@pytest.fixture
def live_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Ambiente de subida em live com publicação; devolve o TOML a usar."""
    for name, value in {
        "INCIDENT_COPILOT_LLM_MODE": "live",
        "OPENROUTER_API_KEY": "sk-or-teste",
        "DATABASE_URL": "postgresql://u:p@localhost:1/db",
        "GITHUB_READ_TOKEN": "ghs_read_secret_value",
        "GITHUB_COMMENT_TOKEN": COMMENT_TOKEN,
    }.items():
        monkeypatch.setenv(name, value)
    # Sem rede: a subida com publicação descobre o login da conta por GET /user.
    monkeypatch.setattr(GitHubReader, "authenticated_login", lambda self: BOT)
    text = CONFIG.read_text(encoding="utf-8")
    text = text.replace('publish = "off"', 'publish = "comment"')
    config = tmp_path / "incident-copilot.toml"
    config.write_text(text, encoding="utf-8")
    return config


def test_cli_worker_requires_live_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INCIDENT_COPILOT_LLM_MODE", raising=False)
    result = CliRunner().invoke(cli.app, ["worker", "--config", str(CONFIG)])
    assert result.exit_code == 2
    assert "live" in result.output


def test_cli_worker_refuses_pending_migrations(
    monkeypatch: pytest.MonkeyPatch, live_env: Path
) -> None:
    class FakePool:
        closed = False

        @contextmanager
        def connection(self) -> Iterator[object]:
            yield object()

        def close(self) -> None:
            self.closed = True

    pool = FakePool()
    monkeypatch.setattr(cli, "make_pool", lambda url: pool)
    monkeypatch.setattr(cli, "pending_migrations", lambda conn: ["0002_diagnoses"])
    result = CliRunner().invoke(cli.app, ["worker", "--config", str(live_env)])
    assert result.exit_code == 2
    assert "0002_diagnoses" in result.output
    assert pool.closed


class _OpenPool:
    """Pool falso: só serve para `pending_migrations` (trocado nos testes) e `close`."""

    closed = False

    @contextmanager
    def connection(self) -> Iterator[object]:
        yield object()

    def close(self) -> None:
        self.closed = True


def test_cli_worker_db_error_on_migration_check_exits_1(
    monkeypatch: pytest.MonkeyPatch, live_env: Path
) -> None:
    pool = _OpenPool()
    monkeypatch.setattr(cli, "make_pool", lambda url: pool)

    def down(conn: object) -> list[str]:
        raise psycopg.OperationalError("host secreto-db recusou")

    monkeypatch.setattr(cli, "pending_migrations", down)
    result = CliRunner().invoke(cli.app, ["worker", "--config", str(live_env)])
    assert result.exit_code == 1
    assert "OperationalError" in result.output
    assert "secreto-db" not in result.output
    assert pool.closed


def test_cli_worker_exits_1_when_worker_dies(
    monkeypatch: pytest.MonkeyPatch, live_env: Path, tmp_path: Path
) -> None:
    import signal

    pool = _OpenPool()
    monkeypatch.setattr(cli, "make_pool", lambda url: pool)
    monkeypatch.setattr(cli, "pending_migrations", lambda conn: [])
    monkeypatch.setattr(cli, "supervise", lambda *args, **kwargs: 1)
    monkeypatch.chdir(tmp_path)  # o state_dir do limitador fica no tmp
    before = signal.getsignal(signal.SIGINT)
    result = CliRunner().invoke(cli.app, ["worker", "--config", str(live_env)])
    assert result.exit_code == 1
    assert "worker terminou inesperadamente" in result.output
    assert pool.closed
    assert signal.getsignal(signal.SIGINT) is before  # handlers restaurados


def test_cli_worker_configures_logging(
    monkeypatch: pytest.MonkeyPatch, live_env: Path, tmp_path: Path, restore_logging: None
) -> None:
    levels: dict[str, int] = {}

    def fake_supervise(*args: object, **kwargs: object) -> int:
        # Já configurado antes de o worker começar a fazer requisições.
        levels.update({n: logging.getLogger(n).level for n in ("httpx", "httpcore")})
        return 0

    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.NOTSET)
    monkeypatch.setattr(cli, "make_pool", lambda url: _OpenPool())
    monkeypatch.setattr(cli, "pending_migrations", lambda conn: [])
    monkeypatch.setattr(cli, "supervise", fake_supervise)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli.app, ["worker", "--config", str(live_env)])
    assert result.exit_code == 0
    assert levels == {"httpx": logging.WARNING, "httpcore": logging.WARNING}


def test_cli_worker_reads_config_from_env_var(
    monkeypatch: pytest.MonkeyPatch, live_env: Path
) -> None:
    # live_env aponta para um TOML com publish = "comment"; o padrão do repositório é "off".
    monkeypatch.delenv("GITHUB_COMMENT_TOKEN")
    monkeypatch.setenv("INCIDENT_COPILOT_CONFIG", str(live_env))
    result = CliRunner().invoke(cli.app, ["worker"])
    assert result.exit_code == 2
    assert "GITHUB_COMMENT_TOKEN" in result.output


@pytest.mark.parametrize("command", ["worker", "serve"])
def test_cli_missing_config_exits_2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str
) -> None:
    missing = tmp_path / "nao-existe.toml"
    monkeypatch.setenv("INCIDENT_COPILOT_CONFIG", str(missing))
    result = CliRunner().invoke(cli.app, [command])
    assert result.exit_code == 2
    assert "configuração não encontrado" in result.output
    assert str(missing) in result.output
    assert "Traceback" not in result.output


@pytest.mark.parametrize("command", ["worker", "serve"])
def test_cli_config_directory_exits_2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str
) -> None:
    # O Docker cria um diretório quando a origem do bind mount não existe.
    directory = tmp_path / "incident-copilot.toml"
    directory.mkdir()
    monkeypatch.setenv("INCIDENT_COPILOT_CONFIG", str(directory))
    result = CliRunner().invoke(cli.app, [command])
    assert result.exit_code == 2
    assert "é um diretório" in result.output
    assert "Traceback" not in result.output


def test_cli_worker_prints_config_path(
    monkeypatch: pytest.MonkeyPatch, live_env: Path, tmp_path: Path
) -> None:
    monkeypatch.setattr(cli, "make_pool", lambda url: _OpenPool())
    monkeypatch.setattr(cli, "pending_migrations", lambda conn: [])
    monkeypatch.setattr(cli, "supervise", lambda *args, **kwargs: 0)
    monkeypatch.setattr(cli, "configure_logging", lambda: None)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli.app, ["worker", "--config", str(live_env)])
    assert result.exit_code == 0, result.output
    assert f"worker no ar (config: {live_env}, publicação: comment)" in result.output


def test_cli_worker_exits_2_when_login_lookup_fails(
    monkeypatch: pytest.MonkeyPatch, live_env: Path, tmp_path: Path
) -> None:
    from incident_copilot.online.github import CollectError

    pool = _OpenPool()
    monkeypatch.setattr(cli, "make_pool", lambda url: pool)
    monkeypatch.setattr(cli, "pending_migrations", lambda conn: [])
    started: list[object] = []

    def fake_supervise(*args: object, **kwargs: object) -> int:
        started.append(args)
        return 0

    monkeypatch.setattr(cli, "supervise", fake_supervise)

    def refuse(self: GitHubReader) -> str:
        raise CollectError("GitHub respondeu 401 em /user")

    monkeypatch.setattr(GitHubReader, "authenticated_login", refuse)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli.app, ["worker", "--config", str(live_env)])
    assert result.exit_code == 2
    assert "GET /user" in result.output and "401" in result.output
    assert COMMENT_TOKEN not in result.output and "ghs_read_secret_value" not in result.output
    assert started == []
    assert pool.closed


def test_cli_worker_passes_login_to_worker(
    monkeypatch: pytest.MonkeyPatch, live_env: Path, tmp_path: Path
) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(cli, "make_pool", lambda url: _OpenPool())
    monkeypatch.setattr(cli, "pending_migrations", lambda conn: [])
    monkeypatch.setattr(cli, "configure_logging", lambda: None)

    def fake_supervise(worker: Worker, *args: Any, **kwargs: Any) -> int:
        seen["author"] = worker._comment_author
        return 0

    monkeypatch.setattr(cli, "supervise", fake_supervise)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli.app, ["worker", "--config", str(live_env)])
    assert result.exit_code == 0, result.output
    assert seen["author"] == BOT
