# Incident Copilot

Copiloto de incidentes e CI/CD: diante de uma falha de CI ou de um alerta, investiga logs, commits e documentação, explica a causa provável com evidências e propõe um PR de correção para aprovação humana.

> **Status:** diagnóstico offline funcional (CLI `collect`, `diagnose` e `eval`, com modos replay/record/live e avaliação go/no-go), avaliado também em 48 falhas reais de projetos públicos (veja "Avaliação em falhas reais"). A especificação está em [`docs/spec.md`](docs/spec.md).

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

# 5. Falhas reais (dataset público de revisão fixa)
uv run incident-copilot lca fetch                      # baixa o parquet na revisão fixada e confere o sha256
uv run incident-copilot lca import                     # grava gabarito, rótulo, origem e divisão dos casos
uv run incident-copilot lca eval --split dev           # avalia a divisão dev (--mode replay|record|live)
uv run incident-copilot lca eval --split test          # só roda com a configuração congelada
uv run incident-copilot lca report --split test \
  --baseline "sintético só log=reports/72d3022a7668-meta_muse-ember-1.1_free/results.json" \
  --baseline "sintético com diff=reports/82712df39bb2-meta_muse-ember-1.1_free/results.json" \
  --error-analysis evals/real/error_analysis.yaml
uv run incident-copilot lca report --split dev --error-analysis /caminho/inexistente
```

`lca eval --split test` se recusa a rodar a menos que a configuração (hash), a árvore `src/` e a revisão do dataset batam com `evals/real/frozen.yaml`. Em `--mode replay`, a árvore `src/` não é conferida. O replay só lê as respostas gravadas, e uma mudança de código que altere o contexto falha com gravação ausente. Assim, a rodada publicada continua reproduzível pela CLI depois de mudanças no código. `lca report --split dev` precisa de `--error-analysis` apontando para um arquivo sem ids de teste ou para um caminho inexistente; o padrão (`evals/real/error_analysis.yaml`) lista casos de teste.

### Cota e retomada

A cota dos modelos gratuitos do OpenRouter é de 20 requisições por minuto e 50 por dia, ou 1000 por dia
em contas com pelo menos US$ 10 em créditos. Ajuste `limits.requests_per_day` no TOML conforme a conta.
Os créditos não são usados: a configuração só aceita modelos `:free`. Ao atingir o limite
(ou um 429), o `eval` para com código de saída 0 e `stopped_reason` no relatório. Rode o mesmo
comando de novo depois: os casos concluídos em `results.json` são pulados e a execução continua.
Em `replay`, uma gravação ausente encerra com código 1.

Regerar as gravações sintéticas dos testes (sem rede):
`uv run python scripts/make_test_recordings.py`.

## Diagnóstico online

Diagnostica falhas de CI de um repositório sandbox assim que elas acontecem. Em cinco linhas:

1. O GitHub Actions do sandbox envia o evento `workflow_run` para o smee.io, e o cliente do smee repassa para o `serve`.
2. O `serve` confere a assinatura, filtra (só falhas de repositórios da lista permitida) e enfileira o job no Postgres. Na subida, ele também recupera as falhas perdidas nas últimas horas.
3. O `worker` pega o job, coleta run, logs e diff pela API do GitHub e roda o mesmo grafo de diagnóstico do modo offline, em `live`.
4. O diagnóstico fica na tabela `diagnoses` e é consultado pela CLI.
5. Com `publish = "comment"`, o worker também publica um comentário no commit que falhou (no máximo um por falha).

### Comandos

```bash
uv run incident-copilot db migrate              # aplica as migrações em DATABASE_URL
uv run incident-copilot serve                   # receptor do webhook (--host, --port; padrão 127.0.0.1:8000)
uv run incident-copilot worker                  # consome a fila; SIGTERM/SIGINT encerram limpo
uv run incident-copilot diagnoses list          # diagnósticos mais recentes
uv run incident-copilot diagnoses show <id>     # um diagnóstico completo
```

Variáveis de ambiente (em `.env`, que não é commitado). O compose não repassa o `.env` inteiro: cada serviço recebe só as variáveis da coluna "quem lê" (o `migrate`, só `DATABASE_URL`).

| variável | quem lê | observação |
| --- | --- | --- |
| `DATABASE_URL` | todos | no compose, é montada a partir de `POSTGRES_*` e aponta para o host `postgres` |
| `GITHUB_READ_TOKEN` | `serve`, `worker` | token de leitura (veja "Tokens e proteções") |
| `GITHUB_COMMENT_TOKEN` | `worker` | só é lido com `publish = "comment"` |
| `GITHUB_WEBHOOK_SECRET` | `serve` | o mesmo segredo configurado no webhook |
| `OPENROUTER_API_KEY` | `worker` | chave do OpenRouter (modelos `:free`) |
| `POSTGRES_PASSWORD` | compose | obrigatório; `POSTGRES_USER` e `POSTGRES_DB` têm padrão `incident` |

### Configuração

Em `incident-copilot.toml`. O `serve` e o `worker` aceitam `--config` ou a variável `INCIDENT_COPILOT_CONFIG` e imprimem na subida o caminho usado. No compose, o arquivo não entra na imagem: o `incident-copilot.toml` do host é montado só para leitura em `/config/incident-copilot.toml`. Depois de editar o TOML (por exemplo, `publish` ou `allowed_repos`), `docker compose restart serve worker` basta, sem rebuild.

| chave | padrão | efeito |
| --- | --- | --- |
| `[online] allowed_repos` | `[]` | repositórios (`dono/nome`) cujos eventos são aceitos; os demais são ignorados |
| `[online] publish` | `"off"` | `"off"` só registra o diagnóstico; `"comment"` publica o comentário no commit |
| `[online] recovery_window_hours` | `48` | janela, em horas, da recuperação de falhas perdidas na subida do `serve` |
| `[online] max_diff_bytes` | `1000000` | teto de bytes do diff coletado |
| `[queue] lease_seconds` | `600` | tempo que um job pode ficar com um worker antes de ser retomado |
| `[queue] max_attempts` | `3` | tentativas antes de o job virar `dead` |
| `[queue] backoff_seconds` | `[60, 300, 1500]` | espera entre tentativas |
| `[queue] poll_interval_seconds` | `5` | espera do worker com a fila vazia |
| `[queue] shutdown_grace_seconds` | `30` | prazo para terminar o job atual ao receber SIGTERM |
| `[queue] rate_limited_retry_seconds` | `600` | espera após um 429 do provedor |

### Demonstração passo a passo

1. **Tokens.** Crie dois tokens fine-grained, restritos ao repositório sandbox, com as permissões de "Tokens e proteções". Copie `GITHUB_READ_TOKEN` e, se for publicar, `GITHUB_COMMENT_TOKEN` para o `.env`.
2. **Canal e webhook.** Crie um canal em [smee.io](https://smee.io). No sandbox, em Settings, Webhooks, adicione um webhook com a URL do canal, content type `application/json`, um segredo (o mesmo de `GITHUB_WEBHOOK_SECRET`) e só o evento *Workflow runs*.
3. **Ambiente.** Preencha o `.env` com as variáveis da tabela acima, incluindo `POSTGRES_PASSWORD`, e ajuste `allowed_repos` no TOML.
4. **Smee no host.** `smee -u <canal> -t http://localhost:8000/webhook`.
5. **Subir.** `docker compose up --build`. O `migrate` roda antes do `serve` e do `worker`.
6. **Quebrar o sandbox.** Faça um push que falhe o CI do sandbox, por exemplo uma violação de lint.
7. **Ver o resultado.** `docker compose run --rm serve diagnoses list` e `docker compose run --rm serve diagnoses show <id>`. Com `publish = "comment"`, o comentário aparece no commit.

