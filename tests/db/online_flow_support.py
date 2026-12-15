"""Apoio do ponta a ponta online: GitHub simulado, webhook assinado e configuração.

Também serve ao controlador para gravar a resposta do modelo (modo `record`) com
exatamente a mesma entrada que o worker passa ao `diagnose` no teste.
"""

import hashlib
import hmac
import json
from collections.abc import Callable
from pathlib import Path

import httpx

from incident_copilot.config import Settings, load_settings
from incident_copilot.online.collect import collect_failure
from incident_copilot.online.github import GitHubReader

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "incident-copilot.toml"
FIXTURE = ROOT / "fixtures" / "failures" / "f004-expired-coupon-accepted"

REPO = "zanwalker-dev/incident-copilot-sandbox"
SHA = "7f49507cf57aec5ca9b9487b6745d2db5e4c4d3a"
RUN_ID = 48644814479
RUN_ATTEMPT = 1
JOB_ID = 1234567
JOB_NAME = "test"
SECRET = "segredo-fluxo-online"
LOGS_HOST = "logs.example"
BOT_LOGIN = "incident-copilot-bot"  # conta dona dos tokens de leitura e de escrita
RECORDINGS_DIR = ROOT / "tests" / "data" / "recordings" / "online"

# Caminhos do sandbox: os que o diff do f004 toca e alguns vizinhos.
SANDBOX_PATHS = [
    "src/freight/__init__.py",
    "src/freight/coupons.py",
    "src/freight/rates.py",
    "tests/test_coupons.py",
    "tests/test_rates.py",
    "pyproject.toml",
]

Handler = Callable[[httpx.Request], httpx.Response]


def github_reader_handler(comments: list[str] | None = None) -> Handler:
    """Servidor falso das leituras; `comments` é a lista (compartilhada) de comentários postados."""
    posted = comments if comments is not None else []
    base = f"/repos/{REPO}"

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == LOGS_HOST:
            return httpx.Response(200, content=(FIXTURE / "log.txt").read_bytes())
        if request.method != "GET":
            return httpx.Response(405)
        if path == "/user":
            return httpx.Response(200, json={"login": BOT_LOGIN})
        if path == f"{base}/actions/runs/{RUN_ID}/attempts/{RUN_ATTEMPT}":
            return httpx.Response(
                200,
                json={
                    "id": RUN_ID,
                    "run_attempt": RUN_ATTEMPT,
                    "head_sha": SHA,
                    "conclusion": "failure",
                    "created_at": "2026-12-10T20:00:00Z",
                },
            )
        if path == f"{base}/actions/runs/{RUN_ID}/attempts/{RUN_ATTEMPT}/jobs":
            return httpx.Response(
                200, json={"jobs": [{"id": JOB_ID, "name": JOB_NAME, "conclusion": "failure"}]}
            )
        if path == f"{base}/actions/jobs/{JOB_ID}/logs":
            return httpx.Response(302, headers={"Location": f"https://{LOGS_HOST}/job.txt"})
        if path == f"{base}/commits/{SHA}":
            return httpx.Response(200, content=(FIXTURE / "diff.patch").read_bytes())
        if path == f"{base}/git/trees/{SHA}":
            tree = [{"path": p, "type": "blob"} for p in SANDBOX_PATHS]
            return httpx.Response(200, json={"tree": tree})
        if path == f"{base}/commits/{SHA}/comments":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": i,
                        "html_url": f"https://github.example/c/{i}",
                        "body": body,
                        "user": {"login": BOT_LOGIN},
                    }
                    for i, body in enumerate(posted, start=1)
                ],
            )
        return httpx.Response(404)

    return handler


def commit_writer_handler(posts: list[str]) -> Handler:
    """Aceita só o POST de comentário no commit; guarda os corpos e devolve 201 com id crescente."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method != "POST" or request.url.path != f"/repos/{REPO}/commits/{SHA}/comments":
            return httpx.Response(404)
        posts.append(json.loads(request.content)["body"])
        comment_id = len(posts)
        return httpx.Response(
            201,
            json={
                "id": comment_id,
                "html_url": f"https://github.example/c/{comment_id}",
                "user": {"login": BOT_LOGIN},
            },
        )

    return handler


def flow_settings(recordings_dir: Path, mode: str = "replay") -> Settings:
    base = load_settings(CONFIG, env={})
    llm = base.llm.model_copy(
        update={"mode": mode, "recordings_dir": recordings_dir, "store_request_body": False}
    )
    online = base.online.model_copy(update={"publish": "comment", "allowed_repos": [REPO]})
    return base.model_copy(update={"llm": llm, "online": online})


def workflow_run_payload() -> dict[str, object]:
    return {
        "action": "completed",
        "workflow_run": {
            "id": RUN_ID,
            "run_attempt": RUN_ATTEMPT,
            "head_sha": SHA,
            "conclusion": "failure",
        },
        "repository": {"full_name": REPO},
    }


def signed_webhook(body: dict[str, object]) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(body).encode()
    signature = "sha256=" + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    headers = {
        "X-GitHub-Event": "workflow_run",
        "X-Hub-Signature-256": signature,
        "X-GitHub-Delivery": "delivery-fluxo-online",
    }
    return raw, headers


def collect_for_recording() -> tuple[str, str]:
    """(log, diff) exatamente como o worker os passa ao `diagnose`, sem banco e sem rede."""
    reader = GitHubReader("token-falso", transport=httpx.MockTransport(github_reader_handler()))
    failure = collect_failure(
        reader,
        REPO,
        RUN_ID,
        RUN_ATTEMPT,
        max_diff_bytes=load_settings(CONFIG, env={}).online.max_diff_bytes,
    )
    return failure.log, failure.diff or ""
