"""Worker do modo online (design, seções 5.3, 10 e 11).

Pega jobs da fila, coleta log e diff no GitHub, diagnostica dentro da cota diária
compartilhada, salva o resultado e, com `publish = "comment"`, publica um único
comentário no commit. Cada passo é idempotente: um retry não repete trabalho salvo.
"""

import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from types import FrameType

import psycopg

from incident_copilot.config import Settings
from incident_copilot.diagnosis.graph import DiagnosisResult, DiagnosisStatus
from incident_copilot.llm.client import RemoteRateLimited
from incident_copilot.llm.limits import DailyLimitReached, RateLimiter
from incident_copilot.llm.types import CallRecord
from incident_copilot.online.collect import CollectedFailure, NotAFailure, collect_failure
from incident_copilot.online.github import (
    CollectError,
    ForbiddenRequest,
    GitHubCommentWriter,
    GitHubReader,
)
from incident_copilot.online.publish import publish_once
from incident_copilot.online.queue import Job, JobQueue
from incident_copilot.online.store import (
    DiagnosisRecord,
    DiagnosisRepo,
    DuplicateDiagnosis,
    LostOwnership,
    record_from_result,
)

DiagnoseFn = Callable[[str, str], DiagnosisResult]  # (log, diff) -> resultado; diff "" se log_only

NOT_A_FAILURE_NOTE = "tentativa sem falha"
MAX_QUOTA_SLEEP_SECONDS = 600.0
MAX_DB_BACKOFF_SECONDS = 60.0
MAX_EXCEPTION_CHARS = 500
WORKER_THREAD_NAME = "incident-copilot-worker"
PUBLISHABLE = {DiagnosisStatus.OK.value, DiagnosisStatus.UNVERIFIED.value}

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def next_utc_midnight(now: datetime) -> datetime:
    """Início do próximo dia UTC (sempre depois de `now`)."""
    today = now.astimezone(UTC).date()
    return datetime(today.year, today.month, today.day, tzinfo=UTC) + timedelta(days=1)


def _quota_note(records: list[CallRecord]) -> str:
    """Resumo das chamadas feitas antes de a cota diária acabar (vai para `last_error`)."""
    prefix = "cota diária atingida; chamadas parciais:"
    if not records:
        return f"{prefix} nenhuma"
    calls = ", ".join(f"{r.model} {r.status}" for r in records)
    tokens_in = sum(r.prompt_tokens or 0 for r in records)
    tokens_out = sum(r.completion_tokens or 0 for r in records)
    latency = round(sum(r.latency_ms for r in records))
    return (
        f"{prefix} {len(records)} ({calls}), {tokens_in} tokens de entrada,"
        f" {tokens_out} de saída, {latency} ms"
    )


def _describe(exc: BaseException) -> str:
    """`Classe: mensagem`, com a mensagem truncada (vai para `last_error`)."""
    return f"{type(exc).__name__}: {str(exc)[:MAX_EXCEPTION_CHARS]}"