`POSTGRES_PASSWORD` deve ser seguro para URL (sem `@`, `/`, `:`, `?`, `#` ou `%`), porque entra na `DATABASE_URL`.

O banco do compose serve para rodar a demonstração, não para os testes: os testes com o marcador `db` só aceitam Postgres em `localhost` (veja `tests/db/conftest.py`). O worker monta `./.incident-copilot` para dividir a cota diária com os evals; a pasta precisa ser gravável pelo uid 1000 do container.

### Tokens e proteções

- **Leitura:** fine-grained, só no sandbox, com *Actions*, *Contents* e *Metadata* em read.
- **Escrita:** fine-grained, só no sandbox, com *Contents: write* e *Metadata: read*, com validade de no máximo 30 dias. Só é necessária com `publish = "comment"`.
- **Ruleset:** no sandbox, bloqueie push direto na `main` com um ruleset (Settings, Rules), para que um token vazado não altere a `main` sem PR.
- **Cliente de escrita restrito:** o token de escrita só faz `POST /repos/{dono}/{repo}/commits/{sha}/comments`. Qualquer outra requisição com ele é recusada antes de sair. A busca do marcador (um comentário por falha) usa o token de leitura.
- **Mesma conta nos dois tokens:** com `publish = "comment"`, o worker descobre na subida o login da conta com `GET /user`, usando o token de leitura, e só aceita o marcador em comentários dessa conta (um marcador forjado por terceiros é ignorado). Os tokens de leitura e de escrita devem ser da mesma conta. Se `GET /user` falhar, o worker não sobe; se o comentário publicado vier de outra conta, o worker registra um aviso no log.
- **Modelo sem ferramentas:** o modelo não tem ferramentas e nunca vê os tokens. Logs e diffs são tratados como dados, nunca como instrução. O token de escrita nunca deve ser exposto a ferramentas de um agente.

