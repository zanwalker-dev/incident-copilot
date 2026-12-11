# Design: diagnóstico em falhas reais (etapa 2)

**Status:** rascunho, aguardando aprovação do André.
**Data:** 2026-12-11.
**Feature anterior:** `docs/features/2026-12-10-1538-diagnostico-offline/`. Os números dela e as pendências M-1 a M-7 estão no `completion.md`.

## 1. Intenção

Avaliar o diagnóstico já construído em falhas reais de GitHub Actions, vindas de projetos Python que o André não escreveu. A fonte é o dataset CI builds repair, da JetBrains, que é a etapa 2 da `docs/spec.md`.

O resultado precisa provar três coisas (palavras do André):

1. **O diagnóstico se mantém em falhas reais.** O número tem que ser honesto e comparável à linha de base sintética.
2. **Onde ele falha e por quê.** Uma análise dos erros por tipo de falha e por nível de dificuldade, não só a taxa de acerto.
3. **O método é confiável.**
   - O gabarito é definido antes de rodar o modelo.
   - Prompt e modelo não são ajustados olhando o conjunto de teste.
   - A incerteza é reportada.

## 2. Objetivos, não-objetivos e antiobjetivos

**Objetivos**
- Importar a revisão fixa do dataset e derivar o gabarito de arquivo e linha do diff da correção.
- Rotular a categoria à mão antes da rodada, como métrica secundária.
- Dividir os casos em dev e teste. A redução de log e o prompt só podem ser ajustados olhando o dev, e o teste roda uma única vez.
- Comparar com a linha de base sintética na mesma condição: só o log.
- Produzir um relatório com intervalos de confiança, recortes por dificuldade e por tipo de correção, e análise dos erros.

**Não-objetivos**
- Gerar correção ou PR. O harness da JetBrains mede reparo, não diagnóstico.
- Usar o diff do commit que quebrou o build (commit da falha contra o commit pai). Fica como experimento opcional depois.
- Trocar ou selecionar de novo o modelo: continua `meta/muse-ember-1.1:free`.
- Webhook, fila e serviço FastAPI.

**Antiobjetivos.** Cada um destes invalida o resultado, mesmo que tudo funcione:
- Ajustar prompt, redução de log ou modelo depois de ver qualquer caso de teste, ou rodar o teste mais de uma vez.
- Descartar casos em silêncio. Cada caso cortado, excluído ou sem rótulo aparece no relatório com o motivo.
- Guardar logs do dataset no repositório.
- Enviar ao modelo qualquer metadado do caso: `contributor`, `repo_owner`, `repo_name`, `head_branch`, `commit_link` ou SHAs.
- Apresentar o número sem os recortes. Mais da metade dos casos tem dificuldade 0, o que inflaria a média.

## 3. Restrições e regras que mudam

**Regra de dados (decisão do André).**
- O CLAUDE.md passa de "Usar apenas dados sintéticos e o repositório cobaia público" para: "Usar apenas dados sintéticos ou públicos, de repositórios com licença permissiva, citando a fonte e atendendo pedidos de remoção. Nunca dados privados ou de empregadores."
- A linha correspondente da tabela "Custo zero" da `docs/spec.md` ("Usar apenas código e logs sintéticos") muda do mesmo jeito.

**Licença registrada.**
- O card do dataset (revisão `ebf12dad7a97c3c0cdc38705403d8bc8ddde47dc`) **não declara licença própria**: o campo de licença dos metadados está vazio.
- O card diz: "All the data is collected from repositories published under permissive licenses (MIT, Apache-2.0, BSD-3-Clause, and BSD-2-Clause). The datapoints can be removed upon request."
- Isso fica registrado em `implementation-concerns.md` e no README da avaliação real.

**CI (decisão do André).**
- A regra "Testes e CI rodam em modo replay, sem rede" passa a ser "Testes e CI nunca fazem chamadas de LLM".
- O CI pode baixar a revisão fixa do Hugging Face, com cache.
- Os testes unitários continuam com a rede bloqueada. Só o passo que baixa o dataset tem rede.

**O que o repositório guarda e o que não guarda.**
- Guarda os IDs dos casos, o gabarito derivado, os rótulos manuais, a divisão dev/teste, as respostas gravadas e os relatórios.
- Nunca guarda os logs.
- O texto dos logs aparece dentro dos prompts gravados. Por isso as gravações dos casos reais guardam só a resposta e o hash da requisição, sem o corpo da requisição (ver §5.6).

