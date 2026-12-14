"""Leitura somente leitura da API REST do GitHub (design, seção 5.4)."""

import logging
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel

TIMEOUT_SECONDS = 30.0
API_VERSION = "2022-11-28"
PER_PAGE = 100

logger = logging.getLogger(__name__)


class CollectError(Exception):
    """Erro de coleta: o worker faz fail (com retry). Nunca carrega o token."""


class RunAttempt(BaseModel):
    repo: str
    run_id: int
    run_attempt: int
    head_sha: str
    conclusion: str | None
    created_at: datetime


class FailedJob(BaseModel):
    id: int
    name: str


class GitHubReader:
    def __init__(
        self,
        token: str,
        *,
        transport: httpx.BaseTransport | None = None,
        base_url: str = "https://api.github.com",
    ) -> None:
        self._transport = transport
        self._client = httpx.Client(
            transport=transport,
            base_url=base_url,
            follow_redirects=False,
            timeout=TIMEOUT_SECONDS,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": API_VERSION,
            },
        )

    def _send(self, client: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        try:
            return client.get(url, **kwargs)
        except httpx.TimeoutException:
            raise
        except httpx.HTTPError as error:
            # Só o tipo do erro: a mensagem original poderia ecoar cabeçalhos.
            raise CollectError(
                f"falha de rede ao chamar o GitHub ({type(error).__name__})"
            ) from None

    def _get_json(self, url: str, **kwargs: Any) -> Any:
        try:
            response = self._send(self._client, url, **kwargs)
        except httpx.TimeoutException:
            raise CollectError("tempo esgotado ao chamar o GitHub") from None
        if response.status_code != 200:
            raise CollectError(f"GitHub respondeu {response.status_code} em {response.url.path}")
        try:
            return response.json()
        except ValueError:
            raise CollectError("resposta do GitHub não é JSON válido") from None

    def _paginate(self, url: str, key: str, params: dict[str, str]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        next_url: str | None = url
        next_params: dict[str, str] | None = {**params, "per_page": str(PER_PAGE)}
        while next_url is not None:
            try:
                response = self._send(self._client, next_url, params=next_params)
            except httpx.TimeoutException:
                raise CollectError("tempo esgotado ao chamar o GitHub") from None
            if response.status_code != 200:
                raise CollectError(
                    f"GitHub respondeu {response.status_code} em {response.url.path}"
                )
            try:
                items.extend(response.json()[key])
            except (ValueError, KeyError, TypeError):
                raise CollectError("resposta do GitHub em formato inesperado") from None
            link = response.links.get("next")
            next_url = link["url"] if link else None
            next_params = None  # a URL do Link já traz a query completa
        return items

    @staticmethod
    def _run_attempt(repo: str, data: dict[str, Any]) -> RunAttempt:
        try:
            return RunAttempt(
                repo=repo,
                run_id=data["id"],
                run_attempt=data["run_attempt"],
                head_sha=data["head_sha"],
                conclusion=data.get("conclusion"),
                created_at=datetime.fromisoformat(data["created_at"]).astimezone(UTC),
            )
        except (KeyError, ValueError, TypeError):
            raise CollectError("execução do GitHub em formato inesperado") from None

    def attempt(self, repo: str, run_id: int, run_attempt: int) -> RunAttempt:
        data = self._get_json(f"/repos/{repo}/actions/runs/{run_id}/attempts/{run_attempt}")
        return self._run_attempt(repo, data)

    def failed_jobs(self, repo: str, run_id: int, run_attempt: int) -> list[FailedJob]:
        jobs = self._paginate(
            f"/repos/{repo}/actions/runs/{run_id}/attempts/{run_attempt}/jobs", "jobs", {}
        )
        try:
            return [
                FailedJob(id=job["id"], name=job["name"])
                for job in jobs
                if job.get("conclusion") == "failure"
            ]
        except KeyError:
            raise CollectError("job do GitHub em formato inesperado") from None

    def job_log(self, repo: str, job_id: int) -> str:
        try:
            response = self._send(self._client, f"/repos/{repo}/actions/jobs/{job_id}/logs")
        except httpx.TimeoutException:
            raise CollectError("tempo esgotado ao chamar o GitHub") from None
        location = response.headers.get("location")
        if response.status_code != 302 or not location:
            raise CollectError(f"GitHub respondeu {response.status_code} ao pedir o log do job")
        # A URL do log é pré-assinada: a segunda chamada não leva credencial alguma.
        with httpx.Client(
            transport=self._transport, follow_redirects=False, timeout=TIMEOUT_SECONDS
        ) as bare:
            try:
                download = self._send(bare, location)
            except httpx.TimeoutException:
                raise CollectError("tempo esgotado ao baixar o log do job") from None
        if download.status_code != 200:
            raise CollectError(f"download do log respondeu {download.status_code}")
        return download.content.decode("utf-8", errors="replace")

    def commit_diff(self, repo: str, sha: str, *, max_bytes: int) -> str | None:
        try:
            response = self._send(
                self._client,
                f"/repos/{repo}/commits/{sha}",
                headers={"Accept": "application/vnd.github.diff"},
            )
        except httpx.TimeoutException:
            return None
        if response.status_code >= 500:
            return None
        if response.status_code != 200:
            raise CollectError(f"GitHub respondeu {response.status_code} ao pedir o diff")
        content = response.content
        if not content or len(content) > max_bytes:
            return None
        return content.decode("utf-8", errors="replace")

    def tree_paths(self, repo: str, sha: str) -> frozenset[str]:
        data = self._get_json(f"/repos/{repo}/git/trees/{sha}", params={"recursive": "1"})
        try:
            if data.get("truncated"):
                logger.warning("árvore truncada pelo GitHub em %s@%s; usando o que veio", repo, sha)
            return frozenset(entry["path"] for entry in data["tree"] if entry["type"] == "blob")
        except (KeyError, TypeError, AttributeError):
            raise CollectError("árvore do GitHub em formato inesperado") from None

    def failed_runs_since(self, repo: str, since: datetime) -> list[RunAttempt]:
        created = since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        runs = self._paginate(
            f"/repos/{repo}/actions/runs",
            "workflow_runs",
            {"status": "failure", "created": f">={created}"},
        )
        return [self._run_attempt(repo, run) for run in runs]
