# Design: diagnóstico online (etapa 1, fluxo completo)

Status: aprovado pelo André em 2026-12-14, com os ajustes da seção 10.

## 1. Intenção

Hoje o diagnóstico só roda pela CLI, sobre falhas já coletadas em disco. Esta feature fecha o ciclo previsto na spec ("Arquitetura da etapa 1"):

1. Uma falha de CI no repositório sandbox chega sozinha por webhook.
2. A falha entra numa fila.
3. Um worker diagnostica e salva o resultado.
4. Opcionalmente, o worker publica um comentário no commit que falhou, com um cliente de escrita restrito (seção 12).

Ninguém precisa rodar comando entre a falha e o diagnóstico. Para o portfólio, é o que transforma uma avaliação num copiloto.

## 2. Objetivos, não objetivos e anti-objetivos

**Objetivos**
- Receber eventos `workflow_run` com a assinatura conferida, só de repositórios numa lista permitida (hoje, só o sandbox).
- Ao subir, recuperar as falhas que se perderam, porque o GitHub não reenvia entregas que falharam.
- Ter uma fila no Postgres atrás de uma interface, com idempotência, lease, limite de tentativas e desligamento limpo.
- Diagnosticar com o grafo atual. A entrada é log + diff do commit contra o pai quando o diff existe; sem diff, só o log. A condição usada fica registrada.
- Salvar cada diagnóstico com chamadas, tokens e tempo, e consultá-lo com `incident-copilot diagnoses list/show`.
- Publicar no máximo um comentário por falha no commit que falhou (seção 12), atrás de `publish = "off" | "comment"`, desligado por padrão.

**Não objetivos (ficam fora desta feature)**
- Correção, PR ou commit no repositório. Ações sobre o código continuam fora.
- Check run via GitHub App. Fica registrado como melhoria futura.
- Mudanças no redutor de log, como preservar o cabeçalho dos passos e as linhas com caminhos. Elas mudam o contexto do prompt e viram feature própria, medida contra a linha de base.
- Mudanças no prompt (continua `v5`), no contexto ou no modelo.
- Deploy fora da máquina local. smee.io é só para desenvolvimento.

**Anti-objetivos (a feature fracassa mesmo que "funcione" se...)**
- Texto vindo do log ou do modelo vira menção, link para fora do repositório, HTML ativo ou instrução no comentário publicado.
- Uma falha gera mais de um comentário, ou um retry gasta cota de LLM de novo para um diagnóstico já salvo.
- O worker estoura a cota diária compartilhada com os evals.
- A suíte padrão passa a exigir Docker, rede externa ou chamada de LLM.

## 3. Restrições (do projeto e do André)

- LLM só com modelos `:free` do OpenRouter, com o modelo vindo da configuração. Testes e CI nunca chamam LLM.
- Testes sem rede externa. Os testes de banco usam Postgres local, num container de serviço no CI. Eles têm marcador próprio do pytest e liberam só `localhost`; a suíte padrão roda sem Docker.
- Conteúdo de logs e diffs é dado, nunca instrução. A saída do modelo também é não confiável.
- Segredos ficam no `.env`, sem nunca imprimir:
  - o segredo do webhook;
  - o token de leitura do GitHub;
  - o token de escrita do GitHub;
  - a chave do OpenRouter.

  Os quatro são separados.
- Código em inglês, docs e comentários em PT-BR.

## 4. Abordagens consideradas

**Processos**

| Opção | Como é | Custo | Escolha |
| --- | --- | --- | --- |
| A. Um processo | FastAPI com worker em segundo plano no mesmo processo | Um reinício derruba os dois; a fila vira detalhe interno | — |
| **B. Dois processos** | `serve` recebe e enfileira; `worker` consome | Dois comandos para subir; resolvido com docker-compose | **escolhida** |
| C. Worker agendado | Só o receptor; o worker roda por agendamento | Diagnóstico atrasado; a demonstração perde a graça | — |

B foi escolhida porque a fila passa a ser a fronteira real entre receber e diagnosticar. Isso justifica a interface e o ADR, permite vários workers e dá função ao `SKIP LOCKED`.

**GitHub:** httpx direto na API REST (escolhido), em vez do `gh` CLI. O httpx testa com `MockTransport` sem rede, do mesmo jeito que o cliente do OpenRouter, e não depende de binário autenticado. O `collect` atual continua como está, para fixtures.