Achado: comentar em commit exige *Contents: write* na prática, apesar de o cabeçalho `x-accepted-github-permissions` indicar `contents=read` (testado com o token de leitura: 403). A alternativa de menor privilégio é comentar numa issue fixa do sandbox, com *Issues: write*, que não dá acesso a arquivos. Ela foi registrada e descartada em favor de manter o diagnóstico junto do commit. Detalhes em `docs/features/2026-12-14-1049-diagnostico-online/`.

### Riscos conhecidos

- **Vazamento do token de escrita.** O dano fica limitado ao sandbox. O ruleset e a validade curta reduzem o risco.
- **Teto do log dividido entre jobs.** Com vários jobs falhando, a parte de cada um diminui e pode cortar o trecho relevante.
- **Cota esgotada no meio de um diagnóstico.** As chamadas já feitas se perdem. Elas são registradas no `last_error` do job, e o grafo roda inteiro no dia seguinte.
- **Um worker por padrão.** A cota diária é única e compartilhada com os evals.
- **Janela no desligamento.** Depois do prazo do SIGTERM, uma corrida rara pode duplicar um comentário ou perder um diagnóstico.
- **Cota dividida com os evals no macOS.** O `flock` do `limits.json` não atravessa o bind mount do Docker Desktop: com eval no host e worker no container ao mesmo tempo, a contagem pode perder incrementos. Não rode evals no host com o worker no ar, ou rode-os pelo próprio container.

## Resultados

Viabilidade em falhas sintéticas, com o prompt v3, mantida como histórico. Não é uma medida de acurácia geral. Modelo `meta/muse-ember-1.1:free`, 20 falhas sintéticas do repositório cobaia:

- Acerto de categoria: 95%
- Arquivo suspeito no topo: 95%
- Veredito: **go** (limiares: categoria >= 70% e arquivo no topo >= 60%)

Relatório completo: [`reports/c4ff8232f58b-meta_muse-ember-1.1_free/report.md`](reports/c4ff8232f58b-meta_muse-ember-1.1_free/report.md).

Caso novo (fora dos 20 e não usado na escolha do modelo): `f021-coupon-code-normalization`, diagnosticado ao vivo com acerto de categoria, arquivo, linha e evidência. Relatório: [`reports/a41ccce75128-meta_muse-ember-1.1_free/report.md`](reports/a41ccce75128-meta_muse-ember-1.1_free/report.md). Os casos novos ficam em `fixtures/holdout/` e não entram nos números acima.

