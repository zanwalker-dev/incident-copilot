"""Receptor do webhook do GitHub (design, seção 5.1).

Só valida a assinatura, filtra e enfileira. Não chama GitHub, LLM nem diagnóstico.
O conteúdo do corpo é dado: nunca vai para o log, e o segredo também não.
"""

import hashlib
import hmac
import json
import logging
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Annotated, Any, Protocol

from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.responses import JSONResponse

from incident_copilot.online.github import CollectError, RunAttempt
from incident_copilot.online.queue import JobQueue, NewJob
from incident_copilot.online.settings import OnlineSettings

logger = logging.getLogger(__name__)

SIGNATURE_PREFIX = "sha256="


class FailedRunSource(Protocol):
    """O que a recuperação precisa do leitor do GitHub (`GitHubReader` satisfaz)."""

    def failed_runs_since(self, repo: str, since: datetime) -> list[RunAttempt]: ...


def verify_signature(secret: str, body: bytes, header: str | None) -> bool:
    """Compara `sha256=<hex>` com o HMAC do corpo bruto, em tempo constante."""
    if not secret or not header:
        return False
    expected = SIGNATURE_PREFIX + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), header.encode())


def parse_event(event: str, payload: dict[str, Any], allowed: Sequence[str]) -> NewJob | None:
    """Devolve o job de uma falha concluída em repositório permitido; `None` se ignorada.

    Levanta `ValueError` se o evento for de falha mas faltarem campos ou tiverem tipo errado.
    """
    if event != "workflow_run":
        return None
    try:
        action = payload["action"]
        run = payload["workflow_run"]
        conclusion = run["conclusion"]
        full_name = payload["repository"]["full_name"]
        if action != "completed" or conclusion != "failure":
            return None
        run_id, run_attempt, head_sha = run["id"], run["run_attempt"], run["head_sha"]
    except (KeyError, TypeError) as exc:
        raise ValueError("campos obrigatórios ausentes no evento") from exc
    if not isinstance(full_name, str):
        raise ValueError("repositório inválido")
    canonical = next((r for r in allowed if r.casefold() == full_name.casefold()), None)
    if canonical is None:
        return None
    try:
        return NewJob(
            repo=canonical,
            run_id=run_id,
            run_attempt=run_attempt,
            head_sha=head_sha,
            source="webhook",
        )
    except ValueError as exc:  # pydantic.ValidationError herda de ValueError
        raise ValueError("campos do evento com tipo inválido") from exc


async def _raw_body(request: Request) -> bytes:
    """Entrega o corpo bruto (necessário para o HMAC); a leitura é a única parte assíncrona."""
    return await request.body()


def create_app(*, queue: JobQueue, secret: str, settings: OnlineSettings) -> FastAPI:
    app = FastAPI(title="incident-copilot webhook", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    # `def` síncrono: o FastAPI o roda no threadpool, onde o psycopg síncrono é seguro.
    @app.post("/webhook")
    def webhook(
        body: Annotated[bytes, Depends(_raw_body)],
        x_hub_signature_256: Annotated[str | None, Header()] = None,
        x_github_event: Annotated[str, Header()] = "",
        x_github_delivery: Annotated[str | None, Header()] = None,
    ) -> Response:
        if not verify_signature(secret, body, x_hub_signature_256):
            return Response(status_code=401)
        if x_github_event == "ping":
            return Response(status_code=200)
        try:
            payload = json.loads(body)
            if not isinstance(payload, dict):
                raise ValueError("corpo não é um objeto")
            job = parse_event(x_github_event, payload, settings.allowed_repos)
        except ValueError:  # JSON inválido também (JSONDecodeError herda de ValueError)
            return Response(status_code=400)
        if job is None:
            return Response(status_code=204)
        inserted = queue.enqueue(job.model_copy(update={"delivery_id": x_github_delivery}))
        return JSONResponse({"enqueued": inserted}, status_code=202)

    return app


def recover(
    reader: FailedRunSource, queue: JobQueue, settings: OnlineSettings, *, now: datetime
) -> int:
    """Enfileira as falhas recentes que o webhook pode ter perdido; devolve quantos jobs criou.

    Nunca levanta `CollectError`: a falha de um repositório é registrada e os demais seguem.
    """
    since = now - timedelta(hours=settings.recovery_window_hours)
    created = 0
    for repo in settings.allowed_repos:
        try:
            runs = reader.failed_runs_since(repo, since)
        except CollectError as exc:
            logger.warning("recuperação de %s falhou: %s", repo, exc)
            continue
        for run in runs:
            job = NewJob(
                repo=repo,
                run_id=run.run_id,
                run_attempt=run.run_attempt,
                head_sha=run.head_sha,
                source="recovery",
            )
            if queue.enqueue(job):
                created += 1
    logger.info("recuperação: %d job(s) criado(s)", created)
    return created
