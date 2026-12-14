"""Leitura somente leitura da API REST do GitHub (design, seção 5.4)."""

import logging
from datetime import UTC, datetime
from typing import Any, Self

import httpx
from pydantic import BaseModel

TIMEOUT_SECONDS = 30.0
API_VERSION = "2022-11-28"
PER_PAGE = 100
MAX_PAGES = 100
MAX_JOB_LOG_BYTES = 50_000_000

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


class IssueNotUsable(Exception):
    """A issue de publicação não existe, está fechada ou é um pull request."""


class _GitHubClient:
    """Base comum: cabeçalhos, limites e paginação; erros nunca carregam o token."""

    def __init__(
        self,
        token: str,
        *,
        transport: httpx.BaseTransport | None = None,
        base_url: str = "https://api.github.com",
    ) -> None:
        self._transport = transport
        self._api_host = httpx.URL(base_url).host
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

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _read_capped(
        self,
        client: httpx.Client,
        url: str,
        max_bytes: int,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, bytes | None]:
        """GET em streaming: devolve (status, corpo); corpo None se passar de max_bytes.

        Em status diferente de 200 o corpo não é lido. Timeouts sobem como
        httpx.TimeoutException para o chamador decidir.
        """
        try:
            with client.stream("GET", url, headers=headers) as response:
                if response.status_code != 200:
                    return response.status_code, b""
                declared = response.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > max_bytes:
                    return 200, None
                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        return 200, None
                    chunks.append(chunk)
                return 200, b"".join(chunks)
        except httpx.TimeoutException:
            raise
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise CollectError(
                f"falha de rede ao chamar o GitHub ({type(error).__name__})"
            ) from None

    def _send(self, client: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        try:
            return client.get(url, **kwargs)
        except httpx.TimeoutException:
            raise
        except (httpx.HTTPError, httpx.InvalidURL) as error:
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

    def _paginate(self, url: str, key: str | None, params: dict[str, str]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        next_url: str | None = url
        next_params: dict[str, str] | None = {**params, "per_page": str(PER_PAGE)}
        pages = 0
        while next_url is not None:
            pages += 1
            if pages > MAX_PAGES:
                raise CollectError("paginação do GitHub passou do limite de páginas")
            try:
                response = self._send(self._client, next_url, params=next_params)
            except httpx.TimeoutException:
                raise CollectError("tempo esgotado ao chamar o GitHub") from None
            if response.status_code != 200:
                raise CollectError(
                    f"GitHub respondeu {response.status_code} em {response.url.path}"
                )
            try:
                payload = response.json()
                items.extend(payload if key is None else payload[key])
            except (ValueError, KeyError, TypeError):
                raise CollectError("resposta do GitHub em formato inesperado") from None
            link = response.links.get("next")
            next_url = link["url"] if link else None
            if next_url is not None and httpx.URL(next_url).host != self._api_host:
                raise CollectError("paginação do GitHub apontou para outro host")
            next_params = None  # a URL do Link já traz a query completa
        return items


class GitHubReader(_GitHubClient):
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
                status, body = self._read_capped(bare, location, MAX_JOB_LOG_BYTES)
            except httpx.TimeoutException:
                raise CollectError("tempo esgotado ao baixar o log do job") from None
        if status != 200:
            raise CollectError(f"download do log respondeu {status}")
        if body is None:
            raise CollectError("log do job grande demais")
        return body.decode("utf-8", errors="replace")

    def commit_diff(self, repo: str, sha: str, *, max_bytes: int) -> str | None:
        try:
            status, body = self._read_capped(
                self._client,
                f"/repos/{repo}/commits/{sha}",
                max_bytes,
                headers={"Accept": "application/vnd.github.diff"},
            )
        except httpx.TimeoutException:
            return None
        if status >= 500 or status in (406, 422):
            # 406/422: o GitHub recusa diffs grandes demais; segue sem diff.
            return None
        if status != 200:
            raise CollectError(f"GitHub respondeu {status} ao pedir o diff")
        if not body:
            return None
        return body.decode("utf-8", errors="replace")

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


class GitHubCommenter(_GitHubClient):
    """Publica comentários na issue fixa; o token só tem Issues: write."""

    def check_issue(self, repo: str, number: int) -> None:
        try:
            response = self._send(self._client, f"/repos/{repo}/issues/{number}")
        except httpx.TimeoutException:
            raise CollectError("tempo esgotado ao chamar o GitHub") from None
        if response.status_code == 404:
            raise IssueNotUsable(f"issue {number} não existe")
        if response.status_code != 200:
            raise CollectError(f"GitHub respondeu {response.status_code} em {response.url.path}")
        try:
            data = response.json()
            state, is_pr = data["state"], "pull_request" in data
        except (ValueError, KeyError, TypeError):
            raise CollectError("resposta do GitHub em formato inesperado") from None
        if state != "open":
            raise IssueNotUsable(f"issue {number} está fechada")
        if is_pr:
            raise IssueNotUsable(f"issue {number} é um pull request")

    def find_marker(self, repo: str, number: int, marker_line: str) -> tuple[int, str] | None:
        """Primeiro comentário cuja última linha é exatamente o marcador (sem substring)."""
        comments = self._paginate(f"/repos/{repo}/issues/{number}/comments", None, {})
        try:
            for comment in comments:
                lines = comment["body"].rstrip().splitlines()
                if lines and lines[-1] == marker_line:
                    return int(comment["id"]), str(comment["html_url"])
        except (KeyError, TypeError, AttributeError, ValueError):
            raise CollectError("comentário do GitHub em formato inesperado") from None
        return None

    def create_comment(self, repo: str, number: int, body: str) -> tuple[int, str]:
        try:
            response = self._client.post(
                f"/repos/{repo}/issues/{number}/comments", json={"body": body}
            )
        except httpx.TimeoutException:
            raise CollectError("tempo esgotado ao chamar o GitHub") from None
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise CollectError(
                f"falha de rede ao chamar o GitHub ({type(error).__name__})"
            ) from None
        if response.status_code != 201:
            raise CollectError(f"GitHub respondeu {response.status_code} em {response.url.path}")
        try:
            data = response.json()
            return int(data["id"]), str(data["html_url"])
        except (ValueError, KeyError, TypeError):
            raise CollectError("resposta do GitHub em formato inesperado") from None