class Worker:
    def __init__(
        self,
        *,
        queue: JobQueue,
        repo_store: DiagnosisRepo,
        reader: GitHubReader,
        writer: GitHubCommentWriter | None,
        diagnose_fn: DiagnoseFn,
        limiter: RateLimiter,
        settings: Settings,
        worker_id: str,
        comment_author: str | None = None,
        clock: Callable[[], datetime] = _utc_now,
        sleep: Callable[[float], object] = time.sleep,
    ) -> None:
        self._publishing = settings.online.publish == "comment"
        if self._publishing and writer is None:
            raise ValueError("publish = 'comment' exige writer")
        if self._publishing and not comment_author:
            # Login da conta dos tokens: só comentários dela contam como marcador.
            raise ValueError("publish = 'comment' exige comment_author")
        self._queue = queue
        self._repo_store = repo_store
        self._reader = reader
        self._writer = writer
        self._diagnose_fn = diagnose_fn
        self._limiter = limiter
        self._settings = settings
        self._worker_id = worker_id
        self._comment_author = comment_author or ""
        self._clock = clock
        self._sleep = sleep
        self._current: Job | None = None
        self._no_room = False

    # --- laço -------------------------------------------------------------------------

    def run(self, stop: threading.Event) -> None:
        """Processa jobs até `stop`; o job em andamento sempre termina seu passo atual."""
        poll = self._settings.queue.poll_interval_seconds
        db_wait = poll
        while not stop.is_set():
            try:
                took = self.process_one()
            except psycopg.OperationalError as exc:
                # Só o tipo do erro: a mensagem do libpq pode citar host e usuário.
                logger.warning(
                    "banco indisponível (%s); nova tentativa em %ss", type(exc).__name__, db_wait
                )
                self._sleep(db_wait)
                db_wait = min(db_wait * 2, MAX_DB_BACKOFF_SECONDS)
                continue
            except Exception:
                # Nunca derruba o laço; o lease devolve o job a outro worker.
                logger.exception("erro inesperado no worker")
                self._sleep(poll)
                continue
            db_wait = poll
            if took:
                continue
            if self._no_room:
                now = self._clock()
                until_midnight = (next_utc_midnight(now) - now).total_seconds()
                self._sleep(min(until_midnight, MAX_QUOTA_SLEEP_SECONDS))
            else:
                self._sleep(poll)

    def release_current(self) -> None:
        """Devolve o job em andamento para `pending`, disponível já (desligamento)."""
        job = self._current
        if job is not None:
            logger.warning("desligando: devolvendo o job %s à fila", job.id)
            self._queue.release(job.id, available_at=self._clock())

    # --- um job -----------------------------------------------------------------------

    def process_one(self) -> bool:
        """Processa no máximo um job; devolve True se pegou um."""
        self._no_room = not self._limiter.has_room(self._settings.diagnosis.max_calls_per_failure)
        if self._no_room:
            return False
        job = self._queue.claim(self._worker_id)
        if job is None:
            return False
        self._current = job
        try:
            self._handle(job)
        except psycopg.OperationalError:
            raise  # banco fora: o `run` espera com backoff e o lease devolve o job
        except Exception as exc:
            logger.exception("erro inesperado no job %s", job.id)
            self._queue.fail(job.id, _describe(exc))
        finally:
            self._current = None
        return True

    def _handle(self, job: Job) -> None:
        existing = self._repo_store.for_job(job.id)
        if existing is not None:
            self._resume(job, existing)
            return
        try:
            failure = collect_failure(
                self._reader,
                job.repo,
                job.run_id,
                job.run_attempt,
                max_diff_bytes=self._settings.online.max_diff_bytes,
            )
        except NotAFailure:
            self._queue.ack(job.id, note=NOT_A_FAILURE_NOTE)
            return
        except CollectError as exc:
            self._queue.fail(job.id, _describe(exc))
            return
        result = self._diagnose(job, failure)
        if result is None:
            return
        self._save_and_publish(job, failure, result)

    def _diagnose(self, job: Job, failure: CollectedFailure) -> DiagnosisResult | None:
        """Roda o grafo; em erro já devolve o job à fila (release ou fail) e devolve None."""
        try:
            result = self._diagnose_fn(failure.log, failure.diff or "")
        except DailyLimitReached as exc:
            # O grafo roda inteiro no dia seguinte; as chamadas parciais ficam no job.
            logger.warning("cota diária esgotada no job %s: %s", job.id, exc)
            self._queue.release(
                job.id,
                available_at=next_utc_midnight(self._clock()),
                note=_quota_note(exc.call_records),
            )
            return None
        except RemoteRateLimited as exc:
            logger.warning("429 do provedor no job %s: %s", job.id, exc)
            retry = timedelta(seconds=self._settings.queue.rate_limited_retry_seconds)
            self._queue.release(job.id, available_at=self._clock() + retry)
            return None
        except Exception as exc:
            logger.warning("diagnóstico do job %s falhou: %s", job.id, type(exc).__name__)
            self._queue.fail(job.id, _describe(exc))
            return None
        if result.status == DiagnosisStatus.LLM_ERROR:
            self._queue.fail(job.id, f"llm_error: {result.reason or 'sem detalhe'}")
            return None
        return result

    def _save_and_publish(
        self, job: Job, failure: CollectedFailure, result: DiagnosisResult
    ) -> None:
        record = record_from_result(job, failure, result, configured_model=self._settings.llm.model)
        publish = self._publishing and record.status in PUBLISHABLE
        try:
            diagnosis_id = self._repo_store.save(record, attempts=job.attempts, ack=not publish)
        except LostOwnership:
            logger.warning("job %s mudou de dono antes de salvar; descartando", job.id)
            self._queue.forget(job.id)
            return
        except DuplicateDiagnosis:
            existing = self._repo_store.for_job(job.id)
            assert existing is not None
            self._resume(job, existing)
            return
        if not publish:
            self._queue.forget(job.id)  # o save já fez o ack na mesma transação
            return
        self._publish(job, record.model_copy(update={"id": diagnosis_id}), failure.paths)

    def _resume(self, job: Job, record: DiagnosisRecord) -> None:
        """O diagnóstico já está salvo: só falta publicar (sem gastar LLM) e dar ack."""
        if not (self._publishing and record.status in PUBLISHABLE and record.comment_id is None):
            self._queue.ack(job.id)
            return
        try:
            paths = self._reader.tree_paths(job.repo, job.head_sha)
        except CollectError as exc:
            self._queue.fail(job.id, _describe(exc))
            return
        self._publish(job, record, paths)

    def _publish(self, job: Job, record: DiagnosisRecord, paths: frozenset[str]) -> None:
        assert self._writer is not None
        if record.repo not in self._settings.online.allowed_repos:
            # Defesa em profundidade: o writer aceita qualquer repo com formato válido. O job
            # falha (com retry, sem gastar LLM): voltar o repo à lista e reiniciar publica.
            logger.warning("job %s: repositório fora de allowed_repos; publicação recusada", job.id)
            self._queue.fail(job.id, "publicação recusada: repositório fora de allowed_repos")
            return
        try:
            outcome = publish_once(
                record,
                paths=paths,
                reader=self._reader,
                writer=self._writer,
                repo_store=self._repo_store,
                author=self._comment_author,
            )
        except (CollectError, ForbiddenRequest, ValueError) as exc:
            # ValueError: o comentário recusou repo ou SHA fora do formato esperado.
            self._queue.fail(job.id, _describe(exc))
            return
        logger.info("job %s: publicação %s", job.id, outcome)
        self._queue.ack(job.id)


