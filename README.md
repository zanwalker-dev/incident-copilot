# Incident Copilot

Copiloto de incidentes e CI/CD: diante de uma falha de CI ou de um alerta, investiga logs, commits e documentação, explica a causa provável com evidências e propõe um PR de correção para aprovação humana.

> **Status:** em fase inicial. Ainda não há código; a especificação está em [`docs/spec.md`](docs/spec.md).

## Objetivo

Projeto de portfólio para demonstrar engenharia de IA em produção, com resultados medidos: acerto do diagnóstico, custo e tempo por incidente.

## Stack planejada

- Python, FastAPI e LangGraph
- PostgreSQL com pgvector
- Modelos gratuitos via OpenRouter (custo zero com LLMs)
- Langfuse (self-hosted) e OpenTelemetry
- Docker Compose e GitHub Actions

## Como rodar

Requer [uv](https://docs.astral.sh/uv/) (ele instala o Python 3.12).

```bash
uv sync
uv run incident-copilot --version
uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest
```

Os testes rodam sem rede (`--disable-socket`) e em modo `replay`.

## Limites

Não há usuários reais nem operação em produção. As falhas usadas nos testes vêm de uma aplicação de demonstração com falhas plantadas e de bases públicas de falhas de CI.

## Licença

[MIT](LICENSE)