**Inalterado.** Só modelos `:free`; embeddings locais; conteúdo de logs é dado, nunca instrução; no máximo 3 chamadas por falha.

**Cota.** Com os créditos da conta, o limite é de 1.000 chamadas por dia (C27 da feature anterior). A estimativa total desta feature é de cerca de 300 chamadas.

## 4. O que o dataset tem (medido em 2026-12-11)

- **Casos e repositórios:** 68 casos (configuração `default`, split `test`) de 29 repositórios, todos Python. Também existe uma configuração `old`, com 144 linhas, que não será usada.
- **Campos:** `logs` é uma lista de `{step_name, log}` com os passos que falharam: 47 casos têm 1 passo e 21 têm de 2 a 6. `diff` é o diff da **correção** (de `sha_fail` para `sha_success`). Também vêm `changed_files` e `difficulty` (0 a 3). Não há campo de categoria.
- **Dificuldade:** 36 casos no nível 0, 7 no nível 1, 19 no nível 2 e 6 no nível 3.
- **Tipo de correção** (classificação pelos arquivos alterados): 40 casos só mexem em código; 18 só em testes; 6 em código e testes; 4 em código e outros arquivos.
- **Tamanho dos logs:** mediana de cerca de 1.400 tokens; 10% passam de cerca de 23 mil; o maior tem 8,3 MB.
- **Formato dos logs:** sem prefixo de data e hora, com códigos de cor ANSI, `##[group]` e `##[error]`. É diferente dos logs do `gh run view` que a redução atual espera.
- **Dados pessoais:** 68 passos contêm caminhos com nome de usuário (`/home/<u>/`, `/Users/<u>/`) e 16 contêm e-mails.

## 5. Abordagem escolhida: dados baixados na hora (caminho B, com o ajuste do André)

Alternativas consideradas:
- **A. Importar os logs para o repositório.** Reaproveitava o formato de casos atual e deixava o CI sem rede. Foi descartada porque redistribuiria logs de terceiros.
- **Harness da JetBrains.** Mede correção, não diagnóstico, e exige acesso à organização deles. Descartado.

### 5.1 Download e cache
- O comando `incident-copilot lca fetch` baixa o parquet da revisão fixa para um cache fora do git (por padrão `~/.cache/incident-copilot/lca/<revisão>/`).
- O sha256 do arquivo fica fixado no repositório, e um hash diferente faz o comando falhar.
- No CI, o cache do GitHub Actions usa a revisão e o hash como chave.