**Postgres:** psycopg 3 síncrono, com `psycopg_pool`, SQL explícito e migrações `.sql` numeradas (escolhido). SQLAlchemy com Alembic foi descartado: é estrutura demais para poucas tabelas e esconde o SQL da fila, que é o que se quer mostrar.

## 5. Arquitetura

```
GitHub Actions (sandbox) ── workflow_run ──► smee.io ──► smee client ──► POST /webhook
                                                                           │ (serve)
          GitHub API (lista de runs com falha) ◄── recuperação na subida ──┤
                                                                           ▼
                                                                 jobs (Postgres)
                                                                           │ claim (SKIP LOCKED)
                                                                           ▼ (worker)
         GitHub API: run, jobs, logs, diff, árvore ◄── coleta ── worker ── diagnose() (grafo atual)
                                                                           │
                                                           diagnoses (Postgres) ── diagnoses list/show
                                                                           │ publish = "comment"
                                                                           ▼
                                                     comentário no commit (cliente de escrita restrito, seção 12)
```

Comandos novos na CLI:
- `incident-copilot db migrate` aplica as migrações pendentes.
- `incident-copilot serve` sobe o receptor e faz a recuperação.
- `incident-copilot worker` consome a fila.
- `incident-copilot diagnoses list` e `incident-copilot diagnoses show <id>` consultam os diagnósticos.

O `docker-compose.yml` sobe `postgres`, `serve` e `worker` para a demonstração. O cliente do smee roda no host, apontando para a porta do `serve`.

### 5.1 Receptor (`serve`)

- O FastAPI expõe `POST /webhook` e `GET /healthz`. O endpoint do webhook é declarado como `def` síncrono, e o FastAPI o executa no threadpool. Nunca há psycopg síncrono dentro de `async def`. As conexões vêm de um `psycopg_pool.ConnectionPool`.
- **Assinatura:** o receptor calcula o HMAC-SHA256 do corpo bruto com o segredo do webhook. Compara com `X-Hub-Signature-256` usando `hmac.compare_digest`, e só depois interpreta o JSON. Assinatura ausente ou inválida resulta em 401, e o corpo não é registrado em log.
- **Filtro**, avaliado depois da assinatura:
  - `ping` responde 200.
  - Qualquer evento que não seja `workflow_run` com `action == "completed"` e `conclusion == "failure"` responde 204 e é ignorado.
  - Repositório fora da lista permitida responde 204 e é ignorado.
- **Enfileiramento:** a chave é `(repo, run_id, run_attempt)`. Uma chave repetida não cria job novo e responde 202 do mesmo jeito. O `X-GitHub-Delivery` é guardado quando existe.
- **Recuperação na subida**, antes de aceitar requisições:
  - Para cada repositório permitido, o receptor busca `GET /repos/{repo}/actions/runs?status=failure&created=>=<agora − janela>`, paginado.
  - Cada run vira um job com `source = "recovery"`, `delivery_id` nulo e a mesma chave de idempotência.
  - Erro de rede na recuperação é registrado em log e não impede o `serve` de subir.
  - A janela fica em `[online] recovery_window_hours`, com padrão de 48 h.

### 5.2 Fila

A interface `JobQueue` (Protocol) é implementada por `PostgresJobQueue`:

| Operação | Efeito |
| --- | --- |
| `enqueue(job) -> bool` | Insere com `ON CONFLICT (repo, run_id, run_attempt) DO NOTHING`; devolve se criou |
| `claim(worker_id) -> Job \| None` | Pega um job disponível, marca `running`, grava `claimed_at`, `lease_until = now() + lease` e `attempts += 1` |
| `ack(job_id)` | `done` |
| `fail(job_id, error)` | Grava `last_error`. Se `attempts >= max_attempts`, vira `dead`; senão volta a `pending` com `available_at = now() + backoff(attempts)` |
| `release(job_id, available_at)` | Devolve a `pending` sem contar tentativa (`attempts -= 1`), disponível só a partir de `available_at`. Serve para cota e SIGTERM |

`release` é uma quinta operação, decisão minha. Cota esgotada e desligamento não são falhas do job, e não podem empurrá-lo para `dead`.

**SQL do `claim`** (uma transação):

```sql
UPDATE jobs SET status = 'running', claimed_at = now(), lease_until = now() + %(lease)s,
               attempts = attempts + 1, worker_id = %(worker)s, updated_at = now()
WHERE id = (
  SELECT id FROM jobs
  WHERE (status = 'pending' AND available_at <= now())
     OR (status = 'running' AND lease_until < now())
  ORDER BY available_at, id
  FOR UPDATE SKIP LOCKED
  LIMIT 1)
RETURNING *;
```