# --- desligamento ---------------------------------------------------------------------


def make_signal_handler(
    stop: threading.Event, force: threading.Event
) -> Callable[[int, FrameType | None], None]:
    """Primeiro sinal: para de pegar jobs. Segundo: desiste da espera e libera o job."""

    def handler(signum: int, frame: FrameType | None) -> None:
        if stop.is_set():
            force.set()
        else:
            stop.set()

    return handler


def supervise(
    worker: Worker,
    stop: threading.Event,
    force: threading.Event,
    *,
    grace: float,
    tick: float = 0.5,
) -> int:
    """Roda o worker numa thread e espera com `join(timeout)`.

    Depois de `stop`, espera o job atual por até `grace` segundos (ou até `force`);
    se ele não terminar, devolve-o à fila com `release(job, now)`. Devolve 0, ou 1
    se a thread do worker terminou sem que `stop` tivesse sido pedido.
    """
    thread = threading.Thread(target=worker.run, args=(stop,), name=WORKER_THREAD_NAME, daemon=True)
    thread.start()
    while thread.is_alive() and not stop.is_set():
        thread.join(tick)
    if not stop.is_set():
        logger.error("a thread do worker terminou sem pedido de parada")
        return 1
    deadline = time.monotonic() + grace
    while thread.is_alive() and not force.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        thread.join(min(tick, remaining))
    if thread.is_alive():
        worker.release_current()
    return 0