### 5.2 Montagem do caso real
Tudo em memória ou no cache, nunca no repositório:
- **Log do caso:** os logs dos passos que falharam, concatenados na ordem do dataset, cada um precedido por uma linha `Failed step: <step_name>`.
- **Limpeza na importação**, antes de qualquer outra etapa:
  - remover códigos ANSI;
  - aplicar a máscara de segredos (M-2);
  - mascarar e-mails;
  - mascarar caminhos com nome de usuário: `/home/<u>/`, `/Users/<u>/` e `C:\Users\<u>\` viram `/home/[USER]/`, e assim por diante.
- **Teto de tamanho (minha decisão):** logs acima de 2 MB são cortados pela regra documentada. Ficam o primeiro 0,5 MB e o último 1,5 MB, com a marca `[... N bytes omitidos na importação ...]`, porque o erro costuma estar no fim. O caso fica marcado como `cortado_na_importacao` no relatório. Nenhum caso é descartado por tamanho.
- **Diff enviado ao modelo:** vazio. Esta é a condição principal, só com o log.

### 5.3 Gabarito derivado (automático, versionado)
O gabarito de cada caso fica em `evals/real/cases/<id>/truth.yaml`. Ele é gerado por um comando do importador e revisado antes de qualquer rodada.

- **`files`:** cada arquivo alterado pela correção, com as faixas de linha do lado "antes" do diff, que é o código que falhou.
  - Uma linha removida ou alterada vale pela sua posição antes da correção.
  - Uma inserção pura vale pela linha anterior ao ponto de inserção.
  - Hunks do mesmo arquivo viram faixas separadas.
- **`fix_kind`**, pela regra de classificação dos arquivos (ver §10):
  - `code`: a correção toca algum `.py` que não é de teste;
  - `test_only`: só toca arquivos de teste;
  - `other`: só toca dependências, configuração, workflow ou documentação.
- **`difficulty`:** copiado do dataset.
- **Metadados de origem:** repositório, commit e campos semelhantes ficam num `source.yaml` à parte, que nunca é lido pelo montador de prompt.

### 5.4 Rótulo de categoria (manual, versionado)
- Fica em `evals/real/cases/<id>/label.yaml`. As categorias são as 7 que já existem, mais `accepted_categories` quando houver ambiguidade real.
- Um caso que não se encaixa em nenhuma categoria recebe `fora_da_taxonomia` e sai da métrica de categoria, com contagem no relatório. A lista de categorias do prompt não muda (minha decisão).
- A regra de desempate é a mesma da feature anterior: vale a natureza do erro no primeiro passo que falhou.
- O rascunho dos rótulos é feito a partir do log e do diff da correção, sem nenhuma saída do modelo, e o André revisa e aprova antes da rodada. Se rotular os 68 for demais, rotula-se uma amostra estratificada por dificuldade, e o relatório informa o tamanho da amostra.

### 5.5 Divisão dev/teste
- Fica em `evals/real/split.yaml`, versionado e gerado uma única vez com semente fixa.
- Estratificada por dificuldade: cerca de 20 casos em dev e 48 em teste.
- **Minha decisão:** todos os casos de um mesmo repositório ficam do mesmo lado sempre que a estratificação permitir. Isso evita que um ajuste feito olhando um repositório no dev ajude o mesmo repositório no teste. O relatório informa se essa regra precisou ser quebrada.

### 5.6 Gravações sem o log
- As respostas dos casos reais são gravadas como `{request_key, model, response}`, sem o corpo da requisição.
- O replay funciona igual: o CI baixa o dataset, monta o mesmo contexto, calcula a mesma chave e encontra a resposta.
- O teste "nenhum segredo nos prompts gravados", nos casos reais, passa a conferir o contexto montado.

### 5.7 Pré-requisitos (antes de qualquer caso real)
- **M-2:** mascarar `Authorization: Basic`, token em URL (`https://<tok>@host`), `--password <x>`, aspas escapadas e não fechadas. Também os e-mails e caminhos de §5.2.
- **M-3:** neutralizar linhas do log que imitam os delimitadores de seção. O prompt passa a dizer que só as linhas não numeradas são delimitadores.
- **M-7 (minha decisão, porque o prompt já muda):** alinhar o texto sobre citações de várias linhas.
- **M-1 (minha decisão):** recalcular a pontuação ao gerar o relatório, a partir do gabarito atual. Rótulos e gabaritos revisados não podem deixar scores velhos.
- **Redução de log para o formato do dataset:** sem prefixo de data e hora e com ANSI. O ajuste é feito só com logs de dev.

### 5.8 Sequência
Esta ordem foi aprovada pelo André, com o ajuste do dev encaixado antes do congelamento:

1. Ajustar o CLAUDE.md e a spec com as novas regras. Registrar a licença.
2. Resolver os pré-requisitos de §5.7, com testes sintéticos, sem tocar nos dados reais.
3. Importar o dataset, gerar o gabarito derivado e a divisão dev/teste, e rascunhar os rótulos. O André revisa gabarito e rótulos de todos os casos antes de qualquer chamada ao modelo. Ninguém lê as respostas do modelo para os casos de teste antes da rodada final.
4. **Fase dev:** rodar os ~20 casos de dev e ajustar a redução de log e o prompt olhando só eles. Cada iteração custa cerca de 20 chamadas, com teto de 5 iterações (minha decisão).
5. **Congelar.** Subir a `PROMPT_VERSION`, registrar o hash da configuração e escrever o plano de análise (§6), em commit próprio, antes da rodada de teste.
6. **Linhas de base sintéticas com o prompt congelado:** os 20 casos sintéticos só com o log e os mesmos 20 com log e diff. Isso mede quanto o diff ajudava.
7. **Rodada de teste:** os ~48 casos, uma única vez. Uma falha de infraestrutura (429, erro 5xx) é retomada pelo mecanismo atual, o que não conta como segunda rodada. Uma resposta errada nunca é refeita.
8. Relatório e análise dos erros.

## 6. Plano de análise (registrado antes da rodada de teste)

O plano fica em `evals/real/analysis-plan.md`, num commit anterior à rodada. Esta seção é o conteúdo mínimo dele.

- **Métrica principal:** arquivo no topo, ou seja, o primeiro arquivo suspeito do modelo está entre os arquivos da correção.
- **Métricas complementares:**
  - algum arquivo certo;
  - linha próxima: tolerância de 5 linhas, contra as faixas do lado "antes";
  - evidência válida;
  - taxa de saída inválida ou sem diagnóstico;
  - chamadas, tokens e latência.
