# Plano de análise da rodada de teste (falhas reais)

Este plano foi registrado antes da rodada de teste. Nada aqui muda depois de ver os resultados.

## Configuração congelada

- Prompt: `v5`.
- Hash da configuração da rodada de teste: `f917abedf329`. Ele cobre o modelo, a versão do prompt, a temperatura, `max_tokens`, o bloco `diagnosis` inteiro (com `include_diff = false` e `line_tolerance = 5`) e os ids de teste. O valor está gravado em `evals/real/frozen.yaml`.
- O congelamento também cobre o código e o dataset. O `frozen.yaml` registra:
  - o hash da árvore `src/` no commit do congelamento (`git rev-parse HEAD:src`);
  - a revisão do dataset (`ebf12da`).

  O `lca eval --split test` recusa rodar em três casos:
  - há mudança não commitada em `src/`;
  - a árvore `src/` é outra;
  - a revisão do dataset é outra.

  No congelamento, a árvore `src/` tem hash `514a03989516457be4058028ac32b156ccc8b239`. O gabarito, os rótulos e a divisão foram commitados antes de qualquer chamada ao modelo (commit `c484d43`). O hash não os cobre, mas qualquer mudança neles depois do congelamento fica visível no histórico do git.
- Modelo: `meta/muse-ember-1.1:free`, configurado em `incident-copilot.real.toml`.
- Condição: só o log, sem diff e sem metadados do commit ou do autor.
- Casos de teste (48), definidos em `evals/real/split.yaml`:
  lca-105, lca-106, lca-107, lca-108, lca-109, lca-116, lca-119, lca-127, lca-128, lca-129, lca-130, lca-140, lca-142, lca-144, lca-155, lca-158, lca-159, lca-160, lca-161, lca-162, lca-168, lca-180, lca-181, lca-188, lca-189, lca-195, lca-196, lca-21, lca-33, lca-34, lca-35, lca-36, lca-37, lca-38, lca-39, lca-4, lca-40, lca-41, lca-43, lca-44, lca-45, lca-5, lca-53, lca-55, lca-57, lca-60, lca-68, lca-69.

## Regras da rodada

- A rodada é única. O comando `lca eval --split test` recusa rodar se o hash não bater com o congelado.
- Só falhas de infraestrutura são retomadas: HTTP 429, limite diário ou erro de rede. A retomada reaproveita os casos já concluídos e não repete nenhum.
- Uma resposta ruim do modelo não é repetida. Saída inválida conta como erro.
- Ninguém lê respostas do modelo para casos de teste antes desta rodada.
- Prompt, redução de log e configuração não mudam depois de ver os resultados do teste. Se algo precisar mudar, vira uma etapa nova, com um conjunto de teste novo.

## Métricas

- **Principal:** arquivo no topo. O primeiro arquivo suspeito do modelo precisa estar entre os arquivos da correção.
- **Complementares:**
  - algum arquivo certo;
  - linha próxima: tolerância de 5 linhas, contra as faixas do lado "antes" do diff da correção;
  - evidência válida;
  - taxa de saída inválida ou sem diagnóstico;
  - chamadas, tokens e latência.
- **Secundária:** acerto de categoria, só nos casos rotulados e fora de `fora_da_taxonomia`. Os casos `fora_da_taxonomia` (lca-68 e lca-108 no teste) são listados à parte.
- Um caso sem diagnóstico, por erro, saída inválida ou caso não rodado, conta como erro em todas as métricas que se aplicam a ele. Nunca sai do denominador.

## Recortes

- Por dificuldade (0, 1, 2 e 3) e por `fix_kind` (`code` e `test_only`; o dataset não tem `other`).
- O resultado principal aparece com os `fix_kind` separados e também no total.

- **Lint × não lint:** o recorte vale para a métrica principal e para as complementares. Lint são os casos rotulados `lint`. Não lint é todo o resto, incluindo `fora_da_taxonomia`. Lint domina o dataset (43 de 68), e a dificuldade não substitui esse recorte.

## Análise de sensibilidade

Esta análise foi definida antes da rodada. O relatório mostra o arquivo no topo também **sem os casos de teste cujo repositório aparece no dev**, hoje o `encode/starlette`, com a lista de ids excluídos. Ela não substitui o número principal; mostra quanto ele depende do repositório compartilhado.

## Incerteza

- Intervalo de Wilson de 95% em cada proporção, com n em cada célula.
- Recortes com n < 5 aparecem marcados com "n pequeno; sem conclusão".

## Comparação com o sintético

A comparação usa as proporções de "arquivo no topo" lado a lado, com os intervalos. As linhas de base sintéticas rodam com o mesmo prompt `v5`.

- Sintético só com log × real só com log.
- Sintético com diff × sintético só com log, para medir quanto o diff ajudava.

Não há teste de hipótese formal, porque n é pequeno. A leitura é descritiva.

## Análise dos erros

Cada caso errado em arquivo no topo ou em linha próxima recebe um motivo de uma lista fechada:

- `causa_fora_do_log`: a causa não aparece no log;
- `log_cortado`: o log foi cortado pelo orçamento ou pelo teto de importação;
- `arquivo_do_traceback`: o modelo apontou o arquivo do traceback em vez da causa;
- `correcao_fora_do_codigo`: a correção está fora do código;
- `saida_invalida`;
- `outro`.

**Precedência:** quando mais de um motivo se aplica, vale o primeiro desta ordem:

1. `saida_invalida`;
2. `log_cortado`;
3. `correcao_fora_do_codigo`;
4. `causa_fora_do_log`;
5. `arquivo_do_traceback`;
6. `outro`.

Cada caso recebe uma justificativa obrigatória de uma linha.

A atribuição é feita depois da rodada, em `evals/real/error_analysis.yaml`, no formato `id: {motivo, justificativa}`, e não altera nada que já rodou. A leitura é cruzada com a dificuldade e com o tipo de correção.

## Rastreabilidade

O relatório registra:

- a data da rodada (início e fim);
- o provedor e o modelo que responderam cada chamada, contados por provedor. Um modelo gratuito pode mudar por trás do mesmo ID.

Cada gravação guarda também `recorded_at`.

## Veredito

Não há veredito go/no-go. O relatório é descritivo.

## Contexto conhecido antes da rodada

Estes dados vêm só do dev e de dados já públicos:

- Dev (20 casos, prompt v5):
  - arquivo no topo: 95% (19/20);
  - linha próxima: 65% (13/20);
  - categoria: 100% (19/19).
- Os erros de linha no dev vieram, na maioria, de correções longe do ponto que o log aponta.
- No dataset, as categorias rotuladas são lint em 43 dos 68 casos. A categoria tende a ser fácil, e a métrica principal continua sendo arquivo e linha.
- O caso lca-68 (teste) foi o único truncado na importação, com cerca de 6,3 MB omitidos.
- O repositório `encode/starlette` tem casos em dev e em teste.
