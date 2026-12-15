"""Clientes da API REST do GitHub: leitura e escrita restrita (design, seções 5 e 12)."""

import logging
import re
from datetime import UTC, datetime
from typing import Any, NamedTuple, Self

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


class CommitComment(NamedTuple):
    """Comentário de commit lido com o token de leitura; `author` é o login (None se ausente)."""

    id: int
    html_url: str
    body: str
    author: str | None


class CreatedComment(NamedTuple):
    """Comentário criado pelo cliente de escrita; `author` é o login da conta do token."""

    id: int
    html_url: str
    author: str | None


def _login(data: dict[str, Any]) -> str | None:
    user = data.get("user")
    login = user.get("login") if isinstance(user, dict) else None
    return login if isinstance(login, str) and login else None


class ForbiddenRequest(Exception):
    """O cliente de escrita recusou uma requisição fora da lista de permissão."""


def _effective_port(url: httpx.URL) -> int | None:
    return url.port or {"https": 443, "http": 80}.get(url.scheme)


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": API_VERSION,
    }


COMMIT_COMMENTS_PATH = re.compile(
    r"/repos/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/commits/[0-9a-f]{40}/comments", re.ASCII
)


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
        api = httpx.URL(base_url)
        self._api_origin = (api.scheme, api.host, _effective_port(api))
        self._client = httpx.Client(
            transport=transport,
            base_url=base_url,
            follow_redirects=False,
            timeout=TIMEOUT_SECONDS,
            headers=_headers(token),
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

    def _same_origin(self, url: str) -> bool:
        """Esquema, host e porta efetiva iguais aos da API (o token nunca sai sem TLS)."""
        try:
            parsed = httpx.URL(url)
            origin = (parsed.scheme, parsed.host, _effective_port(parsed))
        except (httpx.InvalidURL, ValueError):
            # IDNAError é ValueError; a URL nunca entra na mensagem.
            raise CollectError("paginação do GitHub trouxe uma URL inválida") from None
        return origin == self._api_origin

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
            if next_url is not None and not self._same_origin(next_url):
                raise CollectError("paginação do GitHub apontou para outro destino")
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

    def list_commit_comments(self, repo: str, sha: str) -> list[CommitComment]:
        """Comentários do commit com o login do autor; body nulo vira texto vazio."""
        comments = self._paginate(f"/repos/{repo}/commits/{sha}/comments", None, {})
        try:
            return [
                CommitComment(int(c["id"]), str(c["html_url"]), c["body"] or "", _login(c))
                for c in comments
            ]
        except (KeyError, TypeError, ValueError, AttributeError):
            raise CollectError("comentário do GitHub em formato inesperado") from None

    def authenticated_login(self) -> str:
        """Login da conta dona do token de leitura (`GET /user`)."""
        data = self._get_json("/user")
        login = data.get("login") if isinstance(data, dict) else None
        if not isinstance(login, str) or not login:
            raise CollectError("resposta do GitHub em /user sem login")
        return login


class GitHubCommentWriter:
    """Único cliente com token de escrita: só envia POST de comentário em commit.

    A lista de permissão roda num hook de requisição do próprio httpx.Client, antes do
    transporte; qualquer outro uso do cliente (hoje ou no futuro) também é barrado.
    """

    def __init__(
        self,
        token: str,
        *,
        transport: httpx.BaseTransport | None = None,
        base_url: str = "https://api.github.com",
    ) -> None:
        api = httpx.URL(base_url)
        self._api_scheme, self._api_host = api.scheme, api.host
        self._api_port = _effective_port(api)
        self.__client = httpx.Client(
            transport=transport,
            base_url=base_url,
            follow_redirects=False,
            timeout=TIMEOUT_SECONDS,
            headers=_headers(token),
            event_hooks={"request": [self._enforce_allowlist]},
        )

    def _enforce_allowlist(self, request: httpx.Request) -> None:
        url = request.url
        try:
            raw_path = url.raw_path.decode("ascii")
        except UnicodeDecodeError:
            raw_path = ""
        if (
            request.method != "POST"
            or url.scheme != self._api_scheme
            or url.host != self._api_host
            or _effective_port(url) != self._api_port
            or url.query
            or "%" in raw_path
            or any(segment in {".", ".."} for segment in raw_path.split("/"))
            or COMMIT_COMMENTS_PATH.fullmatch(raw_path) is None
        ):
            raise ForbiddenRequest(f"requisição fora da lista de permissão: {request.method}")

    def close(self) -> None:
        self.__client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def create_commit_comment(self, repo: str, sha: str, body: str) -> CreatedComment:
        if any(segment in {".", ".."} for segment in repo.split("/")):
            # O httpx normaliza "a/../b" antes do hook; recusa aqui para não mudar de repositório.
            raise ForbiddenRequest("repositório com segmento relativo")
        try:
            response = self.__client.post(
                f"/repos/{repo}/commits/{sha}/comments", json={"body": body}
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
            return CreatedComment(int(data["id"]), str(data["html_url"]), _login(data))
        except (ValueError, KeyError, TypeError, AttributeError):
            raise CollectError("resposta do GitHub em formato inesperado") from None
