# Incident Copilot

Copiloto de incidentes e CI/CD: diante de uma falha de CI ou de um alerta, investiga logs, commits e documentação, explica a causa provável com evidências e propõe um PR de correção para aprovação humana.

> **Status:** diagnóstico offline funcional (CLI `collect`, `diagnose` e `eval`, com modos replay/record/live e avaliação go/no-go). A especificação está em [`docs/spec.md`](docs/spec.md).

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

Os testes unitários rodam sem rede (`--disable-socket`) e nunca chamam um LLM. O CI baixa o dataset público de revisão fixa, com cache, antes dos testes.

## Uso

Requisitos: Python 3.12 (via uv), `git` e, para coletar falhas, a CLI `gh` autenticada.

### Chave e privacidade (OpenRouter)

Para os modos `record` e `live`, exporte `OPENROUTER_API_KEY`. Em `replay` a chave não é necessária.
Endpoints gratuitos do OpenRouter podem registrar prompts: nas configurações de privacidade da conta
(openrouter.ai/settings/privacy), habilite o uso de endpoints gratuitos que publicam/treinam com
prompts apenas se aceitar isso; sem essa opção os modelos `:free` podem responder 404. Use somente
dados sintéticos ou públicos com licença permissiva (veja "Avaliação em falhas reais"); nunca dados privados.

### Modos do LLM (`--mode`)

- `replay` (padrão em testes e CI): só lê gravações de `llm.recordings_dir`; sem rede e sem cota.
- `record`: usa a gravação se existir; senão chama o modelo e grava.
- `live`: sempre chama o modelo, sem ler as gravações existentes, e grava a resposta em `llm.recordings_dir`.

### Comandos

```bash
# 1. Coleta log, diff e SHAs da falha mais recente da branch no cobaia
uv run incident-copilot collect --branch fail/t002-lint --case-id t002-lint
#    (preencha truth.yaml; --force sobrescreve um log existente)

# 2. Planta segredos falsos (github, aws, url) no log do caso; idempotente
uv run incident-copilot plant-secrets fixtures/failures/t002-lint --kind github --kind url

# 3. Diagnostica um caso e imprime o JSON (fallback de modelo permitido)
uv run incident-copilot diagnose fixtures/failures/t002-lint --mode record

# 4. Avalia todos os casos e grava report.md com o veredito go/no-go
uv run incident-copilot eval --mode replay
uv run incident-copilot eval --only t002-lint --only t003-pip   # usa pasta de relatório própria
```

### Cota e retomada

A cota dos modelos gratuitos do OpenRouter é de 20 requisições por minuto e 50 por dia, ou 1000 por dia
em contas com pelo menos US$ 10 em créditos. Ajuste `limits.requests_per_day` no TOML conforme a conta.
Os créditos não são usados: a configuração só aceita modelos `:free`. Ao atingir o limite
(ou um 429), o `eval` para com código de saída 0 e `stopped_reason` no relatório. Rode o mesmo
comando de novo depois: os casos concluídos em `results.json` são pulados e a execução continua.
Em `replay`, uma gravação ausente encerra com código 1.

Regerar as gravações sintéticas dos testes (sem rede):
`uv run python scripts/make_test_recordings.py`.

## Resultados

Viabilidade em falhas sintéticas (não é uma medida de acurácia geral). Modelo `meta/muse-ember-1.1:free`, 20 falhas sintéticas do repositório cobaia:

- Acerto de categoria: 95%
- Arquivo suspeito no topo: 95%
- Veredito: **go** (limiares: categoria >= 70% e arquivo no topo >= 60%)

Relatório completo: [`reports/c4ff8232f58b-meta_muse-ember-1.1_free/report.md`](reports/c4ff8232f58b-meta_muse-ember-1.1_free/report.md).

Caso novo (fora dos 20 e não usado na escolha do modelo): `f021-coupon-code-normalization`, diagnosticado ao vivo com acerto de categoria, arquivo, linha e evidência. Relatório: [`reports/a41ccce75128-meta_muse-ember-1.1_free/report.md`](reports/a41ccce75128-meta_muse-ember-1.1_free/report.md). Os casos novos ficam em `fixtures/holdout/` e não entram nos números acima.

Ressalvas:

- O dataset é pequeno e plantado pelo próprio autor: uma mudança por falha, com o diff incluso no contexto.
- O modelo e o `max_tokens` foram escolhidos usando 3 dos 20 casos (f001, f011 e f015), que também entram na avaliação.
- Com n=20, a incerteza é de cerca de ±10 pontos percentuais.
- A latência vem de uma única rodada em modo `record`. Casos respondidos a partir de gravação não têm latência real e ficam fora de p50/p95 (no relatório, f001 aparece como `n/d (replay)`, por isso a latência foi medida em 19 de 20 casos).

## Avaliação em falhas reais

Fonte: dataset [`JetBrains-Research/lca-ci-builds-repair`](https://huggingface.co/datasets/JetBrains-Research/lca-ci-builds-repair), revisão fixa [`ebf12dad7a97c3c0cdc38705403d8bc8ddde47dc`](https://huggingface.co/datasets/JetBrains-Research/lca-ci-builds-repair/tree/ebf12dad7a97c3c0cdc38705403d8bc8ddde47dc).

Licença: "All the data is collected from repositories published under permissive licenses (MIT, Apache-2.0, BSD-3-Clause, and BSD-2-Clause). The datapoints can be removed upon request." O card não declara licença própria nos metadados. Os dados são usados com atribuição a essa fonte, e pedidos de remoção são atendidos pelo contato `lca@jetbrains.com`, conforme o card.

Resultados: a serem publicados após a rodada de teste.

## Limites

Não há usuários reais nem operação em produção. As falhas usadas nos testes vêm de uma aplicação de demonstração com falhas plantadas e de bases públicas de falhas de CI.

## Licença

[MIT](LICENSE)