- **Métrica secundária:** acerto de categoria, só nos casos rotulados e fora de `fora_da_taxonomia`.
- **Recortes:** por dificuldade (0, 1, 2, 3) e por `fix_kind` (`code`, `test_only`, `other`). O resultado principal é apresentado com os três `fix_kind` separados e também com o total.
- **Incerteza:** intervalo de Wilson de 95% em cada proporção, com n informado em cada célula. Recortes com n < 5 aparecem com o aviso "n pequeno; sem conclusão".
- **Comparação com o sintético:** as proporções de "arquivo no topo" lado a lado, com os intervalos:
  - sintético só com log × real só com log;
  - sintético com diff × sintético só com log.

  Não há teste de hipótese formal, porque n é pequeno. A leitura é descritiva.
- **Análise dos erros:** cada caso errado recebe um motivo de uma lista fechada:
  - a causa não aparece no log;
  - log cortado pelo orçamento;
  - arquivo do traceback em vez da causa;
  - correção fora do código;
  - saída inválida;
  - outro.

  A atribuição é feita depois da rodada e não altera nada que já rodou.
- **Sem veredito go/no-go nos dados reais (minha decisão).** O relatório é descritivo. O veredito existia para decidir se valia seguir; aqui o objetivo é medir.

## 7. Critérios de aceite
- O CLAUDE.md e a spec estão com as novas regras, e a licença está registrada.
- M-1, M-2, M-3 e M-7 estão resolvidos, com testes.
- Há teste que confere que nenhum metadado (§2, antiobjetivos), e-mail ou caminho com usuário chega ao contexto.
- `lca fetch` baixa e confere o hash da revisão fixa; o CI usa cache e não faz chamadas de LLM.
- O gabarito derivado, os rótulos (ou a amostra) e a divisão estão versionados e aprovados pelo André antes de qualquer chamada ao modelo nos casos reais.
- O plano de análise está num commit anterior à rodada de teste. O histórico mostra uma única rodada de teste.
- As linhas de base sintéticas (só log e log + diff) foram gravadas com o prompt congelado.
- O relatório traz os recortes, os intervalos, a análise dos erros e a lista de casos cortados ou excluídos com o motivo.
- O CI refaz a avaliação real em replay, com download e cache e sem LLM, e reproduz os números publicados.

## 8. Riscos
- **O modelo sai do tier gratuito antes da rodada de teste.** A rodada não pode trocar de modelo sem refazer as linhas de base. Mitigação: rodar o teste logo após o congelamento.
- **Os 2 MB do teto não bastam para um log patológico.** A redução continua cortando para 6.000 tokens; o teto da importação só limita memória e tempo.
- **O dataset muda ou some no Hugging Face.** A revisão e o hash fixos detectam a mudança. Se a revisão sumir, o replay real no CI para de funcionar e o relatório publicado continua valendo. Isso fica registrado.
- **Pedido de remoção de um caso.** O caso sai da divisão, do gabarito e das gravações. O relatório é refeito por replay, e a mudança fica registrada.

## 9. Decisões menores (minhas, da revisão do construtor)

- **Correção que só cria arquivos novos:** o arquivo conta para as métricas de arquivo. A métrica de linha próxima não se aplica ao caso, que sai dela, e o relatório informa quantos casos ficaram de fora.
- **Resposta vazia ou cortada de modelo que raciocina:** conta como saída inválida e entra na métrica. Não é falha de infraestrutura e não é refeita.
- **ID dos casos:** `lca-<id>`, usando o campo `id` do dataset.
- **Caminhos do runner no log:** a normalização de caminhos remove o prefixo do workspace do runner (`/home/runner/work/<repo>/<repo>/` e equivalentes) antes de comparar com os caminhos relativos do diff da correção.
- **Gravações e relatório da feature anterior (prompt v3):** ficam como registro histórico. Os testes de ponta a ponta dos casos sintéticos passam a usar as linhas de base gravadas com o prompt congelado (passo 6). O README passa a mostrar os números novos e cita os antigos com a versão do prompt.

## 10. O que fica para quem constrói
- **Classificação de arquivo de teste** (padrões como `tests/`, `test_*.py`, `*_test.py`, `conftest.py`): seguir o padrão comum do pytest e documentar.
- **Nomes de comandos e módulos:** seguir o padrão da CLI atual.
- **Formato exato do cabeçalho de cada passo:** desde que M-3 continue valendo.
- **Organização do job de CI:** passo único ou separado, desde que os testes unitários sigam sem rede.
- **Semente e algoritmo da divisão:** desde que fiquem documentados e reproduzíveis.
