"""Receptor do webhook do GitHub (design, seção 5.1).

Só valida a assinatura, filtra e enfileira. Não chama GitHub, LLM nem diagnóstico.
O conteúdo do corpo é dado: nunca vai para o log, e o segredo também não.
"""

import hashlib
import hmac
import json
import logging
import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Annotated, Any, Protocol

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from incident_copilot.online.github import CollectError, RunAttempt
from incident_copilot.online.queue import JobQueue, NewJob
from incident_copilot.online.settings import OnlineSettings

logger = logging.getLogger(__name__)

SIGNATURE_PREFIX = "sha256="
# Teto do corpo (o GitHub limita os payloads a 25 MB); checado antes do HMAC.
MAX_WEBHOOK_BYTES = 25 * 1024 * 1024
MAX_INT64 = 2**63 - 1
_SHA_RE = re.compile(r"[0-9a-f]{40}")


class FailedRunSource(Protocol):
    """O que a recuperação precisa do leitor do GitHub (`GitHubReader` satisfaz)."""

    def failed_runs_since(self, repo: str, since: datetime) -> list[RunAttempt]: ...


def valid_run_fields(run_id: object, run_attempt: object, head_sha: object) -> bool:
    """Ids inteiros de verdade (não bool/str/float) em 1..2**63-1 e SHA de 40 hex minúsculos."""
    return (
        type(run_id) is int
        and 1 <= run_id <= MAX_INT64
        and type(run_attempt) is int
        and 1 <= run_attempt <= MAX_INT64
        and isinstance(head_sha, str)
        and _SHA_RE.fullmatch(head_sha) is not None
    )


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
    if not isinstance(full_name, str) or not valid_run_fields(run_id, run_attempt, head_sha):
        raise ValueError("campos do evento inválidos")
    canonical = next((r for r in allowed if r.casefold() == full_name.casefold()), None)
    if canonical is None:
        return None
    return NewJob(
        repo=canonical,
        run_id=run_id,
        run_attempt=run_attempt,
        head_sha=head_sha,
        source="webhook",
    )


async def _raw_body(request: Request) -> bytes:
    """Entrega o corpo bruto (necessário para o HMAC), com teto de tamanho (413).

    Checa o Content-Length e também conta os bytes lidos, pois o cabeçalho pode faltar ou mentir.
    """
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > MAX_WEBHOOK_BYTES:
        raise HTTPException(status_code=413)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_WEBHOOK_BYTES:
            raise HTTPException(status_code=413)
        chunks.append(chunk)
    return b"".join(chunks)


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
        except (ValueError, RecursionError):  # JSONDecodeError herda de ValueError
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
            if not valid_run_fields(run.run_id, run.run_attempt, run.head_sha):
                logger.warning("recuperação de %s: run com campos inválidos ignorado", repo)
                continue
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
