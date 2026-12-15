"""Carregamento e validação da configuração (`incident-copilot.toml`).

A chave de API nunca entra em `Settings`: ela é lida à parte por `api_key`.
"""

import os
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

from incident_copilot.online.settings import OnlineSettings, QueueSettings

Mode = Literal["replay", "record", "live"]

MODE_ENV_VAR = "INCIDENT_COPILOT_LLM_MODE"
# Caminho do TOML para `serve` e `worker` (no compose, o arquivo do host montado só para leitura).
CONFIG_ENV_VAR = "INCIDENT_COPILOT_CONFIG"
API_KEY_ENV_VAR = "OPENROUTER_API_KEY"


def _require_free(model: str) -> str:
    if not model.endswith(":free"):
        raise ValueError(f"model {model!r} must end with ':free' (only free models are allowed)")
    return model


class LLMSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str
    fallback_models: list[str] = []
    mode: Mode = "replay"
    base_url: str = "https://openrouter.ai/api/v1"
    temperature: float = 0.0
    max_tokens: int = 1500
    timeout_s: float = 60.0
    supports_json_schema: bool = False
    recordings_dir: Path = Path("fixtures/recordings")
    state_dir: Path = Path(".incident-copilot")
    store_request_body: bool = True

    @field_validator("model")
    @classmethod
    def _model_is_free(cls, value: str) -> str:
        return _require_free(value)

    @field_validator("fallback_models")
    @classmethod
    def _fallbacks_are_free(cls, value: list[str]) -> list[str]:
        for model in value:
            _require_free(model)
        return value


class LimitSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requests_per_minute: int = 20
    requests_per_day: int = 50


class DiagnosisSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_calls_per_failure: int = 3
    context_token_budget: int = 6000
    min_quote_chars: int = 12
    line_tolerance: int = 5
    include_diff: bool = True


class EvalSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reference_model: str
    price_input_per_mtok: float
    price_output_per_mtok: float
    go_category: float = 0.70
    go_top_file: float = 0.60
    sandbox_repo: str = "zanwalker-dev/incident-copilot-sandbox"


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    llm: LLMSettings
    limits: LimitSettings
    diagnosis: DiagnosisSettings
    eval: EvalSettings
    online: OnlineSettings = OnlineSettings()
    queue: QueueSettings = QueueSettings()


def load_settings(
    path: Path = Path("incident-copilot.toml"),
    env: Mapping[str, str] | None = None,
) -> Settings:
    """Lê o TOML, aplica o override de modo vindo do ambiente e valida."""
    environ = os.environ if env is None else env
    with path.open("rb") as f:
        data = tomllib.load(f)
    mode = environ.get(MODE_ENV_VAR)
    if mode:
        data.setdefault("llm", {})["mode"] = mode
    return Settings.model_validate(data)


def api_key(env: Mapping[str, str] | None = None) -> str | None:
    """Retorna a chave do OpenRouter, ou None se ausente ou vazia."""
    environ = os.environ if env is None else env
    return environ.get(API_KEY_ENV_VAR) or None