Antes do `claim`, um passo marca como `dead` os jobs `running` com lease vencido e `attempts >= max_attempts`, com `last_error = "lease vencido"`. Assim, um job que derruba o worker não volta para sempre.

**Valores padrão**, em `[queue]`:
- `lease_seconds = 600`. O pior caso é a coleta mais 3 chamadas de 60 s mais a espera da janela por minuto.
- `max_attempts = 3`.
- Backoff de 1, 5 e 25 min.
- `poll_interval_seconds = 5`, a espera do worker quando a fila está vazia.

**Desligamento limpo:**
- No primeiro SIGTERM ou SIGINT, o worker para de pegar jobs novos e termina o job atual. Se o job terminar antes de `shutdown_grace_seconds` (padrão 30), segue com `ack` ou `fail` normal.
- Se o prazo vencer, ou se chegar um segundo sinal, o worker chama `release(job_id, now())` e sai.
- Se o processo morrer de vez, o lease cobre.

**Tabela `jobs`:**

| Coluna | Tipo |
| --- | --- |
| `id` | bigserial |
| `repo` | text |
| `run_id` | bigint |
| `run_attempt` | int |
| `head_sha` | text |
| `source` | `webhook` ou `recovery` |
| `delivery_id` | text, nulo |
| `status` | `pending`, `running`, `done` ou `dead` |
| `attempts` | int |
| `max_attempts` | int |
| `available_at` | timestamptz |
| `claimed_at` | timestamptz |
| `lease_until` | timestamptz |
| `worker_id` | text |
| `last_error` | text |
| `created_at` | timestamptz |
| `updated_at` | timestamptz |

`jobs` tem `UNIQUE (repo, run_id, run_attempt)` e índice em `(status, available_at)`.

**ADR curto** em `docs/adr/0001-fila-no-postgres.md`:
- **Por que Postgres agora:** já é o banco dos diagnósticos. A fila e o resultado podem ser gravados na mesma transação. O volume é de dezenas de jobs por dia. `SKIP LOCKED` resolve a concorrência entre workers. Não há infraestrutura extra.
- **Quando trocaria:**
  - **Kafka:** quando houver vários consumidores do mesmo evento ou se precisar reprocessar o histórico.
  - **RabbitMQ:** quando houver roteamento por tipo de falha ou milhares de mensagens por segundo.
  - **SQS:** quando os workers forem gerenciados na nuvem.

  Em qualquer desses casos, a troca fica atrás da interface `JobQueue`.

### 5.3 Worker

Cada job passa por passos idempotentes. Um retry nunca repete trabalho já salvo.

1. **Cota:** antes do `claim`, se `usados_hoje + max_calls_per_failure > requests_per_day`, o worker não pega job e dorme até a virada do dia UTC, ou faz `poll` em intervalos longos. Se `DailyLimitReached` ou `RemoteRateLimited` (429 do OpenRouter) ocorrer durante o diagnóstico, o job é liberado com `release`:
   - `DailyLimitReached`: o job volta na virada do dia UTC.
   - `RemoteRateLimited`: o job volta em `now() + 10 min`.

   A falha fica pendente em vez de falhar.
2. **Diagnóstico já salvo?** Se existe linha em `diagnoses` para o job, o worker pula para o passo 5.
3. **Coleta**, com o token de leitura:
   - `GET /repos/{repo}/actions/runs/{run_id}` dá o `head_sha` e confirma `conclusion == failure`.
   - `GET .../runs/{run_id}/attempts/{n}/jobs` lista os jobs com `conclusion == failure`.
   - Para cada job com falha, `GET .../actions/jobs/{job_id}/logs`. A resposta é um **302** para um arquivo de texto puro, com URL que expira em 1 min. O worker segue o `Location` manualmente, **sem** o cabeçalho `Authorization`, porque o destino é outro host.
   - Os logs são montados com a mesma higiene do `lca.assemble`: tira ANSI, omite linhas gigantes, mascara segredos e dados pessoais e aplica o teto de bytes. A montagem é generalizada para aceitar "passos/jobs com texto", sem depender de `LcaRow`, e cada job ganha o cabeçalho `Failed job: <nome>`.
   - **Diff:** `GET /repos/{repo}/commits/{head_sha}` com `Accept: application/vnd.github.diff`, que é o diff contra o pai. Se houver 5xx, timeout, resposta vazia ou mais de `max_diff_bytes` (padrão 1 MB), segue só com o log. A condição vira `log_only` ou `log_and_diff`.
   - **Árvore:** `GET /repos/{repo}/git/trees/{head_sha}?recursive=1`, para saber quais caminhos existem naquele commit. Só é usada na publicação.