Com o prompt `v5`, os mesmos 20 casos foram regravados como linha de base da avaliação real:
- com diff: arquivo no topo 95% (19/20) ([relatório](reports/82712df39bb2-meta_muse-ember-1.1_free/report.md));
- só log: arquivo no topo 65% (13/20) ([relatório](reports/72d3022a7668-meta_muse-ember-1.1_free/report.md)).

O holdout `f021` é um caso só. Com o `v5`, ele acertou de novo categoria, arquivo, linha e evidência (1/1). Com n=1, isso não é uma taxa de acerto.

Ressalvas:

- O dataset é pequeno e plantado pelo próprio autor: uma mudança por falha, com o diff incluso no contexto.
- O modelo e o `max_tokens` foram escolhidos usando 3 dos 20 casos (f001, f011 e f015), que também entram na avaliação.
- Com n=20, a incerteza é de cerca de ±10 pontos percentuais.
- A latência vem de uma única rodada em modo `record`. Casos respondidos a partir de gravação não têm latência real e ficam fora de p50/p95 (no relatório, f001 aparece como `n/d (replay)`, por isso a latência foi medida em 19 de 20 casos).

## Avaliação em falhas reais

Fonte: dataset [`JetBrains-Research/lca-ci-builds-repair`](https://huggingface.co/datasets/JetBrains-Research/lca-ci-builds-repair), revisão fixa [`ebf12dad7a97c3c0cdc38705403d8bc8ddde47dc`](https://huggingface.co/datasets/JetBrains-Research/lca-ci-builds-repair/tree/ebf12dad7a97c3c0cdc38705403d8bc8ddde47dc).

Licença: "All the data is collected from repositories published under permissive licenses (MIT, Apache-2.0, BSD-3-Clause, and BSD-2-Clause). The datapoints can be removed upon request." O card não declara licença própria nos metadados. Os dados são usados com atribuição a essa fonte, e pedidos de remoção do dataset vão para `lca@jetbrains.com`, conforme o card. Este repositório também remove um caso a pedido, apagando-o da divisão, do gabarito, dos rótulos, das gravações e dos relatórios.

Resultados: avaliação descritiva, sem veredito go/no-go. Modelo `meta/muse-ember-1.1:free`, prompt `v5`, condição **só log**: sem diff e sem metadados. O plano de análise ([`evals/real/analysis-plan.md`](evals/real/analysis-plan.md)) e o congelamento do prompt, da configuração, do código e do dataset foram commitados antes da rodada. O gabarito vem do diff da correção, e os rótulos de categoria foram revisados antes de qualquer chamada ao modelo.

São 68 falhas reais de 29 repositórios, divididas em 20 casos de dev, usados para ajustar o prompt (1 iteração), e 48 de teste, rodados uma única vez. Todos os números abaixo são do teste, com intervalo de Wilson de 95%.

| conjunto | n | arquivo no topo | linha próxima (±5) |
| --- | --- | --- | --- |
| total | 48 | 83,3% (40/48; IC 70,4–91,3%) | 45,8% (22/48; IC 32,6–59,7%) |
| correção em código | 36 | 80,6% (29/36; IC 65,0–90,2%) | 47,2% (17/36; IC 32,0–63,0%) |
| correção só em testes | 12 | 91,7% (11/12; IC 64,6–98,5%) | 41,7% (5/12; IC 19,3–68,0%) |
| lint | 32 | 84,4% (27/32; IC 68,2–93,1%) | 40,6% (13/32; IC 25,5–57,7%) |
| não lint | 16 | 81,2% (13/16; IC 57,0–93,4%) | 56,2% (9/16; IC 33,2–76,9%) |

Nos 48 casos, saída inválida foi 0% (0/48) e evidência válida, 100% (48/48). A categoria acertou 97,8% (45/46) dos casos rotulados.

Por dificuldade do dataset, o arquivo no topo acertou:

| dificuldade | casos | acerto | IC |
| --- | --- | --- | --- |
| 0 | 21/25 | 84,0% | 65,3–93,6% |
| 1 | 3/5 | 60,0% | 23,1–88,2% |
| 2 | 13/14 | 92,9% | 68,5–98,7% |
| 3 | 3/4 | — | — |

A dificuldade 3 tem n < 5, então não sustenta conclusão.

Comparação de arquivo no topo com as falhas sintéticas, no mesmo prompt `v5`:

| conjunto | arquivo no topo |
| --- | --- |
| real, só log | 83,3% (40/48; IC 70,4–91,3%) |
| sintético, só log | 65,0% (13/20; IC 43,3–81,9%) |
| sintético, com diff | 95,0% (19/20; IC 76,4–99,1%) |

O real ficou acima do sintético só com log. A hipótese é que os logs reais costumam citar o arquivo da correção, independentemente de ser lint (lint 84,4% e não lint 81,2% são praticamente iguais). No sintético, o diff valia cerca de 30 pontos.

**Análise de sensibilidade (pré-registrada):** sem os casos do único repositório que também aparece no dev (`encode/starlette`), o arquivo no topo fica em 82,6% (38/46).

**Análise dos erros:** 26 dos 48 casos erraram o arquivo ou a linha, e cada um recebeu um motivo de uma lista fechada, com justificativa (`evals/real/error_analysis.yaml`):
- **18 casos, causa fora do log.** Em boa parte são formatadores, como black, isort e pyupgrade, que citam só o arquivo, sem a linha. Há também ferramentas que apontam a linha onde o erro aparece, e não a linha corrigida.
- **4 casos, log cortado pelo orçamento de contexto.**
- **4 casos, outro.**

O modelo acha o arquivo com frequência, e a linha fica limitada pelo que o log mostra.

Custo e latência da rodada de teste (métricas complementares pré-registradas, calculadas a partir do `results.json`; só números descritivos, sem custo em dólar, porque os modelos são `:free`): 48 chamadas, 136.421 tokens de entrada e 72.557 de saída, latência p50 6,4 s e p95 11,6 s, medida em 48 de 48 casos.

Motivo do erro cruzado com dificuldade e com tipo de correção (26 casos que erraram arquivo ou linha; entre parênteses, o total de casos do recorte):

| recorte | causa fora do log | log cortado | outro | erros |
| --- | --- | --- | --- | --- |
| dificuldade 0 (25) | 9 | 1 | 4 | 14 |
| dificuldade 1 (5) | 1 | 1 | 0 | 2 |
| dificuldade 2 (14) | 7 | 1 | 0 | 8 |
| dificuldade 3 (4) | 1 | 1 | 0 | 2 |
| correção em código (36) | 13 | 2 | 4 | 19 |
| correção só em testes (12) | 5 | 2 | 0 | 7 |

Esses dois recortes e as métricas acima estavam previstos no plano de análise, mas não saíram no relatório gerado; foram calculados depois da rodada e publicados aqui. Os números da rodada não mudaram, só a apresentação.

Relatório completo: [`reports/real/f917abedf329-meta_muse-ember-1.1_free/report.md`](reports/real/f917abedf329-meta_muse-ember-1.1_free/report.md).

Ressalvas:

- As gravações e os relatórios comitados contêm trechos curtos do log citados como evidência pelo modelo, nunca o log inteiro nem o corpo da requisição.
- O n é pequeno. Os intervalos são largos e a leitura é descritiva, sem teste de hipótese.
- O gabarito considera certos todos os arquivos e linhas do diff da correção. Uma correção ampla aumenta as chances de acerto.
- Em 2 casos (lca-188 e lca-189) o modelo repetiu o arquivo e a linha do log, mas o caminho era relativo a um subdiretório e não casou com o gabarito. Foram contados como erro, porque a regra de comparação não foi mudada depois da rodada.
- O mesmo ID de modelo gratuito foi atendido por dois provedores (Meta em 32 respostas, Google em 16). Repetir a rodada pode dar números diferentes.
- O dataset é dominado por lint (43 de 68 casos), por isso o recorte lint × não lint aparece acima.

## Limites

Não há usuários reais nem operação em produção. As falhas usadas nos testes vêm de uma aplicação de demonstração com falhas plantadas e de bases públicas de falhas de CI.

## Licença

[MIT](LICENSE)
