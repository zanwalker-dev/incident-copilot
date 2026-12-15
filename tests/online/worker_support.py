"""Apoio compartilhado dos testes do worker e do ponta a ponta: GitHub falso e configuração."""

from collections.abc import Callable
from pathlib import Path

import httpx

from incident_copilot.config import Settings, load_settings

REPO = "o/r"
SHA = "abc123abc123abc123abc123abc123abc123abc1"
CONFIG = Path(__file__).resolve().parents[2] / "incident-copilot.toml"

Handler = Callable[[httpx.Request], httpx.Response]


def github_handler(*, conclusion: str = "failure", log_status: int = 302) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "logs.example":
            return httpx.Response(200, content=b"E   assert 1 == 2\nfalhou")
        if path == f"/repos/{REPO}/actions/runs/10/attempts/1":
            return httpx.Response(
                200,
                json={
                    "id": 10,
                    "run_attempt": 1,
                    "head_sha": SHA,
                    "conclusion": conclusion,
                    "created_at": "2026-01-01T11:00:00Z",
                },
            )
        if path == f"/repos/{REPO}/actions/runs/10/attempts/1/jobs":
            return httpx.Response(
                200, json={"jobs": [{"id": 5, "name": "ci", "conclusion": "failure"}]}
            )
        if path == f"/repos/{REPO}/actions/jobs/5/logs":
            if log_status == 302:
                return httpx.Response(302, headers={"Location": "https://logs.example/l.txt"})
            return httpx.Response(log_status)
        if path == f"/repos/{REPO}/commits/{SHA}":
            return httpx.Response(200, content=b"diff --git a/a.py b/a.py\n+x")
        if path == f"/repos/{REPO}/git/trees/{SHA}":
            return httpx.Response(200, json={"tree": [{"path": "a.py", "type": "blob"}]})
        return httpx.Response(404)

    return handler


def settings(
    publish: str = "off", *, allowed_repos: list[str] | None = None, **queue: object
) -> Settings:
    base = load_settings(CONFIG, env={})
    repos = [REPO] if allowed_repos is None else allowed_repos
    online = base.online.model_copy(update={"publish": publish, "allowed_repos": repos})
    return base.model_copy(update={"online": online, "queue": base.queue.model_copy(update=queue)})