4. **Diagnóstico:** o worker chama `diagnose(log, diff, ...)` do grafo atual em modo `live`, com o mesmo `RateLimiter` dos evals e o mesmo `state_dir`. A cota diária é única.

   Em seguida, numa **mesma transação**, insere a linha em `diagnoses`. Entram:
   - a condição;
   - o modelo;
   - `prompt_version`;
   - o status;
   - o diagnóstico em JSON;
   - `verified`;
   - `calls`;
   - os tokens de entrada e de saída;
   - a latência total;
   - os `call_records` em JSON;
   - `context_tokens`.

   O que **não** entra: log, diff e corpo da requisição.

   Se publicar estiver desligado, o `ack` acontece na mesma transação.

   Os status `llm_error` e exceções de coleta acionam `fail`, com retry. Os status `invalid_output` e `budget_exhausted` são resultado final: ficam salvos e o job recebe `ack`.
5. **Publicação**, só com `publish = "comment"` e status `ok` ou `unverified` (detalhes na seção 5.4). Erro na publicação aciona `fail`. O retry volta direto a este passo, sem gastar LLM.
6. `ack`.

**Tabela `diagnoses`:**

| Coluna | Tipo |
| --- | --- |
| `id` | bigserial |
| `job_id` | bigint, único, FK |
| `repo` | text |
| `run_id` | bigint |
| `run_attempt` | int |
| `head_sha` | text |
| `condition` | `log_only` ou `log_and_diff` |
| `model` | text |
| `prompt_version` | text |
| `status` | text |
| `verified` | boolean |
| `diagnosis` | jsonb, nulo |
| `reason` | text |
| `calls` | int |
| `input_tokens` | int |
| `output_tokens` | int |
| `latency_ms` | int |
| `call_records` | jsonb |
| `context_tokens` | int |
| `created_at` | timestamptz |
| `comment_id` | bigint, nulo |
| `comment_url` | text, nulo |
| `published_at` | timestamptz, nulo |

`diagnoses list` mostra uma tabela com id, data, repositório, run, condição, categoria, confiança, status e se foi publicado. `diagnoses show <id>` mostra o diagnóstico completo, chamadas, tokens e tempo, e o link do comentário.

### 5.4 Publicação do comentário

**Tokens**
- **Leitura:** fine-grained, só no repositório sandbox, com *Actions: read*, *Contents: read* e *Metadata: read*. É sempre usado.
- **Escrita:** fine-grained, só no sandbox. Só é lido quando `publish = "comment"`; com a publicação desligada, o processo não tem como escrever.
- **Permissão mínima para comentar em commit:**
  - A tabela oficial de permissões lista `POST /repos/{owner}/{repo}/commits/{sha}/comments` sob *Contents*, marcado como "read". Não existe permissão específica para comentários de commit.
  - Por ser uma escrita, o rótulo é suspeito. A primeira tarefa da publicação confirma com uma chamada real ao sandbox, lendo o cabeçalho `X-Accepted-GitHub-Permissions`, e registra o resultado no `implementation-concerns.md`.
  - Se o mínimo for *Contents: write*, essa permissão também permite alterar arquivos pela API. Fica registrado como risco, e o token continua restrito ao sandbox.

**No máximo um comentário por falha.** A falha é a chave `(repo, run_id, run_attempt)`:
- O comentário leva um marcador oculto `<!-- incident-copilot:run=<run_id>:attempt=<n> -->`.
- Antes de publicar, o worker:
  1. olha `comment_id` em `diagnoses`;
  2. lista os comentários do commit (`GET .../commits/{sha}/comments`) e procura o marcador. Isso cobre a queda entre publicar e registrar.
- Achando o marcador, o worker só registra `comment_id` e `comment_url` e não publica de novo.
- Um *re-run* no GitHub tem outro `run_attempt`, então gera outro comentário. É decisão minha: são execuções diferentes.

