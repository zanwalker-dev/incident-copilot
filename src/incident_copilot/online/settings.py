"""Configuração e variáveis de ambiente do modo online.

Não importa `config.py` (que importa este módulo) para evitar ciclos.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

DATABASE_URL_ENV_VAR = "DATABASE_URL"
WEBHOOK_SECRET_ENV_VAR = "GITHUB_WEBHOOK_SECRET"
READ_TOKEN_ENV_VAR = "GITHUB_READ_TOKEN"
COMMENT_TOKEN_ENV_VAR = "GITHUB_COMMENT_TOKEN"


class OnlineSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed_repos: list[str] = []
    recovery_window_hours: int = 48
    publish: Literal["off", "comment"] = "off"
    max_diff_bytes: int = 1_000_000
    # Issue fixa e aberta do sandbox que recebe os comentários de diagnóstico.
    issue_number: int | None = None

    @model_validator(mode="after")
    def _issue_required_to_publish(self) -> "OnlineSettings":
        if self.publish == "comment" and self.issue_number is None:
            raise ValueError("issue_number é obrigatório quando publish = 'comment'")
        return self


class QueueSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lease_seconds: int = 600
    max_attempts: int = 3
    backoff_seconds: list[int] = [60, 300, 1500]
    poll_interval_seconds: float = 5
    shutdown_grace_seconds: float = 30
    rate_limited_retry_seconds: int = 600


class MissingEnv(Exception):
    """Variável de ambiente obrigatória ausente; cita só o nome, nunca valores."""

    def __init__(self, name: str) -> None:
        super().__init__(f"missing required environment variable: {name}")
        self.name = name


@dataclass(frozen=True)
class OnlineEnv:
    database_url: str
    webhook_secret: str | None
    read_token: str | None
    comment_token: str | None


def load_online_env(env: Mapping[str, str] | None = None, *, need_comment: bool) -> OnlineEnv:
    """Lê as variáveis do modo online; só `DATABASE_URL` (e o token de comentário,
    quando `need_comment`) são obrigatórias."""
    environ = os.environ if env is None else env
    database_url = environ.get(DATABASE_URL_ENV_VAR)
    if not database_url:
        raise MissingEnv(DATABASE_URL_ENV_VAR)
    comment_token = environ.get(COMMENT_TOKEN_ENV_VAR) or None
    if need_comment and comment_token is None:
        raise MissingEnv(COMMENT_TOKEN_ENV_VAR)
    return OnlineEnv(
        database_url=database_url,
        webhook_secret=environ.get(WEBHOOK_SECRET_ENV_VAR) or None,
        read_token=environ.get(READ_TOKEN_ENV_VAR) or None,
        comment_token=comment_token,
    )
