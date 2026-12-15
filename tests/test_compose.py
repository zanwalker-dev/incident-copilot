"""Confere a fiação do docker-compose sem subir containers."""

import re
from pathlib import Path
from typing import Any

import yaml

from incident_copilot.config import load_settings
from incident_copilot.online.settings import QueueSettings

ROOT = Path(__file__).resolve().parent.parent
SECRET_KEY = re.compile(r"(TOKEN|SECRET|PASSWORD|DATABASE_URL|API_KEY)", re.IGNORECASE)
PLACEHOLDER = re.compile(r"\$\{[A-Z_]+(:?[-?][^}]*)?\}")


def _compose() -> dict[str, Any]:
    loaded = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert isinstance(loaded, dict)
    return loaded


def _env_items(service: dict[str, Any]) -> dict[str, str]:
    env = service.get("environment", {})
    if isinstance(env, list):
        return dict(item.split("=", 1) for item in env)
    return {key: str(value) for key, value in env.items()}


def test_compose_wiring() -> None:
    services = _compose()["services"]
    assert set(services) == {"postgres", "migrate", "serve", "worker"}
    assert services["postgres"]["image"] == "postgres:17"
    assert "healthcheck" in services["postgres"]
    for name in ("serve", "worker"):
        dep = services[name]["depends_on"]["migrate"]
        assert dep["condition"] == "service_completed_successfully"
    assert services["migrate"]["command"][-2:] == ["db", "migrate"]
    assert services["serve"]["ports"] == ["127.0.0.1:8000:8000"]
    assert "./.incident-copilot:/app/.incident-copilot" in services["worker"]["volumes"]
    assert _env_items(services["worker"])["INCIDENT_COPILOT_LLM_MODE"] == "live"


def test_compose_has_no_literal_secrets() -> None:
    compose = _compose()
    assert "postgres-data" in compose["volumes"]
    for name, service in compose["services"].items():
        for key, value in _env_items(service).items():
            if SECRET_KEY.search(key) or SECRET_KEY.search(value):
                assert PLACEHOLDER.search(value), f"{name}.{key} deve usar ${{...}}"
                # Nenhum texto fixo além de placeholders, host e esquema.
                assert "changeme" not in value.lower()
    # Tira os placeholders (`${VAR:-}` incluído) e procura valor literal depois da chave.
    raw = re.sub(r"\$\{[^}]*\}", "", (ROOT / "docker-compose.yml").read_text())
    assert not re.search(r"(?i)(token|secret|password)[ \t]*[:=][ \t]*[^\s\"'{?]", raw)


def test_image_files_are_hardened() -> None:
    ignored = (ROOT / ".dockerignore").read_text().splitlines()
    for entry in (".env", ".env.*", "fixtures/recordings"):
        assert entry in ignored
    dockerfile = (ROOT / "Dockerfile").read_text()
    user = re.search(r"^USER (\S+)$", dockerfile, re.MULTILINE)
    assert user is not None
    assert user.group(1) not in {"root", "0"}
    assert "uv:latest" not in dockerfile


MOUNTED_CONFIG = "/config/incident-copilot.toml"


def test_config_is_mounted_not_baked() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text()
    baked = re.compile(r"^\s*(COPY|ADD)\b.*incident-copilot[^\s]*\.toml", re.MULTILINE)
    assert not baked.search(dockerfile), "a configuração não pode ir para a imagem"
    assert "incident-copilot*.toml" in (ROOT / ".dockerignore").read_text().splitlines()
    services = _compose()["services"]
    for name in ("serve", "worker"):
        assert f"./incident-copilot.toml:{MOUNTED_CONFIG}:ro" in services[name]["volumes"]
        assert _env_items(services[name])["INCIDENT_COPILOT_CONFIG"] == MOUNTED_CONFIG


def _seconds(duration: str) -> float:
    """Converte durações do compose como `45s`, `1m30s` ou `2m` em segundos."""
    parts = re.fullmatch(r"(?:(\d+)m)?(?:(\d+)s)?", duration)
    assert parts is not None and duration, f"duração inesperada: {duration!r}"
    minutes, seconds = parts.groups()
    return int(minutes or 0) * 60 + int(seconds or 0)


def test_worker_stop_grace_exceeds_shutdown_grace() -> None:
    # O padrão do Docker (10 s) mataria o worker antes de ele devolver o job à fila.
    worker = _compose()["services"]["worker"]
    configured = load_settings(ROOT / "incident-copilot.toml", env={}).queue
    grace = max(QueueSettings().shutdown_grace_seconds, configured.shutdown_grace_seconds)
    assert _seconds(str(worker["stop_grace_period"])) > grace + 5


APP_SECRETS = {
    "DATABASE_URL",
    "GITHUB_WEBHOOK_SECRET",
    "GITHUB_READ_TOKEN",
    "GITHUB_COMMENT_TOKEN",
    "OPENROUTER_API_KEY",
}


def test_each_service_gets_only_its_secrets() -> None:
    services = _compose()["services"]
    for name, service in services.items():
        assert "env_file" not in service, f"{name} não deve receber o .env inteiro"
    expected = {
        "migrate": {"DATABASE_URL"},
        "serve": {"DATABASE_URL", "GITHUB_WEBHOOK_SECRET", "GITHUB_READ_TOKEN"},
        "worker": {
            "DATABASE_URL",
            "GITHUB_READ_TOKEN",
            "GITHUB_COMMENT_TOKEN",
            "OPENROUTER_API_KEY",
        },
    }
    for name, secrets in expected.items():
        env = _env_items(services[name])
        assert set(env) & APP_SECRETS == secrets, name
        for key in secrets - {"DATABASE_URL"}:
            assert env[key] in (f"${{{key}}}", f"${{{key}:-}}"), f"{name}.{key}"
    for name in ("serve", "migrate"):
        env = _env_items(services[name])
        assert "GITHUB_COMMENT_TOKEN" not in env
        assert "OPENROUTER_API_KEY" not in env
