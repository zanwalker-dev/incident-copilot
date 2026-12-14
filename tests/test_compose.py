"""Confere a fiação do docker-compose sem subir containers."""

import re
from pathlib import Path
from typing import Any

import yaml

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
    assert "8000:8000" in " ".join(services["serve"]["ports"])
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
        if name != "postgres":
            assert service.get("env_file") in (None, ".env", [".env"])
    raw = (ROOT / "docker-compose.yml").read_text()
    assert not re.search(r"(?i)(token|secret|password)\s*[:=]\s*[^$\s\"'{?]", raw)