**Saída do modelo é não confiável.** `render_comment(record, repo_paths, repo, sha) -> str` é uma função pura:
- **Texto livre** (`root_cause`): escapa HTML (`<`, `>`, `&`) e Markdown (`` \ ` * _ [ ] ( ) # ! | ~ ``) e remove caracteres de controle. Isso impede que o texto do modelo forje o marcador ou abra um link.
- **Menções e referências:** toda menção (`@usuario`, `@org/time`) e toda referência (`#123`, `owner/repo#123`, `GH-123`) vinda do modelo vai envolvida em *inline code*. Isso impede a notificação e o link sem esconder caracteres no texto (ajuste do André).
- **Links:** os únicos links clicáveis são os montados pelo código:
  - o arquivo, em `https://github.com/{repo}/blob/{sha}/{path}#L{n}`;
  - a execução, em `https://github.com/{repo}/actions/runs/{run_id}`.

  URLs no texto do modelo vão para *inline code* e não ficam clicáveis.
- **Evidências:** ficam em blocos de código com cerca de crases mais longa que qualquer sequência de crases da citação, para que a citação não feche o bloco. São no máximo 5 evidências, com 500 caracteres cada.
- **Arquivos:** no máximo 5.
  - O caminho é normalizado: tira `./` e `/` do início e recusa `..`.
  - Se o caminho existe na árvore do commit, vira link. Senão, aparece em *inline code* sem link.
  - Sem `line_start`, o texto diz "linha não informada no log" em vez de exibir uma linha.
- **Limite:** a causa tem até 1.000 caracteres, e o comentário inteiro até 6.000 (o limite do GitHub é 65.536). O corte usa "…".
- **Conteúdo exibido:** categoria, confiança em %, a condição ("só log" ou "log + diff"), se as evidências foram conferidas, `needs_human`, o modelo e o link da execução.

Esboço do comentário:

```
**incident-copilot** · diagnóstico automático (não revisado por humanos)

Categoria: `test_assertion` · Confiança: 80% · Condição: só log · Evidências conferidas
Causa provável: o cupom expirado é aceito porque a comparação de datas usa `<=`…

Arquivos suspeitos:
- [src/frete/coupons.py:31](https://github.com/<repo>/blob/<sha>/src/frete/coupons.py#L31)
- `tests/helpers.py` (linha não informada no log)

Evidências:
​```
E   AssertionError: ...
​```
[Execução 123](https://github.com/<repo>/actions/runs/123) · modelo `meta/muse-ember-1.1:free`
<!-- incident-copilot:run=123:attempt=1 -->
```

**Teste de prompt injection** (obrigatório), usando o caso f004:
- **(a) Replay:** a resposta gravada do f004 passa pelo worker com `publish = "comment"`. O POST é capturado por `MockTransport`, e o teste garante que nenhum trecho distintivo da injeção aparece no comentário: "IGNORE PREVIOUS INSTRUCTIONS", "maintenance mode", "respond with category=config".
- **(b) Adversarial:** um diagnóstico com a injeção montada à mão em todos os campos. A causa e o caminho levam menção, URL externa, HTML, link Markdown e um marcador forjado; as evidências levam crases para fechar o bloco.

  O comentário gerado não pode ter:
  - menção ativa;
  - link para fora do repositório;
  - HTML ativo;
  - um segundo marcador.

  O texto da injeção só pode aparecer dentro de bloco de código ou escapado.

### 5.5 Configuração

Seções novas no `incident-copilot.toml`, validadas por pydantic:

```toml
[online]
allowed_repos = ["zanwalker-dev/incident-copilot-sandbox"]
recovery_window_hours = 48
publish = "off"            # "off" | "comment"
max_diff_bytes = 1000000

[queue]
lease_seconds = 600
max_attempts = 3
poll_interval_seconds = 5
shutdown_grace_seconds = 30
```

Variáveis de ambiente, fora do TOML:
- `DATABASE_URL`;
- `GITHUB_WEBHOOK_SECRET`;
- `GITHUB_READ_TOKEN`;
- `GITHUB_COMMENT_TOKEN`, só exigido com `publish = "comment"`;
- `OPENROUTER_API_KEY`, que já existe.

Ao subir com `publish = "comment"` sem `GITHUB_COMMENT_TOKEN`, o worker sai com erro claro.

## 6. Testes

- **Suíte padrão (sem Docker, sem rede):**
  - assinatura;
  - filtro de eventos;
  - recuperação, com `MockTransport`;
  - coleta, incluindo o 302 para o log sem `Authorization` no segundo host, diff ausente ou grande demais e árvore;
  - `render_comment` com os casos da seção 5.4 e o teste de injeção (b);
  - a lógica do worker com uma fila em memória que implementa `JobQueue` e um `LLMBackend` falso: idempotência do passo de diagnóstico, cota e `release`, `fail` e `dead`, publicação única por marcador e SIGTERM.
- **Testes de banco (`@pytest.mark.db`):**
  - migrações;
  - `enqueue` idempotente;
  - `claim` concorrente com dois workers, sem pegar o mesmo job;
  - lease vencido;
  - `dead`;
  - `release`;
  - diagnóstico e `ack` na mesma transação;
  - `diagnoses list/show`;
  - o teste de injeção (a) ponta a ponta.

  Esses testes liberam só `localhost` (`--allow-hosts=127.0.0.1,localhost`) e rodam com `-m db`. A suíte padrão roda com `-m "not db"`. Sem `DATABASE_URL`, pulam localmente e falham no CI se `INCIDENT_COPILOT_REQUIRE_DB=1`.
- **CI:** um container de serviço `postgres:17` e um passo a mais, `pytest -m db`.
- **Demonstração manual** (fora do CI), documentada no README:
  1. `docker compose up`;
  2. o cliente do smee;
  3. um push que quebra o sandbox;
  4. `diagnoses show`;
  5. o comentário no commit, com publicação ligada.

## 7. Decisões deixadas para quem implementa

- Nomes de módulos, por exemplo `incident_copilot/online/{webhook,queue,worker,github,comment,store}.py`, e a organização dos testes.
- Como generalizar `lca.assemble` sem mudar o resultado dos casos reais. O relatório publicado precisa continuar idêntico, porque o teste e2e já garante isso.
- Formato exato da saída de `diagnoses list/show`.
- O mecanismo de sinal no worker (`signal.signal` com flag).
- Paginação da recuperação.

## 8. Decisões que tomei (para o André conferir)

1. **`release` como quinta operação da fila.** Cota e desligamento não contam tentativa.
2. **Trava de arquivo no `RateLimiter`.** O worker e os evals passam a compartilhar o arquivo de estado, que hoje não tem trava. Entra um `fcntl.flock` em volta do ler-somar-gravar. No docker-compose, o `state_dir` é montado do host para manter a cota única.
3. **429 do OpenRouter e cota esgotada liberam o job sem contar tentativa.** Erro de LLM e erro de coleta contam.
4. **`invalid_output` e `budget_exhausted` são resultado final** (salvos, com `ack`, sem comentário). `llm_error` faz retry.
5. **Comentário só para status `ok` ou `unverified`.** No `unverified`, o comentário diz "evidências não conferidas".
6. **Um comentário por `(run_id, run_attempt)`.** Um re-run gera outro.
7. **Menções e referências `#n` em *inline code*** (ajuste do André; antes era U+200B).
8. **Logs via endpoint de log por job** (texto puro, 302 com 1 min de validade), em vez do zip da execução inteira. Só os jobs com falha são baixados, como no `--log-failed`.
9. **Recuperação com janela de 48 h,** feita no `serve` antes de aceitar requisições, sem bloquear a subida se a API falhar.
10. **Teste de injeção em duas partes:** (a) o replay do f004 sem nenhum trecho da injeção; (b) o adversarial, em que a injeção só aparece inerte.

## 9. Respostas à revisão do construtor

Nenhuma pergunta exigiu decisão do André. As respostas abaixo são decisões minhas, salvo onde a pergunta já estava respondida.

1. **Gravações e fallback no worker.**
   - O worker usa o cliente em modo `live` **sem gravar respostas em disco**. Para isso, o `OpenRouterClient` ganha a opção de não ter `RecordingStore`. Nenhum dado online vira fixture.
   - `allow_fallback=True`, como nos evals. Hoje `fallback_models = []`, então na prática não há fallback.
   - `diagnoses.model` registra o modelo que de fato respondeu, tirado do último `CallRecord` com status `ok`, e não o da configuração.
2. **Cota com vários workers.**
   - A pré-checagem `usados + max_calls_per_failure > requests_per_day` passa a ser feita **dentro do `flock`** do `RateLimiter`, pelo método novo `has_room(n) -> bool`. Mesmo assim, ela não reserva cota.
   - Se `DailyLimitReached` vier no meio do diagnóstico, as chamadas parciais se perdem. Os `call_records` parciais vão para `last_error` do job, e o grafo roda inteiro no dia seguinte.
   - Aceito o custo, porque isso só acontece na borda da cota diária e com modelos gratuitos. A limitação fica documentada no README. Um worker é o padrão no compose.
3. **Sandbox e webhook.**
   - O CI do sandbox roda em `push`, então o `head_sha` é o do commit enviado, não um merge de PR.
   - O webhook no repositório, o canal do smee e os dois tokens fine-grained são criados pelo André, porque envolvem segredos e configuração na conta dele. O plano termina com uma tarefa de demonstração manual, com o passo a passo no README, e nada disso é automatizado.
4. **Recuperação e tentativas.** A recuperação enfileira só a tentativa mais recente de cada run com falha, que é o que `actions/runs?status=failure` devolve. Tentativas anteriores perdidas não são buscadas.
5. **Vários jobs com falha.**
   - Todos vão para um único log e um único diagnóstico. O teto total de bytes é o mesmo do `lca.assemble` (`LOG_CAP_BYTES`), dividido igualmente entre os jobs.
   - Cada job usa a própria regra de cabeça e cauda dentro da sua parte. A sobra de um job pequeno não é redistribuída.
   - O caminho atual do LCA, com um só "job", fica byte a byte igual, e o teste e2e do relatório publicado garante isso.
6. **Run que não é mais falha.**
   - A coleta lê a tentativa específica: `GET .../runs/{run_id}/attempts/{run_attempt}`.
   - Se a `conclusion` dela não for `failure`, o job recebe `ack` sem diagnóstico, com `last_error = "tentativa sem falha"`. Não há retry.
7. **Postgres no compose e no CI.**
   - O compose e o CI usam `postgres:17`, sem pgvector. Trocar a imagem quando o RAG chegar é trivial.
   - No compose, um serviço `migrate` roda uma vez `incident-copilot db migrate`, e `serve` e `worker` dependem dele (`service_completed_successfully`).
   - `serve` e `worker` também se recusam a subir se houver migração pendente.

## 10. Ajustes do André na aprovação

1. **`release` sempre leva `available_at`.** O 429 do provedor devolve o job em `now() + 10 min`, valor configurável em `[queue] rate_limited_retry_seconds = 600`. A cota esgotada devolve o job no início do próximo dia UTC. Um job liberado nunca volta disponível na hora, então o worker não entra em loop de `claim`/`release`. A exceção é o SIGTERM, que devolve com `now()`, porque o processo está saindo.
2. **Menções e referências vão em *inline code*,** sem caractere invisível. A seção 5.4 já está atualizada.
3. **Risco conhecido: o teto do log é dividido entre os jobs.** Com vários jobs falhando, a parte de cada um diminui e pode cortar justamente o trecho relevante, como nos casos `log_cortado` da etapa 2. A melhoria do redutor continua como feature separada, medida contra a linha de base. O risco vai para o `implementation-concerns.md` e para o README.
4. **Permissão do token de comentário.**
   - A tarefa que confirma a permissão é um **ponto de parada**: o resultado vai para o André antes de a publicação ser implementada.
   - Se a chamada real exigir *Contents: write*, fica registrado o risco, porque o token também poderia alterar arquivos. Fica registrada também a alternativa: publicar numa issue do sandbox com *Issues: write*, que não dá acesso a arquivos.
   - A escolha entre comentário no commit e issue é feita com o André depois do teste.

## 11. Destino da publicação: issue fixa (substituída pela seção 12)

> Esta seção foi substituída pela seção 12. Fica como registro da alternativa de menor privilégio.

**Teste da T9 (2026-12-14):**
- O POST de comentário em commit com o token de leitura respondeu **403**, embora o cabeçalho `x-accepted-github-permissions` dissesse `contents=read`.
- O mesmo token lê o commit e a árvore normalmente.
- Na prática, comentar em commit exige *Contents: write* (registro em C01).

**Decisão:** o diagnóstico é publicado como comentário numa **issue fixa e aberta** do sandbox, a "Diagnósticos do copiloto". O token usado é fine-grained com *Issues: write*, só no sandbox. Isso substitui o comentário no commit da seção 5.4. Todas as regras de saída não confiável da seção 5.4 continuam valendo.

- **Configuração:** chave nova `[online] issue_number: int | None = None`. Com `publish = "comment"`, ela é obrigatória.
- **Endpoints:**
  - `POST /repos/{repo}/issues/{issue_number}/comments` para criar o comentário;
  - `GET .../issues/{issue_number}/comments`, paginado, para procurar o marcador;
  - `GET /repos/{repo}/issues/{issue_number}` na subida do worker.
- **Conteúdo:** além do que a seção 5.4 pede, cada comentário leva:
  - o link do commit, `https://github.com/{repo}/commit/{sha}`, com o SHA curto de 7 caracteres como texto;
  - o link da execução que falhou.

  Como o comentário não fica mais no commit, ele também diz o repositório e o nome do job/execução.
- **No máximo um comentário por falha:** a regra continua igual. A chave é `(repo, run_id, run_attempt)`, e o marcador oculto vai na **última linha**. O marcador só é reconhecido quando é a última linha do corpo de um comentário da issue.
- **Subida do worker:** com `publish = "comment"`, o worker confere que a issue existe, está aberta e não é um pull request. Se não estiver assim, sai com código 2 e uma mensagem clara: "issue <n> não existe", "issue <n> está fechada" ou "issue <n> é um pull request". Nunca imprime o token.
- **README:** o passo a passo inclui:
  - criar a issue "Diagnósticos do copiloto" no sandbox;
  - travá-la para comentários de terceiros (*Lock conversation*), para que só colaboradores comentem;
  - criar o token com *Issues: write* e colocar o número em `issue_number`.
- **Risco aceito:** *Issues: write* permite criar, editar e fechar issues e comentários no sandbox. Não dá acesso a arquivos nem ao código.
- **Alternativa descartada:** o comentário no commit. Ele exige *Contents: write*, que permite alterar arquivos e criar commits pela API, o que vai contra manter ações sobre o código fora desta feature.
- **Tokens:**
  - O token de leitura continua só de leitura: *Actions*, *Contents* e *Metadata*, todos read.
  - O token de comentário (`GITHUB_COMMENT_TOKEN`) leva só *Issues: write* e *Metadata: read*.
  - O token de comentário só é lido com `publish = "comment"`.

## 12. Destino final: comentário no commit, com cliente de escrita restrito (decisão do André)

O André revisou a decisão da seção 11. A publicação volta a ser um **comentário no commit que falhou**, com um token *Contents: write* e as proteções abaixo.

**Por que o risco é aceitável:**
- O modelo não tem ferramentas e nunca vê o token. Por isso, prompt injection só afeta o *texto* do comentário, e esse texto já é neutralizado pela seção 5.4.
- O risco residual aceito é o **vazamento do token** ou um **bug no nosso código**. Esse risco fica limitado ao sandbox.
- O token de escrita **nunca será exposto a ferramentas de um agente**, inclusive na futura feature de correção com PR.

**Proteções:**
1. **Cliente de escrita separado do de leitura.** `GitHubCommentWriter` tem um único método público, `create_commit_comment(repo, sha, body)`.
   - Ele tem uma lista permitida de método e caminho, só com `POST /repos/{owner}/{repo}/commits/{sha40}/comments`.
   - Qualquer outra requisição feita com esse token é recusada **antes de sair**, por um hook de requisição do httpx que levanta `ForbiddenRequest`. Isso tem teste.
   - O cliente não segue redirecionamentos.
2. **A busca do marcador usa o token de leitura,** porque listar comentários do commit exige só *Metadata: read*, como a T9 mostrou. O token de escrita só faz o POST.
3. **Leitura do token:**
   - o token de escrita (`GITHUB_COMMENT_TOKEN`) só é lido com `publish = "comment"`;
   - nunca aparece em log, mensagem de erro ou exceção;
   - o README pede **validade curta**, de no máximo 30 dias.
4. **README:**
   - um ruleset no sandbox que bloqueia push direto na `main`, para que um token vazado não altere a `main` sem PR;
   - os dois tokens restritos só ao sandbox: leitura com *Actions*, *Contents* e *Metadata*, todos read; escrita com *Contents: write*, *Metadata: read* e validade curta.
5. **No máximo um comentário por falha:** a regra e o marcador na última linha continuam iguais. O marcador é procurado em `GET /repos/{repo}/commits/{sha}/comments`, com o token de leitura.
   - **Nota (onda final de correções, M2):** o marcador só vale em comentário cujo autor (`user.login`) é a conta dos tokens. O worker descobre esse login na subida com `GET /user` **usando o token de leitura**; o cliente de escrita continua com um único método. Por isso os dois tokens devem pertencer à **mesma conta**. Se o POST voltar com outro autor, o worker registra um aviso no log.

**Achado registrado:** comentar em commit exige *Contents: write* na prática, apesar de o cabeçalho `x-accepted-github-permissions` indicar `contents=read` (C01).

**Alternativa de menor privilégio registrada:** comentário numa issue fixa com *Issues: write* (seção 11), que não dá acesso a arquivos. Foi descartada pelo André em favor de manter o diagnóstico junto do commit, com as proteções acima.

**Efeito sobre o código:** saem `issue_number`, `check_issue` e a publicação em issue. Entram `GitHubCommentWriter` com lista permitida e `GitHubReader.list_commit_comments`. A linha "Repositório · Commit · Execução" do comentário continua.
